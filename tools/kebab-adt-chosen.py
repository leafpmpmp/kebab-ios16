#!/usr/bin/env python3
"""Add new properties to an existing ADT's /chosen, each from a file.

Used for owner-measured one-shot inputs such as hios-launchd-disabled (kernel
patch 0010). Refuses a property that already exists, and checks the edit by
removing the new properties again and comparing with the input bytes.

usage: kebab-adt-chosen.py --in ADT --out NEW_ADT --prop NAME=FILE [--prop NAME=FILE ...]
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
    parser.add_argument('--prop', action='append', required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    props = []
    for item in a.prop:
        name, _, file = item.partition('=')
        if not name or not file or len(name.encode()) > 31:
            raise SystemExit(f'bad --prop {item!r}')
        props.append((name, Path(file).read_bytes()))
    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    chosen = adt.child(tree, 'chosen')
    keys = {k for k, _ in chosen[0]}
    if any(name in keys for name, _ in props):
        raise SystemExit('a property is already present in /chosen')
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
    print(json.dumps({'input_sha256': hashlib.sha256(data).hexdigest(), 'output': str(a.out),
                      'bytes': len(result), 'sha256': hashlib.sha256(result).hexdigest(),
                      'added': {k: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for k, v in props}},
                     indent=2))


if __name__ == '__main__':
    main()
