#!/usr/bin/env python3
"""Display bands: compare the panel with what iOS drew, and repaint on request (kebab 0023, on top of 0022).

Owner, 2026-12-08: strips of older content appear "in some places sometimes" (Safari too; a page
redraw clears them; a doubled status-bar bolt went away after a lock and unlock). The driver copies
the whole of each swap's layer-0 surface (iOS double-buffers surfaces 2 and 3, 1125x2436 BGRA) to
the panel at the next vsync, so such a strip is either already in iOS's surface, or on the panel
only because a copy and iOS's drawing overlapped and no later copy came.

Two console commands decide which, read-only apart from the repaint:
  FBCHECK    for each layer of the last presented swap, every panel row against its source row,
             through present()'s own mapping: how many rows differ, the ranges (panel rows and
             surface rows), and how many differing rows equal the layer-0 surface presented
             before it. Also when the last copy and the last swap were, and how iOS's SwapWait
             calls ended (done, already done, timed out, not found), with the last call's ids.
  FBREPAINT  FBCHECK, then the vsync timer copies the last presented swap again (on its work loop,
             like every other panel write; no completion or notification changes).
A band that FBCHECK shows as differing rows, and that FBREPAINT removes, was the copy's; a band
with no differing rows is in iOS's own surface.

usage: patch-kebab-fb-check.py XNU_TREE
"""
import sys
from pathlib import Path

