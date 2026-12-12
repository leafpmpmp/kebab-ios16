// Host test for kebab 0084 (and 0083 under it): every pinned import's pages, by writable or not and region kind,
// looked at when pinned, when freed and at ACCEL?. The functions are the patched header's own (part*.inc, by
// extract.py); physical memory, the clock, the lock and the region query are stand-ins.
#define KGF_HOST 1
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

enum { KUC_PAGE = 4096, KEBAB_GPU_CLIENT_SPACES = 4 };
static const uint64_t NSEC_PER_MSEC = 1000000ull, NSEC_PER_USEC = 1000ull;

static uint64_t fake_now = 1000;
static uint64_t mach_absolute_time() { return fake_now; }
static uint64_t KGFNs(uint64_t from, uint64_t to) { return to - from; }

struct IOLock { bool held; int tries; };
static IOLock the_lock;
static IOLock *kuc_lock = &the_lock;
static bool IOLockTryLock(IOLock *l) { ++l->tries; if (l->held) return false; l->held = true; return true; }
static void IOLockUnlock(IOLock *l) { assert(l->held); l->held = false; }
static void IOSleep(unsigned ms) { fake_now += ms * NSEC_PER_MSEC; }

// Managed memory: 1024 pages at PA 0x80000000
static const uint64_t BASE = 0x80000000ull;
static uint64_t phys[1024][KUC_PAGE / 8];
static const uint64_t *KGFHostPhysPage(uint64_t pa)
{
    if (pa < BASE || pa + KUC_PAGE > BASE + sizeof(phys) || (pa & (KUC_PAGE - 1))) {
        return nullptr;
    }
    return phys[(pa - BASE) / KUC_PAGE];
}

struct KUCBo;
struct KUCSpace { KUCBo *imports; };
static KUCSpace kuc_space[KEBAB_GPU_CLIENT_SPACES];

#include "part1.inc"

// The region query: tag = address >> 20 (0: no region), share 1, prot 3/7
static int region_queries;
static bool KUCRoRegion(void *, uint64_t address, uint64_t, KUCRoKind *k, uint32_t *spans)
{
    ++region_queries;
    if (!(address >> 20)) {
        return false;
    }
    *k = {(uint32_t)(address >> 20), 0, 1, 3, 7, 0};
    *spans = 0;
    return true;
}

#include "part2.inc"
#include "part3.inc"

static KUCBo *bo(uint32_t first_page, uint32_t pages, bool writable, bool pinned_ro)
{
    auto *b = (KUCBo *)calloc(1, sizeof(KUCBo));
    b->bytes = (uint64_t)pages * KUC_PAGE;
    b->pages = pages;
    b->pa = (uint64_t *)calloc(pages, sizeof(uint64_t));
    for (uint32_t i = 0; i < pages; ++i) {
        b->pa[i] = BASE + (uint64_t)(first_page + i) * KUC_PAGE;
    }
    b->prepared = 1;
    b->imported = 1;
    b->writable = writable ? 1 : 0;
    b->read_only = writable ? 0 : 1;
    b->ro_pinned = pinned_ro ? 1 : 0;
    return b;
}
static void link_import(uint32_t slot, KUCBo *b) { b->inext = kuc_space[slot].imports; kuc_space[slot].imports = b; }
static void unlink_import(uint32_t slot, KUCBo *b)
{
    for (KUCBo **l = &kuc_space[slot].imports; *l; l = &(*l)->inext) {
        if (*l == b) { *l = b->inext; return; }
    }
}

