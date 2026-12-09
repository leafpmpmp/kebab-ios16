#!/usr/bin/env python3
"""wifid's saved record of the networks, read on request (kebab 0039, on top of 0038).

iOS's auto-join turns the owner's network down at boot, after a loss and after a Wi-Fi toggle
(runs 26-58), although wifid's scans hear it at -27 dBm; a tap joins it. wifid's own log can't be had
(libsystem_trace takes ACTIVITY_LOG_STDERR and OS_ACTIVITY_DT_MODE only where AMFI's dyld policy
allows development variables: not for Apple's wifid on a retail build, runs 57-58). What wifid keeps
of the network -- when it was joined by the user and by the system, and anything that holds auto-join
back -- is in its saved files, which Apple's backup agent names:

  /private/var/preferences/com.apple.wifi.known-networks.plist
  /private/var/preferences/SystemConfiguration/com.apple.wifi.plist
  /private/var/preferences/SystemConfiguration/com.apple.wifi-networks.plist
  /private/var/preferences/SystemConfiguration/com.apple.wifi-private-mac-networks.plist

The console's WIFIKNOWN reads each (read only) and prints it as hex lines, "KEBAB WIFIKNOWN <n>
<offset> <hex>", for tools/kebab-wifi-known.py to decode. Before it is printed, the name and passphrase
of the network wifid last asked to join, and the phone's Wi-Fi addresses (the radio's own and the
private one of that join, raw and written out), are overwritten byte for byte ('N', 'P', 'M'), so that
a binary plist still decodes; they are kept for this alone and never printed. WIFIKNOWN is
refused until a network has been joined on this boot, and a file that is not a binary plist is not
printed (in XML the name could be in base64).

usage: patch-kebab-wifi-known.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILE = r'''/*
 * kebab 0039: wifid's saved record of the networks, read on the console's WIFIKNOWN (read only).
 *
 * Each file is printed as "KEBAB WIFIKNOWN <n> <offset> <hex>" lines (48 bytes each) for
 * tools/kebab-wifi-known.py. Before that, what must not be printed is overwritten byte for byte,
 * so that a binary plist still decodes: the name ('N') and passphrase ('P') of the network wifid
 * last asked to join (hk_apple80211.c set_join()), and the phone's Wi-Fi addresses ('M'), its
 * radio's own and the private one of that join, raw and written out. They are kept for this
 * alone and never printed. Refused until a network has been joined on this boot; a file that is
 * not a binary plist is not printed (in XML the name could be in base64).
 */
#include <kern/kalloc.h>
#include <kern/locks.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <sys/errno.h>
#include <sys/mount.h>
#include <sys/proc.h>
#include <sys/systm.h>
#include <sys/vnode.h>

#define FILE_MOST       (512u * 1024u)
#define LINE_BYTES      48u
#define FORMS           (4 + 2 * 7)

void kebab_wifi_known_secret(const uint8_t *name, unsigned name_length, const uint8_t *key, unsigned key_length,
    const uint8_t private_address[6]);
void kebab_wifi_known(void);
extern void kebab_usb_log_flush(void);
extern void kebab_wifi_net_own_address(uint8_t address[6]);

struct form {
	uint8_t bytes[128];
	uint8_t length;
	uint8_t letter;
	bool wide;      /* UTF-16BE: overwritten as 00 'N' pairs, so that it reads "NNN" */
};

static LCK_GRP_DECLARE(known_lock_group, "kebab-wifi-known");
static LCK_MTX_DECLARE(known_lock, &known_lock_group);
static uint8_t own_name[32], own_name_length, own_key[64], own_key_length, own_private[6];

static const char *const known_paths[] = {
	"/private/var/preferences/com.apple.wifi.known-networks.plist",
	"/private/var/preferences/SystemConfiguration/com.apple.wifi.plist",
	"/private/var/preferences/SystemConfiguration/com.apple.wifi-networks.plist",
	"/private/var/preferences/SystemConfiguration/com.apple.wifi-private-mac-networks.plist",
};

void
kebab_wifi_known_secret(const uint8_t *name, unsigned name_length, const uint8_t *key, unsigned key_length,
    const uint8_t private_address[6])
{
	lck_mtx_lock(&known_lock);
	memset_s(own_name, sizeof(own_name), 0, sizeof(own_name));
	memset_s(own_key, sizeof(own_key), 0, sizeof(own_key));
	own_name_length = own_key_length = 0;
	if (name_length != 0 && name_length <= sizeof(own_name)) {
		memcpy(own_name, name, name_length);
		own_name_length = (uint8_t)name_length;
	}
	if (key_length >= 8 && key_length <= sizeof(own_key)) {
		memcpy(own_key, key, key_length);
		own_key_length = (uint8_t)key_length;
	}
	memcpy(own_private, private_address, sizeof(own_private));
	lck_mtx_unlock(&known_lock);
}

/* an address in the ways it is written: raw; "0a:1b:..", in small and capital letters; "a:1b:.." (ether_ntoa); and without colons */
static unsigned
address_forms(struct form *out, const uint8_t address[6])
{
	static const char *const formats[] = {
		"%02x:%02x:%02x:%02x:%02x:%02x", "%02X:%02X:%02X:%02X:%02X:%02X", "%x:%x:%x:%x:%x:%x", "%X:%X:%X:%X:%X:%X",
		"%02x%02x%02x%02x%02x%02x", "%02X%02X%02X%02X%02X%02X",
	};
	unsigned n = 0;

	if ((address[0] | address[1] | address[2] | address[3] | address[4] | address[5]) == 0) {
		return 0;
	}
	memcpy(out[n].bytes, address, 6);
	out[n].length = 6;
	out[n++].letter = 'M';
	for (unsigned i = 0; i < sizeof(formats) / sizeof(formats[0]); i++) {
		int length = snprintf((char *)out[n].bytes, sizeof(out[n].bytes), formats[i], address[0], address[1], address[2],
		    address[3], address[4], address[5]);

		if (length > 0 && length < (int)sizeof(out[n].bytes)) {
			out[n].length = (uint8_t)length;
			out[n++].letter = 'M';
		}
	}
	return n;
}

/* text as a binary plist keeps it when it is not all ASCII: UTF-16BE (and ASCII as UTF-16BE too, to be sure); 0 if not UTF-8 */
static unsigned
wide_form(struct form *out, const uint8_t *text, unsigned length, uint8_t letter)
{
	unsigned n = 0;

	for (unsigned i = 0; i < length;) {
		uint32_t c = text[i], more = c < 0x80 ? 0 : (c & 0xe0) == 0xc0 ? 1 : (c & 0xf0) == 0xe0 ? 2 : (c & 0xf8) == 0xf0 ? 3 : 9;

		if (more == 9 || i + more >= length) {        /* (not UTF-8, or cut short) */
			return 0;
		}
		c = more == 0 ? c : c & (0x3f >> more);
		for (unsigned k = 1; k <= more; k++) {
			if ((text[i + k] & 0xc0) != 0x80) {
				return 0;
			}
			c = c << 6 | (text[i + k] & 0x3f);
		}
		i += 1 + more;
		if (c >= 0x10000) {
			c -= 0x10000;
			if (n + 4 > sizeof(out->bytes)) {
				return 0;
			}
			out->bytes[n++] = (uint8_t)(0xd8 | (c >> 18));
			out->bytes[n++] = (uint8_t)(c >> 10);
			out->bytes[n++] = (uint8_t)(0xdc | ((c >> 8) & 3));
			out->bytes[n++] = (uint8_t)c;
		} else {
			if (n + 2 > sizeof(out->bytes)) {
				return 0;
			}
			out->bytes[n++] = (uint8_t)(c >> 8);
			out->bytes[n++] = (uint8_t)c;
		}
	}
	out->length = (uint8_t)n;
	out->letter = letter;
	out->wide = true;
	return n != 0;
}

/* every copy of each form overwritten with its letter; how many of the name, the passphrase, the addresses */
static void
blank(uint8_t *data, uint32_t length, const struct form *forms, unsigned count, unsigned found[3])
{
	found[0] = found[1] = found[2] = 0;
	for (unsigned f = 0; f < count; f++) {
		for (uint32_t i = 0; forms[f].length != 0 && i + forms[f].length <= length;) {
			if (memcmp(data + i, forms[f].bytes, forms[f].length) == 0) {
				for (unsigned k = 0; k < forms[f].length; k++) {
					data[i + k] = forms[f].wide && k % 2 == 0 ? 0 : forms[f].letter;
				}
				i += forms[f].length;
				found[forms[f].letter == 'N' ? 0 : forms[f].letter == 'P' ? 1 : 2]++;
			} else {
				i++;
			}
		}
	}
}

static int
known_read(const char *path, uint8_t **out, uint32_t *size)
{
	vfs_context_t context = vfs_context_current();
	vnode_t file = NULLVP;
	struct vnode_attr attr;
	uint8_t *data = NULL;
	uint32_t length = 0;
	int error, residual = 0;

	*out = NULL;
	*size = 0;
	if ((error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &file, context)) != 0) {
		return error;
	}
	VATTR_INIT(&attr);
	VATTR_WANTED(&attr, va_data_size);
	error = vnode_isreg(file) ? vnode_getattr(file, &attr, context) : EINVAL;
	if (error == 0 && (!VATTR_IS_SUPPORTED(&attr, va_data_size) || attr.va_data_size == 0 || attr.va_data_size > FILE_MOST)) {
		error = EFBIG;
	}
	if (error == 0) {
		length = (uint32_t)attr.va_data_size;
		data = kalloc_data(length, Z_WAITOK);
		error = data == NULL ? ENOMEM : 0;
	}
	if (error == 0) {
		error = vn_rdwr(UIO_READ, file, (caddr_t)data, (int)length, 0, UIO_SYSSPACE, 0, vfs_context_ucred(context),
		    &residual, NULL);
		if (error == 0 && residual != 0) {
			error = EIO;
		}
	}
	vnode_put(file);
	if (error != 0) {
		if (data != NULL) {
			kfree_data(data, length);
		}
		return error;
	}
	*out = data;
	*size = length;
	return 0;
}

/* console WIFIKNOWN */
void
kebab_wifi_known(void)
{
	static const char hex[] = "0123456789abcdef";
	struct form *forms;
	uint8_t radio[6];
	unsigned count = 0;

	forms = kalloc_data(FORMS * sizeof(*forms), Z_WAITOK | Z_ZERO);
	if (forms == NULL) {
		printf("KEBAB WIFIKNOWN: no memory\n");
		return;
	}
	lck_mtx_lock(&known_lock);
	if (own_name_length != 0) {
		memcpy(forms[count].bytes, own_name, own_name_length);
		forms[count].length = own_name_length;
		forms[count++].letter = 'N';
		count += wide_form(&forms[count], own_name, own_name_length, 'N');
		if (own_key_length != 0) {
			memcpy(forms[count].bytes, own_key, own_key_length);
			forms[count].length = own_key_length;
			forms[count++].letter = 'P';
			count += wide_form(&forms[count], own_key, own_key_length, 'P');
		}
		count += address_forms(&forms[count], own_private);
	}
	lck_mtx_unlock(&known_lock);
	if (count == 0) {
		printf("KEBAB WIFIKNOWN: refused: no network has been joined on this boot, so its name could not be kept out; "
		    "join it, then ask again\n");
		kfree_data(forms, FORMS * sizeof(*forms));
		return;
	}
	kebab_wifi_net_own_address(radio);
	count += address_forms(&forms[count], radio);
	memset_s(radio, sizeof(radio), 0, sizeof(radio));
	for (unsigned n = 0; n < sizeof(known_paths) / sizeof(known_paths[0]); n++) {
		uint8_t *data;
		uint32_t length;
		unsigned found[3];
		int error = known_read(known_paths[n], &data, &length);

		if (error != 0) {
			printf("KEBAB WIFIKNOWN: file %u %s: not read, error %d\n", n, known_paths[n], error);
			continue;
		}
		if (length < 8 || memcmp(data, "bplist00", 8) != 0) {
			printf("KEBAB WIFIKNOWN: file %u %s: %u bytes, not a binary plist: not printed\n", n, known_paths[n], length);
			memset_s(data, length, 0, length);
			kfree_data(data, length);
			continue;
		}
		blank(data, length, forms, count, found);
		printf("KEBAB WIFIKNOWN: file %u %s: %u bytes; overwritten: the network's name %u times, its passphrase %u times, "
		    "the phone's addresses %u times\n", n, known_paths[n], length, found[0], found[1], found[2]);
		for (uint32_t offset = 0; offset < length; offset += LINE_BYTES) {
			char line[LINE_BYTES * 2 + 1];
			uint32_t most = length - offset < LINE_BYTES ? length - offset : LINE_BYTES;

			for (uint32_t i = 0; i < most; i++) {
				line[2 * i] = hex[data[offset + i] >> 4];
				line[2 * i + 1] = hex[data[offset + i] & 15];
			}
			line[2 * most] = 0;
			printf("KEBAB WIFIKNOWN %u %u %s\n", n, offset, line);
			if ((offset / LINE_BYTES) % 32 == 31) {
				kebab_usb_log_flush();
			}
		}
		printf("KEBAB WIFIKNOWN: file %u: end\n", n);
		kebab_usb_log_flush();
		memset_s(data, length, 0, length);
		kfree_data(data, length);
	}
	memset_s(forms, FORMS * sizeof(*forms), 0, FORMS * sizeof(*forms));
	kfree_data(forms, FORMS * sizeof(*forms));
	printf("KEBAB WIFIKNOWN: end\n");
}
'''

JOIN_DECL_OLD = '''static LCK_GRP_DECLARE(apple80211_lock_group, "hk-apple80211");
'''
JOIN_DECL_NEW = '''void kebab_wifi_known_secret(const uint8_t *name, unsigned name_length, const uint8_t *key, unsigned key_length,
    const uint8_t private_address[6]);  /* kebab 0039 */
''' + JOIN_DECL_OLD

JOIN_OLD = '''	lck_mtx_lock(&apple80211_lock);
	join_result = 0;
	lck_mtx_unlock(&apple80211_lock);
	error = hk_sta_ask_join(what);
'''
JOIN_NEW = '''	/* kebab 0039: kept out of what WIFIKNOWN prints (bsd/dev/kebab_wifi_known.c), never printed */
	kebab_wifi_known_secret(what->ssid, what->ssid_length, what->passphrase, what->passphrase_length, what->address);
''' + JOIN_OLD

FILES_OLD = '''bsd/kern/kebab_b_file_lifecycle.c			standard
'''
FILES_NEW = FILES_OLD + '''bsd/dev/kebab_wifi_known.c			standard
'''

NET_OLD = '''void
lx_os_net_link(int up)
'''
NET_NEW = '''/* kebab 0039: the radio's own address, for WIFIKNOWN to keep out of what it prints (zeros before there is one) */
void kebab_wifi_net_own_address(uint8_t address[6]);
void
kebab_wifi_net_own_address(uint8_t address[6])
{
	memcpy(address, lx_link.address, 6);
}

''' + NET_OLD

USB_EDITS = [
    ('#define UD_WIFI_LOSS 104u   /* kebab 0037 */\n',
     '#define UD_WIFI_LOSS 104u   /* kebab 0037 */\n'
     '#define UD_WIFI_KNOWN 105u   /* kebab 0039 */\n'),
    ('extern void kebab_lx_lose(void);   /* kebab 0037 */\n',
     'extern void kebab_lx_lose(void);   /* kebab 0037 */\n'
     'extern void kebab_wifi_known(void);   /* kebab 0039 */\n'),
    ('''		if (ud_command_seen(buf, received, "WIFILOSS\\n", sizeof("WIFILOSS\\n") - 1)) {
			return UD_WIFI_LOSS;          /* kebab 0037 */
		}
''',
     '''		if (ud_command_seen(buf, received, "WIFILOSS\\n", sizeof("WIFILOSS\\n") - 1)) {
			return UD_WIFI_LOSS;          /* kebab 0037 */
		}
		if (ud_command_seen(buf, received, "WIFIKNOWN\\n", sizeof("WIFIKNOWN\\n") - 1)) {
			return UD_WIFI_KNOWN;         /* kebab 0039 */
		}
'''),
    ('''	} else if (command == UD_WIFI_LOSS) {    /* kebab 0037 */
		kebab_lx_lose();
''',
     '''	} else if (command == UD_WIFI_LOSS) {    /* kebab 0037 */
		kebab_lx_lose();
	} else if (command == UD_WIFI_KNOWN) {   /* kebab 0039 */
		kebab_wifi_known();
		kebab_usb_log_flush();
'''),
]


def edit(path, pairs):
    text = path.read_text()
    for old, new in pairs:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    root = Path(sys.argv[1])
    new = root / 'bsd/dev/kebab_wifi_known.c'
    if new.exists():
        raise SystemExit('already patched')
    edit(root / 'bsd/dev/hk_apple80211.c', [(JOIN_DECL_OLD, JOIN_DECL_NEW), (JOIN_OLD, JOIN_NEW)])
    edit(root / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    edit(root / 'bsd/dev/kebab_wifi_net.c', [(NET_OLD, NET_NEW)])
    edit(root / 'bsd/dev/kebab_usb.c', USB_EDITS)
    new.write_text(NEW_FILE)
    print('wrote', new)


if __name__ == '__main__':
    main()
