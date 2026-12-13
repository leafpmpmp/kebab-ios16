// Host test for kebab 0093: where a command buffer's time goes, kernel side. The functions are the patched
// headers' own (part*.inc, by extract.py); the clock is a stand-in counting nanoseconds, so a time is its own
// nanosecond count.
//
// Checked:
//   - hand-worked timings: an idle GPU, a bubble, a queued fence, two fences in one delivery, a fence submitted
//     before the one before it was seen; waits woken, done late, stale and unknown; submissions gated on the
//     fence just before, on an older one, after a wait that found its fence done, and with no wait;
//   - a space's thread slots: each thread's own wait, and the oldest replaced by a fifth thread;
//   - the 32-bit sequence wrap, and a delivery of more fences than the table keeps;
//   - random runs of an in-order GPU with coalesced deliveries, against a reference written apart from the code;
//   - the report's four lines fit the kernel's 255 bytes with 16-digit counts.
#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <random>
#include <string>
#include <vector>

#define NSEC_PER_MSEC 1000000ull
static uint64_t fake_now;
static uint64_t mach_absolute_time() { return fake_now; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t; }
static uint64_t KGFNs(uint64_t from, uint64_t to)       // KebabNativeA650Fence.h's
{
    uint64_t ns = 0;
    if (to > from) {
        absolutetime_to_nanoseconds(to - from, &ns);
    }
    return ns;
}

#include "part1.inc"
#include "part2.inc"
struct KUCSpace { KGTThread kgt_thread[KGT_THREADS]; };
#include "part3.inc"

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
#include "part4.inc"
#undef printf

static const uint64_t MS = NSEC_PER_MSEC;
static int T1, T2, T3, T4, T5, W;       // threads: their addresses

static void reset(uint32_t last)
{
    KGTReset(last);
    memset(&kgt_waits, 0, sizeof(kgt_waits));
    memset(&kgt_subs, 0, sizeof(kgt_subs));
}
static void put(uint32_t before, uint32_t last, uint64_t at) { fake_now = at; KGTSubmitted(before, last, at); }
static void retire(uint32_t retired, uint32_t fence, uint64_t handler, uint64_t seen)
{
    fake_now = seen;
    KGTRetired(retired, fence, handler);
}
static void ring_sum_holds()
{
    assert(kgt_ring.queued + kgt_ring.bubbles + kgt_ring.idle + kgt_ring.together + kgt_ring.unknown ==
        kgt_ring.fences);
}

