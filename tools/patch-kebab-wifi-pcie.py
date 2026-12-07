#!/usr/bin/env python3
"""Wi-Fi milestone 1: QCA6390 supplies and the PCIe 0 link (kebab 0011, on top of 0010).

Adds bsd/dev/kebab_wifi_pcie.c (power, WLAN_EN, GCC/GDSC, PARF, PHY, link training,
enumeration; adapted from Evsio0n/instantnoodle-xnu's instantnoodle_wifi.c) and:
  bsd/dev/kebab_rpmh_vrm.[ch]  a Wi-Fi resource table (smpa6, smpa5, smpc8, ldoc5, ldoa9,
                               ldoa5, smpf2, BCM SN12): names, accelerator and data fixed,
                               addresses resolved from the command DB at run time (slave type
                               checked, equal duplicates accepted, never a touch rail's
                               address); the allowed-command check and the one-shot bit map
                               extended to it (bits 4..19); nothing can turn a rail off
  bsd/dev/kebab_rpmh.c         kebab_rpmh_wifi_command(): one command through TCS1 under the
                               kebab_vrm_write gate, the SPMI bus lock and the global one-shot
                               lock, exactly like VRMON; kebab_rpmh_wifi_report() (read-only)
  bsd/dev/kebab_usb.c          console commands WIFIPCI? (read-only), WIFIF2, WIFIUP, WIFIDOWN
  bsd/conf/files               the new file

usage: patch-kebab-wifi-pcie.py XNU_TREE NEW_FILE_SOURCE
"""
import sys
from pathlib import Path

VRM_TABLE_ANCHOR = """static const kebab_rpmh_resource kebab_resources[] = {
	{ "ldoa13", 0x00040c00u, 3008u },
	{ "ldoc1",  0x00042f00u, 1800u },
};
"""
VRM_TABLE_ADD = r"""
/*
 * kebab 0011: the Wi-Fi radio's (QCA6390 on PCIe 0) supplies and the PCIe NoC vote. Name,
 * accelerator and data are fixed here (the 8T's live device tree); only the address comes from
 * the command DB at run time (kebab_rpmh_wifi_resolve), from an entry in the slave of the expected
 * accelerator whose address carries that accelerator type. Allowed: a VREG's ENABLE = 1 or its
 * VOLTAGE = the fixed value, a BCM's fixed vote. Nothing turns anything off. Their used_mask bits
 * start at 4, after the touch rails' four.
 */
#define KEBAB_RPMH_ACCEL_BCM 0x5u
typedef struct {
	const char *name;
	uint32_t    accel;
	uint32_t    data;      /* VREG: millivolts; BCM: the vote word */
} kebab_rpmh_wifi_resource;

static const kebab_rpmh_wifi_resource kebab_wifi_resources[] = {
	{ "smpa6", KEBAB_RPMH_ACCEL_VREG, 950u },      /* QCA6390 aon + dig */
	{ "smpa5", KEBAB_RPMH_ACCEL_VREG, 1900u },     /* rfa1 */
	{ "smpc8", KEBAB_RPMH_ACCEL_VREG, 1350u },     /* rfa2 */
	{ "ldoc5", KEBAB_RPMH_ACCEL_VREG, 1800u },     /* antenna switch */
	{ "ldoa9", KEBAB_RPMH_ACCEL_VREG, 1200u },     /* PCIe 0 PHY (also the UFS PHY's) */
	{ "ldoa5", KEBAB_RPMH_ACCEL_VREG, 880u },      /* PCIe 0 PHY (also the UFS PHY's) */
	{ "smpf2", KEBAB_RPMH_ACCEL_VREG, 950u },      /* optional: the OnePlus 8 port's pm8009 S2 */
	{ "SN12",  KEBAB_RPMH_ACCEL_BCM, (1u << 30) | (1u << 29) | (1u << 14) | 1u }, /* commit, valid, x 1, y 1 */
};
#define KEBAB_WIFI_RESOURCE_COUNT (sizeof(kebab_wifi_resources) / sizeof(kebab_wifi_resources[0]))
static uint32_t kebab_wifi_addr[KEBAB_WIFI_RESOURCE_COUNT];
static int kebab_wifi_resolved;

/* 1 and the command's used_mask bit if the Wi-Fi table produces exactly this command; else 0. */
static int
kebab_rpmh_wifi_match(const kebab_rpmh_cmd *cmd, uint32_t *bit)
{
	size_t i;

	*bit = 0;
	if (cmd == NULL || cmd->msgid != KEBAB_RPMH_MSGID_WRITE_ACK || !kebab_wifi_resolved) {
		return 0;
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		uint32_t a = kebab_wifi_addr[i];
		const kebab_rpmh_wifi_resource *r = &kebab_wifi_resources[i];

		if (a == 0) {
			continue;
		}
		if (r->accel == KEBAB_RPMH_ACCEL_VREG) {
			if (cmd->addr == a + KEBAB_RPMH_REG_ENABLE) {
				*bit = 1u << (4u + (uint32_t)i * 2u);
				return cmd->data == 1u;
			}
			if (cmd->addr == a + KEBAB_RPMH_REG_VOLTAGE) {
				*bit = 1u << (5u + (uint32_t)i * 2u);
				return cmd->data == r->data;
			}
		} else if (cmd->addr == a) {
			*bit = 1u << (4u + (uint32_t)i * 2u);
			return cmd->data == r->data;
		}
	}
	return 0;
}
"""

