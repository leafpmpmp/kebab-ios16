#!/usr/bin/env python3
"""Display bands: what iOS's swap records carry, and how its two buffers differ (kebab 0025, on top of 0024).

Run 33 (2026-12-08): with SwapWait answered as 20H392 does (0024) the bands stay, and FBCHECK still
finds the panel equal to the surface iOS last swapped: the stale strips are in iOS's buffer. One
explanation left on the driver's side: the iPhone X panel takes partial updates, so a swap may say
which region changed, iOS may keep only that region of each buffer current (its buffers alternate,
so the rest of a buffer is two frames old), and the real driver would send only that region to the
panel. The fork parses only id (0x50), surface ids (0x54), source and destination rectangles
(0x64, 0xc4) and the mask (0x104) of the 0x46c-byte record, and copies whole surfaces.

  FBREC     the last 8 queued swap records (replaced ones included), each as its non-zero 32-bit
            words, offset:value, to find a changed-region field.
  FBCHECK   also compares the last copied layer-0 surface with the one copied before it, row by
            row in surface coordinates: which rows differ (a band only in one buffer differs).
Reads only.

usage: patch-kebab-fb-records.py XNU_TREE
"""
import sys
from pathlib import Path

FB_EDITS = [
    ("""	uint64_t      fWaitBusy, fWaitModes[6], fReplaced;      /* kebab 0024 */
""", """	uint64_t      fWaitBusy, fWaitModes[6], fReplaced;      /* kebab 0024 */
	uint8_t       fRecRing[8][KEBAB_FB_SWAP_REC_SIZE];      /* kebab 0025: the last queued swaps */
	uint32_t      fRecRingID[8], fRecRingNext;
	uint64_t      fRecRingTime[8];
"""),
    ("""	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
""", """	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
	memcpy(fRecRing[fRecRingNext & 7], rec, KEBAB_FB_SWAP_REC_SIZE);     /* kebab 0025 */
	fRecRingID[fRecRingNext & 7] = id;
	fRecRingTime[fRecRingNext & 7] = mach_absolute_time();
	fRecRingNext++;
"""),
    # FBCHECK: the two buffers against each other
    ("""		IOLog("KEBAB FB CHECK: layer %u surface %u (%ux%u): %u of %u panel rows differ (%llu pixels, %u ranges)\\n",
			    layer, sid, s->width, s->height, diff_rows, rows, diff_pixels, ranges);
		}
""", """		IOLog("KEBAB FB CHECK: layer %u surface %u (%ux%u): %u of %u panel rows differ (%llu pixels, %u ranges)\\n",
			    layer, sid, s->width, s->height, diff_rows, rows, diff_pixels, ranges);
		}
		if (psrc) {     /* kebab 0025: the two buffers, every surface row, whole rows */
			uint32_t rowbytes = s->width * 4, brows = 0, branges = 0;
			int32_t bstart = -1;
			for (uint32_t y = 0; y < s->height; y++) {
				const uint8_t *r1 = (const uint8_t *)(src + s->offset + (uint64_t)y * s->bytesPerRow);
				const uint8_t *r2 = (const uint8_t *)(psrc + ps->offset + (uint64_t)y * ps->bytesPerRow);
				bool differ = memcmp(r1, r2, rowbytes) != 0;
				brows += differ;
				if (differ && bstart < 0) {
					bstart = (int32_t)y;
				}
				if (bstart >= 0 && (!differ || y == s->height - 1)) {
					if (branges < 16) {
						IOLog("KEBAB FB CHECK: surfaces %u and %u differ in surface rows %d-%u\\n", sid, prev,
						    bstart, differ ? y : y - 1);
					}
					branges++;
					bstart = -1;
				}
			}
			IOLog("KEBAB FB CHECK: surfaces %u and %u: %u of %u rows differ (%u ranges)\\n", sid, prev, brows,
			    s->height, branges);
		}
"""),
    # FBREC
    ("""extern "C" void kebab_framebuffer_report(void);
extern "C" void
kebab_framebuffer_report(void)
""", """/* kebab 0025: FBREC. The last 8 queued swap records, non-zero 32-bit words as offset:value. */
extern "C" void kebab_framebuffer_records(void);
extern "C" void
kebab_framebuffer_records(void)
{
	OSDictionary *matching = IOService::serviceMatching("AppleCLCD");
	OSIterator *iterator = matching ? IOService::getMatchingServices(matching) : NULL;
	OSSafeReleaseNULL(matching);
	IOService *service = iterator ? OSDynamicCast(IOService, iterator->getNextObject()) : NULL;
	AppleCLCD *fb = OSDynamicCast(AppleCLCD, service);
	uint8_t (*recs)[KEBAB_FB_SWAP_REC_SIZE] = NULL;
	if (fb == NULL || fb->fLock == NULL ||
	    (recs = (uint8_t (*)[KEBAB_FB_SWAP_REC_SIZE])IOMalloc(sizeof(fb->fRecRing))) == NULL) {
		IOLog("KEBAB FB REC: no framebuffer\\n");
		OSSafeReleaseNULL(iterator);
		return;
	}
	uint32_t ids[8], next;
	uint64_t times[8], now = mach_absolute_time();
	IOLockLock(fb->fLock);
	memcpy(recs, fb->fRecRing, sizeof(fb->fRecRing));
	memcpy(ids, fb->fRecRingID, sizeof(ids));
	memcpy(times, fb->fRecRingTime, sizeof(times));
	next = fb->fRecRingNext;
	IOLockUnlock(fb->fLock);
	uint32_t count = next < 8 ? next : 8;
	for (uint32_t k = 0; k < count; k++) {
		uint32_t slot = (next - count + k) & 7;
		uint64_t ago = 0;
		absolutetime_to_nanoseconds(now - times[slot], &ago);
		IOLog("KEBAB FB REC: swap %u, queued %llu ms ago\\n", ids[slot], ago / 1000000);
		char line[200];
		size_t n = 0;
		for (uint32_t off = 0; off + 4 <= KEBAB_FB_SWAP_REC_SIZE; off += 4) {
			uint32_t v = get32(recs[slot], off);
			if (v == 0) {
				continue;
			}
			n += snprintf(line + n, sizeof(line) - n, " %03x:%x", off, v);
			if (n > 150) {
				IOLog("KEBAB FB REC:%s\\n", line);
				n = 0;
			}
		}
		if (n > 0) {
			IOLog("KEBAB FB REC:%s\\n", line);
		}
	}
	IOFree(recs, sizeof(fb->fRecRing));
	OSSafeReleaseNULL(iterator);
}

extern "C" void kebab_framebuffer_report(void);
extern "C" void
kebab_framebuffer_report(void)
"""),
]

