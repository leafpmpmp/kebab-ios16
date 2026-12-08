#!/usr/bin/env python3
"""Build the 20H392 trust-cache bundle for DarwinBoot.

Module 0 is the OS StaticTrustCache, module 1 the Cryptex1,SystemTrustCache, and with --app
(2026-12-08, kebab 0019) module 2 the Cryptex1,AppTrustCache: the cdhashes of the App cryptex
(Safari's daemons) that 0019 stages on Preboot. All are Apple's unchanged IM4P payloads: no cdhash
is added or rewritten. The App module's path and SHA-384 come from the IPSW's BuildManifest.

This reuses the IM4P parser, the module checks, the pinned donor hashes and
the Python port of DarwinBoot's ValidTrustCaches from UniXNU-nuwa's
scripts/build-ios16-system-trust-bundle.py. That script itself expects a
Windows/WSL layout, so only its functions are imported here.

usage: kebab-trust-bundle.py --ipsw IPSW --nuwa NUWA_SCRIPT --output BUNDLE [--app]
"""
import argparse
import hashlib
import importlib.util
import json
import plistlib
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
    parser.add_argument('--app', action='store_true', help='add Cryptex1,AppTrustCache as module 2')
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

    if args.app:
        manifest = plistlib.loads(archive.read('BuildManifest.plist'))
        found = {(bi['Manifest']['Cryptex1,AppTrustCache']['Info']['Path'],
                  bytes(bi['Manifest']['Cryptex1,AppTrustCache']['Digest']))
                 for bi in manifest['BuildIdentities'] if 'Cryptex1,AppTrustCache' in bi['Manifest']}
        nuwa.require(len(found) == 1, 'BuildManifest: not exactly one Cryptex1,AppTrustCache')
        member, digest = found.pop()
        raw = archive.read(member)
        nuwa.require(hashlib.sha384(raw).digest() == digest, f'{member}: differs from the BuildManifest digest')
        payload, entries = nuwa.module(member.rsplit('/', 1)[-1], nuwa.im4p_payload(raw))
        modules.append(payload)
        report.append({'component': 'Cryptex1,AppTrustCache', 'member': member,
                       'im4p_sha256': nuwa.sha(raw), 'entries': entries,
                       'module_bytes': len(payload), 'module_sha256': nuwa.sha(payload)})

    # The offset table is 4 + 4 * count bytes; the modules follow it in order.
    offsets, at = [], 4 + 4 * len(modules)
    for module in modules:
        offsets.append(at)
        at += len(module)
    bundle = struct.pack('<I', len(modules)) + struct.pack(f'<{len(modules)}I', *offsets) + b''.join(modules)
    nuwa.require(nuwa.valid(bundle), 'bundle rejected by the ValidTrustCaches port')
    count, offsets, parsed = nuwa.parsed(bundle)
    nuwa.require(count == len(modules) and [m['entries'] for m in parsed] == [r['entries'] for r in report],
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
