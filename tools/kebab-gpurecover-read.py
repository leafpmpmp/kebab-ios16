#!/usr/bin/env python3
"""Decode GPURECOVER's record, capture source 55 (kebab 0061: four KGF1 engine records, then KGR1
schema 1; 8,256 B).

Stage 2 step 7, recovery by CP restart. Three rounds on GPUFENCE's engine: 8 fences (the first behind
a call that writes a proof word), then a batch whose call hangs (round 1), reads 0x20000000 (round 2)
or writes there (round 3), and the 0058 verdict. Then recovery: the driver thread stopped, the
interrupt closed, bank 1's FSR cleared after a fault, and the CP restarted (CP_SQE_CNTL 0, the ring
CP_NOPs and its registers again, CP_RB_WPTR at the CP's read pointer, CP_ME_INIT and a fence there,
CP_SQE_CNTL 1). After round 3, GPUFENCE's 10,000 fences; then round 1's wait word gets its value and
the abandoned wait must not come back.

usage: kebab-gpurecover-read.py s55-a0.bin
"""
import struct
import sys

RUN_BYTES, ROUND_BYTES, DETAIL_BYTES = 1344, 880, 2880
RUNS, ROUNDS = 4, 3
KINDS = {1: 'hang', 2: 'faulted read', 3: 'faulted write'}
PHASES = ['empty', 'checked', 'round 1 recovered', 'round 2 recovered', 'round 3 recovered', 'final run done',
          'wait stayed dead', 'done']
ROUND_PHASES = ['empty', 'running', 'good', 'submitted', 'detected', 'stopped', 'acked', 'halted', 'programmed',
                'sqe started', 'restarted']
REASONS = ['none', 'state', 'access', 'good', 'proof', 'submit', 'verdict', 'detect_time', 'waits', 'late', 'stop',
           'close', 'ack', 'halt', 'program', 'rptr', 'start', 'init', 'final', 'dead']
RUN_PHASES = ['empty', 'checked', 'unmasked', 'running', 'latency', 'throughput', 'stopped', 'restored', 'done']
RUN_REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
               'status', 'stop', 'restore', 'final', 'profile', 'faulted']
BY = ['none', 'watchdog', 'service']
ERRNO = {0: '0', 5: 'EIO', 11: '11 (power)', 14: 'EFAULT', 16: 'EBUSY', 22: 'EINVAL', 45: 'ENOTSUP',
         60: 'ETIMEDOUT', 95: '95'}
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
FSR_BITS = {1: 'TF', 2: 'AFF', 3: 'PF', 4: 'EF', 5: 'TLBMCF', 6: 'TLBLKF', 7: 'ASF', 8: 'UUT', 30: 'SS',
            31: 'MULTI'}
SENTINEL, AFTER, WAIT_REF, PROOF = 0x5a5a0e00, 0xa65a0afe, 0xa65a11e5, 0xa65a9e00
ROUND_FIELDS = ('kind phase reason error start first good_retired proof_word bad_sequence last_sequence '
                'batch_start batch_end verdict detected_by bad_wait late_submit t0 t1 t2 late_gate_calls '
                'fence_at_verdict shadow_at_verdict landing after wait_word sample_error thread_error '
                'thread_stopped mask_error spi_disabled gic_pending gic_active ack_error fsr_before gfsr_before '
                'fsr_written fsr_after gfsr_after close_error close_polls halt_polls writes rb_cntl sqe_base '
                'rptr_programmed rptr_again wptr_programmed wptr_synced init_at init_end init_sequence init_polls '
                'sqe_started ahb_fence ib_dwords reserved').split()
SAMPLES = ['at_verdict', 'acked', 'settled', 'halted', 'programmed', 'started', 'restarted']


def err(v):
    return ERRNO.get(v, str(v))


def gate_err(v):    # a CP gate's answer: 5 is its SMMU fault check, not EIO
    return {0: '0', 5: '5 (gate: SMMU fault)', 11: '11 (gate: power)', 95: '95 (gate: closed)'}.get(v, str(v))