static void hand_worked()
{
    KUCSpace s = {};
    reset(99);
    // 100: on an idle GPU (nothing retired before it is known), 20 ms; seen 0.1 ms after its interrupt
    put(99, 100, 1000);
    retire(99, 100, 21000, 21100);
    assert(kgt_ring.idle == 1 && kgt_ring.run_ns == 20000 && kgt_ring.deliver_ns == 100 && KGTEnd(100) == 21000);
    // T1 waited for 100 from before it retired: woken 0.3 ms after; asks to submit 101 0.5 ms later: gated by
    // the fence just before
    KGTWaited(&s, 100, 5000, 21300, &T1);
    assert(kgt_waits.blocked == 1 && kgt_waits.wake_ns == 300);
    KGTSubmitTimed(&s, 101, 21800, &T1);
    assert(kgt_subs.after_wait == 1 && kgt_subs.gated == 1 && kgt_subs.on_prev == 1 && kgt_subs.detect_ns == 300 &&
        kgt_subs.host_ns == 500);
    KGTSubmitTimed(&s, 102, 22000, &T1);   // its wait used: none now
    assert(kgt_subs.none == 1);
    // 101 put on the ring 0.9 ms after 100's end: a bubble; it ran 20 ms
    put(100, 101, 21900);
    retire(100, 101, 41900, 41950);
    assert(kgt_ring.bubbles == 1 && kgt_ring.bubble_ns == 900 && kgt_ring.run_ns == 40000 &&
        kgt_ring.run_max_ns == 20000 && kgt_ring.deliver_max_ns == 100);
    // 102 at 50000 (a bubble of 8.1 ms), 103 and 104 behind it
    put(101, 102, 50000);
    put(102, 103, 51000);
    put(103, 104, 52000);
    retire(101, 102, 70000, 70010);
    assert(kgt_ring.bubbles == 2 && kgt_ring.bubble_ns == 9000 && kgt_ring.run_ns == 60000);
    // 103 and 104 in one delivery: 103 queued from 51000 to 70000 and ran to 90000; 104 together, its end the
    // time the driver saw it
    retire(102, 104, 90000, 110000);
    assert(kgt_ring.queued == 1 && kgt_ring.queue_ns == 19000 && kgt_ring.run_ns == 80000 && kgt_ring.together == 1);
    assert(KGTEnd(103) == 90000 && KGTEnd(104) == 110000 && kgt_ring.deliver_max_ns == 20000);
    // 105, put on the ring before 104 was seen: queued behind 104's kept end
    put(104, 105, 100000);
    retire(104, 105, 130000, 130005);
    assert(kgt_ring.queued == 2 && kgt_ring.queue_ns == 29000 && kgt_ring.run_ns == 100000);
    // Waits: on 104 from before it was seen (woken from its kept end); on 102, 10 ms after its end (done late);
    // on 102, 60 ms after (stale)
    KGTWaited(&s, 104, 95000, 110400, &T2);
    assert(kgt_waits.blocked == 2 && kgt_waits.wake_ns == 700 && kgt_waits.wake_max_ns == 400);
    KGTWaited(&s, 102, 80000, 80100, &T2);
    assert(kgt_waits.done == 1 && kgt_waits.late_ns == 10000);
    KGTWaited(&s, 102, 70000 + 60 * MS, 70000 + 60 * MS + 50, &T3);
    assert(kgt_waits.stale == 1 && kgt_waits.ok == 4);
    // T2's last wait found 102 done: its next submission is after a wait, not gated
    KGTSubmitTimed(&s, 106, 81000, &T2);
    assert(kgt_subs.after_wait == 2 && kgt_subs.gated == 1 && kgt_subs.host_ns == 1400);
    // T1 woken by an older fence (103), then submits 106: gated, not on the one just before
    KGTWaited(&s, 103, 60000, 90500, &T1);
    KGTSubmitTimed(&s, 106, 91000, &T1);
    assert(kgt_subs.gated == 2 && kgt_subs.on_prev == 1 && kgt_subs.detect_ns == 800 && kgt_subs.detect_max_ns == 500);
    // 300 fences later 102's slot holds 358: a wait on 102 does not know its end
    for (uint32_t f = 106; f < 406; ++f) {
        put(f - 1, f, 200000 + f);
    }
    assert(KGTEnd(102) == 0 && KGTEnd(103) == 0);
    KGTWaited(&s, 102, 300000, 300100, &T1);
    assert(kgt_waits.unknown == 1);
    KGTSubmitTimed(&s, 406, 300200, &T1);  // after a wait, its end not known: not gated
    assert(kgt_subs.after_wait == 4 && kgt_subs.gated == 2);
    // 106-405 retire at once: only the newest 256 (150-405) are kept, all retired with another
    retire(105, 405, 400000, 400001);
    assert(kgt_ring.together == 257 && kgt_ring.unknown == 44);
    // An idle GPU: a fence put on the ring more than 50 ms after the last end
    put(405, 406, 400000 + 51 * MS);
    retire(405, 406, 400000 + 52 * MS, 400000 + 52 * MS);
    assert(kgt_ring.idle == 2);
    ring_sum_holds();
    assert(kgt_ring.fences == 307 && kgt_ring.deliveries == 7);
    printf("hand-worked: ok\n");
}

