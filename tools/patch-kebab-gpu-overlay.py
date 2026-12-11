#!/usr/bin/env python3
"""The GPU overlay (kebab 0072, stage 3 step 3; on top of 0071).

Metal loads a GPU's plug-in from /System/Library/Extensions/<MetalPluginName>.bundle on the sealed System
volume. The kernel now bind-mounts a checked, read-only directory of Preboot over that directory, with MNT_UNION
so Apple's bundles still show (owner decision 2; the owner chose Preboot on 2026-12-11, because every normal boot
mounts it read-only). The bundle is 42 MB (13 MB compressed) and the 64 MiB boot payload is full, so the staging
boot reads the compressed files from boot_b, where they follow our own boot image.

  bsd/dev/kebab_gpu_overlay.c          (new, tools/kebab_gpu_overlay.c) the every-boot check and mount, the staging,
                                       console OVERLAY?'s report
  bsd/dev/kebab_gpu_overlay_format.h   (new, tools/kebab_gpu_overlay_format.h) the manifest, stage record and
                                       archive formats; no kernel dependencies, tested on the host
  bsd/dev/kebab_ufs.c                  kebab_ufs_boot_b_read(): read-only bytes of boot_b on LU4. The partition
                                       finder returns the range; unlike the keymaster and super readers, this reader
                                       never changes the mounted root's partition (kebab_ufs_strategy() reads
                                       su.nblocks before it takes the lock), only su.lun and su.device_blocks, both
                                       under the lock and restored. A unit attention on LU4's first command is retried.
  bsd/kern/kebab_apfs_probe.c          maintenance mode 6 stages the overlay (only with
                                       /chosen/hios-gpu-overlay-stage) and ends the boot with a panic once durable
  bsd/kern/kern_exec.c                 kebab_gpu_overlay_prepare() after the /usr/lib union, before launchd; never fatal
  bsd/dev/kebab_usb.c                  console OVERLAY? (128): read-only, no GPU
  bsd/conf/files                       the new file

usage: patch-kebab-gpu-overlay.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

UFS = 'bsd/dev/kebab_ufs.c'
PROBE = 'bsd/kern/kebab_apfs_probe.c'
EXEC = 'bsd/kern/kern_exec.c'
USB = 'bsd/dev/kebab_usb.c'
FILES = 'bsd/conf/files'

BOOT_B_READER = r'''
/* kebab 0072: read-only bytes of the partition named "boot_b" on LU4, our own boot image: the GPU overlay's
 * staging boot finds its compressed files there, after the image (bsd/dev/kebab_gpu_overlay.c). As in the keymaster
 * reader, the GPT's header and table are checked by CRC, only that one partition is read, in whole blocks, and
 * nothing is written. Unlike the keymaster and super readers, the mounted root's partition (su.first_block,
 * su.nblocks) is never changed, not even for the time of the read, because kebab_ufs_strategy() reads su.nblocks
 * before it takes the lock. Only su.lun and su.device_blocks change, both read only under the lock, and both are
 * restored. LU4's first command after the bootloader may report a unit attention: TEST UNIT READY is retried as at
 * start-up. *partition_bytes is set once the partition is found, even when the range is outside it. */
int kebab_ufs_boot_b_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes);
int
kebab_ufs_boot_b_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes)
{
	static const uint8_t tur[6] = { 0 };   /* TEST UNIT READY */
	uint8_t saved_lun;
	uint64_t saved_capacity, first = 0, blocks = 0, entry_lba, current_lba;
	uint32_t header_size, header_crc, table_crc, nent, esz;
	uint8_t *b;
	int error = ENXIO;

	if (!output || !partition_bytes || !length || length > BOUNCE_SIZE || offset % UFS_BLOCK || length % UFS_BLOCK) {
		return EINVAL;
	}
	*partition_bytes = 0;
	if (panic_active() || ml_at_interrupt_context() || get_preemption_level() || !ml_get_interrupts_enabled()) {
		return EBUSY;
	}
	lck_mtx_lock(&kebab_ufs_lock);
	saved_lun = su.lun;
	saved_capacity = su.device_blocks;
	b = (uint8_t *)(su.dma + DMA_BOUNCE);
	if (!su.ready || su.failed || saved_lun != 0) {
		goto restore;
	}
	su.lun = 4;
	for (int i = 0; i < 4; i++) {
		error = ufs_scsi(tur, sizeof(tur), 0, false);
		if (error != EAGAIN) {
			break;
		}
		delay(10000);
	}
	if (error) {
		goto restore;
	}
	error = ufs_read_capacity();
	if (error) {
		goto restore;
	}
	error = ufs_read_blocks(1, 1);
	if (error) {
		goto restore;
	}
	memcpy(&header_size, b + 12, 4);
	memcpy(&header_crc, b + 16, 4);
	memcpy(&current_lba, b + 24, 8);
	memcpy(&entry_lba, b + 72, 8);
	memcpy(&nent, b + 80, 4);
	memcpy(&esz, b + 84, 4);
	memcpy(&table_crc, b + 88, 4);
	if (memcmp(b, "EFI PART", 8) || current_lba != 1 || header_size < 92 || header_size > UFS_BLOCK ||
	    esz != 128 || !nent || nent > BOUNCE_SIZE / esz) {
		error = EINVAL;
		goto restore;
	}
	bzero(b + 16, 4);
	if (ufs_inspect_crc32(b, header_size) != header_crc) {
		error = EINVAL;
		goto restore;
	}
	error = ufs_read_blocks(entry_lba, (nent * esz + UFS_BLOCK - 1) / UFS_BLOCK);
	if (error) {
		goto restore;
	}
	if (ufs_inspect_crc32(b, nent * esz) != table_crc) {
		error = EINVAL;
		goto restore;
	}
	error = ufs_find_partition_range("boot_b", &first, &blocks);
	if (error) {
		goto restore;
	}
	*partition_bytes = blocks * UFS_BLOCK;
	if (offset / UFS_BLOCK >= blocks || length / UFS_BLOCK > blocks - offset / UFS_BLOCK) {
		error = ERANGE;
		goto restore;
	}
	error = ufs_read_blocks(first + offset / UFS_BLOCK, length / UFS_BLOCK);
	if (!error) {
		memcpy(output, b, length);
	}
restore:
	su.lun = saved_lun;
	su.device_blocks = saved_capacity;
	lck_mtx_unlock(&kebab_ufs_lock);
	return error;
}
'''

EDITS = {
    UFS: [
        ('''static int
ufs_find_partition(const char *want)
{
''', '''/* kebab 0072: the range only; ufs_find_partition() below sets the mounted root's partition from it. */
static int
ufs_find_partition_range(const char *want, uint64_t *first_out, uint64_t *blocks_out)
{
'''),
        ('''		su.first_block = first;
		su.nblocks = last - first + 1;
		return 0;
''', '''		*first_out = first;
		*blocks_out = last - first + 1;
		return 0;
'''),
        ('''	printf("KEBAB UFS: no GPT partition named \\"%s\\"\\n", want);
	return ENOENT;
}
''', '''	printf("KEBAB UFS: no GPT partition named \\"%s\\"\\n", want);
	return ENOENT;
}

static int
ufs_find_partition(const char *want)
{
	uint64_t first, blocks;
	int error = ufs_find_partition_range(want, &first, &blocks);

	if (!error) {
		su.first_block = first;
		su.nblocks = blocks;
	}
	return error;
}
'''),
        ('''
#include "kebab_bt_firmware_impl.h"
''', BOOT_B_READER + '''
#include "kebab_bt_firmware_impl.h"
'''),
    ],
    PROBE: [
        ('''extern bool kebab_app_cryptex_staged;
''', '''extern bool kebab_app_cryptex_staged;
extern bool kebab_gpu_overlay_staged;                       /* kebab 0072 */
extern int kebab_gpu_overlay_stage(mount_t preboot);       /* kebab 0072 */
'''),
        (''' if (!error && mode == 6) error = kebab_app_cryptex_stage(mounted);   /* kebab 0019: only with /chosen/hios-app-cryptex */
''', ''' if (!error && mode == 6) error = kebab_app_cryptex_stage(mounted);   /* kebab 0019: only with /chosen/hios-app-cryptex */
 if (!error && mode == 6) error = kebab_gpu_overlay_stage(mounted);   /* kebab 0072: only with /chosen/hios-gpu-overlay-stage */
'''),
        (''' if (!error && mode == 6 && kebab_app_cryptex_staged) panic("KEBAB APP CRYPTEX: staged on Preboot, durable; no userland started (kebab 0019)");
''', ''' if (!error && mode == 6 && kebab_app_cryptex_staged) panic("KEBAB APP CRYPTEX: staged on Preboot, durable; no userland started (kebab 0019)");
 if (!error && mode == 6 && kebab_gpu_overlay_staged) panic("KEBAB GPU OVERLAY: staged on Preboot, durable; no userland started (kebab 0072)");
'''),
    ],
    EXEC: [
        ('''   checked=kebab_cryptex_libraries_prepare();
   if(checked)panic("KEBAB CRYPTEX LIBRARIES: native RO library namespace rejected %d",checked);
''', '''   checked=kebab_cryptex_libraries_prepare();
   if(checked)panic("KEBAB CRYPTEX LIBRARIES: native RO library namespace rejected %d",checked);
   extern void kebab_gpu_overlay_prepare(void);
   kebab_gpu_overlay_prepare(); /* kebab 0072: the GPU overlay, only with /chosen/hios-gpu-overlay; logged, never fatal */
'''),
    ],
    USB: [
        ('''extern void kebab_trust_report(void);            /* kebab 0071 */
''', '''extern void kebab_trust_report(void);            /* kebab 0071 */
#define UD_GPU_OVERLAY_REPORT 128u /* kebab 0072 */
extern void kebab_gpu_overlay_report(void);      /* kebab 0072 */
'''),
        ('''		if (ud_command_seen(buf, received, "TRUST?\\n", sizeof("TRUST?\\n") - 1)) {
			return UD_TRUST_REPORT;       /* kebab 0071 */
		}
''', '''		if (ud_command_seen(buf, received, "TRUST?\\n", sizeof("TRUST?\\n") - 1)) {
			return UD_TRUST_REPORT;       /* kebab 0071 */
		}
		if (ud_command_seen(buf, received, "OVERLAY?\\n", sizeof("OVERLAY?\\n") - 1)) {
			return UD_GPU_OVERLAY_REPORT; /* kebab 0072 */
		}
'''),
        ('''	} else if (command == UD_TRUST_REPORT) {        /* kebab 0071: read-only, no GPU access */
		kebab_trust_report();
''', '''	} else if (command == UD_TRUST_REPORT) {        /* kebab 0071: read-only, no GPU access */
		kebab_trust_report();
	} else if (command == UD_GPU_OVERLAY_REPORT) {  /* kebab 0072: read-only, no GPU access */
		kebab_gpu_overlay_report();
'''),
    ],
    FILES: [
        ('bsd/dev/kebab_appos_media.c\t\t\tstandard\n',
         'bsd/dev/kebab_appos_media.c\t\t\tstandard\n'
         'bsd/dev/kebab_gpu_overlay.c\t\t\tstandard\n'),
    ],
}

NEW = {
    'bsd/dev/kebab_gpu_overlay.c': 'kebab_gpu_overlay.c',
    'bsd/dev/kebab_gpu_overlay_format.h': 'kebab_gpu_overlay_format.h',
}


def main():
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    texts = {}
    for name in NEW:
        if (tree / name).exists():
            raise SystemExit(f'{name}: already there')
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0072' in text:
            raise SystemExit(f'{name}: already patched')
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    for name, source in NEW.items():
        (tree / name).write_text((tools / source).read_text())
        print('added', tree / name)


if __name__ == '__main__':
    main()