ALLOWED_OLD = """			return cmd->data == res->voltage_mv;
		}
	}
	return 0;
}
"""
ALLOWED_NEW = """			return cmd->data == res->voltage_mv;
		}
	}
	{
		uint32_t wifi_bit;

		return kebab_rpmh_wifi_match(cmd, &wifi_bit);   /* kebab 0011 */
	}
}
"""

BIT_OLD = """			return 1u << (i * 2u + 1u);
		}
	}
	return 0;
}
"""
BIT_NEW = """			return 1u << (i * 2u + 1u);
		}
	}
	{
		uint32_t wifi_bit;

		return kebab_rpmh_wifi_match(cmd, &wifi_bit) ? wifi_bit : 0;   /* kebab 0011 */
	}
}
"""

RESOLVE_ANCHOR = "kebab_rpmh_status kebab_tcs_acquire(kebab_tcs *tcs, uint32_t owner)\n"
RESOLVE_ADD = r"""/* kebab 0011: the Wi-Fi table's addresses from the command DB, once. */
kebab_rpmh_status
kebab_rpmh_wifi_resolve(const uint8_t *db, size_t len)
{
	uint32_t found[KEBAB_WIFI_RESOURCE_COUNT];
	uint32_t s, j;
	size_t i;

	if (kebab_wifi_resolved) {
		return KEBAB_RPMH_OK;
	}
	if (db == NULL || len < 144u) {
		return KEBAB_RPMH_ERR_ARGUMENT;
	}
	if (rd32(db + 4) != 0x0c0330dbu || rd32(db) != 1u) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		found[i] = 0;
	}
	for (s = 0; s < 8; s++) {
		size_t hdr = 8u + (size_t)s * 16u;
		uint16_t slv = rd16(db + hdr);
		uint16_t hdr_off = rd16(db + hdr + 2u);
		uint16_t cnt = rd16(db + hdr + 6u);

		if (cnt == 0) {
			continue;
		}
		if (cnt > 1024u) {
			return KEBAB_RPMH_ERR_COMMAND_DB;
		}
		for (j = 0; j < cnt; j++) {
			size_t e = 144u + (size_t)hdr_off + (size_t)j * 24u;

			if (e + 24u > len) {
				return KEBAB_RPMH_ERR_COMMAND_DB;
			}
			for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
				uint32_t addr;

				if (!id_matches(db + e, kebab_wifi_resources[i].name)) {
					continue;
				}
				addr = rd32(db + e + 16u);
				if (slv != kebab_wifi_resources[i].accel || addr == 0 ||
				    ((addr >> KEBAB_RPMH_ACCEL_SHIFT) & 0xfu) != kebab_wifi_resources[i].accel) {
					return KEBAB_RPMH_ERR_ADDRESS;
				}
				if (found[i] != 0 && found[i] != addr) {
					return KEBAB_RPMH_ERR_DUPLICATE;
				}
				found[i] = addr;
			}
		}
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		if (found[i] != 0 && kebab_rpmh_address_known(found[i])) {
			return KEBAB_RPMH_ERR_ADDRESS;  /* never alias a touch rail */
		}
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		kebab_wifi_addr[i] = found[i];
	}
	kebab_wifi_resolved = 1;
	return KEBAB_RPMH_OK;
}

kebab_rpmh_status
kebab_rpmh_encode_wifi(const char *name, int what, kebab_rpmh_cmd *out)
{
	size_t i;

	if (name == NULL || out == NULL) {
		return KEBAB_RPMH_ERR_ARGUMENT;
	}
	if (!kebab_wifi_resolved) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		const kebab_rpmh_wifi_resource *r = &kebab_wifi_resources[i];

		if (strcmp(name, r->name) != 0) {
			continue;
		}
		if (kebab_wifi_addr[i] == 0) {
			return KEBAB_RPMH_ERR_RESOURCE;
		}
		out->msgid = KEBAB_RPMH_MSGID_WRITE_ACK;
		if (r->accel == KEBAB_RPMH_ACCEL_BCM) {
			if (what != KEBAB_RPMH_WIFI_BCM) {
				return KEBAB_RPMH_ERR_ARGUMENT;
			}
			out->addr = kebab_wifi_addr[i];
			out->data = r->data;
		} else if (what == KEBAB_RPMH_WIFI_ENABLE) {
			out->addr = kebab_wifi_addr[i] + KEBAB_RPMH_REG_ENABLE;
			out->data = 1u;
		} else if (what == KEBAB_RPMH_WIFI_VOLTAGE) {
			out->addr = kebab_wifi_addr[i] + KEBAB_RPMH_REG_VOLTAGE;
			out->data = r->data;
		} else {
			return KEBAB_RPMH_ERR_ARGUMENT;
		}
		return KEBAB_RPMH_OK;
	}
	return KEBAB_RPMH_ERR_RESOURCE;
}

int
kebab_rpmh_wifi_entry(size_t index, const char **name, uint32_t *addr)
{
	if (index >= KEBAB_WIFI_RESOURCE_COUNT || name == NULL || addr == NULL) {
		return 0;
	}
	*name = kebab_wifi_resources[index].name;
	*addr = kebab_wifi_addr[index];
	return 1;
}

"""

