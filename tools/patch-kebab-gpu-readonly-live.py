#!/usr/bin/env python3
"""The pinned read-only imports' pages, looked at by the CPU: when pinned, when freed, and at each ACCEL? (kebab
0083, stage 3 step 5b; on top of 0082). Read-only: no register, no GPU command, nothing written but the core's own
counts.

Run 116 found the cover sheet's memory (Core Animation's, shared with another process, no file behind it) 99 % zero
pages when copied at the import. 0082 pins it and the GPU reads it live, and the sheet is still black on some boots
(117, 119, 120, 123) and right on others (118b, 121b, 122), decided per boot. Nothing has looked at the pinned pages
since: 0082's `zero_pages` counts copies alone. If the pages the GPU reads still hold zeros on a black boot, the
other process's drawing never reaches them; if they hold the picture, the black is made on the GPU's side.

A pinned import has no kernel mapping of its own. Its pages are its `pa[]`, the 4 KiB pages the GPU reads (and
that 0065's flush cleans by physical address); each is read through the kernel's physical-address map
(`phystokv`), only when `pmap_valid_address` says it is managed memory (otherwise counted as `unseen`). That is
what the CPUs see: the other process's last writes, which the flush before each submission pushes out for the GPU.
A page counts as zero when all its 512 words are zero; a word not zero ends the page's look.

- **Pinned:** each pinned import's zero pages right after its pages are found; per kind `pin_zero`.
- **Freed** (still pinned: before its pages are let go): per kind `freed`, `freed_pages`, `freed_zero` and
  `freed_blank` (all zeros); the last 32 one by one (KiB, life, pages, zero when pinned and when freed).
- **ACCEL?:** the pinned imports alive now, under the core's lock, tried for up to 200 ms (the report never waits
  on a stuck core; `scanned=0` if not had): per kind `now`, `now_pages`, `now_zero`, `now_blank`; the first 24
  one by one (KiB, age, pages, zero when pinned and now). The freed log is copied under the same lock.

usage: patch-kebab-gpu-readonly-live.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint32_t ro_pinned;                 /* kebab 0082: not a copy: the task's pages, no file's, prepared for the
                                         * device's reads and read live */
};
''',
r'''    uint32_t ro_pinned;                 /* kebab 0082: not a copy: the task's pages, no file's, prepared for the
                                         * device's reads and read live */
    uint32_t ro_slot;                   /* kebab 0083: a pinned import's kind, its index + 1 (0: none counted) */
    uint32_t ro_zero_pin;               /* kebab 0083: its zero 4 KiB pages when pinned */
};
'''),
(r'''    uint32_t pinned;                    /* kebab 0082 */
};
enum { KUC_RO_KINDS = 8, KUC_RO_RECENT = 32 };
''',
r'''    uint32_t pinned;                    /* kebab 0082 */
    /* kebab 0083: its pinned imports' zero 4 KiB pages when pinned; those freed, their pages, their zero pages
     * when freed, and those then all zeros */
    uint32_t pin_zero, freed, freed_pages, freed_zero, freed_blank;
};
enum { KUC_RO_KINDS = 8, KUC_RO_RECENT = 32 };
'''),
(r'''static uint64_t kuc_ro_pinned_kib;
static uint32_t kuc_dirty;''',
r'''static uint64_t kuc_ro_pinned_kib;
/* kebab 0083: the last KUC_RO_FREED_LOG pinned imports freed (KiB, life, pages, zero pages when pinned and when
 * freed, kind's index + 1), how many ever were, and pages not looked at (not managed memory). Under kuc_lock */
enum { KUC_RO_FREED_LOG = 32, KUC_RO_LIVE_LOG = 24 };
struct KUCRoLog {
    uint32_t kib, ms, pages, zero_pin, zero, slot;
};
static KUCRoLog kuc_ro_freed_log[KUC_RO_FREED_LOG];
static uint32_t kuc_ro_freed_logged, kuc_ro_unseen;
static uint32_t kuc_dirty;'''),
(r'''/* kebab 0081: a read-only import just copied: its copy's zero pages, whether its address and size are among the
 * last read-only imports, its kind (null: the region query failed) */
''',
r'''/* kebab 0083: a 4 KiB page the GPU reads, as the CPUs see it: through the kernel's physical-address map (a pinned
 * import has no kernel mapping of its own); null for a page outside managed memory */
#ifdef KGF_HOST
static const uint64_t *KGFHostPhysPage(uint64_t pa);
#else
extern "C" boolean_t pmap_valid_address(uint64_t pa);
extern "C" vm_map_address_t phystokv(uint64_t pa);
#endif
static const uint64_t *
KUCRoPhysPage(uint64_t pa)
{
#ifdef KGF_HOST
    return KGFHostPhysPage(pa);
#else
    if (!pmap_valid_address(pa) || !pmap_valid_address(pa + KUC_PAGE - 1)) {
        return nullptr;
    }
    return (const uint64_t *)phystokv(pa);
#endif
}
/* kebab 0083: under kuc_lock, a pinned import's zero 4 KiB pages among those the GPU reads, as the CPUs see them
 * now. A page outside managed memory is not looked at (counted in kuc_ro_unseen), nor counted as zero */
static uint32_t
KUCRoZeroLive(const KUCBo *b)
{
    uint32_t zero = 0;
    for (uint32_t p = 0; p < b->pages; ++p) {
        const uint64_t *w = KUCRoPhysPage(b->pa[p]);
        if (!w) {
            ++kuc_ro_unseen;
            continue;
        }
        uint64_t any = 0;
        for (uint32_t i = 0; i < KUC_PAGE / 8 && !any; ++i) {
            any = w[i];
        }
        zero += any ? 0 : 1;
    }
    return zero;
}
/* kebab 0081: a read-only import just copied: its copy's zero pages, whether its address and size are among the
 * last read-only imports, its kind (null: the region query failed) */
'''),
(r'''    c->pinned += b->ro_pinned;          /* kebab 0082 */
}
''',
r'''    c->pinned += b->ro_pinned;          /* kebab 0082 */
    if (b->ro_pinned) {                 /* kebab 0083 */
        c->pin_zero += b->ro_zero_pin;
        b->ro_slot = (uint32_t)(c - kuc_ro_kind) + 1;
    }
}
'''),
(r'''/* kebab 0081: a read-only import's copy freed: its life */
static void
KUCRoFreed(const KUCBo *b)
{
    const uint64_t ms = KGFNs(b->ro_born, mach_absolute_time()) / NSEC_PER_MSEC;
    ++kuc_ro_freed;
    kuc_ro_life_ms_sum += ms;
    if (ms > kuc_ro_life_ms_max) {
        kuc_ro_life_ms_max = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
    }
}
''',
r'''/* kebab 0081: a read-only import's copy freed: its life. kebab 0083: under kuc_lock; a pinned one's pages looked
 * at while still pinned (the caller lets them go after) */
static void
KUCRoFreed(const KUCBo *b)
{
    const uint64_t ms = KGFNs(b->ro_born, mach_absolute_time()) / NSEC_PER_MSEC;
    ++kuc_ro_freed;
    kuc_ro_life_ms_sum += ms;
    if (ms > kuc_ro_life_ms_max) {
        kuc_ro_life_ms_max = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
    }
    if (!b->ro_pinned || !b->prepared) {
        return;
    }
    const uint32_t zero = KUCRoZeroLive(b);
    if (b->ro_slot && b->ro_slot <= KUC_RO_KINDS) {
        KUCRoKindCount *c = &kuc_ro_kind[b->ro_slot - 1];
        ++c->freed;
        c->freed_pages += b->pages;
        c->freed_zero += zero;
        c->freed_blank += zero == b->pages ? 1 : 0;
    }
    KUCRoLog *l = &kuc_ro_freed_log[kuc_ro_freed_logged++ % KUC_RO_FREED_LOG];
    l->kib = (uint32_t)(b->bytes >> 10);
    l->ms = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
    l->pages = b->pages;
    l->zero_pin = b->ro_zero_pin;
    l->zero = zero;
    l->slot = b->ro_slot;
}
/* kebab 0083: console ACCEL?: the pinned imports alive now, their pages looked at, under the core's lock tried for
 * up to 200 ms (the report never waits on a stuck core). Per kind (index + 1; 0: none counted): imports, pages,
 * zero pages, those all zeros; the first KUC_RO_LIVE_LOG one by one, and how many there are; the freed log as it
 * stands, oldest first, its entries and how many were ever logged. False: the lock not had, nothing filled */
struct KUCRoLive {
    uint32_t imports, pages, zero, blank;
};
static bool
KUCRoLiveScan(KUCRoLive live[KUC_RO_KINDS + 1], KUCRoLog now[KUC_RO_LIVE_LOG], uint32_t *alive,
    KUCRoLog freed[KUC_RO_FREED_LOG], uint32_t *freed_n, uint32_t *freed_total)
{
    const uint64_t begin = mach_absolute_time();
    while (!IOLockTryLock(kuc_lock)) {
        if (KGFNs(begin, mach_absolute_time()) >= 200 * NSEC_PER_MSEC) {
            return false;
        }
        IOSleep(1);
    }
    const uint64_t at = mach_absolute_time();
    *alive = 0;
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        for (const KUCBo *b = kuc_space[slot].imports; b; b = b->inext) {
            if (!b->ro_pinned || !b->prepared) {
                continue;
            }
            const uint32_t zero = KUCRoZeroLive(b);
            KUCRoLive *k = &live[b->ro_slot <= KUC_RO_KINDS ? b->ro_slot : 0];
            ++k->imports;
            k->pages += b->pages;
            k->zero += zero;
            k->blank += zero == b->pages ? 1 : 0;
            if (*alive < KUC_RO_LIVE_LOG) {
                const uint64_t ms = KGFNs(b->ro_born, at) / NSEC_PER_MSEC;
                KUCRoLog *l = &now[*alive];
                l->kib = (uint32_t)(b->bytes >> 10);
                l->ms = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
                l->pages = b->pages;
                l->zero_pin = b->ro_zero_pin;
                l->zero = zero;
                l->slot = b->ro_slot;
            }
            ++*alive;
        }
    }
    const uint32_t logged = kuc_ro_freed_logged;
    *freed_total = logged;
    *freed_n = logged < KUC_RO_FREED_LOG ? logged : (uint32_t)KUC_RO_FREED_LOG;
    for (uint32_t i = 0; i < *freed_n; ++i) {
        freed[i] = kuc_ro_freed_log[(logged - *freed_n + i) % KUC_RO_FREED_LOG];
    }
    IOLockUnlock(kuc_lock);
    return true;
}
'''),
(r'''        kuc_ro_pinned_kib += b->bytes >> 10;
        KUCRoNote(b, &kind, spans, address);
''',
r'''        kuc_ro_pinned_kib += b->bytes >> 10;
        b->ro_zero_pin = KUCRoZeroLive(b);  /* kebab 0083: its pages as found */
        KUCRoNote(b, &kind, spans, address);
'''),
(r'''    kuc_ro_pinned = 0;                  /* kebab 0082 */
    kuc_ro_pinned_kib = 0;
''',
r'''    kuc_ro_pinned = 0;                  /* kebab 0082 */
    kuc_ro_pinned_kib = 0;
    kuc_ro_freed_logged = kuc_ro_unseen = 0;            /* kebab 0083 */
'''),
]

SERVE_EDITS = [
(r'''/* Console ACCEL? after the opens: GPUSERVE's state, read without the core's lock (counts only) */
''',
r'''/* Console ACCEL? after the opens: GPUSERVE's state, read without the core's lock (counts only). kebab 0083: but
 * the pinned imports' pages, looked at under it (KUCRoLiveScan) */
'''),
(r'''            c->zero_pages, c->blank, c->again, c->pinned);  /* kebab 0082 */
    }
''',
r'''            c->zero_pages, c->blank, c->again, c->pinned);  /* kebab 0082 */
    }
    /* kebab 0083: the pinned imports' pages as the CPUs see them: when pinned, when freed, now */
    static KUCRoLive live[KUC_RO_KINDS + 1];  /* the console's: one report at a time; off the kernel stack */
    static KUCRoLog now[KUC_RO_LIVE_LOG], freed[KUC_RO_FREED_LOG];
    memset(live, 0, sizeof(live));
    memset(now, 0, sizeof(now));
    memset(freed, 0, sizeof(freed));
    uint32_t alive = 0, freed_n = 0, freed_total = 0;
    const bool scanned = KUCRoLiveScan(live, now, &alive, freed, &freed_n, &freed_total);
    printf("KEBAB GPUSERVE: ro live; scanned=%u alive=%u unseen=%u freed_logged=%u\n", scanned ? 1u : 0u, alive,
        kuc_ro_unseen, freed_total);
    for (uint32_t n = 0; n < kuc_ro_kinds && n < KUC_RO_KINDS; ++n) {
        const KUCRoKindCount *c = &kuc_ro_kind[n];
        const KUCRoLive *k = &live[n + 1];
        if (!c->pinned && !k->imports) {
            continue;
        }
        printf("KEBAB GPUSERVE: ro kind %u pinned; pin_zero=%u freed=%u freed_pages=%u freed_zero=%u freed_blank=%u "
            "now=%u now_pages=%u now_zero=%u now_blank=%u\n", n, c->pin_zero, c->freed, c->freed_pages, c->freed_zero,
            c->freed_blank, k->imports, k->pages, k->zero, k->blank);
    }
    if (live[0].imports) {
        printf("KEBAB GPUSERVE: ro kind none pinned; now=%u now_pages=%u now_zero=%u now_blank=%u\n",
            live[0].imports, live[0].pages, live[0].zero, live[0].blank);
    }
    for (uint32_t i = 0; scanned && i < alive && i < KUC_RO_LIVE_LOG; ++i) {
        const KUCRoLog *l = &now[i];
        printf("KEBAB GPUSERVE: ro now %u; kind=%d kib=%u age_ms=%u pages=%u zero_pin=%u zero_now=%u\n", i + 1,
            (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero);
    }
    for (uint32_t i = 0; scanned && i < freed_n; ++i) {
        const KUCRoLog *l = &freed[i];
        printf("KEBAB GPUSERVE: ro freed %u; kind=%d kib=%u life_ms=%u pages=%u zero_pin=%u zero_free=%u\n",
            freed_total - freed_n + i + 1, (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero);
    }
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
        if 'kebab 0083' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0082' not in text:
            raise SystemExit(f'{name}: 0082 first')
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
