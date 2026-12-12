#!/usr/bin/env python3
"""Storage counters and console UFS? (kebab 0089), a read-only diagnostic.

Adds bsd/dev/kebab_ufs_stats.h (tools/kebab_ufs_stats.h) and counts, with relaxed atomics only:
- bsd/dev/kebab_ufs.c: every UFS command (ufs_scsi() becomes a wrapper around the old body, now
  ufs_scsi_inner()): its kind, bytes, the device's time from the doorbell to completion and the whole
  call's time; and every acquisition of kebab_ufs_lock in this file (ufs_lock()), with the waits.
- iokit/Kernel/arm/KebabBlockStorageDevice.cpp: every APFS request on userdata (its wait for the bridge
  lock, its XTS and UFS time, its time in the call) and every cryptex file request (its wait in the
  queue, the worker's read).
- bsd/dev/kebab_usb.c: console command UFS? (130) prints them through kebab_ufs_report(), which reads
  the counters once each, takes no lock and touches no register.
No command, lock order, transfer or register access changes.

usage: patch-kebab-ufs-stats.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

UFS_EDITS = [
    ('#include "kebab_dma_limits.h"\n',
     '#include "kebab_dma_limits.h"\n#include "kebab_ufs_stats.h"   /* kebab 0089 */\n'),
    ('static LCK_MTX_DECLARE(kebab_ufs_lock, &kebab_ufs_grp);\n',
     '''static LCK_MTX_DECLARE(kebab_ufs_lock, &kebab_ufs_grp);

/* kebab 0089: the storage counters (kebab_ufs_stats.h); console UFS? prints them (kebab_ufs_report()). */
KebabUfsStats kebab_ufs_counters;

/* kebab 0089: take kebab_ufs_lock, counting the acquisitions and, among them, the waits and their time. */
static void
ufs_lock(void)
{
	uint64_t asked;

	if (lck_mtx_try_lock(&kebab_ufs_lock)) {
		kus_note_lock(&kebab_ufs_counters, false, 0);
		return;
	}
	asked = mach_absolute_time();
	lck_mtx_lock(&kebab_ufs_lock);
	kus_note_lock(&kebab_ufs_counters, true, mach_absolute_time() - asked);
}
'''),
    ('''static int
ufs_scsi(const uint8_t *cdb, unsigned cdb_len, uint32_t len, bool write)
{
	struct utrd *utrd = (struct utrd *)(su.dma + DMA_UTRL);
	struct ucd *ucd = (struct ucd *)(su.dma + DMA_UCD);
	uint64_t ucd_pa = su.dma_pa + DMA_UCD, bounce_pa = su.dma_pa + DMA_BOUNCE;

	if (su.failed) {
''', '''/* kebab 0089: whether the command in flight completed at the device, and its time from the doorbell to
 * completion, for ufs_scsi()'s count. Written and read under kebab_ufs_lock, as every command is. */
static bool ufs_cmd_completed;
static uint64_t ufs_cmd_device;

static int
ufs_scsi_inner(const uint8_t *cdb, unsigned cdb_len, uint32_t len, bool write)
{
	struct utrd *utrd = (struct utrd *)(su.dma + DMA_UTRL);
	struct ucd *ucd = (struct ucd *)(su.dma + DMA_UCD);
	uint64_t ucd_pa = su.dma_pa + DMA_UCD, bounce_pa = su.dma_pa + DMA_BOUNCE;
	uint64_t rung;                          /* kebab 0089: the doorbell's tick */

	ufs_cmd_completed = false;              /* kebab 0089 */
	ufs_cmd_device = 0;
	if (su.failed) {
'''),
    ('''	__builtin_arm_dsb(0xf);

	ufs_wr(REG_UTRLDBR, 1);
	uint64_t deadline;
''', '''	__builtin_arm_dsb(0xf);

	rung = mach_absolute_time();            /* kebab 0089 */
	ufs_wr(REG_UTRLDBR, 1);
	uint64_t deadline;
'''),
    ('''		delay(1);
	}
	__builtin_arm_dsb(0xf);
	uint32_t status = ufs_rd(REG_IS);
''', '''		delay(1);
	}
	ufs_cmd_device = mach_absolute_time() - rung;   /* kebab 0089 */
	ufs_cmd_completed = true;
	__builtin_arm_dsb(0xf);
	uint32_t status = ufs_rd(REG_IS);
'''),
    ('''	return 0;
}

static int
ufs_read_capacity(void)
''', '''	return 0;
}

/* kebab 0089: every command goes through here and is counted: its kind (by operation code), its bytes,
 * whether it failed, the device's time and the whole call's (set-up, cache maintenance, polling, checks). */
static int
ufs_scsi(const uint8_t *cdb, unsigned cdb_len, uint32_t len, bool write)
{
	uint64_t begin = mach_absolute_time();
	int error = ufs_scsi_inner(cdb, cdb_len, len, write);
	kus_note_command(&kebab_ufs_counters, cdb[0], len, error, ufs_cmd_completed, ufs_cmd_device,
	    mach_absolute_time() - begin, begin);
	return error;
}

static int
ufs_read_capacity(void)
'''),
    ('''	return error;
}
#endif /* KEBAB */
''', '''	return error;
}

/* kebab 0089: console UFS?, the storage counters (kebab_ufs_stats.h). Read-only: each counter is read once,
 * no lock is taken and no register is touched, so the report never waits behind a transfer. */
static uint64_t
ufs_ticks_ns(uint64_t ticks)
{
	uint64_t ns;
	absolutetime_to_nanoseconds(ticks, &ns);
	return ns;
}

void kebab_ufs_report(void);
void
kebab_ufs_report(void)
{
	KebabUfsStats now;
	char line[256];
	uint64_t at;

	kus_snapshot(&kebab_ufs_counters, &now);
	at = mach_absolute_time();
	for (unsigned i = 0; kus_line(&now, i, at, ufs_ticks_ns, line, sizeof(line)); i++) {
		printf("KEBAB UFSSTAT: %s\\n", line);
	}
}
#endif /* KEBAB */
'''),
]
LOCK_OLD, LOCK_NEW, LOCK_COUNT = 'lck_mtx_lock(&kebab_ufs_lock);', 'ufs_lock();', 13

USB_EDITS = [
    ('#define UD_GPU_SPEED 129u          /* kebab 0078 */\nextern void kebab_gpu_speed_test(void);          /* kebab 0078 */\n',
     '#define UD_GPU_SPEED 129u          /* kebab 0078 */\nextern void kebab_gpu_speed_test(void);          /* kebab 0078 */\n'
     '#define UD_UFS_REPORT 130u         /* kebab 0089 */\nextern void kebab_ufs_report(void);              /* kebab 0089 */\n'),
    ('''		if (ud_command_seen(buf, received, "GPUSPEED\\n", sizeof("GPUSPEED\\n") - 1)) {
			return UD_GPU_SPEED;          /* kebab 0078 */
		}
''', '''		if (ud_command_seen(buf, received, "GPUSPEED\\n", sizeof("GPUSPEED\\n") - 1)) {
			return UD_GPU_SPEED;          /* kebab 0078 */
		}
		if (ud_command_seen(buf, received, "UFS?\\n", sizeof("UFS?\\n") - 1)) {
			return UD_UFS_REPORT;         /* kebab 0089 */
		}
'''),
    ('''	} else if (command == UD_GPU_OVERLAY_REPORT) {  /* kebab 0072: read-only, no GPU access */
		kebab_gpu_overlay_report();
''', '''	} else if (command == UD_GPU_OVERLAY_REPORT) {  /* kebab 0072: read-only, no GPU access */
		kebab_gpu_overlay_report();
	} else if (command == UD_UFS_REPORT) {          /* kebab 0089: read-only, takes no lock */
		kebab_ufs_report();
'''),
]

BRIDGE_EDITS = [
    ('#include <kern/thread.h>\n',
     '#include <kern/thread.h>\n#include <kern/clock.h>   /* kebab 0089 */\n'),
    ('#include "../../../bsd/dev/kebab_ufs.h"\n',
     '#include "../../../bsd/dev/kebab_ufs.h"\n#include "../../../bsd/dev/kebab_ufs_stats.h"   /* kebab 0089 */\n'),
    ('''		UInt64 offset, length;
		IOStorageCompletion completion;
	};
''', '''		UInt64 offset, length;
		IOStorageCompletion completion;
		uint64_t queued;   /* kebab 0089: mach_absolute_time() at enqueue */
	};
'''),
    ('''	IOLockLock(fLock);
	if (!fOnline) {
		IOLockUnlock(fLock);
		return kIOReturnNoDevice;
	}
	for (done = 0; done < length; ) {
''', '''	uint64_t asked = mach_absolute_time();   /* kebab 0089 */
	IOLockLock(fLock);
	uint64_t held = mach_absolute_time();
	uint64_t xtsTicks = 0, ufsTicks = 0;
	if (!fOnline) {
		IOLockUnlock(fLock);
		return kIOReturnNoDevice;
	}
	for (done = 0; done < length; ) {
'''),
    ('''   if(crypto.active && kebab_xts128_crypt(crypto.key,crypto.unit+(done>>12),
       fBounce,fBounce,chunk,true)) { status=kIOReturnIOError;break; }
			error = kebab_ufs_raw_write(offset + done, fBounce,
			    (uint32_t)chunk);
		} else {
			error = kebab_ufs_raw_read(offset + done, fBounce,
			    (uint32_t)chunk);
   if(error==0 && crypto.active && kebab_xts128_crypt(crypto.key,crypto.unit+(done>>12),
       fBounce,fBounce,chunk,false)) { status=kIOReturnIOError;break; }
''', '''			uint64_t at = mach_absolute_time();   /* kebab 0089 */
   if(crypto.active && kebab_xts128_crypt(crypto.key,crypto.unit+(done>>12),
       fBounce,fBounce,chunk,true)) { status=kIOReturnIOError;break; }
			uint64_t mid = mach_absolute_time();
			xtsTicks += mid - at;
			error = kebab_ufs_raw_write(offset + done, fBounce,
			    (uint32_t)chunk);
			ufsTicks += mach_absolute_time() - mid;
		} else {
			uint64_t at = mach_absolute_time();   /* kebab 0089 */
			error = kebab_ufs_raw_read(offset + done, fBounce,
			    (uint32_t)chunk);
			uint64_t mid = mach_absolute_time();
			ufsTicks += mid - at;
   if(error==0 && crypto.active && kebab_xts128_crypt(crypto.key,crypto.unit+(done>>12),
       fBounce,fBounce,chunk,false)) { status=kIOReturnIOError;break; }
			xtsTicks += mach_absolute_time() - mid;
'''),
    ('''	IOLockUnlock(fLock);

 if(crypto.active) {
''', '''	IOLockUnlock(fLock);
	kus_note_media(&kebab_ufs_counters, write, done, held - asked, mach_absolute_time() - asked,   /* kebab 0089 */
	    crypto.active, xtsTicks, ufsTicks);

 if(crypto.active) {
'''),
    ('''	request->offset = offset; request->length = length; request->completion = *completion;
''', '''	request->offset = offset; request->length = length; request->completion = *completion;
	request->queued = mach_absolute_time();   /* kebab 0089 */
'''),
    ('''		bool online = self->fOnline && !self->fFileStopping;
		IOLockUnlock(self->fLock);
''', '''		bool online = self->fOnline && !self->fFileStopping;
		IOLockUnlock(self->fLock);
		uint64_t picked = mach_absolute_time();   /* kebab 0089 */
'''),
    ('''			done += count;
		}
		IOLockLock(self->fLock);
		self->fFilePending--;
''', '''			done += count;
		}
		kus_note_file(&kebab_ufs_counters, self->fFileSlot, done, picked - request->queued,   /* kebab 0089 */
		    mach_absolute_time() - picked);
		IOLockLock(self->fLock);
		self->fFilePending--;
'''),
]


def patch(path, edits, extra=None):
    raw = path.read_bytes()
    if b'\r\n' in raw:
        raise SystemExit(f'{path}: CRLF line endings; this script writes LF only')
    text = raw.decode()
    if extra:   # before the edits: ufs_lock()'s own lck_mtx_lock() must stay
        old, new, count = extra
        if text.count(old) != count:
            raise SystemExit(f'{path}: expected {count} copies of {old}, found {text.count(old)}')
        text = text.replace(old, new)
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_bytes(text.encode())
    print('patched', path)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    if (tree / 'bsd/dev/kebab_ufs_stats.h').exists():
        raise SystemExit('already patched')
    patch(tree / 'bsd/dev/kebab_ufs.c', UFS_EDITS, (LOCK_OLD, LOCK_NEW, LOCK_COUNT))
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'iokit/Kernel/arm/KebabBlockStorageDevice.cpp', BRIDGE_EDITS)
    (tree / 'bsd/dev/kebab_ufs_stats.h').write_bytes((tools / 'kebab_ufs_stats.h').read_bytes())
    print('added', tree / 'bsd/dev/kebab_ufs_stats.h')


if __name__ == '__main__':
    main()
