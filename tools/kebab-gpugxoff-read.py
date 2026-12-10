#!/usr/bin/env python3
"""Decode GPUGXOFF's record, capture source 56 (kebab 0062: the hang round's KGF1 engine record, 0061's
KGR1 with round 1 only, then KGX1 schema 1; 5,376 B).

Stage 2 step 7, second attempt, first half. 0061's round 1 hangs the CP (a call stuck in
CP_WAIT_REG_MEM, found by the 500 ms watchdog, the driver thread stopped, the interrupt closed). Then
the GX power-off Linux runs for a hung A650: CP_SQE_CNTL 3; keepalive 0 (if set) and the GMU interrupt
masked; the RSCC's TCS awaited idle; the AHB fence opened; CM3_SYSRESET 1; GBIF halted (GX side,
client, arbiter) and released; RBBM_SW_RESET_CMD 1; GX_GDSCR SW_COLLAPSE, CFG_GDSCR power-down
complete, GX_DOMAIN_MISC clamp. CX stays on; the GPU ends quarantined.

usage: kebab-gpugxoff-read.py s56-a0.bin
"""
import struct
import sys

RUN_BYTES, KGR_BYTES, KGX_BYTES = 1344, 2880, 1152
PHASES = ['empty', 'checked', 'hung', 'SQE halted', 'GMU interrupt masked', 'TCS waited', 'AHB fence open',
          'CM3 held', 'bus halted', 'core reset held', 'GX off', 'clamped', 'done']
REASONS = ['none', 'state', 'map', 'round', 'GX gate', 'SQE', 'keepalive', 'GMU interrupt', 'TCS', 'AHB fence',
           'CM3', 'RBBM GBIF halt', 'GBIF client halt', 'GBIF arbiter halt', 'GBIF release', 'core reset',
           'GDSC state', 'GDSC collapse', 'clamp']
ROUND_PHASES = ['empty', 'running', 'good', 'submitted', 'detected', 'stopped', 'acked']
ROUND_REASONS = ['none', 'state', 'access', 'good', 'proof', 'submit', 'verdict', 'detect_time', 'waits', 'late',
                 'stop', 'close', 'ack']
RUN_PHASES = ['empty', 'checked', 'unmasked', 'running', 'latency', 'throughput', 'stopped', 'restored', 'done']
RUN_REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
               'status', 'stop', 'restore', 'final', 'profile', 'faulted']
BY = ['none', 'watchdog', 'service']
ERRNO = {0: '0', 5: 'EIO', 11: '11 (power)', 12: 'ENOMEM', 13: '13 (foreign)', 14: 'EFAULT', 16: 'EBUSY',
         22: 'EINVAL', 45: 'ENOTSUP', 60: 'ETIMEDOUT', 89: 'ECANCELED', 95: '95 (refused)'}
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
SENTINEL, AFTER, WAIT_REF, PROOF = 0x5a5a0e00, 0xa65a0afe, 0xa65a11e5, 0xa65a9e00
ROUND_FIELDS = ('kind phase reason error start first good_retired proof_word bad_sequence last_sequence '
                'batch_start batch_end verdict detected_by bad_wait late_submit t0 t1 t2 late_gate_calls '
                'fence_at_verdict shadow_at_verdict landing after wait_word sample_error thread_error '
                'thread_stopped mask_error spi_disabled gic_pending gic_active').split()
DETAIL_FIELDS = ('magic schema bytes result phase reason error touched quarantined irq_result keepalive_before '
                 'keepalive_written tcs_p0 tcs_p1 tcs_p2 tcs_p3 ack_p0 ack_p1 ack_p2 gdsc_polls tcs_l0 tcs_l1 '
                 'tcs_l2 tcs_l3 ack_l0 ack_l1 ack_l2 gdsc_cfg tcs_timeouts sqe_readback cm3_readback '
                 'reset_readback gdscr_before gdscr_written misc_before misc_written misc_readback '
                 'fence_ctrl_before gx_reads gx_writes cx_reads cx_writes gx_refused reserved').split()
CX_FIELDS = ('gx_gdscr gx_cfg gx_misc cx_gdscr cx_hw_ctrl sptprac rpmh_state cm3_reset keepalive hfi_status '
             'g2h_info g2h_mask ao_status ao_mask cx_busy cx_busy2 fence_ctrl fence_range1 fence_status '
             'rscc_req rscc_ack rsc_status0 seq_busy valid tcs0 tcs1 tcs2 tcs3 error reads').split()
GX_FIELDS = ('rbbm_status sqe_cntl rptr wptr rbbm_gbif_halt rbbm_gbif_ack gbif_halt gbif_ack sw_reset valid '
             'error reads').split()
CX_NAMES = ['before', 'masked (after the GMU interrupt mask and the TCS wait)', 'held (after CM3_SYSRESET)',
            'end (where it stopped)', 'settled (100 ms later)']
GX_NAMES = ['hung', 'halted (CP_SQE_CNTL 3)', 'held (after CM3_SYSRESET)', 'bus (GBIF released)',
            'reset (RBBM_SW_RESET_CMD held)']
