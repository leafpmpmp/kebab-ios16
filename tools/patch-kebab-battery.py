#!/usr/bin/env python3
"""The battery's level and charging state for iOS (kebab 0022, on top of 0021).

Adds bsd/dev/kebab_battery.c (tools/kebab_battery.c: the bq27541 fuel gauge over I2C by hand on
GPIO48/49, the PM8150B charger's status over SPMI, reads only) and iokit/Kernel/KebabBattery.cpp
(tools/KebabBattery.cpp: the OnePlus 8 HackiOS port's HKBattery.cpp IOPMPowerSource, renamed).
Switched by /chosen/hios-battery = 1, started from bsdinit_task()'s kebab 0015 hook after the CPU
governor; console command BATT? (86).

usage: patch-kebab-battery.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

INIT_EDITS = [
    ("""	{
		extern void kebab_cpufreq_boot(void);   /* kebab 0021: CPU clocks, if /chosen/hios-cpufreq asks */
		kebab_cpufreq_boot();
	}
""", """	{
		extern void kebab_cpufreq_boot(void);   /* kebab 0021: CPU clocks, if /chosen/hios-cpufreq asks */
		kebab_cpufreq_boot();
	}
	{
		extern void kebab_battery_boot(void);   /* kebab 0022: the battery for iOS, if /chosen/hios-battery asks */
		kebab_battery_boot();
	}
"""),
]
USB_EDITS = [
    ('#define UD_CPUFREQ_REPORT 85u   /* kebab 0021 */\n',
     '#define UD_CPUFREQ_REPORT 85u   /* kebab 0021 */\n#define UD_BATTERY_REPORT 86u   /* kebab 0022 */\n'),
    ('extern void kebab_cpufreq_report(void);   /* kebab 0021 */\n',
     'extern void kebab_cpufreq_report(void);   /* kebab 0021 */\nextern void kebab_battery_report(void);   /* kebab 0022 */\n'),
    ("""		if (ud_command_seen(buf, received, "CPU?\\n", sizeof("CPU?\\n") - 1)) {
			return UD_CPUFREQ_REPORT;     /* kebab 0021 */
		}
""", """		if (ud_command_seen(buf, received, "CPU?\\n", sizeof("CPU?\\n") - 1)) {
			return UD_CPUFREQ_REPORT;     /* kebab 0021 */
		}
		if (ud_command_seen(buf, received, "BATT?\\n", sizeof("BATT?\\n") - 1)) {
			return UD_BATTERY_REPORT;     /* kebab 0022 */
		}
"""),
    ("""	} else if (command == UD_CPUFREQ_REPORT) {      /* kebab 0021 */
		kebab_cpufreq_report();
""", """	} else if (command == UD_CPUFREQ_REPORT) {      /* kebab 0021 */
		kebab_cpufreq_report();
	} else if (command == UD_BATTERY_REPORT) {      /* kebab 0022 */
		kebab_battery_report();
"""),
]
BSD_FILES_OLD = 'bsd/dev/kebab_appos_media.c\t\t\tstandard\n'
BSD_FILES_NEW = BSD_FILES_OLD + 'bsd/dev/kebab_battery.c\t\t\tstandard\n'
IOKIT_FILES_OLD = 'iokit/Kernel/MiniIONetworkStack.cpp\t\t\toptional iokitcpp\n'
IOKIT_FILES_NEW = IOKIT_FILES_OLD + 'iokit/Kernel/KebabBattery.cpp\t\t\toptional iokitcpp\n'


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
    if (tree / 'bsd/dev/kebab_battery.c').exists():
        raise SystemExit('already patched')
    patch(tree / 'bsd/kern/bsd_init.c', INIT_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'bsd/conf/files', [(BSD_FILES_OLD, BSD_FILES_NEW)])
    patch(tree / 'iokit/conf/files', [(IOKIT_FILES_OLD, IOKIT_FILES_NEW)])
    (tree / 'bsd/dev/kebab_battery.c').write_text((tools / 'kebab_battery.c').read_text())
    print('added', tree / 'bsd/dev/kebab_battery.c')
    (tree / 'iokit/Kernel/KebabBattery.cpp').write_text((tools / 'KebabBattery.cpp').read_text())
    print('added', tree / 'iokit/Kernel/KebabBattery.cpp')


if __name__ == '__main__':
    main()
