#!/usr/bin/env python3
"""Decode GPUIRQ's record, capture source 47 (kebab 0053, KGQ1 schema 1, 1,256 B).

group and modifier read as 0 from the kernel on this phone (Secure-only registers); probe is the
enable read back right after the claim.

usage: kebab-gpuirq-read.py s47-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'claimed', 'unmasked', 'round1', 'round2', 'restored', 'done']
REASONS = ['none', 'state', 'gic', 'claim', 'claimed', 'unmask', 'prior', 'arm', 'timeout',
           'delivery', 'completion', 'clear', 'restore', 'access']
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
GIC = 'group modifier enabled pending active edge priority valid'.split()


def gic(b, off):
    v = struct.unpack_from('<8IQ', b, off)
    return ' '.join(f'{n}={x}' for n, x in zip(GIC, v[:7])) + f' route={v[8]:#x}' + ('' if v[7] else ' (not read)')


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def main():
    b = open(sys.argv[1], 'rb').read()
    h = struct.unpack_from('<16I', b, 0)
    magic, schema, size, result, phase, reason, touched, quarantined = h[:8]
    claim_error, intid, rounds, mask_set, mask_restored, spi_disabled, stray, stale = h[8:16]
    if magic != 0x3151474b or schema != 1 or size != 1256 or len(b) != 1256:
        raise SystemExit(f'not a KGQ1 schema 1 record: magic={magic:#x} schema={schema} bytes={size} file={len(b)}')
    epoch, elapsed_us, deliveries, settle_polls = struct.unpack_from('<4Q', b, 64)
    r = REASONS[reason & 0xff] if (reason & 0xff) < len(REASONS) else str(reason & 0xff)
    where = f' (round {reason >> 8})' if reason >> 8 else ''
    print(f'result={result} phase={PHASES[phase] if phase < len(PHASES) else phase} reason={r}{where} '
          f'touched={touched} quarantined={quarantined} claim_error={claim_error} intid={intid}')
    print(f'rounds={rounds} mask_set={mask_set} mask_restored={mask_restored} spi_disabled={spi_disabled} '
          f'stray={stray} deliveries={deliveries} elapsed_us={elapsed_us} epoch={epoch}')
    print(f'stale status at the unmask={stale:#x} settle_polls={settle_polls}')
    for name, off in (('gic before ', 96), ('gic claimed', 136), ('gic probe  ', 176), ('gic final  ', 216)):
        print(f'{name}: {gic(b, off)}')
    for name, off in (('initial ', 256), ('unmasked', 320), ('restored', 384)):
        print(f'{name}: {sample(b, off)}')
    for n, base in enumerate((448, 824)):
        v = struct.unpack_from('<12I5Q', b, base)
        seq, start, end, wait, fired, delivered, hintid, hmpidr, seen, cleared, polls, line_polls = v[:12]
        submit, handler, wake, latency, wake_ns = v[12:]
        print(f'round {n + 1}: sequence={seq} ring={start}..{end} wait_result={wait} fired={fired} '
              f'delivered={delivered} handler_intid={hintid} handler_mpidr={hmpidr:#x} status_seen={seen:#x} '
              f'cleared={cleared} polls={polls} line_polls={line_polls}')
        print(f'  latency_ns={latency} wake_ns={wake_ns} (ticks: submit={submit} handler={handler} wake={wake})')
        for name, off in (('armed', 88), ('enabled', 128), ('delivered', 168), ('cleared', 208)):
            print(f'  gic {name:9}: {gic(b, base + off)}')
        print(f'  after  : {sample(b, base + 248)}')
        print(f'  cleared: {sample(b, base + 312)}')
    words = struct.unpack_from('<14I', b, 1200)
    print('commands:', ' | '.join(' '.join(f'{w:08x}' for w in words[i * 7:i * 7 + 7]) for i in range(2)))


if __name__ == '__main__':
    main()
