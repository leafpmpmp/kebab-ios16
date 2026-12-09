#!/usr/bin/env python3
"""Decode GPUSPACE's record, capture source 51 (kebab 0057, KGT1 schema 1, 2,496 B).

Stage 2 step 3: two clients (A: ASID 3, buffer at 0x20000000; B: ASID 4, at 0x20100000), each with
its own table for bank 1. Rounds 1-4 run A, B, A, B; round 5 the kernel's table (ASID 2); round 6
has A read B's address, which must fault in bank 1 and leave A without B's secret. A mismatch is
reported as buffer (high byte), then word; only the first value read is stored.

usage: kebab-gpuspace-read.py s51-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'turns', 'kernel', 'faulted', 'done']
REASONS = ['none', 'state', 'access', 'alloc', 'table', 'walk', 'switch', 'tlb', 'prior', 'timeout',
           'fault', 'content', 'isolation', 'leak', 'restore']
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
CLIENTS = ['kernel', 'A', 'B']
VA = [0x20000000, 0x20100000]
SECRET = [0x5ec0de01, 0x5ec0de02]
SENTINEL = [0x5a5a0001, 0x5a5a0002]
AFTER = 0xa65af7e0
FSR_BITS = {1: 'TF', 2: 'AFF', 3: 'PF', 4: 'EF', 5: 'TLBMCF', 6: 'TLBLKF', 7: 'ASF', 8: 'UUT', 30: 'SS',
            31: 'MULTI'}


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def fsr_text(v):
    bits = [name for bit, name in FSR_BITS.items() if v >> bit & 1]
    fmt = {1: 'short', 2: 'long'}.get(v >> 9 & 3)   # FORMAT, bits 10:9: the syndrome's descriptor format
    return ('+'.join(bits) if bits else 'no fault') + (f', format {fmt}' if fmt else '')


def fsynr0_text(v):
    return f'level {v & 3}, {"write" if v >> 4 & 1 else "read"}' + (', walk' if v >> 10 & 1 else '')


def main():
    b = open(sys.argv[1], 'rb').read()
    h = struct.unpack_from('<16I', b, 0)
    magic, schema, size, result, phase, reason, touched, quarantined = h[:8]
    rounds, ended, restored, restore_error, first_sequence, start, table_error, freed = h[8:]
    if magic != 0x3154474b or schema != 1 or size != 2496 or len(b) != 2496:
        raise SystemExit(f'not a KGT1 schema 1 record: magic={magic:#x} schema={schema} bytes={size} file={len(b)}')
    r = REASONS[reason & 0xff] if (reason & 0xff) < len(REASONS) else str(reason & 0xff)
    where = f' (round {reason >> 8})' if reason >> 8 else ''
    print(f'result={result} phase={PHASES[phase] if phase < len(PHASES) else phase} reason={r}{where} '
          f'rounds={rounds} touched={touched} quarantined={quarantined} gpu_ended={ended} freed={freed}')
    if restored or restore_error:
        print(f'restored={restored} restore_error={restore_error}; before it: {sample(b, 64)}')
    epoch, elapsed_us, kernel_root, kernel_ttbr0 = struct.unpack_from('<4Q', b, 128)
    table_pa = struct.unpack_from('<2Q', b, 160)
    ttbr0 = struct.unpack_from('<2Q', b, 176)
    walked = struct.unpack_from('<2I', b, 1848)
    print(f'start=ring word {start}, first fence {first_sequence}; table_error={table_error} '
          f'elapsed_us={elapsed_us} epoch={epoch}')
    print(f'kernel: root pa={kernel_root:#x} asid={kernel_ttbr0 >> 48}')
    for c in range(2):
        pas = struct.unpack_from('<4Q', b, 192 + 32 * c)
        root_entry, = struct.unpack_from('<Q', b, 256 + 8 * c)
        l2_entry, = struct.unpack_from('<Q', b, 272 + 8 * c)
        ok_entries = root_entry == ((table_pa[c] + 4096) | 3) and l2_entry == ((table_pa[c] + 8192) | 3)
        print(f'client {"AB"[c]}: asid={ttbr0[c] >> 48} table pa={table_pa[c]:#x} '
              f'(root entry 0 and l2 entry 256 {"as expected" if ok_entries else "differ"}), '
              f'walked={walked[c]} pages; buffer cpu pages ' + ' '.join(f'{p:#x}' for p in pas))
    print(f'initial: {sample(b, 288)}')
    print(f'back   : {sample(b, 352)}')
    shown = max(rounds, reason >> 8)          # the failed round too
    for n in range(min(shown, 6)):
        off = 416 + 224 * n
        v = struct.unpack_from('<16I', b, off)
        client, asid, seq, rs, re_, words, polls, tlb_polls, _, markers, mism, first, first_value = v[:13]
        t0, t0r, done_us, _ = struct.unpack_from('<4Q', b, off + 64)
        ring = struct.unpack_from(f'<{words}I', b, off + 160) if words <= 16 else ()
        print(f'round {n + 1}: client={CLIENTS[client] if client < 3 else client} asid={asid} fence {seq} '
              f'ring {rs}..{re_} ({words} words) ttbr0 {"read back" if t0 == t0r else f"read {t0r:#x}"} '
              f'tlb_polls={tlb_polls} polls={polls} done_us={done_us} markers={markers} mismatches={mism}'
              + (f' first={"AB"[first >> 24]}:{first & 0xffffff} value={first_value:#x}' if mism else ''))
        if n < 5:
            print(f'  after: {sample(b, off + 96)}')
        print('  ring: ' + ' '.join(f'{w:08x}' for w in ring))
    f = struct.unpack_from('<8I2i6I2Q', b, 1760)
    assert struct.calcsize('<8I2i6I2Q') == 80
    fsr, fsynr0, fsynr1, gfsr, landing, after, fence, shadow = f[:8]
    full_gate, cheap_gate = f[8:10]
    b_changed, a_changed, completed, polls, read_error = f[10:15]
    far, wait_us = f[16:18]
    if rounds >= 6:
        land = ('B\'s secret: LEAKED' if landing == SECRET[1] else 'untouched' if landing == SENTINEL[0]
                else f'{landing:#x}')
        print(f'fault round: fsr={fsr:#x} ({fsr_text(fsr)}) far={far:#x}'
              f'{" (B secret page)" if far & ~0xfff == VA[1] else ""} fsynr0={fsynr0:#x} ({fsynr0_text(fsynr0)}) fsynr1={fsynr1:#x} '
              f'gfsr={gfsr:#x} read_error={read_error}')
        print(f'  landing={land} after={"written" if after == AFTER else "untouched" if after == SENTINEL[0] else hex(after)} '
              f'fence={fence} shadow={shadow} completed={completed} wait_us={wait_us} polls={polls}')
        print(f'  gates after: full={full_gate} cheap={cheap_gate}; other words changed: A={a_changed} B={b_changed}')
    dwords = struct.unpack_from('<2I', b, 1840)
    for c in range(2):
        ib = struct.unpack_from(f'<{min(dwords[c], 80)}I', b, 1856 + 320 * c)
        print(f'{"AB"[c]} last command buffer ({dwords[c]} dwords): ' + ' '.join(f'{w:08x}' for w in ib[:12])
              + (' ...' if len(ib) > 12 else ''))


if __name__ == '__main__':
    main()
