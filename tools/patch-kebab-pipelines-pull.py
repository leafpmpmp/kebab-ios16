#!/usr/bin/env python3
"""The plug-in's pipeline journal over the console (kebab 0101, on 0099).

houji's frontend appends a line for every specialised function (S) and every render pipeline (R: formats,
write mask, blend state, both functions and their constants) to pipelines.log in the plug-in's cache folder,
the folder where 0099 already lets LOGGET take hj-0019's cpu-profile.log. One change:
  - bsd/dev/kebab_log_pull.c: LOGGET also sends a file whose path is under /private/var/ and ends in
    /m2v/pipelines.log or /m2v-houji-backboardd/pipelines.log. It is 0099's rule with a second name; the path
    rules before it stand: plain characters, no ".." or "//", under 160 characters; the last component is not
    followed; it must be a regular file; LOGGET is still refused until a network has been joined, and what it
    sends is still overwritten where the network's name, its passphrase or the phone's addresses appear. LOGLS
    is unchanged.

usage: patch-kebab-pipelines-pull.py XNU_TREE   (a tree with 0099)
"""
import sys
from pathlib import Path

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        (''' * plug-in's PD telemetry rows name it. It is sent as it is, overwritten as any other file.
 */
''', ''' * plug-in's PD telemetry rows name it. It is sent as it is, overwritten as any other file.
 *
 * kebab 0101: and the plug-in's pipeline journal, pipelines.log, from the same folders: a path under
 * /private/var/ ending in /m2v/pipelines.log or /m2v-houji-backboardd/pipelines.log.
 */
'''),
        ('''static const char *const profile_ends[] = { "/m2v/cpu-profile.log", "/m2v-houji-backboardd/cpu-profile.log" };
''', '''static const char *const profile_ends[] = { "/m2v/cpu-profile.log", "/m2v-houji-backboardd/cpu-profile.log",
    /* kebab 0101: the plug-in's pipeline journal */
    "/m2v/pipelines.log", "/m2v-houji-backboardd/pipelines.log" };
'''),
        ('''		    "cpu-profile.log in an m2v folder under /private/var/";
''', '''		    "cpu-profile.log or pipelines.log in an m2v folder under /private/var/";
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
        if 'kebab 0101' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0099' not in text:
            raise SystemExit(f'{name}: 0099 is not in this tree')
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
