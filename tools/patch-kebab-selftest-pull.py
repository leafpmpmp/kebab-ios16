#!/usr/bin/env python3
"""The plug-in's self-test output over the console (kebab 0102, on 0101).

houji hj-0025's diagnostic build draws Quartz Core's pipelines once in backboardd and writes their colour targets to
selftest.bin in the plug-in's cache folder, beside the pipeline journal 0101 lets LOGGET take. One change:
  - bsd/dev/kebab_log_pull.c: LOGGET also sends a file whose path is under /private/var/ and ends in
    /m2v/selftest.bin or /m2v-houji-backboardd/selftest.bin. It is 0101's rule with a third name; the path rules
    before it stand: plain characters, no ".." or "//", under 160 characters; the last component is not followed; it
    must be a regular file; LOGGET is still refused until a network has been joined, and what it sends is still
    overwritten where the network's name, its passphrase or the phone's addresses appear. LOGLS is unchanged.

usage: patch-kebab-selftest-pull.py XNU_TREE   (a tree with 0101)
"""
import sys
from pathlib import Path

EDITS = {
    'bsd/dev/kebab_log_pull.c': [
        (''' * kebab 0101: and the plug-in's pipeline journal, pipelines.log, from the same folders: a path under
 * /private/var/ ending in /m2v/pipelines.log or /m2v-houji-backboardd/pipelines.log.
 */
''', ''' * kebab 0101: and the plug-in's pipeline journal, pipelines.log, from the same folders: a path under
 * /private/var/ ending in /m2v/pipelines.log or /m2v-houji-backboardd/pipelines.log.
 *
 * kebab 0102: and hj-0025's self-test output, selftest.bin, from the same folders: a path under /private/var/
 * ending in /m2v/selftest.bin or /m2v-houji-backboardd/selftest.bin.
 */
'''),
        ('''    "/m2v/pipelines.log", "/m2v-houji-backboardd/pipelines.log" };
''', '''    "/m2v/pipelines.log", "/m2v-houji-backboardd/pipelines.log",
    /* kebab 0102: hj-0025's self-test output */
    "/m2v/selftest.bin", "/m2v-houji-backboardd/selftest.bin" };
'''),
        ('''		    "cpu-profile.log or pipelines.log in an m2v folder under /private/var/";
''', '''		    "cpu-profile.log, pipelines.log or selftest.bin in an m2v folder under /private/var/";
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
        if 'kebab 0102' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0101' not in text:
            raise SystemExit(f'{name}: 0101 is not in this tree')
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
