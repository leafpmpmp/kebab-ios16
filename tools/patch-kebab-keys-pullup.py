#!/usr/bin/env python3
"""Volume-down after a cold start: the fork's GPIO7 pull-up repair, switched from the device tree (kebab 0028, on top of 0027).

Run 38 (2026-12-08): the boot chain leaves PM8150 GPIO7 (volume-down) as an enabled input with the
pull-up (DIG_PULL_CTL 0xc642 = 0x00) after a warm restart (fastboot, a reboot, a start by the
cable), but with the pull-down (0x04) after a cold start by the power key, which a real power-off
(0027) now makes common. The fork's keys driver then withholds volume-down ("PM8150 GPIO7 is not an
enabled input with a pull-up").

The fork already has the repair (bsd/dev/kebab_spmi_keys.c, kebab_spmi_keys_gpio7_pullup_repair):
only when GPIO7 is already an enabled input in digital-input mode with the pull-down, it writes
DIG_PULL_CTL = PMIC_GPIO_PULL_UP_30 (0x00, Linux pinctrl-spmi-gpio; the vendor device tree's
bias-pull-up), reads it back, and enables the key. It is gated by kebab_keys_gpio_write=1, and the
boot arguments are full (604 of 608 bytes), so this adds /chosen/hios-keys-pullup = 1 as the same
switch. Without either, nothing changes.

usage: patch-kebab-keys-pullup.py XNU_TREE
"""
import sys
from pathlib import Path

KEYS_EDITS = [
    ("""#include <pexpert/pexpert.h>
""", """#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
"""),
    ("""		gate = PE_parse_boot_argn("kebab_keys_gpio_write", &enabled,
		    sizeof(enabled)) && enabled != 0;
""", """		gate = PE_parse_boot_argn("kebab_keys_gpio_write", &enabled,
		    sizeof(enabled)) && enabled != 0;
		if (!gate) {
			/* kebab 0028: or /chosen/hios-keys-pullup = 1 (the boot arguments are full) */
			DTEntry chosen;
			const void *data = NULL;
			unsigned int size = 0;
			uint32_t on = 0;

			if (SecureDTLookupEntry(NULL, "/chosen", &chosen) == kSuccess &&
			    SecureDTGetProperty(chosen, "hios-keys-pullup", &data, &size) == kSuccess &&
			    data != NULL && size >= sizeof(on)) {
				memcpy(&on, data, sizeof(on));
			}
			if (on == 1) {
				gate = true;
				enabled = 1;
			}
		}
"""),
    ("""int
kebab_spmi_keys_sample(uint8_t raw[4])
{""", """/*
 * kebab 0028: KEYS?. The two volume pins' registers, reads only (Linux pinctrl-spmi-gpio and the
 * SPMI interrupt block): TYPE 04, SUBTYPE 05, STATUS1 08 (bit 0 the input level), INT_RT_STS 10,
 * INT_SET_TYPE 11, INT_POLARITY_HIGH 12, INT_POLARITY_LOW 13, INT_EN_SET 15, INT_LATCHED_STS 18,
 * MODE_CTL 40, DIG_VIN_CTL 41, DIG_PULL_CTL 42, DIG_IN_CTL 43, DIG_OUT_SRC_CTL 44, DIG_OUT_CTL 45,
 * EN_CTL 46, ANA_PASS_THRU_SEL 4a; and PON RT_STS 0x0810.
 */
void kebab_spmi_keys_dump(void);
void
kebab_spmi_keys_dump(void)
{
	static const uint8_t off[] = {
		0x04, 0x05, 0x08, 0x10, 0x11, 0x12, 0x13, 0x15, 0x18,
		0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x4a,
	};
	static const uint32_t base[2] = { 0x0c500u, 0x0c600u };

	for (uint32_t g = 0; g < 3; g++) {
		char line[256];
		size_t n = (size_t)snprintf(line, sizeof(line), g < 2 ? "KEBAB KEYS: GPIO%u" : "KEBAB KEYS: PON",
		    6 + g);
		uint32_t count = g < 2 ? sizeof(off) : 1;

		kebab_spmi_bus_lock();
		for (uint32_t i = 0; i < count && n < sizeof(line) - 12; i++) {
			uint32_t addr = g < 2 ? base[g] + off[i] : KEBAB_SPMI_KEYS_PON_RT;
			uint32_t ppid = (KEBAB_SPMI_PON_SID << 8) | (addr >> 8);
			uint32_t apid;
			uint8_t v = 0;

			if (!kebab_spmi_bus_ready() || kebab_spmi_reader(ppid, &apid) != 0 ||
			    kebab_spmi_obs_read_ex(apid, KEBAB_SPMI_PON_SID, addr,
			    kebab_spmi_bus_next_attempt(), false, true, &v) != 0) {
				n += (size_t)snprintf(line + n, sizeof(line) - n, " %02x:--", addr & 0xffu);
			} else {
				n += (size_t)snprintf(line + n, sizeof(line) - n, " %02x:%02x", addr & 0xffu, v);
			}
		}
		kebab_spmi_bus_unlock();
		printf("%s\\n", line);
	}
}

int
kebab_spmi_keys_sample(uint8_t raw[4])
{"""),
]

USB_EDITS = [
    ('#define UD_BATTERY_EMPTY_TEST 90u   /* kebab 0027 */\n',
     '#define UD_BATTERY_EMPTY_TEST 90u   /* kebab 0027 */\n#define UD_KEYS_DUMP 91u   /* kebab 0028 */\n'),
    ('extern void kebab_battery_empty_test(void);   /* kebab 0027 */\n',
     'extern void kebab_battery_empty_test(void);   /* kebab 0027 */\nextern void kebab_spmi_keys_dump(void);   /* kebab 0028 */\n'),
    ("""		if (ud_command_seen(buf, received, "BATTEMPTY\\n", sizeof("BATTEMPTY\\n") - 1)) {
			return UD_BATTERY_EMPTY_TEST; /* kebab 0027 */
		}
""", """		if (ud_command_seen(buf, received, "BATTEMPTY\\n", sizeof("BATTEMPTY\\n") - 1)) {
			return UD_BATTERY_EMPTY_TEST; /* kebab 0027 */
		}
		if (ud_command_seen(buf, received, "KEYS?\\n", sizeof("KEYS?\\n") - 1)) {
			return UD_KEYS_DUMP;          /* kebab 0028 */
		}
"""),
    ("""	} else if (command == UD_BATTERY_EMPTY_TEST) {      /* kebab 0027 */
		kebab_battery_empty_test();
""", """	} else if (command == UD_BATTERY_EMPTY_TEST) {      /* kebab 0027 */
		kebab_battery_empty_test();
	} else if (command == UD_KEYS_DUMP) {      /* kebab 0028 */
		kebab_spmi_keys_dump();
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
    tree = Path(sys.argv[1])
    path = tree / 'bsd/dev/kebab_spmi_keys.c'
    if 'hios-keys-pullup' in path.read_text():
        raise SystemExit('already patched')
    patch(path, KEYS_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