USB_EDITS = [
    ('#define UD_FB_REPAINT 88u   /* kebab 0023 */\n',
     '#define UD_FB_REPAINT 88u   /* kebab 0023 */\n#define UD_FB_RECORDS 89u   /* kebab 0025 */\n'),
    ('extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */\n',
     'extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */\nextern void kebab_framebuffer_records(void);   /* kebab 0025 */\n'),
    ("""		if (ud_command_seen(buf, received, "FBREPAINT\\n", sizeof("FBREPAINT\\n") - 1)) {
			return UD_FB_REPAINT;         /* kebab 0023 */
		}
""", """		if (ud_command_seen(buf, received, "FBREPAINT\\n", sizeof("FBREPAINT\\n") - 1)) {
			return UD_FB_REPAINT;         /* kebab 0023 */
		}
		if (ud_command_seen(buf, received, "FBREC\\n", sizeof("FBREC\\n") - 1)) {
			return UD_FB_RECORDS;         /* kebab 0025 */
		}
"""),
    ("""	} else if (command == UD_FB_CHECK || command == UD_FB_REPAINT) {      /* kebab 0023 */
		kebab_framebuffer_check(command == UD_FB_REPAINT);
		kebab_usb_log_flush();
""", """	} else if (command == UD_FB_CHECK || command == UD_FB_REPAINT) {      /* kebab 0023 */
		kebab_framebuffer_check(command == UD_FB_REPAINT);
		kebab_usb_log_flush();
	} else if (command == UD_FB_RECORDS) {      /* kebab 0025 */
		kebab_framebuffer_records();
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
    fb = tree / 'iokit/Kernel/arm/KebabFramebuffer.cpp'
    text = fb.read_text()
    if 'kebab_framebuffer_records' in text:
        raise SystemExit('already patched')
    if 'kebab 0024' not in text:
        raise SystemExit('0024 first')
    patch(fb, FB_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
