// Host test for kebab 0092 with 0091: an import mapped coherent (MAIR index 1) is never flushed, before a submission,
// after a wait or when freed, and is counted instead; every other import is flushed as 0091 does. The functions are
// the patched headers' own (part*.inc, by extract.py); the clock, the lock and the cache flush are stand-ins, and a
// model keeps, for each import, the submissions that may have written it and the retired count each real flush
// began with.
//
// What must hold after every wait, for an import mapped writable:
//   - not coherent (as 0091): every submission that marked it and has retired had retired before a flush of it began;
//   - coherent: it was never flushed; its `seen` is a fence that had retired, and equals `written` once that retired.
// And 0070's: kuc_dirty counts the imports with written != seen.
#define KGF_HOST 1
#include <cassert>
#include <cerrno>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <random>
#include <string>
#include <vector>

enum { KUC_PAGE = 4096 };

static uint64_t fake_now = 1000;
static uint64_t mach_absolute_time() { return fake_now += 7; }
static uint64_t KGFNs(uint64_t from, uint64_t to) { return to - from; }

struct IOLock { bool held; };
static IOLock the_lock;
static IOLock *kuc_lock = &the_lock;
static void IOLockLock(IOLock *l) { assert(!l->held); l->held = true; }
static void IOLockUnlock(IOLock *l) { assert(l->held); l->held = false; }

// KebabGpuSmmuCore.h's, unchanged by 0092
enum { KG_READ = 1, KG_WRITE = 2, KG_EXEC = 4, KG_PRIV = 8 };
static uint64_t KGAttrs(uint32_t p)
{
    uint64_t a = 3u | 0x20u | 0x300u | 0x400u | 0x800u;
    if (!(p & KG_PRIV)) a |= 0x40;
    if (!(p & KG_WRITE)) a |= 0x80;
    if (!(p & KG_EXEC)) a |= 0x0060000000000000ULL;
    return a;
}

static uint32_t kgf_retired;
static uint64_t kuc_next_fence;
static uint32_t kuc_dirty;

struct KUCBo;
struct KUCSpace { uint32_t used, closing; KUCBo *imports; };
static void KUCMemFlush(KUCBo *b);

#include "part1.inc"

// The model
struct Model {
    uint64_t flushes = 0;               // real flushes of it
    uint64_t flush_retired = 0;         // the 64-bit retired count when its last real flush began
    std::vector<uint64_t> marks;        // the submissions made with it mapped writable
};
static std::map<const KUCBo *, Model> model;
static uint64_t retired64;              // the model's retired count; kgf_retired is its low 32 bits
static uint64_t mem_flushes, mem_bytes;
static bool lock_held_in_flush = true;

static void KUCMemFlush(KUCBo *b)
{
    lock_held_in_flush = lock_held_in_flush && kuc_lock->held;
    Model &m = model[b];
    ++m.flushes;
    m.flush_retired = retired64;
    ++mem_flushes;
    mem_bytes += (uint64_t)b->pages * KUC_PAGE;
}

#include "part2.inc"

static std::vector<std::string> lines;
static int test_printf(const char *format, ...)
{
    char buffer[512];
    va_list args;
    va_start(args, format);
    const int n = vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    assert(n > 0 && n < 255);           // the kernel's printf cuts a line at 255 bytes
    lines.emplace_back(buffer);
    return n;
}
#define printf test_printf
#include "part3.inc"
#undef printf

static KUCSpace space, other;

// An import as KUCMapOp leaves it: mapped, its mark from KUCTestMap() with kuc_coherent at `state`
static KUCBo *new_import(uint32_t pages, bool writable, bool ro_pinned, uint32_t state, bool copy = false)
{
    auto *b = (KUCBo *)calloc(1, sizeof(KUCBo));
    b->pages = pages;
    b->bytes = (uint64_t)pages * KUC_PAGE;
    b->imported = 1;
    b->read_only = writable ? 0 : 1;
    b->ro_pinned = ro_pinned ? 1 : 0;
    if (copy) {
        b->read_only = 1;
        b->ro_pinned = 0;
    }
    b->prepared = 1;
    model[b] = Model();
    const uint32_t saved = kuc_coherent;
    kuc_coherent = state;
    IOLockLock(kuc_lock);
    const uint64_t attrs = KUCTestMap(b, &space, writable ? 1 : 0);
    IOLockUnlock(kuc_lock);
    kuc_coherent = saved;
    assert((attrs & KUC_ATTR_INDEX) == (b->coherent ? KUC_ATTR_WB : 0));
    b->mapped = 1;
    b->writable = writable ? 1 : 0;
    return b;
}

