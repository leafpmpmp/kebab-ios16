#!/usr/bin/env python3
"""The radio's address where MobileGestalt looks for it (kebab 0044, on top of 0043).

wifid crashed whenever it went to join a network it had joined before (run 63's auto-join, run 64's
taps): "-[__NSDictionaryM __setObject:forKey:]: object cannot be nil (key: PRIVATE_MAC_ADDRESS_VALUE)",
an uncaught exception in its ASSOC request, before any ASSOCIATE reached the driver.

__WiFiManagerUpdatePrivateMac (from __WiFiManagerWillAssociateCallback, 0x100092354) has branches that
put the hardware address into the join's PRIVATE_MAC_ADDRESS_VALUE and PRIVATE_MAC_ADDRESS_IN_USE
without a test (0x1000930d0, 0x100093164): the WiFiManager's 0x1e0, which its creation fills from
MGCopyAnswer("WifiAddressData") (0x100062da4). That answer was always NULL here (About shows the
Wi-Fi address as "N/A"), so the first network that takes one of those branches kills wifid.

MobileGestalt's WifiAddressData (libMobileGestalt 0x19c5716e8) reads, in turn: syscfg WMac (when a
capability says so); IODeviceTree:/chosen "mac-address-wifi0"; "local-mac-address" of a device-tree
node named sdio, wlan or marconi-wifi. Our ADT has none of them. The cache it keeps has no entry for
the key (checked in the cache captured on run 47), so it asks each time.

iokit/Kernel/HKWLAN.cpp now sets /chosen's "mac-address-wifi0" in the registry when the radio's
interface is made (before wifid starts): the radio's own address, as the controller's IOMACAddress
already has it. The address isn't logged.

bsd/dev/kebab_wifi_known.c: wifid can now log that address, so the log reader (0042) and WIFIKNOWN
also overwrite an address as Foundation prints 6 bytes ("<0a1b2c3d 4e5f>", in small and capital
letters), for the radio's address and the private one.

usage: patch-kebab-wifi-address.py XNU_TREE
"""
import sys
from pathlib import Path

HKWLAN_EDITS = [
    ('#include <IOKit/IOLib.h>\n',
     '#include <IOKit/IODeviceTreeSupport.h>   /* kebab 0044 */\n#include <IOKit/IOLib.h>\n'),
    ('''	if ((mac = OSData::withBytes(address, 6)) != NULL) {
		controller->setProperty("IOMACAddress", mac);
		mac->release();
	}
''', '''	if ((mac = OSData::withBytes(address, 6)) != NULL) {
		controller->setProperty("IOMACAddress", mac);
		mac->release();
	}
	/*
	 * kebab 0044: MobileGestalt's WifiAddressData reads /chosen's mac-address-wifi0 (iBoot puts it
	 * there from syscfg). Without it wifid's hardware address is NULL, and its join of a known
	 * network dies putting that into PRIVATE_MAC_ADDRESS_VALUE.
	 */
	{
		IORegistryEntry * chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane);

		if (chosen != NULL) {
			if ((mac = OSData::withBytes(address, 6)) != NULL) {
				chosen->setProperty("mac-address-wifi0", mac);
				mac->release();
			}
			chosen->release();
		} else {
			IOLog("HKWLAN: no /chosen, so MobileGestalt has no Wi-Fi address\\n");
		}
	}
'''),
]

KNOWN_EDITS = [
    ('#define FORMS           (4 + 2 * 3 + 2 * 7)   /* kebab 0042: and the name and passphrase as hex text, 3 ways each */\n',
     '#define FORMS           (4 + 2 * 3 + 2 * 9)   /* kebab 0042: and the name and passphrase as hex text, 3 ways each; 0044: 9 per address */\n'),
    ('''/* an address in the ways it is written: raw; "0a:1b:..", in small and capital letters; "a:1b:.." (ether_ntoa); and without colons */
''', '''/*
 * an address in the ways it is written: raw; "0a:1b:..", in small and capital letters; "a:1b:.." (ether_ntoa); without colons;
 * and as Foundation prints 6 bytes, "0a1b2c3d 4e5f" (kebab 0044)
 */
'''),
    ('''		"%02x%02x%02x%02x%02x%02x", "%02X%02X%02X%02X%02X%02X",
	};
''', '''		"%02x%02x%02x%02x%02x%02x", "%02X%02X%02X%02X%02X%02X",
		"%02x%02x%02x%02x %02x%02x", "%02X%02X%02X%02X %02X%02X",
	};
'''),
]


def edit(path, edits):
    text = path.read_text()
    if 'kebab 0044' in text:
        raise SystemExit(f'{path}: already patched')
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree = Path(sys.argv[1])
    edit(tree / 'iokit/Kernel/HKWLAN.cpp', HKWLAN_EDITS)
    edit(tree / 'bsd/dev/kebab_wifi_known.c', KNOWN_EDITS)


if __name__ == '__main__':
    main()
