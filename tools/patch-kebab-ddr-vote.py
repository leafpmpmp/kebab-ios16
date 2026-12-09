#!/usr/bin/env python3
"""The memory clock (DDR) vote (kebab 0035, on top of 0034).

MC0 is the RPMh BCM whose vote the AOP turns into the DDR frequency. This adds two fixed MC0 votes to
the RPMh allow-list, each sendable once per boot through the same gate (kebab_vrm_write), SPMI bus
lock, encoder and one-shot TCS lock as the Wi-Fi supplies and the SN12 vote (0011):

  MC0MAX   (99)   peak vote for 2,092 MHz, the top of the LPDDR4X clock plan
  MC0BASE  (100)  peak vote for 1,555 MHz, the level the boot firmware left DDR at
  MC0?     (98)   read-only: MC0's command-DB entry and the two vote words; nothing is sent

The vote words are computed once from MC0's command-DB aux data (unit, width) the way Linux's
icc-rpmh does for the DDR node (ebi: 4-byte bus; peak = MHz x 4,000 kB/s, as in sm8250.dtsi), and
only if both fit the 14-bit field and differ. Nothing can send a zero vote. SH0 is not touched.

usage: patch-kebab-ddr-vote.py XNU_TREE
"""
import sys
from pathlib import Path

# --------------------------------------------------------------------------- kebab_rpmh_vrm.c

VRM_MATCH_ANCHOR = 'static uint32_t rd32(const uint8_t *p)\n'
VRM_MATCH_ADD = r'''/*
 * kebab 0035: the memory clock (DDR) vote. MC0 is the BCM whose vote the AOP turns into the DDR
 * frequency. Two votes only, each with its own used_mask bit (24 and 25), so each can be sent once
 * per boot: MAX asks for 2,092 MHz, BASE for 1,555 MHz (the level the boot firmware left). The
 * words come from MC0's command-DB entry (kebab_rpmh_ddr_resolve); a zero vote cannot be formed.
 */
#define KEBAB_DDR_VOTES     2u
#define KEBAB_DDR_BIT_SHIFT 24u
static const uint32_t kebab_ddr_vote_mhz[KEBAB_DDR_VOTES] = { 2092u, 1555u };
static uint32_t kebab_ddr_addr;
static uint32_t kebab_ddr_word[KEBAB_DDR_VOTES];
static uint32_t kebab_ddr_unit, kebab_ddr_width, kebab_ddr_vcd, kebab_ddr_aux_len;
static int kebab_ddr_resolved;

/* 1 and the command's used_mask bit if it is exactly one of the two DDR votes; else 0. */
static int
kebab_rpmh_ddr_match(const kebab_rpmh_cmd *cmd, uint32_t *bit)
{
	uint32_t k;

	*bit = 0;
	if (cmd == NULL || cmd->msgid != KEBAB_RPMH_MSGID_WRITE_ACK || !kebab_ddr_resolved ||
	    kebab_ddr_addr == 0 || cmd->addr != kebab_ddr_addr) {
		return 0;
	}
	for (k = 0; k < KEBAB_DDR_VOTES; k++) {
		if (cmd->data == kebab_ddr_word[k]) {
			*bit = 1u << (KEBAB_DDR_BIT_SHIFT + k);
			return 1;
		}
	}
	return 0;
}

'''

ALLOWED_OLD = '''	{
		uint32_t wifi_bit;

		return kebab_rpmh_wifi_match(cmd, &wifi_bit);   /* kebab 0011 */
	}
'''
ALLOWED_NEW = '''	{
		uint32_t wifi_bit;

		if (kebab_rpmh_wifi_match(cmd, &wifi_bit)) {   /* kebab 0011 */
			return 1;
		}
		return kebab_rpmh_ddr_match(cmd, &wifi_bit);   /* kebab 0035 */
	}
'''

BIT_OLD = '''		return kebab_rpmh_wifi_match(cmd, &wifi_bit) ? wifi_bit : 0;   /* kebab 0011 */
'''
BIT_NEW = '''		if (kebab_rpmh_wifi_match(cmd, &wifi_bit)) {   /* kebab 0011 */
			return wifi_bit;
		}
		return kebab_rpmh_ddr_match(cmd, &wifi_bit) ? wifi_bit : 0;   /* kebab 0035 */
'''

