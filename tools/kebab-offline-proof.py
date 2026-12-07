#!/usr/bin/env python3
"""Build the fork's offline-Setup backup proof from a kebab-capture.py run.

make-offline-plan.py (UniXNU-kebab scripts/tests/offline-setup) needs a JSON
proof for the fixed plan files 0 (MobileGestalt cache), 8 (purplebuddy
preferences), 13 (Lockdown data_ark) and 14 (System DataArk): the exact bytes
plus every field the kernel's kebab_offline_native_record() will re-measure
before it writes anything. The fork made it with a private tool; this one
makes it from what our kernel already prints:

  - content: capture source 6, arguments 0/8/13/14 (CRC-checked), and 16,
    the DataArk ACL record (header 'ACL1', 1, 14, acl bytes, fileid, size,
    then the exact kauth ACL bytes the kernel hashes);
  - metadata: the KEBAB OFFLINE PREF / PREF TIMES / PREF OWNER lines the
    kernel prints while it snapshots each file (log range from the capture
    summary).

Every file must have been captured in one run with log_drop_delta 0 and
error=0 metadata. The DataArk's canonical path is the one mobileactivationd
opened on this boot (KEBAB OFFLINE OPEN role=1).

usage: kebab-offline-proof.py --capture SUMMARY.json --out PROOF.json
"""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

PATHS = {
    0: '/private/var/containers/Shared/SystemGroup/systemgroup.com.apple.mobilegestaltcache/Library/Caches/com.apple.MobileGestalt.plist',
    8: '/private/var/mobile/Library/Preferences/com.apple.purplebuddy.plist',
    13: '/private/var/root/Library/Lockdown/data_ark.plist',
}
DATA_ARK = re.compile(r'KEBAB OFFLINE OPEN: role=1 pid=\d+ dirfd=-?\d+ flags=0x[0-9a-f]+ requested-class=-?\d+ error=0 fd=\d+ '
                      r'path=(/private/var/containers/Data/System/[0-9A-Fa-f-]{36}/Library/internal/data_ark\.plist);')
PREF = re.compile(r'KEBAB OFFLINE PREF: index=(\d+) error=(-?\d+) supported=0x[0-9a-f]+ fileid=(\d+) bytes=(\d+) uid=(\d+) gid=(\d+) '
                  r'mode=0([0-7]+) flags=0x([0-9a-f]+) class=(\d+) acl-present=(\d) acl-entries=(\d+) xattr-error=(-?\d+) xattr-name-bytes=(\d+);')
TIMES = re.compile(r'KEBAB OFFLINE PREF TIMES: index=(\d+) create=(-?\d+)\.(\d{9}) access=(-?\d+)\.(\d{9}) '
                   r'modify=(-?\d+)\.(\d{9}) change=(-?\d+)\.(\d{9});')
OWNER = re.compile(r'KEBAB OFFLINE PREF OWNER: index=(\d+) metadata-flags=0x([0-9a-f]+) nlink=(\d+) '
                   r'owner-uuid=([0-9a-f]{32}) group-uuid=([0-9a-f]{32}) backup=(-?\d+)\.(\d{9});')


def one(pattern, text, index, what):
    found = [m for m in pattern.finditer(text) if int(m.group(1)) == index]
    if len(found) != 1:
        raise SystemExit(f'index {index}: expected one {what} line in its capture range, found {len(found)}')
    return found[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    summary = json.loads(a.capture.read_text())
    if summary['source'] != 6 or summary['log_drop_delta'] != 0:
        raise SystemExit('need one source-6 capture run with log_drop_delta 0')
    log = Path(summary['log']).read_bytes()
    results = summary['results']
    for key in ('0', '8', '13', '14', '16'):
        if 'error' in results.get(key, {'error': 'missing'}):
            raise SystemExit(f'argument {key} was not captured')

    first = min(results[k]['log_start'] for k in ('0', '8', '13', '14', '16'))
    arks = sorted({m.group(1) for m in DATA_ARK.finditer(log[:first].decode('latin-1'))})
    if len(arks) != 1:
        raise SystemExit(f'expected one DataArk path opened by mobileactivationd before the capture, found {arks}')
    paths = {**PATHS, 14: arks[0]}

    acl_raw = Path(results['16']['file']).read_bytes()
    magic, version, source_index, acl_bytes = struct.unpack_from('<4I', acl_raw, 0)
    acl_fileid, acl_size = struct.unpack_from('<2Q', acl_raw, 16)
    if magic != 0x314c4341 or version != 1 or source_index != 14 or len(acl_raw) != 32 + acl_bytes:
        raise SystemExit('ACL record header does not match the kernel format')
    acl = acl_raw[32:]

    files = {}
    for index in (0, 8, 13, 14):
        r = results[str(index)]
        text = log[r['log_start']:r['log_end']].decode('latin-1')
        p, t, o = one(PREF, text, index, 'PREF'), one(TIMES, text, index, 'TIMES'), one(OWNER, text, index, 'OWNER')
        data = Path(r['file']).read_bytes()
        if int(p.group(2)) or int(p.group(12)):
            raise SystemExit(f'index {index}: metadata error {p.group(2)} / xattr error {p.group(12)}')
        if int(p.group(4)) != len(data) or hashlib.sha256(data).hexdigest() != r['sha256']:
            raise SystemExit(f'index {index}: captured bytes do not match the printed size')
        has_acl = int(p.group(10))
        if index == 14:
            if not has_acl or acl_fileid != int(p.group(3)) or acl_size != len(data):
                raise SystemExit('ACL record is not for the captured DataArk')
            file_acl = acl
        elif has_acl:
            raise SystemExit(f'index {index} has an ACL, which this proof cannot carry')
        else:
            file_acl = b''
        files[str(index)] = dict(
            file=str(Path(r['file']).resolve()), sha256=hashlib.sha256(data).hexdigest(), size=len(data),
            protection=int(p.group(9)), flags=int(p.group(8), 16), nlink=int(o.group(3)),
            xattr_names_bytes=int(p.group(13)), metadata_flags=int(o.group(2), 16),
            uid=int(p.group(5)), gid=int(p.group(6)), mode=int(p.group(7), 8),
            backup_time=[int(o.group(6)), int(o.group(7))], canonical_path=paths[index],
            acl_bytes=len(file_acl), acl_sha256=hashlib.sha256(file_acl).hexdigest(),
            fileid=int(p.group(3)),
            times=[int(t.group(i)) for i in range(2, 10)],
            owner_uuid=o.group(4), group_uuid=o.group(5))
    proof = dict(accepted=True, build='20H392', log_drop_delta=summary['log_drop_delta'], files=files,
                 capture_summary=str(a.capture.resolve()))
    a.out.write_text(json.dumps(proof, indent=2) + '\n')
    print(json.dumps({k: {f: v[f] for f in ('size', 'uid', 'gid', 'mode', 'protection', 'acl_bytes', 'fileid')}
                      for k, v in files.items()}, indent=1))
    print('DataArk', paths[14])


if __name__ == '__main__':
    main()