def name(table, v):
    return table[v] if v < len(table) else str(v)


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def fsr_text(v):
    bits = [n for bit, n in FSR_BITS.items() if v >> bit & 1]
    fmt = {1: 'short', 2: 'long'}.get(v >> 9 & 3)
    return ('+'.join(bits) if bits else 'no fault') + (f', format {fmt}' if fmt else '')


def fsynr0_text(v):
    return f'level {v & 3}, {"write" if v >> 4 & 1 else "read"}' + (', walk' if v >> 10 & 1 else '')


def word(v):
    if v & ~0xff == PROOF:
        return f'proof {v & 0xff}'
    return {SENTINEL: 'sentinel', AFTER: 'after', WAIT_REF: 'awaited value'}.get(v, f'{v:#x}')


def run_line(b, n):
    o = n * RUN_BYTES
    r = struct.unpack_from('<32I', b, o)
    if r[0] != 0x3146474b or r[1] != 1 or r[2] != RUN_BYTES:
        raise SystemExit(f'run {n}: not a KGF1 schema 1 record: magic={r[0]:#x} schema={r[1]} bytes={r[2]}')
    _, elapsed, latency, throughput, delivered = struct.unpack_from('<5Q', b, o + 128)
    end_wptr, _ = struct.unpack_from('<2I', b, o + 168)
    count, _, _, mx, total = struct.unpack_from('<2I3Q', b, o + 512 + 2 * 128)
    client = f'client wait avg {total / count / 1000:.1f} us max {mx / 1000:.1f} us' if count else 'no client waits'
    return (f'phase={name(RUN_PHASES, r[4])} reason={name(RUN_REASONS, r[5])} fences {r[12]}..{r[13]} '
            f'retired={r[14]} end_wptr={end_wptr} wraps={r[20]} deliveries={r[16]} samples={r[21]} '
            f'thread=started {r[22]}, stopped {r[23]}, error {err(r[24])} mask_restored={r[28]} '
            f'spi_disabled={r[29]} {client} throughput_ms={throughput / 1000:.1f}')


