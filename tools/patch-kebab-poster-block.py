#!/usr/bin/env python3
"""The Astronomy poster isn't started: it draws only with Metal (kebab 0045, on top of 0044).

/System/Library/CoreServices/AegirProxyApp.app/PlugIns/AegirPoster.appex/AegirPoster is iOS's
Astronomy wallpaper (NanoUniverse). PosterBoard's gallery refresh, which starts by itself about five
minutes after boot, asks every poster extension for snapshots of its descriptors. Astronomy renders
them with Metal (ClockKitUI's CLKUIMetalQuadView, NanoUniverse's NUNIAegirRenderer). With no GPU every
Metal call returns nil, and -[NUNIAegirRenderer getOrCreateUniformBufferforFrameBufferIndex:] throws
inserting a nil buffer into an NSMutableArray. Its snapshots are never cached, so PosterBoard started
it again about every 5 s for as long as the phone was on (60 crashes in 5 minutes on an untouched
boot, run 65). Its Info.plist requires only arm64, and PosterBoard has no GPU check, so nothing on the
iOS side keeps it out.

bsd/kern/kern_exec.c now refuses to execute that one file (EPERM), after the usual permission
check, matched by its full path. The kernel says so on the first refusal and every 100th.
Undo: build without this patch. Nothing on the phone's storage changes.

usage: patch-kebab-poster-block.py XNU_TREE
"""
import sys
from pathlib import Path

HELPER_ANCHOR = '''
/*
 * exec_activate_image
 *
'''
HELPER = '''
/*
 * kebab 0045: executables this port doesn't start. The Astronomy wallpaper draws only with Metal;
 * with no GPU it throws on a nil Metal buffer, and PosterBoard's gallery refresh starts it again
 * about every 5 s for as long as the phone is on.
 */
static const char *const kebab_refused_paths[] = {
	"/System/Library/CoreServices/AegirProxyApp.app/PlugIns/AegirPoster.appex/AegirPoster",
};
static uint32_t kebab_refused_count;

static bool
kebab_exec_refused(vnode_t vp)
{
	const char *name = vnode_getname(vp);
	bool refused = false;
	char *path;
	int length = MAXPATHLEN;

	if (name == NULL) {
		return false;
	}
	/* (the last part of the name first, so that other programs cost no path lookup) */
	if (strcmp(name, "AegirPoster") != 0) {
		vnode_putname(name);
		return false;
	}
	vnode_putname(name);
	path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
	if (path == NULL) {
		return false;
	}
	if (vn_getpath(vp, path, &length) == 0) {
		for (unsigned i = 0; i < sizeof(kebab_refused_paths) / sizeof(kebab_refused_paths[0]); i++) {
			if (strcmp(path, kebab_refused_paths[i]) == 0) {
				refused = true;
				break;
			}
		}
	}
	if (refused) {
		uint32_t count = os_atomic_inc(&kebab_refused_count, relaxed);

		if (count == 1 || count % 100 == 0) {
			printf("KEBAB EXEC REFUSED: %s (it draws only with Metal, and there is no GPU): %u times\\n", path, count);
		}
	}
	kfree_data(path, MAXPATHLEN);
	return refused;
}
'''

CHECK_OLD = '''	error = exec_check_permissions(imgp);
	if (error) {
		goto bad;
	}
'''
CHECK_NEW = CHECK_OLD + '''	if (kebab_exec_refused(imgp->ip_vp)) {        /* kebab 0045 */
		error = EPERM;
		goto bad;
	}
'''


def main():
    path = Path(sys.argv[1]) / 'bsd/kern/kern_exec.c'
    text = path.read_text()
    if 'kebab 0045' in text:
        raise SystemExit('already patched')
    for old in (HELPER_ANCHOR, CHECK_OLD):
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
    text = text.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR)
    text = text.replace(CHECK_OLD, CHECK_NEW)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
