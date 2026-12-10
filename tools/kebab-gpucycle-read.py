#!/usr/bin/env python3
"""Decode GPUCYCLE's record, capture source 57 (kebab 0063: 0062's power-off record, KGF1 + KGR1 + KGX1,
5,376 B; then GPUFENCE's KGF1 for the run after the power-on, 1,344 B; then KGY1, 2,176 B; 8,896 B in
all). KGY1 schema 1 is run 90's; schema 2 (0063b, run 91 on) adds the RSC's sleep at the end of the
power-off (Linux's a6xx_rpmh_stop()) in words that were unused in schema 1.

Stage 2 step 7, second attempt, second half: a full GPU power cycle. 0062's power-off runs again on a
hung CP (GX off, clamped, the CM3 held); then the GMU cold boot (TCM reload and check, the GMU
interrupt re-armed by its owner, the RSC woken, the init table, the CM3 released, CM3_FW_INIT_RESULT,
HFI_CTRL_INIT), the five HFI messages at sequence 6..10, OOB GPU_SET (the GMU powers GX up), GPUCP's
register table, the SQE started, CP_ME_INIT, CP_SET_SECURE_MODE 0, then GPUFENCE's fences.

The power-off part is printed by kebab-gpugxoff-read.py and the fence run by kebab-gpufence-read.py,
from temporary copies of their parts.

usage: kebab-gpucycle-read.py s57-a0.bin
"""
import importlib.util
import os
import struct
import sys
import tempfile

DOWN_BYTES, FENCE_BYTES, KGY_BYTES = 5376, 1344, 2176
PHASES = ['empty', 'checked', 'down', 'off', 'TCM', 'GMU interrupt', 'RSC', 'FW', 'HFI init', 'HFI', 'GX on',
          'hw table', 'SQE', 'CP_ME_INIT', 'secure exit', 'final', 'dead wait', 'done']
REASONS = ['none', 'state', 'map', 'down', 'off', 'queues', 'TCM', 'GMU interrupt', 'owner', 'RSC', 'table',
           'FW init', 'HFI init', 'HFI', 'OOB', 'GX up', 'clamp', 'CP state', 'hw', 'SQE image', 'program', 'SQE',
           'init', 'secure', 'final', 'dead', 'gate', 'RSC sleep']
ERRNO = {0: '0', 5: 'EIO', 11: '11 (power)', 12: 'ENOMEM', 13: '13 (foreign)', 14: 'EFAULT', 16: 'EBUSY',
         22: 'EINVAL', 45: 'ENOTSUP', 60: 'ETIMEDOUT', 89: 'ECANCELED', 95: '95 (refused)', 110: 'ETIMEDOUT'}
U32 = ('magic schema bytes result phase reason error touched quarantined gx_refused gx_reads gx_writes '
       'cx_reads cx_writes shared_reads shared_writes q_read0 q_read1 q_read2 q_write0 q_write1 q_write2 '
       'debug_read_written table_checked tcm_written tcm_checked tcm_mismatches tcm_first_bad tcm_crc '
       'tcm_bad_value general7_before general7_after irq_result owner_error rscc_ack_before rscc_ack rscc_polls '
       'seq_busy seq_polls rscc_req_after fw_init_zero pwr_cfg_before pwr_cfg_after hfi_status_held '
       'fw_init_result fw_init_polls hfi_status_fw hfi_status hfi_polls sequence_next returned_version cm3_after '
       'oob_info_before oob_info_ack oob_polls oob_info_after up_gdscr up_cfg up_misc up_sptprac gbif_before '
       'rbbm_gbif_before gbif_cleared hw_writes spt_before spt_after clock_cntl_after sqe_image_ok').split()
RING = ('rb_cntl sqe_base rptr_programmed rptr_again wptr_programmed sqe_started init_sequence init_end '
        'init_polls zap_at zap_end zap_value zap_slot_before zap_slot zap_polls final_error').split()
TAIL = 'dead_polls dead_after dead_wait_word stray end_fence end_wptr reserved'.split()
U64 = ('epoch elapsed_us down_us off_us tcm_us rscc_us fw_init_us hfi_init_us oob_us hw_us init_us zap_us '
       'up_us final_us gic_delivered sleep_us').split()
MESSAGE = ('header size response_header response_request response_error response_word3 cmd_before cmd_after '
           'response_before response_after polls acked').split()
