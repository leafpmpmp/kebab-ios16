#!/usr/bin/env python3
"""Build the two-module 20H392 trust-cache bundle for DarwinBoot.

Module 0 is the OS StaticTrustCache, module 1 the Cryptex1,SystemTrustCache.
Both are Apple's unchanged IM4P payloads: no cdhash is added or rewritten.

This reuses the IM4P parser, the module checks, the pinned donor hashes and
the Python port of DarwinBoot's ValidTrustCaches from UniXNU-nuwa's
scripts/build-ios16-system-trust-bundle.py. That script itself expects a
Windows/WSL layout, so only its functions are imported here.

usage: kebab-trust-bundle.py --ipsw IPSW --nuwa NUWA_SCRIPT --output BUNDLE
"""
import argparse
import hashlib
import importlib.util
import json
import struct
import zipfile
from pathlib import Path


def load(path):
    spec = importlib.util.spec_from_file_location('nuwa_trust_bundle', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ipsw', type=Path, required=True)
    parser.add_argument('--nuwa', type=Path, required=True,
                        help='path to UniXNU-nuwa/scripts/build-ios16-system-trust-bundle.py')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f'{args.output} exists; refusing to overwrite')

    nuwa = load(args.nuwa)
    archive = zipfile.ZipFile(args.ipsw)
    modules, report = [], []
    for component, name in ((nuwa.OS, 'StaticTrustCache'),
                            (nuwa.SYSTEM, 'Cryptex1,SystemTrustCache')):
        raw = archive.read(component['member'])
        nuwa.require(nuwa.sha(raw) == component['sha256'],
                     f'{component["member"]}: SHA-256 differs from the pinned donor')
        nuwa.require(hashlib.sha384(raw).hexdigest() == component['digest_sha384'],
                     f'{component["member"]}: differs from the BuildManifest digest')
        payload, entries = nuwa.module(component['file'], nuwa.im4p_payload(raw))
        modules.append(payload)
        report.append({'component': name, 'member': component['member'],
                       'im4p_sha256': component['sha256'], 'entries': entries,
                       'module_bytes': len(payload), 'module_sha256': nuwa.sha(payload)})

    os_module, system_module = modules
    # Count 2: the offset table is 4 + 2 * 4 bytes, so the modules start at 12 and after module 0.
    bundle = (struct.pack('<I', 2) + struct.pack('<II', 12, 12 + len(os_module))
              + os_module + system_module)
    nuwa.require(nuwa.valid(bundle), 'bundle rejected by the ValidTrustCaches port')
    count, offsets, parsed = nuwa.parsed(bundle)
    nuwa.require(count == 2 and [m['entries'] for m in parsed] == [r['entries'] for r in report],
                 'bundle readback does not match its modules')

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(bundle)
    summary = {'bundle': str(args.output), 'bytes': len(bundle), 'sha256': nuwa.sha(bundle),
               'offsets': offsets, 'modules': report,
               'valid_trust_caches_port': True, 'cdhashes_changed': False}
    args.output.with_suffix(args.output.suffix + '.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
