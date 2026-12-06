#!/usr/bin/env python3
"""Build kebab's Apple device tree (ADT) for the iOS 16 route.

1. Runs the fork's scripts/make-kebab-adt.py with the settings passed here.
2. Adds /arm-io/kebab-display, the GOP screen declaration from
   scripts/driver-standardization/adt-gop-display.py.
3. Sets /defaults/kebab,hid-input, the input mask from
   scripts/boot123-20261029/adt-hid-input.py (3 = keys and touch).

Steps 2 and 3 repeat those scripts' edits on the ADT file itself, because the
scripts only work on a packed payload and import the unpublished
pack-payload.py and owned-memory.py. Like the originals, each edit is checked
by undoing it and comparing with the previous bytes.

usage: kebab-adt.py --repo UNIXNU_KEBAB --output ADT [--hid-mask 3] -- MAKE_KEBAB_ADT_ARGS...
"""
import argparse
import copy
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

DISPLAY_NODE = ([('name', b'kebab-display\0'), ('device_type', b'display-subsystem\0'),
                 ('compatible', b'unixnu,kebab-gop-display\0')], [])


def parse(data, at=0):
    """One ADT node: (properties, children), as in scripts/refresh_owner_manifest.py."""
    count, nchildren = struct.unpack_from('<II', data, at)
    at += 8
    props, children = [], []
    for _ in range(count):
        key, size = struct.unpack_from('<32sI', data, at)
        at += 36
        props.append((key.rstrip(b'\0').decode(), data[at:at + size]))
        at += (size + 3) & ~3
    for _ in range(nchildren):
        child, at = parse(data, at)
        children.append(child)
    return (props, children), at


def encode(node):
    props, children = node
    out = struct.pack('<II', len(props), len(children))
    for key, value in props:
        out += struct.pack('<32sI', key.encode(), len(value)) + value + bytes(-len(value) % 4)
    return out + b''.join(encode(child) for child in children)


def child(tree, name):
    matches = [c for c in tree[1] if dict(c[0]).get('name') == name.encode() + b'\0']
    assert len(matches) == 1, f'expected one /{name} node, found {len(matches)}'
    return matches[0]


def add_display(adt):
    tree, end = parse(adt)
    assert end == len(adt) and encode(tree) == adt
    armio = child(tree, 'arm-io')
    displays = [c for c in armio[1] if dict(c[0]).get('device_type', b'').rstrip(b'\0')
                in (b'display-subsystem', b'ext-display-subsystem')]
    assert not displays, 'a display node already exists; it must not be counted twice'
    armio[1].append(copy.deepcopy(DISPLAY_NODE))
    result = encode(tree)
    armio[1].pop()
    assert encode(tree) == adt, 'every earlier ADT byte must survive'
    return result


def set_hid_mask(adt, mask):
    assert mask in (1, 2, 3)
    tree, end = parse(adt)
    assert end == len(adt)
    defaults = child(tree, 'defaults')
    original = list(defaults[0])
    defaults[0][:] = [(k, v) for k, v in original if k != 'kebab,hid-input']
    defaults[0].append(('kebab,hid-input', struct.pack('<I', mask)))
    result = encode(tree)
    defaults[0][:] = original
    assert encode(tree) == adt, 'every earlier ADT byte must survive'
    return result


def summary(adt):
    tree, _ = parse(adt)
    chosen = dict(child(tree, 'chosen')[0])
    product = dict(child(tree, 'product')[0]) if any(
        dict(c[0]).get('name') == b'product\0' for c in tree[1]) else {}
    text = lambda v: v.rstrip(b'\0').decode(errors='replace')
    manifest = chosen.get('owner-boot-manifest', b'')
    return {
        'bytes': len(adt), 'sha256': hashlib.sha256(adt).hexdigest(),
        'model': text(dict(tree[0]).get('model', b'')),
        'product': {k: text(v) for k, v in product.items() if k in ('product-name', 'product-type')},
        'chosen_keys': sorted(chosen),
        'boot_manifest_hash': chosen.get('boot-manifest-hash', b'').hex().upper(),
        'boot_manifest_hash_matches_manifest': bool(manifest) and
            hashlib.sha384(manifest).digest() == chosen.get('boot-manifest-hash'),
        'owner_manifest_domain': text(chosen.get('owner-boot-manifest-domain', b'')),
        'root_matching': text(chosen.get('root-matching', b'')),
        'display_scale': struct.unpack('<I', chosen['display-scale'])[0] if 'display-scale' in chosen else None,
        'chip_id': hex(struct.unpack('<I', chosen['chip-id'])[0]) if 'chip-id' in chosen else None,
        'unique_chip_id_set': 'unique-chip-id' in chosen,
        'kebab_display': any(dict(c[0]).get('name') == b'kebab-display\0' for c in child(tree, 'arm-io')[1]),
        'hid_input': struct.unpack('<I', dict(child(tree, 'defaults')[0])['kebab,hid-input'])[0]
            if 'kebab,hid-input' in dict(child(tree, 'defaults')[0]) else None,
    }


def main():
    argv = sys.argv[1:]
    passthrough = argv[argv.index('--') + 1:] if '--' in argv else []
    own = argv[:argv.index('--')] if '--' in argv else argv
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--repo', type=Path, required=True, help='UniXNU-kebab checkout')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--hid-mask', type=int, default=3, choices=(1, 2, 3))
    args = parser.parse_args(own)
    if args.output.exists():
        raise SystemExit(f'{args.output} exists; refusing to overwrite')

    with tempfile.TemporaryDirectory(prefix='kebab-adt-') as scratch:
        base = Path(scratch) / 'base.adt'
        # make-kebab-adt.py prints its own status; keep stdout for this tool's JSON.
        subprocess.run([sys.executable, str(args.repo / 'scripts/make-kebab-adt.py'),
                        '--output', str(base), *passthrough], check=True, stdout=sys.stderr)
        adt = base.read_bytes()
    with_display = add_display(adt)
    final = set_hid_mask(with_display, args.hid_mask)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(final)
    info = summary(final)
    # The platform seed is private: record that it was passed, not its value.
    info['make_kebab_adt_args'] = ['<platform seed>' if i and passthrough[i - 1] == '--unique-chip-id'
                                   else value for i, value in enumerate(passthrough)]
    info['steps_sha256'] = {'make-kebab-adt': hashlib.sha256(adt).hexdigest(),
                            '+kebab-display': hashlib.sha256(with_display).hexdigest(),
                            '+hid-input': info['sha256']}
    args.output.with_suffix(args.output.suffix + '.json').write_text(json.dumps(info, indent=2) + '\n')
    print(json.dumps(info, indent=2))


if __name__ == '__main__':
    main()
