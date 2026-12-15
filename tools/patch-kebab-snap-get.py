#!/usr/bin/env python3
"""One app's launch images sent over the console (kebab 0105, on 0104).

Run 176 moved Safari's stored launch images aside; SplashBoard made new ones, and flat purple 846 x 1827 textures
appeared in the same seconds. Whether the new files are themselves purple is read from the files. Two changes:
  - bsd/dev/kebab_log_pull.c: console SNAPGET <bundle>. The bundle ID is taken as SNAPASIDE's is. The app is the
    one data container whose Snapshots/<bundle> - {DEFAULT GROUP} is a folder under Library/SplashBoard,
    Library/SplashBoard.kebab-old or Library/SplashBoard.kebab-new, every step found without following a link.
    In those three roots, only the launch group folder and its downscaled folder are read: regular files found
    without following, named *.ktx, at most 16 files of at most 64 KiB. Scene snapshots (pictures of the app's
    screens) are never read. Each file is sent as LOGGET sends a file: a start line (its number, root, masked path,
    size and times), base64 lines with offsets, an end line with its crc32; with LOGGET's Wi-Fi blanking, and
    refused, as LOGGET is, when no network has been joined. The container is never named; nothing is written.
  - bsd/dev/kebab_usb.c: SNAPGET as command 136, armed like SNAPASIDE, run on the console's thread, then a flush.

usage: patch-kebab-snap-get.py XNU_TREE   (a tree with 0104)
"""
import sys
from pathlib import Path

