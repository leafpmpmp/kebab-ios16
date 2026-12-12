// Host test for kebab 0091: the wait side's flush of an import skipped when no fence retired since its last whole
// flush began; the flushes' and the waits' counts; the report's lines. The functions are the patched headers' own
// (part*.inc, by extract.py); the clock, the lock and the cache flush are stand-ins, and a model keeps, for each
// import, the submissions that may have written it and the retired count each real flush began with.
//
// What must hold after every wait's flush, as before 0091: for each import mapped writable, every submission that
// marked it and has retired had retired before a flush of it began (what the GPU wrote and is due is in the CPU's
// view). And 0070's: written == seen only where `written` had retired before a flush began; kuc_dirty counts the
// imports with written != seen.
#define KGF_HOST 1
#include <cassert>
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

static uint32_t kgf_retired;
static uint64_t kuc_next_fence;
static uint32_t kuc_dirty;

struct KUCBo;
struct KUCSpace { uint32_t used, closing; KUCBo *imports; };
static void KUCMemFlush(KUCBo *b);

#include "part1.inc"

// The model
struct Model {
    bool flushed = false;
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
    m.flushed = true;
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

static KUCBo *new_import(uint32_t pages, bool writable, bool ro_pinned)
{
    auto *b = (KUCBo *)calloc(1, sizeof(KUCBo));
    b->pages = pages;
    b->bytes = (uint64_t)pages * KUC_PAGE;
    b->imported = 1;
    b->mapped = 1;
    b->writable = writable ? 1 : 0;
    b->read_only = writable ? 0 : 1;
    b->ro_pinned = ro_pinned ? 1 : 0;
    model[b] = Model();
    return b;
}

static KUCSpace space;
static std::deque<uint64_t> inflight;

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
    mem_flushes = mem_bytes = 0;
}

static void add(KUCBo *b) { b->inext = space.imports; space.imports = b; }

// KUCSubmitOp's steps that 0091 touches: the flushes, then the marks (KUCWritten, as the kernel's loop)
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

static void check()
{
    uint32_t dirty = 0;
    for (KUCBo *b = space.imports; b; b = b->inext) {
        const Model &m = model[b];
        if (b->mapped && b->writable) {
            for (uint64_t mark : m.marks) {
                if (mark <= retired64) {
                    assert(m.flushed && mark <= m.flush_retired);
                }
            }
        }
        if (b->written != b->seen) {
            ++dirty;
        } else if (b->written) {
            assert(m.flushed && b->written <= m.flush_retired);
        }
    }
    assert(dirty == kuc_dirty);
    assert(kuc_fl_submit.bos + kuc_fl_wait.bos == mem_flushes);
    assert(kuc_fl_submit.bytes + kuc_fl_wait.bytes == mem_bytes);
    assert(lock_held_in_flush && !kuc_lock->held);
}

// The frame's pattern: two waits for one retirement, a submission, a poll; the skip where nothing retired
static void scenario()
{
    reset(100, 1);
    KUCBo *fb = new_import(2744, true, false), *layer = new_import(512, true, false), *icon = new_import(64, false, true);
    add(fb);
    add(layer);
    add(icon);
    submit();                           // submission side: all three flushed
    assert(kuc_fl_submit.bos == 3 && kuc_fl_submit.passes == 1);
    retire(1);
    KUCWaitFlush(&space);               // Turnip's wait before the next submission: the two writable ones flushed
    check();
    assert(kuc_fl_wait.bos == 2 && kuc_fl_wait.skipped == 0);
    KUCWaitFlush(&space);               // the completion waiter, the same retirement: skipped
    check();
    assert(kuc_fl_wait.bos == 2 && kuc_fl_wait.skipped == 2);
    submit();                           // flushed again on the submission side (CPU writes are not tracked)
    assert(kuc_fl_submit.bos == 6);
    KUCWaitFlush(&space);               // a poll of a retired fence, nothing retired since the submission's flush
    check();
    assert(kuc_fl_wait.bos == 2 && kuc_fl_wait.skipped == 4);
    retire(1);
    KUCWaitFlush(&space);               // the next retirement: flushed
    check();
    assert(kuc_fl_wait.bos == 4 && kuc_fl_wait.skipped == 4 && kuc_fl_wait.passes == 4);
    // seen follows written once a flush began after it retired, skipped or not
    assert(fb->written == fb->seen && layer->written == layer->seen && !kuc_dirty);
    // An import mapped since: never flushed, so never skipped
    KUCBo *late = new_import(16, true, false);
    add(late);
    KUCWaitFlush(&space);
    check();
    assert(kuc_fl_wait.bos == 5 && model[late].flushed);
    // A flush 2^31 fences back is not trusted, whatever kgf_retired reads
    kuc_next_fence = fb->fl_issued + (1ull << 31);
    const uint64_t before = kuc_fl_wait.bos;
    KUCWaitFlush(&space);
    assert(kuc_fl_wait.bos == before + 3);
    // Unmapped: neither flushed nor skipped
    fb->mapped = 0;
    const uint64_t skipped = kuc_fl_wait.skipped, bos = kuc_fl_wait.bos;
    KUCWaitFlush(&space);
    assert(kuc_fl_wait.skipped == skipped + 2 && kuc_fl_wait.bos == bos);
    // A closing space: nothing
    space.closing = 1;
    KUCWaitFlush(&space);
    assert(kuc_fl_wait.skipped == skipped + 2 && kuc_fl_wait.bos == bos);
    space.closing = 0;
    // Off: every wait flushes every writable mapped import, as before 0091
    reset(100, 0);
    KUCBo *a = new_import(8, true, false), *r = new_import(8, false, true);
    add(a);
    add(r);
    submit();
    retire(1);
    for (int i = 0; i < 5; ++i) {
        KUCWaitFlush(&space);
        check();
    }
    assert(kuc_fl_wait.bos == 5 && kuc_fl_wait.skipped == 0 && kuc_fl_wait.passes == 5);
    // The lock's and the flushes' times are counted per pass
    assert(kuc_fl_wait.lock_ns > 0 && kuc_fl_wait.ns > 0 && kuc_fl_wait.ns_max <= kuc_fl_wait.ns);
    assert(kuc_fl_submit.ns_max <= kuc_fl_submit.ns && kuc_fl_submit.lock_ns_max <= kuc_fl_submit.lock_ns);
    printf("scenario: ok\n");
}