static std::deque<uint64_t> inflight;
static uint64_t free_flushes;

static void reset(uint64_t first_fence, uint32_t skip)
{
    for (KUCBo *b = space.imports; b;) {
        KUCBo *next = b->inext;
        free(b);
        b = next;
    }
    model.clear();
    space = KUCSpace{1, 0, nullptr};
    inflight.clear();
    kuc_next_fence = first_fence;
    retired64 = first_fence - 1;
    kgf_retired = (uint32_t)retired64;
    kuc_dirty = 0;
    memset(&kuc_fl_submit, 0, sizeof(kuc_fl_submit));
    memset(&kuc_fl_wait, 0, sizeof(kuc_fl_wait));
    kuc_flush_skip = skip;
    kuc_coherent = 0;
    kuc_coherent_probe = nullptr;
    kuc_co_maps = kuc_co_submit = kuc_co_wait = kuc_co_free = 0;
    mem_flushes = mem_bytes = free_flushes = 0;
}

static void add(KUCBo *b) { b->inext = space.imports; space.imports = b; }

// KUCSubmitOp's steps that 0091 and 0092 touch: the flushes, then the marks (KUCWritten, as the kernel's loop)
static uint64_t submit()
{
    const uint64_t asked = mach_absolute_time();
    IOLockLock(kuc_lock);
    const uint64_t got = mach_absolute_time();
    KUCTestSubmitFlush(&space, 0, asked, got);
    const uint64_t fence = kuc_next_fence++;
    for (KUCBo *b = space.imports; b; b = b->inext) {
        if (b->mapped && b->writable) {
            KUCWritten(b, fence);
            model[b].marks.push_back(fence);
        }
    }
    IOLockUnlock(kuc_lock);
    inflight.push_back(fence);
    return fence;
}

static void retire(size_t n)
{
    while (n-- && !inflight.empty()) {
        retired64 = inflight.front();
        inflight.pop_front();
    }
    kgf_retired = (uint32_t)retired64;
}

static void wait_flush()
{
    KUCWaitFlush(&space);
}

static void check(bool after_wait)
{
    uint32_t dirty = 0;
    for (KUCBo *b = space.imports; b; b = b->inext) {
        const Model &m = model[b];
        if (b->coherent) {
            assert(m.flushes == 0);
            assert(b->seen <= retired64);
            if (after_wait && b->mapped && b->writable && b->written && b->written <= retired64) {
                assert(b->seen == b->written);
            }
        } else {
            if (b->mapped && b->writable) {
                for (uint64_t mark : m.marks) {
                    if (mark <= retired64) {
                        assert(m.flushes && mark <= m.flush_retired);
                    }
                }
            }
            if (b->written == b->seen && b->written) {
                assert(m.flushes && b->written <= m.flush_retired);
            }
        }
        if (b->written != b->seen) {
            ++dirty;
        }
    }
    assert(dirty == kuc_dirty);
    assert(kuc_fl_submit.bos + kuc_fl_wait.bos + free_flushes == mem_flushes);
    assert(lock_held_in_flush && !kuc_lock->held);
}

static void free_one(KUCBo *b)
{
    const uint64_t before = mem_flushes;
    IOLockLock(kuc_lock);
    KUCTestFree(b);
    IOLockUnlock(kuc_lock);
    free_flushes += mem_flushes - before;
}

