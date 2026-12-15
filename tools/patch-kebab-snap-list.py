#!/usr/bin/env python3
"""SplashBoard's stored snapshots listed over the console (kebab 0103, on 0102).

Runs 173 and 174 found that the purple behind Safari's tab overview and the app switcher's card is drawn from stored
846 x 1827 images, flat single colours, and that changing Display Zoom drops none of them. Their files' dates say
whether the plug-in before hj-0023 made them. Two changes:
  - bsd/dev/kebab_log_pull.c: kebab_snap_list(), console SNAPLS. It lists /private/var/mobile/Library/SplashBoard
    and Library/SplashBoard in each app's data container, and the older Library/Caches/Snapshots in both places:
    every entry down to 5 levels, with its kind, size, and creation and modification times. Folders are opened to
    list them; no file is opened or read. First the phone's time and the creation and modification times of the
    overlay generations' folders on Preboot (.hios-gpu-<n>, nothing else from Preboot), the reference dates.
    A container is named only by its position; a UUID-shaped run in a name prints as UUID, a run of 16 or more hex
    digits as HEX, a byte outside printable ASCII as '?'. Links are never followed: every step of a root's path and
    every entry is looked up without following, and only folders found that way are entered. 2,000 entries a
    root, 8,000 in all; a path that does not fit is reported, not cut.
  - bsd/dev/kebab_usb.c: SNAPLS as command 134, run on the console's thread like LOGLS, then a flush.

usage: patch-kebab-snap-list.py XNU_TREE   (a tree with 0102)
"""
import sys
from pathlib import Path

