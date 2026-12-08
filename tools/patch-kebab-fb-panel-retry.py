#!/usr/bin/env python3
"""A failed "display off" brightness write still counts as dark (kebab 0016, on top of 0009).

Run 18 (2026-12-08 08:27): the first display off logged "DCS51 399 -> 0 error 5". The write
goes out before the read-back that checks it; error 5 is the DSI path's register check
(clock, power domain or controller) failing, so the 0 had most likely reached the panel. 0009
set kebab_fb_dark only when the write succeeded, and display on restores only when
kebab_fb_dark is set; the failed write had also cleared kebab_brightness_ready, which stops
both later display-off writes and iOS's own brightness requests. The panel stayed black,
through every power press, until a reboot.

Now display off marks the panel dark and keeps the level whatever the write returned, so the
next display on restores it (up to 3 tries, as 0009 does, which sets kebab_brightness_ready
again when one succeeds). If all 3 fail, the panel stays marked dark and the next display on
tries again.

usage: patch-kebab-fb-panel-retry.py path/to/KebabFramebuffer.cpp
"""
import sys
from pathlib import Path

OLD = """        int error = kebab_native_backlight_apply_locked(0);
        if (!error) {
            kebab_fb_dark = true;
            kebab_fb_dark_saved = level;
        }
        IOLog("KEBAB FB PANEL: display off, DCS51 %u -> 0 error %d\\n", level, error);
"""
NEW = """        int error = kebab_native_backlight_apply_locked(0);
        /* kebab 0016: dark even if the write reports an error: it may have reached the panel (run 18) */
        kebab_fb_dark = true;
        kebab_fb_dark_saved = level;
        IOLog("KEBAB FB PANEL: display off, DCS51 %u -> 0 error %d%s\\n", level, error,
            error ? "; counted as dark, display on restores" : "");
"""


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    if text.count(OLD) != 1:
        raise SystemExit(f'{path}: the display-off write of 0009 is not as expected')
    path.write_text(text.replace(OLD, NEW))
    print('patched', path)


if __name__ == '__main__':
    main()
