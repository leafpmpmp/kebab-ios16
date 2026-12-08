#!/usr/bin/env python3
"""CPU clocks and a thermal guard for the SM8250 (kebab 0021, on top of 0020).

Adds osfmk/kern/kebab_cpufreq.c (tools/kebab_cpufreq.c): an EPSS governor (Linux qcom-cpufreq-hw's
register use) and a TSENS thermal guard, switched by /chosen/hios-cpufreq (1 governor, 2 test: all at
the top within the guard; absent: nothing changes). bsdinit_task()'s kebab 0015 hook starts it before
Wi-Fi; console command CPU? (85) reports it.

usage: patch-kebab-cpufreq.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

INIT_EDITS = [
    ("""	{
		extern void kebab_wifi_boot(void);
		kebab_wifi_boot();
	}
""", """	{
		extern void kebab_cpufreq_boot(void);   /* kebab 0021: CPU clocks, if /chosen/hios-cpufreq asks */
		kebab_cpufreq_boot();
	}
	{
		extern void kebab_wifi_boot(void);
		kebab_wifi_boot();
	}
"""),
]
USB_EDITS = [
    ('#define UD_WEBKIT_REPORT 84u   /* kebab 0018 */\n',
     '#define UD_WEBKIT_REPORT 84u   /* kebab 0018 */\n#define UD_CPUFREQ_REPORT 85u   /* kebab 0021 */\n'),
    ('extern void kebab_webkit_report(void);   /* kebab 0018 */\n',
     'extern void kebab_webkit_report(void);   /* kebab 0018 */\nextern void kebab_cpufreq_report(void);   /* kebab 0021 */\n'),
    ("""		if (ud_command_seen(buf, received, "WEBKIT?\\n", sizeof("WEBKIT?\\n") - 1)) {
			return UD_WEBKIT_REPORT;     /* kebab 0018 */
		}
""", """		if (ud_command_seen(buf, received, "WEBKIT?\\n", sizeof("WEBKIT?\\n") - 1)) {
			return UD_WEBKIT_REPORT;     /* kebab 0018 */
		}
		if (ud_command_seen(buf, received, "CPU?\\n", sizeof("CPU?\\n") - 1)) {
			return UD_CPUFREQ_REPORT;     /* kebab 0021 */
		}
"""),
    ("""	} else if (command == UD_WEBKIT_REPORT) {      /* kebab 0018 */
		kebab_webkit_report();
""", """	} else if (command == UD_WEBKIT_REPORT) {      /* kebab 0018 */
		kebab_webkit_report();
	} else if (command == UD_CPUFREQ_REPORT) {      /* kebab 0021 */
		kebab_cpufreq_report();
"""),
]
FILES_OLD = 'osfmk/kern/kebab_bootdiag.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'osfmk/kern/kebab_cpufreq.c\t\t\tstandard\n'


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
    if (tree / 'osfmk/kern/kebab_cpufreq.c').exists():
        raise SystemExit('already patched')
    patch(tree / 'bsd/kern/bsd_init.c', INIT_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'osfmk/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'osfmk/kern/kebab_cpufreq.c').write_text((tools / 'kebab_cpufreq.c').read_text())
    print('added', tree / 'osfmk/kern/kebab_cpufreq.c')


if __name__ == '__main__':
    main()
