#!/usr/bin/env python3
"""Decode GPURESET's record, capture source 58 (kebab 0064: KGF1 + KGC1 as GPUCLIENT's, 2,600 B; KGZ1,
976 B; then the last recovery's power-off, KGX1, 1,152 B, and power-on, KGY1, 2,176 B; 6,904 B in all.
kebab 0065, KGZ1 schema 2: 1,040 B, 6,968 B in all).

Stage 2 step 8, recovery in the driver. The user client's core runs with recovery on: the call that
takes a watchdog's or a fault's verdict in power-cycles the GPU (0062's power-off, 0063b's power-on to
the secure exit), restarts the engine, and tells the client whose table was installed (faults + 1, its
lost fences and later calls refused); the others carry on. The script: A hangs (CP_WAIT_REG_MEM on a
word only the CPU writes) with A3 behind it; B submits through recovery 1; A is told and closes; C opens
in A's slot and faults (CP_MEM_TO_MEM from an address it has not mapped): recovery 2 acknowledges CB1's
FSR; B submits 1,000 times; everyone closes.

Schema 2 (kebab 0065, the code review's fixes) adds, after B's rounds: an allocation past B's lowered pin
limit, which must be refused; and B3, a job longer than the watchdog's time that keeps moving (four
CP_WAIT_REG_MEMs the CPU releases 200 ms apart), which copies a word the CPU wrote into an import without
cleaning it and writes a word into the import that the CPU had read into its cache. It must retire with
no recovery and both words right. Then the run's counts: the watchdog's CP moves, late deliveries, the
core's own verdicts, import flushes, pin refusals.

The core's counters and call log are printed as kebab-gpuclient-read.py prints GPUCLIENT's; the last
power-off and power-on by kebab-gpucycle-read.py (from a temporary record whose GPUCYCLE-only parts,
the hang round and the fence runs, are empty).

usage: kebab-gpureset-read.py s58-a0.bin
"""
import importlib.util
import os
import struct
import sys
import tempfile

RUN_BYTES, KGC_BYTES, KGX_BYTES, KGY_BYTES = 1344, 1256, 1152, 2176
KGZ_BYTES = {1: 976, 2: 1040}           # by schema
KGR_BYTES = 2880
PHASES = {1: ['empty', 'checked', 'running', 'baseline', 'recovery 1', 'A told', 'A closed', 'recovery 2',
              'rounds', 'closed', 'stopped', 'done'],
          2: ['empty', 'checked', 'running', 'baseline', 'recovery 1', 'A told', 'A closed', 'recovery 2',
              'rounds', 'B3', 'closed', 'stopped', 'done']}
REASONS = ['none', 'state', 'access', 'table', 'leaves', 'step', 'words', 'core', 'recoveries', 'stop', 'close',
           'record', 'register']
EVENT_REASONS = ['none', 'limit', 'stop', 'FSR acknowledge', 'mask', 'state before the power-off', 'power-off',
                 'fence page', 'blame', 'power-on', 'APRIV/TTBR0 check', 'CP_ME_INIT sequence', 'engine start']
GXOFF_REASONS = ['none', 'state', 'map', 'round', 'SQE halt', 'keepalive', 'GMU interrupt', 'TCS', 'AHB fence',
                 'CM3', 'GBIF', 'reset', 'GDSC', 'clamp', 'final', 'gate', 'store']
CYCLE_REASONS = ['none', 'state', 'map', 'down', 'off', 'queues', 'TCM', 'GMU interrupt', 'owner', 'RSC', 'table',
                 'FW init', 'HFI init', 'HFI', 'OOB', 'GX up', 'clamp', 'CP state', 'hw', 'SQE image', 'program',
                 'SQE', 'init', 'secure', 'final', 'dead', 'gate', 'RSC sleep']
