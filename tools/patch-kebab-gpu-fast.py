#!/usr/bin/env python3
"""The cheap CP gate: stage 2, between steps 2 and 3 (kebab 0056).

On the phone (run 80) one pass of the full CP gate cost 92 us, and every GPU access in GPUFENCE
paid it: a submission took 90 us, a delivery's service 109 us, and throughput stopped at 11,213
fences/s. GPUFAST (console command 114, once per boot, after GPUFENCE):

  - profile: 64 rounds that each time every part of the full gate alone, read-only, on the console
    thread with nothing else running (the CP check, the VM owner, its namespace, the GMU's boot
    gate, its resources after firmware, its interrupt, the clock gates, the SMMU's live check, the
    CP context, the backing's pins, the GPU's power, the thread check, and the cheap gate);
  - run: GPUFENCE's 10,000 fences again from where GPUFENCE ended (ring word 871, fence 10,009;
    69 wraps, ending at word 215, fence 20,009), with the cheap gate on every access and the full
    one first, after at most 1,024 cheap passes or 10 ms, at every status sample and at the end.

The cheap gate (kebab_rpmh_gpu_cp_fast_check_locked() and kebab_a650_gpu_cp_fast_ready_locked())
keeps the thread context, the GPU owner's lock, every owner's token and book (in memory) and reads
what can change underneath: the clock controller's CX and config before any GPU register, the
GPU's power, and the SMMU's fault status (global and the five context banks). The rest changes
only through the owners the held lock keeps out.

GPUFENCE's engine (KebabNativeA650Fence.h) takes its start and gate mode as parameters; GPUFENCE
itself is unchanged. GPU stores: GPUFENCE's, nothing else. After a failure past the first store the
thread is stopped, the interrupt closed and the CP quarantined, as GPUFENCE does.

The record is capture source 50 (KGF1 for the run, then KGS1 for the profile, 3,456 B; the capture
protocol's last source becomes 50).

usage: patch-kebab-gpu-fast.py XNU_TREE
"""
import hashlib
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_fast.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0056: GPUFAST's record (console GPUFAST, capture source 50). The cheap CP gate.
 *
 * On the phone (run 80) one pass of the full CP gate cost 92 us and bounded everything: a submission
 * 90 us, a delivery's service 109 us, 11,213 fences/s. GPUFAST, once per boot after GPUFENCE:
 *
 *   - profile: 64 rounds that each time every part of the full gate alone (and the cheap gate),
 *     on the console thread, nothing else running;
 *   - run: GPUFENCE's 10,000 fences again, from where GPUFENCE ended (ring word 871, fence
 *     10,009), with the cheap gate on every access and the full one first, after at most 1,024
 *     cheap passes or 10 ms, at every status sample and at the end.
 *
 * The cheap gate keeps the thread context, the lock, every owner's token and book (in memory) and
 * reads what can change underneath: the GPU's power (the clock controller's CX and config first,
 * then the GPU's own power status) and the SMMU's fault status (global and the five context banks).
 * What it leaves to the full gate (the GMU, its resources and interrupt, the bus, the clock
 * branches, the SMMU's programming, the backing's pins) changes only through the owners that the
 * held lock keeps out.
 *
 * Stats are GPUFENCE's histograms (kebab_gpu_fence.h): bucket b counts [64 << b, 128 << b) ns.
 */
#ifndef KEBAB_GPU_FAST_H
#define KEBAB_GPU_FAST_H
#include <stdint.h>
#include <kern/kebab_gpu_fence.h>

#define KEBAB_GPU_FAST_MAGIC        0x3153474bu   /* "KGS1" */
#define KEBAB_GPU_FAST_SCHEMA       1u
#define KEBAB_GPU_FAST_ROUNDS       64u           /* profile rounds */
#define KEBAB_GPU_FAST_DEEP_EVERY   1024u         /* cheap passes at most between two full ones */
#define KEBAB_GPU_FAST_DEEP_US      10000u        /* and at most this long */