VRM_RESOLVE_ANCHOR = 'kebab_rpmh_status kebab_tcs_acquire(kebab_tcs *tcs, uint32_t owner)\n'
VRM_RESOLVE_ADD = r'''/*
 * kebab 0035: MC0's address and aux data from the command DB, once, and the two vote words from
 * them. The entry must be the only "MC0", sit in the BCM slave and carry a BCM address that is
 * neither a touch rail nor a Wi-Fi resource. Aux data (cmd-db bcm_db): le32 unit, le16 width, u8 vcd.
 * The words follow Linux icc-rpmh for the DDR node ebi (buswidth 4): y = peak_kBps * width / 4 *
 * 1000 / unit, peak_kBps = MHz * 4000; x = 0 (no average), commit and valid set.
 */
kebab_rpmh_status
kebab_rpmh_ddr_resolve(const uint8_t *db, size_t len)
{
	uint32_t words[KEBAB_DDR_VOTES];
	uint32_t s, j, k, found = 0, unit = 0, width = 0, vcd = 0, aux_len = 0;
	size_t i;

	if (kebab_ddr_resolved) {
		return KEBAB_RPMH_OK;
	}
	if (db == NULL || len < 144u) {
		return KEBAB_RPMH_ERR_ARGUMENT;
	}
	if (rd32(db + 4) != 0x0c0330dbu || rd32(db) != 1u) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	for (s = 0; s < 8; s++) {
		size_t hdr = 8u + (size_t)s * 16u;
		uint16_t slv = rd16(db + hdr);
		uint16_t hdr_off = rd16(db + hdr + 2u);
		uint16_t data_off = rd16(db + hdr + 4u);
		uint16_t cnt = rd16(db + hdr + 6u);

		if (cnt == 0) {
			continue;
		}
		if (cnt > 1024u) {
			return KEBAB_RPMH_ERR_COMMAND_DB;
		}
		for (j = 0; j < cnt; j++) {
			size_t e = 144u + (size_t)hdr_off + (size_t)j * 24u;
			size_t aux;
			uint32_t addr;

			if (e + 24u > len) {
				return KEBAB_RPMH_ERR_COMMAND_DB;
			}
			if (!id_matches(db + e, "MC0")) {
				continue;
			}
			addr = rd32(db + e + 16u);
			if (slv != KEBAB_RPMH_ACCEL_BCM || addr == 0 ||
			    ((addr >> KEBAB_RPMH_ACCEL_SHIFT) & 0xfu) != KEBAB_RPMH_ACCEL_BCM) {
				return KEBAB_RPMH_ERR_ADDRESS;
			}
			if (found != 0) {
				return KEBAB_RPMH_ERR_DUPLICATE;
			}
			found = addr;
			aux_len = rd16(db + e + 20u);
			aux = 144u + (size_t)data_off + (size_t)rd16(db + e + 22u);
			if (aux_len < 8u || aux + 8u > len) {
				kebab_ddr_addr = found;
				kebab_ddr_aux_len = aux_len;
				return KEBAB_RPMH_ERR_COMMAND_DB;
			}
			unit = rd32(db + aux);
			width = rd16(db + aux + 4u);
			vcd = db[aux + 6u];
		}
	}
	if (found == 0) {
		return KEBAB_RPMH_ERR_RESOURCE;
	}
	/* What MC0? prints, also when the checks below refuse. */
	kebab_ddr_addr = found;
	kebab_ddr_unit = unit;
	kebab_ddr_width = width;
	kebab_ddr_vcd = vcd;
	kebab_ddr_aux_len = aux_len;
	if (kebab_rpmh_address_known(found)) {
		return KEBAB_RPMH_ERR_ADDRESS;  /* never alias a touch rail */
	}
	for (i = 0; i < KEBAB_WIFI_RESOURCE_COUNT; i++) {
		if (kebab_wifi_addr[i] == found) {
			return KEBAB_RPMH_ERR_ADDRESS;
		}
	}
	if (unit == 0 || width == 0 || width > 64u) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	for (k = 0; k < KEBAB_DDR_VOTES; k++) {
		uint64_t y = (uint64_t)kebab_ddr_vote_mhz[k] * 4000u * width / 4u * 1000u / unit;

		if (y == 0 || y > 0x3fffu) {
			return KEBAB_RPMH_ERR_COMMAND_DB;
		}
		words[k] = (1u << 30) | (1u << 29) | (uint32_t)y;
		kebab_ddr_word[k] = words[k];   /* printed even if refused */
	}
	if (words[0] == words[1]) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	kebab_ddr_resolved = 1;
	return KEBAB_RPMH_OK;
}

kebab_rpmh_status
kebab_rpmh_encode_ddr(uint32_t which, kebab_rpmh_cmd *out)
{
	if (out == NULL || which >= KEBAB_DDR_VOTES) {
		return KEBAB_RPMH_ERR_ARGUMENT;
	}
	if (!kebab_ddr_resolved || kebab_ddr_addr == 0) {
		return KEBAB_RPMH_ERR_COMMAND_DB;
	}
	out->msgid = KEBAB_RPMH_MSGID_WRITE_ACK;
	out->addr = kebab_ddr_addr;
	out->data = kebab_ddr_word[which];
	return KEBAB_RPMH_OK;
}

void
kebab_rpmh_ddr_get(kebab_rpmh_ddr_view *v)
{
	uint32_t k;

	if (v == NULL) {
		return;
	}
	v->addr = kebab_ddr_addr;
	v->unit = kebab_ddr_unit;
	v->width = kebab_ddr_width;
	v->vcd = kebab_ddr_vcd;
	v->aux_len = kebab_ddr_aux_len;
	v->resolved = (uint32_t)kebab_ddr_resolved;
	for (k = 0; k < KEBAB_DDR_VOTES; k++) {
		v->mhz[k] = kebab_ddr_vote_mhz[k];
		v->word[k] = kebab_ddr_word[k];
		v->bit[k] = 1u << (KEBAB_DDR_BIT_SHIFT + k);
	}
}

'''