// A space's slots: each thread's own wait; a fifth thread takes the slot with the oldest return
static void slots()
{
    KUCSpace s = {};
    reset(9);
    put(9, 10, 100);
    retire(9, 10, 1000, 1010);
    KGTSubmitTimed(&s, 11, 1100, &T1);     // no wait yet: none
    KGTWaited(&s, 10, 500, 1200, &W);      // the completion waiter
    KGTSubmitTimed(&s, 11, 1300, &T1);     // still none: W's wait is not T1's
    assert(kgt_subs.none == 2 && kgt_subs.after_wait == 0);
    KGTWaited(&s, 10, 600, 1400, &T1);
    KGTWaited(&s, 10, 700, 1500, &W);      // W again, in its own slot
    KGTSubmitTimed(&s, 11, 1700, &T1);
    assert(kgt_subs.after_wait == 1 && kgt_subs.host_ns == 300 && kgt_subs.detect_ns == 400);
    // Slots now: W (1500), T1 (used: 0). T2 and T3 fill the empty ones; T4 takes T1's used slot; T5 the oldest
    // return then, W's
    KGTWaited(&s, 10, 800, 1600, &T2);
    KGTWaited(&s, 10, 800, 1700, &T3);
    KGTWaited(&s, 10, 800, 1800, &T4);
    KGTWaited(&s, 10, 800, 1900, &T5);
    for (const KGTThread &t : s.kgt_thread) {
        assert(t.thread != &T1 && t.thread != &W);
    }
    KGTSubmitTimed(&s, 12, 2000, &W);
    KGTSubmitTimed(&s, 12, 2000, &T1);
    assert(kgt_subs.none == 4);
    for (int *t : {&T2, &T3, &T4, &T5}) {
        KGTSubmitTimed(&s, 12, 2000, t);
    }
    assert(kgt_subs.after_wait == 5 && kgt_subs.host_ns == 300 + 400 + 300 + 200 + 100);
    printf("slots: ok\n");
}

// The sequence's wrap, and more fences in one delivery than the table keeps
static void wrap()
{
    KUCSpace s = {};
    reset(0xfffffffdu);
    put(0xfffffffdu, 0xfffffffeu, 1000);
    put(0xfffffffeu, 0xffffffffu, 2000);
    put(0xffffffffu, 0u, 3000);
    put(0u, 2u, 4000);                   // two fences at once (GPUFENCE's batches)
    retire(0xfffffffdu, 0xffffffffu, 9000, 9100);
    assert(kgt_ring.fences == 2 && kgt_ring.idle == 1 && kgt_ring.together == 1 && KGTEnd(0xffffffffull) == 9100);
    retire(0xffffffffu, 2u, 12000, 12000);  // 0 first: queued behind 0xffffffff's kept end
    assert(kgt_ring.fences == 5 && kgt_ring.queued == 1 && kgt_ring.queue_ns == 6100 && kgt_ring.together == 3);
    assert(KGTEnd(1) == 12000 && KGTEnd(2) == 12000);
    KGTWaited(&s, 0x100000001ull, 3500, 12100, &T1);  // a 64-bit fence: its low 32 bits
    assert(kgt_waits.blocked == 1 && kgt_waits.wake_ns == 100);
    // 1,000 fences retired at once: the oldest 744 are not kept
    for (uint32_t f = 3; f <= 1002; ++f) {
        put(f - 1, f, 20000 + f);
    }
    retire(2, 1002, 50000, 50000);
    assert(kgt_ring.fences == 1005 && kgt_ring.unknown == 744 && kgt_ring.together == 3 + 256);
    ring_sum_holds();
    printf("wrap: ok\n");
}

