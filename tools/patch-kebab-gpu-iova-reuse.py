#!/usr/bin/env python3
"""A GPU address freed by its client can be mapped again at once (kebab 0075, stage 3 step 5b; on top of
0074).

Run 109 (0074's records): on the first swipe of the lock screen backboardd's BoMap was refused with
kIOReturnBadArgument, the device's memory ran out from the runtime's view, and backboardd died a
millisecond later (its fence wait aborted). Run 108b's DeviceLost after the App Library is the same
start, most likely.

The cause is a mismatch of the two sides' rules about when an address is free again:
  - houji's Turnip (tu_knl_darwin.cc) keeps a finished object until the work submitted before it was
    finished has retired, then calls BoFree, and on success gives the address back to its allocator
    at once. Its next BoMap may use it.
  - Our decoder hands a freed object to the core with the connection's newest fence (KGDRelease), and
    the core clears its page-table entries only once that fence retires (KUCReap). The boot self-test
    relies on that: GPUCLIENT's step 15 frees an object while a job that reads it still runs.
During an animation the connection always has newer work in flight, so the entries outlive the free,
and the next map over them finds a leaf in use: EEXIST, kIOReturnBadArgument.

Fixed in the map, not the free, so the free keeps its meaning: KUCMapOp first reaps what has retired;
if released objects of the same space still hold part of the range, it waits for the newest of their
fences (KUCDrainSeq, under kuc_lock as KUCRoom waits for ring space), reaps, checks the engine's
verdict and the space again, and maps. Still held after that (the GPU lost: nothing is reaped) is
EEXIST as before. A live object's range is refused as before, without a wait. The waits, those still
held and the longest wait are counted in GPUSERVE's report.

usage: patch-kebab-gpu-iova-reuse.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
('''static uint32_t kuc_unsure, kuc_core_verdicts, kuc_import_flushes, kuc_pin_refused;
''',
'''static uint32_t kuc_unsure, kuc_core_verdicts, kuc_import_flushes, kuc_pin_refused;
/* kebab 0075: maps that waited for released objects still holding their range, those still held after, the longest */
static uint32_t kuc_map_waits, kuc_map_held;
static uint64_t kuc_map_wait_us_max;
'''),
('''    kuc_unsure = kuc_core_verdicts = kuc_import_flushes = kuc_pin_refused = 0;
''',
'''    kuc_unsure = kuc_core_verdicts = kuc_import_flushes = kuc_pin_refused = 0;
    kuc_map_waits = kuc_map_held = 0;   /* kebab 0075 */
    kuc_map_wait_us_max = 0;
'''),
('''/* Every page's leaf free first (tables made as needed), then all written, cleaned per table */
static int
KUCMapOp(void *, void *space, void *bo, uint64_t iova, uint32_t writable)
{
''',
'''/* kebab 0075: under kuc_lock, whether released objects of space s, waiting for their fence, still hold part of
 * [iova, iova + pages * 4 KiB); if so, the newest of their fences in *fence */
static bool
KUCGraveHolds(const KUCSpace *s, uint64_t iova, uint32_t pages, uint32_t *fence)
{
    const uint64_t end = iova + (uint64_t)pages * KUC_PAGE;
    bool held = false;
    for (const KUCBo *g = kuc_grave; g; g = g->next) {
        if (g->space != s || !g->mapped || g->iova >= end || iova >= g->iova + (uint64_t)g->pages * KUC_PAGE) {
            continue;
        }
        if (!held || (int32_t)((uint32_t)g->release_fence - *fence) > 0) {
            *fence = (uint32_t)g->release_fence;
        }
        held = true;
    }
    return held;
}

/* kebab 0075: under kuc_lock, released objects of space s still holding the range waited for and reaped. houji's
 * Turnip frees an object once the work before its release has retired and maps over its address at once; the
 * core keeps a released object's entries until the connection's newest fence at the free retires. */
static int
KUCMapClear(KUCSpace *s, uint64_t iova, uint32_t pages)
{
    uint32_t fence = 0;
    KUCReap();
    if (!KUCGraveHolds(s, iova, pages, &fence)) {
        return 0;
    }
    ++kuc_map_waits;
    const uint64_t begin = mach_absolute_time();
    int error = KUCDrainSeq(fence);
    const uint64_t us = KGFNs(begin, mach_absolute_time()) / NSEC_PER_USEC;
    if (us > kuc_map_wait_us_max) {
        kuc_map_wait_us_max = us;
    }
    if (!error) {
        error = KUCCheck();
    }
    if (!error) {
        KUCReap();
        if (KUCGraveHolds(s, iova, pages, &fence)) {
            ++kuc_map_held;
            error = EEXIST;
        }
    }
    if (!error) {
        error = KUCUsable(s);           /* a recovery during the wait may have lost its context */
    }
    return error;
}

/* Every page's leaf free first (tables made as needed), then all written, cleaned per table */
static int
KUCMapOp(void *, void *space, void *bo, uint64_t iova, uint32_t writable)
{
'''),
('''    if (!error) {
        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    for (uint32_t i = 0; !error && i < b->pages; ++i) {
        volatile uint64_t *leaf = KUCLeaf(s, (uint32_t)(iova + (uint64_t)i * KUC_PAGE), true, &error);
''',
'''    if (!error) {
        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    if (!error) {
        error = KUCMapClear(s, iova, b->pages);     /* kebab 0075 */
    }
    for (uint32_t i = 0; !error && i < b->pages; ++i) {
        volatile uint64_t *leaf = KUCLeaf(s, (uint32_t)(iova + (uint64_t)i * KUC_PAGE), true, &error);
'''),
]

SERVE_EDITS = [
('''        "pin_refused=%u cp_moves=%u reason=%u\\n", ksv_result, __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE),
''',
'''        "pin_refused=%u cp_moves=%u reason=%u map_waits=%u map_held=%u map_wait_us_max=%llu\\n", ksv_result,
        __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE),
'''),
('''        kuc_pin_refused, kgf_cp_moves, z->reason);
''',
'''        kuc_pin_refused, kgf_cp_moves, z->reason, kuc_map_waits, kuc_map_held,
        (unsigned long long)kuc_map_wait_us_max);  /* kebab 0075 */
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
        if 'kebab 0075' in text:
            raise SystemExit(f'{name}: already patched')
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
