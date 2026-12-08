#!/usr/bin/env python3
"""Console command WEBKIT?: thread snapshots of Safari's processes (kebab 0018, on top of 0017).

Adds bsd/dev/kebab_task_report.c (tools/kebab_task_report.c) and exports the existing snapshot of
osfmk/kern/kebab_bootdiag.c (kebab_task_threads_report, used by UI?/BBOARD?/PID1?) as
kebab_named_task_report(task, label). Console: UD_WEBKIT_REPORT 84, "WEBKIT?".

usage: patch-kebab-task-report.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

OSFMK_OLD = 'void kebab_migrator_task_report(task_t task) { kebab_task_threads_report(task, "MIG", true, 16); }\n'
OSFMK_NEW = OSFMK_OLD + ('void kebab_named_task_report(task_t task, const char *label);   /* kebab 0018 */\n'
                         'void kebab_named_task_report(task_t task, const char *label) { kebab_task_threads_report(task, label, true, 16); }\n')
USB_EDITS = [
    ('#define UD_WIFI_NET 83u   /* kebab 0015 */\n',
     '#define UD_WIFI_NET 83u   /* kebab 0015 */\n#define UD_WEBKIT_REPORT 84u   /* kebab 0018 */\n'),
    ('extern void kebab_wifi_net_report(void);   /* kebab 0015 */\n',
     'extern void kebab_wifi_net_report(void);   /* kebab 0015 */\nextern void kebab_webkit_report(void);   /* kebab 0018 */\n'),
    ("""		if (ud_command_seen(buf, received, "WIFINET\\n", sizeof("WIFINET\\n") - 1)) {
			return UD_WIFI_NET;     /* kebab 0015 */
		}
""", """		if (ud_command_seen(buf, received, "WIFINET\\n", sizeof("WIFINET\\n") - 1)) {
			return UD_WIFI_NET;     /* kebab 0015 */
		}
		if (ud_command_seen(buf, received, "WEBKIT?\\n", sizeof("WEBKIT?\\n") - 1)) {
			return UD_WEBKIT_REPORT;     /* kebab 0018 */
		}
"""),
    ("""	} else if (command == UD_WIFI_NET) {      /* kebab 0015 */
		kebab_wifi_net_report();
""", """	} else if (command == UD_WIFI_NET) {      /* kebab 0015 */
		kebab_wifi_net_report();
	} else if (command == UD_WEBKIT_REPORT) {      /* kebab 0018 */
		kebab_webkit_report();
"""),
]
FILES_OLD = 'bsd/dev/kebab_wifi_net.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'bsd/dev/kebab_task_report.c\t\t\tstandard\n'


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
    if (tree / 'bsd/dev/kebab_task_report.c').exists():
        raise SystemExit('already patched')
    patch(tree / 'osfmk/kern/kebab_bootdiag.c', [(OSFMK_OLD, OSFMK_NEW)])
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'bsd/dev/kebab_task_report.c').write_text((tools / 'kebab_task_report.c').read_text())
    print('added', tree / 'bsd/dev/kebab_task_report.c')


if __name__ == '__main__':
    main()
