#!/usr/bin/env python3
"""Wi-Fi milestone 4: the radio as iOS's network (kebab 0015, on top of 0014).

Adds:
  bsd/dev/kebab_wifi_net.c        en0's link (a send queue and its thread) and the station for the driver's
                                  object, Wi-Fi at boot from /chosen/hios-wifi-auto, console command WIFINET
  bsd/dev/hk_net.c, hk_sta.c, hk_apple80211.c, bsd/sys/hk_net.h,
  iokit/Kernel/HKWLAN.cpp, MiniIONetworkStack.cpp
                                  from the OnePlus 8 HackiOS port (Evsio0n/instantnoodle-xnu 7ae24f5,
                                  APSL-2.0), with the edits listed in EDITS below and a provenance line
Edits:
  kebab_lx.c   the milestone-4 stubs go (now kebab_wifi_net.c); option wifi_station=1 for wifi_scan=1
  kebab_usb.c  UD_WIFI_NET 83, "WIFINET"
  bsd_init.c   bsdinit_task() calls kebab_wifi_boot() after the trust cache is loaded, before launchd
  bsd/conf/files, iokit/conf/files

usage: patch-kebab-wifi-net.py XNU_TREE TOOLS_DIR DONOR_XNU_FILES_DIR
       (the donor directory is the port's xnu/files: bsd/dev, bsd/sys, iokit/Kernel)
"""
import sys
from pathlib import Path

DONOR = 'Evsio0n/instantnoodle-xnu 7ae24f5 (APSL-2.0)'

# The donor's files and what changes in each (old text, new text, why); an empty list: unchanged.
EDITS = {
    'bsd/sys/hk_net.h': [],
    'bsd/dev/hk_net.c': [
        ('\thk_virtio_net_init();\n', '',
         'no virtio network device here'),
        ('\t\t.uniqueid_len = 11,\n', '\t\t.uniqueid_len = sizeof("hk-en0") - 1,\n',
         'the length of the identifier it gives'),
    ],
    'bsd/dev/hk_sta.c': [
        ('#include <sys/hk_input.h>\n',
         '#define hk_wifi_tell(...) printf(__VA_ARGS__)   /* kebab 0015: the port\'s log is this kernel\'s printf */\n',
         'the port\'s log call'),
    ],
    'bsd/dev/hk_apple80211.c': [
        ('#include <sys/hk_input.h>\n', '',
         'not used here'),
        ('"redwood: ath11k for the WCN6750"', '"kebab: ath11k for the QCA6390"',
         'the driver\'s name'),
        ("""/* The summary also runs after psci_smp_stop_others(), with interrupts disabled.
 * Keep it in the loader's bounded log without entering the console or taking its mutex. */
extern void loader_log_putc(char c);
static void apple80211_summary_log(const char *format, ...) __printflike(1, 2);

static void
apple80211_summary_log(const char *format, ...)
{
	char line[400];
	va_list args;

	va_start(args, format);
	vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	for (const char *c = line; *c != 0; c++) {
		loader_log_putc(*c);
	}
}
""", """/* kebab 0015: this kernel's printf reaches the USB console while iOS runs: the line goes there */
static void
apple80211_summary_log(const char *format, ...)
{
	char line[400];
	va_list args;

	va_start(args, format);
	vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	printf("%s", line);
}
""", 'the port\'s loader log'),
        ("""	static bool said;

	if (said) {
		return;
	}
	said = true;
	apple80211_summary_log("apple80211: in this run: a scan's""",
         """	apple80211_summary_log("apple80211: in this run: a scan's""",
         'said whenever WIFINET asks, not once'),
    ],
    'iokit/Kernel/HKWLAN.cpp': [],
    'iokit/Kernel/MiniIONetworkStack.cpp': [
        ('#include "MiniDrivers.h"\n',
         'extern "C" void MiniIONetworkStackStart(void);   /* kebab 0015: bsd/dev/kebab_wifi_net.c calls it */\n',
         'the port\'s list of its stand-ins'),
    ],
}

LX_EDITS = [
    (' *   network interface, station                not yet (milestone 4): said once, nothing done\n',
     ' *   network interface, station                kebab_wifi_net.c (kebab 0015)\n'),
    (""" * on a thread of its own: ath11k's PCI probe, MHI, QMI, the firmware ready, WMI, the radio
 * registered, a scan, and down again.
""", """ * on a thread of its own: ath11k's PCI probe, MHI, QMI, the firmware ready, WMI, the radio
 * registered, and (kebab 0015) its station offered to iOS: the driver stays up.
"""),
    (""" * so they are fixed: the registers for real (wifi_lx=2), a scan in lx_start() (wifi_scan=1), Android's
 * dwell for the QCA6390 (wifi_dwell=1, as the port's kernel does on its board); everything else 0
 * (no interrupts mode of its own, no station, no joining, no diagnostics).
""", """ * so they are fixed: the registers for real (wifi_lx=2), the station kept up for iOS (wifi_station=1,
 * kebab 0015; it was a scan, wifi_scan=1, on run 16), Android's dwell for the QCA6390 (wifi_dwell=1, as
 * the port's kernel does on its board); everything else 0 (no interrupts mode of its own, no block ack
 * or wide channels yet, no joining by the kernel itself, no diagnostics).
"""),
    ('\t{ "wifi_scan", 1 },\n', '\t{ "wifi_station", 1 },\n'),
    ("""	say("lx_start(): ath11k's PCI probe, MHI, QMI, the firmware, WMI, the radio, a scan\\n");""",
     """	say("lx_start(): ath11k's PCI probe, MHI, QMI, the firmware, WMI, the radio, the station\\n");"""),
]
LX_STUBS_FIRST = '/* ---- the network interface and the station: milestone 4 ----'
LX_STUBS_AFTER = '/* ---- the radio\'s interrupts: the GIC\'s pending bits, looked at every millisecond ----'
LX_STUBS_NEW = '/* (the network interface and the station: kebab_wifi_net.c, kebab 0015) */\n\n'

