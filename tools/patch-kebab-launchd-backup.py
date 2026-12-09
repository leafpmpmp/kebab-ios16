#!/usr/bin/env python3
"""launchd's disabled list can be changed more than once (kebab 0047, on top of 0046).

0010's one-shot (bsd/kern/kebab_bootdiag.c, kebab_launchd_disabled_once) backs up the list it replaces
to one fixed name, disabled.plist.hios-before-launchd-20H392, created exclusively. Run 7 made that
backup (Apple's own list, 459 bytes) when it disabled CommCenter, so any later change was refused with
EEXIST before writing anything (run 68: `result=17 action=refused`, adding com.apple.bluetoothd).

Now the fixed name is still tried first, and if it exists the backup goes to
disabled.plist.hios-before-<the first 8 hex digits of the replaced list's SHA-256>, also created
exclusively. Every earlier state is kept, each under its own name, and the kernel prints the backup's
name. Everything else is as before: the list is replaced only if it matches the blob's old size and
SHA-256 exactly, and the result is read back.

usage: patch-kebab-launchd-backup.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = [
    ('''            error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_BACKUP, O_CREAT | O_EXCL, 0600, current, current_size);
            if (!error) error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_PATH, O_TRUNC, 0, payload, head[3]);
''', '''            /* kebab 0047: the fixed name holds the first backup; later ones are named by the old list's hash */
            static char backup[sizeof(KEBAB_LAUNCHD_DISABLED_BACKUP) + 8];   /* the longer of the two names, and more */
            strlcpy(backup, KEBAB_LAUNCHD_DISABLED_BACKUP, sizeof(backup));
            error = kebab_launchd_write(backup, O_CREAT | O_EXCL, 0600, current, current_size);
            if (error == EEXIST) {
                snprintf(backup, sizeof(backup), "%s.hios-before-%02x%02x%02x%02x", KEBAB_LAUNCHD_DISABLED_PATH,
                    old_hash[0], old_hash[1], old_hash[2], old_hash[3]);
                error = kebab_launchd_write(backup, O_CREAT | O_EXCL, 0600, current, current_size);
            }
            printf("KEBAB LAUNCHD DISABLED: backup %s: result=%d\\n", backup, error);
            if (!error) error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_PATH, O_TRUNC, 0, payload, head[3]);
'''),
]


def main():
    path = Path(sys.argv[1]) / 'bsd/kern/kebab_bootdiag.c'
    text = path.read_text()
    if 'kebab 0047' in text:
        raise SystemExit('already patched')
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
