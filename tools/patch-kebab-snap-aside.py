#!/usr/bin/env python3
"""One app's stored launch images set aside, and back, over the console (kebab 0104, on 0103).

Run 175 found that the flat 846 x 1827 launch images drawn under Safari's tab overview were made on setup day,
eight days before hj-0023, and never remade. SplashBoard treats a snapshot whose file is gone as invalid and reaps
it, so setting one app's folder aside makes it draw that app's launch images again under today's build. Three
changes:
  - bsd/dev/kebab_log_pull.c: console SNAPASIDE <bundle> and SNAPBACK <bundle>. The bundle ID (letters, digits,
    dots and dashes, starting with a letter or digit, at most 100) is copied out of the console's buffer as
    LOGGET's request is. The app is the one data container whose
    Library/SplashBoard/Snapshots/<bundle> - {DEFAULT GROUP} is a folder, every step found without following a
    link; with none or more than one, nothing changes. SNAPASIDE renames that container's Library/SplashBoard to
    Library/SplashBoard.kebab-old. SNAPBACK finds the container by the group under .kebab-old, moves a
    Library/SplashBoard made since to Library/SplashBoard.kebab-new, then the old one back; if the first rename
    fails, the second is not tried. Nothing is deleted, opened or written; containers print by count only.
    SNAPLS also lists each container's .kebab-old and .kebab-new.
  - bsd/vfs/vfs_syscalls.c: kebab_snap_rename(), the kernel's own renameat_internal() on kernel-space paths with
    RENAME_EXCL | RENAME_NOFOLLOW_ANY, so the usual authorization and MACF checks run and a refusal is reported.
  - bsd/dev/kebab_usb.c: both commands as command 135, run on the console's thread like LOGGET, then a flush.

usage: patch-kebab-snap-aside.py XNU_TREE   (a tree with 0103)
"""
import sys
from pathlib import Path