MESSAGE_NAMES = ['version', 'PERF table', 'BW table', 'CORE_FW_START', 'DCVS table']
RAW = ('RBBM_STATUS RBBM_STATUS3 RBBM_INT_0_STATUS RBBM_INT_0_MASK CP_SQE_CNTL CP_RB_RPTR CP_RB_WPTR CP_HW_FAULT '
       'CP_INTERRUPT_STATUS CP_PROTECT_STATUS SQE_INSTR_BASE_LO SQE_INSTR_BASE_HI CP_APRIV_CNTL CP_RB_CNTL '
       'RB_BASE_LO RB_BASE_HI RB_RPTR_ADDR_LO RB_RPTR_ADDR_HI GBIF_HALT RBBM_GBIF_HALT TSB_CNTL '
       'TSB_TRUSTED_SIZE').split()
SLEEP = 'status_before req_before status_asleep polls ack req_after status_after status_awake'.split()
CX_FIELDS = ('gx_gdscr gx_cfg gx_misc cx_gdscr cx_hw_ctrl sptprac rpmh_state cm3_reset keepalive hfi_status '
             'g2h_info g2h_mask ao_status ao_mask cx_busy cx_busy2 fence_ctrl fence_range1 fence_status '
             'rscc_req rscc_ack rsc_status0 seq_busy valid tcs0 tcs1 tcs2 tcs3 error reads').split()
CX_NAMES = ['off (before the power-on)', 'fw (the CM3 running)', 'hfi (the messages acknowledged)',
            'up (GX powered by the GMU)', 'cp (the CP programmed)', 'end']
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
SAMPLE_NAMES = ['programmed', 'started', 'init', 'secure', 'end']


def err(v):
    return ERRNO.get(v, str(v))


def name(table, v):
    return table[v] if v < len(table) else str(v)


def gdsc(g, cfg, misc):
    return (f'GX_GDSCR {g:#x} ({"powered" if g >> 31 else "unpowered"}, SW_COLLAPSE {g & 1}), CFG {cfg:#x} '
            f'(down complete {cfg >> 15 & 1}, up complete {cfg >> 16 & 1}), MISC {misc:#x} (clamp {misc & 1})')


def sibling(script, part, tag):
    """Run a sibling reader on one part of the record, from a temporary file."""
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location(tag, os.path.join(here, script))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, tag + '.bin')
        with open(path, 'wb') as f:
            f.write(part)
        argv, sys.argv = sys.argv, [script, path]
        try:
            module.main()
        except SystemExit as e:
            print(f'  ({script}: {e})')
        finally:
            sys.argv = argv