GET = r'''

/* ---- kebab 0105: one app's launch images sent ---- */

#define SNAPGET_FILES_MOST      16u
#define SNAPGET_FILE_MOST       (64u * 1024u)

/* the roots SNAPASIDE and SNAPBACK move between; in each, the launch group and its downscaled folder only */
static const char *const snapget_roots[] = { "Library/SplashBoard", "Library/SplashBoard.kebab-old",
	                                     "Library/SplashBoard.kebab-new" };
#define SNAPGET_ROOTS   (sizeof(snapget_roots) / sizeof(snapget_roots[0]))
static const char *const snapget_folders[] = { "", "/downscaled" };
#define SNAPGET_FOLDERS (sizeof(snapget_folders) / sizeof(snapget_folders[0]))
static const char snapget_end[] = ".ktx";

static bool snapget_asked;

struct snapget {
	struct snap_walk w;             /* first: the walk's callbacks get it */
	struct sent s;
	void *forms;
	unsigned count;
	uint8_t *data;                  /* SNAPGET_FILE_MOST */
	const char *root;
	unsigned files, sent, refused, others;
	bool stopped;
};

/* "<bundle ID>\n", taken as SNAPASIDE's is */
void
kebab_snap_get_arm(const char *text, uint32_t length)
{
	kebab_snap_move_arm(false, text, length);
	snapget_asked = true;
}

/* a container whose launch group is a folder under one of the roots, each step found without following */
static int
snapget_find_each(struct snap_walk *w, const char *name, size_t length)
{
	if (++w->apps > SNAP_CONTAINERS_MOST) {
		w->full = true;
		return 1;
	}
	if (sizeof(snap_apps) + length + sizeof("Library/SplashBoard.kebab-old") + sizeof("/Snapshots/") +
	    strlen(w->bundle) + sizeof(snap_group_end) + 1 >= MAXPATHLEN) {
		w->entries++;                   /* too long to look at */
		return 0;
	}
	for (unsigned r = 0; r < SNAPGET_ROOTS; r++) {
		snprintf(w->path, MAXPATHLEN, "%s/%.*s/%s/Snapshots/%s%s", snap_apps, (int)length, name, snapget_roots[r],
		    w->bundle, snap_group_end);
		if (snap_folder_steps(w) == 0) {
			if (++w->matches == 1) {
				snprintf(w->found, MAXPATHLEN, "%s/%.*s", snap_apps, (int)length, name);
			}
			break;
		}
	}
	return 0;
}

/* one entry of a launch group folder at w->path: a *.ktx regular file is sent whole. The lines about one file leave
 * the bundle ID out (it is in the path), so the longest (a 29-character root, a 200-character path) fits in say()'s 319 */
static int
snapget_file_each(struct snap_walk *w, const char *name, size_t length)
{
	struct snapget *g = (struct snapget *)(void *)w;
	size_t at = strlen(w->path);
	vnode_t vp = NULLVP;
	unsigned long long size;
	long made, modified;
	unsigned found[3] = { 0, 0, 0 };
	bool file, sized;
	int error;

	if (length < sizeof(snapget_end) ||
	    memcmp(name + length - (sizeof(snapget_end) - 1), snapget_end, sizeof(snapget_end) - 1) != 0) {
		g->others++;
		return 0;
	}
	if (g->files >= SNAPGET_FILES_MOST) {
		g->stopped = true;
		return 1;
	}
	g->files++;
	if (at + 1 + length >= MAXPATHLEN) {
		say("KEBAB SNAPGET file %u: a path of %lu characters, not read\n", g->files, (unsigned long)(at + 1 + length));
		g->refused++;
		return 0;
	}
	w->path[at] = '/';
	memcpy(w->path + at + 1, name, length);
	w->path[at + 1 + length] = 0;
	if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) != 0) {
		say("KEBAB SNAPGET file %u: %s %s: gone, error %d\n", g->files, g->root, snap_shown(w), error);
		g->refused++;
		w->path[at] = 0;
		return 0;
	}
	file = vnode_isreg(vp);
	sized = snap_attributes(w, vp, &made, &modified, &size) && VATTR_IS_SUPPORTED(&w->va, va_data_size);
	say("KEBAB SNAPGET file %u: %s %s size %llu made %ld modified %ld\n", g->files, g->root, snap_shown(w), size, made,
	    modified);
	if (!file) {
		say("KEBAB SNAPGET file %u: not a regular file found without following; not read\n", g->files);
		error = -1;
	} else if (!sized) {
		say("KEBAB SNAPGET file %u: its size not had; not read\n", g->files);
		error = -1;
	} else if (size > SNAPGET_FILE_MOST) {
		say("KEBAB SNAPGET file %u: larger than %u bytes; not read\n", g->files, SNAPGET_FILE_MOST);
		error = -1;
	} else if (size > 0 && (error = file_read(vp, 0, g->data, (uint32_t)size, w->context)) != 0) {
		say("KEBAB SNAPGET file %u: not read, error %d\n", g->files, error);
	}
	vnode_put(vp);
	w->path[at] = 0;
	if (error != 0) {
		g->refused++;
		return 0;
	}
	kebab_wifi_known_forms_blank(g->forms, g->count, g->data, (uint32_t)size, found);
	memset(&g->s, 0, sizeof(g->s));
	g->s.to = ~0ull;
	g->s.crc = 0xffffffffu;
	send_bytes(&g->s, g->data, size);
	if (g->s.used != 0) {
		line_out(&g->s);
	}
	say("KEBAB SNAPGET file %u: end: %llu bytes, %llu lines, crc32 %08x; overwritten: the network's name %u times, "
	    "its passphrase %u times, the phone's addresses %u times\n", g->files, (unsigned long long)g->s.at,
	    (unsigned long long)g->s.lines, g->s.crc ^ 0xffffffffu, found[0], found[1], found[2]);
	kebab_usb_log_flush();
	g->sent++;
	return 0;
}

/* console SNAPGET */
void
kebab_snap_get(void)
{
	struct snapget *g = NULL;
	int error;

	if (!snapget_asked || snap_wrong != NULL) {
		say("KEBAB SNAPGET: refused: %s; nothing read\n", !snapget_asked ? "nothing asked" : snap_wrong);
		goto end;
	}
	if ((g = kalloc_type(struct snapget, Z_WAITOK | Z_ZERO)) == NULL) {
		say("KEBAB SNAPGET: no memory; nothing read\n");
		goto end;
	}
	if ((g->forms = kebab_wifi_known_forms_make(&g->count)) == NULL) {
		say("KEBAB SNAPGET: refused: no network has been joined on this boot, so its name could not be kept out; "
		    "join it, then ask again\n");
		goto end;
	}
	g->w.context = vfs_context_current();
	g->w.bundle = snap_bundle;
	g->w.path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	g->w.shown = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	g->w.found = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	g->data = kalloc_data(SNAPGET_FILE_MOST, Z_WAITOK);
	if (g->w.path == NULL || g->w.shown == NULL || g->w.found == NULL || g->data == NULL) {
		say("KEBAB SNAPGET: no memory; nothing read\n");
		goto end;
	}
	if ((error = snap_read_folder(&g->w, snap_apps, snapget_find_each)) != 0) {
		say("KEBAB SNAPGET %s: the containers not listed, error %d; nothing read\n", g->w.bundle, error);
		goto end;
	}
	if (g->w.full || g->w.matches != 1) {
		say("KEBAB SNAPGET %s: %u containers%s, %u too long to look at, %u with its launch group; nothing read\n",
		    g->w.bundle, g->w.apps, g->w.full ? " (more than the limit)" : "", g->w.entries, g->w.matches);
		goto end;
	}
	say("KEBAB SNAPGET %s: one of %u containers has its launch group\n", g->w.bundle, g->w.apps);
	crc_make();
	for (unsigned r = 0; r < SNAPGET_ROOTS && !g->stopped; r++) {
		for (unsigned f = 0; f < SNAPGET_FOLDERS && !g->stopped; f++) {
			g->root = snapget_roots[r];
			g->w.root_length = strlen(g->w.found) + 1 + strlen(g->root);
			snprintf(g->w.path, MAXPATHLEN, "%s/%s/Snapshots/%s%s%s", g->w.found, g->root, g->w.bundle,
			    snap_group_end, snapget_folders[f]);
			if ((error = snap_folder_steps(&g->w)) == ENOENT) {
				continue;
			}
			if (error == 0) {
				error = snap_read_folder(&g->w, g->w.path, snapget_file_each);
			}
			if (error != 0) {
				say("KEBAB SNAPGET: %s %s: not read as a folder, error %d\n", g->root, snap_shown(&g->w), error);
			}
		}
	}
	if (g->stopped) {
		say("KEBAB SNAPGET %s: more than %u files; the rest not read\n", g->w.bundle, SNAPGET_FILES_MOST);
	}
	say("KEBAB SNAPGET %s: %u files sent, %u not sent, %u other entries\n", g->w.bundle, g->sent, g->refused,
	    g->others);
end:
	if (g != NULL) {
		if (g->forms != NULL) {
			kebab_wifi_known_forms_free(g->forms);
		}
		if (g->data != NULL) {
			memset(g->data, 0, SNAPGET_FILE_MOST);
			kfree_data(g->data, SNAPGET_FILE_MOST);
		}
		if (g->w.path != NULL) {
			kfree_data(g->w.path, MAXPATHLEN);
		}
		if (g->w.shown != NULL) {
			kfree_data(g->w.shown, MAXPATHLEN);
		}
		if (g->w.found != NULL) {
			kfree_data(g->w.found, MAXPATHLEN);
		}
		kfree_type(struct snapget, g);
	}
	snapget_asked = false;
	snap_wrong = "nothing asked";
	snap_bundle[0] = 0;
	say("KEBAB SNAPGET: end\n");
}

/* ---- end of kebab 0105 ---- */
'''

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        ('''void kebab_snap_move(void);            /* kebab 0104 */
''', '''void kebab_snap_move(void);            /* kebab 0104 */
void kebab_snap_get_arm(const char *text, uint32_t length);   /* kebab 0105 */
void kebab_snap_get(void);             /* kebab 0105 */
'''),
        ('''	kfree_data(s, sizeof(*s));
	vnode_put(vp);
	kebab_wifi_known_forms_free(forms);
}
''', '''	kfree_data(s, sizeof(*s));
	vnode_put(vp);
	kebab_wifi_known_forms_free(forms);
}
''' + GET),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''extern void kebab_snap_move(void);               /* kebab 0104 */
''', '''extern void kebab_snap_move(void);               /* kebab 0104 */
#define UD_SNAP_GET 136u           /* kebab 0105 */
extern void kebab_snap_get_arm(const char *text, uint32_t length);   /* kebab 0105 */
extern void kebab_snap_get(void);                /* kebab 0105 */
'''),
        ('''				kebab_snap_move_arm(true, buf + i + sizeof("SNAPBACK ") - 1,
				    received - i - (uint32_t)(sizeof("SNAPBACK ") - 1));
				return UD_SNAP_MOVE;
			}
		}
