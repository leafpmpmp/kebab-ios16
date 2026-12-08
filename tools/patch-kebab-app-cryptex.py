#!/usr/bin/env python3
"""Stage iOS 16's App cryptex on Preboot in the fork's Preboot maintenance mode (kebab 0019, on top of 0018).

Adds bsd/dev/kebab_app_cryptex.c (tools/kebab_app_cryptex.c). In bsd/kern/kebab_apfs_probe.c,
mode 6 (kebab_apfs_probe=6 kebab_cryptex_dirs=1 ufsrw=1: Preboot mounted read-write, used once on
2026-12-06 for the cryptex mount directories) now also calls kebab_app_cryptex_stage() after
kebab_cryptex_prepare_directories(). It does nothing unless the ADT carries /chosen/hios-app-cryptex.
When it staged, the boot ends after the probe's existing durable flush with a deliberate panic, as
the fork's other maintenance modes (7, 8, 10, ...) do: no userland runs. Normal boots (mode 17) are
untouched.

usage: patch-kebab-app-cryptex.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

PROBE_EDITS = [
    ('extern int kebab_ufs_sync(void);\n',
     'extern int kebab_ufs_sync(void);\n'
     'extern int kebab_app_cryptex_stage(mount_t);   /* kebab 0019 */\n'
     'extern bool kebab_app_cryptex_staged;\n'),
    (' if (!error && mode == 6) error = kebab_cryptex_prepare_directories(mounted);\n',
     ' if (!error && mode == 6) error = kebab_cryptex_prepare_directories(mounted);\n'
     ' if (!error && mode == 6) error = kebab_app_cryptex_stage(mounted);   /* kebab 0019: only with /chosen/hios-app-cryptex */\n'),
    (' if (!error && !write_file) error = kebab_cryptex_mount_prepare(p, scratch);\n',
     ' if (!error && mode == 6 && kebab_app_cryptex_staged) panic("KEBAB APP CRYPTEX: staged on Preboot, durable; no userland started (kebab 0019)");\n'
     ' if (!error && !write_file) error = kebab_cryptex_mount_prepare(p, scratch);\n'),
]
FILES_OLD = 'bsd/dev/kebab_task_report.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'bsd/dev/kebab_app_cryptex.c\t\t\tstandard\n'


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    if (tree / 'bsd/dev/kebab_app_cryptex.c').exists():
        raise SystemExit('already patched')
    patch(tree / 'bsd/kern/kebab_apfs_probe.c', PROBE_EDITS)
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'bsd/dev/kebab_app_cryptex.c').write_text((tools / 'kebab_app_cryptex.c').read_text())
    print('added', tree / 'bsd/dev/kebab_app_cryptex.c')


if __name__ == '__main__':
    main()
