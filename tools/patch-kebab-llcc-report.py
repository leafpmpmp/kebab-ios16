#!/usr/bin/env python3
"""A read-only system-cache and GPU speed-bin report (kebab 0097, on top of 0096).

Adds osfmk/kern/kebab_llcc.c (tools/kebab_llcc.c) and console command LLCC? (132). It prints, for the 16
slices of SM8250's system cache (LLCC), each slice's status and slice-table entry as Linux's llcc-qcom.c
lays them out, the cache's version and bank count, and the GPU's speed-bin fuse (QFPROM byte 0x19b, bits
7:5; only those 3 bits). No register write anywhere; it takes no lock, as DDR? and UFS? do.

Why: Linux switches on the GPU's two cache slices (12, and 11 for its page-table walks) and the CPUs'
(1); nothing in our kernel does, and run 158 showed the GPU waits on memory latency. Android's table for
the speed bin says how fast this GPU may run (bin 3 stops at 525 MHz, and we run 587).

usage: patch-kebab-llcc-report.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

USB_EDITS = [
    ('#define UD_GPU_PERF 131u           /* kebab 0094 */\nextern void kebab_gpu_perf(void);                /* kebab 0094 */\n',
     '#define UD_GPU_PERF 131u           /* kebab 0094 */\nextern void kebab_gpu_perf(void);                /* kebab 0094 */\n'
     '#define UD_LLCC_REPORT 132u        /* kebab 0097 */\nextern void kebab_llcc_report(void);             /* kebab 0097 */\n'),
    ("""		if (ud_command_seen(buf, received, "GPUPERF\\n", sizeof("GPUPERF\\n") - 1)) {
			return UD_GPU_PERF;           /* kebab 0094 */
		}
""", """		if (ud_command_seen(buf, received, "GPUPERF\\n", sizeof("GPUPERF\\n") - 1)) {
			return UD_GPU_PERF;           /* kebab 0094 */
		}
		if (ud_command_seen(buf, received, "LLCC?\\n", sizeof("LLCC?\\n") - 1)) {
			return UD_LLCC_REPORT;        /* kebab 0097 */
		}
"""),
    ("""	} else if (command == UD_UFS_REPORT) {          /* kebab 0089: read-only, takes no lock */
		kebab_ufs_report();
""", """	} else if (command == UD_UFS_REPORT) {          /* kebab 0089: read-only, takes no lock */
		kebab_ufs_report();
	} else if (command == UD_LLCC_REPORT) {         /* kebab 0097: read-only, takes no lock */
		kebab_llcc_report();
		kebab_usb_log_flush();
"""),
]
FILES_OLD = 'osfmk/kern/kebab_ddr.c\t\t\tstandard\n'
FILES_NEW = FILES_OLD + 'osfmk/kern/kebab_llcc.c\t\t\tstandard\n'


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    if (tree / 'osfmk/kern/kebab_llcc.c').exists():
        raise SystemExit('already patched')
    if 'kebab 0094' not in (tree / 'bsd/dev/kebab_usb.c').read_text():
        raise SystemExit('0094 first')
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'osfmk/conf/files', [(FILES_OLD, FILES_NEW)])
    (tree / 'osfmk/kern/kebab_llcc.c').write_text((tools / 'kebab_llcc.c').read_text())
    print('added', tree / 'osfmk/kern/kebab_llcc.c')


if __name__ == '__main__':
    main()
