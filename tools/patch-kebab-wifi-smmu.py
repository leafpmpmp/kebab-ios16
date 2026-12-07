#!/usr/bin/env python3
"""Wi-Fi milestone 2a: the QCA6390's SMMU context (kebab 0012, on top of 0011).

Adds bsd/dev/kebab_wifi_smmu.c (survey, context with our own 4K page tables for stream 0x1c01,
put back and verified; adapted from instantnoodle-xnu hk_wifi.c radio_space_*) and console
commands WIFISMMU? (read-only survey) and WIFISMMUT (trial: on with empty tables, verify, take back).
For the driver: kebab_wifi_smmu_on/map/map_aligned/faults/off.

usage: patch-kebab-wifi-smmu.py XNU_TREE NEW_FILE_SOURCE
"""
import sys
from pathlib import Path

USB_DEFINE_OLD = "#define UD_WIFI_PCIE_DOWN 75u\n"
USB_DEFINE_NEW = USB_DEFINE_OLD + "#define UD_WIFI_SMMU_REPORT 76u   /* kebab 0012 */\n#define UD_WIFI_SMMU_TRIAL 77u\n"
USB_EXTERN_OLD = "extern void kebab_wifi_pcie_down(void);\n"
USB_EXTERN_NEW = USB_EXTERN_OLD + ("extern void kebab_wifi_smmu_report(void);   /* kebab 0012 */\n"
                                   "extern void kebab_wifi_smmu_trial(void);\n")
USB_DECODE_OLD = """		if (ud_command_seen(buf, received, "WIFIDOWN\\n", sizeof("WIFIDOWN\\n") - 1)) {
			return UD_WIFI_PCIE_DOWN;
		}
"""
USB_DECODE_NEW = USB_DECODE_OLD + """		if (ud_command_seen(buf, received, "WIFISMMU?\\n", sizeof("WIFISMMU?\\n") - 1)) {
			return UD_WIFI_SMMU_REPORT;     /* kebab 0012 */
		}
		if (ud_command_seen(buf, received, "WIFISMMUT\\n", sizeof("WIFISMMUT\\n") - 1)) {
			return UD_WIFI_SMMU_TRIAL;
		}
"""
USB_DISPATCH_OLD = """	} else if (command == UD_WIFI_PCIE_DOWN) {
		kebab_wifi_pcie_down();
"""
USB_DISPATCH_NEW = USB_DISPATCH_OLD + """	} else if (command == UD_WIFI_SMMU_REPORT) {      /* kebab 0012 */
		kebab_wifi_smmu_report();
	} else if (command == UD_WIFI_SMMU_TRIAL) {
		kebab_wifi_smmu_trial();
"""
FILES_OLD = "bsd/dev/kebab_wifi_pcie.c			standard\n"
FILES_NEW = FILES_OLD + "bsd/dev/kebab_wifi_smmu.c			standard\n"


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree, source = Path(sys.argv[1]), Path(sys.argv[2])
    dev = tree / 'bsd/dev'
    if (dev / 'kebab_wifi_smmu.c').exists():
        raise SystemExit('already patched')
    patch(dev / 'kebab_usb.c', [(USB_DEFINE_OLD, USB_DEFINE_NEW), (USB_EXTERN_OLD, USB_EXTERN_NEW),
                                (USB_DECODE_OLD, USB_DECODE_NEW), (USB_DISPATCH_OLD, USB_DISPATCH_NEW)])
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (dev / 'kebab_wifi_smmu.c').write_text(source.read_text())
    print('added', dev / 'kebab_wifi_smmu.c')


if __name__ == '__main__':
    main()