def main():
    b = open(sys.argv[1], 'rb').read()
    if len(b) != RUNS * RUN_BYTES + DETAIL_BYTES:
        raise SystemExit(f'expected {RUNS * RUN_BYTES + DETAIL_BYTES} bytes, got {len(b)}')
    d0 = RUNS * RUN_BYTES
    d = struct.unpack_from('<20I', b, d0)
    if d[0] != 0x3152474b or d[1] != 1 or d[2] != DETAIL_BYTES:
        raise SystemExit(f'not a KGR1 schema 1 detail: magic={d[0]:#x} schema={d[1]} bytes={d[2]}')
    (result, phase, reason, failed_round, touched, quarantined, recovered, final_error, dead_polls, dead_after,
     dead_wait, start, first, end_wptr, end_fence, stray) = d[3:19]
    _, elapsed, final_us, delivered = struct.unpack_from('<4Q', b, d0 + 80)
    print(f'GPURECOVER: result={err(result)} phase={name(PHASES, phase)} reason={name(REASONS, reason)} '
          f'failed_round={failed_round or "-"} recovered={recovered} touched={touched} quarantined={quarantined} '
          f'elapsed_ms={elapsed / 1000:.1f}')
    print(f'start: ring word {start}, fence {first} next; CP: {sample(b, d0 + 112)}')
    for k in range(ROUNDS):
        o = d0 + 240 + k * ROUND_BYTES
        x = dict(zip(ROUND_FIELDS, struct.unpack_from('<56I', b, o)))
        if not x['phase']:
            continue
        detect, halt_us, init_us, restart_us = struct.unpack_from('<4Q', b, o + 224)
        gate, gfsr, fsr, fsynr0, fsynr1, read_error, valid, _ = struct.unpack_from('<i7I', b, o + 256)
        far, _ = struct.unpack_from('<2Q', b, o + 288)
        print(f'\nround {k + 1} ({KINDS.get(x["kind"], x["kind"])}): '
              f'phase={name(ROUND_PHASES, x["phase"])} reason={name(REASONS, x["reason"])} error={err(x["error"])}')
        print(f'  engine: {run_line(b, k)}')
        print(f'  from ring word {x["start"]}, fence {x["first"]}: {x["good_retired"]} fences retired, proof word '
              f'{word(x["proof_word"])}')
        print(f'  batch: ring words {x["batch_start"]}..{x["batch_end"]}, the call then fences '
              f'{x["bad_sequence"]}..{x["last_sequence"]}; call {x["ib_dwords"]} dwords: ' +
              ' '.join(f'{w:08x}' for w in struct.unpack_from(f'<{x["ib_dwords"]}I', b, o + 752)))
        print(f'  verdict: {err(x["verdict"])} by the {name(BY, x["detected_by"])} after {detect / 1000:.1f} ms; '
              f'waits {err(x["bad_wait"])}, {err(x["t0"])}, {err(x["t1"])}, {err(x["t2"])}; a later submission '
              f'{err(x["late_submit"])} with {x["late_gate_calls"]} gate passes')
        print(f'  at the verdict (CPU reads): fence={x["fence_at_verdict"]} shadow={x["shadow_at_verdict"]} '
              f'landing={word(x["landing"])} after={word(x["after"])} wait word={word(x["wait_word"])}')
        if valid:
            print(f'  bank 1: gate={gate} fsr={fsr:#x} ({fsr_text(fsr)}) far={far:#x} fsynr0={fsynr0:#x} '
                  f'({fsynr0_text(fsynr0)}) fsynr1={fsynr1:#x} gfsr={gfsr:#x} read_error={read_error}')
        else:
            print('  bank 1: no fault classified')
        print(f'  stop: thread stopped={x["thread_stopped"]} error={err(x["thread_error"])}; CP sample '
              f'{gate_err(x["sample_error"])}; mask {gate_err(x["mask_error"])}; spi_disabled={x["spi_disabled"]} '
              f'gic pending={x["gic_pending"]} active={x["gic_active"]} polls={x["close_polls"]}')
        if x['kind'] != 1:
            print(f'  acknowledge: error={err(x["ack_error"])} fsr {x["fsr_before"]:#x} ({fsr_text(x["fsr_before"])}) '
                  f'written {x["fsr_written"]:#x} -> {x["fsr_after"]:#x} ({fsr_text(x["fsr_after"])}); gfsr '
                  f'{x["gfsr_before"]:#x} -> {x["gfsr_after"]:#x}; mask close error={err(x["close_error"])}')
        print(f'  restart: halt {x["halt_polls"]} polls {halt_us} us; rb_cntl={x["rb_cntl"]:#x} '
              f'sqe_base={x["sqe_base"]:#x}; rptr {x["rptr_programmed"]},{x["rptr_again"]} wptr '
              f'{x["wptr_programmed"]} synced={x["wptr_synced"]}; CP_ME_INIT at {x["init_at"]}..{x["init_end"]} '
              f'fence {x["init_sequence"]}; sqe={x["sqe_started"]:#x} ahb={x["ahb_fence"]:#x}; {x["init_polls"]} '
              f'polls {init_us} us; {x["writes"]} GPU stores; restart {restart_us} us')
        init = struct.unpack_from('<16I', b, o + 816)
        if any(init):
            print('  init words: ' + ' '.join(f'{w:08x}' for w in init))
        for n, s in enumerate(SAMPLES):
            print(f'  CP {s:<10} {sample(b, o + 304 + 64 * n)}')
    print(f'\nfinal run: {run_line(b, 3)} error={err(final_error)} in {final_us / 1000:.1f} ms')
    print(f'dead wait: round 1\'s wait word {word(dead_wait)}, its after word {word(dead_after)} '
          f'({dead_polls} polls)')
    print(f'end: ring word {end_wptr}, fence {end_fence}; stray={stray} gic_delivered={delivered}; CP: '
          f'{sample(b, d0 + 176)}')


if __name__ == '__main__':
    main()
