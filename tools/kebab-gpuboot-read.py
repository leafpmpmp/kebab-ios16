#!/usr/bin/env python3
"""Decode a GPU-chain-at-boot record (capture source 54, KGB1, kebab patch 0060).

usage: kebab-gpuboot-read.py s54-a0.bin

Schema 1 (run 86) kept backboardd's start on the calendar clock, which is set later in boot than the
chain ends, so it is not compared; schema 2 keeps it on the boot clock (us since boot).
"""
import struct
import sys

MAGIC = 0x3142474B
SIZE = 688
STEPS = ['GPUPOWER', 'GPUCCPWR', 'GMUROOT', 'GPUBUS', 'GPUSMMU', 'GMUSTAGE', 'GMUMAP', 'GMUCOLD', 'GMUIRQ',
         'GMUFW', 'GMUHFI', 'GMUINIT', 'LOWDMA', 'LOWDMANC', 'LOWDMARW', 'ZAPSTAGE', 'PASQUERY', 'ZAPAUTH',
         'ZAPEXIT', 'GPURENDER', 'GPUIRQ']
PHASES = ['off', 'started', 'waiting for Wi-Fi', 'running', 'done', 'stopped']
REASONS = ['none', 'no thread', 'Wi-Fi votes never ended', 'a step had already run', 'a step failed', 'no memory']
STATES = ['not run', 'running', 'passed', 'FAILED']
WIFI = ['no Wi-Fi at boot', 'voting', 'votes over']


def name(table, value):
    return table[value] if value < len(table) else f'?{value}'


def main():
    data = open(sys.argv[1], 'rb').read()
    if len(data) != SIZE:
        raise SystemExit(f'{len(data)} bytes, expected {SIZE}')
    (magic, schema, size, result, phase, reason, failed, passed, prop, wifi0, wifi1, waited,
     bb_found, bb_pid, refused, started) = struct.unpack_from('<16I', data, 0)
    thread0, chain0, chain1, elapsed, ready_wall, bb_start = struct.unpack_from('<6Q', data, 64)
    if magic != MAGIC or size != SIZE or schema not in (1, 2):
        raise SystemExit(f'not a KGB1 record: magic {magic:#x} schema {schema} bytes {size}')
    print(f'schema {schema}; result {result}; phase {name(PHASES, phase)}; reason {name(REASONS, reason)}')
    print(f'property {prop}; steps passed {passed}/21; failed step {failed or "none"}'
          + (f' ({STEPS[failed - 1]})' if 0 < failed <= 21 else ''))
    if started:
        print(f'refused: hold state {started} was already set')
    print(f'Wi-Fi: {name(WIFI, wifi0)} at the start, {name(WIFI, wifi1)} after {waited} ms')
    print(f'thread started {thread0 / 1e6:.3f} s after boot; chain {chain0 / 1e6:.3f} s to {chain1 / 1e6:.3f} s '
          f'({(chain1 - chain0) / 1e3:.1f} ms); thread ran {elapsed / 1e3:.1f} ms')
    print(f'console commands refused while it ran: {refused}')
    if not bb_found:
        print('backboardd: not yet spawned when the chain ended')
    elif schema >= 2:
        print(f'backboardd: pid {bb_pid}, spawned {bb_start / 1e6:.3f} s after boot, '
              f'{(bb_start - chain1) / 1e3:.1f} ms after the chain ended')
    else:
        print(f'backboardd: pid {bb_pid} (schema 1: start on the calendar clock, not compared)')
    print(f'calendar time at the end: {"set" if ready_wall else "not set"} (not compared: set later in boot)')
    print('step       state    result  start_ms  took_ms')
    for i in range(24):
        index, state, res, took, start = struct.unpack_from('<IIiIQ', data, 112 + 24 * i)
        if not index and not state:
            continue
        label = STEPS[index - 1] if 0 < index <= 21 else f'?{index}'
        print(f'{label:<10} {name(STATES, state):<8} {res:>6}  {start / 1e3:>8.1f}  {took / 1e3:>7.1f}')


if __name__ == '__main__':
    main()
