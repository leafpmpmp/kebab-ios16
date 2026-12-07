#!/usr/bin/env python3
"""Add the 20H392 development activation decision properties to an existing ADT.

The fork's make-kebab-adt.py adds these with --development-activation-profile
20H392 (it needs --iphone-identity), but it also writes a fresh random-seed and
boot-nonce on every run. PLAN.md keeps our ADT fixed, so this tool edits the
existing file instead and changes nothing else:

  /chosen/certificate-production-status   u32le 0
  /chosen/effective-production-status-ap  u32le 0
  /chosen/certificate-security-mode       u32le 1
  /chosen/effective-security-mode-sep     u32le 1

They go where make-kebab-adt.py puts them: before darwinboot-memory-size (or at
the end of /chosen when that property is absent). With them, the original
mobileactivationd takes its devfused-undemoted branch and reports a local
"Activated" development state (fork docs/OFFLINE-SETUP-0536.md). That is not
Apple activation, a signed record, or proof of any Apple fuse or SEP state.

The edit is checked by removing the four properties again and comparing with
the input bytes.

usage: kebab-adt-activation.py --in ADT --out NEW_ADT
"""
import argparse
import hashlib
import importlib.util
import json
import struct
from pathlib import Path

PROPS = [
    ('certificate-production-status', struct.pack('<I', 0)),
    ('effective-production-status-ap', struct.pack('<I', 0)),
    ('certificate-security-mode', struct.pack('<I', 1)),
    ('effective-security-mode-sep', struct.pack('<I', 1)),
]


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
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    adt = load_adt_module()
    data = a.src.read_bytes()
    tree, end = adt.parse(data)
    if end != len(data) or adt.encode(tree) != data:
        raise SystemExit('input ADT does not round-trip')
    chosen = adt.child(tree, 'chosen')
    keys = [k for k, _ in chosen[0]]
    present = [k for k, _ in PROPS if k in keys]
    if present:
        raise SystemExit(f'already present in /chosen: {present}')
    original = list(chosen[0])
    at = keys.index('darwinboot-memory-size') if 'darwinboot-memory-size' in keys else len(keys)
    chosen[0][at:at] = PROPS
    result = adt.encode(tree)
    chosen[0][:] = original
    if adt.encode(tree) != data:
        raise SystemExit('every earlier ADT byte must survive')
    check, end = adt.parse(result)
    values = dict(adt.child(check, 'chosen')[0])
    if end != len(result) or any(values.get(k) != v for k, v in PROPS):
        raise SystemExit('readback failed')
    a.out.write_bytes(result)
    print(json.dumps({
        'input_sha256': hashlib.sha256(data).hexdigest(),
        'output': str(a.out), 'bytes': len(result), 'sha256': hashlib.sha256(result).hexdigest(),
        'added': {k: struct.unpack('<I', v)[0] for k, v in PROPS},
        'inserted_before': keys[at] if at < len(keys) else None,
    }, indent=2))


if __name__ == '__main__':
    main()