BY = ['none', 'watchdog', 'service', 'core']     # core: kebab 0065, a core step's own GPU error
ERRNO = {0: '0', 2: 'ENOENT', 5: 'EIO', 11: '11 (power)', 12: 'ENOMEM', 13: '13 (foreign)', 14: 'EFAULT',
         16: 'EBUSY', 22: 'EINVAL', 37: 'EALREADY', 45: 'ENOTSUP', 60: 'ETIMEDOUT', 95: '95 (refused)'}
IORETURN = {0: 'Success', 0xe00002bc: 'Error', 0xe00002ca: 'IOError', 0xe00002d6: 'Timeout',
            0xe00002d8: 'NotReady', 0xe00002c2: 'BadArgument', 0xe00002bd: 'NoMemory'}
MARK = 0xa65c0000
U32 = ('magic schema bytes result phase reason failed_step touched quarantined resets refused calls '
       'a1_wait a2_wait a3_wait a_faults a_late_submit a_late_alloc a1_word a3_word a3_after_release b1_word '
       'b2_submit b2_wait b2_word b_faults c1_word c2_wait c_faults c2_land c2_after b_faults_end rounds '
       'rounds_bad rounds_first_bad rounds_value spaces_freed bos_freed bos_kept installed_end rounds_waits').split()
FENCES = 'a1 a2 a3 b1 b2 c1 c2 rounds'.split()
TIMES = 'b2_us c2_us rounds_us elapsed_us'.split()
LONG32 = ('long_wait long_copy long_dst long_dst_seen long_resets long_moves pin_alloc pin_refused cp_moves '
          'late_deliveries core_verdicts import_flushes').split()
LONG_WAITS, LONG_GAP_MS = 4, 200
EVENT32 = ('verdict by guilty done reason error lost thread_error submitted retired fence shadow init_sequence '
           'zap_end apriv mask_error gfsr fsr_before fsr_written fsr_after down_reason down_error up_reason '
           'up_error').split()
EVENT64 = 'lost_first lost_last ttbr0 far at_us stop_us down_us up_us total_us'.split()
FSR_BITS = {1: 'TF', 2: 'AFF', 3: 'PF', 4: 'EF', 5: 'TLBMCF', 6: 'TLBLKF', 7: 'ASF', 8: 'UUT', 30: 'SS',
            31: 'MULTI'}
SLOT = {0: 'none', 1: 'slot 0 (A, then C)', 2: 'slot 1 (B)'}
ROUNDS, UNMAPPED = 1000, 0x20000000


def err(v):
    return ERRNO.get(v, str(v))


def ior(v):
    return IORETURN.get(v, f'{v:#x}')


def name(table, v):
    return table[v] if v < len(table) else str(v)


def fsr(v):
    bits = [n for b, n in FSR_BITS.items() if v >> b & 1]
    return f'{v:#x}' + (f' ({"+".join(bits)})' if bits else '')


def mark(c, n):
    return MARK | c << 8 | n


def word(v, want):
    return f'{v:#x}' + ('' if v == want else f' (expected {want:#x})')


def load(script, tag):
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location(tag, os.path.join(here, script))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_reader(script, record, tag):
    """Run a sibling reader's main() on a record, from a temporary file."""
    module = load(script, tag)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, tag + '.bin')
        with open(path, 'wb') as f:
            f.write(record)
        argv, sys.argv = sys.argv, [script, path]
        try:
            module.main()
        except SystemExit as e:
            print(f'  ({script}: {e})')
        finally:
            sys.argv = argv