MOVE = r'''

/* ---- kebab 0104: one app's stored launch images set aside, and back ---- */

#define SNAP_BUNDLE_MOST 100u
#define SNAP_CONTAINERS_MOST 4000u

static const char snap_group_end[] = " - {DEFAULT GROUP}";
static const char snap_here[] = "Library/SplashBoard";
static const char snap_old[] = "Library/SplashBoard.kebab-old";
static const char snap_new[] = "Library/SplashBoard.kebab-new";

extern int kebab_snap_rename(vfs_context_t context, const char *from, const char *to);   /* vfs_syscalls.c */

/* the request, copied out of the console's buffer by kebab_snap_move_arm(); used once */
static char snap_bundle[SNAP_BUNDLE_MOST + 1];
static bool snap_back;
static const char *snap_wrong = "nothing asked";

/* "<bundle ID>\n": letters, digits, dots and dashes, starting with a letter or digit */
void
kebab_snap_move_arm(bool back, const char *text, uint32_t length)
{
	uint32_t n = 0;

	snap_back = back;
	snap_wrong = NULL;
	snap_bundle[0] = 0;
	while (n < length && text[n] != '\n') {
		n++;
	}
	if (n >= length) {
		snap_wrong = "no end of line";
		return;
	}
	if (n == 0 || n > SNAP_BUNDLE_MOST) {
		snap_wrong = "the bundle ID is empty or longer than 100 characters";
		return;
	}
	for (uint32_t i = 0; i < n; i++) {
		char c = text[i];
		bool plain = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');

		if (!plain && (i == 0 || (c != '.' && c != '-'))) {
			snap_wrong = "a bundle ID is letters, digits, dots and dashes, starting with a letter or digit";
			return;
		}
	}
	memcpy(snap_bundle, text, n);
	snap_bundle[n] = 0;
}

/* a container whose <under>/Snapshots/<bundle> - {DEFAULT GROUP} is a folder, each step found without following */
static int
snap_find_each(struct snap_walk *w, const char *name, size_t length)
{
	if (++w->apps > SNAP_CONTAINERS_MOST) {
		w->full = true;
		return 1;
	}
	if (sizeof(snap_apps) + length + strlen(w->under) + sizeof("/Snapshots/") + strlen(w->bundle) +
	    sizeof(snap_group_end) + 1 >= MAXPATHLEN) {
		w->entries++;                   /* too long to look at */
		return 0;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s/Snapshots/%s%s", snap_apps, (int)length, name, w->under, w->bundle,
	    snap_group_end);
	if (snap_folder_steps(w) == 0 && ++w->matches == 1) {
		snprintf(w->found, MAXPATHLEN, "%s/%.*s", snap_apps, (int)length, name);
	}
	return 0;
}

/* from to to, both relative to the container found, through the kernel's rename: exclusive, following no link */
static int
snap_rename_in(struct snap_walk *w, const char *from, const char *to)
{
	snprintf(w->path, MAXPATHLEN, "%s/%s", w->found, from);
	snprintf(w->shown, MAXPATHLEN, "%s/%s", w->found, to);
	return kebab_snap_rename(w->context, w->path, w->shown);
}

static void
snap_moved(const char *verb, struct snap_walk *w, const char *from, const char *to, int error)
{
	if (error == 0) {
		say("KEBAB %s %s: %s moved to %s\n", verb, w->bundle, from, to);
	} else {
		say("KEBAB %s %s: %s not moved to %s, error %d\n", verb, w->bundle, from, to, error);
	}
}

/* console SNAPASIDE and SNAPBACK */
void
kebab_snap_move(void)
{
	const char *verb = snap_back ? "SNAPBACK" : "SNAPASIDE";
	struct snap_walk *w = NULL;
	vnode_t vp = NULLVP;
	int error;

	if (snap_wrong != NULL) {
		say("KEBAB %s: refused: %s; nothing changed\n", verb, snap_wrong);
		goto end;
	}
	w = kalloc_type(struct snap_walk, Z_WAITOK | Z_ZERO);
	if (w == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	w->context = vfs_context_current();
	w->bundle = snap_bundle;
	w->under = snap_back ? snap_old : snap_here;
	w->path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->shown = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->found = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	if (w->path == NULL || w->shown == NULL || w->found == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	if ((error = snap_read_folder(w, snap_apps, snap_find_each)) != 0) {
		say("KEBAB %s %s: the containers not listed, error %d; nothing changed\n", verb, w->bundle, error);
		goto end;
	}
	if (w->full || w->matches != 1) {
		say("KEBAB %s %s: %u containers%s, %u too long to look at, %u with its launch group under %s; "
		    "nothing changed\n", verb, w->bundle, w->apps, w->full ? " (more than the limit)" : "", w->entries,
		    w->matches, w->under);
		goto end;
	}
	say("KEBAB %s %s: one of %u containers has its launch group under %s\n", verb, w->bundle, w->apps, w->under);
	if (!snap_back) {
		snap_moved(verb, w, snap_here, snap_old, snap_rename_in(w, snap_here, snap_old));
		goto end;
	}
	/* a folder SplashBoard made since goes aside first; if that fails, the old one stays where it is */
	snprintf(w->path, MAXPATHLEN, "%s/%s", w->found, snap_here);
	if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {
		bool folder = vnode_isdir(vp);

		vnode_put(vp);
		if (!folder) {
			say("KEBAB SNAPBACK %s: %s is not a folder; nothing changed\n", w->bundle, snap_here);
			goto end;
		}
		error = snap_rename_in(w, snap_here, snap_new);
		snap_moved(verb, w, snap_here, snap_new, error);
		if (error != 0) {
			say("KEBAB SNAPBACK %s: nothing changed\n", w->bundle);
			goto end;
		}
	} else if (error != ENOENT) {
		say("KEBAB SNAPBACK %s: %s not looked up, error %d; nothing changed\n", w->bundle, snap_here, error);
		goto end;
	}
	snap_moved(verb, w, snap_old, snap_here, snap_rename_in(w, snap_old, snap_here));
end:
	if (w != NULL) {
		if (w->path != NULL) {
			kfree_data(w->path, MAXPATHLEN);
		}
		if (w->shown != NULL) {
			kfree_data(w->shown, MAXPATHLEN);
		}
		if (w->found != NULL) {
			kfree_data(w->found, MAXPATHLEN);
		}
		kfree_type(struct snap_walk, w);
	}
	snap_wrong = "nothing asked";
	snap_bundle[0] = 0;
	say("KEBAB %s: end\n", verb);
}
'''

