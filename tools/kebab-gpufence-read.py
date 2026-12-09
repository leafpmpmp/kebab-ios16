#!/usr/bin/env python3
"""Decode GPUFENCE's record, capture source 49 (kebab 0055, KGF1 schema 1, 1,344 B).

Times are from the moment before each WPTR store. irq, wake and client cover the 2,000 fences sent
one at a time; service is the driver thread's work per delivery, submit one submission, gate one
pass of the CP gate. Histogram bucket b counts [64 << b, 128 << b) ns (bucket 0 also anything
shorter); only non-empty buckets are printed, as upper bounds.

usage: kebab-gpufence-read.py s49-a0.bin
"""
import struct
import sys

PHASES = ['empty', 'checked', 'unmasked', 'running', 'latency', 'throughput', 'stopped', 'restored', 'done']
REASONS = ['none', 'state', 'access', 'unmask', 'thread', 'timeout', 'fence', 'fault', 'hang', 'lost',
           'status', 'stop', 'restore', 'final']
STATS = ['irq', 'wake', 'client', 'service', 'submit', 'gate']
HEAD = ('magic schema bytes result phase reason touched quarantined latency_count total inflight_limit '
        'words first_sequence submitted retired last_fence deliveries empty readback max_inflight wraps '
        'samples thread_started thread_stopped thread_error idle_wakeups stray settle_polls mask_restored '
        'spi_disabled full_waits client_waits').split()
SAMPLE = ('wptr rptr shadow fence marker status rbbm_irq irq_mask cp_fault cp_irq cp_protect '
          'ahb_fence gfsr fsr sqe valid').split()
GIC = 'group modifier enabled pending active edge priority valid'.split()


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


def main():
    b = open(sys.argv[1], 'rb').read()
    h = dict(zip(HEAD, struct.unpack_from('<32I', b, 0)))
    if h['magic'] != 0x3146474b or h['schema'] != 1 or h['bytes'] != 1344 or len(b) != 1344:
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
        off = 512 + 128 * i
        count, beyond = struct.unpack_from('<2I', b, off)
        mn, mx, total = struct.unpack_from('<3Q', b, off + 8)
        buckets = struct.unpack_from('<24I', b, off + 32)
        if not count:
            print(f'{name:8}: (none)')
            continue
        hist = ' '.join(f'{bound(k)}:{v}' for k, v in enumerate(buckets) if v)
        print(f'{name:8}: n={count} min={us(mn)} avg={us(total / count)} max={us(mx)} us'
              + (f' beyond={beyond}' if beyond else '') + f' | {hist}')
    words = struct.unpack_from('<16I', b, 1280)
    print('ring 1016-1023 | 0-7:', ' '.join(f'{w:08x}' for w in words[:8]), '|',
          ' '.join(f'{w:08x}' for w in words[8:]))


if __name__ == '__main__':
    main()