FB_EDITS = [
    # the state FBCHECK/FBREPAINT need
    ("""	uint32_t      fLayerSurface[KEBAB_FB_LAYERS]; /* displayed per layer */
""", """	uint32_t      fLayerSurface[KEBAB_FB_LAYERS]; /* displayed per layer */
	/* kebab 0023: FBCHECK / FBREPAINT (fLock) */
	uint8_t       fLastRec[KEBAB_FB_SWAP_REC_SIZE]; /* the last presented swap */
	uint32_t      fLastID, fPrevLayer0;     /* its id; layer 0's surface before it */
	bool          fHaveLast, fRepaintWanted;
	uint64_t      fLastPresentTime, fLastSwapTime;
	uint64_t      fWaitOK, fWaitAlready, fWaitTimeout, fWaitNotFound;
	uint32_t      fWaitNotFoundID, fWaitNotFoundQueued;
	uint64_t      fWaitArgs[3];
"""),
    # swap(): when the last swap came
    ("""	fQueuedID = id;
	IOLockUnlock(fLock);
}
""", """	fQueuedID = id;
	fLastSwapTime = mach_absolute_time();   /* kebab 0023 */
	IOLockUnlock(fLock);
}
"""),
    # present(): keep the presented swap
    ("""	if (fTracePresented == 1) fTraceFirst = trace;
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS; layer++) {
		fLayerSurface[layer] = displayed[layer];
	}
""", """	if (fTracePresented == 1) fTraceFirst = trace;
	/* kebab 0023: what FBCHECK compares and FBREPAINT copies again */
	if (displayed[0] != 0 && fLayerSurface[0] != 0 && displayed[0] != fLayerSurface[0]) {
		fPrevLayer0 = fLayerSurface[0];
	}
	memcpy(fLastRec, rec, KEBAB_FB_SWAP_REC_SIZE);
	fLastID = swapID;
	fHaveLast = true;
	fLastPresentTime = mach_absolute_time();
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS; layer++) {
		fLayerSurface[layer] = displayed[layer];
	}
"""),
    # vsyncFired(): take a repaint request when no new swap is waiting
    ("""		fb->fPendingValid = false;
		present = true;
	}
	IOLockUnlock(fb->fLock);
""", """		fb->fPendingValid = false;
		present = true;
	}
	bool repaint = false;   /* kebab 0023: FBREPAINT, only when no new swap replaces it */
	if (!present && !fb->fPowerOff && fb->fRepaintWanted && fb->fHaveLast) {
		memcpy(rec, fb->fLastRec, sizeof(rec));
		id = fb->fLastID;
		repaint = true;
	}
	fb->fRepaintWanted = false;
	IOLockUnlock(fb->fLock);
"""),
    ("""		IOLockWakeup(fb->fLock, &fb->fCompletedID, false);
		IOLockUnlock(fb->fLock);
	}
	sender->setTimeoutUS(decision.next_us);
}
""", """		IOLockWakeup(fb->fLock, &fb->fCompletedID, false);
		IOLockUnlock(fb->fLock);
	} else if (repaint) {
		fb->present(rec, id);   /* kebab 0023: the same swap again; completions are unchanged */
		IOLog("KEBAB FB CHECK: repainted swap %u from its surfaces\\n", id);
	}
	sender->setTimeoutUS(decision.next_us);
}
"""),
    # SwapWait: how iOS's waits end
    ("""		IOLockLock(fFB->fLock);
		if (swapID == 0 || swapID > fFB->fQueuedID) {
			/* SwapBegin without SwapEnd, or a bogus id: nothing will ever
			 * complete it. A defined error, not a zeroed success. */
			IOLockUnlock(fFB->fLock);
""", """		IOLockLock(fFB->fLock);
		for (uint32_t i = 0; i < 3; i++) {       /* kebab 0023 */
			fFB->fWaitArgs[i] = i < args->scalarInputCount ? args->scalarInput[i] : 0;
		}
		if (swapID == 0 || swapID > fFB->fQueuedID) {
			/* SwapBegin without SwapEnd, or a bogus id: nothing will ever
			 * complete it. A defined error, not a zeroed success. */
			fFB->fWaitNotFound++;           /* kebab 0023 */
			fFB->fWaitNotFoundID = swapID;
			fFB->fWaitNotFoundQueued = fFB->fQueuedID;
			IOLockUnlock(fFB->fLock);
"""),
    ("""		if (swapID <= fFB->fCompletedID) {
			IOLockUnlock(fFB->fLock);
			break;
		}
""", """		if (swapID <= fFB->fCompletedID) {
			fFB->fWaitAlready++;            /* kebab 0023 */
			IOLockUnlock(fFB->fLock);
			break;
		}
"""),
    ("""		ret = !fFB->availableLocked() ? kIOReturnNoDevice :
		    swapID <= fFB->fCompletedID ? kIOReturnSuccess : kIOReturnTimeout;
		IOLockUnlock(fFB->fLock);
""", """		ret = !fFB->availableLocked() ? kIOReturnNoDevice :
		    swapID <= fFB->fCompletedID ? kIOReturnSuccess : kIOReturnTimeout;
		if (ret == kIOReturnSuccess) {          /* kebab 0023 */
			fFB->fWaitOK++;
		} else if (ret == kIOReturnTimeout) {
			fFB->fWaitTimeout++;
		}
		IOLockUnlock(fFB->fLock);
"""),
    # the check itself, before the frame report
    ("""extern "C" void kebab_framebuffer_report(void);
extern "C" void
kebab_framebuffer_report(void)
""", """/*
 * kebab 0023: FBCHECK / FBREPAINT. Every panel row of the last presented swap against its source
 * row, through present()'s mapping (reads only: aligned 32-bit loads from the panel, as present()
 * stores). The console thread runs it; a copy on the vsync timer at the same moment shows up as a
 * few differing rows, so run it on a still screen.
 */
extern "C" void kebab_framebuffer_check(int repaint);
extern "C" void
kebab_framebuffer_check(int repaint)
{
	OSDictionary *matching = IOService::serviceMatching("AppleCLCD");
	OSIterator *iterator = matching ? IOService::getMatchingServices(matching) : NULL;
	OSSafeReleaseNULL(matching);
	IOService *service = iterator ? OSDynamicCast(IOService, iterator->getNextObject()) : NULL;
	AppleCLCD *fb = OSDynamicCast(AppleCLCD, service);
	if (fb == NULL || fb->fLock == NULL || fb->fPixels == 0 || fb->fWidth == 0 || fb->fWidth > 16384) {
		IOLog("KEBAB FB CHECK: no framebuffer\\n");
		OSSafeReleaseNULL(iterator);
		return;
	}
	uint8_t rec[KEBAB_FB_SWAP_REC_SIZE];
	uint32_t id, prev, queued, completed, nf_id, nf_queued;
	bool have, off, pending;
	uint64_t presented_at, swapped_at, ok, already, timedout, notfound, wargs[3];

	IOLockLock(fb->fLock);
	have = fb->fHaveLast;
	memcpy(rec, fb->fLastRec, sizeof(rec));
	id = fb->fLastID;
	prev = fb->fPrevLayer0;
	queued = fb->fQueuedID;
	completed = fb->fCompletedID;
	off = fb->fPowerOff;
	pending = fb->fPendingValid;
	presented_at = fb->fLastPresentTime;
	swapped_at = fb->fLastSwapTime;
	ok = fb->fWaitOK;
	already = fb->fWaitAlready;
	timedout = fb->fWaitTimeout;
	notfound = fb->fWaitNotFound;
	nf_id = fb->fWaitNotFoundID;
	nf_queued = fb->fWaitNotFoundQueued;
	memcpy(wargs, fb->fWaitArgs, sizeof(wargs));
	IOLockUnlock(fb->fLock);

	uint64_t now = mach_absolute_time(), p_ns = 0, s_ns = 0;
	absolutetime_to_nanoseconds(now - presented_at, &p_ns);
	absolutetime_to_nanoseconds(now - swapped_at, &s_ns);
	IOLog("KEBAB FB CHECK: last copied swap %u (%llu ms ago), last queued %u (%llu ms ago), completed %u, waiting %u, panel off %u\\n",
	    id, p_ns / 1000000, queued, s_ns / 1000000, completed, pending, off);
	IOLog("KEBAB FB CHECK: SwapWait %llu done after a wait, %llu already done, %llu timed out, %llu not found (last: id %u, %u queued); last call %llu/%llu/%llu\\n",
	    ok, already, timedout, notfound, nf_id, nf_queued, wargs[0], wargs[1], wargs[2]);
	if (!have) {
		IOLog("KEBAB FB CHECK: nothing copied yet\\n");
		OSSafeReleaseNULL(iterator);
		return;
	}

	uint32_t mask = get32(rec, 0x104);
	uint32_t *xoff = (uint32_t *)IOMalloc(sizeof(uint32_t) * fb->fWidth);
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS && xoff != NULL; layer++) {
		uint32_t sid = get32(rec, 0x54 + 4 * layer);
		const uint8_t *a = rec + 0x64 + 16 * layer;
		const uint8_t *b = rec + 0xc4 + 16 * layer;
		int32_t sx = (int32_t)get32(a, 0), sy = (int32_t)get32(a, 4);
		int32_t dx = (int32_t)get32(b, 0), dy = (int32_t)get32(b, 4);
		int32_t w = (int32_t)get32(b, 8), h = (int32_t)get32(b, 12);
		int32_t sw = (int32_t)get32(a, 8), sh = (int32_t)get32(a, 12);
		int32_t left, top, right, bottom;

		if (!(mask & (1u << layer)) || sid == 0) {
			continue;
		}
		KebabSurface *s = kebab_surface_copy(sid);
		if (s == NULL || s == fb->fSurface) {
			IOLog("KEBAB FB CHECK: layer %u surface %u: %s\\n", layer, sid, s ? "the panel itself" : "gone");
			OSSafeReleaseNULL(s);
			continue;
		}
		uintptr_t src = s->kernelAddress();
		if (w == 0 && h == 0) { w = (int32_t)s->width; h = (int32_t)s->height; }
		if (sw == 0 && sh == 0) { sw = w; sh = h; }
		bool valid = src && s->memory && s->planeCount == 0 && s->bytesPerElement == 4 &&
		    s->pixelFormat == KEBAB_FB_FORMAT_BGRA && s->width && s->height &&
		    s->width <= 16384 && s->height <= 16384 && sx >= 0 && sy >= 0 && sw > 0 && sh > 0 &&
		    (uint64_t)sx + sw <= s->width && (uint64_t)sy + sh <= s->height &&
		    s->bytesPerRow >= (uint64_t)s->width * 4 &&
		    (uint64_t)s->offset + (uint64_t)(sy + sh - 1) * s->bytesPerRow + (uint64_t)(sx + sw) * 4 <= s->memory->getLength() &&
		    (uint64_t)s->offset + (uint64_t)(sy + sh - 1) * s->bytesPerRow + (uint64_t)(sx + sw) * 4 <= s->allocSize &&
		    kebab_fb_panel_rect(dx, dy, w, h, fb->fLogicalW, fb->fLogicalH, fb->fWidth, fb->fHeight,
		    &left, &top, &right, &bottom);
		if (!valid) {
			IOLog("KEBAB FB CHECK: layer %u surface %u: not compared (format 0x%x, %u bytes an element)\\n",
			    layer, sid, s->pixelFormat, s->bytesPerElement);
			s->release();
			continue;
		}
		/* layer 0's surface presented before this one, if it has the same shape */
		KebabSurface *ps = layer == 0 && prev != 0 && prev != sid ? kebab_surface_copy(prev) : NULL;
		uintptr_t psrc = ps ? ps->kernelAddress() : 0;
		if (ps != NULL && (!psrc || ps == fb->fSurface || ps->width != s->width || ps->height != s->height ||
		    ps->bytesPerRow != s->bytesPerRow || ps->offset != s->offset || ps->pixelFormat != s->pixelFormat ||
		    ps->allocSize != s->allocSize)) {
			OSSafeReleaseNULL(ps);
			psrc = 0;
		}
		for (int32_t x = left; x < right; x++) {
			xoff[x] = (sx + kebab_fb_sample(x, fb->fWidth, fb->fLogicalW, dx, w, sw)) * 4;
		}
		uint32_t rows = 0, diff_rows = 0, prev_rows = 0, ranges = 0;
		int32_t start = -1;
		uint64_t range_pixels = 0, diff_pixels = 0;
		for (int32_t y = top; y < bottom; y++) {
			uint32_t iy = sy + kebab_fb_sample(y, fb->fHeight, fb->fLogicalH, dy, h, sh);
			volatile uint32_t *panel = (volatile uint32_t *)(fb->fPixels + (uint64_t)y * fb->fRowBytes);
			const uint8_t *row = (const uint8_t *)(src + s->offset + (uint64_t)iy * s->bytesPerRow);
			uint32_t bad = 0;
			for (int32_t x = left; x < right; x++) {
				uint32_t v;
				memcpy(&v, row + xoff[x], 4);
				bad += panel[x] != v;
			}
			rows++;
			if (bad != 0) {
				diff_rows++;
				diff_pixels += bad;
				if (psrc) {
					const uint8_t *prow = (const uint8_t *)(psrc + ps->offset + (uint64_t)iy * ps->bytesPerRow);
					uint32_t pbad = 0;
					for (int32_t x = left; x < right && pbad == 0; x++) {
						uint32_t v;
						memcpy(&v, prow + xoff[x], 4);
						pbad += panel[x] != v;
					}
					prev_rows += pbad == 0;
				}
				if (start < 0) {
					start = y;
					range_pixels = 0;
				}
				range_pixels += bad;
			}
			if (start >= 0 && (bad == 0 || y == bottom - 1)) {
				int32_t end = bad == 0 ? y - 1 : y;
				if (ranges < 12) {
					IOLog("KEBAB FB CHECK: layer %u panel rows %d-%d (surface rows %u-%u): %llu pixels differ\\n",
					    layer, start, end, sy + kebab_fb_sample(start, fb->fHeight, fb->fLogicalH, dy, h, sh),
					    sy + kebab_fb_sample(end, fb->fHeight, fb->fLogicalH, dy, h, sh), range_pixels);
				}
				ranges++;
				start = -1;
			}
		}
		if (psrc) {
			IOLog("KEBAB FB CHECK: layer %u surface %u (%ux%u): %u of %u panel rows differ (%llu pixels, %u ranges); %u of those rows equal surface %u, the one copied before\\n",
			    layer, sid, s->width, s->height, diff_rows, rows, diff_pixels, ranges, prev_rows, prev);
		} else {
			IOLog("KEBAB FB CHECK: layer %u surface %u (%ux%u): %u of %u panel rows differ (%llu pixels, %u ranges)\\n",
			    layer, sid, s->width, s->height, diff_rows, rows, diff_pixels, ranges);
		}
		OSSafeReleaseNULL(ps);
		s->release();
	}
	if (xoff != NULL) {
		IOFree(xoff, sizeof(uint32_t) * fb->fWidth);
	}
	if (repaint) {
		IOLockLock(fb->fLock);
		fb->fRepaintWanted = true;
		IOLockUnlock(fb->fLock);
		IOLog("KEBAB FB CHECK: swap %u is copied again at the next vsync unless a new swap comes first\\n", id);
	}
	OSSafeReleaseNULL(iterator);
}

extern "C" void kebab_framebuffer_report(void);
extern "C" void
kebab_framebuffer_report(void)
"""),
]

