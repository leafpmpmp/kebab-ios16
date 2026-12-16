#!/usr/bin/env python3
"""The poster's snapshot listed, and set aside and back, over the console (kebab 0107, on 0106).

Run 179 and the research after it found that PaperBoardUI's purple blurs are drawn on the CPU from the poster's
snapshot, RuntimeSnapshot-<variant> in the poster's instance folder in PosterBoard's data store, which is kept
across boots and taken again only when PaperBoardUI needs one (a missing file makes it take one). Its date says
whether it was taken before hj-0023. Two changes:
  - bsd/dev/kebab_log_pull.c:
    - SNAPLS also lists Library/Application Support/PRBPosterExtensionDataStore, in each app's data container (after
      PaperBoardUI's roots) and in /private/var/mobile (after PaperBoardUI's there), with a count of the apps that
      have it. The same walker, 8 levels deep instead of 5, entering on the way only the folders that lead to each
      poster's instance folders: Extensions (level 2), configurations (level 4) and versions (level 6); every other
      entry at those levels is listed and not entered ("off the way"). Names masked as before.
    - console POSTERASIDE <name> and POSTERBACK <name>: <name> is a file name starting with RuntimeSnapshot (letters,
      digits, dots and dashes, at most 100 characters), copied out of the console's buffer and used
      once. The instance folder is the one, in every store looked at, that holds <name> (POSTERASIDE) or
      <name>.kebab-old (POSTERBACK) as a regular file, every step found without following a link; with none or more
      than one, or more than the limits, nothing changes. POSTERASIDE renames <name> to <name>.kebab-old;
      POSTERBACK moves a <name> made since to <name>.kebab-new, then <name>.kebab-old back, and if the first rename
      fails the second is not tried. Through 0104's kebab_snap_rename() (exclusive, following no link, the usual
      checks). Nothing is deleted, opened or written; no container or folder name is printed.
  - bsd/dev/kebab_usb.c: POSTERASIDE and POSTERBACK as command 138, armed with their argument where they are seen,
    like SNAPASIDE, run on the console's thread, then a flush.

usage: patch-kebab-poster-aside.py XNU_TREE   (a tree with 0106)
"""
import sys
from pathlib import Path

LISTED = r'''
/*
 * kebab 0107: PosterBoard's data store at w->path, found a folder without following, listed under who's name: 8
 * levels deep, entering on the way only the folders of snap_poster_steps
 */
static void
snap_poster_listed(struct snap_walk *w, const char *who)
{
	w->steps = snap_poster_steps;
	snap_root(w, who, snap_poster_root);
	w->steps = NULL;
}

/* kebab 0107: PosterBoard's data store in the container <parent>/<name>; nonzero when the limit in all is reached */
static int
snap_poster_in(struct snap_walk *w, const char *who, const char *parent, const char *name, size_t length,
    unsigned *with)
{
	int error;

	if (strlen(parent) + 1 + length + 1 + sizeof(snap_poster_root) >= MAXPATHLEN) {
		say("KEBAB SNAPLS root %s %s: a path too long\n", who, snap_poster_root);
		return 0;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s", parent, (int)length, name, snap_poster_root);
	error = snap_folder_steps(w);
	if (error == ENOENT) {
		return 0;
	}
	if (error != 0) {
		say("KEBAB SNAPLS root %s %s: not a folder found without following, error %d\n", who, snap_poster_root,
		    error);
		return 0;
	}
	(*with)++;
	snap_poster_listed(w, who);
	return w->full ? 1 : 0;
}

'''

ENTERS = r'''/* kebab 0107: the levels a root is listed to */
static unsigned
snap_depth(const struct snap_walk *w)
{
	return w->steps != NULL ? SNAP_POSTER_DEPTH : SNAP_DEPTH;
}

/*
 * kebab 0107: whether the folder name, an entry at level w->depth, is entered: within the root's levels and, for a
 * root with steps, the folder its level leads through (NULL: any)
 */
static bool
snap_enters(const struct snap_walk *w, const char *name, size_t length)
{
	const char *step;

	if (w->depth >= snap_depth(w)) {
		return false;
	}
	if (w->steps == NULL || (step = w->steps[w->depth - 1]) == NULL) {
		return true;
	}
	return strlen(step) == length && memcmp(step, name, length) == 0;
}

'''