static void random_runs(uint64_t first_fence, uint32_t skip, uint32_t seed)
{
    std::mt19937 rng(seed);
    reset(first_fence, skip);
    std::vector<KUCBo *> all;
    for (int i = 0; i < 12; ++i) {
        const uint32_t kind = rng() % 3;
        KUCBo *b = new_import(1 + rng() % 64, kind != 2, kind == 2 && rng() % 2);
        add(b);
        all.push_back(b);
    }
    uint64_t waits = 0;
    for (int step = 0; step < 20000; ++step) {
        const uint32_t op = rng() % 100;
        if (op < 25) {
            if (inflight.size() < 8) {
                submit();
            }
        } else if (op < 40) {
            retire(1 + rng() % 3);
        } else if (op < 90) {
            KUCWaitFlush(&space);       // the kernel flushes after any wait that returned; here, any time
            ++waits;
            check();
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
    KUCWaitFlush(&space);
    check();
    assert(kuc_fl_wait.passes == waits + 1);
    if (!skip) {
        assert(kuc_fl_wait.skipped == 0);
    } else {
        assert(kuc_fl_wait.skipped > 0);
    }
    printf("random first=%#llx skip=%u seed=%u: waits=%llu flushed=%llu skipped=%llu submit_flushed=%llu\n",
        (unsigned long long)first_fence, skip, seed, (unsigned long long)waits, (unsigned long long)kuc_fl_wait.bos,
        (unsigned long long)kuc_fl_wait.skipped, (unsigned long long)kuc_fl_submit.bos);
}

static void report()
{
    reset(100, 1);
    const uint64_t big = 9999999999999999ull;  // 16 digits: counts no run reaches, 115 days in ns
    kuc_fl_submit = KUCFlushCounts{big, big, big, big, big, big, big, big, big, big};
    kuc_fl_wait = kuc_fl_submit;
    kuc_wt_calls = kuc_wt_polls = kuc_wt_ok = kuc_wt_timeouts = kuc_wt_other = kuc_wt_ns = big;
    lines.clear();
    KUCTestReport();                    // such numbers still fit a kernel line
    assert(lines.size() == 3);
    kuc_fl_submit = KUCFlushCounts{3, 7, 0, 7 * 4096, 5000, 4000, 2000, 1500, 9000, 100};
    kuc_fl_wait = KUCFlushCounts{4, 2, 6, 2 * 4096, 3000, 2000, 1000, 900, 0, 0};
    kuc_wt_calls = 11;
    kuc_wt_polls = 5;
    kuc_wt_ok = 9;
    kuc_wt_timeouts = 1;
    kuc_wt_other = 1;
    kuc_wt_ns = 123456;
    lines.clear();
    KUCTestReport();
    assert(lines[0] == "KEBAB GPUSERVE: flush submit; passes=3 bos=7 kib=28 us=5 max_us=4 lock_us=2 lock_max_us=1 "
        "held_us=9 room_us=0\n");
    assert(lines[1] == "KEBAB GPUSERVE: flush wait; skip=1 passes=4 bos=2 skipped=6 kib=8 us=3 max_us=2 lock_us=1 "
        "lock_max_us=0\n");
    assert(lines[2] == "KEBAB GPUSERVE: waits; calls=11 polls=5 ok=9 timeouts=1 other=1 blocked_us=123\n");
    for (const auto &line : lines) {
        fputs(line.c_str(), stdout);
    }
    printf("report: ok\n");
}

int main()
{
    scenario();
    for (uint32_t seed = 1; seed <= 6; ++seed) {
        random_runs(1, seed % 2, seed);
        random_runs(0xffffffffull - 3000 - seed * 1000, seed % 2, seed + 100);   // across the 32-bit wrap
    }
    report();
    printf("all ok\n");
    return 0;
}
