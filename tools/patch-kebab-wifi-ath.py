#!/usr/bin/env python3
"""Wi-Fi milestone 3: the kernel's side of Linux's ath11k (kebab 0014, on top of 0013).

Adds:
  bsd/dev/kebab_lx.c              the 38 lx_os_* calls the driver's object (tools/kebab-mk-ath11k.sh) asks for,
                                  the interrupt-polling thread, QRTR glue, console command WIFIATH
  bsd/dev/hk_qmi.c, hk_qrtr_core.c, hk_qrtr_mhi.c and bsd/sys/hk_{lx,sta,qmi,qrtr,qrtr_core,qrtr_wire,qrtr_mhi}.h
                                  from the OnePlus 8 HackiOS port (Evsio0n/instantnoodle-xnu 7ae24f5, APSL-2.0),
                                  unchanged but for a provenance line (and hk_qrtr_mhi.c's cellular include, dropped)
Edits:
  kebab_wifi_pcie.c  config space at widths 1, 2 and 4
  kebab_wifi_bhi.c   kebab_wifi_fw_touched(); WIFIBHI/WIFIFW refuse after WIFIATH (both take the chip)
  kebab_usb.c        UD_WIFI_ATH 82, "WIFIATH"
The driver's object itself is linked by the build (XNU_EXTRA_LD_ARCHIVES); without it, kebab_lx.c's weak
lx_start() says so.

usage: patch-kebab-wifi-ath.py XNU_TREE TOOLS_DIR DONOR_BSD_DIR
"""
import sys
from pathlib import Path

DONOR = 'Evsio0n/instantnoodle-xnu 7ae24f5 (APSL-2.0)'
DONOR_HEADERS = ['hk_lx.h', 'hk_sta.h', 'hk_qmi.h', 'hk_qrtr.h', 'hk_qrtr_core.h', 'hk_qrtr_wire.h', 'hk_qrtr_mhi.h']
DONOR_SOURCES = ['hk_qmi.c', 'hk_qrtr_core.c', 'hk_qrtr_mhi.c']

PCIE_ANCHOR = "/* ---- console commands ------------------------------------------------------------------------------ */\n"
PCIE_ADD = """/* ---- for the driver: widths 1, 2 and 4 (kebab 0014) -------------------------------------------------- */

uint32_t kebab_wifi_pcie_cfg_read_width(uint32_t offset, uint32_t width);
uint32_t
kebab_wifi_pcie_cfg_read_width(uint32_t offset, uint32_t width)
{
	if (!pcie.up || offset > 0xfff || (width != 1 && width != 2 && width != 4) || (offset & (width - 1)) != 0) {
		return width == 4 || width == 0 || width > 4 ? 0xffffffffu : (1u << (8 * width)) - 1;
	}
	if (width == 4) {
		return *(volatile uint32_t *)(pcie.conf + offset);
	}
	return width == 2 ? *(volatile uint16_t *)(pcie.conf + offset) : *(volatile uint8_t *)(pcie.conf + offset);
}

void kebab_wifi_pcie_cfg_write_width(uint32_t offset, uint32_t value, uint32_t width);
void
kebab_wifi_pcie_cfg_write_width(uint32_t offset, uint32_t value, uint32_t width)
{
	if (!pcie.up || offset > 0xfff || (width != 1 && width != 2 && width != 4) || (offset & (width - 1)) != 0) {
		return;
	}
	if (width == 4) {
		*(volatile uint32_t *)(pcie.conf + offset) = value;
	} else if (width == 2) {
		*(volatile uint16_t *)(pcie.conf + offset) = (uint16_t)value;
	} else {
		*(volatile uint8_t *)(pcie.conf + offset) = (uint8_t)value;
	}
	__asm__ volatile ("dsb sy" ::: "memory");
}

"""

BHI_RUN_OLD = """void kebab_wifi_bhi_run(void);
void
kebab_wifi_bhi_run(void)
{"""
BHI_RUN_NEW = """/* kebab 0014: whether this boot's chip is taken by these commands (then not by ath11k, kebab_lx.c) */
bool kebab_wifi_fw_touched(void);
bool
kebab_wifi_fw_touched(void)
{
	return fw.done;
}

""" + BHI_RUN_OLD
BHI_GUARD_OLD = """	if (!kebab_wifi_pcie_is_up()) {
		say("the link is not up: run WIFIUP first\\n");
		goto out;
	}
	fw.done = true;"""