POSTER = r'''
/* ---- kebab 0107: the poster's snapshot set aside, and back ---- */

#define POSTER_NAME_MOST 100u
#define POSTER_ENTRIES_MOST 4000u       /* entries on the way looked at, in all the stores */

static const char poster_prefix[] = "RuntimeSnapshot";
static const char poster_old_end[] = ".kebab-old";
static const char poster_new_end[] = ".kebab-new";

/* the request, copied out of the console's buffer by kebab_poster_move_arm(); used once */
static char poster_name[POSTER_NAME_MOST + 1];
static char poster_old[POSTER_NAME_MOST + sizeof(poster_old_end)];
static char poster_new[POSTER_NAME_MOST + sizeof(poster_new_end)];
static bool poster_back;
static const char *poster_wrong = "nothing asked";

/* "<name>\n": RuntimeSnapshot, then letters, digits, dots and dashes */
void
kebab_poster_move_arm(bool back, const char *text, uint32_t length)
{
	uint32_t n = 0;

	poster_back = back;
	poster_wrong = NULL;
	poster_name[0] = 0;
	while (n < length && text[n] != '\n') {
		n++;
	}
	if (n >= length) {
		poster_wrong = "no end of line";
		return;
	}
	if (n < sizeof(poster_prefix) - 1 || n > POSTER_NAME_MOST ||
	    memcmp(text, poster_prefix, sizeof(poster_prefix) - 1) != 0) {
		poster_wrong = "the name does not start with RuntimeSnapshot, or is longer than 100 characters";
		return;
	}
	for (uint32_t i = 0; i < n; i++) {
		char c = text[i];

		if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' ||
		    c == '-')) {
			poster_wrong = "a name is letters, digits, dots and dashes";
			return;
		}
	}
	memcpy(poster_name, text, n);
	poster_name[n] = 0;
}

/*
 * an entry at level w->depth of a store at w->path: the folders of snap_poster_steps are entered, each found without
 * following; at the last level, an instance folder, whether it holds <w->under> as a regular file
 */
static int
poster_find_each(struct snap_walk *w, const char *name, size_t length)
{
	const char *step = snap_poster_steps[w->depth - 1];
	size_t at = strlen(w->path);
	vnode_t vp = NULLVP;
	bool folder;

	if (step != NULL && (strlen(step) != length || memcmp(step, name, length) != 0)) {
		return 0;
	}
	if (++w->entries > POSTER_ENTRIES_MOST) {
		w->full = true;
		return 1;
	}
	if (at + 1 + length + 1 + strlen(poster_old) >= MAXPATHLEN) {
		w->too_long++;
		return 0;
	}
	w->path[at] = '/';
	memcpy(w->path + at + 1, name, length);
	w->path[at + 1 + length] = 0;
	if (vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context) != 0) {
		w->path[at] = 0;
		return 0;
	}
	folder = vnode_isdir(vp);
	vnode_put(vp);
	if (folder && w->depth < SNAP_POSTER_DEPTH - 1) {
		w->depth++;
		(void)snap_read_folder(w, w->path, poster_find_each);
		w->depth--;
	} else if (folder) {
		size_t here = strlen(w->path);

		snprintf(w->path + here, MAXPATHLEN - here, "/%s", w->under);
		if (vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context) == 0) {
			bool file = vnode_isreg(vp);

			vnode_put(vp);
			w->path[here] = 0;
			if (file && ++w->matches == 1) {
				snprintf(w->found, MAXPATHLEN, "%s", w->path);
			}
		}
		w->path[here] = 0;
	}
	w->path[at] = 0;
	return w->full ? 1 : 0;
}

/* the store at w->path, when it is a folder found without following */
static void
poster_store(struct snap_walk *w)
{
	if (snap_folder_steps(w) != 0) {
		return;
	}
	w->stores++;
	w->depth = 1;
	(void)snap_read_folder(w, w->path, poster_find_each);
}

/* an app's data container: its store */
static int
poster_app_each(struct snap_walk *w, const char *name, size_t length)
{
	if (++w->apps > SNAP_CONTAINERS_MOST) {
		w->full = true;
		return 1;
	}
	if (sizeof(snap_apps) + length + sizeof(snap_poster_root) + 1 >= MAXPATHLEN) {
		w->too_long++;
		return 0;
	}
	snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s", snap_apps, (int)length, name, snap_poster_root);
	poster_store(w);
	return w->full ? 1 : 0;
}

/*
 * a rename in the instance folder found, told: what (the file, the one taken since, the one set aside) to which name;
 * each line names at most two files, so a line stays whole with names of 100 characters
 */
static int
poster_rename(const char *verb, struct snap_walk *w, const char *what, const char *from, const char *to)
{
	int error = snap_rename_in(w, from, to);

	if (error == 0) {
		say("KEBAB %s %s: %s moved to %s\n", verb, poster_name, what, to);
	} else {
		say("KEBAB %s %s: %s not moved to %s, error %d\n", verb, poster_name, what, to, error);
	}
	return error;
}

/* console POSTERASIDE and POSTERBACK */
void
kebab_poster_move(void)
{
	const char *verb = poster_back ? "POSTERBACK" : "POSTERASIDE";
	const char *aside = poster_back ? " set aside" : "";
	struct snap_walk *w = NULL;
	vnode_t vp = NULLVP;
	int error;

	if (poster_wrong != NULL) {
		say("KEBAB %s: refused: %s; nothing changed\n", verb, poster_wrong);
		goto end;
	}
	w = kalloc_type(struct snap_walk, Z_WAITOK | Z_ZERO);
	if (w == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	w->context = vfs_context_current();
	snprintf(poster_old, sizeof(poster_old), "%s%s", poster_name, poster_old_end);
	snprintf(poster_new, sizeof(poster_new), "%s%s", poster_name, poster_new_end);
	w->under = poster_back ? poster_old : poster_name;
	w->path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->shown = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	w->found = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	if (w->path == NULL || w->shown == NULL || w->found == NULL) {
		say("KEBAB %s: no memory; nothing changed\n", verb);
		goto end;
	}
	if ((error = snap_read_folder(w, snap_apps, poster_app_each)) != 0) {
		say("KEBAB %s %s: the app containers not listed, error %d; nothing changed\n", verb, poster_name, error);
		goto end;
	}
	if (!w->full) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_poster_root);
		poster_store(w);
	}
	if (w->full || w->matches != 1) {
		say("KEBAB %s %s: %u app containers and the system's, %u stores, %u entries looked at%s, %u too long to "
		    "look at, %u instance folders with it%s; nothing changed\n", verb, poster_name, w->apps, w->stores,
		    w->entries, w->full ? " (more than the limits)" : "", w->too_long, w->matches, aside);
		goto end;
	}
	say("KEBAB %s %s: one instance folder in %u stores has it%s\n", verb, poster_name, w->stores, aside);
	if (!poster_back) {
		(void)poster_rename(verb, w, "it", poster_name, poster_old);
		goto end;
	}
	/* a snapshot PaperBoardUI took since goes aside first; if that fails, the old one stays where it is */
	snprintf(w->path, MAXPATHLEN, "%s/%s", w->found, poster_name);
	if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {
		bool file = vnode_isreg(vp);

		vnode_put(vp);
		if (!file) {
			say("KEBAB POSTERBACK %s: the one there now is not a file; nothing changed\n", poster_name);
			goto end;
		}
		if (poster_rename(verb, w, "the one taken since", poster_name, poster_new) != 0) {
			say("KEBAB POSTERBACK %s: nothing changed\n", poster_name);
			goto end;
		}
	} else if (error != ENOENT) {
		say("KEBAB POSTERBACK %s: the one there now not looked up, error %d; nothing changed\n", poster_name, error);
		goto end;
	}
	(void)poster_rename(verb, w, "the one set aside", poster_old, poster_name);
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
	poster_wrong = "nothing asked";
	poster_name[0] = 0;
	say("KEBAB %s: end\n", verb);
}

/* ---- end of kebab 0107 ---- */
'''

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        ('''void kebab_pb_move(void);              /* kebab 0106 */
''', '''void kebab_pb_move(void);              /* kebab 0106 */
void kebab_poster_move_arm(bool back, const char *text, uint32_t length);   /* kebab 0107 */
void kebab_poster_move(void);          /* kebab 0107 */
'''),
        ('''#define SNAP_PB_ROOTS   (sizeof(snap_pb_roots) / sizeof(snap_pb_roots[0]))
''', '''#define SNAP_PB_ROOTS   (sizeof(snap_pb_roots) / sizeof(snap_pb_roots[0]))
/*
 * kebab 0107: PosterBoard's data store, in each app's data container and in /private/var/mobile, listed 8 levels
 * deep; on the way only the folders that lead to each poster's instance folders are entered:
 * <store version>/Extensions/<extension>/configurations/<poster>/versions/<version>/
 */
static const char snap_poster_root[] = "Library/Application Support/PRBPosterExtensionDataStore";
#define SNAP_POSTER_DEPTH 8u
static const char *const snap_poster_steps[SNAP_POSTER_DEPTH - 1] = { NULL, "Extensions", NULL, "configurations",
	                                                                NULL, "versions", NULL };
'''),
        ('''	unsigned systems, systems_with[SNAP_PB_ROOTS], apps_pb_with[SNAP_PB_ROOTS];   /* kebab 0106 */
''', '''	unsigned systems, systems_with[SNAP_PB_ROOTS], apps_pb_with[SNAP_PB_ROOTS];   /* kebab 0106 */
	const char *const *steps;       /* kebab 0107: the folder each level leads through (NULL: any), or NULL */
	unsigned apps_poster_with, stores, too_long;   /* kebab 0107 */
'''),
        ('''/* one entry of the folder at w->path; a folder is entered while the levels allow */
''', ENTERS + '''/* one entry of the folder at w->path; a folder is entered while the levels allow */
'''),
        ('''	bool folder, file;
	int error;

	if (w->entries >= SNAP_ROOT_MOST) {
''', '''	bool folder, file, enter;
	int error;

	if (w->entries >= SNAP_ROOT_MOST) {
'''),
        ('''	folder = vnode_isdir(vp);
	file = vnode_isreg(vp);
	(void)snap_attributes(w, vp, &made, &modified, &size);
	vnode_put(vp);
	if (file) {
		say("KEBAB SNAPLS f %s size %llu made %ld modified %ld\\n", snap_shown(w), size, made, modified);
''', '''	folder = vnode_isdir(vp);
	file = vnode_isreg(vp);
	enter = folder && snap_enters(w, name, length);
	(void)snap_attributes(w, vp, &made, &modified, &size);
	vnode_put(vp);
	if (file) {
		say("KEBAB SNAPLS f %s size %llu made %ld modified %ld\\n", snap_shown(w), size, made, modified);
'''),
        ('''		    folder ? (w->depth < SNAP_DEPTH ? "" : " (deeper, not entered)") : " (not entered)");
	}
	snap_said(w);
	if (folder && w->depth < SNAP_DEPTH) {
''', '''		    !folder ? " (not entered)" : enter ? "" : w->depth < snap_depth(w) ? " (off the way, not entered)" :
		    " (deeper, not entered)");
	}
	snap_said(w);
	if (enter) {
'''),
        ('''/* kebab 0106: a system data container: PaperBoardUI's roots, named by the container's position only */
''', LISTED.lstrip('\n') + '''/* kebab 0106: a system data container: PaperBoardUI's roots, named by the container's position only */
'''),
        ('''		if (snap_pb_root(w, who, snap_apps, name, length, r, w->apps_pb_with)) {
			return 1;
		}
	}
	return 0;
}
''', '''		if (snap_pb_root(w, who, snap_apps, name, length, r, w->apps_pb_with)) {
			return 1;
		}
	}
	/* kebab 0107: and PosterBoard's data store */
	if (snap_poster_in(w, who, snap_apps, name, length, &w->apps_poster_with)) {
		return 1;
	}
	return 0;
}
'''),
        ('''	    w->apps_pb_with[1], snap_pb_roots[1], w->apps_pb_with[2], snap_pb_roots[2]);
''', '''	    w->apps_pb_with[1], snap_pb_roots[1], w->apps_pb_with[2], snap_pb_roots[2]);
	say("KEBAB SNAPLS apps' PosterBoard: %u with %s\\n", w->apps_poster_with, snap_poster_root);
'''),
        ('''		snap_root(w, "system", snap_pb_roots[r]);
	}
	if (!w->full && (error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {
''', '''		snap_root(w, "system", snap_pb_roots[r]);
	}
	/* kebab 0107: PosterBoard's data store in /private/var/mobile */
	if (!w->full) {
		snprintf(w->path, MAXPATHLEN, "%s/%s", snap_mobile, snap_poster_root);
		if ((error = snap_folder_steps(w)) != 0) {
			say("KEBAB SNAPLS root system %s: not there, error %d\\n", snap_poster_root, error);
		} else {
			snap_poster_listed(w, "system");
		}
	}
	if (!w->full && (error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {
'''),
        ('''/* ---- end of kebab 0106 ---- */
''', '''/* ---- end of kebab 0106 ---- */
''' + POSTER),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''extern void kebab_pb_move(void);                 /* kebab 0106 */
''', '''extern void kebab_pb_move(void);                 /* kebab 0106 */
#define UD_POSTER_MOVE 138u        /* kebab 0107 */
extern void kebab_poster_move_arm(bool back, const char *text, uint32_t length);   /* kebab 0107 */
extern void kebab_poster_move(void);             /* kebab 0107 */
'''),
        ('''				return UD_SNAP_GET;
			}
		}
