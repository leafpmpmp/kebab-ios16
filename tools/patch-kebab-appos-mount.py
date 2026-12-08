#!/usr/bin/env python3
"""Mount the App cryptex (Cryptex1,AppOS) as the fork mounts SystemOS (kebab 0020, on top of 0019).

Run 23: AMFI refuses Safari's daemons from loose files (launch constraint category 1 wants the System
volume or an authorized authapfs volume); WebKit's constrained services run from the fork's plain
read-only mount of the sealed SystemOS image. So:

  bsd/dev/kebab_app_cryptex.c   (replaced by tools/kebab_app_cryptex.c) the maintenance boot also stages
                                /chosen/hios-app-cryptex-image, Apple's unchanged 087-86715-047.dmg, as
                                /private/preboot/.hios-appos-v1.apfs
  bsd/dev/kebab_appos_media.c   (new, tools/kebab_appos_media.c) that file checked in full (size, owner,
                                mode, SHA-256, APFS header) and mounted read-only at
                                /private/preboot/Cryptexes/App right after SystemOS; never fatal
  KebabBlockStorageDevice.cpp   a second file-backed instance: property KebabCryptexSlot 1 selects the
                                AppOS media (bytes, reads, product string); slot 0 is SystemOS, unchanged
  kebab_apfs_probe.c            calls kebab_appos_mount_prepare() after kebab_cryptex_mount_prepare()

usage: patch-kebab-appos-mount.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

BLOCK = 'iokit/Kernel/arm/KebabBlockStorageDevice.cpp'
BLOCK_EDITS = [
    ('#include "../../../bsd/dev/kebab_cryptex_media.h"\n',
     '#include "../../../bsd/dev/kebab_cryptex_media.h"\n'
     '/* kebab 0020: the App cryptex (bsd/dev/kebab_appos_media.c) */\n'
     'int kebab_appos_media_prepare(void);\n'
     'uint64_t kebab_appos_media_bytes(void);\n'
     'int kebab_appos_media_read(uint64_t offset, void *buffer, uint32_t length);\n'),
    ('\tbool fFileStorage, fFileStopping, fFileWorkerActive;\n',
     '\tbool fFileStorage, fFileStopping, fFileWorkerActive;\n'
     '\tunsigned int fFileSlot;   /* kebab 0020: 0 SystemOS, 1 AppOS */\n'),
    ('static KebabBlockStorageDevice *kebab_cryptex_device;\n',
     'static KebabBlockStorageDevice *kebab_cryptex_device;\n'
     'static KebabBlockStorageDevice *kebab_appos_device;   /* kebab 0020 */\n'),
    ('static char kebabCryptexProductString[] = "Verified SystemOS";\n',
     'static char kebabCryptexProductString[] = "Verified SystemOS";\n'
     'static char kebabAppOSProductString[] = "Verified AppOS";   /* kebab 0020 */\n'),
    ('\tfFileStorage = file && file->isTrue();\n',
     '\tfFileStorage = file && file->isTrue();\n'
     '\tOSNumber *slot = properties ? OSDynamicCast(OSNumber, properties->getObject("KebabCryptexSlot")) : NULL;\n'
     '\tfFileSlot = fFileStorage && slot && slot->unsigned32BitValue() == 1 ? 1 : 0;   /* kebab 0020 */\n'),
    ('\tbytes = fFileStorage ? kebab_cryptex_media_bytes() : kebab_ufs_partition_bytes();\n',
     '\tbytes = fFileStorage ? (fFileSlot == 1 ? kebab_appos_media_bytes() : kebab_cryptex_media_bytes()) :\n'
     '\t    kebab_ufs_partition_bytes();\n'),
    ('\treturn fFileStorage ? kebabCryptexProductString : kebabProductString;\n',
     '\treturn fFileStorage ? (fFileSlot == 1 ? kebabAppOSProductString : kebabCryptexProductString) : kebabProductString;\n'),
    ('\t\t\tstatus = statusForError(kebab_cryptex_media_read(request->offset + done, self->fBounce, count));\n',
     '\t\t\tstatus = statusForError(self->fFileSlot == 1 ?\n'
     '\t\t\t    kebab_appos_media_read(request->offset + done, self->fBounce, count) :\n'
     '\t\t\t    kebab_cryptex_media_read(request->offset + done, self->fBounce, count));\n'),
    ('/* Called only for ufsmedia_root=1, after the UFS geometry is available.\n', r'''/* kebab 0020: the App cryptex's disk, built as SystemOS's (slot 1). ENOENT: no staged image. */
extern "C" int
kebab_appos_blockstorage_start(void)
{
	int error = kebab_appos_media_prepare();
	if (error) return error;
	if (kebab_appos_device) return 0;
	IOService *provider = IOService::getServiceRoot();
	OSDictionary *properties = OSDictionary::withCapacity(2);
	OSNumber *slot = OSNumber::withNumber(1ULL, 32);
	KebabBlockStorageDevice *device = new KebabBlockStorageDevice;
	if (!provider || !properties || !slot || !device) {
		OSSafeReleaseNULL(properties); OSSafeReleaseNULL(slot); OSSafeReleaseNULL(device); return ENOMEM;
	}
	bool initialized = properties->setObject("KebabCryptex", kOSBooleanTrue) &&
	    properties->setObject("KebabCryptexSlot", slot) && device->init(properties);
	properties->release(); slot->release();
	if (!initialized) { device->release(); return ENXIO; }
	device->setName("kebab-appos0");
	device->setProperty(kIOBlockStorageDeviceTypeKey, kIOBlockStorageDeviceTypeGeneric);
	if (!device->attach(provider)) { device->release(); return ENXIO; }
	if (!device->start(provider)) { device->detach(provider); device->release(); return ENXIO; }
	kebab_appos_device = device;
	device->registerService();
	IOLog("KEBAB APPOS MEDIA: registered original AppOS read-only worker-backed media\n");
	return 0;
}

/* kebab 0020: the one read-only IOMedia with that volume UUID below the App cryptex's disk. */
extern "C" int
kebab_appos_blockstorage_volume(dev_t *device, char *name, size_t capacity, const char *volume_uuid)
{
	if (!device || !name || !capacity || !volume_uuid || !kebab_appos_device) return EINVAL;
	*device = NODEV; name[0] = 0;
	if (kebab_appos_device->waitQuiet(10ULL * kSecondScale) != kIOReturnSuccess) return ETIMEDOUT;
	IORegistryIterator *iterator = IORegistryIterator::iterateOver(kebab_appos_device,
	    gIOServicePlane, kIORegistryIterateRecursively);
	if (!iterator) return ENOMEM;
	IORegistryEntry *entry;
	unsigned int count = 0;
	int error = ENOENT;
	while ((entry = iterator->getNextObject()) != NULL) {
		if (!entry->metaCast("IOMedia")) continue;
		OSString *uuid = OSDynamicCast(OSString, entry->getProperty("UUID"));
		if (!uuid || !uuid->isEqualTo(volume_uuid)) continue;
		if (++count != 1) { error = EINVAL; break; }
		OSString *bsd = OSDynamicCast(OSString, entry->getProperty(kIOBSDNameKey));
		OSNumber *maj = OSDynamicCast(OSNumber, entry->getProperty(kIOBSDMajorKey));
		OSNumber *min = OSDynamicCast(OSNumber, entry->getProperty(kIOBSDMinorKey));
		OSBoolean *writable = OSDynamicCast(OSBoolean, entry->getProperty("Writable"));
		if (!bsd || !maj || !min || !writable || writable->isTrue() ||
		    maj->unsigned64BitValue() > 255 || min->unsigned64BitValue() > 0xffffff ||
		    bsd->getLength() == 0 || bsd->getLength() >= capacity) { error = EINVAL; break; }
		const char *text = bsd->getCStringNoCopy();
		bool valid = true;
		for (unsigned int i = 0; i < bsd->getLength(); i++) {
			char c = text[i];
			if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) valid = false;
		}
		if (!valid) { error = EINVAL; break; }
		*device = makedev(maj->unsigned32BitValue(), min->unsigned32BitValue());
		strlcpy(name, text, capacity); error = 0;
	}
	if (!iterator->isValid() || count != 1) error = error ? error : EINVAL;
	iterator->release();
	if (error) { *device = NODEV; name[0] = 0; }
	return error;
}

/* Called only for ufsmedia_root=1, after the UFS geometry is available.
'''),
]
PROBE_EDITS = [
    ('extern bool kebab_app_cryptex_staged;\n',
     'extern bool kebab_app_cryptex_staged;\n'
     'extern int kebab_appos_mount_prepare(proc_t, user_addr_t);   /* kebab 0020 */\n'),
    (' if (!error && !write_file) error = kebab_cryptex_mount_prepare(p, scratch);\n',
     ' if (!error && !write_file) error = kebab_cryptex_mount_prepare(p, scratch);\n'
     ' if (!error && !write_file) (void)kebab_appos_mount_prepare(p, scratch);   /* kebab 0020: logged, never fatal */\n'),
]
FILES_OLD = 'bsd/dev/kebab_app_cryptex.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'bsd/dev/kebab_appos_media.c\t\t\tstandard\n'


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    if (tree / 'bsd/dev/kebab_appos_media.c').exists():
        raise SystemExit('already patched')
    patch(tree / BLOCK, BLOCK_EDITS)
    patch(tree / 'bsd/kern/kebab_apfs_probe.c', PROBE_EDITS)
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'bsd/dev/kebab_app_cryptex.c').write_text((tools / 'kebab_app_cryptex.c').read_text())
    print('replaced', tree / 'bsd/dev/kebab_app_cryptex.c')
    (tree / 'bsd/dev/kebab_appos_media.c').write_text((tools / 'kebab_appos_media.c').read_text())
    print('added', tree / 'bsd/dev/kebab_appos_media.c')


if __name__ == '__main__':
    main()
