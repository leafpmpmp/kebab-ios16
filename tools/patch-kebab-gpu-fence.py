#!/usr/bin/env python3
"""The lasting interrupt and fence path: stage 2, step 2 (kebab 0055).

GPUFENCE (console command 113, once per boot, after GPUMAP) runs 10,000 fences through the CP that
GPUMAP left idle at ring word 503, fence 9, with the GPU's interrupt open for the whole run:

  - RBBM_INT_0_MASK opens CP_CACHE_FLUSH_TS (the latch cleared first, as GPUIRQ does) and INTID 332
    is enabled. GPUIRQ's claim and handler stay: at interrupt level the handler disables the SPI,
    keeps the time and wakes a waiter;
  - a driver thread (kernel_thread_start) sleeps until a delivery; under the GPU lock it clears the
    status, then reads the fence page, retires, enables the SPI again and wakes the submitter. With
    work in flight and nothing retired for 100 ms it tells a lost interrupt (the fence moved) from
    a hang (it didn't);
  - the console thread submits CP_EVENT_WRITE CACHE_FLUSH_TS fences (7 words, the interrupt bit
    set) on the 1,024-word ring, wrapping 68 times, packets straddling the end as Linux's do:
      - latency: 2,000 one at a time, the submitter asleep until each retires;
      - throughput: 8,000 with up to 128 in flight, asleep only when 128 are;
    with a full status sample after the first part and every 1,024 fences;
  - the thread stops, the mask goes back to 0, the latch is cleared and the SPI disabled.

Every GPU access by either thread is one pass of the CP gate under one IOLock (the gate's backing
check refuses a second caller); nobody sleeps holding it. GPU stores: RBBM_INT_0_MASK,
RBBM_INT_CLEAR_CMD (CP_CACHE_FLUSH_TS only) and CP_RB_WPTR. After a failure past the first store
the thread is stopped, the interrupt closed and the CP quarantined as GPUIRQ does.

The record is capture source 49 (KGF1, 1,344 B; the capture protocol's last source becomes 49):
latency histograms from the WPTR store to the handler, to the driver thread and to the submitter,
and the cost of a service, a submission and one gate pass.

usage: patch-kebab-gpu-fence.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_fence.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0055: GPUFENCE's record (console GPUFENCE, capture source 49). Stage 2 step 2: the lasting
 * interrupt and fence path. On the CP that GPUMAP left (idle at ring word 503, fence 9):
 *
 *   - RBBM_INT_0_MASK opens CP_CACHE_FLUSH_TS for the whole run and INTID 332 (claimed by GPUIRQ,
 *     whose handler stays: it disables the SPI and wakes a waiter) is enabled;
 *   - a driver thread sleeps until a delivery, then, under the GPU lock, clears the status, reads the
 *     fence page, retires, re-enables the SPI and wakes the submitter;
 *   - the console thread submits 10,000 fences (CP_EVENT_WRITE CACHE_FLUSH_TS with its interrupt
 *     bit, 7 words each) on the 1,024-word ring, wrapping 68 times:
 *       - latency: 2,000 one at a time, each followed by a sleep until it retires;
 *       - throughput: 8,000 with up to 128 in flight, sleeping only when the ring is full;
 *   - the thread stops, the mask goes back to 0 and the SPI is disabled.
 *
 * Latencies are from the moment before the WPTR store: to the handler (interrupt level), to the
 * driver thread running, and to the submitter running again. Histogram bucket b counts
 * [64 << b, 128 << b) ns (bucket 0 also counts anything shorter, bucket 23 anything longer).
 */
#ifndef KEBAB_GPU_FENCE_H
#define KEBAB_GPU_FENCE_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>

#define KEBAB_GPU_FENCE_MAGIC     0x3146474bu   /* "KGF1" */
#define KEBAB_GPU_FENCE_SCHEMA    1u
#define KEBAB_GPU_FENCE_LATENCY   2000u         /* one at a time */
#define KEBAB_GPU_FENCE_TOTAL     10000u
#define KEBAB_GPU_FENCE_INFLIGHT  128u          /* 896 of the ring's 1,024 words */
#define KEBAB_GPU_FENCE_WORDS     7u            /* KCPFenceWords() */
#define KEBAB_GPU_FENCE_RING      1024u         /* CP_RB_CNTL 0x209: 512 qwords */
#define KEBAB_GPU_FENCE_BUCKETS   24u
#define KEBAB_GPU_FENCE_SAMPLE_EVERY 1024u      /* a full status sample every so many fences */

/* phase: how far it got (KGF_DONE when everything passed) */
enum {
	KGF_EMPTY = 0, KGF_CHECKED = 1, KGF_UNMASKED = 2, KGF_RUNNING = 3, KGF_LATENCY = 4,
	KGF_THROUGHPUT = 5, KGF_STOPPED = 6, KGF_RESTORED = 7, KGF_DONE = 8
};
/* reason: the check that stopped it */
enum {
	KGFR_NONE = 0, KGFR_STATE = 1, KGFR_ACCESS = 2, KGFR_UNMASK = 3, KGFR_THREAD = 4, KGFR_TIMEOUT = 5,
	KGFR_FENCE = 6, KGFR_FAULT = 7, KGFR_HANG = 8, KGFR_LOST = 9, KGFR_STATUS = 10, KGFR_STOP = 11,
	KGFR_RESTORE = 12, KGFR_FINAL = 13
};
/* stats[]: what each histogram measures */
enum {
	KGF_STAT_IRQ = 0,       /* WPTR store to the handler (latency part) */
	KGF_STAT_WAKE = 1,      /* WPTR store to the driver thread running (latency part) */
	KGF_STAT_CLIENT = 2,    /* WPTR store to the submitter running again (latency part) */
	KGF_STAT_SERVICE = 3,   /* the driver thread's work per delivery, lock to unlock */
	KGF_STAT_SUBMIT = 4,    /* one submission, lock to unlock */
	KGF_STAT_GATE = 5,      /* one pass of the CP gate */
	KGF_STATS = 6
};

struct kebab_gpu_fence_stats {
	uint32_t count, beyond;                 /* beyond: longer than bucket 23's start */
	uint64_t min_ns, max_ns, sum_ns;
	uint32_t bucket[KEBAB_GPU_FENCE_BUCKETS];
};

struct kebab_gpu_fence_observation {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, touched, quarantined;
	uint32_t latency_count, total, inflight_limit, words;
	uint32_t first_sequence, submitted, retired, last_fence;        /* sequence numbers */
	uint32_t deliveries, empty, readback, max_inflight;             /* readback: status right after the clear */
	uint32_t wraps, samples, thread_started, thread_stopped;
	uint32_t thread_error, idle_wakeups, stray, settle_polls;
	uint32_t mask_restored, spi_disabled, full_waits, client_waits;
	uint64_t epoch, elapsed_us, latency_us, throughput_us;
	uint64_t gic_delivered;
	uint32_t end_wptr, restore_polls;         /* restore_polls: until the GIC's pending bit fell */
	struct kebab_gpu_irq_sample initial, after_latency, final, failed;
	struct kebab_gpu_irq_gic before, final_gic;
	struct kebab_gpu_fence_stats stats[KGF_STATS];
	uint32_t wrap_words[16];                /* ring words 1016-1023 and 0-7 after the first wrap */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_fence_stats) == 128, "CAP49 stats128");
static_assert(sizeof(struct kebab_gpu_fence_observation) == 1344, "CAP49 schema1 bytes");
extern "C" {
#else
_Static_assert(sizeof(struct kebab_gpu_fence_observation) == 1344, "CAP49 schema1 bytes");
#endif
int kebab_a650_gpu_fence_prepare(void);
int kebab_a650_gpu_fence_snapshot(struct kebab_gpu_fence_observation *);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_FENCE_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Fence.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_FENCE_H
#define KEBAB_NATIVE_A650_FENCE_H
/*
 * kebab 0055: the lasting interrupt and fence path (stage 2, step 2), on the CP that GPUMAP left.
 * Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Map.h: it uses GPUIRQ's claim of
 * INTID 332 and its handler (KGQFires(): at interrupt level the SPI is disabled, kgq_fired raised
 * and its waiter woken), GPUIRQ's samples and the CP as GPUMAP left it (ring word 503, fence 9).
 *
 * Two threads touch the GPU: the console thread (submissions and samples) and a driver thread
 * (deliveries). Every GPU access is one pass of the CP gate under kgf_lock: never two at once (the
 * gate's backing check refuses a second caller), and nobody sleeps holding it. GPU stores:
 * RBBM_INT_0_MASK (CP_CACHE_FLUSH_TS, 0 again at the end), RBBM_INT_CLEAR_CMD (that bit) and
 * CP_RB_WPTR. No retry, no reset.
 */
#include <kern/kebab_gpu_fence.h>
#ifndef KGF_HOST
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <IOKit/IOLocks.h>
#endif

enum {
    KGF_START = KGM_START + 2 * (4 + KEBAB_GPU_FENCE_WORDS) + KEBAB_GPU_FENCE_WORDS,
    KGF_FIRST_SEQUENCE = KGM_FIRST_SEQUENCE + KEBAB_GPU_MAP_ROUNDS,
    KGF_LAST_SEQUENCE = KGF_FIRST_SEQUENCE + KEBAB_GPU_FENCE_TOTAL - 1,
    KGF_END = (KGF_START + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING,
    KGF_WRAPS = (KGF_START + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) / KEBAB_GPU_FENCE_RING,
    KGF_WAIT_MS = 250,      /* the submitter's longest wait for one retirement */
    KGF_IDLE_MS = 10,       /* the driver thread's sleep without a delivery */
    KGF_HANG_MS = 100,      /* in flight and nothing retired for so long: hung, or a lost interrupt */
    KGF_STOP_MS = 1000,
};
static_assert(KGF_START == 503 && KGF_FIRST_SEQUENCE == 10 && KGF_END == 871 && KGF_WRAPS == 68,
    "the ring as GPUMAP leaves it");
static_assert(KEBAB_GPU_FENCE_INFLIGHT * KEBAB_GPU_FENCE_WORDS < KEBAB_GPU_FENCE_RING, "never full");

extern "C" int kebab_rpmh_gpu_cp_fence(KebabA650CpOwnerToken *, uint32_t *);

static kebab_gpu_fence_observation *kgf_observation;
static uint32_t kgf_once;
static int kgf_result = EAGAIN;
static IOLock *kgf_lock;                /* one GPU access at a time: the gate, the registers, the ring */
static uint32_t kgf_stop, kgf_done, kgf_error, kgf_mask_set, kgf_thread_running, kgf_wrap_kept;
static uint32_t kgf_submitted;          /* the last sequence on the ring */
static uint32_t kgf_retired;            /* the last sequence retired; the submitter's wait event */
static uint32_t kgf_wptr;               /* the ring position after the last submission */
static uint64_t kgf_retire_handler, kgf_retire_wake;    /* the delivery that last moved kgf_retired */
static uint64_t kgf_progress;           /* when kgf_retired last moved, or work went into an idle ring */

#ifndef KGF_HOST
static void
KGFClean(uintptr_t cpu, uint32_t bytes)
{
    KGMClean(cpu, bytes);
}
#endif

static uint64_t
KGFNs(uint64_t from, uint64_t to)
{
    uint64_t ns = 0;
    if (to > from) {
        absolutetime_to_nanoseconds(to - from, &ns);
    }
    return ns;
}

static void
KGFStat(kebab_gpu_fence_stats *s, uint64_t ns)
{
    if (!s->count || ns < s->min_ns) {
        s->min_ns = ns;
    }
    if (ns > s->max_ns) {
        s->max_ns = ns;
    }
    s->sum_ns += ns;
    ++s->count;
    unsigned b = 0;
    for (uint64_t v = ns >> 7; v && b < KEBAB_GPU_FENCE_BUCKETS - 1; v >>= 1) {
        ++b;
    }
    if (ns >= (128ull << (KEBAB_GPU_FENCE_BUCKETS - 1))) {
        ++s->beyond;
    }
    ++s->bucket[b];
}

/* The first reason stays, whichever thread found it */
static int
KGFFail(kebab_gpu_fence_observation *r, uint32_t reason, int error)
{
    uint32_t none = KGFR_NONE;
    __atomic_compare_exchange_n(&r->reason, &none, reason, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
    return error;
}

/* One pass of the CP gate, timed; under kgf_lock */
static int
KGFGate(kebab_gpu_fence_observation *r)
{
    const uint64_t begin = mach_absolute_time();
    const int error = KCPNativeGate(&kcp_native);
    KGFStat(&r->stats[KGF_STAT_GATE], KGFNs(begin, mach_absolute_time()));
    return error;
}

static uint32_t
KGFFence(void)
{
    KARAcquireNC();
    return ((volatile const uint32_t *)kvg_engine.backing.region[5].cpu)[1];
}

/* A full sample (GPUIRQ's reads) under the lock; the console thread only */
static int
KGFSample(kebab_gpu_fence_observation *r, kebab_gpu_irq_sample *s, uint32_t mask)
{
    IOLockLock(kgf_lock);
    const int error = KGQSample(s);
    IOLockUnlock(kgf_lock);
    if (error) {
        return KGFFail(r, KGFR_ACCESS, error);
    }
    ++r->samples;
    if (KGQFaulted(s, mask)) {
        r->failed = *s;
        return KGFFail(r, KGFR_FAULT, EIO);
    }
    return 0;
}

/* One delivery, on the driver thread. The status is cleared before the fence page is read: a fence
 * that completes after the clear raises the line again and comes as the next delivery. */
static int
KGFService(kebab_gpu_fence_observation *r, uint64_t handler, uint64_t woke)
{
    IOLockLock(kgf_lock);
    const uint64_t begin = mach_absolute_time();
    uint32_t reason = KGFR_ACCESS;
    int error = KGFGate(r);
    if (!error) {
        const uint32_t status = KARReadGpu(KCP_RBBM_INT_0_STATUS);
        if (status & ~KEBAB_GPU_IRQ_TS_BIT) {
            reason = KGFR_STATUS;
            error = EIO;
        } else if (status) {
            *(volatile uint32_t *)(kcp_native.base + KGQ_RBBM_INT_CLEAR_CMD * 4) = KEBAB_GPU_IRQ_TS_BIT;
            KCPNativeBarrier(&kcp_native);
            if (KARReadGpu(KCP_RBBM_INT_0_STATUS)) {
                ++r->readback;
            }
        } else {
            ++r->empty;
        }
    }
    if (!error) {
        const uint32_t fence = KGFFence();
        const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
        const uint32_t submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
        r->last_fence = fence;
        if ((int32_t)(fence - retired) < 0 || (int32_t)(fence - submitted) > 0) {
            reason = KGFR_FENCE;
            error = EIO;
        } else if (fence != retired) {
            kgf_retire_handler = handler;
            kgf_retire_wake = woke;
            __atomic_store_n(&kgf_progress, mach_absolute_time(), __ATOMIC_RELEASE);
            __atomic_store_n(&kgf_retired, fence, __ATOMIC_RELEASE);
        }
    }
    if (!error) {
        kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    }
    KGFStat(&r->stats[KGF_STAT_SERVICE], KGFNs(begin, mach_absolute_time()));
    IOLockUnlock(kgf_lock);
    thread_wakeup((event_t)&kgf_retired);
    return error ? KGFFail(r, reason, error) : 0;
}

/* No delivery for KGF_IDLE_MS. Work in flight and nothing retired for KGF_HANG_MS: the fence page
 * tells a lost interrupt (the fence moved) from a hang (it didn't). Memory only. */
static int
KGFIdle(kebab_gpu_fence_observation *r, uint64_t now)
{
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    if (__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) == retired ||
        KGFNs(__atomic_load_n(&kgf_progress, __ATOMIC_ACQUIRE), now) < (uint64_t)KGF_HANG_MS * NSEC_PER_MSEC) {
        return 0;
    }
    const uint32_t fence = KGFFence();
    r->last_fence = fence;
    return fence != retired ? KGFFail(r, KGFR_LOST, EIO) : KGFFail(r, KGFR_HANG, ETIMEDOUT);
}

/* The driver thread: asleep until GPUIRQ's handler raises kgq_fired, or KGF_IDLE_MS */
static void
KGFThread(void *argument, wait_result_t)
{
    auto *r = (kebab_gpu_fence_observation *)argument;
    __atomic_store_n(&r->thread_started, 1, __ATOMIC_RELEASE);
    int error = 0;
    while (!error && !__atomic_load_n(&kgf_stop, __ATOMIC_ACQUIRE)) {
        assert_wait_timeout((event_t)&kgq_fired, THREAD_UNINT, KGF_IDLE_MS, NSEC_PER_MSEC);
        wait_result_t waited = THREAD_AWAKENED;
        if (__atomic_load_n(&kgq_fired, __ATOMIC_ACQUIRE) || __atomic_load_n(&kgf_stop, __ATOMIC_ACQUIRE)) {
            clear_wait(current_thread(), THREAD_AWAKENED);
        } else {
            waited = thread_block(THREAD_CONTINUE_NULL);
        }
        const uint64_t woke = mach_absolute_time();
        /* The handler disabled the SPI: nothing more comes until KGFService() enables it again */
        const uint32_t fired = __atomic_exchange_n(&kgq_fired, 0, __ATOMIC_ACQ_REL);
        if (fired) {
            r->deliveries += fired;
            error = KGFService(r, kgq_handler_abs, woke);
        } else if (waited == THREAD_TIMED_OUT) {
            ++r->idle_wakeups;
            error = KGFIdle(r, woke);
        }
    }
    if (error) {
        __atomic_store_n(&r->thread_error, (uint32_t)error, __ATOMIC_RELEASE);
        __atomic_store_n(&kgf_error, (uint32_t)error, __ATOMIC_RELEASE);
        thread_wakeup((event_t)&kgf_retired);
    }
    __atomic_store_n(&r->thread_stopped, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&kgf_done, 1, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&kgf_done);
    thread_terminate(current_thread());
}

/* The submitter sleeps until `sequence` retires (or the driver thread fails) */
static int
KGFWait(kebab_gpu_fence_observation *r, uint32_t sequence, uint64_t *woke)
{
    const uint64_t begin = mach_absolute_time();
    for (;;) {
        const int failed = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
        if (failed) {
            return failed;
        }
        if ((int32_t)(__atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) - sequence) >= 0) {
            *woke = mach_absolute_time();
            return 0;
        }
        if (KGFNs(begin, mach_absolute_time()) >= (uint64_t)KGF_WAIT_MS * NSEC_PER_MSEC) {
            return KGFFail(r, KGFR_TIMEOUT, ETIMEDOUT);
        }
        assert_wait_timeout((event_t)&kgf_retired, THREAD_UNINT, KGF_WAIT_MS, NSEC_PER_MSEC);
        if (__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE) ||
            (int32_t)(__atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) - sequence) >= 0) {
            clear_wait(current_thread(), THREAD_AWAKENED);
        } else {
            ++r->client_waits;
            thread_block(THREAD_CONTINUE_NULL);
        }
    }
}

/* One fence on the ring, wrapping at 1,024 words (a packet may straddle the end, as Linux's do) */
static int
KGFSubmit(kebab_gpu_fence_observation *r, uint32_t sequence, uint64_t *submitted)
{
    const int failed = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    if (failed) {
        return failed;
    }
    uint32_t words[KEBAB_GPU_FENCE_WORDS];
    KCPFenceWords(words, sequence);
    auto *ring = (volatile uint32_t *)kvg_engine.backing.region[0].cpu;
    IOLockLock(kgf_lock);
    const uint64_t begin = mach_absolute_time();
    const int error = KGFGate(r);
    if (!error) {
        for (unsigned i = 0; i < KEBAB_GPU_FENCE_WORDS; ++i) {
            ring[kgf_wptr] = words[i];
            if (++kgf_wptr == KEBAB_GPU_FENCE_RING) {
                kgf_wptr = 0;
                ++r->wraps;
            }
        }
        if (!kgf_wrap_kept && r->wraps && kgf_wptr >= 8) {
            for (unsigned i = 0; i < 16; ++i) {
                r->wrap_words[i] = ring[(KEBAB_GPU_FENCE_RING - 8 + i) % KEBAB_GPU_FENCE_RING];
            }
            kgf_wrap_kept = 1;
        }
        KGFClean(kvg_engine.backing.region[0].cpu, 4096);
        const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
        if (__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) == retired) {
            __atomic_store_n(&kgf_progress, mach_absolute_time(), __ATOMIC_RELEASE);
        }
        *submitted = mach_absolute_time();
        *(volatile uint32_t *)(kcp_native.base + KCP_CP_RB_WPTR * 4) = kgf_wptr;
        KCPNativeBarrier(&kcp_native);
        __atomic_store_n(&kgf_submitted, sequence, __ATOMIC_RELEASE);
        if (sequence - retired > r->max_inflight) {
            r->max_inflight = sequence - retired;
        }
    }
    KGFStat(&r->stats[KGF_STAT_SUBMIT], KGFNs(begin, mach_absolute_time()));
    IOLockUnlock(kgf_lock);
    return error ? KGFFail(r, KGFR_ACCESS, error) : 0;
}

/* GPUIRQ's unmask: the latch cleared while masked, the mask opened, cleared again until the status
 * and the GIC's pending bit are 0. The SPI stays disabled until the driver thread runs. */
static int
KGFUnmask(kebab_gpu_fence_observation *r)
{
    kebab_gpu_irq_sample settled = {};
    kebab_gpu_irq_gic line = {};
    IOLockLock(kgf_lock);
    int error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    if (!error) {
        error = KGQWrite(KCP_RBBM_INT_0_MASK, KEBAB_GPU_IRQ_TS_BIT);
        kgf_mask_set = 1;
    }
    for (r->settle_polls = 0; !error;) {
        error = KGQSample(&settled);
        if (!error) {
            error = KGQGic(&line);
        }
        if (error || (!settled.rbbm_irq && !line.pending && !line.active) || ++r->settle_polls >= KGQ_POLLS) {
            break;
        }
        if (settled.rbbm_irq) {
            error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
        }
        IODelay(1);
    }
    IOLockUnlock(kgf_lock);
    if (error) {
        return KGFFail(r, KGFR_ACCESS, error);
    }
    if (KGQFaulted(&settled, KEBAB_GPU_IRQ_TS_BIT) || settled.rbbm_irq || line.enabled || line.pending ||
        line.active) {
        r->failed = settled;
        return KGFFail(r, KGFR_UNMASK, EIO);
    }
    return 0;
}

static int
KGFRun(kebab_gpu_fence_observation *r)
{
    int error = KGFUnmask(r);
    if (error) {
        return error;
    }
    r->phase = KGF_UNMASKED;
    kgf_stop = kgf_done = kgf_error = 0;
    kgf_submitted = kgf_retired = KGF_FIRST_SEQUENCE - 1;
    kgf_wptr = KGF_START;
    __atomic_store_n(&kgf_progress, mach_absolute_time(), __ATOMIC_RELEASE);
    __atomic_store_n(&kgq_fired, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&kgq_waiting, 1, __ATOMIC_RELEASE);
    thread_t thread = THREAD_NULL;
    if (kernel_thread_start(KGFThread, r, &thread) != KERN_SUCCESS) {
        return KGFFail(r, KGFR_THREAD, ENOMEM);
    }
    kgf_thread_running = 1;
    thread_deallocate(thread);
    kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    r->phase = KGF_RUNNING;

    /* Latency: one fence at a time, the submitter asleep until it retires */
    uint32_t sequence = KGF_FIRST_SEQUENCE;
    uint64_t begin = mach_absolute_time();
    for (unsigned n = 0; n < KEBAB_GPU_FENCE_LATENCY; ++n, ++sequence) {
        uint64_t submitted = 0, woke = 0;
        error = KGFSubmit(r, sequence, &submitted);
        if (!error) {
            error = KGFWait(r, sequence, &woke);
        }
        if (error) {
            return error;
        }
        KGFStat(&r->stats[KGF_STAT_IRQ], KGFNs(submitted, kgf_retire_handler));
        KGFStat(&r->stats[KGF_STAT_WAKE], KGFNs(submitted, kgf_retire_wake));
        KGFStat(&r->stats[KGF_STAT_CLIENT], KGFNs(submitted, woke));
    }
    r->latency_us = KGFNs(begin, mach_absolute_time()) / 1000;
    error = KGFSample(r, &r->after_latency, KEBAB_GPU_IRQ_TS_BIT);
    if (error) {
        return error;
    }
    r->phase = KGF_LATENCY;

    /* Throughput: up to KEBAB_GPU_FENCE_INFLIGHT in flight, asleep only when that many are */
    begin = mach_absolute_time();
    for (unsigned n = KEBAB_GPU_FENCE_LATENCY; n < KEBAB_GPU_FENCE_TOTAL; ++n, ++sequence) {
        while (sequence - 1 - __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) >= KEBAB_GPU_FENCE_INFLIGHT) {
            uint64_t woke = 0;
            ++r->full_waits;
            error = KGFWait(r, __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) + 1, &woke);
            if (error) {
                return error;
            }
        }
        uint64_t submitted = 0;
        error = KGFSubmit(r, sequence, &submitted);
        if (!error && (n + 1) % KEBAB_GPU_FENCE_SAMPLE_EVERY == 0) {
            kebab_gpu_irq_sample s = {};
            error = KGFSample(r, &s, KEBAB_GPU_IRQ_TS_BIT);
        }
        if (error) {
            return error;
        }
    }
    uint64_t woke = 0;
    error = KGFWait(r, KGF_LAST_SEQUENCE, &woke);
    if (error) {
        return error;
    }
    r->throughput_us = KGFNs(begin, woke) / 1000;
    r->phase = KGF_THROUGHPUT;
    return 0;
}

static int
KGFStop(kebab_gpu_fence_observation *r)
{
    if (!kgf_thread_running) {
        return 0;
    }
    __atomic_store_n(&kgf_stop, 1, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&kgq_fired);
    const uint64_t begin = mach_absolute_time();
    while (!__atomic_load_n(&kgf_done, __ATOMIC_ACQUIRE)) {
        if (KGFNs(begin, mach_absolute_time()) >= (uint64_t)KGF_STOP_MS * NSEC_PER_MSEC) {
            return KGFFail(r, KGFR_STOP, ETIMEDOUT);
        }
        assert_wait_timeout((event_t)&kgf_done, THREAD_UNINT, KGF_IDLE_MS, NSEC_PER_MSEC);
        if (__atomic_load_n(&kgf_done, __ATOMIC_ACQUIRE)) {
            clear_wait(current_thread(), THREAD_AWAKENED);
        } else {
            thread_block(THREAD_CONTINUE_NULL);
        }
    }
    kgf_thread_running = 0;
    return 0;
}

/* Whatever happened once touched: the SPI disabled, the mask 0, the latch cleared */
static int
KGFRestore(kebab_gpu_fence_observation *r)
{
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    IOLockLock(kgf_lock);
    int error = kgf_mask_set ? KGQWrite(KCP_RBBM_INT_0_MASK, 0) : 0;
    if (!error) {
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    }
    if (!error) {
        error = KGQSample(&r->final);
    }
    IOLockUnlock(kgf_lock);
    /* The GIC needs no gate: read even if the GPU refused, until a pending level drops (bounded) */
    int gic = KGQGic(&r->final_gic);
    for (r->restore_polls = 0; !gic && (r->final_gic.pending || r->final_gic.active) &&
        r->restore_polls < KGQ_POLLS; ++r->restore_polls) {
        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    r->spi_disabled = !gic && !r->final_gic.enabled;
    if (!error) {
        error = gic;
    }
    if (error) {
        return KGFFail(r, KGFR_ACCESS, error);
    }
    r->mask_restored = r->final.irq_mask == 0;
    if (!r->mask_restored || !r->spi_disabled || r->final.rbbm_irq || r->final_gic.pending ||
        r->final_gic.active || KGQFaulted(&r->final, 0)) {
        return KGFFail(r, KGFR_RESTORE, EIO);
    }
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_fence()), on the console thread */
extern "C" int kebab_a650_gpu_fence_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_fence_locked(uint32_t *touched)
{
    auto *r = kgf_observation;
    if (!touched || *touched || !r || !kgf_lock) {
        return ENOTSUP;
    }
    if (__atomic_load_n(&kgf_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgm_once, __ATOMIC_ACQUIRE) != 2 || kgm_result || !kgm_observation ||
        kgm_observation->phase != KGM_DONE ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGFFail(r, KGFR_STATE, ENOTSUP);
    }
    const uint64_t begin = mach_absolute_time();
    r->epoch = kcp_native.observation->receipt.epoch;
    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    const uint64_t delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    int error = KGQSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
    if (error) {
        return KGFFail(r, KGFR_ACCESS, error);
    }
    /* The CP as GPUMAP left it: idle at word 503, fence 9; mask 0, the SPI disabled and quiet */
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KGF_START || i.rptr != KGF_START || i.shadow != KGF_START ||
        i.fence != KGF_FIRST_SEQUENCE - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled ||
        r->before.pending || r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        return KGFFail(r, KGFR_STATE, EIO);
    }
    r->phase = KGF_CHECKED;
    *touched = r->touched = 1;

    error = KGFRun(r);
    const int stop = KGFStop(r);
    if (!error && !stop) {
        r->phase = KGF_STOPPED;
    }
    const int restore = KGFRestore(r);
    if (!error && !stop && !restore) {
        r->phase = KGF_RESTORED;
    }
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    r->end_wptr = kgf_wptr;
    r->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    r->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    r->elapsed_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (!error) {
        error = stop;
    }
    if (!error) {
        error = restore;
    }
    if (error) {
        return error;
    }
    const auto &f = r->final;
    if (f.wptr != KGF_END || f.rptr != KGF_END || f.shadow != KGF_END || f.fence != KGF_LAST_SEQUENCE ||
        r->submitted != KGF_LAST_SEQUENCE || r->retired != KGF_LAST_SEQUENCE || r->end_wptr != KGF_END ||
        r->wraps != KGF_WRAPS || !r->deliveries || r->deliveries > r->gic_delivered || r->stray ||
        r->thread_error || !r->thread_stopped || r->stats[KGF_STAT_CLIENT].count != KEBAB_GPU_FENCE_LATENCY ||
        r->stats[KGF_STAT_SUBMIT].count != KEBAB_GPU_FENCE_TOTAL) {
        return KGFFail(r, KGFR_FINAL, EIO);
    }
    r->phase = KGF_DONE;
    return KCPNativeGate(&kcp_native);
}

extern "C" int
kebab_a650_gpu_fence_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgf_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgf_result : EBUSY;
    }
    auto *r = (kebab_gpu_fence_observation *)IOMalloc(sizeof(kebab_gpu_fence_observation));
    if (!kgf_lock) {
        kgf_lock = IOLockAlloc();
    }
    if (r) {
        memset(r, 0, sizeof(*r));
        r->magic = KEBAB_GPU_FENCE_MAGIC;
        r->schema = KEBAB_GPU_FENCE_SCHEMA;
        r->bytes = sizeof(*r);
        r->latency_count = KEBAB_GPU_FENCE_LATENCY;
        r->total = KEBAB_GPU_FENCE_TOTAL;
        r->inflight_limit = KEBAB_GPU_FENCE_INFLIGHT;
        r->words = KEBAB_GPU_FENCE_WORDS;
        r->first_sequence = KGF_FIRST_SEQUENCE;
        kgf_observation = r;
    }
    if (!r || !kgf_lock) {
        error = ENOMEM;
    } else {
        uint32_t touched = 0;
        error = kebab_rpmh_gpu_cp_fence(&kcp_native.owner, &touched);
        r->quarantined = error && touched;
    }
    if (r) {
        r->result = (uint32_t)error;
    }
    kgf_result = error;
    __atomic_store_n(&kgf_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_fence_snapshot(kebab_gpu_fence_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgf_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgf_observation) {
        return kgf_result;
    }
    memcpy(out, kgf_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_FENCE_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>48)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>49)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_map.h \\\n', '\tkebab_gpu_map.h \\\n\tkebab_gpu_fence.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Map.h"          /* kebab 0054 */\n',
         '#include "KebabNativeA650Map.h"          /* kebab 0054 */\n'
         '#include "KebabNativeA650Fence.h"        /* kebab 0055 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        (r'''
/* Read-only, bounded normal-context inventory. This does not open the
''', r'''
/* kebab 0055: GPUFENCE, on the CP GPUMAP left: the same lock (held for the whole run; the driver
 * thread works under it too), the same CP checks and the same quarantine after a failure that
 * touched the GPU. */
extern int kebab_a650_gpu_fence_locked(uint32_t *);
int kebab_rpmh_gpu_cp_fence(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_fence(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    if (!touched || *touched || !KARSourceBound() || kebab_a650_zap_render_gate()) {
        return 95;
    }
    if (__atomic_exchange_n(&kebab_rpmh_global_lock.busy, 1, __ATOMIC_ACQ_REL)) {
        return 16;
    }
    int error = kebab_rpmh_gpu_cp_check_locked(token);
    if (!error && (!kebab_gpu_cp_book.complete || !kebab_gpu_cp_record->held ||
        kebab_gpu_cp_record->phase != KCP_EXECUTED || kebab_gpu_cp_record->result ||
        kebab_gpu_cp_record->epoch != 1 || kebab_gpu_cp_record->final_fence != 2 ||
        kebab_gpu_cp_record->final_rptr != KCP_FINAL_WPTR ||
        !kebab_gpu_cp_record->GPU_DMA_observed || !kebab_gpu_cp_record->namespace_unchanged)) {
        error = 95;
    }
    if (!error) {
        error = kebab_a650_gpu_fence_locked(touched);
    }
    if (error && *touched) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)error);
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_MAP 112u           /* kebab 0054 */\n'
         'extern void kebab_a650_gpu_map_hold_prepare(void);\n',
         '#define UD_GPU_MAP 112u           /* kebab 0054 */\n'
         'extern void kebab_a650_gpu_map_hold_prepare(void);\n'
         '#define UD_GPU_FENCE 113u         /* kebab 0055 */\n'
         'extern void kebab_a650_gpu_fence_hold_prepare(void);\n'),
        ('    if(received==7 && !memcmp(buf,"GPUMAP\\n",7))return UD_GPU_MAP;            /* kebab 0054 */\n',
         '    if(received==7 && !memcmp(buf,"GPUMAP\\n",7))return UD_GPU_MAP;            /* kebab 0054 */\n'
         '    if(received==9 && !memcmp(buf,"GPUFENCE\\n",9))return UD_GPU_FENCE;        /* kebab 0055 */\n'),
        ('\t} else if (command == UD_GPU_MAP) {          /* kebab 0054 */\n'
         '\t\tkebab_a650_gpu_map_hold_prepare();\n',
         '\t} else if (command == UD_GPU_MAP) {          /* kebab 0054 */\n'
         '\t\tkebab_a650_gpu_map_hold_prepare();\n'
         '\t} else if (command == UD_GPU_FENCE) {        /* kebab 0055 */\n'
         '\t\tkebab_a650_gpu_fence_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''        printf("KEBAB GPUMAP: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
''', r'''        printf("KEBAB GPUMAP: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
/* kebab 0055: GPUFENCE. The times line comes first: the end line is the last one. */
#include <kern/kebab_gpu_fence.h>
extern "C" void
kebab_a650_gpu_fence_hold_prepare(void)
{
    const int result = kebab_a650_gpu_fence_prepare();
    auto *r = (kebab_gpu_fence_observation *)IOMalloc(sizeof(kebab_gpu_fence_observation));
    if (r && !kebab_a650_gpu_fence_snapshot(r)) {
        unsigned long long v[KGF_STATS][3];
        for (unsigned i = 0; i < KGF_STATS; ++i) {
            const auto &s = r->stats[i];
            v[i][0] = s.min_ns;
            v[i][1] = s.count ? s.sum_ns / s.count : 0;
            v[i][2] = s.max_ns;
        }
        printf("KEBAB GPUFENCE: ns min,avg,max; irq=%llu,%llu,%llu wake=%llu,%llu,%llu client=%llu,%llu,%llu "
            "service=%llu,%llu,%llu submit=%llu,%llu,%llu gate=%llu,%llu,%llu\n",
            v[0][0], v[0][1], v[0][2], v[1][0], v[1][1], v[1][2], v[2][0], v[2][1], v[2][2],
            v[3][0], v[3][1], v[3][2], v[4][0], v[4][1], v[4][2], v[5][0], v[5][1], v[5][2]);
        printf("KEBAB GPUFENCE: end; result=%d; phase=%u reason=%u fences=%u,%u deliveries=%u,%llu "
            "empty=%u readback=%u wraps=%u inflight=%u full_waits=%u latency_us=%llu throughput_us=%llu "
            "thread=%u,%u,%u restored=%u,%u elapsed_us=%llu\n", result, r->phase, r->reason, r->retired,
            r->submitted, r->deliveries, r->gic_delivered, r->empty, r->readback, r->wraps, r->max_inflight,
            r->full_waits, r->latency_us, r->throughput_us, r->thread_started, r->thread_stopped,
            r->thread_error, r->mask_restored, r->spi_disabled, r->elapsed_us);
    } else {
        printf("KEBAB GPUFENCE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
'''),
        ('''    if(source==48) {        /* kebab 0054: GPUMAP */
''', '''    if(source==49) {        /* kebab 0055: GPUFENCE */
        if(argument)return 22;
        auto *data=(kebab_gpu_fence_observation *)IOMalloc(sizeof(kebab_gpu_fence_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_fence_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=49;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==48) {        /* kebab 0054: GPUMAP */
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name in NEW_FILES:
        if (tree / name).exists():
            raise SystemExit(f'{name}: already exists')
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0055' in text or 'kebab_gpu_fence.h' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in NEW_FILES.items():
        (tree / name).write_text(text)
        print('created', tree / name)
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
