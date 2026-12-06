#!/usr/bin/env python3
"""Build the kebab userdata APFS image on the Mac. Touches only its own image file.

The phone's userdata becomes one APFS container, exactly the partition's size,
with the volumes the kernel patches expect:

  disk1s1  System   DADD93F8-DBBF-4B17-A1DF-0F11E64172F7  (cloned from the IPSW, untouched)
  disk1s2  (empty)  the phone's newfs_apfs -A adds Data here (KebabVolumeLookup.cpp)
  disk1s3  Preboot  holds /private/preboot/.hios-systemos-v1.apfs (kebab_cryptex_media.c)

Slot 2 is kept free by adding a placeholder volume before Preboot and deleting
it afterwards, which matches the fork's device: there, the Mac-made Data on s2
was removed and newfs_apfs -A put the new Data back on s2.

Every diskutil call first re-checks that the container with the IPSW's UUID
lives only on devices that hdiutil reports for THIS image file, and that those
devices are disk images. Nothing else is touched.

  create  sparse raw file of --size bytes, OS container copied to offset 0 (holes kept)
  layout  attach, grow the container to the whole file, add Preboot on s3, keep s2 free
  stage   (run with sudo) copy SystemOS into Preboot as root:wheel 0600, read it back
  finish  verify the container with fsck_apfs, detach

usage: kebab-userdata.py create --os OS.apfs.raw --size 241008750592 --image work.raw
       kebab-userdata.py layout --image work.raw
       sudo kebab-userdata.py stage --image work.raw --systemos SystemOS.apfs.raw
       kebab-userdata.py finish --image work.raw
"""
import argparse
import hashlib
import json
import os
import plistlib
import struct
import subprocess
import tempfile
import time
from pathlib import Path

CONTAINER_UUID = '0e25f331-6279-458a-9cfe-f39598da17aa'
SYSTEM_UUID = 'dadd93f8-dbbf-4b17-a1df-0f11e64172f7'
SYSTEMOS_BYTES = 2743074816
SYSTEMOS_SHA256 = '9cd738f3b0169055549df84ad6d8d13e50a2da39af618ce0522ca4e06df86849'  # kebab_cryptex_stage.h
STAGE_NAME = '.hios-systemos-v1.apfs'
PLACEHOLDER = 'KebabSlot2'
BLOCK = 4096
CHUNK = 1 << 20


def run(*cmd, check=True):
    result = subprocess.run(cmd, capture_output=True, text=True)
    print('$', ' '.join(cmd), flush=True)
    if result.stdout.strip():
        print(result.stdout.rstrip(), flush=True)
    if result.stderr.strip():
        print(result.stderr.rstrip(), flush=True)
    if check and result.returncode:
        raise SystemExit(f'{cmd[0]} failed with {result.returncode}')
    return result


def plist(*cmd):
    return plistlib.loads(subprocess.check_output(cmd))


def record(image, name, data):
    path = image.with_name(image.name + '.' + name + '.json')
    path.write_text(json.dumps(data, indent=2, default=str) + '\n')
    owner = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if os.geteuid() == 0 and all(owner):
        os.chown(path, int(owner[0]), int(owner[1]))
    print('wrote', path, flush=True)


def image_devices(image):
    """dev entries hdiutil reports for this exact file, or None if it isn't attached."""
    for entry in plist('hdiutil', 'info', '-plist').get('images', []):
        if Path(entry.get('image-path', '')).resolve() == image:
            return {e['dev-entry'] for e in entry.get('system-entities', []) if 'dev-entry' in e}
    return None


