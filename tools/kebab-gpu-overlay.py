#!/usr/bin/env python3
"""Make the GPU overlay's records (kebab 0072, stage 3 step 3).

The kernel mounts /private/preboot/.hios-gpu-<generation> over /System/Library/Extensions, read-only and as a
union, after checking it against /chosen/hios-gpu-overlay (bsd/dev/kebab_gpu_overlay_format.h). The directory holds
NativeAdrenoMetal.bundle (the plug-in, Turnip, Info.plist, _CodeSignature) and, beside it, the plug-in's own switch
files: NativeAdrenoMetal.clients (the processes it serves) and, with --publish, NativeAdrenoMetal.publish (absent:
the plug-in only runs its self-test and publishes no device).

This writes, into --out-dir:
  hios-gpu-overlay-<generation>.bin        the manifest, for /chosen/hios-gpu-overlay
  hios-gpu-overlay-stage-<generation>.bin  the stage record, for /chosen/hios-gpu-overlay-stage (the staging boot)
  gpu-overlay-<generation>.zlib            the compressed archive, to go into boot_b at OFFSET (tools/kebab-boot-tail.py)
  gpu-overlay-<generation>.json            what went in

Directories are 0755; Mach-O files 0755, others 0644; everything root:wheel on the phone. With --trust-bundle-record,
the Mach-O files' cdhashes must be exactly the owner trust module's. Nothing that is a link, a special file or a
hidden file is taken.

usage: kebab-gpu-overlay.py --bundle NativeAdrenoMetal.bundle --clients NativeAdrenoMetal.clients [--publish]
                            --generation N [--trust-bundle-record JSON] --out-dir DIR
"""
import argparse
import hashlib
import importlib.util
import json
import re
import stat
import struct
import zlib
from pathlib import Path

