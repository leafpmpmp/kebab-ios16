#!/usr/bin/env python3
"""Add an empty node (only its "name" property) under an existing ADT node.

Used for launchd's _LimitLoadToDeviceTree conditions: launchd asks the kernel whether any entry
of the IODeviceTree plane has a given name (io_device_tree_entry_exists_with_name), and loads
wifid only when one is called "wlan" or "marconi-wifi". A child of /chosen is in that plane but
is never published as an IOService, so IOService matching (fairplayd looks for a "wlan" service)
sees nothing new. Refuses a name that already exists anywhere in the tree, and checks the edit by
removing the node again and comparing with the input bytes.

usage: kebab-adt-node.py --in ADT --out NEW_ADT --parent /chosen --name wlan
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


def names(node):
    yield dict(node[0]).get('name', b'').rstrip(b'\0').decode(errors='replace')
    for c in node[1]:
        yield from names(c)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--in', dest='src', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--parent', required=True, help='path of the parent node, e.g. /chosen')
    parser.add_argument('--name', required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    if not a.name or len(a.name.encode()) > 31 or '/' in a.name:
        raise SystemExit(f'bad --name {a.name!r}')
    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    if a.name in set(names(tree)):
        raise SystemExit(f'a node named {a.name!r} exists already')
    parent = tree
    for part in [p for p in a.parent.split('/') if p]:
        parent = adt.child(parent, part)
    node = ([('name', a.name.encode() + b'\0')], [])
    parent[1].append(node)
    result = adt.encode(tree)
    parent[1].pop()
    if adt.encode(tree) != data:
        raise SystemExit('every earlier ADT byte must survive')
    check, end = adt.parse(result)
    if end != len(result) or list(names(check)).count(a.name) != 1:
        raise SystemExit('readback failed')
    a.out.write_bytes(result)
    print(json.dumps({'input_sha256': hashlib.sha256(data).hexdigest(), 'output': str(a.out), 'bytes': len(result),
                      'sha256': hashlib.sha256(result).hexdigest(), 'added_node': f'{a.parent.rstrip("/")}/{a.name}'},
                     indent=2))


if __name__ == '__main__':
    main()