AO_BITS = {0: 'WDOG_BITE', 1: 'RSCC_COMP', 2: 'VDROOP', 3: 'FENCE_ERR', 4: 'DBD_WAKEUP', 5: 'HOST_AHB_BUS_ERROR'}


def err(v):
    return ERRNO.get(v, str(v))


def name(table, v):
    return table[v] if v < len(table) else str(v)


def bits(v, table):
    on = [n for bit, n in table.items() if v >> bit & 1]
    return '+'.join(on) if on else 'none'


def word(v):
    if v & ~0xff == PROOF:
        return f'proof {v & 0xff}'
    return {SENTINEL: 'sentinel', AFTER: 'after', WAIT_REF: 'awaited value'}.get(v, f'{v:#x}')


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def gdsc(g, cfg, misc):
    return (f'GX_GDSCR {g:#x} ({"powered" if g >> 31 else "unpowered"}, SW_COLLAPSE {g & 1}), CFG {cfg:#x} '
            f'(down complete {cfg >> 15 & 1}, up complete {cfg >> 16 & 1}), MISC {misc:#x} (clamp {misc & 1})')


def main():
    b = open(sys.argv[1], 'rb').read()
    if len(b) != RUN_BYTES + KGR_BYTES + KGX_BYTES:
        raise SystemExit(f'expected {RUN_BYTES + KGR_BYTES + KGX_BYTES} bytes, got {len(b)}')
    r = struct.unpack_from('<32I', b, 0)
    if r[0] != 0x3146474b or r[1] != 1 or r[2] != RUN_BYTES:
        raise SystemExit(f'not a KGF1 schema 1 engine record: magic={r[0]:#x} schema={r[1]} bytes={r[2]}')
    h0 = RUN_BYTES
    h = struct.unpack_from('<4I', b, h0)
    if h[0] != 0x3152474b or h[1] != 1 or h[2] != KGR_BYTES:
        raise SystemExit(f'not a KGR1 schema 1 record: magic={h[0]:#x} schema={h[1]} bytes={h[2]}')
    x0 = RUN_BYTES + KGR_BYTES
    d = dict(zip(DETAIL_FIELDS, struct.unpack_from('<44I', b, x0)))
    if d['magic'] != 0x3158474b or d['schema'] != 1 or d['bytes'] != KGX_BYTES:
        raise SystemExit(f'not a KGX1 schema 1 record: magic={d["magic"]:#x} schema={d["schema"]} bytes={d["bytes"]}')
    (epoch, elapsed, hang_us, gdsc_us, t0, t1, t2, t3, a0, a1, a2, reset_us) = struct.unpack_from('<12Q', b, x0 + 176)
    print(f'GPUGXOFF: result={err(d["result"])} phase={name(PHASES, d["phase"])} reason={name(REASONS, d["reason"])} '
          f'error={err(d["error"])} touched={d["touched"]} quarantined={d["quarantined"]} hang_ms={hang_us / 1000:.1f} '
          f'elapsed_ms={elapsed / 1000:.1f}')

    o = h0 + 240
    x = dict(zip(ROUND_FIELDS, struct.unpack_from(f'<{len(ROUND_FIELDS)}I', b, o)))
    detect = struct.unpack_from('<Q', b, o + 224)[0]
    print(f'\nhang round: phase={name(ROUND_PHASES, x["phase"])} reason={name(ROUND_REASONS, x["reason"])} '
          f'error={err(x["error"])}')
    _, _, latency, throughput, _ = struct.unpack_from('<5Q', b, 128)
    print(f'  engine: phase={name(RUN_PHASES, r[4])} reason={name(RUN_REASONS, r[5])} fences {r[12]}..{r[13]} '
          f'retired={r[14]} thread=started {r[22]}, stopped {r[23]}, error {err(r[24])} spi_disabled={r[29]}')
    print(f'  from ring word {x["start"]}, fence {x["first"]}: {x["good_retired"]} fences retired, proof word '
          f'{word(x["proof_word"])}; batch ring words {x["batch_start"]}..{x["batch_end"]}, fences '
          f'{x["bad_sequence"]}..{x["last_sequence"]}')
    print(f'  verdict: {err(x["verdict"])} by the {name(BY, x["detected_by"])} after {detect / 1000:.1f} ms; at it '
          f'fence={x["fence_at_verdict"]} shadow={x["shadow_at_verdict"]} after={word(x["after"])} '
          f'wait word={word(x["wait_word"])}')
    print(f'  stop: thread stopped={x["thread_stopped"]} error={err(x["thread_error"])} spi_disabled={x["spi_disabled"]} '
          f'gic pending={x["gic_pending"]} active={x["gic_active"]}')
    for n, s in enumerate(['acked', 'settled']):
        print(f'  CP {s:<8} {sample(b, o + 304 + 64 * (n + 1))}')

    print('\nsteps:')
    print(f'  1. CP_SQE_CNTL 3, read back {d["sqe_readback"]:#x}')
    print(f'  2. keepalive was {d["keepalive_before"]:#x}' + (', written 0' if d['keepalive_written'] else ', left') +
          f'; GMU interrupt mask: {err(d["irq_result"])}')
    print(f'  3. RSCC TCS idle: polls {d["tcs_p0"]},{d["tcs_p1"]},{d["tcs_p2"]},{d["tcs_p3"]}, us {t0},{t1},{t2},{t3}, '
          f'last {d["tcs_l0"]:#x},{d["tcs_l1"]:#x},{d["tcs_l2"]:#x},{d["tcs_l3"]:#x}; timeouts {d["tcs_timeouts"]}')
    print(f'  4. AHB fence control was {d["fence_ctrl_before"]:#x}; status cleared, control 0')
    print(f'  5. CM3_SYSRESET 1, read back {d["cm3_readback"]:#x}')
    print(f'  6. GBIF acknowledges (GX side, client, arbiter): polls {d["ack_p0"]},{d["ack_p1"]},{d["ack_p2"]}, '
          f'us {a0},{a1},{a2}, last {d["ack_l0"]:#x},{d["ack_l1"]:#x},{d["ack_l2"]:#x}')
    print(f'  7. RBBM_SW_RESET_CMD 1, read back {d["reset_readback"]:#x}, held {reset_us} us')
    print(f'  8. GX_GDSCR {d["gdscr_before"]:#x} -> {d["gdscr_written"]:#x}; CFG {d["gdsc_cfg"]:#x} after '
          f'{d["gdsc_polls"]} polls, {gdsc_us} us; MISC {d["misc_before"]:#x} -> {d["misc_written"]:#x}, read back '
          f'{d["misc_readback"]:#x}')
    print(f'  accesses: GX {d["gx_reads"]} reads {d["gx_writes"]} stores; CX {d["cx_reads"]} reads {d["cx_writes"]} '
          f'stores; GX gate refusals {d["gx_refused"]}')

    print('\nGX side:')
    for n in range(5):
        g = dict(zip(GX_FIELDS, struct.unpack_from('<12I', b, x0 + 912 + 48 * n)))
        if not g['reads'] and not g['error']:
            continue
        print(f'  {GX_NAMES[n]}: RBBM_STATUS={g["rbbm_status"]:#x} CP_SQE_CNTL={g["sqe_cntl"]:#x} rptr={g["rptr"]} '
              f'wptr={g["wptr"]} RBBM_GBIF_HALT={g["rbbm_gbif_halt"]:#x} ack={g["rbbm_gbif_ack"]:#x} '
              f'GBIF_HALT={g["gbif_halt"]:#x} ack={g["gbif_ack"]:#x} SW_RESET={g["sw_reset"]:#x} reads={g["reads"]}'
              + (f' error={err(g["error"])}' if g['error'] else ''))

    print('\nCX side:')
    for n in range(5):
        base = x0 + 272 + 128 * n
        c = dict(zip(CX_FIELDS, struct.unpack_from('<30I', b, base)))
        at = struct.unpack_from('<Q', b, base + 120)[0]
        if not c['reads'] and not c['error']:
            continue
        print(f'  {CX_NAMES[n]} at {at / 1000:.1f} ms' + (f' error={err(c["error"])}' if c['error'] else '') + ':')
        print(f'    {gdsc(c["gx_gdscr"], c["gx_cfg"], c["gx_misc"])}')
        print(f'    CX_GDSCR {c["cx_gdscr"]:#x} HW_CTRL {c["cx_hw_ctrl"]:#x}; SPTPRAC {c["sptprac"]:#x} (GX headswitch '
              f'off {c["sptprac"] >> 6 & 1}, clock off {c["sptprac"] >> 7 & 1}); RPMH_POWER_STATE {c["rpmh_state"]:#x}; '
              f'CM3_SYSRESET {c["cm3_reset"]:#x}; keepalive {c["keepalive"]:#x}')
        print(f'    HFI_CTRL_STATUS {c["hfi_status"]:#x}; GMU2HOST info {c["g2h_info"]:#x} mask {c["g2h_mask"]:#x}; '
              f'AO status {c["ao_status"]:#x} ({bits(c["ao_status"], AO_BITS)}) mask {c["ao_mask"]:#x}')
        print(f'    CX_BUSY {c["cx_busy"]:#x} (GPU busy {c["cx_busy"] >> 23 & 1}, CX/GX/CP busy {c["cx_busy"] >> 30 & 1}) '
              f'BUSY2 {c["cx_busy2"]:#x}; AHB fence control {c["fence_ctrl"]:#x} range1 {c["fence_range1"]:#x} status '
              f'{c["fence_status"]:#x}')
        print(f'    RSCC control req {c["rscc_req"]:#x} ack {c["rscc_ack"]:#x}; RSC_STATUS0 {c["rsc_status0"]:#x} '
              f'SEQ_BUSY {c["seq_busy"]:#x}; TCS {c["tcs0"]:#x},{c["tcs1"]:#x},{c["tcs2"]:#x},{c["tcs3"]:#x}')


if __name__ == '__main__':
    main()