USB_EDITS = [
    ('#define UD_WIFI_ATH 82u   /* kebab 0014 */\n',
     '#define UD_WIFI_ATH 82u   /* kebab 0014 */\n#define UD_WIFI_NET 83u   /* kebab 0015 */\n'),
    ('extern void kebab_wifi_ath_run(void);   /* kebab 0014 */\n',
     'extern void kebab_wifi_ath_run(void);   /* kebab 0014 */\nextern void kebab_wifi_net_report(void);   /* kebab 0015 */\n'),
    ("""		if (ud_command_seen(buf, received, "WIFIATH\\n", sizeof("WIFIATH\\n") - 1)) {
			return UD_WIFI_ATH;     /* kebab 0014 */
		}
""", """		if (ud_command_seen(buf, received, "WIFIATH\\n", sizeof("WIFIATH\\n") - 1)) {
			return UD_WIFI_ATH;     /* kebab 0014 */
		}
		if (ud_command_seen(buf, received, "WIFINET\\n", sizeof("WIFINET\\n") - 1)) {
			return UD_WIFI_NET;     /* kebab 0015 */
		}
"""),
    ("""	} else if (command == UD_WIFI_ATH) {      /* kebab 0014 */
		kebab_wifi_ath_run();
""", """	} else if (command == UD_WIFI_ATH) {      /* kebab 0014 */
		kebab_wifi_ath_run();
	} else if (command == UD_WIFI_NET) {      /* kebab 0015 */
		kebab_wifi_net_report();
"""),
]

INIT_EDITS = [
    ('\tkebab_cs_trustcache_load();\n', """\tkebab_cs_trustcache_load();

	/*
	 * kebab 0015: Wi-Fi at boot, if the ADT asks for it (/chosen/hios-wifi-auto): en0 and the registry
	 * entries iOS looks for are made now, before launchd, and the radio comes up on a thread beside the
	 * system's start (bsd/dev/kebab_wifi_net.c). Without the property, nothing.
	 */
	{
		extern void kebab_wifi_boot(void);
		kebab_wifi_boot();
	}
"""),
]

BSD_FILES_OLD = 'bsd/dev/kebab_lx.c\t\t\tstandard\n'
BSD_FILES_NEW = BSD_FILES_OLD + ''.join(f'bsd/dev/{n}\t\t\tstandard\n'
                                        for n in ('hk_net.c', 'hk_sta.c', 'hk_apple80211.c', 'kebab_wifi_net.c'))
IOKIT_FILES_OLD = 'iokit/Kernel/IOPlatformExpert.cpp\t\t\toptional iokitcpp\n'
IOKIT_FILES_NEW = IOKIT_FILES_OLD + ''.join(f'iokit/Kernel/{n}\t\t\toptional iokitcpp\n'
                                            for n in ('HKWLAN.cpp', 'MiniIONetworkStack.cpp'))


def edit(text, edits, where):
    for old, new, *_ in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{where}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    return text


def patch(path, edits):
    path.write_text(edit(path.read_text(), edits, path))
    print('patched', path)


def provenance(name, text, edits):
    why = '; '.join(e[2] for e in edits)
    note = f' but for: {why}' if why else ''
    if name.endswith('.h') or name.endswith('.c') or name.endswith('.cpp'):
        return f'/* kebab 0015: from {DONOR}, unchanged{note}. */\n' + text
    raise SystemExit(name)


def main():
    tree, tools, donor = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    if (tree / 'bsd/dev/kebab_wifi_net.c').exists():
        raise SystemExit('already patched')
    lx = tree / 'bsd/dev/kebab_lx.c'
    text = edit(lx.read_text(), LX_EDITS, lx)
    first, after = text.find(LX_STUBS_FIRST), text.find(LX_STUBS_AFTER)
    if first < 0 or after < first or text.count(LX_STUBS_FIRST) != 1:
        raise SystemExit(f'{lx}: the milestone-4 stubs are not where they were')
    lx.write_text(text[:first] + LX_STUBS_NEW + text[after:])
    print('patched', lx)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'bsd/kern/bsd_init.c', INIT_EDITS)
    patch(tree / 'bsd/conf/files', [(BSD_FILES_OLD, BSD_FILES_NEW)])
    patch(tree / 'iokit/conf/files', [(IOKIT_FILES_OLD, IOKIT_FILES_NEW)])
    for name, edits in EDITS.items():
        out = tree / name
        if out.exists():
            raise SystemExit(f'{out} exists already')
        out.write_text(provenance(name, edit((donor / name).read_text(), edits, donor / name), edits))
        print('added', out)
    (tree / 'bsd/dev/kebab_wifi_net.c').write_text((tools / 'kebab_wifi_net.c').read_text())
    print('added', tree / 'bsd/dev/kebab_wifi_net.c')


if __name__ == '__main__':
    main()
