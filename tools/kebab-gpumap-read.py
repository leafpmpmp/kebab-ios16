#!/usr/bin/env python3
"""Decode GPUMAP's record, capture source 48 (kebab 0054, KGM1 schema 1, 1,584 B).

GPU pages are 4 KiB, CPU pages 16 KiB. bo_pa holds each buffer's four CPU pages; pte holds the
sixteen leaf entries written for each buffer (A for round 1, B for round 2). A mismatch is
reported as buffer and word; the expected value is not stored, only the first value read.

usage: kebab-gpumap-read.py s48-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'mapped', 'round1', 'remapped', 'round2', 'unmapped', 'round3', 'done']
REASONS = ['none', 'state', 'alloc', 'table', 'walk', 'tlb', 'prior', 'timeout', 'fault', 'content',
           'access', 'restore']
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
ATTRS = 0x0060000000000F63
PTE_PA = 0xffffff000


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def main():
    b = open(sys.argv[1], 'rb').read()
    h = struct.unpack_from('<16I', b, 0)
    magic, schema, size, result, phase, reason, touched, quarantined = h[:8]
    freed, rounds, root_index, l2_index, gpu_pages, cpu_page_bytes, table_error, restored = h[8:]
    if magic != 0x314d474b or schema != 1 or size != 1584 or len(b) != 1584:
        raise SystemExit(f'not a KGM1 schema 1 record: magic={magic:#x} schema={schema} bytes={size} file={len(b)}')
    epoch, elapsed_us, root_pa, table_pa, root_before, root_entry, root_after, l2_entry = \
        struct.unpack_from('<8Q', b, 64)
    r = REASONS[reason & 0xff] if (reason & 0xff) < len(REASONS) else str(reason & 0xff)
    where = f' (round {reason >> 8})' if reason >> 8 else ''
    print(f'result={result} phase={PHASES[phase] if phase < len(PHASES) else phase} reason={r}{where} '
          f'touched={touched} quarantined={quarantined} freed={freed} restored={restored} rounds={rounds}')
    print(f'root entry {root_index}, l2 entry {l2_index}, {gpu_pages} GPU pages, CPU page {cpu_page_bytes} B, '
          f'table_error={table_error} elapsed_us={elapsed_us} epoch={epoch}')
    print(f'root table pa={root_pa:#x} chunk pa={table_pa:#x}')
    print(f'root entry: before={root_before:#x} written={root_entry:#x} after={root_after:#x}; l2 entry={l2_entry:#x}')
    for bo in range(2):
        pas = struct.unpack_from('<4Q', b, 128 + 32 * bo)
        ptes = struct.unpack_from('<16Q', b, 192 + 128 * bo)
        print(f'buffer {"AB"[bo]}: cpu pages ' + ' '.join(f'{p:#x}' for p in pas))
        bad = []
        for i, e in enumerate(ptes):
            if not e and not pas[0]:
                continue
            want = ((pas[i // 4] + (i % 4) * 4096) & PTE_PA) | ATTRS
            if e != want:
                bad.append(f'{i}:{e:#x}')
        written = sum(1 for e in ptes if e)
        print(f'  ptes written={written}, attrs and addresses ' + ('as expected' if not bad else 'differ: ' + ' '.join(bad)))
    print(f'initial: {sample(b, 448)}')
    print(f'final  : {sample(b, 512)}')
    for n in range(3):
        base = 576 + 176 * n
        v = struct.unpack_from('<12I2Q', b, base)
        seq, start, end, polls, tlb_polls, mism, first, first_value, markers, words, walked = v[:11]
        done_us = v[12]
        print(f'round {n + 1}: sequence={seq} ring={start}..{end} words={words} polls={polls} done_us={done_us} '
              f'tlb_polls={tlb_polls} walked={walked} markers={markers} mismatches={mism}' +
              (f' first=buffer {"AB"[first >> 24] if first >> 24 < 2 else first >> 24} word {first & 0xffffff:#x} '
               f'value={first_value:#x}' if mism else ''))
        print(f'  after: {sample(b, base + 64)}')
        ring = struct.unpack_from(f'<{min(words, 12)}I', b, base + 128)
        print('  ring :', ' '.join(f'{w:08x}' for w in ring))
    for bo in range(2):
        ib = struct.unpack_from('<60I', b, 1104 + 240 * bo)
        print(f'ib {"AB"[bo]}:', ' | '.join(' '.join(f'{w:08x}' for w in ib[i:i + 4]) for i in range(0, 60, 4)))


if __name__ == '__main__':
    main()