def inventory(image):
    """The IPSW container, proven to live only on this image's disk-image devices."""
    devices = image_devices(image)
    if not devices:
        raise SystemExit(f'{image} is not attached')
    matches = [c for c in plist('diskutil', 'apfs', 'list', '-plist')['Containers']
               if c.get('APFSContainerUUID', '').lower() == CONTAINER_UUID]
    if len(matches) != 1:
        raise SystemExit(f'expected one container {CONTAINER_UUID}, found {len(matches)}')
    container = matches[0]
    stores = ['/dev/' + p['DeviceIdentifier'] for p in container['PhysicalStores']]
    if not stores or not all(s in devices for s in stores):
        raise SystemExit(f'container stores {stores} are not all devices of {image} ({sorted(devices)})')
    for store in stores:
        info = plist('diskutil', 'info', '-plist', store)
        if info.get('BusProtocol') != 'Disk Image' or info.get('Internal', True) and info.get('VirtualOrPhysical') != 'Virtual':
            raise SystemExit(f'{store} does not look like a disk image: {info.get("BusProtocol")}')
    return container


def volumes(container):
    return {v['DeviceIdentifier']: v for v in container['Volumes']}


def summary(container):
    return [dict(device=v['DeviceIdentifier'], name=v.get('Name'), uuid=v['APFSVolumeUUID'],
                 roles=v.get('Roles', []), used=v.get('CapacityInUse')) for v in container['Volumes']]


def cmd_create(a):
    if a.image.exists():
        raise SystemExit(f'{a.image} exists; refusing to overwrite')
    size = a.os.stat().st_size
    with a.os.open('rb') as src:
        head = src.read(BLOCK)
    if head[32:36] != b'NXSB' or size % BLOCK or a.size % BLOCK or a.size <= size:
        raise SystemExit('the OS input must be a bare NXSB container smaller than --size')
    uuid = head[72:88].hex()
    if uuid != CONTAINER_UUID.replace('-', ''):
        raise SystemExit(f'container UUID {uuid} is not the IPSW one')
    digest, written = hashlib.sha256(), 0
    partial = a.image.with_name(a.image.name + '.partial')
    with a.os.open('rb') as src, partial.open('xb') as out:
        out.truncate(a.size)                     # one hole of the full size
        while block := src.read(CHUNK):
            digest.update(block)
            if block.count(0) != len(block):     # zero runs stay holes
                out.seek(src.tell() - len(block))
                out.write(block)
                written += len(block)
        out.flush()
        os.fsync(out.fileno())
    partial.rename(a.image)
    report = dict(image=str(a.image), logical_bytes=a.image.stat().st_size, os_input=str(a.os),
                  os_bytes=size, os_sha256=digest.hexdigest(), bytes_written=written,
                  allocated_bytes=a.image.stat().st_blocks * 512)
    print(json.dumps(report, indent=2))
    record(a.image, 'create', report)


def attach(image):
    if image_devices(image):
        return
    run('hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nomount', str(image))
    for _ in range(30):
        if image_devices(image):
            time.sleep(2)
            return
        time.sleep(1)
    raise SystemExit('the image did not attach')


