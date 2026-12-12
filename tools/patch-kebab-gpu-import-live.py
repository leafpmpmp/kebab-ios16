#!/usr/bin/env python3
"""Every pinned import's pages, looked at by the CPU: when pinned, when freed, and at each ACCEL?, by writable or
read-only and its region's kind (kebab 0084, stage 3 step 5b; on top of 0083). Read-only: no register, no GPU
command, nothing written but the core's own counts.

0083 looked at the pinned read-only imports alone. Runs 124 (black) and 125 (normal) showed them the same on both
kinds of boot: the cover sheet's big Core Animation buffers (1.7 to 9 MiB) all zeros from pin to free, the small
ones with content. Not looked at: the writable imports, among them the IOSurfaces the plug-in imports for textures
(`F tex ... s13`) and its no-copy buffers. A surface the GPU only reads (a wallpaper or a snapshot another process
draws) that is blank on black boots alone would be the next lead.

Now every import whose own pages are pinned (a writable one, or 0082's read-only pinned one; not 0080's copies)
gets a kind: writable or not, and its region in the task's map by 0081's short query (user tag, a file behind it,
share mode, protection, submap depth; the read-only pinned ones reuse the query already made). Up to 12 kinds, then
a catch-all (`w=2`) for the rest and for imports whose region query failed. Its pages are looked at as 0083 does
(KUCRoZeroLive: the 4 KiB pages the GPU reads, through the kernel's physical-address map, managed memory only):

- **Pinned:** per kind `imports`, `kib`, `pages`, `pin_zero`.
- **Freed** (still pinned; a writable one after 0065's flush, so what the GPU wrote is in the CPU's view): per kind
  `freed`, `freed_pages`, `freed_zero`, `freed_blank`, and `freed_wr`, those mapped writable by a submission
  (0070's `written`: the GPU could write it, not that it did). Imports of 1 MiB or more, the last 32 one by one.
- **ACCEL?:** the pinned imports alive now, under the core's lock tried for up to 200 ms: per kind `now`,
  `now_pages`, `now_zero`, `now_blank`, `now_wr`; those of 1 MiB or more, the first 24 one by one.

usage: patch-kebab-gpu-import-live.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint32_t ro_zero_pin;               /* kebab 0083: its zero 4 KiB pages when pinned */
};
''',
r'''    uint32_t ro_zero_pin;               /* kebab 0083: its zero 4 KiB pages when pinned */
    uint32_t im_slot;                   /* kebab 0084: a pinned import's kind (writable or not), index + 1; 0: none */
    uint32_t im_zero_pin;               /* kebab 0084: its zero 4 KiB pages when pinned */
    uint64_t im_born;                   /* kebab 0084: when pinned (mach time) */
};
'''),
(r'''static uint32_t kuc_ro_freed_logged, kuc_ro_unseen;
''',
r'''static uint32_t kuc_ro_freed_logged, kuc_ro_unseen;
/* kebab 0084: every import whose own pages are pinned (writable, or 0082's read-only pinned; not a copy), by writable
 * or not and its region's kind; the last entry (writable 2) takes the rest and those whose region query failed. Its
 * pages looked at when pinned, when freed and at ACCEL?; imports of KUC_IM_BIG_PAGES or more freed, the last
 * KUC_IM_LOG one by one. Under kuc_lock */
struct KUCImKindCount {
    uint32_t writable;
    KUCRoKind kind;
    uint32_t imports, pages, pin_zero, freed, freed_pages, freed_zero, freed_blank, freed_wr;
    uint64_t kib;
};
enum { KUC_IM_KINDS = 12, KUC_IM_LOG = 32, KUC_IM_LIVE_LOG = 24, KUC_IM_BIG_PAGES = 256 };
struct KUCImLog {
    uint32_t kib, ms, pages, zero_pin, zero, slot, wr;
};
static KUCImKindCount kuc_im_kind[KUC_IM_KINDS + 1];
static uint32_t kuc_im_kinds, kuc_im_other, kuc_im_unknown;
static KUCImLog kuc_im_freed_log[KUC_IM_LOG];
static uint32_t kuc_im_freed_logged;
'''),
(r'''/* The caller's whole 16 KiB pages pinned; only the 4 KiB pages asked for are the object's */
static int
KUCMemImport(KUCBo *b, void *task, uint64_t address)
''',
r'''/* kebab 0084: under kuc_lock, an import whose own pages were just pinned: its kind (the read-only pinned one's from
 * the query already made, `k`; otherwise queried now), its pages as found */
static void
KUCImNote(KUCBo *b, void *task, uint64_t address, const KUCRoKind *k)
{
    KUCRoKind kind = {};
    uint32_t spans = 0;
    if (!k && KUCRoRegion(task, address, b->bytes, &kind, &spans)) {
        k = &kind;
    }
    const uint32_t writable = b->read_only ? 0 : 1;
    KUCImKindCount *c = nullptr;
    for (uint32_t i = 0; k && i < kuc_im_kinds && !c; ++i) {
        c = kuc_im_kind[i].writable == writable && !memcmp(&kuc_im_kind[i].kind, k, sizeof(*k)) ? &kuc_im_kind[i] :
            nullptr;
    }
    if (k && !c && kuc_im_kinds < KUC_IM_KINDS) {
        c = &kuc_im_kind[kuc_im_kinds++];
        c->writable = writable;
        c->kind = *k;
    }
    if (!c) {
        if (k) {
            ++kuc_im_other;
        } else {
            ++kuc_im_unknown;
        }
        c = &kuc_im_kind[KUC_IM_KINDS];
        c->writable = 2;
    }
    b->im_zero_pin = b->ro_pinned ? b->ro_zero_pin : KUCRoZeroLive(b);
    b->im_born = mach_absolute_time();
    b->im_slot = (uint32_t)(c - kuc_im_kind) + 1;
    ++c->imports;
    c->pages += b->pages;
    c->kib += b->bytes >> 10;
    c->pin_zero += b->im_zero_pin;
}
/* kebab 0084: under kuc_lock, a noted import freed, its pages still pinned (a writable one already flushed: what
 * the GPU wrote is in the CPU's view) */
static void
KUCImFreed(const KUCBo *b)
{
    const uint32_t zero = KUCRoZeroLive(b);
    const uint32_t wr = b->written ? 1 : 0;
    KUCImKindCount *c = &kuc_im_kind[b->im_slot - 1];
    ++c->freed;
    c->freed_pages += b->pages;
    c->freed_zero += zero;
    c->freed_blank += zero == b->pages ? 1 : 0;
    c->freed_wr += wr;
    if (b->pages < KUC_IM_BIG_PAGES) {
        return;
    }
    const uint64_t ms = KGFNs(b->im_born, mach_absolute_time()) / NSEC_PER_MSEC;
    KUCImLog *l = &kuc_im_freed_log[kuc_im_freed_logged++ % KUC_IM_LOG];
    l->kib = (uint32_t)(b->bytes >> 10);
    l->ms = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
    l->pages = b->pages;
    l->zero_pin = b->im_zero_pin;
    l->zero = zero;
    l->slot = b->im_slot;
    l->wr = wr;
}
/* kebab 0084: console ACCEL?: the noted imports alive now, their pages looked at, under the core's lock tried for
 * up to 200 ms. Per kind (index; the last the catch-all): imports, pages, zero pages, those all zeros, those mapped
 * writable by a submission; the first KUC_IM_LIVE_LOG of KUC_IM_BIG_PAGES or more one by one, and how many there
 * are; the freed log as it stands, oldest first, its entries and how many were ever logged. False: the lock not had,
 * nothing filled */
struct KUCImLive {
    uint32_t imports, pages, zero, blank, wr;
};
static bool
KUCImLiveScan(KUCImLive live[KUC_IM_KINDS + 1], KUCImLog now[KUC_IM_LIVE_LOG], uint32_t *alive, uint32_t *big,
    KUCImLog freed[KUC_IM_LOG], uint32_t *freed_n, uint32_t *freed_total)
{
    const uint64_t begin = mach_absolute_time();
    while (!IOLockTryLock(kuc_lock)) {
        if (KGFNs(begin, mach_absolute_time()) >= 200 * NSEC_PER_MSEC) {
            return false;
        }
        IOSleep(1);
    }
    const uint64_t at = mach_absolute_time();
    *alive = *big = 0;
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        for (const KUCBo *b = kuc_space[slot].imports; b; b = b->inext) {
            if (!b->im_slot || !b->prepared) {
                continue;
            }
            const uint32_t zero = KUCRoZeroLive(b);
            const uint32_t wr = b->written ? 1 : 0;
            KUCImLive *k = &live[b->im_slot - 1];
            ++k->imports;
            k->pages += b->pages;
            k->zero += zero;
            k->blank += zero == b->pages ? 1 : 0;
            k->wr += wr;
            ++*alive;
            if (b->pages < KUC_IM_BIG_PAGES) {
                continue;
            }
            if (*big < KUC_IM_LIVE_LOG) {
                const uint64_t ms = KGFNs(b->im_born, at) / NSEC_PER_MSEC;
                KUCImLog *l = &now[*big];
                l->kib = (uint32_t)(b->bytes >> 10);
                l->ms = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
                l->pages = b->pages;
                l->zero_pin = b->im_zero_pin;
                l->zero = zero;
                l->slot = b->im_slot;
                l->wr = wr;
            }
            ++*big;
        }
    }
    const uint32_t logged = kuc_im_freed_logged;
    *freed_total = logged;
    *freed_n = logged < KUC_IM_LOG ? logged : (uint32_t)KUC_IM_LOG;
    for (uint32_t i = 0; i < *freed_n; ++i) {
        freed[i] = kuc_im_freed_log[(logged - *freed_n + i) % KUC_IM_LOG];
    }
    IOLockUnlock(kuc_lock);
    return true;
}
/* The caller's whole 16 KiB pages pinned; only the 4 KiB pages asked for are the object's */
static int
KUCMemImport(KUCBo *b, void *task, uint64_t address)
'''),
(r'''        b->ro_zero_pin = KUCRoZeroLive(b);  /* kebab 0083: its pages as found */
        KUCRoNote(b, &kind, spans, address);
    }
    return 0;
}
''',
r'''        b->ro_zero_pin = KUCRoZeroLive(b);  /* kebab 0083: its pages as found */
        KUCRoNote(b, &kind, spans, address);
    }
    KUCImNote(b, task, address, b->ro_pinned ? &kind : nullptr);   /* kebab 0084 */
    return 0;
}
'''),
(r'''    if (b->read_only && b->ro_born) {
        KUCRoFreed(b);                  /* kebab 0081 */
    }
''',
r'''    if (b->read_only && b->ro_born) {
        KUCRoFreed(b);                  /* kebab 0081 */
    }
    if (b->im_slot && b->prepared) {
        KUCImFreed(b);                  /* kebab 0084: still pinned; a writable one flushed just above */
    }
'''),
(r'''    kuc_ro_freed_logged = kuc_ro_unseen = 0;            /* kebab 0083 */
''',
r'''    kuc_ro_freed_logged = kuc_ro_unseen = 0;            /* kebab 0083 */
    memset(kuc_im_kind, 0, sizeof(kuc_im_kind));        /* kebab 0084 */
    memset(kuc_im_freed_log, 0, sizeof(kuc_im_freed_log));
    kuc_im_kinds = kuc_im_other = kuc_im_unknown = kuc_im_freed_logged = 0;
'''),
]

SERVE_EDITS = [
(r'''        printf("KEBAB GPUSERVE: ro freed %u; kind=%d kib=%u life_ms=%u pages=%u zero_pin=%u zero_free=%u\n",
            freed_total - freed_n + i + 1, (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero);
    }
''',
r'''        printf("KEBAB GPUSERVE: ro freed %u; kind=%d kib=%u life_ms=%u pages=%u zero_pin=%u zero_free=%u\n",
            freed_total - freed_n + i + 1, (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero);
    }
    /* kebab 0084: every pinned import's pages, by writable or not and region kind */
    static KUCImLive ilive[KUC_IM_KINDS + 1];  /* the console's: one report at a time; off the kernel stack */
    static KUCImLog inow[KUC_IM_LIVE_LOG], ifreed[KUC_IM_LOG];
    memset(ilive, 0, sizeof(ilive));
    memset(inow, 0, sizeof(inow));
    memset(ifreed, 0, sizeof(ifreed));
    uint32_t ialive = 0, ibig = 0, ifreed_n = 0, ifreed_total = 0;
    const bool iscanned = KUCImLiveScan(ilive, inow, &ialive, &ibig, ifreed, &ifreed_n, &ifreed_total);
    printf("KEBAB GPUSERVE: im; scanned=%u kinds=%u other=%u unknown=%u alive=%u alive_big=%u freed_big_logged=%u\n",
        iscanned ? 1u : 0u, kuc_im_kinds, kuc_im_other, kuc_im_unknown, ialive, ibig, ifreed_total);
    for (uint32_t n = 0; n <= KUC_IM_KINDS; ++n) {
        const KUCImKindCount *c = &kuc_im_kind[n];
        const KUCImLive *k = &ilive[n];
        if (n >= kuc_im_kinds && !(n == KUC_IM_KINDS && (c->imports || k->imports))) {
            continue;
        }
        printf("KEBAB GPUSERVE: im kind %u; w=%u tag=%u file=%u share=%u prot=%u/%u depth=%u imports=%u kib=%llu "
            "pages=%u pin_zero=%u\n", n, c->writable, c->kind.tag, c->kind.file, c->kind.share, c->kind.prot,
            c->kind.maxprot, c->kind.depth, c->imports, (unsigned long long)c->kib, c->pages, c->pin_zero);
        printf("KEBAB GPUSERVE: im kind %u life; freed=%u freed_pages=%u freed_zero=%u freed_blank=%u freed_wr=%u "
            "now=%u now_pages=%u now_zero=%u now_blank=%u now_wr=%u\n", n, c->freed, c->freed_pages, c->freed_zero,
            c->freed_blank, c->freed_wr, k->imports, k->pages, k->zero, k->blank, k->wr);
    }
    for (uint32_t i = 0; iscanned && i < ibig && i < KUC_IM_LIVE_LOG; ++i) {
        const KUCImLog *l = &inow[i];
        printf("KEBAB GPUSERVE: im now %u; kind=%d kib=%u age_ms=%u pages=%u zero_pin=%u zero_now=%u wr=%u\n", i + 1,
            (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero, l->wr);
    }
    for (uint32_t i = 0; iscanned && i < ifreed_n; ++i) {
        const KUCImLog *l = &ifreed[i];
        printf("KEBAB GPUSERVE: im freed %u; kind=%d kib=%u life_ms=%u pages=%u zero_pin=%u zero_free=%u wr=%u\n",
            ifreed_total - ifreed_n + i + 1, (int)l->slot - 1, l->kib, l->ms, l->pages, l->zero_pin, l->zero, l->wr);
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
        if 'kebab 0084' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0083' not in text:
            raise SystemExit(f'{name}: 0083 first')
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