// Which imports are coherent
static void rule()
{
    reset(100, 1);
    KUCBo b = {}, copy = {}, pinned = {}, owned = {};
    b.imported = pinned.imported = copy.imported = 1;
    copy.read_only = 1;
    pinned.read_only = pinned.ro_pinned = 1;
    kuc_coherent = 0;
    assert(!KUCImportCoherent(&b, &space) && !KUCImportCoherent(&pinned, &space));
    kuc_coherent = 1;                   // the probe's space only
    assert(!KUCImportCoherent(&b, &space));
    kuc_coherent_probe = &space;
    assert(KUCImportCoherent(&b, &space) && KUCImportCoherent(&pinned, &space));
    assert(!KUCImportCoherent(&b, &other) && !KUCImportCoherent(&b, nullptr));
    assert(!KUCImportCoherent(&copy, &space) && !KUCImportCoherent(&owned, &space));
    kuc_coherent = 2;                   // every import but a copy
    assert(KUCImportCoherent(&b, &other) && KUCImportCoherent(&pinned, &other) && KUCImportCoherent(&b, nullptr));
    assert(!KUCImportCoherent(&copy, &other) && !KUCImportCoherent(&owned, &other));
    // The leaf: index 1 when coherent, the rest of KGAttrs unchanged
    reset(100, 1);
    KUCBo *w = new_import(4, true, false, 2), *r = new_import(4, false, true, 2), *n = new_import(4, true, false, 0);
    KUCBo *c = new_import(4, false, false, 2, true);
    assert(w->coherent && r->coherent && !n->coherent && !c->coherent && kuc_co_maps == 2);
    kuc_coherent = 2;
    IOLockLock(kuc_lock);
    assert(KUCTestMap(w, &space, 1) == (KGAttrs(KG_READ | KG_WRITE | KG_EXEC) | 4));
    assert(KUCTestMap(r, &space, 0) == (KGAttrs(KG_READ | KG_EXEC) | 4));
    assert(KUCTestMap(c, &space, 0) == KGAttrs(KG_READ | KG_EXEC));
    kuc_coherent = 0;
    assert(KUCTestMap(w, &space, 1) == KGAttrs(KG_READ | KG_WRITE | KG_EXEC) && !w->coherent);
    IOLockUnlock(kuc_lock);
    for (KUCBo *x : {w, r, n, c}) {
        free(x);
    }
    printf("rule: ok\n");
}

// 0091's frame with no import coherent: unchanged
static void scenario_0091()
{
    reset(100, 1);
    KUCBo *fb = new_import(2744, true, false, 0), *layer = new_import(512, true, false, 0);
    KUCBo *icon = new_import(64, false, true, 0);
    add(fb);
    add(layer);
    add(icon);
    submit();
    assert(kuc_fl_submit.bos == 3 && kuc_fl_submit.passes == 1 && !kuc_co_submit);
    retire(1);
    wait_flush();
    check(true);
    assert(kuc_fl_wait.bos == 2 && kuc_fl_wait.skipped == 0);
    wait_flush();
    check(true);
    assert(kuc_fl_wait.bos == 2 && kuc_fl_wait.skipped == 2 && !kuc_co_wait);
    printf("scenario 0091: ok\n");
}

// A frame with coherent imports beside one that is not, a pinned one and a copy
static void scenario_0092()
{
    reset(100, 1);
    KUCBo *fb = new_import(2744, true, false, 2), *layer = new_import(512, true, false, 0);
    KUCBo *icon = new_import(64, false, true, 2), *copy = new_import(16, false, false, 2, true);
    add(fb);
    add(layer);
    add(icon);
    add(copy);
    assert(fb->coherent && !layer->coherent && icon->coherent && !copy->coherent);
    submit();                           // only the one not coherent is cleaned; the copy, as ever, is not
    assert(kuc_fl_submit.bos == 1 && kuc_co_submit == 2 && kuc_fl_submit.passes == 1);
    assert(kuc_dirty == 2);             // fb and layer written by a job not yet retired
    wait_flush();                       // nothing retired: fb counted, still dirty; layer skipped (0091: its
    check(true);                        // submission's flush began with the same retired count)
    assert(kuc_co_wait == 1 && kuc_fl_wait.bos == 0 && kuc_fl_wait.skipped == 1 && fb->written != fb->seen);
    retire(1);
    wait_flush();                       // retired: fb seen without a flush; layer flushed
    check(true);
    assert(kuc_co_wait == 2 && kuc_fl_wait.bos == 1 && fb->seen == fb->written && layer->seen == layer->written);
    assert(!kuc_dirty);
    wait_flush();                       // the same retirement: layer skipped again, fb counted
    check(true);
    assert(kuc_co_wait == 3 && kuc_fl_wait.skipped == 2);
    submit();                           // fences 101 and 102
    submit();
    retire(1);                          // the first of the two retired
    wait_flush();
    check(true);
    assert(fb->written == 102 && fb->seen == 100);
    retire(1);
    wait_flush();
    check(true);
    assert(fb->written == fb->seen && !kuc_dirty);
    assert(model[fb].flushes == 0 && model[icon].flushes == 0 && model[copy].flushes == 0);
    // Freed: the coherent one counted, the other flushed as ever
    space.imports = nullptr;
    free_one(fb);
    assert(kuc_co_free == 1 && free_flushes == 0);
    free_one(layer);
    assert(kuc_co_free == 1 && free_flushes == 1);
    free_one(icon);                     // not writable: neither
    assert(kuc_co_free == 1 && free_flushes == 1);
    for (KUCBo *x : {fb, layer, icon, copy}) {
        free(x);
    }
    printf("scenario 0092: ok\n");
}