def cmd_layout(a):
    attach(a.image)
    container = inventory(a.image)
    ref = container['ContainerReference']
    vols = volumes(container)
    print('before:', json.dumps(summary(container), indent=2), flush=True)

    if container['CapacityCeiling'] != a.image.stat().st_size:
        if len(vols) != 1 or list(vols.values())[0]['APFSVolumeUUID'].lower() != SYSTEM_UUID:
            raise SystemExit('refusing to resize: the container is not the untouched IPSW System')
        run('diskutil', 'apfs', 'resizeContainer', ref, '0')
        container = inventory(a.image)
    if container['CapacityCeiling'] != a.image.stat().st_size:
        raise SystemExit(f'container is {container["CapacityCeiling"]} bytes, not {a.image.stat().st_size}')

    # The IPSW names its System volume SydneyUpdate20H392.D22D221OS: identify it by UUID.
    systems = [v for v in container['Volumes'] if v['APFSVolumeUUID'].lower() == SYSTEM_UUID]
    if len(systems) != 1 or systems[0]['DeviceIdentifier'] != ref + 's1':
        raise SystemExit(f'System is not on {ref}s1: {summary(container)}')
    names = {v.get('Name') for v in container['Volumes'] if v is not systems[0]}
    if 'Preboot' not in names:
        if names not in (set(), {PLACEHOLDER}):
            raise SystemExit(f'unexpected volumes {names}')
        if PLACEHOLDER not in names:
            run('diskutil', 'apfs', 'addVolume', ref, 'APFSX', PLACEHOLDER, '-nomount')
            container = inventory(a.image)
        slot2 = [v for v in container['Volumes'] if v.get('Name') == PLACEHOLDER]
        if len(slot2) != 1 or slot2[0]['DeviceIdentifier'] != ref + 's2':
            raise SystemExit(f'the placeholder did not land on {ref}s2: {summary(container)}')
        run('diskutil', 'apfs', 'addVolume', ref, 'APFSX', 'Preboot', '-role', 'B', '-nomount')
        container = inventory(a.image)

    pre = [v for v in container['Volumes'] if v.get('Name') == 'Preboot']
    if len(pre) != 1 or pre[0]['DeviceIdentifier'] != ref + 's3':
        raise SystemExit(f'Preboot is not on {ref}s3: {summary(container)}')
    slot2 = [v for v in container['Volumes'] if v.get('Name') == PLACEHOLDER]
    if slot2:
        target = slot2[0]['DeviceIdentifier']
        inventory(a.image)  # the reference must still belong to this file
        if target != ref + 's2' or slot2[0]['APFSVolumeUUID'].lower() in (SYSTEM_UUID,):
            raise SystemExit('refusing to delete: placeholder identity changed')
        run('diskutil', 'apfs', 'deleteVolume', target)
        container = inventory(a.image)

    vols = volumes(container)
    expected = {ref + 's1': SYSTEM_UUID, ref + 's3': None}
    if set(vols) != set(expected) or vols[ref + 's1']['APFSVolumeUUID'].lower() != SYSTEM_UUID \
            or vols[ref + 's3'].get('Name') != 'Preboot':
        raise SystemExit(f'final layout is wrong: {summary(container)}')
    report = dict(image=str(a.image), container_reference=ref, container_uuid=CONTAINER_UUID,
                  capacity=container['CapacityCeiling'], free=container.get('CapacityFree'),
                  volumes=summary(container), preboot_uuid=vols[ref + 's3']['APFSVolumeUUID'])
    print(json.dumps(report, indent=2))
    record(a.image, 'layout', report)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        while block := f.read(8 * CHUNK):
            digest.update(block)
    return digest.hexdigest()


def mounted_options(mount_point):
    for line in subprocess.check_output(['mount'], text=True).splitlines():
        if f' on {mount_point} (' in line:
            return line.rsplit('(', 1)[1].rstrip(')').split(', ')
    return None


def check_staged(path):
    st = os.lstat(path)
    facts = dict(bytes=st.st_size, uid=st.st_uid, gid=st.st_gid, links=st.st_nlink,
                 mode=oct(st.st_mode & 0o7777), flags=st.st_flags,
                 regular=os.path.isfile(path) and not os.path.islink(path),
                 xattrs=subprocess.check_output(['xattr', str(path)], text=True).split())
    ok = (facts['regular'] and st.st_size == SYSTEMOS_BYTES and st.st_uid == 0 and st.st_gid == 0
          and st.st_nlink == 1 and st.st_mode & 0o7777 == 0o600 and st.st_flags == 0 and not facts['xattrs'])
    return ok, facts


