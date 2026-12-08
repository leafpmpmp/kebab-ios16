#!/usr/bin/env python3
"""Replace one existing string property of an ADT's /product node.

Used for /product/artwork-display-gamut (P3 -> sRGB, 2026-12-08). libMobileGestalt answers its
"artwork display gamut is P3" key (Aixt/MEN2O2B7f+8m4TxUA) from this property alone. That answer
turns on CoreAnimation's deep (CIF10) framebuffer in backboardd (CADeviceUseCIF10), which makes the
display report extended colour. SpringBoard then requests 'w30r' app snapshots, and CoreAnimation's
CPU renderer, the only one we have, draws only into 'BGRA'. The display path here is 8-bit BGRA with
no colour management, so sRGB is the honest description.

The old value is pinned (--expect), the new one is written NUL-terminated like the original, and
the edit is checked by putting the old value back and comparing with the input bytes.

usage: kebab-adt-product.py --in ADT --out NEW_ADT --name artwork-display-gamut --expect P3 --string sRGB
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


def load_adt_module():
    path = Path(__file__).with_name('kebab-adt.py')
    spec = importlib.util.spec_from_file_location('kebab_adt', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--in', dest='src', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--expect', required=True, help='current string value (without the NUL)')
    parser.add_argument('--string', required=True, help='new string value (without the NUL)')
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    old = a.expect.encode() + b'\0'
    new = a.string.encode() + b'\0'
    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    product = adt.child(tree, 'product')
    hits = [i for i, (k, _) in enumerate(product[0]) if k == a.name]
    if len(hits) != 1:
        raise SystemExit(f'/product has {len(hits)} copies of {a.name}')
    index = hits[0]
    if product[0][index][1] != old:
        raise SystemExit(f'/product/{a.name} is {product[0][index][1]!r}, not {old!r}')
    product[0][index] = (a.name, new)
    result = adt.encode(tree)
    product[0][index] = (a.name, old)
    if adt.encode(tree) != data:
        raise SystemExit('putting the old value back must give the input bytes')
    check, end = adt.parse(result)
    if end != len(result) or dict(adt.child(check, 'product')[0]).get(a.name) != new:
        raise SystemExit('readback failed')
    a.out.write_bytes(result)
    print(json.dumps({'input_sha256': hashlib.sha256(data).hexdigest(), 'output': str(a.out),
                      'bytes': len(result), 'sha256': hashlib.sha256(result).hexdigest(),
                      'changed': {f'/product/{a.name}': [a.expect, a.string]}}, indent=2))


if __name__ == '__main__':
    main()
