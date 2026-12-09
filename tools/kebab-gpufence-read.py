#!/usr/bin/env python3
"""Decode GPUFENCE's record, capture source 49 (kebab 0055, KGF1 schema 1, 1,344 B), or GPUFAST's,
capture source 50 (kebab 0056: the same KGF1 record for its run, then KGS1 schema 1, 3,456 B in all).

Times are from the moment before each WPTR store. irq, wake and client cover the 2,000 fences sent
one at a time; service is the driver thread's work per delivery, submit one submission, gate one
pass of the CP gate. Histogram bucket b counts [64 << b, 128 << b) ns (bucket 0 also anything
shorter); only non-empty buckets are printed, as upper bounds.

GPUFAST's profile times each part of the full CP gate alone, 64 rounds; its run's gate passes are
split into cheap and full ones.

usage: kebab-gpufence-read.py s49-a0.bin | s50-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'unmasked', 'running', 'latency', 'throughput', 'stopped', 'restored', 'done']
REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
           'status', 'stop', 'restore', 'final', 'profile']
STATS = ['irq', 'wake', 'client', 'service', 'submit', 'gate']
HEAD = ('magic schema bytes result phase reason touched quarantined latency_count total inflight_limit '
        'words first_sequence submitted retired last_fence deliveries empty readback max_inflight wraps '
        'samples thread_started thread_stopped thread_error idle_wakeups stray settle_polls mask_restored '
        'spi_disabled full_waits client_waits').split()
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
GIC = 'group modifier enabled pending active edge priority valid'.split()
FAST_PHASES = ['empty', 'profiled', 'ran', 'done']
FAST_HEAD = ('magic schema bytes phase rounds parts deep_every deep_us fast_passes deep_passes longest_fast '
             'failed_part failed_error').split()
PARTS = ['full', 'vm_token', 'vm_ready', 'vm_parent', 'boot_gate', 'resources', 'gmu_irq', 'clocks', 'smmu',
         'context', 'backing', 'power', 'worker', 'fast', 'run_cheap', 'run_full']


def sample(b, off):
    v = struct.unpack_from('<16I', b, off)
    if not v[15]:
        return '(not read)'
    return ' '.join(f'{n}={x:#x}' for n, x in zip(SAMPLE, v[:15]))


def gic(b, off):
    v = struct.unpack_from('<8IQ', b, off)
    return ' '.join(f'{n}={x}' for n, x in zip(GIC, v[:7])) + ('' if v[7] else ' (not read)')


def us(ns):
    return f'{ns / 1000:.1f}'


def bound(b):
    ns = 128 << b
    return f'<{ns / 1000:g}us' if ns < 10 ** 6 else f'<{ns / 10 ** 6:g}ms'


def stat(b, off, name):
    count, beyond = struct.unpack_from('<2I', b, off)
    mn, mx, total = struct.unpack_from('<3Q', b, off + 8)
    buckets = struct.unpack_from('<24I', b, off + 32)
    if not count:
        print(f'{name:9}: (none)')
        return
    hist = ' '.join(f'{bound(k)}:{v}' for k, v in enumerate(buckets) if v)
    print(f'{name:9}: n={count} min={us(mn)} avg={us(total / count)} max={us(mx)} us'
          + (f' beyond={beyond}' if beyond else '') + f' | {hist}')


def profile(b):
    f = dict(zip(FAST_HEAD, struct.unpack_from('<12Ii', b, 1344)))
    if f['magic'] != 0x3153474b or f['schema'] != 1 or f['bytes'] != 2112:
        raise SystemExit(f'not a KGS1 schema 1 profile: magic={f["magic"]:#x} schema={f["schema"]} '
                         f'bytes={f["bytes"]}')
    phase = FAST_PHASES[f['phase']] if f['phase'] < len(FAST_PHASES) else str(f['phase'])
    failed = 'none' if f['failed_part'] >= 14 else f'{PARTS[f["failed_part"]]} error {f["failed_error"]}'
    print(f'GPUFAST: phase={phase} rounds={f["rounds"]} parts={f["parts"]} failed={failed}; cadence: a full '
          f'pass after at most {f["deep_every"]} cheap ones or {f["deep_us"]} us')
    print(f'run passes: cheap={f["fast_passes"]} full={f["deep_passes"]} longest cheap run={f["longest_fast"]}')
    print('profile (each part alone; full = all of vm_token to power; vm_token = vm_ready + vm_parent; '
          'vm_parent = boot_gate + resources + gmu_irq; context includes backing):')
    for i, name in enumerate(PARTS):
        if i == 14:
            print('the run:')
        stat(b, 1344 + 64 + 128 * i, name)


def main():
    b = open(sys.argv[1], 'rb').read()
    h = dict(zip(HEAD, struct.unpack_from('<32I', b, 0)))
    if h['magic'] != 0x3146474b or h['schema'] != 1 or h['bytes'] != 1344 or len(b) not in (1344, 3456):
        raise SystemExit(f'not a KGF1 schema 1 record: magic={h["magic"]:#x} schema={h["schema"]} '
                         f'bytes={h["bytes"]} file={len(b)}')
    epoch, elapsed_us, latency_us, throughput_us, gic_delivered = struct.unpack_from('<5Q', b, 128)
    end_wptr, restore_polls = struct.unpack_from('<2I', b, 168)
    reason = REASONS[h['reason']] if h['reason'] < len(REASONS) else str(h['reason'])
    phase = PHASES[h['phase']] if h['phase'] < len(PHASES) else str(h['phase'])
    print(f'result={h["result"]} phase={phase} reason={reason} touched={h["touched"]} '
          f'quarantined={h["quarantined"]} elapsed_us={elapsed_us} epoch={epoch}')
    print(f'fences: first={h["first_sequence"]} submitted={h["submitted"]} retired={h["retired"]} '
          f'last_fence={h["last_fence"]} ({h["latency_count"]} one at a time, {h["total"]} in all, '
          f'{h["words"]} words each, up to {h["inflight_limit"]} in flight)')
    print(f'ring: wraps={h["wraps"]} end_wptr={end_wptr} max_inflight={h["max_inflight"]} '
          f'full_waits={h["full_waits"]} client_waits={h["client_waits"]} samples={h["samples"]}')
    print(f'interrupt: deliveries={h["deliveries"]} (gic {gic_delivered}) empty={h["empty"]} '
          f'readback={h["readback"]} stray={h["stray"]} settle_polls={h["settle_polls"]} '
          f'restore_polls={restore_polls}')
    print(f'thread: started={h["thread_started"]} stopped={h["thread_stopped"]} error={h["thread_error"]} '
          f'idle_wakeups={h["idle_wakeups"]}; restored: mask={h["mask_restored"]} spi={h["spi_disabled"]}')
    fences = h['total']
    if latency_us:
        print(f'latency part: {latency_us} us for {h["latency_count"]} '
              f'({latency_us / h["latency_count"]:.1f} us each)')
    if throughput_us:
        n = fences - h['latency_count']
        print(f'throughput part: {throughput_us} us for {n} ({n * 10 ** 6 / throughput_us:,.0f} fences/s, '
              f'{h["deliveries"] and fences / h["deliveries"]:.1f} fences per delivery overall)')
    for name, off in (('initial', 176), ('after latency', 240), ('final', 304), ('failed', 368)):
        print(f'{name:13}: {sample(b, off)}')
    print(f'gic before: {gic(b, 432)}')
    print(f'gic final : {gic(b, 472)}')
    for i, name in enumerate(STATS):
        stat(b, 512 + 128 * i, name)
    words = struct.unpack_from('<16I', b, 1280)
    print('ring 1016-1023 | 0-7:', ' '.join(f'{w:08x}' for w in words[:8]), '|',
          ' '.join(f'{w:08x}' for w in words[8:]))
    if len(b) == 3456:
        profile(b)


if __name__ == '__main__':
    main()