HEADER_OLD = "#endif /* KEBAB_RPMH_VRM_H */\n"
HEADER_NEW = """/* kebab 0011: Wi-Fi supplies and the PCIe NoC vote (see kebab_rpmh_vrm.c). */
#define KEBAB_RPMH_WIFI_VOLTAGE 0
#define KEBAB_RPMH_WIFI_ENABLE  1
#define KEBAB_RPMH_WIFI_BCM     2
kebab_rpmh_status kebab_rpmh_wifi_resolve(const uint8_t *db, size_t len);
kebab_rpmh_status kebab_rpmh_encode_wifi(const char *name, int what,
    kebab_rpmh_cmd *out);
int kebab_rpmh_wifi_entry(size_t index, const char **name, uint32_t *addr);

#endif /* KEBAB_RPMH_VRM_H */
"""

RPMH_ANCHOR = "/* Read-only status snapshot. No control, vote, acknowledgement or clearing. */\n"
RPMH_ADD = r"""/*
 * kebab 0011: the Wi-Fi supplies and the PCIe NoC vote, one command per call, through TCS1 under
 * the same kebab_vrm_write gate, SPMI bus lock, encoder table and global one-shot lock as VRMON.
 * The command DB is only read (to resolve the table's addresses).
 */
static vm_offset_t kebab_wifi_cmd_db;

static bool
kebab_rpmh_wifi_db_ready(void)
{
	kebab_rpmh_status status;

	if (kebab_wifi_cmd_db == 0) {
		kebab_wifi_cmd_db = ml_io_map(KEBAB_CMD_DB_PA, KEBAB_CMD_DB_SIZE);
		if (kebab_wifi_cmd_db == 0) {
			printf("KEBAB WIFI RPMH: cannot map the command DB\n");
			return false;
		}
	}
	status = kebab_rpmh_wifi_resolve((const uint8_t *)kebab_wifi_cmd_db, KEBAB_CMD_DB_SIZE);
	if (status != KEBAB_RPMH_OK) {
		printf("KEBAB WIFI RPMH: command DB resolve -> %s\n", kebab_vrm_status_name(status));
		return false;
	}
	return true;
}

int kebab_rpmh_wifi_command(const char *name, int what);
int
kebab_rpmh_wifi_command(const char *name, int what)
{
	kebab_rpmh_cmd cmd = { 0, 0, 0 };
	kebab_rpmh_status encoded, sent;
	kebab_tcs_io io;
	uint32_t bit;
	int rc = -1;

	if (!kebab_spmi_vrm_writes_enabled()) {
		printf("KEBAB WIFI RPMH: kebab_vrm_write is off; %s not sent\n", name);
		return -1;
	}
	kebab_spmi_bus_lock();
	if (!kebab_vrm_map() || !kebab_rpmh_wifi_db_ready()) {
		goto out;
	}
	encoded = kebab_rpmh_encode_wifi(name, what, &cmd);
	bit = kebab_rpmh_cmd_bit(&cmd);
	printf("KEBAB WIFI RPMH: encode %s %s -> %s addr 0x%08x data 0x%08x slot 0x%x\n", name,
	    what == KEBAB_RPMH_WIFI_VOLTAGE ? "VOLTAGE" : what == KEBAB_RPMH_WIFI_ENABLE ? "ENABLE" : "BCM",
	    kebab_vrm_status_name(encoded), cmd.addr, cmd.data, bit);
	if (encoded != KEBAB_RPMH_OK || bit == 0 || !kebab_rpmh_cmd_allowed(&cmd)) {
		printf("KEBAB WIFI RPMH: refused; nothing sent\n");
		goto out;
	}
	io.rd = kebab_vrm_rd;
	io.wr = kebab_vrm_wr;
	io.now_us = kebab_vrm_now_us;
	io.ctx = (void *)vrm.tcs;
	kebab_rpmh_tcs_init_global(&vrm.channel, io);
	sent = kebab_rpmh_tcs_send(&vrm.channel, &cmd);
	printf("KEBAB WIFI RPMH: send %s -> %s, phase %s, CMD_STATUS 0x%08x (ISSUED %u, COMPL %u)\n", name,
	    kebab_vrm_status_name(sent), kebab_vrm_phase_name(vrm.channel.phase), vrm.channel.last_status,
	    (vrm.channel.last_status & KEBAB_TCS_CMD_ISSUED) != 0,
	    (vrm.channel.last_status & KEBAB_TCS_CMD_COMPL) != 0);
	rc = sent == KEBAB_RPMH_OK ? 0 : -1;
out:
	kebab_spmi_bus_unlock();
	return rc;
}

int kebab_rpmh_wifi_report(void);
int
kebab_rpmh_wifi_report(void)
{
	const char *name;
	uint32_t addr;
	bool ok;

	kebab_spmi_bus_lock();
	ok = kebab_rpmh_wifi_db_ready();
	kebab_spmi_bus_unlock();
	if (!ok) {
		return -1;
	}
	for (size_t i = 0; kebab_rpmh_wifi_entry(i, &name, &addr); i++) {
		printf("KEBAB WIFI RPMH: %-6s -> 0x%08x%s\n", name, addr, addr == 0 ? " (not in the command DB)" : "");
	}
	return 0;
}

"""