/* stats[]: 0-13 time each part of the full gate alone in the profile; 14-15 time the run's passes */
enum {
	KGS_PART_FULL = 0,          /* kebab_rpmh_gpu_cp_check_locked(): the CP check, all of 1-11 */
	KGS_PART_VM_TOKEN = 1,      /* the VM owner's token: 2 and 3 */
	KGS_PART_VM_READY = 2,      /* the namespace and the first attach, in memory */
	KGS_PART_VM_PARENT = 3,     /* the GMU and its parents: 4, 5, 6 */
	KGS_PART_BOOT_GATE = 4,     /* the GMU boot owner, the cold owner, the first attach */
	KGS_PART_RESOURCES = 5,     /* the resources after firmware: 4 again, the bus, 3 clock branches */
	KGS_PART_GMU_IRQ = 6,       /* the GMU's interrupt owner */
	KGS_PART_CLOCKS = 7,        /* KebabGmuBootClockGates(): 12 clock and power registers */
	KGS_PART_SMMU = 8,          /* the SMMU's live check: fault status and programming, 23 registers */
	KGS_PART_CONTEXT = 9,       /* the CP context: the VM (memory) and 10 */
	KGS_PART_BACKING = 10,      /* the backing's pins: every page of its 7 pools */
	KGS_PART_POWER = 11,        /* the GPU's power: 3 GPU and 2 clock-controller registers */
	KGS_PART_WORKER = 12,       /* thread context (KCPNativeGate()'s first check) */
	KGS_PART_FAST = 13,         /* the cheap gate */
	KGS_PARTS = 14,
	KGS_STAT_RUN_FAST = 14,     /* the run's cheap passes */
	KGS_STAT_RUN_DEEP = 15,     /* the run's full passes, KGFGate()'s only */
	KGS_STATS = 16
};
/* profile.phase */
enum { KGS_EMPTY = 0, KGS_PROFILED = 1, KGS_RAN = 2, KGS_DONE = 3 };
/* run.reason, beyond GPUFENCE's: a part of the gate refused in the profile (nothing touched) */
enum { KGFR_PROFILE = 14 };

struct kebab_gpu_fast_profile {
	uint32_t magic, schema, bytes, phase;
	uint32_t rounds, parts, deep_every, deep_us;
	uint32_t fast_passes, deep_passes;      /* KGFGate()'s, in the run */
	uint32_t longest_fast;                  /* the most cheap passes in a row */
	uint32_t failed_part;                   /* KGS_PARTS when none */
	int32_t failed_error;
	uint32_t reserved[3];
	struct kebab_gpu_fence_stats stats[KGS_STATS];
};

