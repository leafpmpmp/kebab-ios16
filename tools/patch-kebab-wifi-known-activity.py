#!/usr/bin/env python3
"""WIFIKNOWN also prints the XPC activity scheduler's record (kebab 0041, on top of 0039 and 0040).

Run 60: wifid's known-networks store has never been written. wifid creates it in a "PNL migration",
the XPC activity com.apple.wifimanager.ListMigrationActivity (repeating hourly, MAINTENANCE priority,
needing class C keys). Whether that activity is registered, and whether and when it last ran, is in
the scheduler's record: /private/var/root/Library/Preferences/com.apple.xpc.activity2.plist (a
binary plist, about 64 KB on run 60). WIFIKNOWN gains it as file 4, read only, overwritten and
printed like the others (the network's name, its passphrase and the phone's addresses are blanked
first, if they are there at all). tools/kebab-wifi-known.py decodes it.

usage: patch-kebab-wifi-known-activity.py XNU_TREE
"""
import sys
from pathlib import Path

OLD = '''	"/private/var/preferences/SystemConfiguration/com.apple.wifi-private-mac-networks.plist",
};
'''
NEW = '''	"/private/var/preferences/SystemConfiguration/com.apple.wifi-private-mac-networks.plist",
	/* kebab 0041: the XPC activity scheduler's record, for wifid's ListMigrationActivity */
	"/private/var/root/Library/Preferences/com.apple.xpc.activity2.plist",
};
'''


def main():
    path = Path(sys.argv[1]) / 'bsd/dev/kebab_wifi_known.c'
    text = path.read_text()
    if 'com.apple.xpc.activity2.plist' in text:
        raise SystemExit('already patched')
    if text.count(OLD) != 1:
        raise SystemExit(f'{path}: expected exactly one copy of:\n{OLD}')
    path.write_text(text.replace(OLD, NEW))
    print('patched', path)


if __name__ == '__main__':
    main()
