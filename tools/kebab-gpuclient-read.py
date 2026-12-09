#!/usr/bin/env python3
"""Decode GPUCLIENT's record, capture source 53 (kebab 0059, KGF1 + KGC1 schema 1, 2,600 B).

Stage 2 step 5, the user client: three loopback connections through the decoder (houji's version 1
records plus SubmitBatch, tunnelled) and the A650 core, on GPUFENCE's engine from where GPUFAST left
the CP. C lives a whole life (objects, a command buffer, frees, close: its table gone, the kernel's
back). A and B use the same GPU addresses in their own tables and ASIDs; every change of client is a
table switch. Calls the decoder or core must refuse reach nothing. Then A's command buffer writes a
word of the fence page, which client tables map privileged-only: bank 1's permission fault, A told
(GetStatus faults 1), B not, and the GPU ends for the boot.

usage: kebab-gpuclient-read.py s53-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'running', 'C done', 'A/B done', 'refusals done', 'privilege done', 'stopped',
          'done']
REASONS = ['none', 'state', 'access', 'table', 'leaves', 'step', 'words', 'core', 'touched', 'privilege',
           'status', 'stop', 'close', 'record', 'register']
RUN_REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
               'status', 'stop', 'restore', 'final', 'profile', 'faulted']
BY = ['none', 'watchdog', 'service']
ERRNO = {0: '0', 2: 'ENOENT', 5: 'EIO', 11: '11 (power)', 12: 'ENOMEM', 14: 'EFAULT', 16: 'EBUSY',
         22: 'EINVAL', 45: 'ENOTSUP', 60: 'ETIMEDOUT', 95: '95'}
IORETURN = {0: 'Success', 0xe00002bc: 'Error', 0xe00002bd: 'NoMemory', 0xe00002be: 'NoResources',
            0xe00002c2: 'BadArgument', 0xe00002c7: 'Unsupported', 0xe00002ca: 'IOError', 0xe00002cd: 'NotOpen',
            0xe00002d5: 'Busy', 0xe00002d6: 'Timeout', 0xe00002d8: 'NotReady', 0xe00002db: 'NoSpace',
            0xe00002e2: 'NotPermitted'}
METHODS = {0: 'open', 1: 'Query', 2: 'BoAlloc', 3: 'BoMap', 4: 'BoFree', 5: 'Submit', 6: 'WaitFence',
           7: 'GetTimestamp', 8: 'GetStatus', 9: 'SetMetadata', 10: 'GetMetadata', 11: 'CreateQueue',
           12: 'CloseQueue', 13: 'BoCpuMap', 14: 'BoCpuUnmap', 15: 'GetDeviceInfo', 16: 'BoImport',
           17: 'SubmitBatch', 18: 'method 18', 32: 'close', 33: 'memory for token', 255: 'probe'}
CONNS = {1: 'C', 2: 'A', 3: 'B'}
FSR_BITS = {1: 'TF', 2: 'AFF', 3: 'PF', 4: 'EF', 5: 'TLBMCF', 6: 'TLBLKF', 7: 'ASF', 8: 'UUT', 30: 'SS',
            31: 'MULTI'}
GIC = 'group modifier enabled pending active edge priority valid'.split()
RUN_BYTES, DETAIL_BYTES, LOG = 1344, 1256, 96
PRIV_IOVA, BAD = 0x90020100, 0xbad0f00d


def mark(c, n):
    return 0xa65c0000 | c << 8 | n


def err(v):
    return ERRNO.get(v, str(v))


def ioreturn(v):
    return IORETURN.get(v, f'{v:#x}')


def fsr_text(v):
    bits = [name for bit, name in FSR_BITS.items() if v >> bit & 1]
    fmt = {1: 'short', 2: 'long'}.get(v >> 9 & 3)
    return ('+'.join(bits) if bits else 'no fault') + (f', format {fmt}' if fmt else '')


def fsynr0_text(v):
    return (f'level {v & 3}, {"write" if v >> 4 & 1 else "read"}, '
            f'{"privileged" if v >> 5 & 1 else "unprivileged"}' + (', walk' if v >> 10 & 1 else ''))


def leaf_text(v):
    if not v & 1:
        return 'none'
    ap = ('unprivileged too' if v >> 6 & 1 else 'privileged only') + (', read-only' if v >> 7 & 1 else ', writable')
    xn = ', never executable' if v >> 53 & 3 else ''
    return f'{v:#x} ({ap}{xn})'


def word(v, want):
    return f'{v:#x}' + (' ok' if v == want else f' (expected {want:#x})')


def gic(b, off):
    v = struct.unpack_from('<8I', b, off)
    return ' '.join(f'{n}={x}' for n, x in zip(GIC, v)) if v[7] else '(not read)'


def main():
    b = open(sys.argv[1], 'rb').read()
    if len(b) != RUN_BYTES + DETAIL_BYTES:
        raise SystemExit(f'expected {RUN_BYTES + DETAIL_BYTES} bytes, got {len(b)}')
    run = struct.unpack_from('<32I', b, 0)
    if run[0] != 0x3146474b or run[1] != 1 or run[2] != RUN_BYTES:
        raise SystemExit(f'not a KGF1 schema 1 run: magic={run[0]:#x} schema={run[1]} bytes={run[2]}')
    o = RUN_BYTES
    d = struct.unpack_from('<20I', b, o)
    if d[0] != 0x3143474b or d[1] != 1 or d[2] != DETAIL_BYTES:
        raise SystemExit(f'not a KGC1 schema 1 detail: magic={d[0]:#x} schema={d[1]} bytes={d[2]}')
    (result, phase, reason, failed_step, touched, quarantined, ended, registered, lost, priv_path, by, verdict,
     untouched, apriv, s2cr0, sctlr1, table_error) = d[3:20]
    k_ring, k_sqe, k_fence, c_ring, c_sqe, c_fence = struct.unpack_from('<6Q', b, o + 80)
    (opened, freed, kept, switches, switch_polls, idle_polls, unmap_polls, tlbi, bos, bos_freed, bos_kept,
     imports, mapped, unmapped, table_pages, deferred, submissions, ring_waits, inflight, core_refused) = \
        struct.unpack_from('<20I', b, o + 128)
    ttbr0 = struct.unpack_from('<3Q', b, o + 208)
    f_c, f_a1, f_b1, f_a2, f_a3, f_a5, retired, submitted = struct.unpack_from('<8Q', b, o + 232)
    w = struct.unpack_from('<20I', b, o + 296)
    c_word, a_data, a_small, b_data, imp, neighbour, priv_before = w[0], w[1:6], w[6], w[7:9], w[9], w[10], w[11]
    (priv_after, a_faults, b_faults, b_late_wait, b_late_submit, _, meta_bytes, token) = w[12:20]
    calls, refused, probes, tunnelled, cpu_bytes, log_count, mask_error, sqe_pages = struct.unpack_from('<8I', b, o + 376)
    gate, gfsr, fsr, fsynr0, fsynr1, read_error, valid, _ = struct.unpack_from('<i7I', b, o + 408)
    far, _ = struct.unpack_from('<2Q', b, o + 440)
    t0, t1, elapsed_us, _ = struct.unpack_from('<4Q', b, o + 456)

    print(f'GPUCLIENT: result={err(result)} phase={PHASES[phase] if phase < len(PHASES) else phase} '
          f'reason={REASONS[reason] if reason < len(REASONS) else reason} failed_step={failed_step} '
          f'touched={touched} quarantined={quarantined} gpu_ended={ended} elapsed_ms={elapsed_us / 1000:.1f}')
    rr = run[5]
    print(f'engine: reason={RUN_REASONS[rr] if rr < len(RUN_REASONS) else rr} retired={run[14]} '
          f'submitted={run[13]} deliveries={run[16]} stray={run[26]} idle_wakeups={run[25]} '
          f'thread=started {run[22]}, stopped {run[23]}, error {err(run[24])} wraps={run[20]}')
    print(f'registered={registered} CP_APRIV_CNTL={apriv:#x} S2CR0={s2cr0:#x} CB1 SCTLR={sctlr1:#x} '
          f'table_error={table_error}')
    print(f'kernel table: ring {leaf_text(k_ring)}; SQE {leaf_text(k_sqe)}; fence {leaf_text(k_fence)}')
    print(f'client tables: ring {leaf_text(c_ring)}; SQE {leaf_text(c_sqe)} ({sqe_pages} pages); '
          f'fence {leaf_text(c_fence)}')
    print(f'spaces: opened={opened} freed={freed} kept={kept} switches={switches} tlbi={tlbi} '
          f'(polls: switch {switch_polls}, unmap {unmap_polls}; idle samples {idle_polls})')
    print(f'objects: allocated={bos} imports={imports} freed={bos_freed} kept={bos_kept} deferred={deferred} '
          f'pages mapped={mapped} unmapped={unmapped} table pages={table_pages} core refused={core_refused}')
    print(f'submissions={submissions} ring_waits={ring_waits} inflight_max={inflight}; calls={calls} '
          f'refused={refused} probes={probes} tunnelled={tunnelled}')
    print('TTBR0: ' + ', '.join(f'{n} root {v & 0xfffffffff000:#x} ASID {v >> 48}' for n, v in zip('CAB', ttbr0)))
    print(f'fences: C {f_c}, A {f_a1}, B {f_b1}, A {f_a2} (SubmitBatch), A {f_a3} (import), A {f_a5} '
          f'(privilege); retired {retired} of {submitted}')
    print(f'C: {word(c_word, mark(1, 1))}')
    print(f'A: data {word(a_data[0], mark(2, 1))}, copy {word(a_data[1], mark(2, 1))}, '
          f'batch {word(a_data[2], mark(2, 3))}, small {word(a_small, mark(2, 2))}')
    print(f'B at the same address: {word(b_data[0], mark(3, 1))}, next word {word(b_data[1], 0)}')
    print(f'import: {word(imp, mark(2, 4))}, the 16 KiB page\'s other words {word(neighbour, 0)}')
    print(f'metadata bytes={meta_bytes} CPU-map token={token:#x} bytes={cpu_bytes}; nothing reached the GPU '
          f'while refusing: {untouched}')
    print(f'privilege: fence page word {PRIV_IOVA:#x} before={priv_before:#x} after={priv_after:#x}'
          + (' (written!)' if priv_after == BAD else ' (untouched)'))
    print(f'  A\'s words: before the bad one {word(a_data[3], mark(2, 5))}, after it {a_data[4]:#x} '
          f'({"written: the fault was dropped" if a_data[4] == mark(2, 6) else "not written"})')
    print(f'  verdict {err(verdict)} by the {BY[by] if by < len(BY) else by}, GPU lost {err(lost)}, '
          f'path {priv_path} (1: at the wait, 2: at the next submission)')
    print(f'  faults: A {a_faults}, B {b_faults}; B\'s earlier fence {ioreturn(b_late_wait)}, '
          f'B\'s new submission {ioreturn(b_late_submit)}')
    if valid:
        print(f'bank 1: gate={gate} fsr={fsr:#x} ({fsr_text(fsr)}) far={far:#x} fsynr0={fsynr0:#x} '
              f'({fsynr0_text(fsynr0)}) fsynr1={fsynr1:#x} gfsr={gfsr:#x} read_error={read_error}')
    else:
        print('bank 1: not read (no fault was classified)')
    print(f'close: mask_error={mask_error} mask_restored={run[28]} spi_disabled={run[29]} '
          f'restore_polls={struct.unpack_from("<2I", b, 168)[1]}')
    print(f'  final gic: {gic(b, 432 + 40)}')
    print(f'timestamps: {t0} then {t1} (+{t1 - t0})')
    bad = 0
    for i in range(min(log_count, LOG)):
        step, conn, method, flags, res = struct.unpack_from('<4BI', b, o + 488 + 8 * i)
        ok = flags & 1
        bad += not ok
        print(f'  {i:2}: step {step:2} {CONNS.get(conn, conn)} {METHODS.get(method, method):16} '
              f'{ioreturn(res) if method != 33 else res:12}{"" if ok else "  <- not as expected"}'
              + (' (either)' if flags & 2 else ''))
    print(f'calls logged: {log_count}, not as expected: {bad}')


if __name__ == '__main__':
    main()
