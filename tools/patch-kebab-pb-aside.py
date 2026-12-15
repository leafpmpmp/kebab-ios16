#!/usr/bin/env python3
"""PaperBoardUI's caches listed, and set aside and back, over the console (kebab 0106, on 0105).

Run 178 found that the purple 846 x 1827 pictures behind Safari's tab overview and the app switcher's card are files
backboardd maps from PaperBoardUI's image cache: CachedSnapshot-*TintedBlur*.cpbitmap under
Library/Caches/com.apple.PaperBoardUI in a system data container. Their dates say whether they were made before
hj-0023; PaperBoardUI's cache makes a missing image again, so setting the folder aside makes it render them anew.
Two changes:
  - bsd/dev/kebab_log_pull.c:
    - SNAPLS also lists Library/Caches/com.apple.PaperBoardUI, and the .kebab-old and .kebab-new folders beside it,
      in each app's data container, in /private/var/mobile and in each system data container under
      /private/var/containers/Data/System (named "sys <n>" by position only), after everything it listed before,
      with the same walker and limits, and a count of each. A "0x" followed by hex digits (an address in a folder's
      name) prints as 0xHEX, in every name SNAPLS and SNAPGET print; a run of hex digits stops before one.
    - console PBASIDE and PBBACK, no argument. The system container is the one whose
      Library/Caches/com.apple.PaperBoardUI (PBASIDE) or ...PaperBoardUI.kebab-old (PBBACK) is a folder, every step
      found without following a link; with none or more than one, or more than 4,000 containers, nothing changes.
      PBASIDE renames the folder to ...kebab-old; PBBACK moves a folder made since to ...kebab-new, then the old one
      back, and if the first rename fails the second is not tried. Through 0104's kebab_snap_rename() (exclusive,
      following no link, the usual checks). Nothing is deleted, opened or written; containers print by count only.
  - bsd/dev/kebab_usb.c: PBASIDE and PBBACK as command 137, armed where they are seen, run on the console's thread
    like SNAPASIDE, then a flush.

usage: patch-kebab-pb-aside.py XNU_TREE   (a tree with 0105)
"""
import sys
from pathlib import Path

PB_ROOT = r'''
/*
 * kebab 0106: PaperBoardUI's root r in the container <parent>/<name>, listed under who's name when it is a folder
 * found without following; nonzero when the limit in all is reached
 */
static int
snap_pb_root(struct snap_walk *w, const char *who, const char *parent, const char *name, size_t length, unsigned r,
    unsigned *with)
{
	int error;

	if (strlen(parent) + 1 + length + 1 + strlen(snap_pb_roots[r]) >= MAXPATHLEN) {
		say("KEBAB SNAPLS root %s %s: a path too long\n", who, snap_pb_roots[r]);
		return 0;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s", parent, (int)length, name, snap_pb_roots[r]);
	error = snap_folder_steps(w);
	if (error == ENOENT) {
		return 0;
	}
	if (error != 0) {
		say("KEBAB SNAPLS root %s %s: not a folder found without following, error %d\n", who, snap_pb_roots[r],
		    error);
		return 0;
	}
	with[r]++;
	snap_root(w, who, snap_pb_roots[r]);
	return w->full ? 1 : 0;
}

/* kebab 0106: a system data container: PaperBoardUI's roots, named by the container's position only */
static int
snap_system_each(struct snap_walk *w, const char *name, size_t length)
{
	char who[24];

	if (w->full) {
		return 1;
	}
	w->systems++;
	snprintf(who, sizeof(who), "sys %u", w->systems);
	for (unsigned r = 0; r < SNAP_PB_ROOTS; r++) {
		if (snap_pb_root(w, who, snap_systems, name, length, r, w->systems_with)) {
			return 1;
		}
	}
	return 0;
}

'''

