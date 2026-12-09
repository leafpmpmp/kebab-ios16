#!/usr/bin/env python3
"""Console SUPERGET: read-only bytes of Android's "super" partition (kebab 0049, on top of 0048).

The GPU's firmware (a650_sqe.fw, a650_gmu.bin and the ZAP image, which OnePlus signed for this
fused phone) is in Android's vendor image, a logical partition inside "super" on LU0. Nothing of
ours ever touched super: iOS lives in userdata. To read the firmware without a download:

  "SUPERGET <offset> <length>\\n"   (decimal, 1 byte to 64 MiB)

sends that range of the partition named exactly "super" on LU0, in LOGGET's line format:
  KEBAB SUPER: partition N bytes; sending O..E
  KEBAB SUPER <offset> <base64>          (96 bytes a line)
  KEBAB SUPER: end: sent O..E, L lines, crc32 C[; stopped: ...]

kebab_ufs_super_read() follows the keymaster reader: the GPT's header and table are checked by
CRC, only the partition named "super" is read, in whole 4 KiB blocks of at most 1 MiB, nothing is
written, and the driver's LUN, capacity and partition bounds are restored under the lock that
serializes the mounted root's transfers. Any other partition, LUN or block stays unreachable.
tools/kebab-super-pull.py and tools/kebab-super-read.py take the bytes apart on the host.

usage: patch-kebab-super-pull.py XNU_TREE
"""
import sys
from pathlib import Path

UFS_READ = r'''
/* kebab 0049: read-only bytes of the partition named "super" on LU0 (Android's system, vendor and
 * product images; iOS lives in userdata), for console SUPERGET. As in the keymaster reader: the GPT's
 * header and table are checked by CRC, only that one partition is read, in whole blocks, nothing is
 * written, and the driver's state is restored under the lock that serializes the mounted root's
 * transfers. *partition_bytes is set once the partition is found, even when the range is outside it. */
int kebab_ufs_super_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes);
int
kebab_ufs_super_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes)
{
	if (!output || !partition_bytes || !length || length>BOUNCE_SIZE || offset%UFS_BLOCK || length%UFS_BLOCK) return EINVAL;
	*partition_bytes=0;
	if (panic_active() || ml_at_interrupt_context() || get_preemption_level() || !ml_get_interrupts_enabled()) return EBUSY;
	lck_mtx_lock(&kebab_ufs_lock);
	int error=ENXIO;
	uint8_t saved_lun=su.lun;
	uint64_t saved_capacity=su.device_blocks,saved_first=su.first_block,saved_blocks=su.nblocks;
	uint8_t *b=(uint8_t *)(su.dma+DMA_BOUNCE);
	uint32_t header_size,header_crc,table_crc,nent,esz;
	uint64_t entry_lba,current_lba;
	if (!su.ready || su.failed || saved_lun!=0) goto restore;
	error=ufs_read_blocks(1,1); if (error) goto restore;
	memcpy(&header_size,b+12,4); memcpy(&header_crc,b+16,4);
	memcpy(&current_lba,b+24,8); memcpy(&entry_lba,b+72,8);
	memcpy(&nent,b+80,4); memcpy(&esz,b+84,4); memcpy(&table_crc,b+88,4);
	if (memcmp(b,"EFI PART",8) || current_lba!=1 || header_size<92 || header_size>UFS_BLOCK ||
	    esz!=128 || !nent || nent>BOUNCE_SIZE/esz) { error=EINVAL; goto restore; }
	bzero(b+16,4);
	if (ufs_inspect_crc32(b,header_size)!=header_crc) { error=EINVAL; goto restore; }
	error=ufs_read_blocks(entry_lba,(nent*esz+UFS_BLOCK-1)/UFS_BLOCK); if (error) goto restore;
	if (ufs_inspect_crc32(b,nent*esz)!=table_crc) { error=EINVAL; goto restore; }
	error=ufs_find_partition("super"); if (error) goto restore;
	*partition_bytes=su.nblocks*UFS_BLOCK;
	if (offset/UFS_BLOCK>=su.nblocks || length/UFS_BLOCK>su.nblocks-offset/UFS_BLOCK) { error=ERANGE; goto restore; }
	error=ufs_read_blocks(su.first_block+offset/UFS_BLOCK,length/UFS_BLOCK);
	if (!error) memcpy(output,b,length);
restore:
	su.lun=saved_lun; su.device_blocks=saved_capacity;
	su.first_block=saved_first; su.nblocks=saved_blocks;
	lck_mtx_unlock(&kebab_ufs_lock);
	return error;
}

'''

