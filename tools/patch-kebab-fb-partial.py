#!/usr/bin/env python3
"""Partial updates: copy only what each swap changed (kebab 0026, on top of 0025).

Run 34 (2026-12-08), FBREC and FBCHECK in the App Library with the search cursor blinking:
- every swap record names the region it changed: x, y, w, h at 0x250..0x25c and 1 at 0x260 (the
  cursor: 207,216 6x72 in display coordinates; a whole-screen 0,0 1125x2436 at boot). A swap with
  nothing there (0x260 = 0) changed no pixels.
- iOS's two buffers (surfaces 2 and 3) differ in rows 216-287, the cursor, and in rows 396-397: a
  strip that only one buffer has. iOS repaints only the changed region of the buffer it draws into
  and counts on the display sending only that region to the panel, which keeps the rest (the
  iPhone X panel takes partial updates; the donor driver has iomfb_RuntimeProperty_enablePartialUpdate).
  Copying whole surfaces, as the fork does, puts those stale strips on the screen until something
  redraws them: the bands.

Now each swap copies only its region (mapped to panel pixels as present() maps layers); a swap with
no region copies nothing; any other region count copies everything, as before. Swaps queue in order
(8 deep) instead of a newer one replacing the one waiting, since each carries a region of its own;
the vsync timer copies all of them, oldest first, and completes the newest. Whole copies stay where
the panel has nothing to build on: the kept frame at display on (the panel was blanked), after a
swap fell off a full queue (the newest is copied whole), and FBREPAINT. FBCHECK reports the copies
by kind, the queue depth, and overflows; with partial copies, panel rows that differ from the last
surface are that buffer's stale strips, which the panel no longer shows.

usage: patch-kebab-fb-partial.py XNU_TREE
"""
import sys
from pathlib import Path