// An in-order GPU: each fence starts at max(its submission, the previous one's completion) and runs its time;
// its interrupt is taken `irq` after; the driver sees the fence page `deliver` after that, and retires every
// fence completed by then. Some submissions are gated by a thread's wait on the last fence submitted (woken
// when it is seen, back `wake` later, then `host` later asking to submit). The reference keeps its own tables.
struct Ref {
    std::map<uint32_t, uint64_t> sub, end;
    uint64_t fences = 0, queued = 0, queue = 0, bubbles = 0, bubble = 0, idle = 0, run = 0, together = 0;
    uint64_t deliveries = 0, deliver = 0, gated = 0, detect = 0, host = 0, wake = 0;
};
static void random_runs(uint32_t first, uint32_t seed)
{
    std::mt19937_64 rng(seed);
    KUCSpace s = {};
    reset(first - 1);
    Ref ref;
    uint64_t t = 1000000;
    uint32_t submitted = first - 1, retired = first - 1;
    uint64_t gpu_free = 0;               // when the GPU finishes what it has
    std::map<uint32_t, uint64_t> done;   // completion times
    uint64_t last_ref_end = 0;
    uint32_t last_ref_seq = first - 1;
    const int steps = 4000;
    for (int i = 0; i < steps; ++i) {
        const bool gate = submitted != retired && rng() % 3 == 0;
        if (gate) {
            // T1 waits for the last fence submitted: every fence up to it completes, is delivered, and wakes it
            const uint64_t call = t;
            const uint32_t f = submitted;
            // deliveries: the interrupt for the first fence pending, then the driver sees every fence completed
            uint64_t h = done[retired + 1] + 2000 + rng() % 30000, seen = 0;
            while (retired != f) {
                seen = h + 5000 + rng() % 40000;
                uint32_t upto = retired + 1;
                while (upto != f && done[upto + 1] <= seen) {
                    ++upto;
                }
                // reference: the first ran from max(sub, last end), the rest together
                const uint32_t g = retired + 1;
                const uint64_t prev = last_ref_seq == retired ? last_ref_end : 0;
                ref.fences += upto - retired;
                if (prev && ref.sub[g] < prev) {
                    ++ref.queued;
                    ref.queue += prev - ref.sub[g];
                } else if (prev && ref.sub[g] - prev <= 50 * MS) {
                    ++ref.bubbles;
                    ref.bubble += ref.sub[g] - prev;
                } else {
                    ++ref.idle;
                }
                ref.run += h - std::max(ref.sub[g], prev);
                ref.end[g] = h;
                for (uint32_t k = g + 1; k != upto + 1; ++k) {
                    ++ref.together;
                    ref.end[k] = seen;
                }
                ++ref.deliveries;
                ref.deliver += seen - h;
                last_ref_seq = upto;
                last_ref_end = ref.end[upto];
                retire(retired, upto, h, seen);
                retired = upto;
                h = retired != f ? done[retired + 1] + 2000 + rng() % 30000 : 0;
            }
            const uint64_t ret = seen + 3000 + rng() % 20000;    // woken once the driver has seen it
            ref.wake += ret - ref.end[f];
            fake_now = ret;
            KGTWaited(&s, f, call, ret, &T1);
            t = ret + 1000 + rng() % 200000;
            ref.gated += call < ref.end[f] ? 1 : 0;
            ref.detect += ret - ref.end[f];
            ref.host += t - ret;
        } else {
            t += rng() % 3 ? rng() % 5000 : 1000 + rng() % (80 * MS);
        }
        // T1 asks to submit; the fence goes on the ring 30 µs later
        KGTSubmitTimed(&s, (uint64_t)submitted + 1, t, &T1);
        const uint64_t at = t + 30000;
        put(submitted, submitted + 1, at);
        ++submitted;
        ref.sub[submitted] = at;
        const uint64_t start = std::max(at, gpu_free);
        gpu_free = start + (rng() % 4 ? 100000 + rng() % (30 * MS) : 1000 + rng() % 20000);  // some done at once
        done[submitted] = gpu_free;
        t = at;
    }
    ring_sum_holds();
    assert(kgt_ring.fences == ref.fences && kgt_ring.queued == ref.queued && kgt_ring.queue_ns == ref.queue);
    assert(kgt_ring.bubbles == ref.bubbles && kgt_ring.bubble_ns == ref.bubble && kgt_ring.idle == ref.idle);
    assert(kgt_ring.run_ns == ref.run && kgt_ring.together == ref.together && kgt_ring.unknown == 0);
    assert(kgt_ring.deliveries == ref.deliveries && kgt_ring.deliver_ns == ref.deliver);
    assert(kgt_waits.ok == kgt_subs.after_wait && kgt_waits.blocked == kgt_waits.ok && kgt_waits.wake_ns == ref.wake);
    assert(kgt_subs.gated == ref.gated && kgt_subs.detect_ns == ref.detect && kgt_subs.host_ns == ref.host);
    assert(kgt_subs.n == (uint64_t)steps && kgt_subs.none + kgt_subs.after_wait == kgt_subs.n);
    printf("random first=%#x seed=%u: fences=%llu queued=%llu bubbles=%llu idle=%llu together=%llu gated=%llu\n",
        first, seed, (unsigned long long)kgt_ring.fences, (unsigned long long)kgt_ring.queued,
        (unsigned long long)kgt_ring.bubbles, (unsigned long long)kgt_ring.idle, (unsigned long long)kgt_ring.together,
        (unsigned long long)kgt_subs.gated);
}