BHI_GUARD_NEW = """	if (!kebab_wifi_pcie_is_up()) {
		say("the link is not up: run WIFIUP first\\n");
		goto out;
	}
	if (kebab_lx_started()) {               /* kebab 0014 */
		say("WIFIATH took the chip this boot: reboot for these commands\\n");
		goto out;
	}
	fw.done = true;"""
BHI_EXTERN_OLD = "extern void kebab_wifi_smmu_faults(void);\n"
BHI_EXTERN_NEW = BHI_EXTERN_OLD + "extern bool kebab_lx_started(void);   /* kebab 0014 */\n"

USB_DEFINE_OLD = "#define UD_WIFI_QMI 81u\n"
USB_DEFINE_NEW = USB_DEFINE_OLD + "#define UD_WIFI_ATH 82u   /* kebab 0014 */\n"
USB_EXTERN_OLD = "extern void kebab_wifi_qmi_run(void);\n"
USB_EXTERN_NEW = USB_EXTERN_OLD + "extern void kebab_wifi_ath_run(void);   /* kebab 0014 */\n"
USB_DECODE_OLD = """		if (ud_command_seen(buf, received, "WIFIQMI\\n", sizeof("WIFIQMI\\n") - 1)) {
			return UD_WIFI_QMI;
		}
"""
USB_DECODE_NEW = USB_DECODE_OLD + """		if (ud_command_seen(buf, received, "WIFIATH\\n", sizeof("WIFIATH\\n") - 1)) {
			return UD_WIFI_ATH;     /* kebab 0014 */
		}
"""
USB_DISPATCH_OLD = """	} else if (command == UD_WIFI_QMI) {
		kebab_wifi_qmi_run();
"""
USB_DISPATCH_NEW = USB_DISPATCH_OLD + """	} else if (command == UD_WIFI_ATH) {      /* kebab 0014 */
		kebab_wifi_ath_run();
"""
FILES_OLD = "bsd/dev/kebab_wifi_bhi.c\t\t\tstandard\n"
FILES_NEW = FILES_OLD + "".join(f"bsd/dev/{name}\t\t\tstandard\n" for name in DONOR_SOURCES + ['kebab_lx.c'])


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def provenance(text, note=''):
    return f'/* kebab 0014: from {DONOR}, unchanged{note}. */\n' + text


def main():
    tree, tools, donor = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    dev, sysdir = tree / 'bsd/dev', tree / 'bsd/sys'
    if (dev / 'kebab_lx.c').exists():
        raise SystemExit('already patched')
    patch(dev / 'kebab_wifi_pcie.c', [(PCIE_ANCHOR, PCIE_ADD + PCIE_ANCHOR)])
    patch(dev / 'kebab_wifi_bhi.c', [(BHI_RUN_OLD, BHI_RUN_NEW), (BHI_GUARD_OLD, BHI_GUARD_NEW),
                                     (BHI_EXTERN_OLD, BHI_EXTERN_NEW)])
    patch(dev / 'kebab_usb.c', [(USB_DEFINE_OLD, USB_DEFINE_NEW), (USB_EXTERN_OLD, USB_EXTERN_NEW),
                                (USB_DECODE_OLD, USB_DECODE_NEW), (USB_DISPATCH_OLD, USB_DISPATCH_NEW)])
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    for name in DONOR_HEADERS:
        if (sysdir / name).exists():
            raise SystemExit(f'{sysdir / name} exists already')
        (sysdir / name).write_text(provenance((donor / 'sys' / name).read_text()))
        print('added', sysdir / name)
    for name in DONOR_SOURCES:
        text = (donor / 'dev' / name).read_text()
        note = ''
        if name == 'hk_qrtr_mhi.c':
            include = '#include "hk_qmux_nas.inc"\n'
            if text.count(include) != 1:
                raise SystemExit('hk_qrtr_mhi.c: the cellular include is not where it was')
            text = text.replace(include, '')
            note = ' but for its last line (the port\'s cellular QMUX, not used here)'
        (dev / name).write_text(provenance(text, note))
        print('added', dev / name)
    (dev / 'kebab_lx.c').write_text((tools / 'kebab_lx.c').read_text())
    print('added', dev / 'kebab_lx.c')


if __name__ == '__main__':
    main()
