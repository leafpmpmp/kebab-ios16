// Host test for kebab 0083: the pinned read-only imports' pages, looked at when pinned, when freed and at ACCEL?.
// The functions are the patched header's own (extracted.inc, by extract.py); physical memory, clock and lock are stand-ins.
#define KGF_HOST 1
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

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

// Managed memory: 64 pages at PA 0x80000000
static const uint64_t BASE = 0x80000000ull;
static uint64_t phys[64][KUC_PAGE / 8];
static int phys_reads;
static const uint64_t *KGFHostPhysPage(uint64_t pa)
{
    ++phys_reads;
    if (pa < BASE || pa + KUC_PAGE > BASE + sizeof(phys) || (pa & (KUC_PAGE - 1))) {
        return nullptr;
    }
    return phys[(pa - BASE) / KUC_PAGE];
}

// as in the kernel, the spaces exist before the functions
struct KUCBo;
struct KUCSpace { KUCBo *imports; };
static KUCSpace kuc_space[KEBAB_GPU_CLIENT_SPACES];

#include "extracted.inc"

static KUCBo *bo(uint32_t first_page, uint32_t pages, bool pinned, uint64_t pa_override = 0)
{
    auto *b = (KUCBo *)calloc(1, sizeof(KUCBo));
    b->bytes = (uint64_t)pages * KUC_PAGE;
    b->pages = pages;
    b->pa = (uint64_t *)calloc(pages, sizeof(uint64_t));
    for (uint32_t i = 0; i < pages; ++i) {
        b->pa[i] = BASE + (uint64_t)(first_page + i) * KUC_PAGE;
    }
    if (pa_override) {
        b->pa[pages - 1] = pa_override;
    }
    b->prepared = 1;
    b->read_only = 1;
    b->ro_pinned = pinned ? 1 : 0;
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
    const KUCRoKind shm = {51, 0, 5, 1, 1, 0}, other = {51, 0, 7, 1, 1, 0};
    // A: 8 pages, pages 0..7; pages 2 and 5 hold data at the pin: 6 zero
    phys[2][100] = 1;
    phys[5][511] = 0xff;            // the last word only: a full look
    KUCBo *a = bo(0, 8, true);
    KUCTestPinnedTail(a, shm, 0, 0x1000);
    assert(a->ro_zero_pin == 6 && a->ro_slot == 1);
    assert(kuc_ro_kind[0].pin_zero == 6 && kuc_ro_kind[0].pinned == 1 && kuc_ro_kind[0].imports == 1);
    assert(kuc_ro_kind[0].zero_pages == 0 && kuc_ro_kind[0].blank == 0);   // 0082: copies alone
    link_import(0, a);
    // B: 4 zero pages (8..11), another kind; C: 3 pages, its last outside managed memory
    KUCBo *b = bo(8, 4, true);
    fake_now += 5 * NSEC_PER_MSEC;
    KUCTestPinnedTail(b, other, 0, 0x9000);
    assert(b->ro_zero_pin == 4 && b->ro_slot == 2);
    link_import(1, b);
    KUCBo *c = bo(12, 3, true, 0x10000000ull);
    KUCTestPinnedTail(c, shm, 0, 0x20000);
    assert(c->ro_zero_pin == 2 && kuc_ro_unseen == 1 && kuc_ro_kind[0].pin_zero == 8);
    link_import(0, c);
    // the other process draws into A: pages 0, 1, 3 now hold data
    phys[0][0] = phys[1][7] = phys[3][300] = 5;
    // a copy and an unprepared pinned one: never looked at by the scan
    KUCBo *copy = bo(20, 2, false);
    link_import(2, copy);
    KUCBo *half = bo(22, 2, true);
    half->prepared = 0;
    link_import(2, half);

    fake_now += 1000 * NSEC_PER_MSEC;
    KUCRoLive live[KUC_RO_KINDS + 1] = {};
    KUCRoLog now[KUC_RO_LIVE_LOG] = {}, freed[KUC_RO_FREED_LOG] = {};
    uint32_t alive = 0, freed_n = 0, freed_total = 0;
    assert(KUCRoLiveScan(live, now, &alive, freed, &freed_n, &freed_total));
    assert(!the_lock.held && alive == 3 && freed_n == 0 && freed_total == 0);
    assert(live[1].imports == 2 && live[1].pages == 11 && live[1].zero == 3 + 2 && live[1].blank == 0);
    assert(live[2].imports == 1 && live[2].pages == 4 && live[2].zero == 4 && live[2].blank == 1);
    assert(live[0].imports == 0 && kuc_ro_unseen == 2);
    bool saw_a = false;
    for (uint32_t i = 0; i < alive; ++i) {
        if (now[i].pages == 8) {
            saw_a = true;
            assert(now[i].zero_pin == 6 && now[i].zero == 3 && now[i].slot == 1 && now[i].kib == 32);
            assert(now[i].ms == 1005);
        }
    }
    assert(saw_a);

    // A freed, still pinned: looked at once more; 1 more page written first
    phys[4][1] = 9;
    unlink_import(0, a);
    KUCRoFreed(a);
    assert(kuc_ro_freed == 1 && kuc_ro_kind[0].freed == 1 && kuc_ro_kind[0].freed_pages == 8);
    assert(kuc_ro_kind[0].freed_zero == 2 && kuc_ro_kind[0].freed_blank == 0 && kuc_ro_freed_logged == 1);
    assert(kuc_ro_freed_log[0].zero_pin == 6 && kuc_ro_freed_log[0].zero == 2 && kuc_ro_freed_log[0].ms == 1005);
    // B freed blank
    unlink_import(1, b);
    KUCRoFreed(b);
    assert(kuc_ro_kind[1].freed_blank == 1 && kuc_ro_kind[1].freed_zero == 4);
    // a copy freed: its life counted, no pinned accounting
    copy->ro_born = fake_now;
    KUCRoFreed(copy);
    assert(kuc_ro_freed == 3 && kuc_ro_freed_logged == 2);
    // 40 more pinned ones of distinct sizes: the log keeps the last 32, oldest first
    for (uint32_t k = 0; k < 40; ++k) {
        KUCBo *x = bo(30, 1 + k % 8, true);
        x->bytes = (uint64_t)(k + 1) << 10;     // marks: kib = k + 1
        KUCTestPinnedTail(x, shm, 0, 0x40000 + k * 0x1000);
        KUCRoFreed(x);
    }
    assert(kuc_ro_freed_logged == 42);
    memset(freed, 0, sizeof(freed));
    assert(KUCRoLiveScan(live, now, &alive, freed, &freed_n, &freed_total));
    assert(freed_n == 32 && freed_total == 42);
    for (uint32_t i = 0; i < 32; ++i) {
        assert(freed[i].kib == 9 + i);          // entries 11..42: the markers 9..40
    }

    // the lock held by someone else: no wait past 200 ms, nothing filled
    the_lock.held = true;
    the_lock.tries = 0;
    const uint64_t t0 = fake_now;
    alive = 77;
    assert(!KUCRoLiveScan(live, now, &alive, freed, &freed_n, &freed_total));
    assert(alive == 77 && KGFNs(t0, fake_now) >= 200 * NSEC_PER_MSEC && KGFNs(t0, fake_now) <= 201 * NSEC_PER_MSEC);
    assert(the_lock.tries >= 200 && the_lock.held);
    the_lock.held = false;

    // the report's lines
    the_lock.held = false;
    KUCTestReport();
    // reset as the core does
    kuc_ro_freed_logged = kuc_ro_unseen = 0;
    printf("PASS 0083 host test\n");
    return 0;
}