''', '''				kebab_snap_move_arm(true, buf + i + sizeof("SNAPBACK ") - 1,
				    received - i - (uint32_t)(sizeof("SNAPBACK ") - 1));
				return UD_SNAP_MOVE;
			}
		}
		/* kebab 0105: SNAPGET carries a bundle ID, copied out here before the buffer is re-armed */
		for (uint32_t i = 0; i + sizeof("SNAPGET ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "SNAPGET ", sizeof("SNAPGET ") - 1)) {
				kebab_snap_get_arm(buf + i + sizeof("SNAPGET ") - 1,
				    received - i - (uint32_t)(sizeof("SNAPGET ") - 1));
				return UD_SNAP_GET;
			}
		}
'''),
        ('''	} else if (command == UD_SNAP_MOVE) {    /* kebab 0104: renames one app's Library/SplashBoard folder */
		kebab_snap_move();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_SNAP_MOVE) {    /* kebab 0104: renames one app's Library/SplashBoard folder */
		kebab_snap_move();
		kebab_usb_log_flush();
	} else if (command == UD_SNAP_GET) {     /* kebab 0105: read-only */
		kebab_snap_get();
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
        if 'kebab 0105' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0104' not in text:
            raise SystemExit(f'{name}: 0104 is not in this tree')
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        if name.endswith('kebab_log_pull.c') and not text.endswith('/* ---- end of kebab 0105 ---- */\n'):
            raise SystemExit(f'{name}: kebab_log_get() is not the last function')
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
