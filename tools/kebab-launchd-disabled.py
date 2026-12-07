#!/usr/bin/env python3
"""Build the hios-launchd-disabled property for kernel patch 0010.

Input: the phone's current /private/var/db/com.apple.xpc.launchd/disabled.plist
as read by kebab-capture.py (source 6, argument 24), or --absent if that capture
reported ENOENT. Output: the /chosen property blob
    u32 'LDD1', u32 1, u32 old_size (0 = absent), u32 new_size,
    u8 old_sha256[32], u8 new_sha256[32], new file bytes
with every existing entry kept, each --disable LABEL set to true, and the
existing plist format (XML or binary) kept.

usage: kebab-launchd-disabled.py (--current FILE | --absent) --disable LABEL [...] --out BLOB
"""
import argparse
import hashlib
import json
import plistlib
import struct
from pathlib import Path

MAGIC = 0x3144444c


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--current', type=Path)
    source.add_argument('--absent', action='store_true')
    parser.add_argument('--disable', action='append', required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    if a.current:
        old = a.current.read_bytes()
        fmt = plistlib.FMT_BINARY if old.startswith(b'bplist') else plistlib.FMT_XML
        table = plistlib.loads(old)
        if not isinstance(table, dict) or not all(isinstance(k, str) and isinstance(v, bool) for k, v in table.items()):
            raise SystemExit('current disabled list is not a {label: bool} dictionary')
    else:
        old, fmt, table = b'', plistlib.FMT_XML, {}
    merged = dict(table)
    for label in a.disable:
        merged[label] = True
    if merged == table:
        raise SystemExit('nothing to change: every label is already disabled')
    new = plistlib.dumps(merged, fmt=fmt, sort_keys=False)
    if len(new) > 65536 or len(old) > 65536:
        raise SystemExit('disabled list larger than the kernel accepts')
    blob = struct.pack('<4I', MAGIC, 1, len(old), len(new))
    blob += (hashlib.sha256(old).digest() if old else bytes(32)) + hashlib.sha256(new).digest() + new
    a.out.write_bytes(blob)
    print(json.dumps({'old_bytes': len(old), 'old_sha256': hashlib.sha256(old).hexdigest() if old else None,
                      'new_bytes': len(new), 'new_sha256': hashlib.sha256(new).hexdigest(),
                      'format': 'binary' if fmt == plistlib.FMT_BINARY else 'xml',
                      'disabled_now': sorted(k for k, v in merged.items() if v),
                      'blob_bytes': len(blob)}, indent=2))


if __name__ == '__main__':
    main()
