#!/usr/bin/env python3
"""Add new properties to an existing ADT's /chosen, each from a file.

Used for owner-measured one-shot inputs such as hios-launchd-disabled (kernel
patch 0010). --prop refuses a property that already exists; --replace refuses one
that doesn't. The edit is checked by undoing it (removing the new properties and
putting the replaced values back) and comparing with the input bytes.

usage: kebab-adt-chosen.py --in ADT --out NEW_ADT [--prop NAME=FILE ...] [--replace NAME=FILE ...]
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
    parser.add_argument('--prop', action='append', default=[])
    parser.add_argument('--replace', action='append', default=[])
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    if not a.prop and not a.replace:
        raise SystemExit('nothing to do: give --prop or --replace')

    def read_items(items, flag):
        out = []
        for item in items:
            name, _, file = item.partition('=')
            if not name or not file or len(name.encode()) > 31:
                raise SystemExit(f'bad {flag} {item!r}')
            out.append((name, Path(file).read_bytes()))
        return out
    props = read_items(a.prop, '--prop')
    replaced = read_items(a.replace, '--replace')
    if len({k for k, _ in props + replaced}) != len(props) + len(replaced):
        raise SystemExit('a property is named twice')
    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    chosen = adt.child(tree, 'chosen')
    keys = {k for k, _ in chosen[0]}
    if any(name in keys for name, _ in props):
        raise SystemExit('a property is already present in /chosen')
    if any(name not in keys for name, _ in replaced):
        raise SystemExit('a property to replace is not in /chosen')
    original = list(chosen[0])
    old_values = {}
    new_values = dict(replaced)
    for i, (k, v) in enumerate(chosen[0]):
        if k in new_values:
            old_values[k] = v
            chosen[0][i] = (k, new_values[k])
    chosen[0].extend(props)
    result = adt.encode(tree)
    chosen[0][:] = original
    if adt.encode(tree) != data:
        raise SystemExit('every earlier ADT byte must survive')
    check, end = adt.parse(result)
    values = dict(adt.child(check, 'chosen')[0])
    if end != len(result) or any(values.get(k) != v for k, v in props + replaced):
        raise SystemExit('readback failed')
    a.out.write_bytes(result)
    print(json.dumps({'input_sha256': hashlib.sha256(data).hexdigest(), 'output': str(a.out),
                      'bytes': len(result), 'sha256': hashlib.sha256(result).hexdigest(),
                      'added': {k: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for k, v in props},
                      'replaced': {k: {'old_bytes': len(old_values[k]), 'old_sha256': hashlib.sha256(old_values[k]).hexdigest(),
                                       'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for k, v in replaced}},
                     indent=2))


if __name__ == '__main__':
    main()