FB_EDITS = [
    ("""	uint64_t      fRecRingTime[8];
""", """	uint64_t      fRecRingTime[8];
	/* kebab 0026: swaps queue in order; each copies only the region it changed */
	uint8_t     (*fQRec)[KEBAB_FB_SWAP_REC_SIZE];       /* 8 queued records, allocated once */
	uint8_t     (*fQWork)[KEBAB_FB_SWAP_REC_SIZE];      /* the work loop's copy of them (8 more) */
	uint32_t      fQID[8], fQHead, fQCount, fQDepthMax;
	bool          fQWhole;          /* the next copy is whole: display on, or a swap was lost */
	uint32_t      fQWorkID[8];
	uint64_t      fPartialCopies, fWholeCopies, fNoChangeSwaps, fQOverflows;
"""),
    ("""	void present(const uint8_t *rec, uint32_t swapID);
""", """	void present(const uint8_t *rec, uint32_t swapID, bool partial = false);
"""),
    # swap(): queue it
    ("""AppleCLCD::swap(const uint8_t *rec)
{
	uint32_t id = get32(rec, 0x50);

	IOLockLock(fLock);
""", """AppleCLCD::swap(const uint8_t *rec)
{
	uint32_t id = get32(rec, 0x50);

	if (fQRec == NULL) {    /* kebab 0026: the queue's records, once; the object must stay under 16 KB */
		uint8_t (*q)[KEBAB_FB_SWAP_REC_SIZE] =
		    (uint8_t (*)[KEBAB_FB_SWAP_REC_SIZE])IOMallocZero(16 * KEBAB_FB_SWAP_REC_SIZE);
		IOLockLock(fLock);
		if (fQRec == NULL && q != NULL) {
			fQRec = q;
			fQWork = q + 8;
			q = NULL;
		}
		IOLockUnlock(fLock);
		if (q != NULL) {
			IOFree(q, 16 * KEBAB_FB_SWAP_REC_SIZE);
		}
	}
	IOLockLock(fLock);
"""),
    ("""	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
""", """	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
	if (fQRec != NULL && fQCount == 8) {             /* kebab 0026: full; the oldest is lost, the next copy is whole */
		fQHead = (fQHead + 1) & 7;
		fQCount--;
		fQWhole = true;
		fQOverflows++;
	}
	if (fQRec != NULL) {            /* (without it: the newest swap only, copied whole, as before) */
		memcpy(fQRec[(fQHead + fQCount) & 7], rec, KEBAB_FB_SWAP_REC_SIZE);
		fQID[(fQHead + fQCount) & 7] = id;
		fQCount++;
		if (fQCount > fQDepthMax) {
			fQDepthMax = fQCount;
		}
	}
"""),
    # vsyncFired(): take the whole queue
    ("""	if (!fb->fPowerOff && fb->fPendingValid) {
		memcpy(rec, fb->fPending, sizeof(rec));
		id = fb->fPendingID;
		fb->fPendingValid = false;
		present = true;
	}
""", """	uint32_t queued = 0;            /* kebab 0026 */
	bool whole = false;
	if (!fb->fPowerOff && fb->fPendingValid) {
		if (fb->fQCount > 0) {
			queued = fb->fQCount;
			for (uint32_t k = 0; k < queued; k++) {
				uint32_t slot = (fb->fQHead + k) & 7;
				memcpy(fb->fQWork[k], fb->fQRec[slot], KEBAB_FB_SWAP_REC_SIZE);
				fb->fQWorkID[k] = fb->fQID[slot];
			}
			fb->fQHead = (fb->fQHead + queued) & 7;
			fb->fQCount = 0;
		} else {
			memcpy(rec, fb->fPending, sizeof(rec));         /* display on: the kept swap */
		}
		id = fb->fPendingID;
		whole = fb->fQWhole;
		fb->fQWhole = false;
		fb->fPendingValid = false;
		present = true;
	}
"""),
    ("""		fb->fPendingValid = false;
		if (fb->fPendingID > fb->fCompletedID) {
			fb->fCompletedID = fb->fPendingID;
		}
""", """		fb->fPendingValid = false;
		fb->fQHead = (fb->fQHead + fb->fQCount) & 7;      /* kebab 0026 */
		fb->fQCount = 0;
		if (fb->fPendingID > fb->fCompletedID) {
			fb->fCompletedID = fb->fPendingID;
		}
"""),
    ("""	} else if (present) {
		fb->present(rec, id);
""", """	} else if (present) {
		if (queued > 0) {       /* kebab 0026: every queued swap, oldest first, each its own region */
			for (uint32_t k = 0; k < queued; k++) {
				fb->present(fb->fQWork[k], fb->fQWorkID[k], !(whole && k == queued - 1));
			}
		} else {
			fb->present(rec, id);   /* whole */
		}
"""),
    # display off drains the queue; display on copies whole
    ("""    if (off && !fb->fPowerOff && fb->fPendingValid) {
        memcpy(pending, fb->fPending, sizeof(pending));
        id = fb->fPendingID;
        fb->fPendingValid = false;
        drain = true;
    }
""", """    if (off && !fb->fPowerOff && fb->fPendingValid) {
        memcpy(pending, fb->fPending, sizeof(pending));
        id = fb->fPendingID;
        fb->fPendingValid = false;
        fb->fQHead = (fb->fQHead + fb->fQCount) & 7;      /* kebab 0026: the drain copies the newest whole */
        fb->fQCount = 0;
        drain = true;
    }
"""),
    ("""        if (!off && !fb->fPendingValid && fb->fHaveFrame) fb->fPendingValid = true;
""", """        if (!off && !fb->fPendingValid && fb->fHaveFrame) fb->fPendingValid = true;
        if (!off) fb->fQWhole = true;   /* kebab 0026: the panel was blanked; the first copy is whole */
"""),
    # present(): the region
    ("""AppleCLCD::present(const uint8_t *rec, uint32_t swapID)
{""", """AppleCLCD::present(const uint8_t *rec, uint32_t swapID, bool partial)
{"""),
    ("""	if (panic_active()) return;
	uint64_t perf_t0 = mach_absolute_time();
""", """	if (panic_active()) return;
	uint64_t perf_t0 = mach_absolute_time();
	/* kebab 0026: the panel pixels this swap changed (0x250 x, y, w, h and 0x260 = 1, in display
	 * coordinates); 0x260 = 0: none; anything else, or a whole copy asked for: all of them. */
	int32_t cl = 0, ct = 0, cr = (int32_t)fWidth, cb = (int32_t)fHeight;
	if (partial && get32(rec, 0x260) == 0) {
		cr = cb = 0;
		fNoChangeSwaps++;
	} else if (partial && get32(rec, 0x260) == 1 &&
	    kebab_fb_panel_rect((int32_t)get32(rec, 0x250), (int32_t)get32(rec, 0x254), (int32_t)get32(rec, 0x258),
	    (int32_t)get32(rec, 0x25c), fLogicalW, fLogicalH, fWidth, fHeight, &cl, &ct, &cr, &cb)) {
		fPartialCopies++;
	} else {
		cl = ct = 0;
		cr = (int32_t)fWidth;
		cb = (int32_t)fHeight;
		fWholeCopies++;
	}
"""),
    ("""            kebab_fb_handoff_console(&fConsolePaused, s->pixelFormat, s->planeCount,
                left == 0 && top == 0 && right == (int32_t)fWidth && bottom == (int32_t)fHeight);
""", """            kebab_fb_handoff_console(&fConsolePaused, s->pixelFormat, s->planeCount,
                left == 0 && top == 0 && right == (int32_t)fWidth && bottom == (int32_t)fHeight);
            /* kebab 0026: only the changed region; the panel keeps the rest */
            if (left < cl) left = cl;
            if (top < ct) top = ct;
            if (right > cr) right = cr;
            if (bottom > cb) bottom = cb;
            if (right < left) right = left;
            if (bottom < top) bottom = top;
"""),
    # free(): the queue's records
    ("""AppleCLCD::free()
{
	releaseResources();
""", """AppleCLCD::free()
{
	releaseResources();
	if (fQRec != NULL) {            /* kebab 0026 */
		IOFree(fQRec, 16 * KEBAB_FB_SWAP_REC_SIZE);
		fQRec = fQWork = NULL;
	}
"""),
    # FBCHECK
    ("""	uint64_t busy, modes[6], replaced;      /* kebab 0024 */
""", """	uint64_t busy, modes[6], replaced;      /* kebab 0024 */
	uint64_t partial_copies, whole_copies, nochange, overflows;     /* kebab 0026 */
	uint32_t depth_max;
"""),
    ("""	replaced = fb->fReplaced;
	IOLockUnlock(fb->fLock);
""", """	replaced = fb->fReplaced;
	partial_copies = fb->fPartialCopies;
	whole_copies = fb->fWholeCopies;
	nochange = fb->fNoChangeSwaps;
	overflows = fb->fQOverflows;
	depth_max = fb->fQDepthMax;
	IOLockUnlock(fb->fLock);
"""),
    ("""	IOLog("KEBAB FB CHECK: SwapWait modes 0-4 %llu/%llu/%llu/%llu/%llu, other %llu; %llu swaps replaced before their copy\\n",
	    modes[0], modes[1], modes[2], modes[3], modes[4], modes[5], replaced);
""", """	IOLog("KEBAB FB CHECK: SwapWait modes 0-4 %llu/%llu/%llu/%llu/%llu, other %llu\\n",
	    modes[0], modes[1], modes[2], modes[3], modes[4], modes[5]);
	IOLog("KEBAB FB CHECK: copies %llu of a changed region, %llu whole, %llu swaps with no change; %llu swaps queued behind another (deepest %u), %llu lost to a full queue\\n",
	    partial_copies, whole_copies, nochange, replaced, depth_max, overflows);
"""),
]


def main():
    tree = Path(sys.argv[1])
    path = tree / 'iokit/Kernel/arm/KebabFramebuffer.cpp'
    text = path.read_text()
    if 'kebab 0026' in text:
        raise SystemExit('already patched')
    if 'kebab_framebuffer_records' not in text:
        raise SystemExit('0025 first')
    for old, new in FB_EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