int main()
{
    void *task = (void *)0x1234;
    // W: a writable import, 8 pages (0..7), tag 82, 2 pages with data
    phys[1][3] = phys[6][511] = 1;
    KUCBo *w = bo(0, 8, true, false);
    KUCTestPinnedTail(w, task, KUCRoKind{}, 0, 82ull << 20);
    assert(region_queries == 1 && w->im_slot == 1 && w->im_zero_pin == 6 && w->ro_slot == 0 && kuc_ro_pinned == 0);
    assert(kuc_im_kind[0].writable == 1 && kuc_im_kind[0].kind.tag == 82 && kuc_im_kind[0].imports == 1);
    assert(kuc_im_kind[0].pages == 8 && kuc_im_kind[0].kib == 32 && kuc_im_kind[0].pin_zero == 6);
    link_import(0, w);
    // R: a read-only pinned one (0083's path), 4 zero pages (8..11): the kind it was given, no second query
    const KUCRoKind shm = {51, 0, 5, 1, 1, 0};
    KUCBo *r = bo(8, 4, false, true);
    KUCTestPinnedTail(r, task, shm, 0, 51ull << 20);
    assert(region_queries == 1 && r->ro_slot == 1 && r->ro_zero_pin == 4 && r->im_slot == 2 && r->im_zero_pin == 4);
    assert(kuc_im_kind[1].writable == 0 && kuc_im_kind[1].kind.tag == 51 && kuc_ro_kind[0].pin_zero == 4);
    link_import(1, r);
    // the same tag writable again: the same kind; read-only with tag 82: a kind of its own
    KUCBo *w2 = bo(12, 2, true, false);
    KUCTestPinnedTail(w2, task, KUCRoKind{}, 0, 82ull << 20);
    assert(w2->im_slot == 1 && kuc_im_kind[0].imports == 2 && kuc_im_kinds == 2);
    link_import(0, w2);
    // no region: the catch-all, unknown
    KUCBo *u = bo(14, 2, true, false);
    KUCTestPinnedTail(u, task, KUCRoKind{}, 0, 0x5000);
    assert(u->im_slot == KUC_IM_KINDS + 1 && kuc_im_unknown == 1 && kuc_im_kind[KUC_IM_KINDS].writable == 2);
    link_import(2, u);
    // 10 more tags fill the table (12 kinds), the 13th goes to the catch-all as other
    for (uint32_t t = 0; t < 10; ++t) {
        KUCBo *x = bo(16, 1, true, false);
        KUCTestPinnedTail(x, task, KUCRoKind{}, 0, (uint64_t)(100 + t) << 20);
        free(x->pa); free(x);
    }
    assert(kuc_im_kinds == 12 && kuc_im_other == 0);
    KUCBo *o = bo(17, 1, true, false);
    KUCTestPinnedTail(o, task, KUCRoKind{}, 0, 200ull << 20);
    assert(o->im_slot == KUC_IM_KINDS + 1 && kuc_im_other == 1 && kuc_im_kind[KUC_IM_KINDS].imports == 2);
    // a big writable one (300 pages, 100..399), blank at the pin
    KUCBo *big = bo(100, 300, true, false);
    fake_now += 7 * NSEC_PER_MSEC;
    KUCTestPinnedTail(big, task, KUCRoKind{}, 0, 82ull << 20);
    assert(big->im_zero_pin == 300 && big->im_slot == 1);
    link_import(3, big);
    // the GPU writes 120 of its pages, mapped writable by a submission
    for (uint32_t p = 100; p < 220; ++p) {
        phys[p][7] = 0xabc;
    }
    big->written = 42;
    fake_now += 993 * NSEC_PER_MSEC;

    // ACCEL?: the live ones
    static KUCImLive live[KUC_IM_KINDS + 1];
    static KUCImLog now[KUC_IM_LIVE_LOG], freed[KUC_IM_LOG];
    uint32_t alive = 0, nbig = 0, freed_n = 0, freed_total = 0;
    assert(KUCImLiveScan(live, now, &alive, &nbig, freed, &freed_n, &freed_total));
    assert(!the_lock.held && alive == 5 && nbig == 1 && freed_n == 0 && freed_total == 0);
    assert(live[0].imports == 3 && live[0].pages == 310 && live[0].zero == 6 + 2 + 180 && live[0].blank == 1);
    assert(live[0].wr == 1 && live[1].imports == 1 && live[1].zero == 4 && live[1].blank == 1 && live[1].wr == 0);
    assert(live[KUC_IM_KINDS].imports == 1);
    assert(now[0].kib == 1200 && now[0].pages == 300 && now[0].zero_pin == 300 && now[0].zero == 180 && now[0].wr == 1);
    assert(now[0].ms == 993 && now[0].slot == 1);

    // freed: the big one, still pinned, after the GPU wrote 60 more pages
    for (uint32_t p = 220; p < 280; ++p) {
        phys[p][0] = 1;
    }
    unlink_import(3, big);
    KUCImFreed(big);
    assert(kuc_im_kind[0].freed == 1 && kuc_im_kind[0].freed_pages == 300 && kuc_im_kind[0].freed_zero == 120);
    assert(kuc_im_kind[0].freed_blank == 0 && kuc_im_kind[0].freed_wr == 1 && kuc_im_freed_logged == 1);
    assert(kuc_im_freed_log[0].zero_pin == 300 && kuc_im_freed_log[0].zero == 120 && kuc_im_freed_log[0].wr == 1);
    // a small one freed: counted, not logged; R freed: 0083 and 0084 both
    unlink_import(0, w2);
    KUCImFreed(w2);
    assert(kuc_im_kind[0].freed == 2 && kuc_im_kind[0].freed_blank == 1 && kuc_im_freed_logged == 1);
    unlink_import(1, r);
    KUCRoFreed(r);
    KUCImFreed(r);
    assert(kuc_ro_kind[0].freed == 1 && kuc_im_kind[1].freed == 1 && kuc_im_kind[1].freed_blank == 1);
    // 40 big ones freed: the last 32, oldest first
    for (uint32_t k = 0; k < 40; ++k) {
        KUCBo *x = bo(400, 256 + k, true, false);
        KUCTestPinnedTail(x, task, KUCRoKind{}, 0, 82ull << 20);
        KUCImFreed(x);
        free(x->pa); free(x);
    }
    assert(kuc_im_freed_logged == 41);
    assert(KUCImLiveScan(live, now, &alive, &nbig, freed, &freed_n, &freed_total));
    assert(freed_n == 32 && freed_total == 41 && alive == 2 && nbig == 0);
    for (uint32_t i = 0; i < 32; ++i) {
        assert(freed[i].pages == 256 + 8 + i);
    }
    // the lock held elsewhere: no wait past 200 ms, nothing filled
    the_lock.held = true;
    const uint64_t t0 = fake_now;
    alive = 77;
    assert(!KUCImLiveScan(live, now, &alive, &nbig, freed, &freed_n, &freed_total));
    assert(alive == 77 && KGFNs(t0, fake_now) >= 200 * NSEC_PER_MSEC && KGFNs(t0, fake_now) <= 201 * NSEC_PER_MSEC);
    the_lock.held = false;

    KUCTestReport();
    printf("PASS 0084 host test\n");
    return 0;
}
