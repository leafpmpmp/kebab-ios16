#!/usr/bin/env python3
"""Put a measured offline-Setup plan into an ADT's /chosen.

bsd/kern/kebab_offline_setup_impl.h kebab_offline_setup_once() runs once,
before launchd, when /chosen has both:

  hios-offline-setup-plan    the packet from make-offline-plan.py (<= 128 KiB,
                             magic 'OSP1', version 1, mode 1 apply / 2 rollback)
  hios-offline-dataark-path  the System DataArk path, NUL-terminated, exactly
                             /private/var/containers/Data/System/<UUID>/Library/internal/data_ark.plist

If the kernel refuses or cannot finish the plan it panics before launchd, so
an image with these properties must be booted once only and then replaced by
one without them.

The edit is checked by removing both properties again and comparing with the
input bytes.

usage: kebab-adt-offline-plan.py --in ADT --plan PLAN.bin --dataark-path PATH --out NEW_ADT
"""
import argparse
import hashlib
import importlib.util
import json
import re
import struct
from pathlib import Path

ARK = re.compile(r'/private/var/containers/Data/System/[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}/Library/internal/data_ark\.plist')


def load_adt_module():
    path = Path(__file__).with_name('kebab-adt.py')
    spec = importlib.util.spec_from_file_location('kebab_adt', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--in', dest='src', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--dataark-path', required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    plan = a.plan.read_bytes()
    magic, version, mode, count = struct.unpack_from('<4I', plan, 0)
    if magic != 0x3150534f or version != 1 or mode not in (1, 2) or not 1 <= count <= 4 or len(plan) > 131072:
        raise SystemExit('not an offline-Setup plan packet')
    if not ARK.fullmatch(a.dataark_path):
        raise SystemExit('DataArk path does not have the fixed shape')
    path = a.dataark_path.encode() + b'\0'
    if len(path) > 160:
        raise SystemExit('DataArk path longer than the kernel buffer')
    props = [('hios-offline-setup-plan', plan), ('hios-offline-dataark-path', path)]

    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    chosen = adt.child(tree, 'chosen')
    keys = [k for k, _ in chosen[0]]
    if any(k in keys for k, _ in props):
        raise SystemExit('a plan is already present in /chosen')
    original = list(chosen[0])
    chosen[0].extend(props)
    result = adt.encode(tree)
    chosen[0][:] = original
    if adt.encode(tree) != data:
        raise SystemExit('every earlier ADT byte must survive')
    check, end = adt.parse(result)
    values = dict(adt.child(check, 'chosen')[0])
    if end != len(result) or any(values.get(k) != v for k, v in props):
        raise SystemExit('readback failed')
    a.out.write_bytes(result)
    print(json.dumps({
        'input_sha256': hashlib.sha256(data).hexdigest(), 'output': str(a.out), 'bytes': len(result),
        'sha256': hashlib.sha256(result).hexdigest(), 'plan_bytes': len(plan),
        'plan_sha256': hashlib.sha256(plan).hexdigest(), 'plan_mode': 'apply' if mode == 1 else 'rollback',
        'plan_entries': count,
    }, indent=2))


if __name__ == '__main__':
    main()