USB_DEFINE_OLD = "#define UD_DISPLAY_DSI_PROBE 45u\n"
USB_DEFINE_NEW = ("#define UD_DISPLAY_DSI_PROBE 45u\n"
                  "#define UD_WIFI_PCIE_REPORT 72u   /* kebab 0011 */\n"
                  "#define UD_WIFI_PCIE_SMPF2 73u\n"
                  "#define UD_WIFI_PCIE_UP 74u\n"
                  "#define UD_WIFI_PCIE_DOWN 75u\n")
USB_EXTERN_OLD = "extern void kebab_display_dsi_probe(void);\n"
USB_EXTERN_NEW = ("extern void kebab_display_dsi_probe(void);\n"
                  "extern void kebab_wifi_pcie_report(void);   /* kebab 0011 */\n"
                  "extern void kebab_wifi_pcie_smpf2(void);\n"
                  "extern void kebab_wifi_pcie_up(void);\n"
                  "extern void kebab_wifi_pcie_down(void);\n")
USB_DECODE_OLD = """		if (ud_command_seen(buf, received, "DRV?\\n",
		    sizeof("DRV?\\n") - 1)) {
			return UD_REBOOT_DRV_REPORT;
		}
		if (ud_command_seen(buf, received, "BTUART\\n", sizeof("BTUART\\n") - 1)) {
"""
USB_DECODE_NEW = """		if (ud_command_seen(buf, received, "DRV?\\n",
		    sizeof("DRV?\\n") - 1)) {
			return UD_REBOOT_DRV_REPORT;
		}
		/* kebab 0011: Wi-Fi milestone 1; none is a substring of another command */
		if (ud_command_seen(buf, received, "WIFIPCI?\\n", sizeof("WIFIPCI?\\n") - 1)) {
			return UD_WIFI_PCIE_REPORT;
		}
		if (ud_command_seen(buf, received, "WIFIF2\\n", sizeof("WIFIF2\\n") - 1)) {
			return UD_WIFI_PCIE_SMPF2;
		}
		if (ud_command_seen(buf, received, "WIFIUP\\n", sizeof("WIFIUP\\n") - 1)) {
			return UD_WIFI_PCIE_UP;
		}
		if (ud_command_seen(buf, received, "WIFIDOWN\\n", sizeof("WIFIDOWN\\n") - 1)) {
			return UD_WIFI_PCIE_DOWN;
		}
		if (ud_command_seen(buf, received, "BTUART\\n", sizeof("BTUART\\n") - 1)) {
"""
USB_DISPATCH_OLD = """	} else if (command == UD_REBOOT_DRV_REPORT) {
		kebab_driver_report();
"""
USB_DISPATCH_NEW = """	} else if (command == UD_REBOOT_DRV_REPORT) {
		kebab_driver_report();
	} else if (command == UD_WIFI_PCIE_REPORT) {      /* kebab 0011 */
		kebab_wifi_pcie_report();
	} else if (command == UD_WIFI_PCIE_SMPF2) {
		kebab_wifi_pcie_smpf2();
	} else if (command == UD_WIFI_PCIE_UP) {
		kebab_wifi_pcie_up();
	} else if (command == UD_WIFI_PCIE_DOWN) {
		kebab_wifi_pcie_down();
"""