def main():
    b = open(sys.argv[1], 'rb').read()
    if len(b) != DOWN_BYTES + FENCE_BYTES + KGY_BYTES:
        raise SystemExit(f'expected {DOWN_BYTES + FENCE_BYTES + KGY_BYTES} bytes, got {len(b)}')
    y0 = DOWN_BYTES + FENCE_BYTES
    d = dict(zip(U32, struct.unpack_from(f'<{len(U32)}I', b, y0)))
    if d['magic'] != 0x3159474b or d['schema'] not in (1, 2) or d['bytes'] != KGY_BYTES:
        raise SystemExit(f'not a KGY1 schema 1 or 2 record: magic={d["magic"]:#x} schema={d["schema"]} bytes={d["bytes"]}')
    raw_before = struct.unpack_from('<22I', b, y0 + 4 * 68)
    sleep = dict(zip(SLEEP, struct.unpack_from('<8I', b, y0 + 4 * 90)))
    d.update(zip(RING, struct.unpack_from(f'<{len(RING)}I', b, y0 + 4 * 112)))
    init = struct.unpack_from('<16I', b, y0 + 4 * 128)
    zap = struct.unpack_from('<9I', b, y0 + 4 * 144)
    d.update(zip(TAIL, struct.unpack_from(f'<{len(TAIL)}I', b, y0 + 4 * 153)))
    t = dict(zip(U64, struct.unpack_from(f'<{len(U64)}Q', b, y0 + 640)))

    print(f'GPUCYCLE: result={err(d["result"])} phase={name(PHASES, d["phase"])} reason={name(REASONS, d["reason"])} '
          f'error={err(d["error"])} touched={d["touched"]} quarantined={d["quarantined"]} '
          f'elapsed_ms={t["elapsed_us"] / 1000:.1f}')
    print(f'  times (ms): down {t["down_us"] / 1000:.1f}, off check {t["off_us"] / 1000:.1f}, TCM '
          f'{t["tcm_us"] / 1000:.1f}, RSC {t["rscc_us"] / 1000:.1f}, FW init {t["fw_init_us"] / 1000:.1f}, HFI init '
          f'{t["hfi_init_us"] / 1000:.1f}, OOB {t["oob_us"] / 1000:.1f}, hw table {t["hw_us"] / 1000:.1f}, CP_ME_INIT '
          f'{t["init_us"] / 1000:.1f}, secure exit {t["zap_us"] / 1000:.1f}; power-on in all {t["up_us"] / 1000:.1f}, '
          f'final run {t["final_us"] / 1000:.1f}')
    print(f'  accesses: GX {d["gx_reads"]} reads {d["gx_writes"]} stores, gate refusals {d["gx_refused"]}; CX '
          f'{d["cx_reads"]} reads {d["cx_writes"]} stores; HFI shared memory {d["shared_reads"]} reads '
          f'{d["shared_writes"]} stores')

    print('\npower-on steps:')
    print(f'  1. HFI queues before: read {d["q_read0"]},{d["q_read1"]},{d["q_read2"]} write {d["q_write0"]},'
          f'{d["q_write1"]},{d["q_write2"]}; debug read index written {d["debug_read_written"]}; table checked '
          f'{d["table_checked"]}')
    if d['schema'] >= 2:
        print(f'     RSC sleep: RSC_STATUS0 {sleep["status_before"]:#x}, REQ {sleep["req_before"]:#x} before; REQ 1, '
              f'RSC_STATUS0 {sleep["status_asleep"]:#x} after {sleep["polls"]} polls, ACK {sleep["ack"]:#x}; REQ 0, '
              f'read back {sleep["req_after"]:#x}, RSC_STATUS0 {sleep["status_after"]:#x}; {t["sleep_us"]} us')
    print(f'  2. TCM: {d["tcm_written"]} words written, {d["tcm_checked"]} checked, {d["tcm_mismatches"]} mismatches'
          + (f' (first at word {d["tcm_first_bad"]}, read {d["tcm_bad_value"]:#x})' if d['tcm_mismatches'] else '')
          + f'; crc {d["tcm_crc"]:#x}; GENERAL_7 {d["general7_before"]:#x} -> {d["general7_after"]:#x}')
    print(f'  3. GMU interrupt re-arm: {err(d["irq_result"])}; owner check {err(d["owner_error"])}')
    print(f'  4. RSC: ack {d["rscc_ack_before"]:#x} -> {d["rscc_ack"]:#x} after {d["rscc_polls"]} polls; SEQ_BUSY '
          f'{d["seq_busy"]:#x} after {d["seq_polls"]} polls; request after {d["rscc_req_after"]:#x}'
          + (f'; RSC_STATUS0 after {sleep["status_awake"]:#x}' if d['schema'] >= 2 else ''))
    print(f'  5. init table, FW_INIT zeroed {d["fw_init_zero"]}; PWR_CFG {d["pwr_cfg_before"]:#x} -> '
          f'{d["pwr_cfg_after"]:#x}; CM3 after {d["cm3_after"]:#x}; CM3_FW_INIT_RESULT {d["fw_init_result"]:#x} after '
          f'{d["fw_init_polls"]} polls')
    print(f'  6. HFI_CTRL_STATUS held {d["hfi_status_held"]:#x}, at FW {d["hfi_status_fw"]:#x}, after HFI_CTRL_INIT '
          f'{d["hfi_status"]:#x} ({d["hfi_polls"]} polls)')
    print(f'  7. messages (sequence next {d["sequence_next"]}, version returned {d["returned_version"]:#x}):')
    for n in range(5):
        m = dict(zip(MESSAGE, struct.unpack_from('<12I', b, y0 + 768 + 64 * n)))
        ack_us = struct.unpack_from('<Q', b, y0 + 768 + 64 * n + 48)[0]
        if not m['header']:
            continue
        print(f'     {MESSAGE_NAMES[n]:<14} header {m["header"]:#x} size {m["size"]}: acked {m["acked"]} after '
              f'{m["polls"]} polls, {ack_us} us; response header {m["response_header"]:#x} request '
              f'{m["response_request"]:#x} error {m["response_error"]:#x} word3 {m["response_word3"]:#x}; cmd queue '
              f'{m["cmd_before"]}->{m["cmd_after"]}, response queue {m["response_before"]}->{m["response_after"]}')
    print(f'  8. OOB GPU_SET: info before {d["oob_info_before"]:#x}, acknowledge {d["oob_info_ack"]:#x} after '
          f'{d["oob_polls"]} polls, after clear {d["oob_info_after"]:#x}')
    print(f'     GX up: {gdsc(d["up_gdscr"], d["up_cfg"], d["up_misc"])}; SPTPRAC {d["up_sptprac"]:#x}')
    print(f'  9. CP state: GBIF_HALT {d["gbif_before"]:#x}, RBBM_GBIF_HALT {d["rbbm_gbif_before"]:#x}, cleared '
          f'{d["gbif_cleared"]:#x}; SQE image matches {d["sqe_image_ok"]}')
    print('     ' + ' '.join(f'{n}={v:#x}' for n, v in zip(RAW, raw_before)))
    print(f' 10. hw table: {d["hw_writes"]} of 143 stores; SP clock {d["spt_before"]:#x} -> {d["spt_after"]:#x}; '
          f'RBBM_CLOCK_CNTL {d["clock_cntl_after"]:#x}')
    print(f' 11. ring: RB_CNTL {d["rb_cntl"]:#x}, SQE base {d["sqe_base"]:#x}, RPTR {d["rptr_programmed"]} again '
          f'{d["rptr_again"]}, WPTR {d["wptr_programmed"]}; SQE started {d["sqe_started"]}')
    print(f' 12. CP_ME_INIT: fence {d["init_sequence"]}, ring end {d["init_end"]}, {d["init_polls"]} polls; words '
          + ' '.join(f'{w:#x}' for w in init))
    print(f' 13. secure exit: ring {d["zap_at"]}..{d["zap_end"]}, value {d["zap_value"]:#x}, slot '
          f'{d["zap_slot_before"]:#x} -> {d["zap_slot"]:#x} after {d["zap_polls"]} polls; words '
          + ' '.join(f'{w:#x}' for w in zap))
    print(f' 14. final run: {err(d["final_error"])}; end fence {d["end_fence"]}, end WPTR {d["end_wptr"]}, stray '
          f'{d["stray"]}, GIC deliveries {t["gic_delivered"]}')
    print(f' 15. the abandoned wait: word {d["dead_wait_word"]:#x} after {d["dead_polls"]} polls, after '
          f'{d["dead_after"]:#x}')

    print('\nCX side:')
    for n in range(6):
        base = y0 + 1088 + 128 * n
        c = dict(zip(CX_FIELDS, struct.unpack_from('<30I', b, base)))
        at = struct.unpack_from('<Q', b, base + 120)[0]
        if not c['reads'] and not c['error']:
            continue
        print(f'  {CX_NAMES[n]} at {at / 1000:.1f} ms' + (f' error={err(c["error"])}' if c['error'] else '') + ':')
        print(f'    {gdsc(c["gx_gdscr"], c["gx_cfg"], c["gx_misc"])}')
        print(f'    CX_GDSCR {c["cx_gdscr"]:#x}; SPTPRAC {c["sptprac"]:#x}; RPMH_POWER_STATE {c["rpmh_state"]:#x}; '
              f'CM3_SYSRESET {c["cm3_reset"]:#x}; HFI_CTRL_STATUS {c["hfi_status"]:#x}; GMU2HOST info '
              f'{c["g2h_info"]:#x} mask {c["g2h_mask"]:#x}; AO status {c["ao_status"]:#x} mask {c["ao_mask"]:#x}')
        print(f'    CX_BUSY {c["cx_busy"]:#x}; AHB fence control {c["fence_ctrl"]:#x} status {c["fence_status"]:#x}; '
              f'RSCC req {c["rscc_req"]:#x} ack {c["rscc_ack"]:#x}; SEQ_BUSY {c["seq_busy"]:#x}')

    print('\nCP samples:')
    for n in range(5):
        v = struct.unpack_from('<16I', b, y0 + 1856 + 64 * n)
        print(f'  {SAMPLE_NAMES[n]:<10} ' + (' '.join(f'{k}={x:#x}' for k, x in zip(SAMPLE, v[:15])) if v[15]
                                            else '(not read)'))

    print('\n--- power-off (0062) ---')
    sibling('kebab-gpugxoff-read.py', b[:DOWN_BYTES], 'gxoff')
    print('\n--- fence run after the power-on ---')
    sibling('kebab-gpufence-read.py', b[DOWN_BYTES:y0], 'fence')


if __name__ == '__main__':
    main()
