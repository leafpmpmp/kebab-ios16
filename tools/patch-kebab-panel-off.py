#!/usr/bin/env python3
"""Screen off switches the panel's display off (kebab 0029, on top of 0028).

Display off has been a black frame plus brightness 0 (DCS 0x51, 0009/0016). The panel still drives
its pixels at level 0, so the 8T panel's faulty columns (a hardware fault, also on the fastboot
screen) stay faintly lit while the screen is off (owner, 2026-12-08: "still welcome if you can make
it entirely off").

Now, when /chosen/hios-panel-off = 1, display off also sends the panel MIPI DCS set_display_off
(0x28) and enter_sleep_mode (0x10) after the brightness write, and display on sends exit_sleep_mode
(0x11), waits the spec's 120 ms and sends set_display_on (0x29) before brightness is restored: what
Android's panel driver sends at every screen off and on. Run 41 sent 0x28/0x29 alone: they worked
(power mode 0x98 / 0x9c) but the faulty columns stayed lit with the display off, so sleep, which
also stops the panel's booster, is added. The fork's DSI PIO path
(KebabDsiPioCore.h) writes only DCS 0x51, as one long-write header (word count 3) and one payload
word, behind an allow-list of exact values (KebabNativeDsiProbe.h). The two new commands go the same
way, a long write with a word count of 1 (header 0xc0390001, payload 0xffffff28 / 0xffffff29, the
same 8 bytes), with every precondition, poll and restore step unchanged. Each is checked by reading
the panel's power mode (DCS 0x0a, bit 2 = display on). Display on retries 3 times as 0016 does.

usage: patch-kebab-panel-off.py XNU_TREE
"""
import sys
from pathlib import Path

CORE_EDITS = [
    (""" if(writing){if(command!=0x51||requested||brightness>2047)return o->error=22;o->value=brightness;}
""", """ if(writing==2){if((command!=0x10&&command!=0x11&&command!=0x28&&command!=0x29)||requested||brightness)return o->error=22;} /* kebab 0029 */
 else if(writing){if(command!=0x51||requested||brightness>2047)return o->error=22;o->value=brightness;}
"""),
    ("""    kebab_dsi_pio_write(io,o,0x17c,writing?0xc0390003u:0x00370002u)||
    kebab_dsi_pio_write(io,o,0x17c,writing?(0xff000051u|((brightness>>8)<<8)|((brightness&255)<<16)):(0xa0060000u|command))){""",
     """    kebab_dsi_pio_write(io,o,0x17c,writing==2?0xc0390001u:writing?0xc0390003u:0x00370002u)||
    kebab_dsi_pio_write(io,o,0x17c,writing==2?(0xffffff00u|command):
        writing?(0xff000051u|((brightness>>8)<<8)|((brightness&255)<<16)):(0xa0060000u|command))){"""),
    ("""static int KebabDsiPioBrightness(const KebabDsiPioIo *io,unsigned value,KebabDsiPioObservation *o)
{return kebab_dsi_pio_transfer(io,0x51,0,value,1,o);}
""", """static int KebabDsiPioBrightness(const KebabDsiPioIo *io,unsigned value,KebabDsiPioObservation *o)
{return kebab_dsi_pio_transfer(io,0x51,0,value,1,o);}
/* kebab 0029: DCS enter/exit_sleep_mode (0x10/0x11) and set_display_off/on (0x28/0x29), no
 * parameters, sent as the brightness write is: one long-write header with a word count of 1, then
 * the command byte. */
static int KebabDsiPioCommand(const KebabDsiPioIo *io,unsigned command,KebabDsiPioObservation *o)
{return kebab_dsi_pio_transfer(io,command,0,0,2,o);}
"""),
]