RENAME = r'''
#if defined(KEBAB)
/* kebab 0104: console SNAPASIDE and SNAPBACK move one app's Library/SplashBoard folder within its data container.
 * The original rename with its authorization, MACF and filesystem checks; exclusive, and following no link in
 * either path. Kernel-space paths built by kebab_log_pull.c only. */
int kebab_snap_rename(vfs_context_t ctx, const char *from, const char *to);
int
kebab_snap_rename(vfs_context_t ctx, const char *from, const char *to)
{
	return renameat_internal(ctx, AT_FDCWD, CAST_USER_ADDR_T(from), AT_FDCWD, CAST_USER_ADDR_T(to), UIO_SYSSPACE,
	           RENAME_EXCL | RENAME_NOFOLLOW_ANY);
}
#endif
'''

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        ('''void kebab_snap_list(void);            /* kebab 0103 */
''', '''void kebab_snap_list(void);            /* kebab 0103 */
void kebab_snap_move_arm(bool back, const char *text, uint32_t length);   /* kebab 0104 */
void kebab_snap_move(void);            /* kebab 0104 */
'''),
        ('''static const char *const snap_roots[] = { "Library/SplashBoard", "Library/Caches/Snapshots" };
#define SNAP_ROOTS      (sizeof(snap_roots) / sizeof(snap_roots[0]))
''', '''/* the system's roots are the first two; an app's also the folders SNAPASIDE and SNAPBACK set aside (kebab 0104) */
static const char *const snap_roots[] = { "Library/SplashBoard", "Library/Caches/Snapshots",
	                                  "Library/SplashBoard.kebab-old", "Library/SplashBoard.kebab-new" };
#define SNAP_ROOTS      (sizeof(snap_roots) / sizeof(snap_roots[0]))
#define SNAP_SYSTEM_ROOTS 2u
'''),
        ('''	bool full;                      /* the limit in all was reached: everything stops */
};
''', '''	bool full;                      /* the limit in all was reached: everything stops */
	const char *bundle, *under;     /* kebab 0104: the launch group looked for, and under which folder */
	char *found;                    /* MAXPATHLEN: the one container that has it */
	unsigned matches;
};
'''),
        ('''	for (unsigned r = 0; r < SNAP_ROOTS; r++) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_roots[r]);
''', '''	for (unsigned r = 0; r < SNAP_SYSTEM_ROOTS; r++) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_roots[r]);
'''),
        ('''	say("KEBAB SNAPLS apps: %u containers, %u with %s, %u with %s\\n", w->apps, w->apps_with[0], snap_roots[0],
	    w->apps_with[1], snap_roots[1]);
''', '''	say("KEBAB SNAPLS apps: %u containers, %u with %s, %u with %s, %u with %s, %u with %s\\n", w->apps,
	    w->apps_with[0], snap_roots[0], w->apps_with[1], snap_roots[1], w->apps_with[2], snap_roots[2],
	    w->apps_with[3], snap_roots[3]);
'''),
        ('''	kfree_type(struct snap_walk, w);
}
''', '''	kfree_type(struct snap_walk, w);
}
''' + MOVE),
    ],
    'bsd/vfs/vfs_syscalls.c': [
        ('''        AT_FDCWD,CAST_USER_ADDR_T(to),UIO_SYSSPACE,(operation==0||operation==2)?RENAME_SWAP:RENAME_EXCL);
}
#endif
''', '''        AT_FDCWD,CAST_USER_ADDR_T(to),UIO_SYSSPACE,(operation==0||operation==2)?RENAME_SWAP:RENAME_EXCL);
}
#endif
''' + RENAME),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''extern void kebab_snap_list(void);               /* kebab 0103 */
''', '''extern void kebab_snap_list(void);               /* kebab 0103 */
#define UD_SNAP_MOVE 135u          /* kebab 0104 */
extern void kebab_snap_move_arm(bool back, const char *text, uint32_t length);   /* kebab 0104 */
extern void kebab_snap_move(void);               /* kebab 0104 */
'''),
        ('''				kebab_log_pull_arm(buf + i + sizeof("LOGGET ") - 1,
				    received - i - (uint32_t)(sizeof("LOGGET ") - 1));
				return UD_LOG_GET;
			}
		}
''', '''				kebab_log_pull_arm(buf + i + sizeof("LOGGET ") - 1,
				    received - i - (uint32_t)(sizeof("LOGGET ") - 1));
				return UD_LOG_GET;
			}
		}
		/* kebab 0104: SNAPASIDE and SNAPBACK carry a bundle ID, copied out here before the buffer is re-armed */
		for (uint32_t i = 0; i + sizeof("SNAPASIDE ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "SNAPASIDE ", sizeof("SNAPASIDE ") - 1)) {
				kebab_snap_move_arm(false, buf + i + sizeof("SNAPASIDE ") - 1,
				    received - i - (uint32_t)(sizeof("SNAPASIDE ") - 1));
				return UD_SNAP_MOVE;
			}
		}
		for (uint32_t i = 0; i + sizeof("SNAPBACK ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "SNAPBACK ", sizeof("SNAPBACK ") - 1)) {
				kebab_snap_move_arm(true, buf + i + sizeof("SNAPBACK ") - 1,
				    received - i - (uint32_t)(sizeof("SNAPBACK ") - 1));
				return UD_SNAP_MOVE;
			}
		}
'''),
        ('''	} else if (command == UD_SNAP_LIST) {    /* kebab 0103: read-only */
		kebab_snap_list();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_SNAP_LIST) {    /* kebab 0103: read-only */
		kebab_snap_list();
		kebab_usb_log_flush();
	} else if (command == UD_SNAP_MOVE) {    /* kebab 0104: renames one app's Library/SplashBoard folder */
		kebab_snap_move();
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
        if 'kebab 0104' in text:
            raise SystemExit(f'{name}: already patched')
        if name.startswith('bsd/dev/') and 'kebab 0103' not in text:
            raise SystemExit(f'{name}: 0103 is not in this tree')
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