PB = r'''
/* ---- kebab 0106: PaperBoardUI's caches set aside, and back ---- */

static const char pb_here[] = "Library/Caches/com.apple.PaperBoardUI";
static const char pb_old[] = "Library/Caches/com.apple.PaperBoardUI.kebab-old";
static const char pb_new[] = "Library/Caches/com.apple.PaperBoardUI.kebab-new";
static const char pb_name[] = "PaperBoardUI";

/* the request, set where PBASIDE or PBBACK is seen; used once */
static bool pb_back;
static const char *pb_wrong = "nothing asked";

void
kebab_pb_move_arm(bool back)
{
	pb_back = back;
	pb_wrong = NULL;
}

/* a system data container whose <under> is a folder, each step found without following */
static int
pb_find_each(struct snap_walk *w, const char *name, size_t length)
{
	if (++w->systems > SNAP_CONTAINERS_MOST) {
		w->full = true;
		return 1;
	}
	if (sizeof(snap_systems) + length + 1 + strlen(w->under) + 1 >= MAXPATHLEN) {
		w->entries++;                   /* too long to look at */
		return 0;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s", snap_systems, (int)length, name, w->under);
	if (snap_folder_steps(w) == 0 && ++w->matches == 1) {
		snprintf(w->found, MAXPATHLEN, "%s/%.*s", snap_systems, (int)length, name);
	}
	return 0;
}

/* console PBASIDE and PBBACK */
void
kebab_pb_move(void)
{
	const char *verb = pb_back ? "PBBACK" : "PBASIDE";
	struct snap_walk *w = NULL;
	vnode_t vp = NULLVP;
	int error;

	if (pb_wrong != NULL) {
		say("KEBAB %s: refused: %s; nothing changed\n", verb, pb_wrong);
		goto end;
	}
	w = kalloc_type(struct snap_walk, Z_WAITOK | Z_ZERO);
	if (w == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	w->context = vfs_context_current();
	w->bundle = pb_name;
	w->under = pb_back ? pb_old : pb_here;
	w->path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->shown = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->found = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	if (w->path == NULL || w->shown == NULL || w->found == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	if ((error = snap_read_folder(w, snap_systems, pb_find_each)) != 0) {
		say("KEBAB %s %s: the system containers not listed, error %d; nothing changed\n", verb, w->bundle, error);
		goto end;
	}
	if (w->full || w->matches != 1) {
		say("KEBAB %s %s: %u system containers%s, %u too long to look at, %u with %s; nothing changed\n", verb,
		    w->bundle, w->systems, w->full ? " (more than the limit)" : "", w->entries, w->matches, w->under);
		goto end;
	}
	say("KEBAB %s %s: one of %u system containers has %s\n", verb, w->bundle, w->systems, w->under);
	if (!pb_back) {
		snap_moved(verb, w, pb_here, pb_old, snap_rename_in(w, pb_here, pb_old));
		goto end;
	}
	/* a folder PaperBoardUI made since goes aside first; if that fails, the old one stays where it is */
	snprintf(w->path, MAXPATHLEN, "%s/%s", w->found, pb_here);
	if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {
		bool folder = vnode_isdir(vp);

		vnode_put(vp);
		if (!folder) {
			say("KEBAB PBBACK %s: %s is not a folder; nothing changed\n", w->bundle, pb_here);
			goto end;
		}
		error = snap_rename_in(w, pb_here, pb_new);
		snap_moved(verb, w, pb_here, pb_new, error);
		if (error != 0) {
			say("KEBAB PBBACK %s: nothing changed\n", w->bundle);
			goto end;
		}
	} else if (error != ENOENT) {
		say("KEBAB PBBACK %s: %s not looked up, error %d; nothing changed\n", w->bundle, pb_here, error);
		goto end;
	}
	snap_moved(verb, w, pb_old, pb_here, snap_rename_in(w, pb_old, pb_here));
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
	pb_wrong = "nothing asked";
	say("KEBAB %s: end\n", verb);
}

/* ---- end of kebab 0106 ---- */

'''

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        ('''void kebab_snap_get(void);             /* kebab 0105 */
''', '''void kebab_snap_get(void);             /* kebab 0105 */
void kebab_pb_move_arm(bool back);     /* kebab 0106 */
void kebab_pb_move(void);              /* kebab 0106 */
'''),
        ('''#define SNAP_SYSTEM_ROOTS 2u
''', '''#define SNAP_SYSTEM_ROOTS 2u
/*
 * kebab 0106: PaperBoardUI's caches, in each app's data container, in /private/var/mobile and in each system data
 * container; beside them the folders PBASIDE and PBBACK set aside
 */
static const char snap_systems[] = "/private/var/containers/Data/System";
static const char *const snap_pb_roots[] = { "Library/Caches/com.apple.PaperBoardUI",
	                                     "Library/Caches/com.apple.PaperBoardUI.kebab-old",
	                                     "Library/Caches/com.apple.PaperBoardUI.kebab-new" };
#define SNAP_PB_ROOTS   (sizeof(snap_pb_roots) / sizeof(snap_pb_roots[0]))
'''),
        ('''	unsigned matches;
};
''', '''	unsigned matches;
	unsigned systems, systems_with[SNAP_PB_ROOTS], apps_pb_with[SNAP_PB_ROOTS];   /* kebab 0106 */
};
'''),
        ('''/*
 * What is printed of n bytes at in: a UUID as "UUID"; a run of hex digits and dashes, starting at a hex digit and
 * not ending in a dash, with SNAP_HEX_RUN hex digits or more, as "HEX"; a byte outside printable ASCII as '?'.
 * False when it does not fit in cap bytes with its end.
 */
''', '''/*
 * What is printed of n bytes at in: a UUID as "UUID"; a run of hex digits and dashes, starting at a hex digit and
 * not ending in a dash, with SNAP_HEX_RUN hex digits or more, as "HEX"; a byte outside printable ASCII as '?'.
 * kebab 0106: "0x" and the hex digits after it, an address, as "0xHEX".
 * False when it does not fit in cap bytes with its end.
 */
'''),
        ('''static bool
snap_put(char *out, size_t cap, size_t *o, const char *piece, size_t length)
''', '''/* kebab 0106: the length of "0x" and the hex digits after it at s, an address; 0 when there is none */
static size_t
snap_address_at(const char *s, size_t left)
{
	size_t length = 2;

	if (left < 3 || s[0] != '0' || (s[1] != 'x' && s[1] != 'X') || !snap_hex(s[2])) {
		return 0;
	}
	while (length < left && snap_hex(s[length])) {
		length++;
	}
	return length;
}

static bool
snap_put(char *out, size_t cap, size_t *o, const char *piece, size_t length)
'''),
        ('''		if (snap_hex(in[i])) {
			size_t run = 0, end = 0, hex = 0;

''', '''		if (snap_hex(in[i])) {
			size_t run = 0, end = 0, hex = 0, address = snap_address_at(in + i, n - i);

			if (address != 0) {
				if (!snap_put(out, cap, &o, "0xHEX", 5)) {
					return false;
				}
				i += address;
				continue;
			}
'''),
        ('''			while (i + run < n && (snap_hex(in[i + run]) || in[i + run] == '-')) {
''', '''			while (i + run < n && (snap_hex(in[i + run]) || in[i + run] == '-') &&
			    (run == 0 || snap_address_at(in + i + run, n - i - run) == 0)) {
'''),
        ('''/* an app's data container: its roots, named by the container's position only */
''', PB_ROOT.lstrip('\n') + '''/* an app's data container: its roots, named by the container's position only */
'''),
        ('''		w->apps_with[r]++;
		snap_root(w, who, snap_roots[r]);
		if (w->full) {
			return 1;
		}
	}
	return 0;
}
''', '''		w->apps_with[r]++;
		snap_root(w, who, snap_roots[r]);
		if (w->full) {
			return 1;
		}
	}
	/* kebab 0106: and PaperBoardUI's caches */
	for (unsigned r = 0; r < SNAP_PB_ROOTS; r++) {
		if (snap_pb_root(w, who, snap_apps, name, length, r, w->apps_pb_with)) {
			return 1;
		}
	}
	return 0;
}
'''),
        ('''	    w->apps_with[3], snap_roots[3]);
	say("KEBAB SNAPLS: end; %u entries%s\\n", w->all, w->full ? " (the limit in all was reached)" : "");
''', '''	    w->apps_with[3], snap_roots[3]);
	say("KEBAB SNAPLS apps' PaperBoardUI: %u with %s, %u with %s, %u with %s\\n", w->apps_pb_with[0], snap_pb_roots[0],
	    w->apps_pb_with[1], snap_pb_roots[1], w->apps_pb_with[2], snap_pb_roots[2]);
	/* kebab 0106: PaperBoardUI's caches in /private/var/mobile, then in each system data container */
	for (unsigned r = 0; r < SNAP_PB_ROOTS && !w->full; r++) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_pb_roots[r]);
		if ((error = snap_folder_steps(w)) != 0) {
			say("KEBAB SNAPLS root system %s: not there, error %d\\n", snap_pb_roots[r], error);
			continue;
		}
		snap_root(w, "system", snap_pb_roots[r]);
	}
	if (!w->full && (error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {
		say("KEBAB SNAPLS systems: not listed, error %d\\n", error);
	}
	say("KEBAB SNAPLS systems: %u containers, %u with %s, %u with %s, %u with %s\\n", w->systems, w->systems_with[0],
	    snap_pb_roots[0], w->systems_with[1], snap_pb_roots[1], w->systems_with[2], snap_pb_roots[2]);
	say("KEBAB SNAPLS: end; %u entries%s\\n", w->all, w->full ? " (the limit in all was reached)" : "");
'''),
        ('''	snap_wrong = "nothing asked";
	snap_bundle[0] = 0;
	say("KEBAB %s: end\\n", verb);
}
''', '''	snap_wrong = "nothing asked";
	snap_bundle[0] = 0;
	say("KEBAB %s: end\\n", verb);
}
''' + PB.rstrip('\n') + '\n'),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''extern void kebab_snap_get(void);                /* kebab 0105 */
''', '''extern void kebab_snap_get(void);                /* kebab 0105 */
#define UD_PB_MOVE 137u            /* kebab 0106 */
extern void kebab_pb_move_arm(bool back);        /* kebab 0106 */
extern void kebab_pb_move(void);                 /* kebab 0106 */
'''),
        ('''		if (ud_command_seen(buf, received, "SNAPLS\\n", sizeof("SNAPLS\\n") - 1)) {
			return UD_SNAP_LIST;          /* kebab 0103 */
		}
