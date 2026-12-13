#!/usr/bin/env python3
"""Console GPUPERF, the GPU's performance counters (kebab 0094, stage 3 step 5b, speed; on top of 0093).

GPUPERF (131; a GPU command, run on the console's GPU thread like GPUSPEED) opens a client through
AGXDeviceUserClient with the kernel as the task. Its first run of a boot arms 69 counters in 7 blocks (RBBM, CP,
SP, TP, RB, CCU, UCHE): one command buffer waits for the GPU to idle, writes the 69 select registers (a CP_TYPE4
packet a block) and waits for idle again, as Turnip's performance queries and Mesa's fdperf do. Every run reads
CP_ALWAYS_ON_COUNTER, RBBM_PERFCTR_CP_0 (GPU cycles) and the 69 counters by CP_REG_TO_MEM, and the selects back.
The arming's reading is the base; later ones print each count's growth since. A reading whose selects, CNTL or
CP_PERFCTR_CP_SEL_0 differ from the arming's is marked stale and the next GPUPERF arms again. No other register
is written; no change to what anything else does. KebabNativeA650Perf.h says which counters and why.

KEBAB GPUPERF: armed; arms= sel_ok=/69 first_bad= cntl= sel0= cycles= ticks= wall_us=
KEBAB GPUPERF: time; readings= since_ms= ticks= cycles= khz= sel_ok=/69 first_bad= cntl= sel0= stale= wall_us=
KEBAB GPUPERF: rbbm|cp|sp1|sp2|sp3|tp1|tp2|rb|ccu|uche1|uche2; key=growth ...
KEBAB GPUPERF: end; result= failed_step= why= mode=arm|read words= faults= spaces= unprinted=

usage: patch-kebab-gpu-perf.py XNU_TREE PERF_H
PERF_H is the new header (KebabNativeA650Perf.h, the one tools/host-tests/gpu-perf ran); it is copied into
iokit/Kernel/arm unchanged.
"""
import sys
from pathlib import Path

PERF = 'iokit/Kernel/arm/KebabNativeA650Perf.h'
ATTACH = 'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp'
USB = 'bsd/dev/kebab_usb.c'

ATTACH_EDITS = [
(r'''#include "KebabNativeA650Speed.h"        /* kebab 0078 */
''',
r'''#include "KebabNativeA650Speed.h"        /* kebab 0078 */
#include "KebabNativeA650Perf.h"         /* kebab 0094 */
'''),
]

USB_EDITS = [
(r'''#define UD_UFS_REPORT 130u         /* kebab 0089 */
extern void kebab_ufs_report(void);              /* kebab 0089 */
''',
r'''#define UD_UFS_REPORT 130u         /* kebab 0089 */
extern void kebab_ufs_report(void);              /* kebab 0089 */
#define UD_GPU_PERF 131u           /* kebab 0094 */
extern void kebab_gpu_perf(void);                /* kebab 0094 */
'''),
(r'''		if (ud_command_seen(buf, received, "UFS?\n", sizeof("UFS?\n") - 1)) {
			return UD_UFS_REPORT;         /* kebab 0089 */
		}
''',
r'''		if (ud_command_seen(buf, received, "UFS?\n", sizeof("UFS?\n") - 1)) {
			return UD_UFS_REPORT;         /* kebab 0089 */
		}
		if (ud_command_seen(buf, received, "GPUPERF\n", sizeof("GPUPERF\n") - 1)) {
			return UD_GPU_PERF;           /* kebab 0094 */
		}
'''),
(r'''	case UD_GPU_SPEED:                                       /* kebab 0078: the GPU's speed */
		return TRUE;
''',
r'''	case UD_GPU_SPEED:                                       /* kebab 0078: the GPU's speed */
	case UD_GPU_PERF:                                        /* kebab 0094: the GPU's counters */
		return TRUE;
'''),
(r'''	case UD_GPU_SPEED:                                       /* kebab 0078 */
		return TRUE;
''',
r'''	case UD_GPU_SPEED:                                       /* kebab 0078 */
	case UD_GPU_PERF:                                        /* kebab 0094 */
		return TRUE;
'''),
(r'''	} else if (command == UD_GPU_SPEED) {        /* kebab 0078 */
		kebab_gpu_speed_test();
''',
r'''	} else if (command == UD_GPU_SPEED) {        /* kebab 0078 */
		kebab_gpu_speed_test();
	} else if (command == UD_GPU_PERF) {         /* kebab 0094 */
		kebab_gpu_perf();
'''),
]

EDITS = {ATTACH: ATTACH_EDITS, USB: USB_EDITS}


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    header = Path(sys.argv[2]).read_text()
    if 'kebab 0094' not in header or 'KEBAB_NATIVE_A650_PERF_H' not in header:
        raise SystemExit(f'{sys.argv[2]}: not 0094\'s header')
    if (tree / PERF).exists():
        raise SystemExit(f'{PERF}: already exists')
    if 'kebab 0093' not in (tree / 'iokit/Kernel/arm/KebabNativeA650Serve.h').read_text():
        raise SystemExit('0093 first')
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0094' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    (tree / PERF).write_text(header)
    print('created', tree / PERF)
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
