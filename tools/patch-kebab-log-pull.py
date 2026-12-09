#!/usr/bin/env python3
"""iOS's own logs read off the phone, on request (kebab 0042, on top of 0039-0041).

Run 61: the auto-join refusal is wifid's __WiFiDeviceManagerKnownNetworkSuitabilityCheck behind
CoreWiFi's allow callback, and which of its reasons fires is only in wifid's log. logd keeps
Default-level lines in /private/var/db/diagnostics (Persist/*.tracev3), and the format strings in
/private/var/db/uuidtext. Two console commands, read only:

  LOGLS                              the two folders listed (names, sizes, times; nothing read)
  LOGGET <offset> <length> <path>    one file under them, as base64 lines:
      KEBAB LOG: <path>: ...                          (the start)
      KEBAB LOG <offset> <base64 of 96 bytes>         (offsets count what is sent)
      KEBAB LOG: end <path>: ... crc32 XXXXXXXX ...   (the end)
    <length> 0: to the end. tools/kebab-log-pull.py puts the file back together.

What must not be printed is overwritten first, as WIFIKNOWN does (kebab_wifi_known.c, which gains
kebab_wifi_known_forms_make/blank/free for this): the name and passphrase of the network joined on
this boot and the phone's Wi-Fi addresses. LOGGET is refused until a network has been joined. In a
.tracev3 file most text is LZ4-compressed, where nothing could be found, so each compressed chunk set
is unpacked, overwritten and sent unpacked (a "bv4-" block, which logd's format allows): what is sent
is longer than the file. A log file that cannot be followed chunk by chunk is not sent past that point.

The console ring (16 KB) drops a line when it is full or another CPU is writing, so the lines go
through kebab_usb_log_whole(), new in kebab_usb.c, which waits for room instead.

usage: patch-kebab-log-pull.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILE = r'''/*
 * kebab 0042: iOS's own logs, read on the console (read only).
 *
 * Run 61: the auto-join refusal is wifid's __WiFiDeviceManagerKnownNetworkSuitabilityCheck behind
 * CoreWiFi's allow callback, and which of its reasons fires is only in wifid's log. logd keeps
 * Default-level lines in /private/var/db/diagnostics, their format strings in /private/var/db/uuidtext.
 *
 * LOGLS: the two folders listed, one level down (names, sizes, times; nothing read).
 * LOGGET <offset> <length> <path>: one file under them, from <offset> for <length> bytes of what is
 * sent (0: to its end), as "KEBAB LOG <offset> <base64 of 96 bytes>" lines between a start and an end
 * line (with a CRC-32 of what was sent), for tools/kebab-log-pull.py.
 *
 * What must not be printed is overwritten first, as for WIFIKNOWN (kebab_wifi_known.c): the name and
 * passphrase of the network joined on this boot and the phone's Wi-Fi addresses; LOGGET is refused
 * until a network has been joined. In a .tracev3 file most text is LZ4-compressed, where nothing could
 * be found, so each compressed chunk set is unpacked, overwritten and sent unpacked ("bv4-"): what is
 * sent is longer than the file, and offsets count what is sent. A log file that cannot be followed
 * chunk by chunk is not sent past that point.
 */
#include <sys/param.h>
#include <sys/types.h>
#include <sys/errno.h>
#include <sys/fcntl.h>
#include <sys/proc.h>
#include <sys/vnode.h>
#include <sys/vnode_internal.h>
#include <sys/mount.h>
#include <sys/uio.h>
#include <sys/uio_internal.h>
#include <sys/dirent.h>
#include <sys/systm.h>
#include <kern/kalloc.h>
#include <libkern/libkern.h>
#include <stdarg.h>

#define DIRBUF          8192u
#define DIRENT_MIN      ((uint32_t)offsetof(struct dirent, d_name))
#define ENTRIES_MOST    4000u
#define PATH_MOST       160u
#define LINE_BYTES      96u
#define RAW_BLOCK       (1024u * 1024u)
#define RAW_EDGE        256u            /* more than the longest form overwritten (128 bytes) */
#define CHUNK_MOST      (16u * 1024u * 1024u)
#define TAG_HEADER      0x1000u
#define TAG_CHUNKSET    0x600du

void kebab_log_pull_arm(const char *text, uint32_t length);
void kebab_log_list(void);
void kebab_log_get(void);
extern void kebab_usb_log_flush(void);
extern void kebab_usb_log_whole(const char *buf, size_t len);
extern void *kebab_wifi_known_forms_make(unsigned *count);
extern void kebab_wifi_known_forms_blank(const void *forms, unsigned count, uint8_t *data, uint32_t length,
    unsigned found[3]);
extern void kebab_wifi_known_forms_free(void *forms);

static const char *const roots[] = { "/private/var/db/diagnostics/", "/private/var/db/uuidtext/" };

/* the request, copied out of the console's buffer by kebab_log_pull_arm() */
static char asked_path[PATH_MOST];
static uint64_t asked_offset, asked_length;
static const char *asked_wrong;

/* ---- what is said ---- */

static void
say(const char *format, ...)
{
	char text[320];
	va_list ap;
	int length;

	va_start(ap, format);
	length = vsnprintf(text, sizeof(text), format, ap);
	va_end(ap);
	if (length > 0) {
		kebab_usb_log_whole(text, (size_t)length < sizeof(text) ? (size_t)length : sizeof(text) - 1);
	}
}

/* ---- the request ---- */

static bool
number(const char **p, const char *end, uint64_t *out)
{
	uint64_t v = 0;
	const char *s = *p;

	if (s >= end || *s < '0' || *s > '9') {
		return false;
	}
	while (s < end && *s >= '0' && *s <= '9') {
		if (v > ((~0ull) - 9) / 10) {
			return false;
		}
		v = v * 10 + (uint64_t)(*s++ - '0');
	}
	*p = s;
	*out = v;
	return true;
}

/* "<offset> <length> <path>\n": numbers, then a path under one of the two folders, plain characters only */
void
kebab_log_pull_arm(const char *text, uint32_t length)
{
	const char *p = text, *end = text, *path;
	uint32_t path_length;
	bool under = false;

	asked_wrong = NULL;
	asked_path[0] = 0;
	while ((uint32_t)(end - text) < length && *end != '\n') {
		end++;
	}
	if ((uint32_t)(end - text) >= length) {
		asked_wrong = "no end of line";
		return;
	}
	if (!number(&p, end, &asked_offset) || p >= end || *p++ != ' ' || !number(&p, end, &asked_length) || p >= end ||
	    *p++ != ' ') {
		asked_wrong = "not \"LOGGET <offset> <length> <path>\"";
		return;
	}
	path = p;
	path_length = (uint32_t)(end - path);
	if (path_length == 0 || path_length >= PATH_MOST) {
		asked_wrong = "the path is empty or too long";
		return;
	}
	for (uint32_t i = 0; i < path_length; i++) {
		char c = path[i];

		if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_' ||
		    c == '-' || c == '/')) {
			asked_wrong = "the path has a character other than letters, digits, '.', '_', '-' and '/'";
			return;
		}
		if ((c == '.' && i + 1 < path_length && path[i + 1] == '.') || (c == '/' && i + 1 < path_length &&
		    path[i + 1] == '/')) {
			asked_wrong = "the path has \"..\" or \"//\"";
			return;
		}
	}
	for (unsigned r = 0; r < sizeof(roots) / sizeof(roots[0]); r++) {
		size_t n = strlen(roots[r]);

		if (path_length > n && memcmp(path, roots[r], n) == 0) {
			under = true;
		}
	}
	if (!under) {
		asked_wrong = "the path is not under /private/var/db/diagnostics/ or /private/var/db/uuidtext/";
		return;
	}
	memcpy(asked_path, path, path_length);
	asked_path[path_length] = 0;
}

/* ---- the listing ---- */

static void
entry_report(const char *path, bool *folder)
{
	vfs_context_t context = vfs_context_current();
	vnode_t vp = NULLVP;
	struct vnode_attr va;
	int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, context);

	*folder = false;
	if (error != 0) {
		say("KEBAB LOGLS %s: not there, error %d\n", path, error);
		return;
	}
	VATTR_INIT(&va);
	VATTR_WANTED(&va, va_data_size);
	VATTR_WANTED(&va, va_modify_time);
	error = vnode_getattr(vp, &va, context);
	*folder = vnode_isdir(vp);
	say("KEBAB LOGLS %s %s size %llu modified %ld\n", path, *folder ? "folder" : vnode_isreg(vp) ? "file" : "other",
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_data_size) ? (unsigned long long)va.va_data_size : 0ull,
	    error == 0 && VATTR_IS_SUPPORTED(&va, va_modify_time) ? (long)va.va_modify_time.tv_sec : -1l);
	vnode_put(vp);
}

/* each entry of a folder; one level further down when deeper is set; quiet: only how many */
static int
folder_list(const char *folder, bool deeper, bool quiet)
{
	vfs_context_t context = vfs_context_current();
	vnode_t dvp = NULLVP;
	uio_t auio = NULL;
	char *buf = NULL, *path = NULL;
	off_t offset = 0;
	int error, eofflag = 0, opened = 0;
	unsigned entries = 0;

	if ((error = vnode_lookup(folder, VNODE_LOOKUP_NOFOLLOW, &dvp, context)) != 0) {
		return error;
	}
	if (!vnode_isdir(dvp)) {
		vnode_put(dvp);
		return ENOTDIR;
	}
	if ((error = VNOP_OPEN(dvp, FREAD, context)) != 0) {
		vnode_put(dvp);
		return error;
	}
	opened = 1;
	buf = kalloc_data(DIRBUF, Z_WAITOK);
	path = kalloc_data(MAXPATHLEN, Z_WAITOK);
	auio = uio_create(1, 0, UIO_SYSSPACE, UIO_READ);
	if (buf == NULL || path == NULL || auio == NULL) {
		error = ENOMEM;
		goto out;
	}
	while (!eofflag && entries < ENTRIES_MOST) {
		uint32_t used, pos = 0;
		int count = 0;

		uio_reset(auio, offset, UIO_SYSSPACE, UIO_READ);
		if (uio_addiov(auio, (uintptr_t)buf, DIRBUF) != 0) {
			error = EINVAL;
			goto out;
		}
		if ((error = VNOP_READDIR(dvp, auio, 0, &eofflag, &count, context)) != 0) {
			goto out;
		}
		if (uio_resid(auio) < 0 || uio_resid(auio) > DIRBUF) {
			error = EIO;
			goto out;
		}
		used = DIRBUF - (uint32_t)uio_resid(auio);
		offset = uio_offset(auio);
		if (used == 0) {
			break;
		}
		while (pos < used && entries < ENTRIES_MOST) {
			struct dirent *dp;
			uint32_t reclen;

			if (used - pos < DIRENT_MIN) {
				error = EIO;
				goto out;
			}
			dp = (struct dirent *)(void *)(buf + pos);
			reclen = dp->d_reclen;
			if (reclen < DIRENT_MIN || reclen > used - pos) {
				error = EIO;
				goto out;
			}
			if (dp->d_ino != 0 && dp->d_namlen > 0 && (uint32_t)dp->d_namlen + 1 <= reclen - DIRENT_MIN &&
			    dp->d_namlen < 256) {
				char name[256];

				memcpy(name, dp->d_name, dp->d_namlen);
				name[dp->d_namlen] = 0;
				if (strcmp(name, ".") != 0 && strcmp(name, "..") != 0) {
					bool is_folder = false;

					snprintf(path, MAXPATHLEN, "%s/%s", folder, name);
					if (!quiet) {
						entry_report(path, &is_folder);
					}
					if (is_folder && deeper) {
						int inner = folder_list(path, false, false);

						if (inner != 0) {
							say("KEBAB LOGLS %s: not listed, error %d\n", path, inner);
						}
					}
					entries++;
				}
			}
			pos += reclen;
		}
		kebab_usb_log_flush();
	}
	say("KEBAB LOGLS %s: %u entries%s\n", folder, entries, entries >= ENTRIES_MOST ? " (no more are listed)" : "");
out:
	if (opened) {
		(void)VNOP_CLOSE(dvp, FREAD, context);
	}
	if (auio != NULL) {
		uio_free(auio);
	}
	if (buf != NULL) {
		kfree_data(buf, DIRBUF);
	}
	if (path != NULL) {
		kfree_data(path, MAXPATHLEN);
	}
	vnode_put(dvp);
	return error;
}

/* console LOGLS */
void
kebab_log_list(void)
{
	static const struct {
		const char *folder;
		bool deeper, quiet;
	} folders[] = {
		{ "/private/var/db/diagnostics", true, false },
		{ "/private/var/db/uuidtext", false, true },
		{ "/private/var/db/uuidtext/dsc", false, false },
	};

	for (unsigned i = 0; i < sizeof(folders) / sizeof(folders[0]); i++) {
		int error = folder_list(folders[i].folder, folders[i].deeper, folders[i].quiet);

		if (error != 0) {
			say("KEBAB LOGLS %s: not listed, error %d\n", folders[i].folder, error);
		}
		kebab_usb_log_flush();
	}
	say("KEBAB LOGLS: end\n");
}

/* ---- what is sent: a stream of bytes, the asked part of it printed ---- */

struct sent {
	uint64_t at;                    /* bytes of the stream so far */
	uint64_t from, to;              /* the part printed */
	uint64_t lines;
	uint32_t crc;
	uint32_t used;                  /* in line[] */
	uint8_t line[LINE_BYTES];
};

static uint32_t crc_table[256];

static void
crc_make(void)
{
	for (uint32_t n = 0; n < 256; n++) {
		uint32_t c = n;

		for (int k = 0; k < 8; k++) {
			c = c & 1 ? 0xedb88320u ^ (c >> 1) : c >> 1;
		}
		crc_table[n] = c;
	}
}

static void
line_out(struct sent *s)
{
	static const char letters[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	char text[32 + LINE_BYTES / 3 * 4 + 8];
	int n = snprintf(text, sizeof(text), "KEBAB LOG %llu ", (unsigned long long)(s->at - s->used));

	for (uint32_t i = 0; i < s->used; i += 3) {
		uint32_t left = s->used - i, v = (uint32_t)s->line[i] << 16 | (left > 1 ? (uint32_t)s->line[i + 1] << 8 : 0) |
		    (left > 2 ? s->line[i + 2] : 0);

		text[n++] = letters[v >> 18];
		text[n++] = letters[(v >> 12) & 63];
		text[n++] = left > 1 ? letters[(v >> 6) & 63] : '=';
		text[n++] = left > 2 ? letters[v & 63] : '=';
	}
	text[n++] = '\n';
	kebab_usb_log_whole(text, (size_t)n);
	if (++s->lines % 64 == 0) {
		kebab_usb_log_flush();
	}
	memset(s->line, 0, sizeof(s->line));
	s->used = 0;
}

static void
send_bytes(struct sent *s, const uint8_t *data, uint64_t length)
{
	for (uint64_t i = 0; i < length; i++) {
		if (s->at >= s->from && s->at < s->to) {
			s->crc = crc_table[(s->crc ^ data[i]) & 0xff] ^ (s->crc >> 8);
			s->line[s->used++] = data[i];
			s->at++;
			if (s->used == LINE_BYTES) {
				line_out(s);
			}
		} else {
			s->at++;
		}
	}
}

static void
send_zeros(struct sent *s, uint32_t length)
{
	static const uint8_t zeros[8];

	while (length > 0) {
		uint32_t n = length < sizeof(zeros) ? length : sizeof(zeros);

		send_bytes(s, zeros, n);
		length -= n;
	}
}

static void
send_u32(struct sent *s, uint32_t v)
{
	uint8_t b[4] = { (uint8_t)v, (uint8_t)(v >> 8), (uint8_t)(v >> 16), (uint8_t)(v >> 24) };

	send_bytes(s, b, sizeof(b));
}

/* ---- the file ---- */

struct counts {
	unsigned found[3];
	unsigned chunks, unpacked;
	uint64_t unpacked_bytes;
};

static void
blank(const void *forms, unsigned count, uint8_t *data, uint32_t length, struct counts *c)
{
	unsigned found[3];

	kebab_wifi_known_forms_blank(forms, count, data, length, found);
	for (int i = 0; i < 3; i++) {
		c->found[i] += found[i];
	}
}

static int
file_read(vnode_t vp, uint64_t offset, uint8_t *buf, uint32_t length, vfs_context_t context)
{
	int residual = 0, error;

	error = vn_rdwr(UIO_READ, vp, (caddr_t)buf, (int)length, (off_t)offset, UIO_SYSSPACE, 0, vfs_context_ucred(context),
	    &residual, NULL);
	return error != 0 ? error : residual != 0 ? EIO : 0;
}

static uint32_t
le32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* an LZ4 block, exactly dst_length bytes out of it, or EINVAL */
static int
lz4_block(const uint8_t *src, uint32_t src_length, uint8_t *dst, uint32_t dst_length)
{
	uint32_t s = 0, d = 0;

	while (s < src_length) {
		uint32_t token = src[s++], literals = token >> 4, match = token & 15, more, offset;

		if (literals == 15) {
			do {
				if (s >= src_length) {
					return EINVAL;
				}
				more = src[s++];
				literals += more;
			} while (more == 255 && literals <= dst_length);
		}
		if (literals > src_length - s || literals > dst_length - d) {
			return EINVAL;
		}
		memcpy(dst + d, src + s, literals);
		s += literals;
		d += literals;
		if (s == src_length) {
			break;                  /* the last sequence: literals only */
		}
		if (src_length - s < 2) {
			return EINVAL;
		}
		offset = (uint32_t)src[s] | (uint32_t)src[s + 1] << 8;
		s += 2;
		if (offset == 0 || offset > d) {
			return EINVAL;
		}
		if (match == 15) {
			do {
				if (s >= src_length) {
					return EINVAL;
				}
				more = src[s++];
				match += more;
			} while (more == 255 && match <= dst_length);
		}
		match += 4;
		if (match > dst_length - d) {
			return EINVAL;
		}
		for (uint32_t i = 0; i < match; i++, d++) {
			dst[d] = dst[d - offset];
		}
	}
	return d == dst_length ? 0 : EINVAL;
}

/* a chunk set's blocks ("bv41" compressed, "bv4-" not, then "bv4$") unpacked into one buffer */
static int
unpack(const uint8_t *data, uint64_t length, uint8_t **out, uint32_t *out_length)
{
	uint64_t total = 0, pos = 0;
	uint8_t *buf;
	bool ended = false;

	*out = NULL;
	*out_length = 0;
	while (pos + 4 <= length) {
		if (memcmp(data + pos, "bv4$", 4) == 0) {
			ended = true;
			break;
		} else if (memcmp(data + pos, "bv41", 4) == 0 && pos + 12 <= length) {
			uint32_t decoded = le32(data + pos + 4), encoded = le32(data + pos + 8);

			if (encoded > length - pos - 12) {
				return EINVAL;
			}
			total += decoded;
			pos += 12 + (uint64_t)encoded;
		} else if (memcmp(data + pos, "bv4-", 4) == 0 && pos + 8 <= length) {
			uint32_t plain = le32(data + pos + 4);

			if (plain > length - pos - 8) {
				return EINVAL;
			}
			total += plain;
			pos += 8 + (uint64_t)plain;
		} else {
			return EINVAL;
		}
		if (total > CHUNK_MOST) {
			return EFBIG;
		}
	}
	if (!ended || total == 0) {
		return EINVAL;
	}
	if ((buf = kalloc_data((vm_size_t)total, Z_WAITOK)) == NULL) {
		return ENOMEM;
	}
	for (uint64_t p = 0, d = 0; memcmp(data + p, "bv4$", 4) != 0;) {
		if (data[p + 3] == '1') {
			uint32_t decoded = le32(data + p + 4), encoded = le32(data + p + 8);

			if (lz4_block(data + p + 12, encoded, buf + d, decoded) != 0) {
				kfree_data(buf, (vm_size_t)total);
				return EINVAL;
			}
			d += decoded;
			p += 12 + (uint64_t)encoded;
		} else {
			uint32_t plain = le32(data + p + 4);

			memcpy(buf + d, data + p + 8, plain);
			d += plain;
			p += 8 + (uint64_t)plain;
		}
	}
	*out = buf;
	*out_length = (uint32_t)total;
	return 0;
}

/* a .tracev3 file chunk by chunk; the reason it stopped early, or NULL */
static const char *
send_log(vnode_t vp, uint64_t size, struct sent *s, const void *forms, unsigned count, struct counts *c,
    vfs_context_t context)
{
	uint64_t pos = 0;

	while (pos < size) {
		uint8_t header[16], *data;
		uint64_t length;
		uint32_t tag, pad;

		if (size - pos < sizeof(header)) {
			return "the file ends inside a chunk's header (it is being written)";
		}
		if (file_read(vp, pos, header, sizeof(header), context) != 0) {
			return "a chunk's header could not be read";
		}
		tag = le32(header);
		length = (uint64_t)le32(header + 8) | (uint64_t)le32(header + 12) << 32;
		if (pos == 0 && tag != TAG_HEADER) {
			return "the first chunk is not a header chunk: not a log file";
		}
		if (length > CHUNK_MOST) {
			return "a chunk is larger than 16 MB";
		}
		if (length > size - pos - sizeof(header)) {
			return "the file ends inside a chunk (it is being written)";
		}
		pad = (uint32_t)((8 - length % 8) % 8);
		if ((data = kalloc_data(length == 0 ? 1 : (vm_size_t)length, Z_WAITOK)) == NULL) {
			return "no memory";
		}
		if (length != 0 && file_read(vp, pos + sizeof(header), data, (uint32_t)length, context) != 0) {
			kfree_data(data, length == 0 ? 1 : (vm_size_t)length);
			return "a chunk could not be read";
		}
		c->chunks++;
		if (tag == TAG_CHUNKSET) {
			uint8_t *plain;
			uint32_t plain_length, new_length;
			int error = unpack(data, length, &plain, &plain_length);

			kfree_data(data, length == 0 ? 1 : (vm_size_t)length);
			if (error != 0) {
				return error == EFBIG ? "a chunk set unpacks to more than 16 MB" : error == ENOMEM ? "no memory" :
				       "a chunk set could not be unpacked";
			}
			blank(forms, count, plain, plain_length, c);
			c->unpacked++;
			c->unpacked_bytes += plain_length;
			new_length = 4 + 4 + plain_length + 4;
			send_bytes(s, header, 8);
			send_u32(s, new_length);
			send_u32(s, 0);
			send_bytes(s, (const uint8_t *)"bv4-", 4);
			send_u32(s, plain_length);
			send_bytes(s, plain, plain_length);
			send_bytes(s, (const uint8_t *)"bv4$", 4);
			send_zeros(s, (8 - new_length % 8) % 8);
			memset(plain, 0, plain_length);
			kfree_data(plain, plain_length);
		} else {
			blank(forms, count, data, (uint32_t)length, c);
			send_bytes(s, header, sizeof(header));
			send_bytes(s, data, length);
			send_zeros(s, pad);
			memset(data, 0, (size_t)length);
			kfree_data(data, length == 0 ? 1 : (vm_size_t)length);
		}
		pos += sizeof(header) + length + pad;
	}
	return NULL;
}

/* any other file, a megabyte at a time, each read with an edge on both sides so that nothing is cut */
static const char *
send_raw(vnode_t vp, uint64_t size, struct sent *s, const void *forms, unsigned count, struct counts *c,
    vfs_context_t context)
{
	uint8_t *buf = kalloc_data(RAW_BLOCK + 2 * RAW_EDGE, Z_WAITOK);

	if (buf == NULL) {
		return "no memory";
	}
	for (uint64_t start = 0; start < size; start += RAW_BLOCK) {
		uint64_t low = start >= RAW_EDGE ? start - RAW_EDGE : 0;
		uint64_t high = size - start > RAW_BLOCK + RAW_EDGE ? start + RAW_BLOCK + RAW_EDGE : size;
		uint64_t end = size - start > RAW_BLOCK ? start + RAW_BLOCK : size;

		if (file_read(vp, low, buf, (uint32_t)(high - low), context) != 0) {
			kfree_data(buf, RAW_BLOCK + 2 * RAW_EDGE);
			return "the file could not be read";
		}
		blank(forms, count, buf, (uint32_t)(high - low), c);
		send_bytes(s, buf + (start - low), end - start);
	}
	memset(buf, 0, RAW_BLOCK + 2 * RAW_EDGE);
	kfree_data(buf, RAW_BLOCK + 2 * RAW_EDGE);
	return NULL;
}

/* console LOGGET */
void
kebab_log_get(void)
{
	vfs_context_t context = vfs_context_current();
	vnode_t vp = NULLVP;
	struct vnode_attr va;
	struct sent *s;
	struct counts c = { .chunks = 0 };
	const char *stopped;
	void *forms;
	unsigned count = 0;
	uint64_t size;
	size_t name_length;
	bool log_file;
	int error;

	if (asked_wrong != NULL || asked_path[0] == 0) {
		say("KEBAB LOG: refused: %s\n", asked_wrong != NULL ? asked_wrong : "no request");
		return;
	}
	forms = kebab_wifi_known_forms_make(&count);
	if (forms == NULL) {
		say("KEBAB LOG: refused: no network has been joined on this boot, so its name could not be kept out; "
		    "join it, then ask again\n");
		return;
	}
	if ((error = vnode_lookup(asked_path, VNODE_LOOKUP_NOFOLLOW, &vp, context)) != 0) {
		say("KEBAB LOG: %s: not there, error %d\n", asked_path, error);
		kebab_wifi_known_forms_free(forms);
		return;
	}
	VATTR_INIT(&va);
	VATTR_WANTED(&va, va_data_size);
	error = vnode_isreg(vp) ? vnode_getattr(vp, &va, context) : EISDIR;
	if (error == 0 && !VATTR_IS_SUPPORTED(&va, va_data_size)) {
		error = ENOTSUP;
	}
	if (error != 0 || (s = kalloc_data(sizeof(*s), Z_WAITOK | Z_ZERO)) == NULL) {
		say("KEBAB LOG: %s: not read, error %d\n", asked_path, error != 0 ? error : ENOMEM);
		vnode_put(vp);
		kebab_wifi_known_forms_free(forms);
		return;
	}
	size = va.va_data_size;
	name_length = strlen(asked_path);
	log_file = name_length > 8 && strcmp(asked_path + name_length - 8, ".tracev3") == 0;
	s->from = asked_offset;
	s->to = asked_length == 0 || asked_length > (~0ull) - asked_offset ? (~0ull) : asked_offset + asked_length;
	s->crc = 0xffffffffu;
	crc_make();
	say("KEBAB LOG: %s: file %llu bytes, %s; sending from %llu %s %llu\n", asked_path, (unsigned long long)size,
	    log_file ? "a log file: chunk sets unpacked" : "sent as it is", (unsigned long long)s->from,
	    asked_length == 0 ? "to the end" : "for", (unsigned long long)asked_length);
	stopped = log_file ? send_log(vp, size, s, forms, count, &c, context) : send_raw(vp, size, s, forms, count, &c, context);
	if (s->used != 0) {
		line_out(s);
	}
	say("KEBAB LOG: end %s: stream %llu bytes, sent %llu..%llu, %llu lines, crc32 %08x; chunks %u, %u unpacked to %llu "
	    "bytes; overwritten: the network's name %u times, its passphrase %u times, the phone's addresses %u times%s%s\n",
	    asked_path, (unsigned long long)s->at, (unsigned long long)(s->from < s->at ? s->from : s->at),
	    (unsigned long long)(s->to < s->at ? s->to : s->at), (unsigned long long)s->lines, s->crc ^ 0xffffffffu, c.chunks,
	    c.unpacked, (unsigned long long)c.unpacked_bytes, c.found[0], c.found[1], c.found[2],
	    stopped != NULL ? "; stopped: " : "", stopped != NULL ? stopped : "");
	kebab_usb_log_flush();
	memset(s, 0, sizeof(*s));
	kfree_data(s, sizeof(*s));
	vnode_put(vp);
	kebab_wifi_known_forms_free(forms);
}
'''

FILES_OLD = '''bsd/dev/kebab_prefs_list.c			standard
'''
FILES_NEW = FILES_OLD + '''bsd/dev/kebab_log_pull.c			standard
'''

KNOWN_EDITS = [
    ('#define FORMS           (4 + 2 * 7)\n',
     '#define FORMS           (4 + 2 * 3 + 2 * 7)   /* kebab 0042: and the name and passphrase as hex text, 3 ways each */\n'),
    ('\tuint8_t bytes[128];\n', '\tuint8_t bytes[160];    /* kebab 0042: 63 bytes as spaced hex is 141 */\n'),
    ('''/* console WIFIKNOWN */
void
kebab_wifi_known(void)
''',
     '''/*
 * kebab 0042: the same overwriting for another reader (iOS's logs, kebab_log_pull.c). NULL until a
 * network has been joined on this boot.
 */
void *kebab_wifi_known_forms_make(unsigned *count);
void kebab_wifi_known_forms_blank(const void *forms, unsigned count, uint8_t *data, uint32_t length, unsigned found[3]);
void kebab_wifi_known_forms_free(void *forms);

/*
 * Text as hex, the way logs print data: "556c..." and "556C...", and NSData's "<556c6162 ...>" (a space
 * after every 4 bytes; the brackets left out). CoreWiFi prints a network's name as plain hex.
 * 0 if it does not fit.
 */
static unsigned
hex_forms(struct form *out, const uint8_t *text, unsigned length, uint8_t letter)
{
	static const char lower[] = "0123456789abcdef", upper[] = "0123456789ABCDEF";
	unsigned made = 0;

	for (unsigned way = 0; way < 3; way++) {
		const char *digits = way == 1 ? upper : lower;
		unsigned n = 0;

		for (unsigned i = 0; i < length; i++) {
			if (n + 3 > sizeof(out[made].bytes)) {
				n = 0;
				break;
			}
			if (way == 2 && i != 0 && i % 4 == 0) {
				out[made].bytes[n++] = ' ';
			}
			out[made].bytes[n++] = (uint8_t)digits[text[i] >> 4];
			out[made].bytes[n++] = (uint8_t)digits[text[i] & 15];
		}
		if (n != 0 && (way != 2 || length > 4)) {      /* (4 bytes or fewer spaced are just the plain form) */
			out[made].length = (uint8_t)n;
			out[made].letter = letter;
			out[made].wide = false;
			made++;
		}
	}
	return made;
}

void *
kebab_wifi_known_forms_make(unsigned *count)
{
	struct form *forms = kalloc_data(FORMS * sizeof(*forms), Z_WAITOK | Z_ZERO);
	uint8_t radio[6];
	unsigned n = 0;

	*count = 0;
	if (forms == NULL) {
		return NULL;
	}
	lck_mtx_lock(&known_lock);
	if (own_name_length != 0) {
		memcpy(forms[n].bytes, own_name, own_name_length);
		forms[n].length = own_name_length;
		forms[n++].letter = 'N';
		n += wide_form(&forms[n], own_name, own_name_length, 'N');
		n += hex_forms(&forms[n], own_name, own_name_length, 'N');
		if (own_key_length != 0) {
			memcpy(forms[n].bytes, own_key, own_key_length);
			forms[n].length = own_key_length;
			forms[n++].letter = 'P';
			n += wide_form(&forms[n], own_key, own_key_length, 'P');
			n += hex_forms(&forms[n], own_key, own_key_length, 'P');
		}
		n += address_forms(&forms[n], own_private);
	}
	lck_mtx_unlock(&known_lock);
	if (n == 0) {
		kfree_data(forms, FORMS * sizeof(*forms));
		return NULL;
	}
	kebab_wifi_net_own_address(radio);
	n += address_forms(&forms[n], radio);
	memset_s(radio, sizeof(radio), 0, sizeof(radio));
	*count = n;
	return forms;
}

void
kebab_wifi_known_forms_blank(const void *forms, unsigned count, uint8_t *data, uint32_t length, unsigned found[3])
{
	blank(data, length, forms, count, found);
}

void
kebab_wifi_known_forms_free(void *forms)
{
	if (forms != NULL) {
		memset_s(forms, FORMS * sizeof(struct form), 0, FORMS * sizeof(struct form));
		kfree_data(forms, FORMS * sizeof(struct form));
	}
}

/* console WIFIKNOWN */
void
kebab_wifi_known(void)
'''),
]

USB_EDITS = [
    ('#define UD_PREFS_LIST 106u   /* kebab 0040 */\n',
     '#define UD_PREFS_LIST 106u   /* kebab 0040 */\n'
     '#define UD_LOG_LIST 107u     /* kebab 0042 */\n'
     '#define UD_LOG_GET 108u      /* kebab 0042 */\n'),
    ('extern void kebab_prefs_list(void);   /* kebab 0040 */\n',
     'extern void kebab_prefs_list(void);   /* kebab 0040 */\n'
     'extern void kebab_log_list(void);     /* kebab 0042 */\n'
     'extern void kebab_log_get(void);      /* kebab 0042 */\n'
     'extern void kebab_log_pull_arm(const char *text, uint32_t length);   /* kebab 0042 */\n'
     'void kebab_usb_log_whole(const char *buf, size_t len);              /* kebab 0042 */\n'),
    ('''		if (ud_command_seen(buf, received, "PREFSLS\\n", sizeof("PREFSLS\\n") - 1)) {
			return UD_PREFS_LIST;         /* kebab 0040 */
		}
''',
     '''		if (ud_command_seen(buf, received, "PREFSLS\\n", sizeof("PREFSLS\\n") - 1)) {
			return UD_PREFS_LIST;         /* kebab 0040 */
		}
		if (ud_command_seen(buf, received, "LOGLS\\n", sizeof("LOGLS\\n") - 1)) {
			return UD_LOG_LIST;           /* kebab 0042 */
		}
		/* kebab 0042: LOGGET carries its request, copied out here before the buffer is re-armed */
		for (uint32_t i = 0; i + sizeof("LOGGET ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "LOGGET ", sizeof("LOGGET ") - 1)) {
				kebab_log_pull_arm(buf + i + sizeof("LOGGET ") - 1,
				    received - i - (uint32_t)(sizeof("LOGGET ") - 1));
				return UD_LOG_GET;
			}
		}
'''),
    ('''	} else if (command == UD_PREFS_LIST) {   /* kebab 0040 */
		kebab_prefs_list();
		kebab_usb_log_flush();
''',
     '''	} else if (command == UD_PREFS_LIST) {   /* kebab 0040 */
		kebab_prefs_list();
		kebab_usb_log_flush();
	} else if (command == UD_LOG_LIST) {     /* kebab 0042 */
		kebab_log_list();
		kebab_usb_log_flush();
	} else if (command == UD_LOG_GET) {      /* kebab 0042 */
		kebab_log_get();
		kebab_usb_log_flush();
'''),
    ('''void
kebab_usb_log_flush(void)
{
	boolean_t irq;
	if (!ud.running || !ud_enter(&irq)) return;
	ud_flush_from_panic();
	ud_leave(irq);
}
''',
     '''void
kebab_usb_log_flush(void)
{
	boolean_t irq;
	if (!ud.running || !ud_enter(&irq)) return;
	ud_flush_from_panic();
	ud_leave(irq);
}

/*
 * kebab 0042: a whole line that is not dropped, for a reader sending a file (kebab_log_pull.c).
 * kebab_usb_log() drops a line when the ring is full or another CPU is writing; this waits for both,
 * draining the ring meanwhile, and gives up only after about 4 s. It does not go to the crash ring.
 */
void
kebab_usb_log_whole(const char *buf, size_t len)
{
	if (!buf || len == 0 || len >= LOG_RING_SIZE / 2) return;
	for (unsigned tries = 0; ud.running && tries < 200000; tries++) {
		boolean_t irq = ml_set_interrupts_enabled(FALSE);
		uint32_t cpu = (uint32_t)cpu_number() + 1;

		if (os_atomic_cmpxchg(&ud.log_busy, 0u, cpu, acquire)) {
			uint32_t head = os_atomic_load(&ud.log_head, relaxed);
			uint32_t tail = os_atomic_load(&ud.log_tail, acquire);
			uint32_t room = (tail + LOG_RING_SIZE - head - 1) % LOG_RING_SIZE;

			if (room >= len) {
				for (size_t i = 0; i < len; i++) {
					ud.log_ring[head] = buf[i];
					head = (head + 1) % LOG_RING_SIZE;
				}
				os_atomic_store(&ud.log_head, head, release);
				os_atomic_store(&ud.log_busy, 0u, release);
				ml_set_interrupts_enabled(irq);
				return;
			}
			os_atomic_store(&ud.log_busy, 0u, release);
		}
		ml_set_interrupts_enabled(irq);
		kebab_usb_log_flush();
		delay(20);
	}
	if (ud.running) os_atomic_add(&ud.log_dropped, (uint64_t)len, relaxed);
}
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
    new = root / 'bsd/dev/kebab_log_pull.c'
    if new.exists():
        raise SystemExit('already patched')
    edit(root / 'bsd/conf/files', [(FILES_OLD, FILES_NEW)])
    edit(root / 'bsd/dev/kebab_wifi_known.c', KNOWN_EDITS)
    edit(root / 'bsd/dev/kebab_usb.c', USB_EDITS)
    new.write_text(NEW_FILE)
    print('wrote', new)


if __name__ == '__main__':
    main()