def cmd_stage(a):
    if os.geteuid() != 0:
        raise SystemExit('stage must run as root (sudo): the file must be owned by root:wheel')
    if a.systemos.stat().st_size != SYSTEMOS_BYTES:
        raise SystemExit('SystemOS input has the wrong size')
    container = inventory(a.image)
    ref = container['ContainerReference']
    pre = [v for v in container['Volumes'] if v.get('Name') == 'Preboot']
    if len(pre) != 1 or pre[0]['DeviceIdentifier'] != ref + 's3' or len(container['Volumes']) != 2:
        raise SystemExit(f'run layout first: {summary(container)}')
    device = '/dev/' + pre[0]['DeviceIdentifier']
    if plist('diskutil', 'info', '-plist', device).get('MountPoint'):
        raise SystemExit(f'{device} is mounted; unmount it first')
    print('hashing the SystemOS input ...', flush=True)
    if sha256_file(a.systemos) != SYSTEMOS_SHA256:
        raise SystemExit('SystemOS input does not match the SHA-256 the kernel pins')

    mount_point = Path(tempfile.mkdtemp(prefix='kebab-preboot-')).resolve()  # mount prints /private/...
    run('mount_apfs', '-o', 'nobrowse', device, str(mount_point))
    try:
        options = mounted_options(mount_point)
        if options is None:
            raise SystemExit(f'cannot find the mount options for {mount_point}')
        print('mount options:', options, flush=True)
        if any(o in options for o in ('noowners', 'ignore-ownership', 'read-only')):
            raise SystemExit(f'Preboot mounted with {options}; ownership must be honoured')
        target = mount_point / STAGE_NAME
        if target.exists():
            raise SystemExit(f'{target} already exists')
        partial = mount_point / (STAGE_NAME + '.partial')
        digest = hashlib.sha256()
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with open(fd, 'wb') as out, a.systemos.open('rb') as src:
            while block := src.read(8 * CHUNK):
                out.write(block)
                digest.update(block)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != SYSTEMOS_SHA256:
            raise SystemExit('copy hash mismatch')
        os.chown(partial, 0, 0)
        os.chmod(partial, 0o600)
        os.chflags(partial, 0)
        os.rename(partial, target)
        listing = sorted(os.listdir(mount_point))
    finally:
        run('umount', str(mount_point))

    # Read it back from a fresh read-only mount.
    run('mount_apfs', '-o', 'rdonly,nobrowse', device, str(mount_point))
    try:
        ok, facts = check_staged(mount_point / STAGE_NAME)
        print('read back:', facts, flush=True)
        readback = sha256_file(mount_point / STAGE_NAME)
        listing = sorted(os.listdir(mount_point))
    finally:
        run('umount', str(mount_point))
        mount_point.rmdir()
    if not ok or readback != SYSTEMOS_SHA256:
        raise SystemExit(f'staged file fails the kernel contract: {facts}, sha {readback}')
    report = dict(image=str(a.image), preboot=device, preboot_uuid=pre[0]['APFSVolumeUUID'],
                  path='/private/preboot/' + STAGE_NAME, file=facts, sha256=readback,
                  preboot_root=listing, contract='kebab_cryptex_media.c: uid 0, gid 0, 1 link, 0600, size, SHA-256')
    print(json.dumps(report, indent=2))
    record(a.image, 'stage', report)


def cmd_finish(a):
    container = inventory(a.image)
    ref = container['ContainerReference']
    checked = run('diskutil', 'verifyVolume', ref, check=False)
    container = inventory(a.image)
    stores = ['/dev/' + p['DeviceIdentifier'] for p in container['PhysicalStores']]
    run('hdiutil', 'detach', stores[0])
    if image_devices(a.image):
        raise SystemExit('the image is still attached')
    report = dict(image=str(a.image), verify_exit=checked.returncode,
                  verify_output=(checked.stdout + checked.stderr).splitlines()[-12:],
                  volumes=summary(container), allocated_bytes=a.image.stat().st_blocks * 512)
    print(json.dumps(report, indent=2))
    record(a.image, 'finish', report)
    if checked.returncode:
        raise SystemExit('fsck_apfs reported a problem')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('create')
    p.add_argument('--os', type=Path, required=True)
    p.add_argument('--size', type=int, required=True)
    p.add_argument('--image', type=Path, required=True)
    for name in ('layout', 'finish'):
        sub.add_parser(name).add_argument('--image', type=Path, required=True)
    p = sub.add_parser('stage')
    p.add_argument('--image', type=Path, required=True)
    p.add_argument('--systemos', type=Path, required=True)
    a = parser.parse_args()
    a.image = a.image.resolve()
    {'create': cmd_create, 'layout': cmd_layout, 'stage': cmd_stage, 'finish': cmd_finish}[a.command](a)


if __name__ == '__main__':
    main()