# --------------------------------------------------------------------------- kebab_rpmh_vrm.h

HEADER_OLD = 'int kebab_rpmh_wifi_entry(size_t index, const char **name, uint32_t *addr);\n'
HEADER_NEW = HEADER_OLD + '''
/* kebab 0035: the DDR (MC0) vote (see kebab_rpmh_vrm.c). which: 0 = 2,092 MHz, 1 = 1,555 MHz. */
typedef struct {
	uint32_t addr, unit, width, vcd, aux_len, resolved;
	uint32_t mhz[2], word[2], bit[2];
} kebab_rpmh_ddr_view;
kebab_rpmh_status kebab_rpmh_ddr_resolve(const uint8_t *db, size_t len);
kebab_rpmh_status kebab_rpmh_encode_ddr(uint32_t which, kebab_rpmh_cmd *out);
void kebab_rpmh_ddr_get(kebab_rpmh_ddr_view *v);
'''

# --------------------------------------------------------------------------- kebab_rpmh.c

RPMH_ANCHOR = '/* Read-only status snapshot. No control, vote, acknowledgement or clearing. */\n'
RPMH_ADD = r'''/*
 * kebab 0035: the DDR vote (MC0), one command per call, through TCS1 under the same
 * kebab_vrm_write gate, SPMI bus lock, encoder table and one-shot lock as the Wi-Fi votes.
 * MC0? (kebab_rpmh_ddr_report) only reads the command DB. MC0MAX and MC0BASE each send one vote,
 * at most once per boot each.
 */
static bool
kebab_rpmh_ddr_db_ready(void)
{
	kebab_rpmh_status status;

	if (kebab_wifi_cmd_db == 0) {
		kebab_wifi_cmd_db = ml_io_map(KEBAB_CMD_DB_PA, KEBAB_CMD_DB_SIZE);
		if (kebab_wifi_cmd_db == 0) {
			printf("KEBAB DDR VOTE: cannot map the command DB\n");
			return false;
		}
	}
	/* The Wi-Fi table first, so MC0 can be checked against its addresses. */
	(void)kebab_rpmh_wifi_resolve((const uint8_t *)kebab_wifi_cmd_db, KEBAB_CMD_DB_SIZE);
	status = kebab_rpmh_ddr_resolve((const uint8_t *)kebab_wifi_cmd_db, KEBAB_CMD_DB_SIZE);
	if (status != KEBAB_RPMH_OK) {
		printf("KEBAB DDR VOTE: MC0 resolve -> %s\n", kebab_vrm_status_name(status));
		return false;
	}
	return true;
}

static void
kebab_rpmh_ddr_print(void)
{
	kebab_rpmh_ddr_view v;
	/* Every send initialises the channel with the global lock first; no lock means nothing sent. */
	uint32_t used = vrm.channel.lock != NULL ?
	    __atomic_load_n(&vrm.channel.lock->used_mask, __ATOMIC_ACQUIRE) : 0;

	kebab_rpmh_ddr_get(&v);
	printf("KEBAB DDR VOTE: MC0 -> 0x%08x; aux %u bytes: unit %u, width %u, vcd %u; votes %s\n",
	    v.addr, v.aux_len, v.unit, v.width, v.vcd, v.resolved ? "ready" : "REFUSED");
	for (uint32_t k = 0; k < 2u; k++) {
		printf("KEBAB DDR VOTE: %s %u MHz -> data 0x%08x (x %u, y %u), slot 0x%x %s\n",
		    k == 0 ? "MC0MAX " : "MC0BASE", v.mhz[k], v.word[k], (v.word[k] >> 14) & 0x3fffu,
		    v.word[k] & 0x3fffu, v.bit[k], (used & v.bit[k]) != 0 ? "already sent this boot" : "not sent");
	}
}

int kebab_rpmh_ddr_report(void);
int
kebab_rpmh_ddr_report(void)
{
	bool ok;

	kebab_spmi_bus_lock();
	ok = kebab_rpmh_ddr_db_ready();
	kebab_spmi_bus_unlock();
	kebab_rpmh_ddr_print();
	printf("KEBAB DDR VOTE: kebab_vrm_write %s; MC0? is read-only, nothing was sent\n",
	    kebab_spmi_vrm_writes_enabled() ? "on" : "off");
	return ok ? 0 : -1;
}

int kebab_rpmh_ddr_command(uint32_t which);
int
kebab_rpmh_ddr_command(uint32_t which)
{
	kebab_rpmh_cmd cmd = { 0, 0, 0 };
	kebab_rpmh_status encoded, sent;
	kebab_tcs_io io;
	const char *name = which == 0 ? "MC0MAX" : "MC0BASE";
	uint32_t bit;
	int rc = -1;

	if (!kebab_spmi_vrm_writes_enabled()) {
		printf("KEBAB DDR VOTE: kebab_vrm_write is off; %s not sent\n", name);
		return -1;
	}
	kebab_spmi_bus_lock();
	if (!kebab_vrm_map() || !kebab_rpmh_ddr_db_ready()) {
		printf("KEBAB DDR VOTE: %s refused; nothing sent\n", name);
		goto out;
	}
	encoded = kebab_rpmh_encode_ddr(which, &cmd);
	bit = kebab_rpmh_cmd_bit(&cmd);
	printf("KEBAB DDR VOTE: encode %s -> %s addr 0x%08x data 0x%08x slot 0x%x\n", name,
	    kebab_vrm_status_name(encoded), cmd.addr, cmd.data, bit);
	if (encoded != KEBAB_RPMH_OK || bit == 0 || !kebab_rpmh_cmd_allowed(&cmd)) {
		printf("KEBAB DDR VOTE: refused; nothing sent\n");
		goto out;
	}
	io.rd = kebab_vrm_rd;
	io.wr = kebab_vrm_wr;
	io.now_us = kebab_vrm_now_us;
	io.ctx = (void *)vrm.tcs;
	kebab_rpmh_tcs_init_global(&vrm.channel, io);
	sent = kebab_rpmh_tcs_send(&vrm.channel, &cmd);
	printf("KEBAB DDR VOTE: send %s -> %s, phase %s, CMD_STATUS 0x%08x (ISSUED %u, COMPL %u)\n", name,
	    kebab_vrm_status_name(sent), kebab_vrm_phase_name(vrm.channel.phase), vrm.channel.last_status,
	    (vrm.channel.last_status & KEBAB_TCS_CMD_ISSUED) != 0,
	    (vrm.channel.last_status & KEBAB_TCS_CMD_COMPL) != 0);
	rc = sent == KEBAB_RPMH_OK ? 0 : -1;
out:
	kebab_spmi_bus_unlock();
	return rc;
}

'''

