#!/usr/bin/env python3
"""A swap copies a surface only once the GPU has finished it; GPUSERVE's map counts on a line of their own
(kebab 0077, stage 3 step 5b; on top of 0076).

Run 111: backboardd kept its process through the owner's whole test (no refusal of a map, no fault), and the
colours were right, but the screen flickered while the owner moved between the home screen, the App Library
and the widget page. The owner's video shows frames with the wallpaper alone, no icons, once for 2.5 s while
scrolling the App Library; the camera caught the home screen shown for one frame on the widget page.

The swap's GPU wait (0070, KebabNativeA650Surface.h) had 100 ms a vsync tick (KEBAB_FB_GPU_WAIT_MS). Its rule
was that the copy goes ahead whatever the wait returns: a frame may be shown before the GPU finished it. With
the GPU at 27 ms a commit on average (138 ms at most), commits queue up: from commit to completion took 60 ms
on average and up to 827 ms. And the wait is for the process's newest submission (the kernel does not know
which import a job writes), so the queue behind the frame counts too. In the 60 s of the owner's video 50
swaps timed out, 38 did not wait (stuck after a timeout) and 6 did not get the core's lock in time; each
copied a surface the GPU was still drawing: the wallpaper's pass done and not the icons', or the frame drawn
into that buffer before.

houji's runtime can report a command buffer scheduled while its batch is held in a group, but a batch that
names a wrapped image (the surface the display copies) takes the held group to the kernel in its own call. So
the kernel knows the frame's last work by the time the swap comes, and waiting longer is enough: the budget is
now 1 s a tick. A hang ends the wait at once through the engine's verdict (ENXIO); after a wait that ran out,
the next ones do not wait while no fence retires (stuck), as before. While the GPU is behind, the display now
shows the last finished frame for longer instead of an unfinished one; the vsync tick waits, so CoreAnimation
is told of fewer vsyncs and queues less.

The kernel's printf cuts a line at 255 bytes, so GPUSERVE's report lost 0075's and 0076's counts at its end
(run 111 never showed them). They are now a line of their own:
KEBAB GPUSERVE: maps; waits= held= wait_us_max= tables_peak= leaves= leaves_peak=

usage: patch-kebab-gpu-swap-wait.py XNU_TREE
"""
import sys
from pathlib import Path

FB = 'iokit/Kernel/arm/KebabFramebuffer.cpp'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

FB_EDITS = [
('''/* kebab 0070 (stage 3 step 4c): before a surface is copied, what the GPU wrote to it is waited for and put in
 * the CPU's view (KebabNativeA650Surface.h): KEBAB_FB_GPU_WAIT_MS for all the surfaces a vsync tick (or the
 * power-off drain) copies, each given what is left (fGpuDeadline). It returns at once while no process draws
 * on the GPU; whatever it returns, the copy goes ahead. */
''',
'''/* kebab 0070 (stage 3 step 4c): before a surface is copied, what the GPU wrote to it is waited for and put in
 * the CPU's view (KebabNativeA650Surface.h): KEBAB_FB_GPU_WAIT_MS for all the surfaces a vsync tick (or the
 * power-off drain) copies, each given what is left (fGpuDeadline). It returns at once while no process draws
 * on the GPU; whatever it returns, the copy goes ahead.
 * kebab 0077: 1 s, not 100 ms: with the GPU behind, a frame's work took longer than 100 ms to finish, and the
 * copy showed it unfinished (the wallpaper alone, or the frame before in that buffer). A hang ends the wait at
 * once (the engine's verdict), and after a wait that ran out the next ones do not wait while no fence retires. */
'''),
('''#define KEBAB_FB_GPU_WAIT_MS            100
''',
'''#define KEBAB_FB_GPU_WAIT_MS            1000    /* kebab 0077 */
'''),
]

SERVE_EDITS = [
('''        "pin_refused=%u cp_moves=%u reason=%u map_waits=%u map_held=%u map_wait_us_max=%llu tables_peak=%u "
        "leaves=%u leaves_peak=%u\\n", ksv_result,
''',
'''        "pin_refused=%u cp_moves=%u reason=%u\\n", ksv_result,
'''),
('''        kuc_pin_refused, kgf_cp_moves, z->reason, kuc_map_waits, kuc_map_held,
        (unsigned long long)kuc_map_wait_us_max,   /* kebab 0075 */
        kuc_tables_peak, kuc_leaves, kuc_leaves_peak);  /* kebab 0076 */
''',
'''        kuc_pin_refused, kgf_cp_moves, z->reason);
    /* kebab 0077: a line of their own: the kernel's printf cuts a line at 255 bytes (0075's and 0076's counts) */
    printf("KEBAB GPUSERVE: maps; waits=%u held=%u wait_us_max=%llu tables_peak=%u leaves=%u leaves_peak=%u\\n",
        kuc_map_waits, kuc_map_held, (unsigned long long)kuc_map_wait_us_max, kuc_tables_peak, kuc_leaves,
        kuc_leaves_peak);
'''),
]

EDITS = {FB: FB_EDITS, SERVE: SERVE_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0077' in text:
            raise SystemExit(f'{name}: already patched')
        if name == SERVE and 'kebab 0076' not in text:
            raise SystemExit(f'{name}: 0076 first')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
