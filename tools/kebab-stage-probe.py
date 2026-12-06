#!/usr/bin/env python3
"""Add boot-stage probes to a COPY of the prelinked kebab kernel.

The kernel prints nothing on this phone after DarwinBoot's hand-off, so these
probes report how far it gets by painting bands straight into the panel's
framebuffer (physical 0x9C000000, 4320-byte rows, 2400 rows), below the text
DarwinBoot leaves on screen:

  band 1  rows 1100-1249  kernel entry (__start), MMU off
  band 2  rows 1300-1449  just before `msr SCTLR_EL1, x0` (MMU still off)
  band 3  rows 1500-1649  right after the MMU is on (V=P TTBR0 maps the panel)
  band 4  rows 1700-1849  first instruction of arm_init (C code, MMU on)

Each band is filled with its own addresses as 64-bit words, so it shows as a
striped coloured block. The probe code lives in the zero padding after
__start; it only uses x16/x17 and the condition flags, which the patched
sites do not use (checked by disassembly). Every patched word is compared
with its expected original first, and the tool refuses a kernel that differs.
The VAs are for the build in PLAN.md (prelink.bin SHA-256 8a1a1ae9...).

usage: kebab-stage-probe.py --in prelink.bin --out prelink-probe.bin
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

ENTRY = 0xFFFFFE000665F488          # __start: b _start_first_cpu
START_FIRST_CPU = 0xFFFFFE00066610EC
MMU_ON = 0xFFFFFE00066613FC         # msr SCTLR_EL1, x0 ; next: isb
ARM_INIT = 0xFFFFFE0006CE3744       # sub sp, sp, #0xe0
CAVE_START = 0xFFFFFE000665F490     # zero padding after __start ...
CAVE_END = 0xFFFFFE0006660000       # ... up to the next page
EXPECT = {ENTRY: 0x14000719, MMU_ON: 0xD5181000, MMU_ON + 4: 0xD5033FDF, ARM_INIT: 0xD10383FF}
# int kebab_console_muted = 1 (iokit/Kernel/arm/KebabFramebuffer.cpp): with --unmute it starts
# at 0, so kebab_early_mark() and early kernel output draw on the panel instead of waiting
# for the USB console. The only boot argument that clears it is read much later.
CONSOLE_MUTED = 0xFFFFFE0006D92400

FB = 0x9C000000
ROW = 4320
BAND_ROWS = 150
BAND_FIRST_ROW = {1: 1100, 2: 1300, 3: 1500, 4: 1700}

MSR_SCTLR_X0 = 0xD5181000
ISB = 0xD5033FDF
DSB_SY = 0xD5033F9F
SUB_SP_E0 = 0xD10383FF


def movz(rd, imm16, hw):
    return 0xD2800000 | (hw << 21) | (imm16 << 5) | rd


def movk(rd, imm16, hw):
    return 0xF2800000 | (hw << 21) | (imm16 << 5) | rd


def branch(src, dst):
    delta = dst - src
    assert delta % 4 == 0 and -(1 << 27) <= delta < (1 << 27), hex(delta)
    return 0x14000000 | ((delta >> 2) & 0x3FFFFFF)


def paint(band):
    start = FB + BAND_FIRST_ROW[band] * ROW
    end = start + BAND_ROWS * ROW
    assert start % 8 == 0 and end % 8 == 0 and end < 1 << 32
    return [
        movz(16, start & 0xFFFF, 0), movk(16, start >> 16, 1),   # x16 = band start
        movz(17, end & 0xFFFF, 0), movk(17, end >> 16, 1),       # x17 = band end
        0xF8008610,                                              # 1: str x16, [x16], #8
        0xEB11021F,                                              #    cmp x16, x17
        0x54FFFFC3,                                              #    b.lo 1b
        DSB_SY,
    ]


def segments(data):
    ncmds = struct.unpack_from('<I', data, 16)[0]
    offset, found, pc = 32, [], None
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', data, offset)
        if cmd == 0x19:
            name = data[offset + 8:offset + 24].rstrip(b'\0').decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<QQQQ', data, offset + 24)
            found.append((name, vmaddr, fileoff, filesize))
        if cmd == 0x5:  # LC_UNIXTHREAD, ARM_THREAD_STATE64: x0..x28, fp, lr, sp, pc
            pc = struct.unpack_from('<Q', data, offset + 16 + 32 * 8)[0]
        offset += size
    return found, pc


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--in', dest='source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--unmute', action='store_true',
                        help='start with kebab_console_muted = 0 so early marks draw on the panel')
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f'{args.out} exists; refusing to overwrite')
    data = bytearray(args.source.read_bytes())
    segs, pc = segments(data)
    if pc != ENTRY:
        raise SystemExit(f'LC_UNIXTHREAD pc is {pc:#x}, expected {ENTRY:#x}: different kernel')

    def offset_of(va):
        for name, vmaddr, fileoff, filesize in segs:
            if vmaddr <= va < vmaddr + filesize:
                return fileoff + va - vmaddr
        raise SystemExit(f'{va:#x} is not backed by the file')

    def word(va):
        return struct.unpack_from('<I', data, offset_of(va))[0]

    def put(va, value):
        struct.pack_into('<I', data, offset_of(va), value)

    for va, expected in EXPECT.items():
        if word(va) != expected:
            raise SystemExit(f'{va:#x} holds {word(va):#010x}, expected {expected:#010x}: different kernel')

    caves = {}
    cursor = CAVE_START

    def emit(name, words):
        nonlocal cursor
        caves[name] = cursor
        for index, value in enumerate(words):
            va = cursor + 4 * index
            if va >= CAVE_END or word(va) != 0:
                raise SystemExit(f'cave word {va:#x} is not free padding')
        for index, value in enumerate(words):
            put(cursor + 4 * index, value)
        cursor = (cursor + 4 * len(words) + 0x3F) & ~0x3F

    # Cave 1: band 1, then continue to _start_first_cpu.
    c1 = paint(1)
    emit('entry', c1 + [0])  # placeholder for the branch, fixed below
    put(caves['entry'] + 4 * len(c1), branch(caves['entry'] + 4 * len(c1), START_FIRST_CPU))

    # Cave 2/3: band 2, the original msr + isb, band 3, back to the original isb (harmless repeat).
    c23 = paint(2) + [MSR_SCTLR_X0, ISB] + paint(3)
    emit('mmu', c23 + [0])
    put(caves['mmu'] + 4 * len(c23), branch(caves['mmu'] + 4 * len(c23), MMU_ON + 4))

    # Cave 4: band 4, the displaced first instruction of arm_init, back to arm_init+4.
    c4 = paint(4) + [SUB_SP_E0]
    emit('arm_init', c4 + [0])
    put(caves['arm_init'] + 4 * len(c4), branch(caves['arm_init'] + 4 * len(c4), ARM_INIT + 4))

    if args.unmute:
        if word(CONSOLE_MUTED) != 1:
            raise SystemExit(f'kebab_console_muted at {CONSOLE_MUTED:#x} is {word(CONSOLE_MUTED)}, expected 1')
        put(CONSOLE_MUTED, 0)

    put(ENTRY, branch(ENTRY, caves['entry']))
    put(MMU_ON, branch(MMU_ON, caves['mmu']))
    put(ARM_INIT, branch(ARM_INIT, caves['arm_init']))

    args.out.write_bytes(bytes(data))
    report = {'source_sha256': hashlib.sha256(args.source.read_bytes()).hexdigest(),
              'probe_sha256': hashlib.sha256(bytes(data)).hexdigest(),
              'caves': {name: hex(va) for name, va in caves.items()},
              'console_unmuted': bool(args.unmute),
              'patched_sites': {'entry': hex(ENTRY), 'mmu_on': hex(MMU_ON), 'arm_init': hex(ARM_INIT)},
              'bands': {f'band {n}': f'rows {r}-{r + BAND_ROWS - 1}' for n, r in BAND_FIRST_ROW.items()}}
    args.out.with_suffix(args.out.suffix + '.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