static void report()
{
    const uint64_t big = 9999999999999999ull;  // 16 digits: counts and nanoseconds no run reaches
    kgt_ring = KGTRingCounts{big, big, big, big, big, big, big, big, big, big, big, big, big, big, big};
    kgt_waits = KGTWaitCounts{big, big, big, big, big, big, big, big, big};
    kgt_subs = KGTSubmitCounts{big, big, big, big, big, big, big, big, big};
    lines.clear();
    KGTTestReport();                    // such numbers still fit a kernel line
    assert(lines.size() == 4);
    kgt_ring = KGTRingCounts{3093, 812, 14300000, 31000000, 2100, 9100000, 48000000, 181, 68000000, 195000000,
        12, 0, 3081, 300000, 2000000};
    kgt_waits = KGTWaitCounts{34044, 20000, 6000000, 3000000, 13000, 2000000, 49000000, 1044, 0};
    kgt_subs = KGTSubmitCounts{3093, 3000, 2900, 2800, 7000000, 3500000, 15000000, 9000000, 93};
    lines.clear();
    KGTTestReport();
    assert(lines[0] == "KEBAB GPUTIME: ring; fences=3093 queued=812 queue_us=14300 queue_max_us=31000 bubbles=2100 "
        "bubble_us=9100 bubble_max_us=48000\n");
    assert(lines[1] == "KEBAB GPUTIME: run; idle=181 run_us=68000 run_max_us=195000 together=12 unknown=0 "
        "deliveries=3081 deliver_us=300 deliver_max_us=2000\n");
    assert(lines[2] == "KEBAB GPUTIME: waits; ok=34044 blocked=20000 wake_us=6000 wake_max_us=3000 done=13000 "
        "late_us=2000 late_max_us=49000 stale=1044 unknown=0\n");
    assert(lines[3] == "KEBAB GPUTIME: submits; n=3093 after_wait=3000 gated=2900 on_prev=2800 detect_us=7000 "
        "detect_max_us=3500 host_us=15000 host_max_us=9000 none=93\n");
    for (const auto &line : lines) {
        fputs(line.c_str(), stdout);
    }
    printf("report: ok\n");
}

int main()
{
    hand_worked();
    slots();
    wrap();
    for (uint32_t seed = 1; seed <= 4; ++seed) {
        random_runs(1000, seed);
        random_runs(0xffffffffu - 2000 * seed, seed + 100);    // across the 32-bit wrap
    }
    report();
    printf("all ok\n");
    return 0;
}