FILES_OLD = "bsd/dev/kebab_bluetooth.c			standard\n"
FILES_NEW = FILES_OLD + "bsd/dev/kebab_wifi_pcie.c			standard\n"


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
    if (dev / 'kebab_wifi_pcie.c').exists():
        raise SystemExit('already patched')
    patch(dev / 'kebab_rpmh_vrm.c', [(VRM_TABLE_ANCHOR, VRM_TABLE_ANCHOR + VRM_TABLE_ADD),
                                     (ALLOWED_OLD, ALLOWED_NEW), (BIT_OLD, BIT_NEW),
                                     (RESOLVE_ANCHOR, RESOLVE_ADD + RESOLVE_ANCHOR)])
    patch(dev / 'kebab_rpmh_vrm.h', [(HEADER_OLD, HEADER_NEW)])
    patch(dev / 'kebab_rpmh.c', [(RPMH_ANCHOR, RPMH_ADD + RPMH_ANCHOR)])
    patch(dev / 'kebab_usb.c', [(USB_DEFINE_OLD, USB_DEFINE_NEW), (USB_EXTERN_OLD, USB_EXTERN_NEW),
                                (USB_DECODE_OLD, USB_DECODE_NEW), (USB_DISPATCH_OLD, USB_DISPATCH_NEW)])
    patch(tree / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    (dev / 'kebab_wifi_pcie.c').write_text(source.read_text())
    print('added', dev / 'kebab_wifi_pcie.c')


if __name__ == '__main__':
    main()