PULL = r'''/* kebab 0049: console SUPERGET, read-only bytes of Android's "super" partition.
 *
 * "SUPERGET <offset> <length>\n" (decimal; 1 byte to 64 MiB) sends that range of the partition named
 * "super" on LU0, which holds Android's system, vendor and product images and no user data. It is
 * here for the GPU firmware in vendor. kebab_ufs_super_read() reads nothing else and never writes.
 *   KEBAB SUPER: partition N bytes; sending O..E
 *   KEBAB SUPER <offset> <base64>             (96 bytes a line, the offset of its first byte)
 *   KEBAB SUPER: end: sent O..E, L lines, crc32 C[; stopped: ...]
 */
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <kern/kalloc.h>
#include <stdarg.h>

#define SUPER_LINE   96u
#define SUPER_CHUNK  (1u << 20)
#define SUPER_BLOCK  4096u
#define SUPER_MOST   (64ull << 20)

int kebab_ufs_super_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes);
extern void kebab_usb_log_flush(void);
extern void kebab_usb_log_whole(const char *buf, size_t len);
void kebab_super_pull_arm(const char *text, uint32_t length);
void kebab_super_get(void);

static uint64_t asked_offset, asked_length;
static const char *asked_wrong = "no request";

struct super_line {
	uint8_t bytes[SUPER_LINE];
	uint32_t used, crc;
	uint64_t at, lines;
};

static uint32_t crc_table[256];

static void
say(const char *format, ...)
{
	char text[200];
	va_list ap;
	int length;

	va_start(ap, format);
	length = vsnprintf(text, sizeof(text), format, ap);
	va_end(ap);
	if (length > 0) {
		kebab_usb_log_whole(text, (size_t)length < sizeof(text) ? (size_t)length : sizeof(text) - 1);
	}
}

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

/* "<offset> <length>\n", copied out of the console's buffer before it is re-armed */
void
kebab_super_pull_arm(const char *text, uint32_t length)
{
	const char *p = text, *end = text;

	asked_wrong = NULL;
	while ((uint32_t)(end - text) < length && *end != '\n') {
		end++;
	}
	if ((uint32_t)(end - text) >= length) {
		asked_wrong = "no end of line";
		return;
	}
	if (!number(&p, end, &asked_offset) || p >= end || *p++ != ' ' || !number(&p, end, &asked_length) || p != end) {
		asked_wrong = "not \"SUPERGET <offset> <length>\"";
		return;
	}
	if (asked_length == 0 || asked_length > SUPER_MOST || asked_offset > (~0ull) - asked_length) {
		asked_wrong = "the length is not 1 byte to 64 MiB";
	}
}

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
line_out(struct super_line *l)
{
	static const char letters[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	char text[32 + SUPER_LINE / 3 * 4 + 8];
	int n = snprintf(text, sizeof(text), "KEBAB SUPER %llu ", (unsigned long long)(l->at - l->used));

	for (uint32_t i = 0; i < l->used; i += 3) {
		uint32_t left = l->used - i, v = (uint32_t)l->bytes[i] << 16 | (left > 1 ? (uint32_t)l->bytes[i + 1] << 8 : 0) |
		    (left > 2 ? l->bytes[i + 2] : 0);

		text[n++] = letters[v >> 18];
		text[n++] = letters[(v >> 12) & 63];
		text[n++] = left > 1 ? letters[(v >> 6) & 63] : '=';
		text[n++] = left > 2 ? letters[v & 63] : '=';
	}
	text[n++] = '\n';
	kebab_usb_log_whole(text, (size_t)n);
	if (++l->lines % 64 == 0) {
		kebab_usb_log_flush();
	}
	l->used = 0;
}

/* console SUPERGET */
void
kebab_super_get(void)
{
	struct super_line *l;
	uint8_t *chunk;
	uint64_t partition = 0, from, to, at;
	const char *stopped = NULL;
	bool started = false;
	int error = 0;

	if (asked_wrong != NULL) {
		say("KEBAB SUPER: refused: %s\n", asked_wrong);
		return;
	}
	asked_wrong = "no request";             /* one answer per request */
	from = asked_offset;
	to = asked_offset + asked_length;
	chunk = kalloc_data(SUPER_CHUNK, Z_WAITOK);
	l = kalloc_data(sizeof(*l), Z_WAITOK | Z_ZERO);
	if (chunk == NULL || l == NULL) {
		say("KEBAB SUPER: refused: no memory\n");
		goto out;
	}
	crc_make();
	l->crc = 0xffffffffu;
	l->at = from;
	at = from - from % SUPER_BLOCK;
	while (at < to) {
		uint64_t span = to - at;
		uint32_t n = span >= SUPER_CHUNK ? SUPER_CHUNK : (uint32_t)((span + SUPER_BLOCK - 1) / SUPER_BLOCK * SUPER_BLOCK);

		error = kebab_ufs_super_read(at, chunk, n, &partition);
		if (!started && partition != 0) {
			started = true;
			if (to > partition) {
				to = partition;
			}
			say("KEBAB SUPER: partition %llu bytes; sending %llu..%llu\n", (unsigned long long)partition,
			    (unsigned long long)(from < to ? from : to), (unsigned long long)to);
			if (error == ERANGE) {
				continue;               /* the range now ends at the partition's end */
			}
		}
		if (error != 0) {
			stopped = "a read failed";
			break;
		}
		for (uint64_t i = at < from ? from : at; i < at + n && i < to; i++) {
			uint8_t byte = chunk[i - at];

			l->crc = crc_table[(l->crc ^ byte) & 0xff] ^ (l->crc >> 8);
			l->bytes[l->used++] = byte;
			l->at++;
			if (l->used == SUPER_LINE) {
				line_out(l);
			}
		}
		at += n;
	}
	if (l->used != 0) {
		line_out(l);
	}
	if (!started) {
		say("KEBAB SUPER: refused: no partition named \"super\" read on LU0, error %d\n", error);
	} else {
		say("KEBAB SUPER: end: sent %llu..%llu, %llu lines, crc32 %08x%s%s (error %d)\n",
		    (unsigned long long)(from < to ? from : to), (unsigned long long)(l->at < to ? l->at : to),
		    (unsigned long long)l->lines,
		    l->crc ^ 0xffffffffu, stopped != NULL ? "; stopped: " : "", stopped != NULL ? stopped : "", error);
	}
out:
	kebab_usb_log_flush();
	if (l != NULL) {
		kfree_data(l, sizeof(*l));
	}
	if (chunk != NULL) {
		kfree_data(chunk, SUPER_CHUNK);
	}
}
'''