SNAP = r'''
/* ---- kebab 0103: the snapshot listing ---- */

#define SNAP_DEPTH      5u              /* levels listed below a root */
#define SNAP_ROOT_MOST  2000u           /* entries listed under one root */
#define SNAP_ALL_MOST   8000u           /* entries listed in all */
#define SNAP_SHOWN_MOST 200u            /* the longest path printed (masked, relative to its root) */
#define SNAP_HEX_RUN    16u             /* a run with this many hex digits or more prints as HEX */
#define SNAP_ANCHOR_MOST 64u
#define SNAP_FLUSH_EVERY 16u

static const char snap_mobile[] = "/private/var/mobile";
static const char snap_apps[] = "/private/var/mobile/Containers/Data/Application";
static const char snap_preboot[] = "/private/preboot";
static const char snap_anchor[] = ".hios-gpu-";
static const char *const snap_roots[] = { "Library/SplashBoard", "Library/Caches/Snapshots" };
#define SNAP_ROOTS      (sizeof(snap_roots) / sizeof(snap_roots[0]))

struct snap_walk {
	vfs_context_t context;
	char *path;                     /* MAXPATHLEN: the full path of what is looked at */
	char *shown;                    /* MAXPATHLEN: what is printed of it */
	struct vnode_attr va;           /* used before a folder is entered, never across it */
	size_t root_length;             /* the root's part of path */
	unsigned depth;                 /* the level of the entries being listed; 1: in the root */
	unsigned entries, files;        /* under this root */
	unsigned all, said, anchors;
	unsigned apps, apps_with[SNAP_ROOTS];
	unsigned long long bytes;
	long oldest, newest;            /* the root's files' creation times */
	bool root_full;                 /* this root's limit was reached: the root stops */
	bool full;                      /* the limit in all was reached: everything stops */
};

static bool
snap_hex(char c)
{
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

/* 8-4-4-4-12 hex digits and dashes at s */
static bool
snap_uuid_at(const char *s, size_t left)
{
	if (left < 36) {
		return false;
	}
	for (size_t i = 0; i < 36; i++) {
		bool dash = i == 8 || i == 13 || i == 18 || i == 23;

		if (dash ? s[i] != '-' : !snap_hex(s[i])) {
			return false;
		}
	}
	return true;
}

static bool
snap_put(char *out, size_t cap, size_t *o, const char *piece, size_t length)
{
	if (length >= cap - *o) {
		return false;
	}
	memcpy(out + *o, piece, length);
	*o += length;
	return true;
}

/*
 * What is printed of n bytes at in: a UUID as "UUID"; a run of hex digits and dashes, starting at a hex digit and
 * not ending in a dash, with SNAP_HEX_RUN hex digits or more, as "HEX"; a byte outside printable ASCII as '?'.
 * False when it does not fit in cap bytes with its end.
 */
static bool
snap_mask(const char *in, size_t n, char *out, size_t cap)
{
	size_t o = 0;

	if (cap == 0) {
		return false;
	}
	for (size_t i = 0; i < n;) {
		if (snap_hex(in[i])) {
			size_t run = 0, end = 0, hex = 0;

			if (snap_uuid_at(in + i, n - i)) {
				if (!snap_put(out, cap, &o, "UUID", 4)) {
					return false;
				}
				i += 36;
				continue;
			}
			while (i + run < n && (snap_hex(in[i + run]) || in[i + run] == '-')) {
				if (in[i + run] != '-') {
					hex++;
					end = run + 1;
				}
				run++;
			}
			if (!(hex >= SNAP_HEX_RUN ? snap_put(out, cap, &o, "HEX", 3) : snap_put(out, cap, &o, in + i, end))) {
				return false;
			}
			i += end;
		} else {
			unsigned char c = (unsigned char)in[i];
			char one = c >= 0x20 && c < 0x7f ? (char)c : '?';

			if (!snap_put(out, cap, &o, &one, 1)) {
				return false;
			}
			i++;
		}
	}
	out[o] = 0;
	return true;
}

static void
snap_said(struct snap_walk *w)
{
	if (++w->said % SNAP_FLUSH_EVERY == 0) {
		kebab_usb_log_flush();
	}
}

/*
 * Each entry of a folder but "." and "..", its name to each(), which returns nonzero to stop. The folder is looked
 * up without following; folder is used only for that, so each() may change the string it points to.
 */
typedef int (*snap_each_t)(struct snap_walk *w, const char *name, size_t length);

static int
snap_read_folder(struct snap_walk *w, const char *folder, snap_each_t each)
{
	vnode_t dvp = NULLVP;
	uio_t auio = NULL;
	char *buf = NULL;
	off_t offset = 0;
	int error, eofflag = 0, stop = 0;

	if ((error = vnode_lookup(folder, VNODE_LOOKUP_NOFOLLOW, &dvp, w->context)) != 0) {
		return error;
	}
	if (!vnode_isdir(dvp)) {
		vnode_put(dvp);
		return ENOTDIR;
	}
	if ((error = VNOP_OPEN(dvp, FREAD, w->context)) != 0) {
		vnode_put(dvp);
		return error;
	}
	buf = kalloc_data(DIRBUF, Z_WAITOK);
	auio = uio_create(1, 0, UIO_SYSSPACE, UIO_READ);
	if (buf == NULL || auio == NULL) {
		error = ENOMEM;
		goto out;
	}
	while (!eofflag && !stop) {
		uint32_t used, pos = 0;
		int count = 0;

		uio_reset(auio, offset, UIO_SYSSPACE, UIO_READ);
		if (uio_addiov(auio, (uintptr_t)buf, DIRBUF) != 0) {
			error = EINVAL;
			goto out;
		}
		if ((error = VNOP_READDIR(dvp, auio, 0, &eofflag, &count, w->context)) != 0) {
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
		while (pos < used && !stop) {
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
			    dp->d_namlen < 256 &&
			    !(dp->d_namlen == 1 && dp->d_name[0] == '.') &&
			    !(dp->d_namlen == 2 && dp->d_name[0] == '.' && dp->d_name[1] == '.')) {
				stop = each(w, dp->d_name, dp->d_namlen);
			}
			pos += reclen;
		}
	}
out:
	(void)VNOP_CLOSE(dvp, FREAD, w->context);
	if (auio != NULL) {
		uio_free(auio);
	}
	if (buf != NULL) {
		kfree_data(buf, DIRBUF);
	}
	vnode_put(dvp);
	return error;
}

/* every step of w->path is a folder, looked up without following: 0, the lookup's error, or ENOTDIR */
static int
snap_folder_steps(struct snap_walk *w)
{
	size_t length = strlen(w->path);

	for (size_t i = 1; i <= length; i++) {
		if (i == length || w->path[i] == '/') {
			char keep = w->path[i];
			vnode_t vp = NULLVP;
			bool folder;
			int error;

			w->path[i] = 0;
			error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context);
			w->path[i] = keep;
			if (error != 0) {
				return error;
			}
			folder = vnode_isdir(vp);
			vnode_put(vp);
			if (!folder) {
				return ENOTDIR;
			}
		}
	}
	return 0;
}

/* the entry's attributes into w->va; false when they cannot be had */
static bool
snap_attributes(struct snap_walk *w, vnode_t vp, long *made, long *modified, unsigned long long *size)
{
	int error;

	VATTR_INIT(&w->va);
	VATTR_WANTED(&w->va, va_data_size);
	VATTR_WANTED(&w->va, va_create_time);
	VATTR_WANTED(&w->va, va_modify_time);
	error = vnode_getattr(vp, &w->va, w->context);
	*made = error == 0 && VATTR_IS_SUPPORTED(&w->va, va_create_time) ? (long)w->va.va_create_time.tv_sec : -1l;
	*modified = error == 0 && VATTR_IS_SUPPORTED(&w->va, va_modify_time) ? (long)w->va.va_modify_time.tv_sec : -1l;
	*size = error == 0 && VATTR_IS_SUPPORTED(&w->va, va_data_size) ? (unsigned long long)w->va.va_data_size : 0ull;
	return error == 0;
}

/* what is printed of the entry at w->path: masked, relative to its root */
static const char *
snap_shown(struct snap_walk *w)
{
	const char *relative = w->path + w->root_length + 1;

	if (!snap_mask(relative, strlen(relative), w->shown, SNAP_SHOWN_MOST + 1)) {
		snprintf(w->shown, MAXPATHLEN, "(a path of %lu characters, too long to print)",
		    (unsigned long)strlen(relative));
	}
	return w->shown;
}

static int snap_each(struct snap_walk *w, const char *name, size_t length);

/* one entry of the folder at w->path; a folder is entered while the levels allow */
static int
snap_each(struct snap_walk *w, const char *name, size_t length)
{
	size_t at = strlen(w->path);
	vnode_t vp = NULLVP;
	unsigned long long size;
	long made, modified;
	bool folder, file;
	int error;

	if (w->entries >= SNAP_ROOT_MOST) {
		w->root_full = true;
		return 1;
	}
	if (w->all >= SNAP_ALL_MOST) {
		w->full = true;
		return 1;
	}
	w->entries++;
	w->all++;
	if (at + 1 + length >= MAXPATHLEN) {
		say("KEBAB SNAPLS a path of %lu characters, not listed\n", (unsigned long)(at + 1 + length));
		snap_said(w);
		return 0;
	}
	w->path[at] = '/';
	memcpy(w->path + at + 1, name, length);
	w->path[at + 1 + length] = 0;
	if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) != 0) {
		say("KEBAB SNAPLS %s: gone, error %d\n", snap_shown(w), error);
		snap_said(w);
		w->path[at] = 0;
		return 0;
	}
	folder = vnode_isdir(vp);
	file = vnode_isreg(vp);
	(void)snap_attributes(w, vp, &made, &modified, &size);
	vnode_put(vp);
	if (file) {
		say("KEBAB SNAPLS f %s size %llu made %ld modified %ld\n", snap_shown(w), size, made, modified);
		w->files++;
		w->bytes += size;
		if (made >= 0 && (w->oldest < 0 || made < w->oldest)) {
			w->oldest = made;
		}
		if (made >= 0 && made > w->newest) {
			w->newest = made;
		}
	} else {
		say("KEBAB SNAPLS %s %s made %ld modified %ld%s\n", folder ? "d" : "o", snap_shown(w), made, modified,
		    folder ? (w->depth < SNAP_DEPTH ? "" : " (deeper, not entered)") : " (not entered)");
	}
	snap_said(w);
	if (folder && w->depth < SNAP_DEPTH) {
		w->depth++;
		error = snap_read_folder(w, w->path, snap_each);
		w->depth--;
		if (error != 0) {
			say("KEBAB SNAPLS %s: not listed, error %d\n", snap_shown(w), error);
			snap_said(w);
		}
	}
	w->path[at] = 0;
	return w->root_full || w->full ? 1 : 0;
}

/* the root at w->path, listed under who's name */
static void
snap_root(struct snap_walk *w, const char *who, const char *root)
{
	int error;

	w->root_length = strlen(w->path);
	w->depth = 1;
	w->entries = w->files = 0;
	w->bytes = 0;
	w->oldest = w->newest = -1;
	w->root_full = false;
	say("KEBAB SNAPLS root %s %s\n", who, root);
	snap_said(w);
	if ((error = snap_read_folder(w, w->path, snap_each)) != 0) {
		say("KEBAB SNAPLS root %s %s: not listed, error %d\n", who, root, error);
	}
	say("KEBAB SNAPLS root %s %s: %u entries, %u files, %llu bytes, files made %ld to %ld%s\n", who, root,
	    w->entries, w->files, w->bytes, w->oldest, w->newest,
	    w->root_full ? " (the root's limit was reached)" : w->full ? " (the limit in all was reached)" : "");
	kebab_usb_log_flush();
}

/* an overlay generation's folder on Preboot: its times only */
static int
snap_anchor_each(struct snap_walk *w, const char *name, size_t length)
{
	vnode_t vp = NULLVP;
	unsigned long long size;
	long made, modified;
	char shown[40];

	if (length <= sizeof(snap_anchor) - 1 || length > 32 || memcmp(name, snap_anchor, sizeof(snap_anchor) - 1) != 0) {
		return 0;
	}
	if (++w->anchors > SNAP_ANCHOR_MOST) {
		return 1;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s", snap_preboot, (int)length, name);
	if (!snap_mask(name, length, shown, sizeof(shown))) {
		return 0;
	}
	if (vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context) != 0) {
		say("KEBAB SNAPLS anchor %s: gone\n", shown);
		return 0;
	}
	(void)snap_attributes(w, vp, &made, &modified, &size);
	say("KEBAB SNAPLS anchor %s %s made %ld modified %ld\n", shown, vnode_isdir(vp) ? "folder" : "other", made,
	    modified);
	vnode_put(vp);
	return 0;
}

/* an app's data container: its roots, named by the container's position only */
static int
snap_app_each(struct snap_walk *w, const char *name, size_t length)
{
	char who[24];

	if (w->full) {
		return 1;
	}
	w->apps++;
	snprintf(who, sizeof(who), "app %u", w->apps);
	for (unsigned r = 0; r < SNAP_ROOTS; r++) {
		int error;

		if (sizeof(snap_apps) + 1 + length + 1 + strlen(snap_roots[r]) >= MAXPATHLEN) {
			say("KEBAB SNAPLS root %s %s: a path too long\n", who, snap_roots[r]);
			continue;
		}
		snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s", snap_apps, (int)length, name, snap_roots[r]);
		error = snap_folder_steps(w);
		if (error == ENOENT) {
			continue;
		}
		if (error != 0) {
			say("KEBAB SNAPLS root %s %s: not a folder found without following, error %d\n", who, snap_roots[r],
			    error);
			continue;
		}
		w->apps_with[r]++;
		snap_root(w, who, snap_roots[r]);
		if (w->full) {
			return 1;
		}
	}
	return 0;
}

/* console SNAPLS */
void
kebab_snap_list(void)
{
	struct snap_walk *w = kalloc_type(struct snap_walk, Z_WAITOK | Z_ZERO);
	struct timeval now;
	int error;

	if (w == NULL) {
		say("KEBAB SNAPLS: no memory\n");
		return;
	}
	w->context = vfs_context_current();
	w->path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->shown = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	if (w->path == NULL || w->shown == NULL) {
		say("KEBAB SNAPLS: no memory\n");
		goto out;
	}
	microtime(&now);
	say("KEBAB SNAPLS: now %ld\n", (long)now.tv_sec);
	if ((error = snap_read_folder(w, snap_preboot, snap_anchor_each)) != 0) {
		say("KEBAB SNAPLS anchors: not listed, error %d\n", error);
	}
	kebab_usb_log_flush();
	for (unsigned r = 0; r < SNAP_ROOTS; r++) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_roots[r]);
		if ((error = snap_folder_steps(w)) != 0) {
			say("KEBAB SNAPLS root system %s: not there, error %d\n", snap_roots[r], error);
			continue;
		}
		snap_root(w, "system", snap_roots[r]);
		if (w->full) {
			break;
		}
	}
	if (!w->full && (error = snap_read_folder(w, snap_apps, snap_app_each)) != 0) {
		say("KEBAB SNAPLS apps: not listed, error %d\n", error);
	}
	say("KEBAB SNAPLS apps: %u containers, %u with %s, %u with %s\n", w->apps, w->apps_with[0], snap_roots[0],
	    w->apps_with[1], snap_roots[1]);
	say("KEBAB SNAPLS: end; %u entries%s\n", w->all, w->full ? " (the limit in all was reached)" : "");
out:
	if (w->path != NULL) {
		kfree_data(w->path, MAXPATHLEN);
	}
	if (w->shown != NULL) {
		kfree_data(w->shown, MAXPATHLEN);
	}
	kfree_type(struct snap_walk, w);
}

'''

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        (''' * kebab 0102: and hj-0025's self-test output, selftest.bin, from the same folders: a path under /private/var/
 * ending in /m2v/selftest.bin or /m2v-houji-backboardd/selftest.bin.
 */
''', ''' * kebab 0102: and hj-0025's self-test output, selftest.bin, from the same folders: a path under /private/var/
 * ending in /m2v/selftest.bin or /m2v-houji-backboardd/selftest.bin.
 *
 * kebab 0103: SNAPLS: SplashBoard's stored snapshots and launch images, listed (read only; no file is opened).
 * /private/var/mobile/Library/SplashBoard and Library/SplashBoard in each app's data container, and the older
 * Library/Caches/Snapshots in both places: every entry down to 5 levels, its kind, size, and creation and
 * modification times. First the phone's time and the times of the overlay generations' folders on Preboot
 * (.hios-gpu-<n>), the reference dates. A container is named only by its position; a UUID prints as UUID, a run
 * of 16 or more hex digits as HEX, a byte outside printable ASCII as '?'. Links are never followed.
 */
'''),
        ('''#include <sys/dirent.h>
''', '''#include <sys/dirent.h>
#include <sys/time.h>
'''),
        ('''void kebab_log_get(void);
''', '''void kebab_log_get(void);
void kebab_snap_list(void);            /* kebab 0103 */
'''),
        ('''	say("KEBAB LOGLS: end\\n");
}
''', '''	say("KEBAB LOGLS: end\\n");
}
''' + SNAP),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''extern void kebab_framebuffer_colour(void);      /* kebab 0100 */
''', '''extern void kebab_framebuffer_colour(void);      /* kebab 0100 */
#define UD_SNAP_LIST 134u          /* kebab 0103 */
extern void kebab_snap_list(void);               /* kebab 0103 */
'''),
        ('''		if (ud_command_seen(buf, received, "LOGLS\\n", sizeof("LOGLS\\n") - 1)) {
			return UD_LOG_LIST;           /* kebab 0042 */
		}
''', '''		if (ud_command_seen(buf, received, "LOGLS\\n", sizeof("LOGLS\\n") - 1)) {
			return UD_LOG_LIST;           /* kebab 0042 */
		}
		if (ud_command_seen(buf, received, "SNAPLS\\n", sizeof("SNAPLS\\n") - 1)) {
			return UD_SNAP_LIST;          /* kebab 0103 */
		}
'''),
        ('''	} else if (command == UD_LOG_GET) {      /* kebab 0042 */
		kebab_log_get();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_LOG_GET) {      /* kebab 0042 */
		kebab_log_get();
		kebab_usb_log_flush();
	} else if (command == UD_SNAP_LIST) {    /* kebab 0103: read-only */
		kebab_snap_list();
		kebab_usb_log_flush();
'''),
    ],
}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0103' in text:
            raise SystemExit(f'{name}: already patched')
        if name.endswith('kebab_log_pull.c') and 'kebab 0102' not in text:
            raise SystemExit(f'{name}: 0102 is not in this tree')
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