PROBE_EDITS = [
    ("""||value==0xc0390003||((value&0xff00f8ffu)==0xff000051u);""",
     """||value==0xc0390003||((value&0xff00f8ffu)==0xff000051u)||
  value==0xc0390001||value==0xffffff10||value==0xffffff11||value==0xffffff28||value==0xffffff29; /* kebab 0029 */"""),
    ("""static int kebab_native_backlight_queue(const void *record,size_t bytes)
{""", """/* kebab 0029: the panel off: display off (DCS 0x28), then sleep (0x10, which also stops its booster);
 * on: sleep out (0x11), the spec's 120 ms, then display on (0x29). Checked by the power mode (DCS
 * 0x0a: bit 7 booster, bit 4 sleep out, bit 2 display on; awake and on reads 0x9c). Normal thread
 * context with the DSI lock held. */
static int kebab_native_panel_display_locked(bool on,uint32_t *mode)
{
 KebabNativeDisplayMaps m={};KebabDsiPioObservation sent={},read={};int error=12;
 if(!panic_active()&&kebab_dsi_probe_maps(&m)){
  KebabDsiPioIo io={&m,kebab_dsi_probe_read,kebab_dsi_probe_write,kebab_clock_test_delay};
  if(on){
   error=KebabDsiPioCommand(&io,0x11,&sent);
   if(!error){IOSleep(120);error=KebabDsiPioCommand(&io,0x29,&sent);}
  } else {
   error=KebabDsiPioCommand(&io,0x28,&sent);
   if(!error){error=KebabDsiPioCommand(&io,0x10,&sent);if(!error)IOSleep(10);}
  }
  if(!error)error=KebabDsiPioRead(&io,0x0a,1,&read);
  if(!error&&mode)*mode=read.value;
  if(!error&&(((read.value&0x14)==0x14)!=on))error=71;
 }
 kebab_dsi_probe_unmap(&m);return error;
}
static int kebab_native_backlight_queue(const void *record,size_t bytes)
{"""),
]

FB_EDITS = [
    ("""#include "KebabNativeDsiProbe.h"
""", """#include <pexpert/device_tree.h>        /* kebab 0029 */
#include "KebabNativeDsiProbe.h"
"""),
    ("""static bool kebab_fb_dark;
static uint32_t kebab_fb_dark_saved;
""", """static bool kebab_fb_dark;
static uint32_t kebab_fb_dark_saved;
static bool kebab_fb_panel_dark;        /* kebab 0029: the panel's display is off (DCS 0x28) */

/* kebab 0029: /chosen/hios-panel-off = 1: display off also switches the panel's display off. */
static bool
kebab_fb_panel_off_wanted(void)
{
    static int wanted = -1;
    if (wanted < 0) {
        DTEntry chosen;
        const void *data = NULL;
        unsigned int size = 0;
        uint32_t on = 0;
        if (SecureDTLookupEntry(NULL, "/chosen", &chosen) == kSuccess &&
            SecureDTGetProperty(chosen, "hios-panel-off", &data, &size) == kSuccess &&
            data != NULL && size >= sizeof(on)) {
            memcpy(&on, data, sizeof(on));
        }
        wanted = on == 1;
    }
    return wanted == 1;
}
"""),
    ("""        IOLog("KEBAB FB PANEL: display off, DCS51 %u -> 0 error %d%s\\n", level, error,
            error ? "; counted as dark, display on restores" : "");
""", """        IOLog("KEBAB FB PANEL: display off, DCS51 %u -> 0 error %d%s\\n", level, error,
            error ? "; counted as dark, display on restores" : "");
        if (!error && kebab_fb_panel_off_wanted()) {
            uint32_t mode = 0;
            int off_error = kebab_native_panel_display_locked(false, &mode);
            if (!off_error) kebab_fb_panel_dark = true;
            IOLog("KEBAB FB PANEL: display off, DCS28+10 error %d power mode 0x%02x\\n", off_error, mode);
        }
"""),
    ("""    } else if (!off && kebab_fb_dark) {
        int error = 5;
""", """    } else if (!off && kebab_fb_dark) {
        int error = 5;
        if (kebab_fb_panel_dark) {          /* kebab 0029: the panel's display first */
            uint32_t mode = 0;
            int on_error = 5;
            for (unsigned attempt = 0; attempt < 3 && on_error; attempt++) {
                on_error = kebab_native_panel_display_locked(true, &mode);
            }
            if (!on_error) kebab_fb_panel_dark = false;
            IOLog("KEBAB FB PANEL: display on, DCS11+29 error %d power mode 0x%02x\\n", on_error, mode);
        }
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
    arm = Path(sys.argv[1]) / 'iokit/Kernel/arm'
    if 'KebabDsiPioCommand' in (arm / 'KebabDsiPioCore.h').read_text():
        raise SystemExit('already patched')
    patch(arm / 'KebabDsiPioCore.h', CORE_EDITS)
    patch(arm / 'KebabNativeDsiProbe.h', PROBE_EDITS)
    patch(arm / 'KebabFramebuffer.cpp', FB_EDITS)


if __name__ == '__main__':
    main()