# --------------------------------------------------------------------------- kebab_usb.c

USB_EDITS = [
    ('#define UD_DDR_REPORT 97u   /* kebab 0034 */\n',
     '#define UD_DDR_REPORT 97u   /* kebab 0034 */\n'
     '#define UD_MC0_REPORT 98u   /* kebab 0035 */\n'
     '#define UD_MC0_MAX 99u   /* kebab 0035 */\n'
     '#define UD_MC0_BASE 100u   /* kebab 0035 */\n'),
    ('extern void kebab_ddr_report(void);   /* kebab 0034 */\n',
     'extern void kebab_ddr_report(void);   /* kebab 0034 */\n'
     'extern int kebab_rpmh_ddr_report(void);   /* kebab 0035 */\n'
     'extern int kebab_rpmh_ddr_command(uint32_t);   /* kebab 0035 */\n'),
    ("""		if (ud_command_seen(buf, received, "DDR?\\n", sizeof("DDR?\\n") - 1)) {
			return UD_DDR_REPORT;         /* kebab 0034 */
		}
""", """		if (ud_command_seen(buf, received, "DDR?\\n", sizeof("DDR?\\n") - 1)) {
			return UD_DDR_REPORT;         /* kebab 0034 */
		}
		if (ud_command_seen(buf, received, "MC0?\\n", sizeof("MC0?\\n") - 1)) {
			return UD_MC0_REPORT;         /* kebab 0035 */
		}
		if (ud_command_seen(buf, received, "MC0MAX\\n", sizeof("MC0MAX\\n") - 1)) {
			return UD_MC0_MAX;            /* kebab 0035 */
		}
		if (ud_command_seen(buf, received, "MC0BASE\\n", sizeof("MC0BASE\\n") - 1)) {
			return UD_MC0_BASE;           /* kebab 0035 */
		}
"""),
    ("""	} else if (command == UD_DDR_REPORT) {      /* kebab 0034 */
		kebab_ddr_report();
		kebab_usb_log_flush();
		kebab_usb_log_flush();
""", """	} else if (command == UD_DDR_REPORT) {      /* kebab 0034 */
		kebab_ddr_report();
		kebab_usb_log_flush();
		kebab_usb_log_flush();
	} else if (command == UD_MC0_REPORT) {      /* kebab 0035 */
		(void)kebab_rpmh_ddr_report();
		kebab_usb_log_flush();
	} else if (command == UD_MC0_MAX || command == UD_MC0_BASE) {      /* kebab 0035 */
		(void)kebab_rpmh_ddr_command(command == UD_MC0_MAX ? 0u : 1u);
		kebab_usb_log_flush();
"""),
]


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    dev = Path(sys.argv[1]) / 'bsd/dev'
    if 'kebab_rpmh_ddr_resolve' in (dev / 'kebab_rpmh_vrm.c').read_text():
        raise SystemExit('already patched')
    patch(dev / 'kebab_rpmh_vrm.c', [(VRM_MATCH_ANCHOR, VRM_MATCH_ADD + VRM_MATCH_ANCHOR),
                                     (ALLOWED_OLD, ALLOWED_NEW), (BIT_OLD, BIT_NEW),
                                     (VRM_RESOLVE_ANCHOR, VRM_RESOLVE_ADD + VRM_RESOLVE_ANCHOR)])
    patch(dev / 'kebab_rpmh_vrm.h', [(HEADER_OLD, HEADER_NEW)])
    patch(dev / 'kebab_rpmh.c', [(RPMH_ANCHOR, RPMH_ADD + RPMH_ANCHOR)])
    patch(dev / 'kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
