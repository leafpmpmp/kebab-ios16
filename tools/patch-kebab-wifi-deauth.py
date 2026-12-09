#!/usr/bin/env python3
"""Apple80211's DEAUTH answered: why the last network was lost (kebab 0038, on top of 0037).

After a link-down event wifid asks APPLE80211_IOC_DEAUTH (29, 16 bytes: version, the 802.11 reason,
the access point's address). It was refused, and wifid then only scanned: it did not join the
network again by itself (runs 20 and 54). bsd/dev/hk_apple80211.c now answers it: the address of
the access point last joined (kept when the link comes up; never printed), and the reason as the
station gave it, in 802.11 terms: 3 (we left) for a link taken down on wifid's request, 4 (inactivity)
for a network whose beacons stopped (ETIMEDOUT, and the console's WIFILOSS), 1 (unspecified)
otherwise -- the runtime passes an errno, not the access point's own reason code.

usage: patch-kebab-wifi-deauth.py XNU_TREE
"""
import sys
from pathlib import Path

STATE_OLD = '''static unsigned room_least = ~0u, elements_cut; /* the least room for elements a scan's result was given, and how often it was short */
'''
STATE_NEW = STATE_OLD + '''static uint8_t deauth_address[6];             /* kebab 0038: the access point last joined (never printed) ... */
static uint32_t deauth_reason;                  /* ... and why it was last left, in 802.11 terms (DEAUTH, 29) */
'''

GET_OLD = '''		kfree_data(bss, sizeof(*bss));
		return error;
	}
	default:
		break;
	}

	/* the rest is about the network joined, and there is none unless the station says so */
'''
GET_NEW = '''		kfree_data(bss, sizeof(*bss));
		return error;
	}
	case 29: {                              /* kebab 0038: why the last network was left, and its access point */
		struct {
			uint32_t version, reason;
			uint8_t address[6], unused[2];
		} answer = { .version = 1 };

		lck_mtx_lock(&apple80211_lock);
		answer.reason = deauth_reason;
		memcpy(answer.address, deauth_address, sizeof(answer.address));
		lck_mtx_unlock(&apple80211_lock);
		error = give(request, &answer, sizeof(answer));
		bzero(&answer, sizeof(answer));
		return error;
	}
	default:
		break;
	}

	/* the rest is about the network joined, and there is none unless the station says so */
'''

EVENT_OLD = '''		if (state != NULL) {
			hk_sta_state(state);
			link.rssi = status == 1 ? state->bss.rssi : 0;
			kfree_data(state, sizeof(*state));
		}
'''
EVENT_NEW = '''		if (state != NULL) {
			hk_sta_state(state);
			link.rssi = status == 1 ? state->bss.rssi : 0;
			if (status == 1 && state->phase == HK_STA_JOINED) {
				lck_mtx_lock(&apple80211_lock);
				memcpy(deauth_address, state->bss.bssid, sizeof(deauth_address));
				lck_mtx_unlock(&apple80211_lock);
			}
			bzero(state, sizeof(*state));
			kfree_data(state, sizeof(*state));
		}
		if (status != 1) {              /* kebab 0038: 3 we left, 4 its beacons stopped, 1 otherwise */
			lck_mtx_lock(&apple80211_lock);
			deauth_reason = status == 0 ? 3 : status == ETIMEDOUT ? 4 : 1;
			lck_mtx_unlock(&apple80211_lock);
		}
'''


def main():
    path = Path(sys.argv[1]) / 'bsd/dev/hk_apple80211.c'
    text = path.read_text()
    if 'deauth_reason' in text:
        raise SystemExit('already patched')
    for old, new in [(STATE_OLD, STATE_NEW), (GET_OLD, GET_NEW), (EVENT_OLD, EVENT_NEW)]:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
