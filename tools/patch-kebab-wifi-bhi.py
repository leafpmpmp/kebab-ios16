#!/usr/bin/env python3
"""Wi-Fi milestone 2: the QCA6390's firmware boot (kebab 0013, on top of 0012).

Adds bsd/dev/kebab_wifi_bhi.c (sw_reset, ASPM off, MSI through the SMMU to the GIC's SETSPI,
BHI of the first 512 KiB of amss.bin; then MHI contexts and event rings, M0, BHIe of the whole
amss.bin and the mission EE; the image from /chosen/hios-wifi-amss; per work/wifi-research/bhi-spec.md)
and console commands WIFIBHI (to the SBL only), WIFIFW (to mission mode), WIFIQRTR (after WIFIFW:
IPCR channels 20/21, QRTR HELLO, the firmware's services) and WIFIQMI (after WIFIQRTR: the WLFW
exchange to FW_INIT_DONE, with /chosen/hios-wifi-bdf and hios-wifi-m3). Also:
  kebab_wifi_pcie.c  kebab_wifi_pcie_is_up() and 32-bit config-space accessors (only while the link is up)

usage: patch-kebab-wifi-bhi.py XNU_TREE NEW_FILE_SOURCE
"""
import sys
from pathlib import Path

PCIE_ANCHOR = "/* ---- console commands ------------------------------------------------------------------------------ */\n"
PCIE_ADD = """/* ---- for the driver (kebab 0013) ------------------------------------------------------------------- */

bool kebab_wifi_pcie_is_up(void);
bool
kebab_wifi_pcie_is_up(void)
{
	return pcie.up;
}

/* The device's configuration space, 32 bits at a time; all ones while the link is down. */
uint32_t kebab_wifi_pcie_cfg_read(uint32_t offset);
uint32_t
kebab_wifi_pcie_cfg_read(uint32_t offset)
{
	if (!pcie.up || offset > 0xffc || (offset & 3) != 0) {
		return 0xffffffffu;
	}
	return rd(pcie.conf + offset);
}

void kebab_wifi_pcie_cfg_write(uint32_t offset, uint32_t value);
void
kebab_wifi_pcie_cfg_write(uint32_t offset, uint32_t value)
{
	if (!pcie.up || offset > 0xffc || (offset & 3) != 0) {
		return;
	}
	wr(pcie.conf + offset, value);
}

"""

SMMU_OLD = """	for (rs.context = 0; rs.context < rs.contexts && used[rs.context]; rs.context++) {
	}
"""
SMMU_NEW = """	/* kebab 0013: from context 7 up (the OnePlus 8 port never reads 4 and took 7 on this SoC) */
	for (rs.context = 7; rs.context < rs.contexts && used[rs.context]; rs.context++) {
	}
"""

USB_DEFINE_OLD = "#define UD_WIFI_SMMU_TRIAL 77u\n"
USB_DEFINE_NEW = USB_DEFINE_OLD + "#define UD_WIFI_BHI 78u   /* kebab 0013 */\n#define UD_WIFI_FW 79u\n#define UD_WIFI_QRTR 80u\n#define UD_WIFI_QMI 81u\n"
USB_EXTERN_OLD = "extern void kebab_wifi_smmu_trial(void);\n"
USB_EXTERN_NEW = USB_EXTERN_OLD + ("extern void kebab_wifi_bhi_run(void);   /* kebab 0013 */\n"
                                   "extern void kebab_wifi_fw_run(void);\n"
                                   "extern void kebab_wifi_qrtr_run(void);\n"
                                   "extern void kebab_wifi_qmi_run(void);\n")
USB_DECODE_OLD = """		if (ud_command_seen(buf, received, "WIFISMMUT\\n", sizeof("WIFISMMUT\\n") - 1)) {
			return UD_WIFI_SMMU_TRIAL;
		}
"""
USB_DECODE_NEW = USB_DECODE_OLD + """		if (ud_command_seen(buf, received, "WIFIBHI\\n", sizeof("WIFIBHI\\n") - 1)) {
			return UD_WIFI_BHI;     /* kebab 0013 */
		}
		if (ud_command_seen(buf, received, "WIFIFW\\n", sizeof("WIFIFW\\n") - 1)) {
			return UD_WIFI_FW;
		}
		if (ud_command_seen(buf, received, "WIFIQRTR\\n", sizeof("WIFIQRTR\\n") - 1)) {
			return UD_WIFI_QRTR;
		}
		if (ud_command_seen(buf, received, "WIFIQMI\\n", sizeof("WIFIQMI\\n") - 1)) {
			return UD_WIFI_QMI;
		}
"""
USB_DISPATCH_OLD = """	} else if (command == UD_WIFI_SMMU_TRIAL) {
		kebab_wifi_smmu_trial();
"""
USB_DISPATCH_NEW = USB_DISPATCH_OLD + """	} else if (command == UD_WIFI_BHI) {      /* kebab 0013 */
		kebab_wifi_bhi_run();
	} else if (command == UD_WIFI_FW) {
		kebab_wifi_fw_run();
	} else if (command == UD_WIFI_QRTR) {
		kebab_wifi_qrtr_run();
	} else if (command == UD_WIFI_QMI) {
		kebab_wifi_qmi_run();
"""
FILES_OLD = "bsd/dev/kebab_wifi_smmu.c			standard\n"
FILES_NEW = FILES_OLD + "bsd/dev/kebab_wifi_bhi.c			standard\n"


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
    if (dev / 'kebab_wifi_bhi.c').exists():
        raise SystemExit('already patched')
    patch(dev / 'kebab_wifi_pcie.c', [(PCIE_ANCHOR, PCIE_ADD + PCIE_ANCHOR)])
    patch(dev / 'kebab_usb.c', [(USB_DEFINE_OLD, USB_DEFINE_NEW), (USB_EXTERN_OLD, USB_EXTERN_NEW),
                                (USB_DECODE_OLD, USB_DECODE_NEW), (USB_DISPATCH_OLD, USB_DISPATCH_NEW)])
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (dev / 'kebab_wifi_bhi.c').write_text(source.read_text())
    print('added', dev / 'kebab_wifi_bhi.c')


if __name__ == '__main__':
    main()