OFFSET = 0x4800000           # 72 MiB into boot_b: after our 74,199,040-byte image, block aligned
PARTITION = 0x6000000        # boot_b: 96 MiB
ENTRIES_MOST = 32
PATH_MOST = 200
FILE_MOST = 64 << 20
FILES_MOST = 128 << 20
NAME = re.compile(r'[A-Za-z0-9._+-]+')
MACHO = {b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca'}


def load_trust_tool():
    path = Path(__file__).with_name('kebab-trust-bundle.py')
    spec = importlib.util.spec_from_file_location('kebab_trust_bundle', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_name(name):
    if not NAME.fullmatch(name) or name in ('.', '..') or name.startswith('.'):
        raise SystemExit(f'{name!r}: not a name the overlay takes')


def walk(source, prefix, entries):
    """source's tree, parents before their contents, names sorted."""
    for child in sorted(source.iterdir(), key=lambda p: p.name):
        check_name(child.name)
        info = child.lstat()
        rel = f'{prefix}/{child.name}'
        if stat.S_ISDIR(info.st_mode):
            entries.append(('d', rel, child))
            walk(child, rel, entries)
        elif stat.S_ISREG(info.st_mode):
            entries.append(('f', rel, child))
        else:
            raise SystemExit(f'{child}: neither a directory nor a regular file')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--clients', type=Path, required=True)
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--generation', type=int, required=True)
    parser.add_argument('--trust-bundle-record', type=Path)
    parser.add_argument('--out-dir', type=Path, required=True)
    a = parser.parse_args()
    if not 1 <= a.generation <= 9999:
        raise SystemExit('the generation is 1-9999')
    if a.bundle.name != 'NativeAdrenoMetal.bundle' or not a.bundle.is_dir() or a.bundle.is_symlink():
        raise SystemExit(f'{a.bundle}: not a NativeAdrenoMetal.bundle directory')
    if a.clients.name != 'NativeAdrenoMetal.clients' or a.clients.is_symlink() or not a.clients.is_file():
        raise SystemExit(f'{a.clients}: not a NativeAdrenoMetal.clients file')
    g = a.generation
    outputs = {kind: a.out_dir / name for kind, name in (
        ('manifest', f'hios-gpu-overlay-{g}.bin'), ('stage', f'hios-gpu-overlay-stage-{g}.bin'),
        ('blob', f'gpu-overlay-{g}.zlib'), ('record', f'gpu-overlay-{g}.json'))}
    for path in outputs.values():
        if path.exists():
            raise SystemExit(f'{path} exists; refusing to overwrite')

    tree = [('d', 'NativeAdrenoMetal.bundle', a.bundle)]
    walk(a.bundle, 'NativeAdrenoMetal.bundle', tree)
    tree.append(('f', 'NativeAdrenoMetal.clients', a.clients))
    entries = []
    for kind, rel, path in tree:
        if len(rel) > PATH_MOST:
            raise SystemExit(f'{rel}: path longer than {PATH_MOST}')
        if kind == 'd':
            entries.append({'kind': 1, 'path': rel, 'mode': 0o755, 'data': b''})
        else:
            data = path.read_bytes()
            entries.append({'kind': 2, 'path': rel, 'mode': 0o755 if data[:4] in MACHO else 0o644, 'data': data,
                            'source': path})
    if a.publish:
        entries.append({'kind': 2, 'path': 'NativeAdrenoMetal.publish', 'mode': 0o644, 'data': b''})
    if len(entries) > ENTRIES_MOST:
        raise SystemExit(f'{len(entries)} entries; at most {ENTRIES_MOST}')
    total = sum(len(e['data']) for e in entries)
    if any(len(e['data']) > FILE_MOST for e in entries) or total > FILES_MOST:
        raise SystemExit('a file larger than 64 MiB, or all files larger than 128 MiB')

    machos = []
    trust = load_trust_tool()
    for e in entries:
        if e['mode'] == 0o755 and e['kind'] == 2:
            cdhash, info = trust.code_directory(e['source'])
            machos.append({'path': e['path'], 'cdhash': cdhash.hex(), 'identifier': info['identifier']})
    if a.trust_bundle_record:
        record = json.loads(a.trust_bundle_record.read_text())
        owner = [m for m in record['modules'] if m.get('component') == 'owner']
        if len(owner) != 1:
            raise SystemExit(f'{a.trust_bundle_record}: no single owner module')
        want = sorted(f['cdhash'] for f in owner[0]['files'])
        have = sorted(m['cdhash'] for m in machos)
        if want != have:
            raise SystemExit(f'the Mach-O files\' cdhashes {have} are not the owner module\'s {want}')

    manifest = b''
    archive = b''
    for e in entries:
        path = e['path'].encode()
        digest = hashlib.sha256(e['data']).digest() if e['kind'] == 2 else bytes(32)
        e['sha256'] = digest.hex() if e['kind'] == 2 else None
        padded = path + bytes(-len(path) % 4)
        manifest += struct.pack('<BBHIQ', e['kind'], 0, len(path), e['mode'], len(e['data'])) + digest + padded
        archive += struct.pack('<BBHII', e['kind'], 0, len(path), e['mode'], len(e['data'])) + path + e['data']
    manifest = b'KGPUOV01' + struct.pack('<IIII', g, len(entries), 24 + len(manifest), 0) + manifest
    archive = b'KGPUAR01' + struct.pack('<II', len(entries), 0) + archive
    blob = zlib.compress(archive, 9)
    span = (len(blob) + 4095) & ~4095
    if OFFSET + span > PARTITION:
        raise SystemExit(f'{len(blob)} compressed bytes do not fit after 0x{OFFSET:x} in boot_b')
    stage = (b'KGPUST01' + struct.pack('<QQII', OFFSET, PARTITION, len(blob), len(archive)) +
             hashlib.sha256(blob).digest())
    assert len(stage) == 64

    a.out_dir.mkdir(parents=True, exist_ok=True)
    outputs['manifest'].write_bytes(manifest)
    outputs['stage'].write_bytes(stage)
    outputs['blob'].write_bytes(blob)
    summary = {
        'generation': g,
        'directory_on_phone': f'/private/preboot/.hios-gpu-{g}',
        'mounted_over': '/System/Library/Extensions',
        'publish': a.publish,
        'entries': [{'kind': 'directory' if e['kind'] == 1 else 'file', 'path': e['path'], 'mode': oct(e['mode']),
                     'bytes': len(e['data']), 'sha256': e['sha256']} for e in entries],
        'file_bytes': total,
        'macho_cdhashes': machos,
        'owner_module_checked': bool(a.trust_bundle_record),
        'manifest': {'file': outputs['manifest'].name, 'bytes': len(manifest),
                     'sha256': hashlib.sha256(manifest).hexdigest()},
        'stage': {'file': outputs['stage'].name, 'bytes': len(stage), 'sha256': hashlib.sha256(stage).hexdigest()},
        'archive': {'bytes': len(archive), 'sha256': hashlib.sha256(archive).hexdigest()},
        'blob': {'file': outputs['blob'].name, 'bytes': len(blob), 'sha256': hashlib.sha256(blob).hexdigest(),
                 'boot_b_offset': OFFSET, 'boot_b_bytes': PARTITION},
    }
    outputs['record'].write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({k: summary[k] for k in ('generation', 'file_bytes', 'manifest', 'stage', 'archive', 'blob')},
                     indent=2))


if __name__ == '__main__':
    main()