static void random_runs(uint64_t first_fence, uint32_t skip, uint32_t seed)
{
    std::mt19937 rng(seed);
    reset(first_fence, skip);
    std::vector<KUCBo *> all;
    for (int i = 0; i < 12; ++i) {
        const uint32_t kind = i ? rng() % 4 : 0;    // the first writable; every other one coherent
        KUCBo *b = new_import(1 + rng() % 64, kind < 2, kind == 2 && rng() % 2, i % 2 ? 0 : 2, kind == 3);
        add(b);
        all.push_back(b);
    }
    uint64_t waits = 0;
    for (int step = 0; step < 20000; ++step) {
        const uint32_t op = rng() % 100;
        if (op < 25) {
            if (inflight.size() < 8) {
                submit();               // every import not coherent was just flushed
                check(false);
            }
        } else if (op < 40) {
            retire(1 + rng() % 3);
        } else if (op < 90) {
            wait_flush();               // the kernel flushes after any wait that returned; here, any time
            ++waits;
            check(true);
        } else if (op < 97) {
            all[rng() % all.size()]->mapped ^= 1;
        } else {
            KUCBo *b = all[rng() % all.size()];
            if (!b->read_only) {
                b->writable ^= 1;       // remapped read-only or writable
            }
        }
    }
    retire(8);
    wait_flush();
    check(true);
    assert(kuc_fl_wait.passes == waits + 1);
    assert(kuc_co_submit > 0 && kuc_co_wait > 0);
    printf("random first=%#llx skip=%u seed=%u: waits=%llu flushed=%llu skipped=%llu coherent=%llu submit_flushed=%llu "
        "submit_coherent=%llu\n", (unsigned long long)first_fence, skip, seed, (unsigned long long)waits,
        (unsigned long long)kuc_fl_wait.bos, (unsigned long long)kuc_fl_wait.skipped, (unsigned long long)kuc_co_wait,
        (unsigned long long)kuc_fl_submit.bos, (unsigned long long)kuc_co_submit);
}

static void report()
{
    reset(100, 1);
    const uint64_t big = 9999999999999999ull;  // 16 digits: counts no run reaches
    kuc_fl_submit = KUCFlushCounts{big, big, big, big, big, big, big, big, big, big};
    kuc_fl_wait = kuc_fl_submit;
    kuc_wt_calls = kuc_wt_polls = kuc_wt_ok = kuc_wt_timeouts = kuc_wt_other = kuc_wt_ns = big;
    kuc_co_maps = kuc_co_submit = kuc_co_wait = kuc_co_free = big;
    kuc_coherent = 2;
    kuc_co_record = KUCCoherentRecord{-2147483647 - 1, 1, 0xff44, 4294967295u, 4294967295u, 1, 4294967295u,
        4294967295u, 0, 0, ~0ull, ~0ull};
    lines.clear();
    KUCTestReport();                    // such numbers still fit a kernel line
    assert(lines.size() == 4);
    kuc_co_maps = 812;
    kuc_co_submit = 30411;
    kuc_co_wait = 2210;
    kuc_co_free = 77;
    kuc_co_record = KUCCoherentRecord{0, 1, 0xff44, 0, 0, 1, 32, 32, 32, 32, 0xf67, 1234};
    lines.clear();
    KUCTestReport();
    assert(lines[3] == "KEBAB GPUSERVE: coherent; state=2 maps=812 submit_skipped=30411 wait_skipped=2210 "
        "free_skipped=77 probe=0 step=0 copied=32 written=32\n");
    kuc_coherent = 0;
    kuc_co_record = KUCCoherentRecord{EIO, 1, 0xff44, 16, 0x0020, 1, 0, 32, 32, 32, 0xf67, 1234};
    lines.clear();
    KUCTestReport();
    assert(lines[3].find("state=0 ") != std::string::npos && lines[3].find("probe=5 step=16 copied=0 written=32")
        != std::string::npos);
    for (const auto &line : lines) {
        fputs(line.c_str(), stdout);
    }
    printf("report: ok\n");
}

int main()
{
    rule();
    scenario_0091();
    scenario_0092();
    for (uint32_t seed = 1; seed <= 6; ++seed) {
        random_runs(1, seed % 2, seed);
        random_runs(0xffffffffull - 3000 - seed * 1000, seed % 2, seed + 100);   // across the 32-bit wrap
    }
    report();
    printf("all ok\n");
    return 0;
}