EDITS = {
    'bsd/dev/kebab_ufs.c': [
        ('\n#include "kebab_bt_firmware_impl.h"\n', UFS_READ + '#include "kebab_bt_firmware_impl.h"\n'),
    ],
    'bsd/conf/files': [
        ('bsd/dev/kebab_log_pull.c\t\t\tstandard\n',
         'bsd/dev/kebab_log_pull.c\t\t\tstandard\n'
         'bsd/dev/kebab_super_pull.c\t\t\tstandard\n'),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_SHARINGD_REPORT 109u   /* kebab 0046 */\n',
         '#define UD_SHARINGD_REPORT 109u   /* kebab 0046 */\n'
         '#define UD_SUPER_GET 110u         /* kebab 0049 */\n'),
        ('extern void kebab_log_pull_arm(const char *text, uint32_t length);   /* kebab 0042 */\n',
         'extern void kebab_log_pull_arm(const char *text, uint32_t length);   /* kebab 0042 */\n'
         'extern void kebab_super_get(void);                                    /* kebab 0049 */\n'
         'extern void kebab_super_pull_arm(const char *text, uint32_t length);  /* kebab 0049 */\n'),
        ('''				return UD_LOG_GET;
			}
		}
''', '''				return UD_LOG_GET;
			}
		}
		/* kebab 0049: SUPERGET carries its request, copied out here before the buffer is re-armed */
		for (uint32_t i = 0; i + sizeof("SUPERGET ") - 1 <= received; i++) {
			if (!memcmp(buf + i, "SUPERGET ", sizeof("SUPERGET ") - 1)) {
				kebab_super_pull_arm(buf + i + sizeof("SUPERGET ") - 1,
				    received - i - (uint32_t)(sizeof("SUPERGET ") - 1));
				return UD_SUPER_GET;
			}
		}
'''),
        ('''	} else if (command == UD_SHARINGD_REPORT) {   /* kebab 0046 */
		kebab_sharingd_report();
''', '''	} else if (command == UD_SHARINGD_REPORT) {   /* kebab 0046 */
		kebab_sharingd_report();
	} else if (command == UD_SUPER_GET) {         /* kebab 0049 */
		kebab_super_get();
'''),
    ],
}

NEW_FILE = 'bsd/dev/kebab_super_pull.c'


def main():
    tree = Path(sys.argv[1])
    new = tree / NEW_FILE
    if new.exists():
        raise SystemExit(f'{new}: already exists')
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0049' in text or 'kebab_super_pull' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    new.write_text(PULL)
    print('created', new)


if __name__ == '__main__':
    main()
