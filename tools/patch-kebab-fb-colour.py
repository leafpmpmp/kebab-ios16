#!/usr/bin/env python3
"""FBCOLOR?: the colours the panel is sent (kebab 0100). Reads only.

The purple tint (run 167) stays with new textures zeroed, and a camera frame shows a small magenta cast over the
whole screen. Whether iOS's own greys are neutral tells a rendering fault from the panel's missing calibration. The
kernel's framebuffer copy is bit for bit, so the panel's pixels are iOS's, as the panel is sent them.

FBCOLOR? on the console, from the console thread:
  - the panel's size, the last copied swap and how long ago, whether the panel is off;
  - each layer of that swap: its surface, pixel format, bytes an element and size (a w40a layer is converted to
    8 bits by kpf_gop_pixel(), the same curve for each channel, so a neutral grey stays neutral);
  - every second pixel of every second panel row (aligned 32-bit loads, as FBCHECK reads; it stops on a panic):
    pure white and pure black counts; grey-ish pixels (channels at most 48 apart) in eight brightness bins, with
    how many are exactly grey and their mean r-g and b-g; and a 6 x 12 grid of mean colours.
Run it on a still screen: a copy while it reads mixes two frames.

Changes:
  - iokit/Kernel/arm/KebabFramebufferColour.h (new, from tools/): the measure, plain C, shared with the host test;
  - iokit/Kernel/arm/KebabFramebuffer.cpp: kebab_framebuffer_colour(), after FBCHECK's function;
  - bsd/dev/kebab_usb.c: the command FBCOLOR? (UD_FB_COLOUR, 133), handled as LLCC? is: the report, then a flush.

usage: patch-kebab-fb-colour.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

HEADER = 'iokit/Kernel/arm/KebabFramebufferColour.h'

FB_EDITS = [
    ('#include "KebabPixelFormat.h"\n',
     '#include "KebabPixelFormat.h"\n#include "KebabFramebufferColour.h"   /* kebab 0100 */\n'),
    ('''/* kebab 0025: FBREC. The last 8 queued swap records, non-zero 32-bit words as offset:value. */
''', '''/*
 * kebab 0100: FBCOLOR?. The colours the panel is sent: the last copied swap's layers and their formats, then
 * every second pixel of every second panel row (aligned 32-bit loads, as FBCHECK reads): grey-ish pixels by
 * brightness, how many are exactly grey, their mean r-g and b-g, and a grid of mean colours
 * (KebabFramebufferColour.h). Reads only. Run it on a still screen: a copy meanwhile mixes two frames.
 */
extern "C" void kebab_framebuffer_colour(void);
extern "C" void
kebab_framebuffer_colour(void)
{
	OSDictionary *matching = IOService::serviceMatching("AppleCLCD");
	OSIterator *iterator = matching ? IOService::getMatchingServices(matching) : NULL;
	OSSafeReleaseNULL(matching);
	IOService *service = iterator ? OSDynamicCast(IOService, iterator->getNextObject()) : NULL;
	AppleCLCD *fb = OSDynamicCast(AppleCLCD, service);
	if (fb == NULL || fb->fLock == NULL || fb->fPixels == 0 || fb->fWidth == 0 || fb->fWidth > 16384 ||
	    fb->fHeight == 0 || fb->fHeight > 16384 || fb->fRowBytes < fb->fWidth * 4) {
		IOLog("KEBAB FB COLOR: no framebuffer\\n");
		OSSafeReleaseNULL(iterator);
		return;
	}
	uint8_t rec[KEBAB_FB_SWAP_REC_SIZE];
	uint32_t id;
	bool have, off;
	uint64_t presented_at, ns = 0;

	IOLockLock(fb->fLock);
	have = fb->fHaveLast;
	memcpy(rec, fb->fLastRec, sizeof(rec));
	id = fb->fLastID;
	off = fb->fPowerOff;
	presented_at = fb->fLastPresentTime;
	IOLockUnlock(fb->fLock);
	absolutetime_to_nanoseconds(mach_absolute_time() - presented_at, &ns);
	IOLog("KEBAB FB COLOR: panel %ux%u, last copied swap %u (%llu ms ago), panel off %u\\n", fb->fWidth, fb->fHeight,
	    have ? id : 0, have ? ns / 1000000 : 0, off);
	uint32_t mask = have ? get32(rec, 0x104) : 0;
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS; layer++) {
		uint32_t sid = get32(rec, 0x54 + 4 * layer);
		if (!(mask & (1u << layer)) || sid == 0) {
			continue;
		}
		KebabSurface *s = kebab_surface_copy(sid);
		if (s == NULL) {
			IOLog("KEBAB FB COLOR: layer %u surface %u: gone\\n", layer, sid);
			continue;
		}
		IOLog("KEBAB FB COLOR: layer %u surface %u: format 0x%x, %u bytes an element, %ux%u%s\\n", layer, sid,
		    s->pixelFormat, s->bytesPerElement, s->width, s->height, s == fb->fSurface ? ", the panel itself" : "");
		s->release();
	}
	struct kfc_stats *st = (struct kfc_stats *)IOMallocZero(sizeof(struct kfc_stats));
	if (st == NULL) {
		IOLog("KEBAB FB COLOR: no memory\\n");
		OSSafeReleaseNULL(iterator);
		return;
	}
	uint64_t t0 = mach_absolute_time(), read_ns = 0;
	for (uint32_t y = 0; y < fb->fHeight; y++) {
		if (panic_active()) {
			IOFree(st, sizeof(struct kfc_stats));
			OSSafeReleaseNULL(iterator);
			return;
		}
		kfc_row(st, (const volatile uint32_t *)(fb->fPixels + (uint64_t)y * fb->fRowBytes), y, fb->fWidth,
		    fb->fHeight);
	}
	absolutetime_to_nanoseconds(mach_absolute_time() - t0, &read_ns);
	IOLog("KEBAB FB COLOR: %llu pixels taken (every %u of every %u rows) in %llu ms, %llu pure white, %llu pure black\\n",
	    st->pixels, KFC_STEP, KFC_STEP, read_ns / 1000000, st->white, st->black);
	char text[128];
	for (uint32_t bin = 0; bin < KFC_BINS; bin++) {
		kfc_bin_text(text, sizeof(text), st, bin);
		IOLog("KEBAB FB COLOR: %s\\n", text);
	}
	for (uint32_t r = 0; r < KFC_ROWS; r++) {
		kfc_row_text(text, sizeof(text), st, r);
		IOLog("KEBAB FB COLOR: %s\\n", text);
	}
	IOFree(st, sizeof(struct kfc_stats));
	OSSafeReleaseNULL(iterator);
}

/* kebab 0025: FBREC. The last 8 queued swap records, non-zero 32-bit words as offset:value. */
'''),
]

USB_EDITS = [
    ('extern void kebab_llcc_report(void);             /* kebab 0097 */\n',
     'extern void kebab_llcc_report(void);             /* kebab 0097 */\n'
     '#define UD_FB_COLOUR 133u          /* kebab 0100 */\n'
     'extern void kebab_framebuffer_colour(void);      /* kebab 0100 */\n'),
    ('''		if (ud_command_seen(buf, received, "FBCHECK\\n", sizeof("FBCHECK\\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
''', '''		if (ud_command_seen(buf, received, "FBCHECK\\n", sizeof("FBCHECK\\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
		if (ud_command_seen(buf, received, "FBCOLOR?\\n", sizeof("FBCOLOR?\\n") - 1)) {
			return UD_FB_COLOUR;          /* kebab 0100 */
		}
'''),
    ('''	} else if (command == UD_FB_CHECK || command == UD_FB_REPAINT) {      /* kebab 0023 */
		kebab_framebuffer_check(command == UD_FB_REPAINT);
		kebab_usb_log_flush();
''', '''	} else if (command == UD_FB_CHECK || command == UD_FB_REPAINT) {      /* kebab 0023 */
		kebab_framebuffer_check(command == UD_FB_REPAINT);
		kebab_usb_log_flush();
	} else if (command == UD_FB_COLOUR) {      /* kebab 0100: read-only */
		kebab_framebuffer_colour();
		kebab_usb_log_flush();
'''),
]


def patched(text, edits, name):
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    return text


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    usb, fb = tree / 'bsd/dev/kebab_usb.c', tree / 'iokit/Kernel/arm/KebabFramebuffer.cpp'
    if (tree / HEADER).exists() or 'kebab 0100' in usb.read_text() or 'kebab 0100' in fb.read_text():
        raise SystemExit('already patched')
    if 'kebab 0097' not in usb.read_text():
        raise SystemExit('0097 first')
    texts = {usb: patched(usb.read_text(), USB_EDITS, 'kebab_usb.c'),
             fb: patched(fb.read_text(), FB_EDITS, 'KebabFramebuffer.cpp')}
    for path, text in texts.items():
        path.write_text(text)
        print('patched', path)
    (tree / HEADER).write_text((tools / 'KebabFramebufferColour.h').read_text())
    print('added', tree / HEADER)


if __name__ == '__main__':
    main()
