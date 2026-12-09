#!/usr/bin/env python3
"""Decode GPUFAULT's or GPUHANG's record, capture source 52 (kebab 0058, KGF1 + KGE1 schema 1, 1,904 B).

Stage 2 step 4: GPUFENCE's engine runs 8 good fences, then one batch (a call into region 4 at
0x90010000, its fence and 3 more). GPUFAULT's call reads 0x20000000, which the kernel's table does
not map; GPUHANG's waits for a word nothing writes. The driver thread's watchdog (500 ms) or its gate
at a delivery gives the verdict (EFAULT: bank 1's fault; ETIMEDOUT: a hang), the waits fail, the
interrupt is closed and GPUHANG's wait is then released by the CPU.

usage: kebab-gpufault-read.py s52-a0.bin
"""
import struct
import sys

KINDS = {1: 'GPUFAULT', 2: 'GPUHANG'}
PHASES = ['empty', 'checked', 'good', 'submitted', 'detected', 'stopped', 'drained', 'done']
REASONS = ['none', 'state', 'access', 'good', 'submit', 'verdict', 'detect_time', 'waits', 'late', 'stop',
           'record', 'close', 'release', 'drain']
RUN_REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
               'status', 'stop', 'restore', 'final', 'profile', 'faulted']
BY = ['none', 'watchdog', 'service']
ERRNO = {0: '0', 5: 'EIO', 11: '11 (power)', 14: 'EFAULT', 16: 'EBUSY', 60: 'ETIMEDOUT', 95: '95'}
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
GIC = 'group modifier enabled pending active edge priority valid'.split()
STATS = ['irq', 'wake', 'client', 'service', 'submit', 'gate']
FSR_BITS = {1: 'TF', 2: 'AFF', 3: 'PF', 4: 'EF', 5: 'TLBMCF', 6: 'TLBLKF', 7: 'ASF', 8: 'UUT', 30: 'SS',
            31: 'MULTI'}
SENTINEL, AFTER, WAIT_REF = 0x5a5a0e00, 0xa65a0afe, 0xa65a11e5
RUN_BYTES, DETAIL_BYTES = 1344, 560


def err(v):
    return ERRNO.get(v, str(v))


def gate_err(v):    # a CP gate's answer: 5 is its SMMU fault check, not EIO
    return {0: '0', 5: '5 (gate: SMMU fault)', 11: '11 (gate: power)', 95: '95 (gate: closed)'}.get(v, str(v))


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def gic(b, off):
    v = struct.unpack_from('<8I', b, off)
    return ' '.join(f'{n}={x}' for n, x in zip(GIC, v)) if v[7] else '(not read)'


def fsr_text(v):
    bits = [name for bit, name in FSR_BITS.items() if v >> bit & 1]
    fmt = {1: 'short', 2: 'long'}.get(v >> 9 & 3)
    return ('+'.join(bits) if bits else 'no fault') + (f', format {fmt}' if fmt else '')


def fsynr0_text(v):
    return f'level {v & 3}, {"write" if v >> 4 & 1 else "read"}' + (', walk' if v >> 10 & 1 else '')


def word(v):
    return {SENTINEL: 'sentinel', AFTER: 'after', WAIT_REF: 'awaited value'}.get(v, f'{v:#x}')