''', '''				return UD_SNAP_GET;
			}
		}
		/* kebab 0107: POSTERASIDE and POSTERBACK carry a file name, copied out here before the buffer is re-armed */
		for (uint32_t i = 0; i + sizeof("POSTERASIDE ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "POSTERASIDE ", sizeof("POSTERASIDE ") - 1)) {
				kebab_poster_move_arm(false, buf + i + sizeof("POSTERASIDE ") - 1,
				    received - i - (uint32_t)(sizeof("POSTERASIDE ") - 1));
				return UD_POSTER_MOVE;
			}
		}
		for (uint32_t i = 0; i + sizeof("POSTERBACK ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "POSTERBACK ", sizeof("POSTERBACK ") - 1)) {
				kebab_poster_move_arm(true, buf + i + sizeof("POSTERBACK ") - 1,
				    received - i - (uint32_t)(sizeof("POSTERBACK ") - 1));
				return UD_POSTER_MOVE;
			}
		}
'''),
        ('''	} else if (command == UD_PB_MOVE) {      /* kebab 0106: renames one system container's PaperBoardUI cache folder */
		kebab_pb_move();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_PB_MOVE) {      /* kebab 0106: renames one system container's PaperBoardUI cache folder */
		kebab_pb_move();
		kebab_usb_log_flush();
	} else if (command == UD_POSTER_MOVE) {  /* kebab 0107: renames one poster snapshot file */
		kebab_poster_move();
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
        if 'kebab 0107' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0106' not in text:
            raise SystemExit(f'{name}: 0106 is not in this tree')
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        if name.endswith('kebab_log_pull.c'):
            if not text.endswith('/* ---- end of kebab 0105 ---- */\n'):
                raise SystemExit(f'{name}: 0105 is not the end of the file')
            if not (text.index('/* ---- end of kebab 0106 ---- */') < text.index('/* ---- kebab 0107: the poster')
                    < text.index('/* ---- end of kebab 0107 ---- */') < text.index('/* ---- what is sent')):
                raise SystemExit(f'{name}: the 0107 section is not after 0106 and before what is sent')
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
