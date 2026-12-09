#!/usr/bin/env python3
"""Apple80211's RSSI_BOUNDS answered: the auto-join floor (kebab 0043, on top of 0042).

At start wifid asks APPLE80211_IOC_RSSI_BOUNDS (106, 16 bytes). IO80211.framework (Apple80211CopyValue
-> Apple80211GetWithIOCTL) sends { version 1, 0, 0, 0 } and makes the three numbers after the version
into RSSI_MIN, RSSI_MAX and RSSI_THRESHOLD. wifid's device keeps RSSI_THRESHOLD (offset 0x100 of the
device, read at 0x100051134 into the device manager's 0x80) as its auto-join threshold in dBm:
__WiFiDeviceManagerGetAutoJoinThreshold returns it for every network that is not a special case
(-70 or -65 dBm for those), and the join-candidate handler wifid gives CoreWiFi (block 0x10012897c)
refuses a candidate whose RSSI is below it with "Below minimum RSSI threshold" (POSIX error 1).

The request was refused, so the device's placeholder stayed: +7. Every candidate was below that.
iOS's own log (pulled with 0042, run 61's reboot) shows it 208 times out of 208, at -29 to -45 dBm:
the reason iOS never auto-joined, run 20 included (same refusal there).

bsd/dev/hk_apple80211.c now answers it: -100 and -10 dBm as the range, and -80 dBm as the floor,
looser than wifid's own -70/-65 for networks it already found troublesome.

usage: patch-kebab-wifi-rssi-bounds.py XNU_TREE
"""
import sys
from pathlib import Path

GET_OLD = '''	case 21:                                /* how the last join went (0: not over yet) */
		lck_mtx_lock(&apple80211_lock);
		request->req_val = (int32_t)join_result;
		lck_mtx_unlock(&apple80211_lock);
		return 0;
'''
GET_NEW = GET_OLD + '''	case 106: {                             /* kebab 0043: the signal range, and the weakest wifid auto-joins */
		/*
		 * IO80211.framework makes these RSSI_MIN, RSSI_MAX and RSSI_THRESHOLD (dBm). wifid's auto-join
		 * refuses a network heard below the threshold ("Below minimum RSSI threshold"); unanswered,
		 * it keeps a placeholder of +7, above every network there is.
		 */
		const struct {
			uint32_t version;
			int32_t minimum, maximum, threshold;
		} answer = { .version = 1, .minimum = -100, .maximum = -10, .threshold = -80 };

		return give(request, &answer, sizeof(answer));
	}
'''


def main():
    path = Path(sys.argv[1]) / 'bsd/dev/hk_apple80211.c'
    text = path.read_text()
    if 'kebab 0043' in text:
        raise SystemExit('already patched')
    if text.count(GET_OLD) != 1:
        raise SystemExit(f'{path}: expected exactly one copy of:\n{GET_OLD}')
    path.write_text(text.replace(GET_OLD, GET_NEW))
    print('patched', path)


if __name__ == '__main__':
    main()