USB_EDITS = [
    ('#define UD_BATTERY_REPORT 86u   /* kebab 0022 */\n',
     '#define UD_BATTERY_REPORT 86u   /* kebab 0022 */\n#define UD_FB_CHECK 87u   /* kebab 0023 */\n#define UD_FB_REPAINT 88u   /* kebab 0023 */\n'),
    ('extern void kebab_battery_report(void);   /* kebab 0022 */\n',
     'extern void kebab_battery_report(void);   /* kebab 0022 */\nextern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */\n'),
    ("""		if (ud_command_seen(buf, received, "BATT?\\n", sizeof("BATT?\\n") - 1)) {
			return UD_BATTERY_REPORT;     /* kebab 0022 */
		}
""", """		if (ud_command_seen(buf, received, "BATT?\\n", sizeof("BATT?\\n") - 1)) {
			return UD_BATTERY_REPORT;     /* kebab 0022 */
		}
		if (ud_command_seen(buf, received, "FBCHECK\\n", sizeof("FBCHECK\\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
		if (ud_command_seen(buf, received, "FBREPAINT\\n", sizeof("FBREPAINT\\n") - 1)) {
			return UD_FB_REPAINT;         /* kebab 0023 */
		}
"""),
    ("""	} else if (command == UD_BATTERY_REPORT) {      /* kebab 0022 */
		kebab_battery_report();
""", """	} else if (command == UD_BATTERY_REPORT) {      /* kebab 0022 */
		kebab_battery_report();
	} else if (command == UD_FB_CHECK || command == UD_FB_REPAINT) {      /* kebab 0023 */
		kebab_framebuffer_check(command == UD_FB_REPAINT);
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
    if 'kebab_framebuffer_check' in fb.read_text():
        raise SystemExit('already patched')
    patch(fb, FB_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
