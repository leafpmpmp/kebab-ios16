#!/usr/bin/env python3
"""Build the 20H392 trust-cache bundle for DarwinBoot.

Module 0 is the OS StaticTrustCache, module 1 the Cryptex1,SystemTrustCache, and with --app
(2026-12-08, kebab 0019) module 2 the Cryptex1,AppTrustCache: the cdhashes of the App cryptex
(Safari's daemons) that 0019 stages on Preboot. All are Apple's unchanged IM4P payloads: no cdhash
is added or rewritten. The App module's path and SHA-384 come from the IPSW's BuildManifest.

With --owner MACHO... (2026-12-11, stage 3 step 2; the owner's rule decision 1) one more module follows
Apple's: the owner module, with exactly the cdhashes of the given Mach-O files (our builds of the
NativeAdrenoMetal plug-in and Turnip). Each cdhash is computed here from the file's one CodeDirectory
(SHA-256, ad hoc) and, where codesign exists, compared with what codesign reports. The entries take the
form 219 of Apple's own take: hash type 2, flags 0, constraint category 0. The module's UUID is derived
from its entries and must differ from every other module's. Our kernel loads every module after the first
two as an engineering trust cache (its DEVELOPMENT configuration allows them); kebab 0071's TRUST? shows
whether it did.

This reuses the IM4P parser, the module checks, the pinned donor hashes and
the Python port of DarwinBoot's ValidTrustCaches from UniXNU-nuwa's
scripts/build-ios16-system-trust-bundle.py. That script itself expects a
Windows/WSL layout, so only its functions are imported here.

usage: kebab-trust-bundle.py --ipsw IPSW --nuwa NUWA_SCRIPT --output BUNDLE [--app] [--owner MACHO...]
"""
import argparse
import hashlib
import importlib.util
import json
import plistlib
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path


def load(path):
    spec = importlib.util.spec_from_file_location('nuwa_trust_bundle', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def code_directory(path):
    """The cdhash of a thin arm64 Mach-O signed with exactly one SHA-256 CodeDirectory, and that CodeDirectory's fields."""
    data = path.read_bytes()
    def need(condition, message):
        if not condition:
            raise SystemExit(f'{path}: {message}')
    need(len(data) >= 32 and struct.unpack_from('<I', data)[0] == 0xfeedfacf, 'not a thin 64-bit Mach-O')
    cputype, cpusubtype, _, ncmds, sizeofcmds = struct.unpack_from('<IIIII', data, 4)
    need(cputype == 0x0100000c and cpusubtype & 0x00ffffff == 0, 'not arm64')
    signature, at = None, 32
    for _ in range(ncmds):
        need(at + 8 <= 32 + sizeofcmds, 'load commands overrun')
        cmd, size = struct.unpack_from('<II', data, at)
        need(size >= 8, 'bad load command size')
        if cmd == 0x1d:                                   # LC_CODE_SIGNATURE
            need(signature is None, 'two code signatures')
            signature = struct.unpack_from('<II', data, at + 8)
        at += size
    need(signature is not None, 'not signed')
    offset, length = signature
    need(offset + length <= len(data), 'signature outside the file')
    blob = data[offset:offset + length]
    magic, _, count = struct.unpack_from('>III', blob)
    need(magic == 0xfade0cc0, 'not an embedded signature')
    directories = []
    for index in range(count):
        slot, start = struct.unpack_from('>II', blob, 12 + 8 * index)
        kind, size = struct.unpack_from('>II', blob, start)
        if kind == 0xfade0c02:
            directories.append((slot, blob[start:start + size]))
    need(len(directories) == 1 and directories[0][0] == 0, 'not exactly one CodeDirectory (slot 0)')
    directory = directories[0][1]
    flags, _, ident = struct.unpack_from('>III', directory, 12)
    hash_size, hash_type = directory[36], directory[37]
    need(hash_type == 2 and hash_size == 32, 'CodeDirectory is not SHA-256')
    need(flags & 0x2, 'not ad hoc signed')
    identifier = directory[ident:directory.index(b'\0', ident)].decode()
    cdhash = hashlib.sha256(directory).digest()[:20]
    if shutil.which('codesign'):
        shown = subprocess.run(['codesign', '-d', '--verbose=4', str(path)], capture_output=True, text=True).stderr
        need(f'CDHash={cdhash.hex()}' in shown.splitlines(), 'codesign reports another cdhash')
    return cdhash, {'file': path.name, 'sha256': hashlib.sha256(data).hexdigest(), 'cdhash': cdhash.hex(),
                    'identifier': identifier, 'hash_type': hash_type}


def owner_module(nuwa, paths, others):
    """Version 2 module: header (version, UUID, count), then sorted 24-byte entries (cdhash, hash type 2, flags 0, category 0, 0)."""
    found = [code_directory(path) for path in paths]
    hashes = sorted(cdhash for cdhash, _ in found)
    nuwa.require(len(set(hashes)) == len(hashes), 'owner: the same cdhash twice')
    uuid = hashlib.sha256(b'kebab owner trust module\0' + b''.join(hashes)).digest()[:16]
    nuwa.require(all(module[4:20] != uuid for module in others), 'owner: UUID already used by a module')
    for module in others:
        entries = struct.unpack_from('<I', module, 20)[0]
        present = {module[24 + 24 * k:44 + 24 * k] for k in range(entries)}
        nuwa.require(not present & set(hashes), 'owner: a cdhash Apple\'s modules already hold')
    payload = struct.pack('<I16sI', 2, uuid, len(hashes)) + b''.join(h + bytes((2, 0, 0, 0)) for h in hashes)
    payload, entries = nuwa.module('owner', payload)
    return payload, {'component': 'owner', 'files': [record for _, record in found], 'entries': entries,
                     'uuid': uuid.hex(), 'hash_type': 2, 'flags': 0, 'constraint_category': 0,
                     'module_bytes': len(payload), 'module_sha256': nuwa.sha(payload)}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ipsw', type=Path, required=True)
    parser.add_argument('--nuwa', type=Path, required=True,
                        help='path to UniXNU-nuwa/scripts/build-ios16-system-trust-bundle.py')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--app', action='store_true', help='add Cryptex1,AppTrustCache as module 2')
    parser.add_argument('--owner', type=Path, nargs='+', metavar='MACHO',
                        help='add the owner module, last, with these files\' cdhashes')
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

    if args.owner:
        payload, record = owner_module(nuwa, args.owner, modules)
        modules.append(payload)
        report.append(record)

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
               'valid_trust_caches_port': True, 'cdhashes_changed': False, 'owner_module': bool(args.owner)}
    args.output.with_suffix(args.output.suffix + '.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
