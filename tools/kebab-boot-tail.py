#!/usr/bin/env python3
"""Append a block to a boot_b image at a fixed offset (kebab 0072: the GPU overlay's staging boot).

The phone's boot_b is 96 MiB and our boot image 74,199,040 bytes. The bootloader loads only what the image's header
names, so bytes after the image are free for us: the staging boot's kernel reads them back, read-only, through
kebab_ufs_boot_b_read(). The output is the image, zeros up to --offset, the blob, and zeros up to a whole 4096-byte
block; flashing it is the usual boot_b flash.

usage: kebab-boot-tail.py --image IMG --blob BLOB --offset 0x4800000 --partition-bytes 0x6000000 --out OUT
"""
import argparse
import hashlib
import json
from pathlib import Path

BLOCK = 4096


def number(text):
    return int(text, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--blob', type=Path, required=True)
    parser.add_argument('--offset', type=number, required=True)
    parser.add_argument('--partition-bytes', type=number, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    record = a.out.with_name(a.out.name + '.json')
    for path in (a.out, record):
        if path.exists():
            raise SystemExit(f'{path} exists; refusing to overwrite')
    image = a.image.read_bytes()
    blob = a.blob.read_bytes()
    if image[:8] != b'ANDROID!':
        raise SystemExit(f'{a.image}: not an Android boot image')
    if a.offset % BLOCK or a.partition_bytes % BLOCK or len(image) > a.offset:
        raise SystemExit('the offset must be block aligned and after the image')
    out = image + bytes(a.offset - len(image)) + blob
    out += bytes(-len(out) % BLOCK)
    if len(out) > a.partition_bytes:
        raise SystemExit(f'{len(out)} bytes do not fit boot_b ({a.partition_bytes})')
    a.out.write_bytes(out)
    summary = {
        'out': str(a.out), 'bytes': len(out), 'sha256': hashlib.sha256(out).hexdigest(),
        'image': {'file': str(a.image), 'bytes': len(image), 'sha256': hashlib.sha256(image).hexdigest()},
        'blob': {'file': str(a.blob), 'bytes': len(blob), 'sha256': hashlib.sha256(blob).hexdigest(),
                 'offset': a.offset},
        'partition_bytes': a.partition_bytes,
    }
    record.write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