def core(b):
    """The core's counters and call log (GPUCLIENT's layout, kebab-gpuclient-read.py's offsets)"""
    c = load('kebab-gpuclient-read.py', 'gpuclient')
    run = struct.unpack_from('<32I', b, 0)
    o = RUN_BYTES
    d = struct.unpack_from('<20I', b, o)
    registered, apriv, s2cr0, sctlr1 = d[10], d[16], d[17], d[18]
    k_ring, k_sqe, k_fence, c_ring, c_sqe, c_fence = struct.unpack_from('<6Q', b, o + 80)
    (opened, freed, kept, switches, switch_polls, idle_polls, unmap_polls, tlbi, bos, bos_freed, bos_kept,
     imports, mapped, unmapped, table_pages, deferred, submissions, ring_waits, inflight, core_refused) = \
        struct.unpack_from('<20I', b, o + 128)
    calls, refused, probes, tunnelled, cpu_bytes, log_count, mask_error, sqe_pages = \
        struct.unpack_from('<8I', b, o + 376)
    rr = run[5]
    print(f'engine: reason={name(c.RUN_REASONS, rr)} (the first verdict\'s; each recovery restarts it) '
          f'retired={run[14]} submitted={run[13]} deliveries={run[16]} stray={run[26]} '
          f'thread=started {run[22]}, stopped {run[23]}, error {err(run[24])}; close: mask_error={mask_error} '
          f'mask_restored={run[28]} spi_disabled={run[29]}')
    print(f'registered={registered} CP_APRIV_CNTL={apriv:#x} S2CR0={s2cr0:#x} CB1 SCTLR={sctlr1:#x}')
    print(f'kernel table: ring {c.leaf_text(k_ring)}; SQE {c.leaf_text(k_sqe)}; fence {c.leaf_text(k_fence)}')
    print(f'client tables: ring {c.leaf_text(c_ring)}; SQE {c.leaf_text(c_sqe)} ({sqe_pages} pages); '
          f'fence {c.leaf_text(c_fence)}')
    print(f'spaces: opened={opened} freed={freed} kept={kept} switches={switches} tlbi={tlbi} '
          f'(polls: switch {switch_polls}, unmap {unmap_polls}; idle samples {idle_polls})')
    print(f'objects: allocated={bos} freed={bos_freed} kept={bos_kept} deferred={deferred} pages '
          f'mapped={mapped} unmapped={unmapped} table pages={table_pages} core refused={core_refused}')
    print(f'submissions={submissions} ring_waits={ring_waits} inflight_max={inflight}; calls={calls} '
          f'refused={refused} probes={probes} tunnelled={tunnelled}')
    bad = 0
    for i in range(min(log_count, c.LOG)):
        step, conn, method, flags, res = struct.unpack_from('<4BI', b, o + 488 + 8 * i)
        ok = flags & 1
        bad += not ok
        print(f'  {i:2}: step {step:2} {c.CONNS.get(conn, conn)} {c.METHODS.get(method, method):16} '
              f'{c.ioreturn(res):12}{"" if ok else "  <- not as expected"}')
    print(f'calls logged: {log_count} (the rounds are not), not as expected: {bad}')