''', '''		if (ud_command_seen(buf, received, "SNAPLS\\n", sizeof("SNAPLS\\n") - 1)) {
			return UD_SNAP_LIST;          /* kebab 0103 */
		}
		/* kebab 0106: PBASIDE and PBBACK carry no argument; armed here, as the bundle commands are */
		if (ud_command_seen(buf, received, "PBASIDE\\n", sizeof("PBASIDE\\n") - 1)) {
			kebab_pb_move_arm(false);
			return UD_PB_MOVE;
		}
		if (ud_command_seen(buf, received, "PBBACK\\n", sizeof("PBBACK\\n") - 1)) {
			kebab_pb_move_arm(true);
			return UD_PB_MOVE;
		}
'''),
        ('''	} else if (command == UD_SNAP_GET) {     /* kebab 0105: read-only */
		kebab_snap_get();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_SNAP_GET) {     /* kebab 0105: read-only */
		kebab_snap_get();
		kebab_usb_log_flush();
	} else if (command == UD_PB_MOVE) {      /* kebab 0106: renames one system container's PaperBoardUI cache folder */
		kebab_pb_move();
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
        if 'kebab 0106' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0105' not in text:
            raise SystemExit(f'{name}: 0105 is not in this tree')
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        if name.endswith('kebab_log_pull.c'):
            if not text.endswith('/* ---- end of kebab 0105 ---- */\n'):
                raise SystemExit(f'{name}: 0105 is not the end of the file')
            if text.index('/* ---- end of kebab 0106 ---- */') > text.index('/* ---- what is sent'):
                raise SystemExit(f'{name}: the 0106 section is not before what is sent')
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
