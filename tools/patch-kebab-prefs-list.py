#!/usr/bin/env python3
"""The preferences folders listed, on request (kebab 0040, on top of 0039).

Run 59: iOS's known-networks store (the preferences domain com.apple.wifi.known-networks, which iOS
keeps at /private/var/preferences/com.apple.wifi.known-networks.plist) has never been written, and
20H392's unified auto-join reads its known networks from it. The console's PREFSLS lists, read only,
what is in /private/var/preferences, its SystemConfiguration folder and root's
Library/Preferences (name, kind, size, owner, mode, modified and created times, data protection
class), and looks for the store in mobile's and root's Library/Preferences too. That shows whether
any preferences domain gets written there, and when.

  KEBAB PREFSLS <folder>: <name>: file size N mode 0M uid U modified S created S class C

Times are seconds since 1970 (UTC). Names only: no file is read.

usage: patch-kebab-prefs-list.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILE = r'''/*
 * kebab 0040: console PREFSLS: the preferences folders listed, read only (no file is read).
 *
 * Run 59: the known-networks store that 20H392's unified auto-join reads has never been written.
 * This lists /private/var/preferences, its SystemConfiguration folder and root's
 * Library/Preferences, and looks for the store in mobile's and root's Library/Preferences, to see
 * whether any preferences domain gets written there, and when. One line an entry:
 * "KEBAB PREFSLS <folder>: <name>: <kind> size .. mode .. uid .. modified .. created .. class ..",
 * times in seconds since 1970.
 */
#include <sys/param.h>
#include <sys/types.h>
#include <sys/errno.h>
#include <sys/fcntl.h>
#include <sys/proc.h>
#include <sys/vnode.h>
#include <sys/vnode_internal.h>
#include <sys/mount.h>
#include <sys/uio.h>
#include <sys/uio_internal.h>
#include <sys/dirent.h>
#include <sys/systm.h>
#include <kern/kalloc.h>
#include <libkern/libkern.h>

#define DIRBUF          8192u
#define DIRENT_MIN      ((uint32_t)offsetof(struct dirent, d_name))
#define ENTRIES_MOST    300u

void kebab_prefs_list(void);
extern void kebab_usb_log_flush(void);

static const char *const folders[] = {
	"/private/var/preferences",
	"/private/var/preferences/SystemConfiguration",
	"/private/var/root/Library/Preferences",
};

static const char *const stores[] = {
	"/private/var/preferences/com.apple.wifi.known-networks.plist",
	"/private/var/root/Library/Preferences/com.apple.wifi.known-networks.plist",
	"/private/var/mobile/Library/Preferences/com.apple.wifi.known-networks.plist",
};

static unsigned lines;

static void
line_done(void)
{
	if (++lines % 24 == 0) {
		kebab_usb_log_flush();
	}
}

static void
entry_report(const char *folder, const char *path, const char *name)
{
	vfs_context_t context = vfs_context_current();
	vnode_t vp = NULLVP;
	struct vnode_attr va;
	int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, context);

	if (error != 0) {
		printf("KEBAB PREFSLS %s: %s: not there, error %d\n", folder, name, error);
		line_done();
		return;
	}
	VATTR_INIT(&va);
	VATTR_WANTED(&va, va_data_size);
	VATTR_WANTED(&va, va_modify_time);
	VATTR_WANTED(&va, va_create_time);
	VATTR_WANTED(&va, va_uid);
	VATTR_WANTED(&va, va_mode);
	VATTR_WANTED(&va, va_dataprotect_class);
	error = vnode_getattr(vp, &va, context);
	printf("KEBAB PREFSLS %s: %s: %s size %llu mode 0%o uid %d modified %ld created %ld class %d (attributes: %d)\n",
	    folder, name, vnode_isdir(vp) ? "folder" : vnode_isreg(vp) ? "file" : vnode_islnk(vp) ? "link" : "other",
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_data_size) ? (unsigned long long)va.va_data_size : 0ull,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_mode) ? (unsigned)va.va_mode : 0u,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_uid) ? (int)va.va_uid : -1,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_modify_time) ? (long)va.va_modify_time.tv_sec : -1l,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_create_time) ? (long)va.va_create_time.tv_sec : -1l,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_dataprotect_class) ? (int)va.va_dataprotect_class : -1, error);
	line_done();
	vnode_put(vp);
}

static int
folder_list(const char *folder)
{
	vfs_context_t context = vfs_context_current();
	vnode_t dvp = NULLVP;
	uio_t auio = NULL;
	char *buf = NULL, *path = NULL;
	off_t offset = 0;
	int error, eofflag = 0, opened = 0;
	unsigned entries = 0;

	if ((error = vnode_lookup(folder, VNODE_LOOKUP_NOFOLLOW, &dvp, context)) != 0) {
		return error;
	}
	if (!vnode_isdir(dvp)) {
		vnode_put(dvp);
		return ENOTDIR;
	}
	if ((error = VNOP_OPEN(dvp, FREAD, context)) != 0) {
		vnode_put(dvp);
		return error;
	}
	opened = 1;
	buf = kalloc_data(DIRBUF, Z_WAITOK);
	path = kalloc_data(MAXPATHLEN, Z_WAITOK);
	auio = uio_create(1, 0, UIO_SYSSPACE, UIO_READ);
	if (buf == NULL || path == NULL || auio == NULL) {
		error = ENOMEM;
		goto out;
	}
	while (!eofflag && entries < ENTRIES_MOST) {
		uint32_t used, pos = 0;
		int count = 0;

		uio_reset(auio, offset, UIO_SYSSPACE, UIO_READ);
		if (uio_addiov(auio, (uintptr_t)buf, DIRBUF) != 0) {
			error = EINVAL;
			goto out;
		}
		if ((error = VNOP_READDIR(dvp, auio, 0, &eofflag, &count, context)) != 0) {
			goto out;
		}
		if (uio_resid(auio) < 0 || uio_resid(auio) > DIRBUF) {
			error = EIO;
			goto out;
		}
		used = DIRBUF - (uint32_t)uio_resid(auio);
		offset = uio_offset(auio);
		if (used == 0) {
			break;
		}
		while (pos < used && entries < ENTRIES_MOST) {
			struct dirent *dp;
			uint32_t reclen;

			if (used - pos < DIRENT_MIN) {
				error = EIO;
				goto out;
			}
			dp = (struct dirent *)(void *)(buf + pos);
			reclen = dp->d_reclen;
			if (reclen < DIRENT_MIN || reclen > used - pos) {
				error = EIO;
				goto out;
			}
			if (dp->d_ino != 0 && dp->d_namlen > 0 && (uint32_t)dp->d_namlen + 1 <= reclen - DIRENT_MIN &&
			    dp->d_namlen < 256) {
				char name[256];

				memcpy(name, dp->d_name, dp->d_namlen);
				name[dp->d_namlen] = 0;
				if (strcmp(name, ".") != 0 && strcmp(name, "..") != 0) {
					snprintf(path, MAXPATHLEN, "%s/%s", folder, name);
					entry_report(folder, path, name);
					entries++;
				}
			}
			pos += reclen;
		}
	}
	printf("KEBAB PREFSLS %s: %u entries%s\n", folder, entries, entries >= ENTRIES_MOST ? " (no more are listed)" : "");
	line_done();
out:
	if (opened) {
		(void)VNOP_CLOSE(dvp, FREAD, context);
	}
	if (auio != NULL) {
		uio_free(auio);
	}
	if (buf != NULL) {
		kfree_data(buf, DIRBUF);
	}
	if (path != NULL) {
		kfree_data(path, MAXPATHLEN);
	}
	vnode_put(dvp);
	return error;
}

/* console PREFSLS */
void
kebab_prefs_list(void)
{
	lines = 0;
	for (unsigned i = 0; i < sizeof(stores) / sizeof(stores[0]); i++) {
		entry_report("(the known-networks store)", stores[i], stores[i]);
	}
	for (unsigned i = 0; i < sizeof(folders) / sizeof(folders[0]); i++) {
		int error = folder_list(folders[i]);

		if (error != 0) {
			printf("KEBAB PREFSLS %s: not listed, error %d\n", folders[i], error);
		}
		kebab_usb_log_flush();
	}
	printf("KEBAB PREFSLS: end\n");
}
'''

FILES_OLD = '''bsd/dev/kebab_wifi_known.c			standard
'''
FILES_NEW = FILES_OLD + '''bsd/dev/kebab_prefs_list.c			standard
'''

USB_EDITS = [
    ('#define UD_WIFI_KNOWN 105u   /* kebab 0039 */\n',
     '#define UD_WIFI_KNOWN 105u   /* kebab 0039 */\n'
     '#define UD_PREFS_LIST 106u   /* kebab 0040 */\n'),
    ('extern void kebab_wifi_known(void);   /* kebab 0039 */\n',
     'extern void kebab_wifi_known(void);   /* kebab 0039 */\n'
     'extern void kebab_prefs_list(void);   /* kebab 0040 */\n'),
    ('''		if (ud_command_seen(buf, received, "WIFIKNOWN\\n", sizeof("WIFIKNOWN\\n") - 1)) {
			return UD_WIFI_KNOWN;         /* kebab 0039 */
		}
''',
     '''		if (ud_command_seen(buf, received, "WIFIKNOWN\\n", sizeof("WIFIKNOWN\\n") - 1)) {
			return UD_WIFI_KNOWN;         /* kebab 0039 */
		}
		if (ud_command_seen(buf, received, "PREFSLS\\n", sizeof("PREFSLS\\n") - 1)) {
			return UD_PREFS_LIST;         /* kebab 0040 */
		}
'''),
    ('''	} else if (command == UD_WIFI_KNOWN) {   /* kebab 0039 */
		kebab_wifi_known();
		kebab_usb_log_flush();
''',
     '''	} else if (command == UD_WIFI_KNOWN) {   /* kebab 0039 */
		kebab_wifi_known();
		kebab_usb_log_flush();
	} else if (command == UD_PREFS_LIST) {   /* kebab 0040 */
		kebab_prefs_list();
		kebab_usb_log_flush();
'''),
]


def edit(path, pairs):
    text = path.read_text()
    for old, new in pairs:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    root = Path(sys.argv[1])
    new = root / 'bsd/dev/kebab_prefs_list.c'
    if new.exists():
        raise SystemExit('already patched')
    edit(root / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    edit(root / 'bsd/dev/kebab_usb.c', USB_EDITS)
    new.write_text(NEW_FILE)
    print('wrote', new)


if __name__ == '__main__':
    main()
