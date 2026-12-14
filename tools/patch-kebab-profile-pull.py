#!/usr/bin/env python3
"""The plug-in's CPU sampler's file over the console (kebab 0099, for hj-0019).

hj-0019's diagnostic plug-in samples backboardd's render thread into cpu-profile.log in the plug-in's cache
folder, and names that folder in its telemetry (rows PF and PD0..PD3, after row 47). Two changes:
  - iokit/Kernel/arm/KebabGpuAccelOpens.h: the telemetry table holds 64 rows (48 before; the plug-in had filled
    them since run 156). A marker for row 64 or more is still a stray.
  - bsd/dev/kebab_log_pull.c: LOGGET also sends a file whose path is under /private/var/ and ends in
    /m2v/cpu-profile.log or /m2v-houji-backboardd/cpu-profile.log (the plug-in's cache folders). The path rules
    before it stand: plain characters, no ".." or "//", under 160 characters; the last component is not followed;
    it must be a regular file; LOGGET is still refused until a network has been joined, and what it sends is
    still overwritten where the network's name, its passphrase or the phone's addresses appear. LOGLS is unchanged.

usage: patch-kebab-profile-pull.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = {
    'iokit/Kernel/arm/KebabGpuAccelOpens.h': [
        ('    KGA_TABLE_ROWS = 48,\n',
         '    KGA_TABLE_ROWS = 64,                /* kebab 0099: 48 before; hj-0019\'s sampler rows follow row 47 */\n'),
    ],
    'bsd/dev/kebab_log_pull.c': [
        (''' * chunk by chunk is not sent past that point.
 */
''', ''' * chunk by chunk is not sent past that point.
 *
 * kebab 0099: LOGGET also sends hj-0019's CPU sampler file, cpu-profile.log, from the plug-in's cache folder:
 * a path under /private/var/ ending in /m2v/cpu-profile.log or /m2v-houji-backboardd/cpu-profile.log, as the
 * plug-in's PD telemetry rows name it. It is sent as it is, overwritten as any other file.
 */
'''),
        ('''static const char *const roots[] = { "/private/var/db/diagnostics/", "/private/var/db/uuidtext/" };
''', '''static const char *const roots[] = { "/private/var/db/diagnostics/", "/private/var/db/uuidtext/" };

/* kebab 0099: hj-0019's CPU sampler file, in backboardd's plug-in cache folder */
static const char profile_under[] = "/private/var/";
static const char *const profile_ends[] = { "/m2v/cpu-profile.log", "/m2v-houji-backboardd/cpu-profile.log" };

static bool
profile_path(const char *path, size_t length)
{
	const size_t under = sizeof(profile_under) - 1;

	if (length <= under || memcmp(path, profile_under, under) != 0) {
		return false;
	}
	for (unsigned e = 0; e < sizeof(profile_ends) / sizeof(profile_ends[0]); e++) {
		size_t n = strlen(profile_ends[e]);

		/* the end's first '/' may be the last of /private/var/ */
		if (length >= under - 1 + n && memcmp(path + length - n, profile_ends[e], n) == 0) {
			return true;
		}
	}
	return false;
}
'''),
        ('''	if (!under) {
		asked_wrong = "the path is not under /private/var/db/diagnostics/ or /private/var/db/uuidtext/";
		return;
	}
''', '''	if (!under && !profile_path(path, path_length)) {
		asked_wrong = "the path is not under /private/var/db/diagnostics/ or /private/var/db/uuidtext/, nor a "
		    "cpu-profile.log in an m2v folder under /private/var/";
		return;
	}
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
        if 'kebab 0099' in text:
            raise SystemExit(f'{name}: already patched')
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