def main():
    b = open(sys.argv[1], 'rb').read()
    z0 = RUN_BYTES + KGC_BYTES
    if len(b) < z0 + 12:
        raise SystemExit(f'too short: {len(b)} bytes')
    schema = struct.unpack_from('<I', b, z0 + 4)[0]
    if schema not in KGZ_BYTES:
        raise SystemExit(f'KGZ1 schema {schema}: this reader knows schemas 1 and 2')
    kgz = KGZ_BYTES[schema]
    total = RUN_BYTES + KGC_BYTES + kgz + KGX_BYTES + KGY_BYTES
    if len(b) != total:
        raise SystemExit(f'expected {total} bytes for KGZ1 schema {schema}, got {len(b)}')
    x0, y0 = z0 + kgz, z0 + kgz + KGX_BYTES
    for off, magic, size, tag in ((0, 0x3146474b, RUN_BYTES, 'KGF1'), (RUN_BYTES, 0x3143474b, KGC_BYTES, 'KGC1'),
                                  (z0, 0x315a474b, kgz, 'KGZ1'), (x0, 0x3158474b, KGX_BYTES, 'KGX1'),
                                  (y0, 0x3159474b, KGY_BYTES, 'KGY1')):
        m, s, n = struct.unpack_from('<3I', b, off)
        if m != magic or n != size:
            raise SystemExit(f'not a {tag} record at {off}: magic={m:#x} schema={s} bytes={n}')
    z = dict(zip(U32, struct.unpack_from(f'<{len(U32)}I', b, z0)))
    f = dict(zip(FENCES, struct.unpack_from('<8Q', b, z0 + 176)))
    t = dict(zip(TIMES, struct.unpack_from('<4Q', b, z0 + 240)))

    print(f'GPURESET (KGZ1 schema {schema}): result={err(z["result"])} phase={name(PHASES[schema], z["phase"])} '
          f'reason={name(REASONS, z["reason"])} '
          f'failed_step={z["failed_step"]} touched={z["touched"]} quarantined={z["quarantined"]} '
          f'recoveries={z["resets"]} refused={z["refused"]} elapsed_ms={t["elapsed_us"] / 1000:.1f}')
    for n in range(min(z['resets'], 4)):
        e0 = z0 + 272 + 176 * n
        e = dict(zip(EVENT32, struct.unpack_from('<24I', b, e0)))
        e.update(zip(EVENT64, struct.unpack_from('<9Q', b, e0 + 96)))
        rbbm = struct.unpack_from('<I', b, e0 + 168)[0]
        print(f'\nrecovery {n + 1}: {"done" if e["done"] else "FAILED"}' +
              ('' if e['done'] else f' at {name(EVENT_REASONS, e["reason"])}, {err(e["error"])}') +
              f'; at {e["at_us"] / 1000:.1f} ms into the run')
        print(f'  verdict {err(e["verdict"])} by the {name(BY, e["by"])}; installed: {SLOT.get(e["guilty"], e["guilty"])}; '
              f'engine thread error {err(e["thread_error"])}')
        print(f'  engine at the verdict: submitted {e["submitted"]}, retired {e["retired"]}; fence page with GX off '
              f'{e["fence"]} (RPTR shadow {e["shadow"]}); lost {e["lost"]}'
              + (f' ({e["lost_first"]}..{e["lost_last"]})' if e['lost'] and e['lost_first'] else ''))
        print(f'  bank 1: GFSR {e["gfsr"]:#x}; FSR {fsr(e["fsr_before"])}, written {e["fsr_written"]:#x}, after '
              f'{fsr(e["fsr_after"])}; FAR {e["far"]:#x}; TTBR0 root {e["ttbr0"] & 0xfffffffff000:#x} ASID '
              f'{e["ttbr0"] >> 48}')
        print(f'  mask: error {err(e["mask_error"])}, RBBM_INT_0_STATUS once masked {rbbm:#x}')
        print(f'  power-off: {name(GXOFF_REASONS, e["down_reason"])} {err(e["down_error"])}; power-on: '
              f'{name(CYCLE_REASONS, e["up_reason"])} {err(e["up_error"])}; CP_ME_INIT fence {e["init_sequence"]}, '
              f'secure exit ring end {e["zap_end"]}; APRIV after {e["apriv"]:#x}')
        print(f'  times (ms): stop and acknowledge {e["stop_us"] / 1000:.2f}, power-off {e["down_us"] / 1000:.1f}, '
              f'power-on {e["up_us"] / 1000:.1f}, in all {e["total_us"] / 1000:.1f}')

    print('\nA (hung):')
    print(f'  A1 fence {f["a1"]}: wait {ior(z["a1_wait"])}, word {word(z["a1_word"], mark(2, 1))}')
    print(f'  A2 fence {f["a2"]} (CP_WAIT_REG_MEM): wait {ior(z["a2_wait"])}; A3 fence {f["a3"]}: wait '
          f'{ior(z["a3_wait"])}, word {word(z["a3_word"], 0)}')
    print(f'  faults {z["a_faults"]}; a new submission {ior(z["a_late_submit"])}, a new object '
          f'{ior(z["a_late_alloc"])}; A2\'s word released by the CPU: A3\'s word after {word(z["a3_after_release"], 0)}')
    print('B (innocent):')
    print(f'  B1 fence {f["b1"]}: {word(z["b1_word"], mark(3, 1))}; B2 fence {f["b2"]}, submitted through recovery 1 '
          f'in {t["b2_us"] / 1000:.1f} ms: wait {ior(z["b2_wait"])}, word {word(z["b2_word"], mark(3, 2))}'
          + (f'; submission {ior(z["b2_submit"])}' if z['b2_submit'] else ''))
    print(f'  faults {z["b_faults"]} then {z["b_faults_end"]}; {z["rounds"]} of {ROUNDS} rounds in '
          f'{t["rounds_us"] / 1000:.1f} ms (ring waits {z["rounds_waits"]}), last fence {f["rounds"]}; words wrong '
          f'{z["rounds_bad"]}' + (f' (first {z["rounds_first_bad"]}: {z["rounds_value"]:#x})' if z['rounds_bad'] else ''))
    print('C (in A\'s slot, faults):')
    print(f'  C1 fence {f["c1"]}: {word(z["c1_word"], mark(1, 1))}; C2 fence {f["c2"]} (CP_MEM_TO_MEM from '
          f'{UNMAPPED:#x}): wait {ior(z["c2_wait"])} after {t["c2_us"] / 1000:.1f} ms; faults {z["c_faults"]}; landing '
          f'{word(z["c2_land"], 0)}, the write after it {word(z["c2_after"], 0)}')
    if schema >= 2:
        g = dict(zip(LONG32, struct.unpack_from(f'<{len(LONG32)}I', b, z0 + 976)))
        fence_long, long_us = struct.unpack_from('<2Q', b, z0 + 976 + 4 * len(LONG32))
        print('B\'s pin limit and B3 (kebab 0065):')
        print(f'  an allocation past the lowered limit: {ior(g["pin_alloc"])}{"" if g["pin_alloc"] == 0xe00002bd else " (expected NoMemory)"}; '
              f'pin refusals in the run {g["pin_refused"]}')
        print(f'  B3 fence {fence_long}: {LONG_WAITS} waits the CPU released {LONG_GAP_MS} ms apart; wait '
              f'{ior(g["long_wait"])} after {long_us / 1000:.1f} ms; recoveries during it {g["long_resets"]}, '
              f'the watchdog saw the CP move {g["long_moves"]} times')
        print(f'  the import\'s word as the GPU read it {word(g["long_copy"], mark(3, 6))}; the GPU\'s word in the '
              f'import as the CPU read it after the wait {word(g["long_dst"], mark(3, 7))}, while B3 ran '
              f'{word(g["long_dst_seen"], 0)}')
        print(f'  the run\'s counts: CP moves {g["cp_moves"]}, late deliveries {g["late_deliveries"]}, core verdicts '
              f'{g["core_verdicts"]}, import flushes {g["import_flushes"]}')
    print(f'end: spaces freed {z["spaces_freed"]}, objects freed {z["bos_freed"]} kept {z["bos_kept"]}, installed '
          f'{SLOT.get(z["installed_end"], z["installed_end"])}; calls {z["calls"]}')

    print('\n--- the core ---')
    core(b)
    if z['resets']:
        print('\n--- the last recovery\'s power-off and power-on (kebab-gpucycle-read.py; its hang round, fence runs '
              'and abandoned wait are GPUCYCLE\'s: empty here) ---')
        empty_run = struct.pack('<3I', 0x3146474b, 1, RUN_BYTES) + bytes(RUN_BYTES - 12)
        empty_kgr = struct.pack('<3I', 0x3152474b, 1, KGR_BYTES) + bytes(KGR_BYTES - 12)
        run_reader('kebab-gpucycle-read.py', empty_run + empty_kgr + b[x0:y0] + empty_run + b[y0:], 'gpucycle')


if __name__ == '__main__':
    main()
