#!/usr/bin/env python3
"""Make display off really dark the panel (on top of 0008).

Phase 6, touch boot (2026-12-07): when backboardd turns the display off, the
kernel only paints the framebuffer black (AppleCLCD::blank); the panel stays
lit, so its line defects stay visible. The fork's DSIPROBE console test
(kebab_native_dsi_probe: reads DCS 0A/52/DA/DB/DC, lowers DCS 51 by 1/8 for
120 ms, restores and reads back) passed on this phone: power mode 0x9c,
brightness 399/2047, panel id a5/05/01. The fork's DSI path can only send
DCS 51 (brightness), so "off" here means brightness 0.

Changes (iokit/Kernel/arm/KebabFramebuffer.cpp, AppleCLCD::powerChangeAction):
  1. The first display-on request runs the same qualification once
     (kebab_native_dsi_probe; it refuses a second attempt, so the DSIPROBE
     console command then reports "already-attempted").
  2. Display off, once qualified: after the black frame, DCS 51 = 0 with
     readback; the previous level is kept. Not while the boot logo is
     deliberately retained.
  3. Display on after a dark off: restore the kept level, up to 3 tries,
     even if a failed write cleared kebab_brightness_ready, so the panel is
     never left dark.
  Each change logs one KEBAB FB PANEL line.

usage: patch-kebab-fb-panel-off.py path/to/KebabFramebuffer.cpp
"""
import sys
from pathlib import Path

ACTION_ANCHOR = "IOReturn\nAppleCLCD::powerChangeAction(OSObject *owner, void *request, void *, void *, void *)\n{\n"
HELPER = r'''/*
 * kebab 0009: display off darkens the panel. The panel is self-scan and the
 * DSI path only sends DCS 51, so off = brightness 0 after the black frame and
 * on = the kept level. Qualified once by kebab_native_dsi_probe (the DSIPROBE
 * test) at the first display-on; until it passes, off is a black frame only.
 * Runs on fWorkLoop (powerChangeAction), in thread context.
 */
static bool kebab_fb_dark;
static uint32_t kebab_fb_dark_saved;

static void
kebab_fb_panel_power(bool off, bool keep_boot_logo)
{
    if (!off && !kebab_dsi_probe_started) {
        kebab_native_dsi_probe();
    }
    if (kebab_dsi_lock == NULL || panic_active()) return;
    IOLockLock(kebab_dsi_lock);
    if (off && !kebab_fb_dark && !keep_boot_logo && kebab_brightness_ready) {
        uint32_t level = kebab_brightness_applied;
        int error = kebab_native_backlight_apply_locked(0);
        if (!error) {
            kebab_fb_dark = true;
            kebab_fb_dark_saved = level;
        }
        IOLog("KEBAB FB PANEL: display off, DCS51 %u -> 0 error %d\n", level, error);
    } else if (!off && kebab_fb_dark) {
        int error = 5;
        for (unsigned attempt = 0; attempt < 3 && error; attempt++) {
            error = kebab_native_backlight_apply_locked(kebab_fb_dark_saved);
            if (!error) kebab_brightness_ready = 1;
        }
        if (!error) kebab_fb_dark = false;
        IOLog("KEBAB FB PANEL: display on, DCS51 0 -> %u error %d\n", kebab_fb_dark_saved, error);
    }
    IOLockUnlock(kebab_dsi_lock);
}

'''

OLD_END = """    IOLog("KEBAB FB: display %s\\n", off ? "off" : "on");
    return kIOReturnSuccess;
}
"""
NEW_END = """    if (!panic_active()) kebab_fb_panel_power(off, keep_boot_logo);
    IOLog("KEBAB FB: display %s\\n", off ? "off" : "on");
    return kIOReturnSuccess;
}
"""


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    if 'kebab_fb_panel_power' in text:
        raise SystemExit('already patched')
    for old in (ACTION_ANCHOR, OLD_END):
        if text.count(old) != 1:
            raise SystemExit(f'expected exactly one copy of:\n{old}')
    text = text.replace(ACTION_ANCHOR, HELPER + ACTION_ANCHOR).replace(OLD_END, NEW_END)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
