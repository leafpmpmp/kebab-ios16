#!/usr/bin/env python3
"""Pack the kebab boot payload: the FAT volume DarwinBoot reads, sized to the firmware's RAM disk.

Layout and mtools settings follow UniXNU scripts/unixnu/payload.py (format 1)
and the fork's scripts/pack-fat-payload.py:

  EFI/UniXNU/unixnu.toml                    boot menu config with the kernel arguments
  EFI/UniXNU/Payloads/kernel.macho          the prelinked kernel
  EFI/UniXNU/Payloads/kernel.macho.adt      the device tree (tools/kebab-adt.py)
  EFI/UniXNU/Payloads/kernel.macho.trustcache   the trust-cache bundle

Unlike pack-fat-payload.py it does not rebuild the ADT: the ADT is fixed once
built (random boot nonce), so it is passed in.

usage: kebab-payload.py --kernel K --adt A --trust-cache T --args "..." --out payload.img
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

EPOCH = 315532800          # 1980-01-01: reproducible FAT timestamps
XNU_8796_ARGS_LIMIT = 608  # BOOT_LINE_LENGTH in xnu-8796; longer lines are cut silently
# 0x407A000 bytes (kernel 135; 64 MiB before, which kernel 135 no longer fitted): the disk KebabRamDisk registered
# for every 64 MiB payload, so the firmware reads exactly the span it always has. KebabRamDisk sizes its disk from
# the boot sector's bytes 454 to 461, where mformat writes a partition entry: the volume rounded up to whole
# 1008-sector cylinders, which for this size is the volume itself. The volume ends at FD offset 0x437A000, inside
# the payload region and the firmware's reserved "Kernel" memory.
VOLUME_SECTORS = 0x407A000 // 512
PAYLOAD_REGION = 0x4300000  # the FD's payload region (tools/kebab-bootimg.sh)
# Two copies of the FAT, and no file below FIRMWARE_LIVE_END (run 175). The firmware sits at 0x9FC00000 and the
# payload at FD offset 0x300000, so the payload starts at 0x9FF00000. fw10's SEC heap, MMU page tables, UEFI stack,
# log buffer and info block lie in its first MiB, and the prebuilt KebabRamDisk serves its disk from that memory
# live, without a copy. With two copies the second one is what lies under them; with one copy (run 175) the trust
# cache and the ADT did, and DarwinBoot refused them as compromised.
FAT_COPIES = 2
FIRMWARE_LIVE_END = 0x100000
# The partition entry's start and sector count, from which KebabRamDisk sizes its disk.
FIRMWARE_DISK_FIELDS = (454, 458)
LABEL = 'KEBABESP'


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_args(line):
    for value in line.split():
        if not re.fullmatch(r'-?[A-Za-z0-9_.\-]+(=[A-Za-z0-9_.,/\-:=]+)?', value):
            raise SystemExit(f'unsupported kernel argument: {value}')
    if len(line) >= XNU_8796_ARGS_LIMIT:
        raise SystemExit(f'kernel arguments are {len(line)} bytes; xnu-8796 keeps fewer than {XNU_8796_ARGS_LIMIT}')
    return line


def check_layout(image):
    """Refuse a volume the firmware would read wrongly; return its layout."""
    boot = Path(image).read_bytes()[:512]
    sector, per_cluster, reserved, copies = struct.unpack_from('<HBHB', boot, 11)
    total, fat_sectors = struct.unpack_from('<II', boot, 32)
    data = (reserved + copies * fat_sectors) * sector
    disk = sum(struct.unpack_from('<I', boot, at)[0] for at in FIRMWARE_DISK_FIELDS) * 512
    volume = total * sector
    if boot[510:512] != b'\x55\xaa':
        raise SystemExit('the boot sector has no 0x55AA signature; KebabRamDisk would register nothing')
    if copies != FAT_COPIES or data < FIRMWARE_LIVE_END:
        raise SystemExit(f'{copies} FAT copies, data from 0x{data:x}: files would lie in the firmware\'s memory '
                         f'below payload offset 0x{FIRMWARE_LIVE_END:x}')
    if Path(image).stat().st_size != volume:
        raise SystemExit(f'the image is {Path(image).stat().st_size} bytes but the volume says {volume}')
    if not volume <= disk <= PAYLOAD_REGION:
        raise SystemExit(f'the firmware\'s disk would be 0x{disk:x} bytes: it must hold the 0x{volume:x}-byte volume '
                         f'and stay inside the 0x{PAYLOAD_REGION:x}-byte payload region')
    return {'fat_copies': copies, 'data_offset': data, 'volume_bytes': volume, 'firmware_disk_bytes': disk}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--kernel', type=Path, required=True)
    parser.add_argument('--adt', type=Path, required=True)
    parser.add_argument('--trust-cache', type=Path, required=True)
    parser.add_argument('--args', required=True, help='kernel arguments, one string')
    parser.add_argument('--title', default='iOS 16.7.16 (kebab)')
    parser.add_argument('--timeout', type=int, default=3, help='boot menu timeout in seconds')
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.out.exists():
        raise SystemExit(f'{a.out} exists; refusing to overwrite')
    line = check_args(' '.join(a.args.split()))
    for tool in ('mformat', 'mcopy'):
        if shutil.which(tool) is None:
            raise SystemExit(f'{tool} (mtools) is required')

    with tempfile.TemporaryDirectory(prefix='kebab-payload-') as scratch:
        stage = Path(scratch) / 'stage'
        payloads = stage / 'EFI/UniXNU/Payloads'
        payloads.mkdir(parents=True)
        shutil.copyfile(a.kernel, payloads / 'kernel.macho')
        shutil.copyfile(a.adt, payloads / 'kernel.macho.adt')
        shutil.copyfile(a.trust_cache, payloads / 'kernel.macho.trustcache')
        config = (f'version = 1\n[boot]\ntimeout = {a.timeout}\ndefault = "xnu"\n[kits]\nautoload = false\n'
                  f'[[entry]]\nid = "xnu"\ntitle = "{a.title}"\ntype = "xnu"\npath = "Payloads/kernel.macho"\n'
                  f'args = "{line}"\n'
                  '[[entry]]\nid = "reset"\ntitle = "Restart"\ntype = "action"\naction = "reset"\n'
                  '[[entry]]\nid = "shutdown"\ntitle = "Power off"\ntype = "action"\naction = "shutdown"\n')
        (stage / 'EFI/UniXNU/unixnu.toml').write_text(config)
        for path in [stage, *stage.rglob('*')]:
            os.utime(path, (EPOCH, EPOCH))
        image = Path(scratch) / 'payload.img'
        env = dict(os.environ, MTOOLS_SKIP_CHECK='1', TZ='UTC')
        subprocess.run(['mformat', '-C', '-F', '-d', str(FAT_COPIES), '-T', str(VOLUME_SECTORS), '-v', LABEL, '-N', '53484e47',
                        '-i', str(image), '::'], env=env, check=True, capture_output=True)
        for entry in sorted(stage.iterdir()):
            subprocess.run(['mcopy', '-i', str(image), '-s', '-Q', '-m', str(entry), '::/'],
                           env=env, check=True, capture_output=True)
        listing = subprocess.run(['mdir', '-i', str(image), '-/', '-b', '::'], env=env,
                                 check=True, capture_output=True, text=True).stdout.split()
        layout = check_layout(image)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(image, a.out)

    report = {'payload': str(a.out), 'bytes': a.out.stat().st_size, 'sha256': sha256(a.out), 'label': LABEL,
              'menu_timeout': a.timeout, **layout,
              'files': listing, 'kernel_args': line, 'kernel_args_bytes': len(line),
              'kernel_sha256': sha256(a.kernel), 'adt_sha256': sha256(a.adt),
              'trust_cache_sha256': sha256(a.trust_cache), 'hardware_tested': False}
    a.out.with_suffix(a.out.suffix + '.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
