#!/usr/bin/env python3
"""Start the kebab kernel with its screen console on: a COPY of prelink.bin with
the initial value of `int kebab_console_muted` changed from 1 to 0.

KebabFramebuffer.cpp starts muted ("normal boot logs go to USB; panic still
draws"), and its only boot argument, kebabfb_noconsole=0, is read in
kebab_display_start, long after arm_init. With the initial value at 0 the panel
shows the whole kernel log from arm_init on (probe test 2). The console stays on
later too, unless kebabfb_noconsole or -cf asks a GUI frame to take the screen.

The address comes from the kernel's own symbol table (llvm-nm on kernel.macho),
so it works for every rebuild. The prelinked image places the kernel at its link
address; the tool checks both share the same entry point before patching.

usage: kebab-unmute.py --kernel kernel.macho --in prelink.bin --out prelink-unmuted.bin
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path

SYMBOL = '_kebab_console_muted'


def load_commands(data):
    if struct.unpack_from('<I', data, 0)[0] != 0xFEEDFACF:
        raise SystemExit('not a 64-bit Mach-O')
    ncmds = struct.unpack_from('<I', data, 16)[0]
    offset, segs, pc = 32, [], None
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', data, offset)
        if cmd == 0x19:  # LC_SEGMENT_64
            name = data[offset + 8:offset + 24].rstrip(b'\0').decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<QQQQ', data, offset + 24)
            segs.append((name, vmaddr, fileoff, filesize))
        elif cmd == 0x5:  # LC_UNIXTHREAD: flavor, count, x0..x28, fp, lr, sp, pc
            pc = struct.unpack_from('<Q', data, offset + 16 + 32 * 8)[0]
        offset += size
    return segs, pc


def file_offset(segs, va):
    for name, vmaddr, fileoff, filesize in segs:
        if vmaddr <= va < vmaddr + filesize:
            return fileoff + va - vmaddr
    raise SystemExit(f'{va:#x} is not backed by file data')


def nm_value(kernel):
    nm = shutil.which('llvm-nm') or '/opt/homebrew/opt/llvm/bin/llvm-nm'
    out = subprocess.check_output([nm, '--defined-only', str(kernel)], text=True)
    hits = [line.split() for line in out.splitlines() if line.split()[-1:] == [SYMBOL]]
    if len(hits) != 1 or hits[0][1] not in ('D', 'd'):
        raise SystemExit(f'expected one data symbol {SYMBOL}, found {hits}')
    return int(hits[0][0], 16)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--kernel', type=Path, required=True)
    parser.add_argument('--in', dest='source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    va = nm_value(a.kernel)
    kernel = a.kernel.read_bytes()
    data = bytearray(a.source.read_bytes())
    ksegs, kpc = load_commands(kernel)
    psegs, ppc = load_commands(data)
    if kpc is None or kpc != ppc:
        raise SystemExit(f'entry points differ (kernel {kpc}, prelink {ppc}): not the same kernel')
    kvalue = struct.unpack_from('<i', kernel, file_offset(ksegs, va))[0]
    offset = file_offset(psegs, va)
    pvalue = struct.unpack_from('<i', data, offset)[0]
    if kvalue != 1 or pvalue != 1:
        raise SystemExit(f'{SYMBOL} at {va:#x} is {kvalue} in the kernel and {pvalue} in the prelink, expected 1')
    struct.pack_into('<i', data, offset, 0)
    tmp = a.out.with_name(a.out.name + '.partial')
    tmp.write_bytes(bytes(data))
    os.rename(tmp, a.out)
    report = dict(symbol=SYMBOL, va=hex(va), file_offset=hex(offset), entry=hex(ppc),
                  kernel_sha256=hashlib.sha256(kernel).hexdigest(),
                  source_sha256=hashlib.sha256(a.source.read_bytes()).hexdigest(),
                  output_sha256=hashlib.sha256(bytes(data)).hexdigest(), bytes_changed=1)
    a.out.with_name(a.out.name + '.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
