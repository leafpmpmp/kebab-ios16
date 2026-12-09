#!/usr/bin/env python3
"""Make a folder of iOS log files into a .logarchive that macOS's `log show` opens (kebab 0042).

The folder holds what tools/kebab-log-pull.py put back together: Persist/*.tracev3 (and Special/,
Signpost/, HighVolume/ if pulled), timesync/*.timesync, version.plist, and the uuidtext folders
(00/ .. FF/, dsc/) flattened into it. `log show` on macOS 27 shows nothing unless Info.plist gives
time references: this writes them from the header chunk of the oldest log file (its boot UUID,
continuous time and wall time), with the end far ahead. Tested on the Mac's own logs, where the
archive then shows every line, unpacked chunk sets ("bv4-") included.

One boot per folder: with two, `log show` printed only the oldest one's lines, so this refuses.

usage: kebab-logarchive.py DIR
"""
import plistlib
import struct
import sys
import uuid
from pathlib import Path


def header(path):
    with open(path, 'rb') as f:
        data = f.read(4096)
    tag, _, length = struct.unpack_from('<IIQ', data, 0)
    if tag != 0x1000:
        return None
    body = data[16:16 + length]
    _, _, continuous, wall_s, wall_us = struct.unpack_from('<IIQQI', body, 0)
    boot = None
    pos = 40
    while pos + 8 <= len(body):
        sub, size = struct.unpack_from('<II', body, pos)
        if sub == 0x6102 and size >= 16:
            boot = str(uuid.UUID(bytes=bytes(body[pos + 8:pos + 24]))).upper()
        pos += 8 + size
    return {'ContinuousTime': continuous, 'UUID': boot, 'WallTime': wall_s * 10**9 + wall_us * 1000} if boot else None


def main():
    root = Path(sys.argv[1])
    refs = [r for p in root.glob('*/*.tracev3') if (r := header(p))]
    if not refs:
        sys.exit(f'{root}: no log files with a header')
    # `log show` printed nothing from the second boot of a two-boot archive (run 64): one boot each
    boots = {r['UUID'] for r in refs}
    if len(boots) > 1:
        sys.exit(f'{root}: the log files come from {len(boots)} boots; give each boot a folder of its own')
    oldest = min(refs, key=lambda r: r['WallTime'])
    end = dict(oldest, ContinuousTime=oldest['ContinuousTime'] + 10**15, WallTime=oldest['WallTime'] + 10**17)
    info = {'OSArchiveVersion': 4, 'EndTimeRef': end}
    for part in ('Persist', 'Special', 'Signpost', 'HighVolume', 'Live'):
        info[f'{part}Metadata'] = {'OldestTimeRef': oldest}
    with open(root / 'Info.plist', 'wb') as f:
        plistlib.dump(info, f)
    print(f'{root}/Info.plist: written from the oldest of {len(refs)} log files')


if __name__ == '__main__':
    main()
