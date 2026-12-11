#!/usr/bin/env python3
"""A client's page tables cover the whole window it is given (kebab 0076, stage 3 step 5b; on top of 0075).

Run 110: when the owner scrolled the notification panel, backboardd's BoMap was refused four times with
kIOReturnNoResources (ENOSPC) at 127.3 s, and backboardd died (relaunched as pid 301), as in run 109.

For a map, ENOSPC can only mean the space ran out of table pages. A space had 64 16 KiB chunks, 256 table
pages: its root, the kernel's second- and third-level tables, and so about 252 third-level tables of 2 MiB
each, some 500 MiB of the 2,032 MiB window the decoder tells the runtime it has (GET_DEVICE_INFO). Table
pages are never given back while the space lives, so the limit is on the highest addresses ever used, not
on what is mapped now.

Now a space may have every table its window can need: 3 for the kernel's block (root, second, third
level), 2 second-level tables and 1,016 third-level tables for the window, 1,021 pages in 256 chunks
(KUC_CHUNKS, computed from the window and checked). They are still made only as needed: at most about
4 MiB a space, 16 MiB for all four.

With up to 256 chunks, KUCLeaf's search of them for each page's tables costs: on the host model a 2 MiB map
at the top of a full window took 800 us against 23 us low. KUCLeaf now tries the last table it found at
each level first (a map's pages share their tables); the space's memset at open and close clears it, and
table pages are not freed while the space lives, so a remembered entry stays right.

GPUSERVE's report adds the most table pages any space has had (tables_peak), the 4 KiB pages mapped now in
all spaces (leaves) and the most at once (leaves_peak), so the next run shows how far the runtime spreads
its addresses against what it really maps.

usage: patch-kebab-gpu-table-cover.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
('''    KUC_CHUNKS = 64,                    /* 16 KiB table chunks per space: 256 table pages */
''',
'''    /* kebab 0076: 16 KiB table chunks per space, four table pages each: enough for every table a space can need,
     * its root and the kernel's second- and third-level tables, and the second- and third-level tables of the
     * whole client window */
    KUC_CHUNKS = (3 + ((KEBAB_GPU_CLIENT_VA_END - 1) >> 30) - (KEBAB_GPU_CLIENT_VA_START >> 30) + 1 +
        ((KEBAB_GPU_CLIENT_VA_END - 1) >> 21) - (KEBAB_GPU_CLIENT_VA_START >> 21) + 1 + 3) / 4,
'''),
('''static_assert(KUC_FENCE_SPARE == 64, "a word of the fence page no one uses");
''',
'''static_assert(KUC_FENCE_SPARE == 64, "a word of the fence page no one uses");
static_assert(KUC_CHUNKS == 256 && KUC_CHUNKS * 4 >= 3 + 2 + 1016, "kebab 0076: the window's 1,016 third-level "
    "tables, its 2 second-level ones and the kernel's 3");
'''),
('''static uint64_t kuc_map_wait_us_max;
''',
'''static uint64_t kuc_map_wait_us_max;
/* kebab 0076: the most table pages any space has had; 4 KiB pages mapped now in all spaces, and the most at once */
static uint32_t kuc_tables_peak, kuc_leaves, kuc_leaves_peak;
'''),
('''    KGMBuffer chunk[KUC_CHUNKS];
''',
'''    KGMBuffer chunk[KUC_CHUNKS];
    uint64_t hint_entry[2];             /* kebab 0076: the last table KUCLeaf found at each level, and its entry */
    volatile uint64_t *hint_table[2];
'''),
('''        table = KUCTableCpu(s, table[index]);
        if (!table) {
''',
'''        /* kebab 0076: the last table found at this level first: a map's pages share their tables, and with the
         * whole window's tables a search through every chunk costs (under kuc_lock, as every caller) */
        const uint64_t entry = table[index];
        if (entry != s->hint_entry[level] || !s->hint_table[level]) {
            s->hint_table[level] = KUCTableCpu(s, entry);
            s->hint_entry[level] = entry;
        }
        table = s->hint_table[level];
        if (!table) {
'''),
('''    const uint32_t k = s->pages_used++;
''',
'''    const uint32_t k = s->pages_used++;
    if (s->pages_used > kuc_tables_peak) {
        kuc_tables_peak = s->pages_used;    /* kebab 0076 */
    }
'''),
('''    KUCD()->pages_unmapped += b->pages;
''',
'''    KUCD()->pages_unmapped += b->pages;
    kuc_leaves -= kuc_leaves < b->pages ? kuc_leaves : b->pages;  /* kebab 0076 */
'''),
('''    kuc_map_wait_us_max = 0;
''',
'''    kuc_map_wait_us_max = 0;
    kuc_tables_peak = kuc_leaves = kuc_leaves_peak = 0;   /* kebab 0076 */
'''),
('''        KUCD()->pages_mapped += b->pages;
    } else {
''',
'''        KUCD()->pages_mapped += b->pages;
        kuc_leaves += b->pages;         /* kebab 0076 */
        if (kuc_leaves > kuc_leaves_peak) {
            kuc_leaves_peak = kuc_leaves;
        }
    } else {
'''),
]

SERVE_EDITS = [
('''        "pin_refused=%u cp_moves=%u reason=%u map_waits=%u map_held=%u map_wait_us_max=%llu\\n", ksv_result,
''',
'''        "pin_refused=%u cp_moves=%u reason=%u map_waits=%u map_held=%u map_wait_us_max=%llu tables_peak=%u "
        "leaves=%u leaves_peak=%u\\n", ksv_result,
'''),
('''        (unsigned long long)kuc_map_wait_us_max);  /* kebab 0075 */
''',
'''        (unsigned long long)kuc_map_wait_us_max,   /* kebab 0075 */
        kuc_tables_peak, kuc_leaves, kuc_leaves_peak);  /* kebab 0076 */
'''),
]

EDITS = {CLIENT: CLIENT_EDITS, SERVE: SERVE_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0076' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0075' not in text:
            raise SystemExit(f'{name}: 0075 first')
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
