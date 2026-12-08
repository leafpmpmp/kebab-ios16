#!/usr/bin/env python3
"""A read-only DDR report (kebab 0034, on top of 0033).

Adds osfmk/kern/kebab_ddr.c (tools/kebab_ddr.c) and console command DDR? (97). It prints the AOP's
DDR frequency statistics (read twice, 1 s apart) and a memory bandwidth test on CPU 0 (A55) and
CPU 7 (A77). No RPMh vote, QMP message or register write.

usage: patch-kebab-ddr-report.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

USB_EDITS = [
    ('#define UD_SCHED_OFF 96u   /* kebab 0033 */\n',
     '#define UD_SCHED_OFF 96u   /* kebab 0033 */\n#define UD_DDR_REPORT 97u   /* kebab 0034 */\n'),
    ('extern void kebab_sched_set(uint32_t);   /* kebab 0033 */\n',
     'extern void kebab_sched_set(uint32_t);   /* kebab 0033 */\nextern void kebab_ddr_report(void);   /* kebab 0034 */\n'),
    ("""		if (ud_command_seen(buf, received, "SCHEDOFF\\n", sizeof("SCHEDOFF\\n") - 1)) {
			return UD_SCHED_OFF;          /* kebab 0033 */
		}
""", """		if (ud_command_seen(buf, received, "SCHEDOFF\\n", sizeof("SCHEDOFF\\n") - 1)) {
			return UD_SCHED_OFF;          /* kebab 0033 */
		}
		if (ud_command_seen(buf, received, "DDR?\\n", sizeof("DDR?\\n") - 1)) {
			return UD_DDR_REPORT;         /* kebab 0034 */
		}
"""),
    ("""	} else if (command == UD_SCHED_OFF) {      /* kebab 0033 */
		kebab_sched_set(0);
""", """	} else if (command == UD_SCHED_OFF) {      /* kebab 0033 */
		kebab_sched_set(0);
	} else if (command == UD_DDR_REPORT) {      /* kebab 0034 */
		kebab_ddr_report();
"""),
]
FILES_OLD = 'osfmk/kern/kebab_cpufreq.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'osfmk/kern/kebab_ddr.c\t\t\tstandard\n'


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
    if (tree / 'osfmk/kern/kebab_ddr.c').exists():
        raise SystemExit('already patched')
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'osfmk/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'osfmk/kern').mkdir(parents=True, exist_ok=True)
    (tree / 'osfmk/kern/kebab_ddr.c').write_text((tools / 'kebab_ddr.c').read_text())
    print('added', tree / 'osfmk/kern/kebab_ddr.c')


if __name__ == '__main__':
    main()
