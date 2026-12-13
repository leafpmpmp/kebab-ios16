#!/usr/bin/env python3
"""GPUPERF's countables changed to split the 2D engine's pixels into copies and clears (kebab 0095, stage 3 step
5b, speed; on top of 0094).

Run 147: the 2D engine is alive 85 % of a frame's GPU time and writes 16.3 M pixels a command buffer, 4.85 M of them
metal2vulkan's shadow copies by its own count; the rest most likely Turnip's sysmem clears, which are 2D blits. A
copy reads its source through the texture units and the colour cache, a clear reads nothing. Six counters that
told little in run 147 are swapped for the 2D engine's own (Mesa's a6xx_perfcntrs.xml):
  TP  LATENCY_CYCLES (2), LATENCY_TRANS (3), STARVE_CYCLES_SP (55)   -> 2D_OUTPUT_PIXELS (33), 2D_OUTPUT_PIXELS_POINT
      (34), 2D_OUTPUT_PIXELS_BILINEAR (35): the source pixels the 2D engine fetched (LATENCY_TRANS read 0, and
      LATENCY_CYCLES and STARVE_CYCLES_SP grew faster than the clock);
  RB  STARVE_CYCLES_SP (5)                                           -> 2D_STARVE_CYCLES_SRC (25) (it read 0);
  CCU STALL_CYCLES_RB_COLOR_RETURN (2), PARTIAL_BLOCK_READ (8)      -> 2D_RD_REQ (27), 2D_WR_REQ (28) (1 % and 0.3 %).
The same 69 select registers, written the same way; only the values and the lines' keys change.

usage: patch-kebab-gpu-perf-split.py PERF_H
Edits KebabNativeA650Perf.h in place (the tree's, or a copy for the host test).
"""
import sys
from pathlib import Path

EDITS = [
(''' * The words (KPFArm, KPFReadWords), the reading (KPFRead) and the lines (KPFFormat) are host-tested
 * (tools/host-tests/gpu-perf) on a CP model.
 */''',
''' * The words (KPFArm, KPFReadWords), the reading (KPFRead) and the lines (KPFFormat) are host-tested
 * (tools/host-tests/gpu-perf) on a CP model.
 *
 * kebab 0095: six countables swapped to split the 2D engine's pixels into copies and clears (run 147: it is alive
 * 85 % of a frame's GPU time). A copy reads its source through TP and the CCU, a clear reads nothing: TP's
 * 2D_OUTPUT_PIXELS (and its point and bilinear parts) for TP's latency counts and SP starve, RB's
 * 2D_STARVE_CYCLES_SRC for its SP starve, CCU's 2D_RD_REQ and 2D_WR_REQ for its colour-return stall and partial
 * reads.
 */'''),
('''    {3, 0, "busy"}, {3, 1, "st_uche"}, {3, 2, "lat"}, {3, 3, "lat_n"}, {3, 6, "l1"}, {3, 7, "l1_miss"},
    /* TP: BUSY_CYCLES STALL_CYCLES_UCHE LATENCY_CYCLES LATENCY_TRANS L1_CACHELINE_REQUESTS _MISSES */
    {3, 10, "px"}, {3, 11, "f16"}, {3, 12, "f32"}, {3, 13, "quads"}, {3, 55, "starve_sp"}, {3, 56, "starve_uche"},
    /* OUTPUT_PIXELS FILTER_WORKLOAD_16BIT _32BIT QUADS_RECEIVED STARVE_CYCLES_SP _UCHE */''',
'''    {3, 0, "busy"}, {3, 1, "st_uche"}, {3, 33, "px2d"}, {3, 34, "px2d_pt"}, {3, 6, "l1"}, {3, 7, "l1_miss"},
    /* TP: BUSY_CYCLES STALL_CYCLES_UCHE 2D_OUTPUT_PIXELS 2D_OUTPUT_PIXELS_POINT L1_CACHELINE_REQUESTS _MISSES */
    {3, 10, "px"}, {3, 11, "f16"}, {3, 12, "f32"}, {3, 13, "quads"}, {3, 35, "px2d_bil"}, {3, 56, "starve_uche"},
    /* OUTPUT_PIXELS FILTER_WORKLOAD_16BIT _32BIT QUADS_RECEIVED 2D_OUTPUT_PIXELS_BILINEAR STARVE_CYCLES_UCHE */'''),
('''    {4, 0, "busy"}, {4, 44, "st_ccu"}, {4, 5, "starve_sp"}, {4, 14, "c_rd"}, {4, 15, "c_wr"}, {4, 29, "px3d"},
    {4, 23, "alive2d"}, {4, 28, "px2d"},
    /* RB: BUSY_CYCLES STALL_CYCLES_CCU STARVE_CYCLES_SP C_READ C_WRITE 3D_PIXELS 2D_ALIVE_CYCLES 2D_VALID_PIXELS */''',
'''    {4, 0, "busy"}, {4, 44, "st_ccu"}, {4, 25, "starve_src2d"}, {4, 14, "c_rd"}, {4, 15, "c_wr"}, {4, 29, "px3d"},
    {4, 23, "alive2d"}, {4, 28, "px2d"},
    /* RB: BUSY_CYCLES STALL_CYCLES_CCU 2D_STARVE_CYCLES_SRC C_READ C_WRITE 3D_PIXELS 2D_ALIVE_CYCLES
     * 2D_VALID_PIXELS */'''),
('''    {5, 0, "busy"}, {5, 2, "st_color"}, {5, 5, "blocks"}, {5, 7, "hits"}, {5, 8, "partial"},
    /* CCU: BUSY_CYCLES STALL_CYCLES_RB_COLOR_RETURN COLOR_BLOCKS COLOR_BLOCK_HIT PARTIAL_BLOCK_READ */''',
'''    {5, 0, "busy"}, {5, 27, "rd2d"}, {5, 5, "blocks"}, {5, 7, "hits"}, {5, 28, "wr2d"},
    /* CCU: BUSY_CYCLES 2D_RD_REQ COLOR_BLOCKS COLOR_BLOCK_HIT 2D_WR_REQ */'''),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    p = Path(sys.argv[1])
    text = p.read_text()
    if 'kebab 0094' not in text:
        raise SystemExit(f'{p}: 0094 first')
    if 'kebab 0095' in text:
        raise SystemExit(f'{p}: already patched')
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{p}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    p.write_text(text)
    print('patched', p)


if __name__ == '__main__':
    main()