struct kebab_gpu_fast_observation {
	struct kebab_gpu_fence_observation run;     /* GPUFENCE's record, schema 1, for the second run */
	struct kebab_gpu_fast_profile profile;
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_fast_profile) == 64 + 16 * 128, "CAP50 profile");
static_assert(sizeof(struct kebab_gpu_fast_observation) == 1344 + 2112, "CAP50 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_fast_prepare(void);
int kebab_a650_gpu_fast_snapshot(struct kebab_gpu_fast_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_FAST_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Fast.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_FAST_H
#define KEBAB_NATIVE_A650_FAST_H
/*
 * kebab 0056: the cheap CP gate and GPUFAST (kebab_gpu_fast.h). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Fence.h: GPUFAST times each part of the full
 * gate, then runs GPUFENCE's engine again from where GPUFENCE ended, with KGFGate() in its cheap
 * mode. GPU stores: GPUFENCE's (RBBM_INT_0_MASK, RBBM_INT_CLEAR_CMD, CP_RB_WPTR), nothing else.
 */
#include <kern/kebab_gpu_fast.h>

static_assert((KGF_END + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING == 215 &&
    (KGF_END + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) / KEBAB_GPU_FENCE_RING == 69 &&
    KGF_LAST_SEQUENCE + KEBAB_GPU_FENCE_TOTAL == 20009, "the ring as GPUFENCE leaves it");
static_assert(KGF_DEEP_EVERY == KEBAB_GPU_FAST_DEEP_EVERY && KGF_DEEP_US == KEBAB_GPU_FAST_DEEP_US, "one cadence");

extern "C" int kebab_rpmh_gpu_cp_part_locked(const KebabA650CpOwnerToken *, unsigned);
extern "C" int kebab_rpmh_gpu_cp_fast(KebabA650CpOwnerToken *, uint32_t *);

#ifndef KGF_HOST
/* The cheap gate's GPU half, after kebab_rpmh_gpu_cp_fast_check_locked() has checked the owners'
 * tokens and books: the native owners in memory; the clock controller's CX and config before any
 * GPU register; the GPU's power; the SMMU's fault status, global and the five context banks. */
extern "C" int kebab_a650_gpu_cp_fast_ready_locked(const KebabA650GpuOobOwnerToken *oob, uint32_t phase);
extern "C" int
kebab_a650_gpu_cp_fast_ready_locked(const KebabA650GpuOobOwnerToken *oob, uint32_t phase)
{
    if (oob != &kho_native.owner || __atomic_load_n(&kho_native_once, __ATOMIC_ACQUIRE) != 2 ||
        kho_native_result || !kho_native.base || !kho_native.observation ||
        !kho_native.observation->receipt.held || !oob->pinned || oob->quarantined || !kvg_native.bo.held ||
        kvg_native.bo.generation != kvg_engine.backing.generation || !kvg_native.base || !kvg_native.clock[3] ||
        kebab_a650_gpu_oob_vm_ready_locked(&kvg_native.owner)) {
        return 95;
    }
    const uintptr_t clock = kvg_native.clock[3];
    const uint32_t cfg = *(volatile const uint32_t *)(clock + 0x1010);
    const uint32_t cx = *(volatile const uint32_t *)(clock + 0x106c);
    if (!(cfg & 0x10000u) || !(cx & 0x80000000u)) {
        return 11;
    }
    int error = kebab_a650_gpu_cp_power_ready_locked(oob, phase);
    if (error) {
        return error;
    }
    uint32_t v = 0;
    if ((error = KVGNativeRead32(&kvg_native, 0x48, &v))) {
        return error;
    }
    if (v) {
        return 5;
    }
    for (unsigned n = 0; n < 5; ++n) {
        if ((error = KVGNativeRead32(&kvg_native, 0x8058 + 4096 * n, &v))) {
            return error;
        }
        if (KFContextFaultBits(v)) {
            return 5;
        }
    }
    return 0;
}
#endif

static kebab_gpu_fast_observation *kgs_observation;
static uint32_t kgs_once;
static int kgs_result = EAGAIN;

static int
KGSPart(unsigned part)
{
    switch (part) {
    case KGS_PART_BACKING:
        return kebab_a650_gpu_backing_check(&kvg_native.bo);
    case KGS_PART_WORKER:
        return KFNativeWorker(NULL);
    case KGS_PART_FAST:
        return KCPFastGate();
    default:
        return kebab_rpmh_gpu_cp_part_locked(&kcp_native.owner, part);
    }
}

/* Each part of the full gate alone, KEBAB_GPU_FAST_ROUNDS times, under kgf_lock; nothing else runs.
 * Read-only: the same calls the full gate makes. */
static int
KGSProfile(kebab_gpu_fast_observation *o)
{
    auto *p = &o->profile;
    int error = 0;
    IOLockLock(kgf_lock);
    for (unsigned round = 0; round < KEBAB_GPU_FAST_ROUNDS && !error; ++round) {
        for (unsigned part = 0; part < KGS_PARTS && !error; ++part) {
            const uint64_t begin = mach_absolute_time();
            error = KGSPart(part);
            KGFStat(&p->stats[part], KGFNs(begin, mach_absolute_time()));
            if (error) {
                p->failed_part = part;
                p->failed_error = error;
            }
        }
        if (!error) {
            ++p->rounds;
        }
    }
    IOLockUnlock(kgf_lock);
    if (error) {
        return KGFFail(&o->run, KGFR_PROFILE, error);
    }
    p->phase = KGS_PROFILED;
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_fast()), on the console thread */
extern "C" int kebab_a650_gpu_fast_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_fast_locked(uint32_t *touched)
{
    auto *o = kgs_observation;
    if (!touched || *touched || !o) {
        return ENOTSUP;
    }
    auto *r = &o->run;
    auto *p = &o->profile;
    if (__atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 1 || !kgf_lock ||
        __atomic_load_n(&kgf_once, __ATOMIC_ACQUIRE) != 2 || kgf_result || !kgf_observation ||
        kgf_observation->phase != KGF_DONE || kgf_thread_running ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGFFail(r, KGFR_STATE, ENOTSUP);
    }
    int error = KGSProfile(o);
    if (error) {
        return error;
    }
    kgf_start = KGF_END;
    kgf_first = KGF_LAST_SEQUENCE + 1;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = &p->stats[KGS_STAT_RUN_FAST];
    kgf_deep_stat = &p->stats[KGS_STAT_RUN_DEEP];
    error = KGFLocked(r, touched);
    kgf_fast = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    p->fast_passes = kgf_fast_passes;
    p->deep_passes = kgf_deep_passes;
    p->longest_fast = kgf_fast_longest;
    if (error) {
        return error;
    }
    p->phase = KGS_RAN;
    /* The cadence held: a full pass first and after at most KGF_DEEP_EVERY cheap ones */
    const uint32_t passes = r->stats[KGF_STAT_GATE].count;
    if (p->fast_passes + p->deep_passes != passes || !p->fast_passes || p->longest_fast > KGF_DEEP_EVERY ||
        p->deep_passes < (passes + KGF_DEEP_EVERY) / (KGF_DEEP_EVERY + 1) ||
        p->stats[KGS_STAT_RUN_FAST].count != p->fast_passes ||
        p->stats[KGS_STAT_RUN_DEEP].count != p->deep_passes) {
        r->phase = KGF_RESTORED;
        return KGFFail(r, KGFR_FINAL, EIO);
    }
    p->phase = KGS_DONE;
    return 0;
}

extern "C" int
kebab_a650_gpu_fast_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgs_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgs_result : EBUSY;
    }
    auto *o = (kebab_gpu_fast_observation *)IOMalloc(sizeof(kebab_gpu_fast_observation));
    if (!o) {
        error = ENOMEM;
    } else {
        KGFRecordInit(&o->run, KGF_LAST_SEQUENCE + 1);
        auto *p = &o->profile;
        memset(p, 0, sizeof(*p));
        p->magic = KEBAB_GPU_FAST_MAGIC;
        p->schema = KEBAB_GPU_FAST_SCHEMA;
        p->bytes = sizeof(*p);
        p->parts = KGS_PARTS;
        p->deep_every = KEBAB_GPU_FAST_DEEP_EVERY;
        p->deep_us = KEBAB_GPU_FAST_DEEP_US;
        p->failed_part = KGS_PARTS;
        kgs_observation = o;
        uint32_t touched = 0;
        error = kebab_rpmh_gpu_cp_fast(&kcp_native.owner, &touched);
        o->run.quarantined = error && touched;
        o->run.result = (uint32_t)error;
    }
    kgs_result = error;
    __atomic_store_n(&kgs_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_fast_snapshot(kebab_gpu_fast_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgs_observation) {
        return kgs_result;
    }
    memcpy(out, kgs_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_FAST_H */
''',
}

# Whole files replaced: (sha256 of the file as 0055 left it, the new text)
REPLACED_FILES = {
    'iokit/Kernel/arm/KebabNativeA650Fence.h': ('2d2e63d7c425a239443864dfc0f7e3295b6a6f9aa0c9d110a2a28fc1f35d4e00', r'''/* SPDX-License-Identifier: MIT */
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

/* kebab 0056: the run's plan. GPUFENCE runs from word 503, fence 10, with the full CP gate on every
 * access. GPUFAST (KebabNativeA650Fast.h) runs the same work from where GPUFENCE ended with the
 * cheap gate, and the full one first and after at most KGF_DEEP_EVERY cheap passes or KGF_DEEP_US.
 * All of it under kgf_lock, as the gate is. */
enum { KGF_DEEP_EVERY = 1024, KGF_DEEP_US = 10000 };
static uint32_t kgf_start = KGF_START, kgf_first = KGF_FIRST_SEQUENCE;
static uint32_t kgf_fast, kgf_fast_since_deep, kgf_fast_passes, kgf_deep_passes, kgf_fast_longest;
static uint64_t kgf_deep_abs;
static kebab_gpu_fence_stats *kgf_fast_stat, *kgf_deep_stat;   /* GPUFAST's, or none */
static uint32_t
KGFLast(void)
{
    return kgf_first + KEBAB_GPU_FENCE_TOTAL - 1;
}
static uint32_t
KGFEnd(void)
{
    return (kgf_start + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING;
}
static uint32_t
KGFWraps(void)
{
    return (kgf_start + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) / KEBAB_GPU_FENCE_RING;
}
extern "C" int kebab_rpmh_gpu_cp_fast_check_locked(const KebabA650CpOwnerToken *);
/* The cheap gate: thread context, then the CP owner's fast check (the lock, the tokens and books in
 * memory; the GPU's power and clocks read again) */
static int
KCPFastGate(void)
{
    return KFNativeWorker(NULL) ? 95 : kebab_rpmh_gpu_cp_fast_check_locked(&kcp_native.owner);
}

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

/* One pass of the CP gate, timed; under kgf_lock. In a fast run the cheap gate, with the full one
 * first and then after KGF_DEEP_EVERY cheap passes or KGF_DEEP_US, whichever comes first. */
static int
KGFGate(kebab_gpu_fence_observation *r)
{
    const uint64_t begin = mach_absolute_time();
    const bool cheap = kgf_fast && kgf_deep_passes && kgf_fast_since_deep < KGF_DEEP_EVERY &&
        KGFNs(kgf_deep_abs, begin) < (uint64_t)KGF_DEEP_US * NSEC_PER_USEC;
    const int error = cheap ? KCPFastGate() : KCPNativeGate(&kcp_native);
    const uint64_t ns = KGFNs(begin, mach_absolute_time());
    KGFStat(&r->stats[KGF_STAT_GATE], ns);
    if (cheap) {
        ++kgf_fast_passes;
        if (++kgf_fast_since_deep > kgf_fast_longest) {
            kgf_fast_longest = kgf_fast_since_deep;
        }
    } else {
        kgf_fast_since_deep = 0;
        kgf_deep_abs = begin;
        ++kgf_deep_passes;
    }
    if (kgf_fast_stat && kgf_deep_stat) {
        KGFStat(cheap ? kgf_fast_stat : kgf_deep_stat, ns);
    }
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
    kgf_submitted = kgf_retired = kgf_first - 1;
    kgf_wptr = kgf_start;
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
    uint32_t sequence = kgf_first;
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
    error = KGFWait(r, KGFLast(), &woke);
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

/* The run, under the GPU owner's lock, from kgf_start and kgf_first (GPUFENCE, GPUFAST) */
static int
KGFLocked(kebab_gpu_fence_observation *r, uint32_t *touched)
{
    kgf_mask_set = kgf_wrap_kept = 0;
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
    /* The CP as the last step left it: idle at kgf_start, fence kgf_first - 1; mask 0, the SPI
     * disabled and quiet */
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != kgf_start || i.rptr != kgf_start || i.shadow != kgf_start ||
        i.fence != kgf_first - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled ||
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
    if (f.wptr != KGFEnd() || f.rptr != KGFEnd() || f.shadow != KGFEnd() || f.fence != KGFLast() ||
        r->submitted != KGFLast() || r->retired != KGFLast() || r->end_wptr != KGFEnd() ||
        r->wraps != KGFWraps() || !r->deliveries || r->deliveries > r->gic_delivered || r->stray ||
        r->thread_error || !r->thread_stopped || r->stats[KGF_STAT_CLIENT].count != KEBAB_GPU_FENCE_LATENCY ||
        r->stats[KGF_STAT_SUBMIT].count != KEBAB_GPU_FENCE_TOTAL) {
        return KGFFail(r, KGFR_FINAL, EIO);
    }
    r->phase = KGF_DONE;
    return KCPNativeGate(&kcp_native);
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
    kgf_start = KGF_START;
    kgf_first = KGF_FIRST_SEQUENCE;
    kgf_fast = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    return KGFLocked(r, touched);
}

static void
KGFRecordInit(kebab_gpu_fence_observation *r, uint32_t first)
{
    memset(r, 0, sizeof(*r));
    r->magic = KEBAB_GPU_FENCE_MAGIC;
    r->schema = KEBAB_GPU_FENCE_SCHEMA;
    r->bytes = sizeof(*r);
    r->latency_count = KEBAB_GPU_FENCE_LATENCY;
    r->total = KEBAB_GPU_FENCE_TOTAL;
    r->inflight_limit = KEBAB_GPU_FENCE_INFLIGHT;
    r->words = KEBAB_GPU_FENCE_WORDS;
    r->first_sequence = first;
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
        KGFRecordInit(r, KGF_FIRST_SEQUENCE);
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
'''),
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>49)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>50)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_fence.h \\\n', '\tkebab_gpu_fence.h \\\n\tkebab_gpu_fast.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Fence.h"        /* kebab 0055 */\n',
         '#include "KebabNativeA650Fence.h"        /* kebab 0055 */\n'
         '#include "KebabNativeA650Fast.h"         /* kebab 0056 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('#include <kern/KebabA650CpBinding.h>\n#else\n#include "KebabA650CpOwner.h"\n#include "KebabA650CpBinding.h"\n#endif\n',
         '#include <kern/KebabA650CpBinding.h>\n#include <kern/kebab_gpu_fast.h>             /* kebab 0056 */\n#else\n'
         '#include "KebabA650CpOwner.h"\n#include "KebabA650CpBinding.h"\n#include "kebab_gpu_fast.h"                 /* kebab 0056 */\n#endif\n'),
        (r'''/* kebab 0055: GPUFENCE, on the CP GPUMAP left: the same lock (held for the whole run; the driver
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
''', r'''/* kebab 0055: GPUFENCE, on the CP GPUMAP left: the same lock (held for the whole run; the driver
 * thread works under it too), the same CP checks and the same quarantine after a failure that
 * touched the GPU. kebab 0056: GPUFAST, after GPUFENCE, the same way (kebab_rpmh_gpu_cp_run()). */
extern int kebab_a650_gpu_fence_locked(uint32_t *);
extern int kebab_a650_gpu_fast_locked(uint32_t *);
static int kebab_rpmh_gpu_cp_run(KebabA650CpOwnerToken *token, uint32_t *touched, int (*locked)(uint32_t *));
int kebab_rpmh_gpu_cp_fence(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_fence(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_fence_locked);
}
int kebab_rpmh_gpu_cp_fast(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_fast(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_fast_locked);
}

/* kebab 0056: the cheap CP gate (GPUFAST, kebab_gpu_fast.h). The full check above proves the owner
 * chain, the GMU and its resources, the bus, the clocks, the SMMU's programming and the backing's
 * pins: 92 us a pass on the phone (run 80). While kebab_rpmh_global_lock is held none of that
 * changes except through these owners. Per access this keeps the lock and every owner's token and
 * book (in memory) and reads what can change underneath: the GPU's power and the SMMU's fault
 * status (kebab_a650_gpu_cp_fast_ready_locked()). Its caller runs the full check first, after at
 * most 1,024 cheap passes or 10 ms, and at the end. */
extern int kebab_a650_gpu_cp_fast_ready_locked(const KebabA650GpuOobOwnerToken *, uint32_t);
int kebab_rpmh_gpu_cp_fast_check_locked(const KebabA650CpOwnerToken *t);
int
kebab_rpmh_gpu_cp_fast_check_locked(const KebabA650CpOwnerToken *t)
{
    if (!kebab_gpu_cp_source_bound() || !__atomic_load_n(&kebab_rpmh_global_lock.busy, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kebab_rpmh_global_lock.dead, __ATOMIC_ACQUIRE) || !t || t != kebab_gpu_cp_identity ||
        !t->pinned || t->quarantined || !t->generation || t->generation != kebab_gpu_cp_generation ||
        t->oob != kebab_gpu_oob_identity || kebab_gmu_root_children < 5 || kebab_gpu_cp_book.quarantined ||
        !kebab_gpu_cp_record) {
        return 95;
    }
    const KebabA650GpuOobOwnerToken *o = t->oob;
    if (!kebab_gpu_oob_source_bound() || !o || !o->pinned || o->quarantined || !o->generation ||
        o->generation != kebab_gpu_oob_generation || !o->vm || o->vm != kebab_gpu_vm_identity ||
        !o->vm->published || kebab_gpu_oob_book.quarantined) {
        return 95;
    }
    const KebabA650GpuVmOwnerToken *v = o->vm;
    if (!v->held || !v->generation || v->generation != kebab_gpu_vm_generation || kebab_launch_ledger.quarantined ||
        kebab_gmu_boot_ledger.quarantined || kebab_gmu_boot_ledger.phase != KGB_HFI_QUEUES_READY ||
        kebab_gmu_hfi_session.quarantined) {
        return 95;
    }
    return kebab_a650_gpu_cp_fast_ready_locked(o, kebab_gpu_cp_record->phase);
}

/* kebab 0056: GPUFAST's profile, one part of the full check alone (kebab_gpu_fast.h): the same
 * calls kebab_rpmh_gpu_cp_check_locked() makes, under the same lock. The backing, the thread check
 * and the cheap gate are timed on the native side. */
int kebab_rpmh_gpu_cp_part_locked(const KebabA650CpOwnerToken *t, unsigned part);
int
kebab_rpmh_gpu_cp_part_locked(const KebabA650CpOwnerToken *t, unsigned part)
{
    if (!__atomic_load_n(&kebab_rpmh_global_lock.busy, __ATOMIC_ACQUIRE) || !t || t != kebab_gpu_cp_identity ||
        !t->oob || t->oob != kebab_gpu_oob_identity || !t->oob->vm || t->oob->vm != kebab_gpu_vm_identity ||
        !kebab_gpu_cp_record) {
        return 95;
    }
    const KebabA650GpuVmOwnerToken *v = t->oob->vm;
    switch (part) {
    case KGS_PART_FULL:
        return kebab_rpmh_gpu_cp_check_locked(t);
    case KGS_PART_VM_TOKEN:
        return kebab_gpu_vm_token_locked(v);
    case KGS_PART_VM_READY:
        return kebab_a650_gpu_vm_ready_locked(v);
    case KGS_PART_VM_PARENT:
        return kebab_gpu_vm_parent_locked(v->cold, v->epoch);
    case KGS_PART_BOOT_GATE:
        return kebab_gpu_gmu_boot_gate_locked(v->cold, v->epoch);
    case KGS_PART_RESOURCES:
        return kebab_gpu_launch_resources_verify_after_fw_locked(kebab_gmu_firmware_resources, v->cold, v->epoch,
            KLR_NEED_RSC);
    case KGS_PART_GMU_IRQ:
        return kebab_gpu_gmu_irq_verify_locked(kebab_gmu_firmware_irq, v->cold, v->epoch);
    case KGS_PART_CLOCKS:
        return KebabGmuBootClockGates(&kebab_gpu_vm_clocks, 1);
    case KGS_PART_SMMU:
        return kebab_a650_gpu_oob_vm_live_check_locked(v);
    case KGS_PART_CONTEXT:
        return kebab_a650_gpu_cp_context_ready_locked(t->oob);
    case KGS_PART_POWER:
        return kebab_a650_gpu_cp_power_ready_locked(t->oob, kebab_gpu_cp_record->phase);
    default:
        return 22;
    }
}

static int
kebab_rpmh_gpu_cp_run(KebabA650CpOwnerToken *token, uint32_t *touched, int (*locked)(uint32_t *))
{
    if (!touched || *touched || !locked || !KARSourceBound() || kebab_a650_zap_render_gate()) {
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
        error = locked(touched);
    }
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_FENCE 113u         /* kebab 0055 */\n'
         'extern void kebab_a650_gpu_fence_hold_prepare(void);\n',
         '#define UD_GPU_FENCE 113u         /* kebab 0055 */\n'
         'extern void kebab_a650_gpu_fence_hold_prepare(void);\n'
         '#define UD_GPU_FAST 114u          /* kebab 0056 */\n'
         'extern void kebab_a650_gpu_fast_hold_prepare(void);\n'),
        ('    if(received==9 && !memcmp(buf,"GPUFENCE\\n",9))return UD_GPU_FENCE;        /* kebab 0055 */\n',
         '    if(received==9 && !memcmp(buf,"GPUFENCE\\n",9))return UD_GPU_FENCE;        /* kebab 0055 */\n'
         '    if(received==8 && !memcmp(buf,"GPUFAST\\n",8))return UD_GPU_FAST;          /* kebab 0056 */\n'),
        ('\t} else if (command == UD_GPU_FENCE) {        /* kebab 0055 */\n'
         '\t\tkebab_a650_gpu_fence_hold_prepare();\n',
         '\t} else if (command == UD_GPU_FENCE) {        /* kebab 0055 */\n'
         '\t\tkebab_a650_gpu_fence_hold_prepare();\n'
         '\t} else if (command == UD_GPU_FAST) {         /* kebab 0056 */\n'
         '\t\tkebab_a650_gpu_fast_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''    } else {
        printf("KEBAB GPUFENCE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
''', r'''    } else {
        printf("KEBAB GPUFENCE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
/* kebab 0056: GPUFAST. The profile's averages, the run's times, then the end line, the last one. */
#include <kern/kebab_gpu_fast.h>
extern "C" void
kebab_a650_gpu_fast_hold_prepare(void)
{
    const int result = kebab_a650_gpu_fast_prepare();
    auto *o = (kebab_gpu_fast_observation *)IOMalloc(sizeof(kebab_gpu_fast_observation));
    if (o && !kebab_a650_gpu_fast_snapshot(o)) {
        const auto *r = &o->run;
        const auto *p = &o->profile;
        unsigned long long a[KGS_STATS], v[KGF_STATS][3];
        for (unsigned i = 0; i < KGS_STATS; ++i) {
            a[i] = p->stats[i].count ? p->stats[i].sum_ns / p->stats[i].count : 0;
        }
        for (unsigned i = 0; i < KGF_STATS; ++i) {
            const auto &s = r->stats[i];
            v[i][0] = s.min_ns;
            v[i][1] = s.count ? s.sum_ns / s.count : 0;
            v[i][2] = s.max_ns;
        }
        printf("KEBAB GPUFAST: profile ns avg; full=%llu vm_token=%llu vm_ready=%llu vm_parent=%llu "
            "boot_gate=%llu resources=%llu gmu_irq=%llu clocks=%llu smmu=%llu context=%llu backing=%llu "
            "power=%llu worker=%llu fast=%llu rounds=%u failed_part=%u,%d\n", a[0], a[1], a[2], a[3], a[4],
            a[5], a[6], a[7], a[8], a[9], a[10], a[11], a[12], a[13], p->rounds, p->failed_part, p->failed_error);
        printf("KEBAB GPUFAST: ns min,avg,max; irq=%llu,%llu,%llu wake=%llu,%llu,%llu client=%llu,%llu,%llu "
            "service=%llu,%llu,%llu submit=%llu,%llu,%llu gate=%llu,%llu,%llu; cheap=%llu full=%llu\n",
            v[0][0], v[0][1], v[0][2], v[1][0], v[1][1], v[1][2], v[2][0], v[2][1], v[2][2],
            v[3][0], v[3][1], v[3][2], v[4][0], v[4][1], v[4][2], v[5][0], v[5][1], v[5][2],
            a[KGS_STAT_RUN_FAST], a[KGS_STAT_RUN_DEEP]);
        printf("KEBAB GPUFAST: end; result=%d; phase=%u,%u reason=%u fences=%u,%u deliveries=%u,%llu "
            "empty=%u readback=%u wraps=%u inflight=%u full_waits=%u latency_us=%llu throughput_us=%llu "
            "passes=%u,%u longest=%u thread=%u,%u,%u restored=%u,%u elapsed_us=%llu\n", result, r->phase,
            p->phase, r->reason, r->retired, r->submitted, r->deliveries, r->gic_delivered, r->empty,
            r->readback, r->wraps, r->max_inflight, r->full_waits, r->latency_us, r->throughput_us,
            p->fast_passes, p->deep_passes, p->longest_fast, r->thread_started, r->thread_stopped,
            r->thread_error, r->mask_restored, r->spi_disabled, r->elapsed_us);
    } else {
        printf("KEBAB GPUFAST: end; result=%d;\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
'''),
        ('''    if(source==49) {        /* kebab 0055: GPUFENCE */
''', '''    if(source==50) {        /* kebab 0056: GPUFAST */
        if(argument)return 22;
        auto *data=(kebab_gpu_fast_observation *)IOMalloc(sizeof(kebab_gpu_fast_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_fast_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=50;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==49) {        /* kebab 0055: GPUFENCE */
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name in NEW_FILES:
        if (tree / name).exists():
            raise SystemExit(f'{name}: already exists')
    for name, (sha, _) in REPLACED_FILES.items():
        if hashlib.sha256((tree / name).read_bytes()).hexdigest() != sha:
            raise SystemExit(f'{name}: not as 0055 left it')
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0056' in text or 'kebab_gpu_fast.h' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in NEW_FILES.items():
        (tree / name).write_text(text)
        print('created', tree / name)
    for name, (_, text) in REPLACED_FILES.items():
        (tree / name).write_text(text)
        print('replaced', tree / name)
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
