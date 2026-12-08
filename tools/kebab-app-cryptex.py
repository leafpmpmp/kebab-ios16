#!/usr/bin/env python3
"""Pack iOS 16's App cryptex (Cryptex1,AppOS) into the archive kebab 0019 stages on Preboot.

Input: the App cryptex disk image's mounted root (087-86715-047.dmg for 20H392, read-only). Only
directories and regular files are accepted (it has no symlinks); every file is copied byte for byte.
Output: the /chosen/hios-app-cryptex property value (tools/kebab_app_cryptex.c has the format):
  "KAPPZ001", u32 compressed length, u32 archive length, SHA-256 of the archive, zlib stream
  archive: "KAPPCX01", u32 entry count, u32 0, then per entry
           u8 kind (1 directory, 2 file), u8 0, u16 path length, u32 mode, u32 size, path, data
and a JSON record next to it (counts, sizes, the archive's SHA-256, each file's SHA-256).

With --image (kebab 0020): the App cryptex's disk image itself, unchanged, for
/chosen/hios-app-cryptex-image: "KAPPI001", u32 compressed length, u32 image length, SHA-256 of the
image, zlib stream. The kernel writes it to /private/preboot/.hios-appos-v1.apfs and mounts it.

usage: kebab-app-cryptex.py --root MOUNTED_APP_CRYPTEX --out PROPERTY_FILE
       kebab-app-cryptex.py --image 087-86715-047.dmg --out PROPERTY_FILE
"""
import argparse
import hashlib
import json
import os
import stat
import struct
import zlib
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--image', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    if (a.root is None) == (a.image is None):
        raise SystemExit('give exactly one of --root and --image')
    if a.image is not None:
        image = a.image.read_bytes()
        if len(image) != 10485760 or image[32:36] != b'NXSB' or struct.unpack_from('<IQ', image, 36) != (4096, 2560):
            raise SystemExit(f'{a.image}: not the 20H392 App cryptex image (a 10,485,760-byte APFS container)')
        packed = zlib.compress(image, 9)
        digest = hashlib.sha256(image).digest()
        value = b'KAPPI001' + struct.pack('<II', len(packed), len(image)) + digest + packed
        a.out.write_bytes(value)
        summary = {'image': str(a.image), 'image_bytes': len(image), 'image_sha256': digest.hex(),
                   'property': str(a.out), 'property_bytes': len(value), 'property_sha256': hashlib.sha256(value).hexdigest()}
        a.out.with_suffix(a.out.suffix + '.json').write_text(json.dumps(summary, indent=1) + '\n')
        print(json.dumps(summary, indent=2))
        return
    entries, record = [], []
    dirs = files = total = 0
    for here, subdirs, names in os.walk(a.root, followlinks=False):
        subdirs.sort()
        rel_here = os.path.relpath(here, a.root)
        for name, want_dir in [(n, True) for n in subdirs] + [(n, False) for n in sorted(names)]:
            full = os.path.join(here, name)
            rel = os.path.normpath(os.path.join(rel_here, name)) if rel_here != '.' else name
            st = os.lstat(full)
            if rel in ('.fseventsd', '.Trashes', '.Spotlight-V100'):
                raise SystemExit(f'{rel}: host metadata in the image; mount it read-only and untouched')
            encoded = rel.encode()
            if len(encoded) > 900 or b'//' in encoded or encoded.startswith(b'/'):
                raise SystemExit(f'{rel}: path not accepted')
            mode = stat.S_IMODE(st.st_mode)
            if want_dir and stat.S_ISDIR(st.st_mode):
                entries.append(struct.pack('<BBHII', 1, 0, len(encoded), mode, 0) + encoded)
                dirs += 1
            elif not want_dir and stat.S_ISREG(st.st_mode):
                data = Path(full).read_bytes()
                entries.append(struct.pack('<BBHII', 2, 0, len(encoded), mode, len(data)) + encoded + data)
                record.append({'path': rel, 'mode': oct(mode), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
                files += 1
                total += len(data)
            else:
                raise SystemExit(f'{rel}: neither a directory nor a regular file')
    # os.walk lists a directory's subdirectories before descending, so every directory precedes its contents
    archive = b'KAPPCX01' + struct.pack('<II', len(entries), 0) + b''.join(entries)
    digest = hashlib.sha256(archive).digest()
    packed = zlib.compress(archive, 9)
    value = b'KAPPZ001' + struct.pack('<II', len(packed), len(archive)) + digest + packed
    a.out.write_bytes(value)
    summary = {'root': str(a.root), 'property': str(a.out), 'property_bytes': len(value),
               'property_sha256': hashlib.sha256(value).hexdigest(), 'archive_bytes': len(archive),
               'archive_sha256': digest.hex(), 'compressed_bytes': len(packed), 'directories': dirs, 'files': files,
               'file_bytes': total, 'entries': record}
    a.out.with_suffix(a.out.suffix + '.json').write_text(json.dumps(summary, indent=1) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k != 'entries'}, indent=2))


if __name__ == '__main__':
    main()