def main():
    b = open(sys.argv[1], 'rb').read()
    if len(b) != RUN_BYTES + DETAIL_BYTES:
        raise SystemExit(f'expected {RUN_BYTES + DETAIL_BYTES} bytes, got {len(b)}')
    run = struct.unpack_from('<32I', b, 0)
    if run[0] != 0x3146474b or run[1] != 1 or run[2] != RUN_BYTES:
        raise SystemExit(f'not a KGF1 schema 1 run: magic={run[0]:#x} schema={run[1]} bytes={run[2]}')
    d0 = RUN_BYTES
    d = struct.unpack_from('<40I', b, d0)
    if d[0] != 0x3145474b or d[1] != 1 or d[2] != DETAIL_BYTES:
        raise SystemExit(f'not a KGE1 schema 1 detail: magic={d[0]:#x} schema={d[1]} bytes={d[2]}')
    (kind, phase, reason, result, verdict, by, touched, quarantined, ended, good, bad, start, end, bad_wait,
     t0, t1, t2, late, late_gates, sample_error, mask_error, fence_v, shadow_v, released, drain_polls,
     landing, after, wait_word, ib_dwords, spi_disabled, gic_enabled, gic_pending, gic_active, thread_error,
     thread_stopped, retired, submitted) = d[3:40]
    detect_us, drain_us, elapsed_us, _ = struct.unpack_from('<4Q', b, d0 + 160)
    gate, gfsr, fsr, fsynr0, fsynr1, read_error, valid, _ = struct.unpack_from('<i7I', b, d0 + 192)
    far, _ = struct.unpack_from('<2Q', b, d0 + 224)
    end_wptr, restore_polls = struct.unpack_from('<2I', b, 168)
    ring = struct.unpack_from('<32I', b, d0 + 368)
    ib = struct.unpack_from('<16I', b, d0 + 496)

    name = KINDS.get(kind, f'kind {kind}')
    print(f'{name}: result={err(result)} phase={PHASES[phase] if phase < len(PHASES) else phase} '
          f'reason={REASONS[reason] if reason < len(REASONS) else reason} touched={touched} '
          f'quarantined={quarantined} gpu_ended={ended} elapsed_ms={elapsed_us / 1000:.1f}')
    rr = run[5]
    print(f'engine: reason={RUN_REASONS[rr] if rr < len(RUN_REASONS) else rr} retired={retired} '
          f'submitted={submitted} deliveries={run[16]} empty={run[17]} stray={run[26]} '
          f'idle_wakeups={run[25]} thread=started {run[22]}, stopped {thread_stopped}, error {err(thread_error)}')
    c = struct.unpack_from('<2I3Q', b, 512 + 2 * 128)
    if c[0]:
        print(f'good: {good} fences retired one at a time; client wait avg {c[4] / c[0] / 1000:.1f} us, '
              f'max {c[3] / 1000:.1f} us')
    print(f'batch: ring words {start}..{end} (one WPTR store), the call then fences {bad}..{bad + 3}; '
          f'command buffer {ib_dwords} dwords')
    print(f'verdict: {err(verdict)} by the {BY[by] if by < len(BY) else by} after {detect_us / 1000:.1f} ms; '
          f'the bad fence\'s wait {err(bad_wait)}, the trailing ones {err(t0)}, {err(t1)}, {err(t2)}; '
          f'a later submission {err(late)} with {late_gates} gate passes')
    print(f'fence page at the verdict: fence={fence_v} shadow={shadow_v}')
    if valid:
        print(f'bank 1: gate={gate} fsr={fsr:#x} ({fsr_text(fsr)}) far={far:#x} fsynr0={fsynr0:#x} '
              f'({fsynr0_text(fsynr0)}) fsynr1={fsynr1:#x} gfsr={gfsr:#x} read_error={read_error}')
    else:
        print('bank 1: not read (the gate never refused for a fault)')
    print(f'CP after the verdict: error={gate_err(sample_error)} {sample(b, d0 + 240)}')
    print(f'close: spi_disabled={spi_disabled} mask_error={gate_err(mask_error)} mask_restored={run[28]} '
          f'gic enabled={gic_enabled} pending={gic_pending} active={gic_active} restore_polls={restore_polls}')
    print(f'  final gic: {gic(b, 432 + 40)}')
    if kind == 2:
        print(f'drain: released={released} polls={drain_polls} drain_us={drain_us}')
        print(f'  CP drained: {sample(b, d0 + 304)}')
        print(f'  CP final:   {sample(b, 304)}')
    print(f'region 4: landing={word(landing)} after={word(after)} wait word={word(wait_word)}')
    print('ring: ' + ' '.join(f'{w:08x}' for w in ring))
    print('call: ' + ' '.join(f'{w:08x}' for w in ib[:ib_dwords]))


if __name__ == '__main__':
    main()
