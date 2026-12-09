#!/usr/bin/env python3
"""Faults and hangs: stage 2 step 4 (kebab 0058).

GPUFAULT (console command 116) or GPUHANG (117), one of them once per boot, after GPUFAST, on the CP
GPUFAST left (ring word 215, fence 20,009). Both run GPUFENCE's engine (the driver thread, GPUIRQ's
interrupt, sleeping waits) with GPUFAST's cheap gate, the watchdog at 500 ms:

  - 8 fences, each retired before the next;
  - one batch, a single WPTR store: a call into a command buffer in the kernel's region 4
    (0x90010000), its fence, and 3 fences queued behind it. GPUFAULT's command buffer copies a word
    from 0x20000000, which the kernel's table does not map; GPUHANG's waits (CP_WAIT_REG_MEM, a
    memory poll) for a word that never takes the awaited value;
  - the driver thread's watchdog (no retirement for 500 ms with work in flight), or its gate at a
    delivery, gives the verdict: bank 1's fault registers are read when the cheap gate refuses for
    an SMMU fault; a fault there is EFAULT, none a hang (ETIMEDOUT). The driver thread stops, every
    wait in flight fails with the verdict, and a later submission is refused before the GPU;
  - the interrupt is closed (the SPI disabled, then the mask 0 if the gate still allows it) and what
    is readable is recorded;
  - GPUHANG only: the CPU then writes the awaited value and the CP must run the rest and go idle.

Either ends the GPU for that boot: the CP is quarantined whatever the result. Bank 1's fault is never
acknowledged. The engine (KebabNativeA650Fence.h) gains the classified stop, settable watchdog and
wait limits and submissions of any words; GPUFENCE and GPUFAST keep their limits (100 ms, 250 ms).

The record is capture source 52 (KGF1 and KGE1, 1,904 B; the capture protocol's last source becomes
52).

usage: patch-kebab-gpu-fault.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_fault.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0058: GPUFAULT's and GPUHANG's record (capture source 52). Stage 2 step 4: faults and hangs,
 * caught by the driver's own path, the GPUFENCE engine (driver thread, interrupt, sleeping waits)
 * with GPUFAST's cheap gate, on the CP GPUFAST left (ring word 215, fence 20,009):
 *
 *   - 8 fences, each retired before the next (the path works);
 *   - one batch, a single WPTR store: a call into a command buffer in the kernel's region 4
 *     (0x90010000, GPURENDER's target before), its fence, and 3 more fences queued behind it.
 *     GPUFAULT's command buffer copies a word from 0x20000000, which nothing maps in the kernel's
 *     table; GPUHANG's waits for a memory word that never takes the value it waits for. Each then
 *     writes one more word;
 *   - the driver thread's watchdog (no retirement for 500 ms with work in flight) or a refusing
 *     gate gives the verdict: the cheap gate refusing for an SMMU fault (5) means bank 1's fault
 *     registers are read; a fault there is EFAULT, none a hang (ETIMEDOUT). The driver thread then
 *     stops, every wait in flight fails with the verdict, and a later submission is refused before
 *     it reaches the GPU;
 *   - the interrupt is closed (the SPI disabled first, then the mask 0 if the gate still allows it)
 *     and what is readable is recorded: the fence page, bank 1's fault registers, and a CP sample if
 *     the gate allows one (after a fault it doesn't);
 *   - GPUHANG only: the CPU then writes the awaited value, and the CP must run the rest of the batch
 *     and go idle (the trailing fences land, though their waits already failed).
 *
 * Each ends the GPU for that boot: the CP is quarantined whatever the result. One of the two runs
 * per boot. Bank 1's fault is never acknowledged.
 */
#ifndef KEBAB_GPU_FAULT_H
#define KEBAB_GPU_FAULT_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>
#include <kern/kebab_gpu_fence.h>

#define KEBAB_GPU_FAULT_MAGIC        0x3145474bu   /* "KGE1" */
#define KEBAB_GPU_FAULT_SCHEMA       1u
#define KEBAB_GPU_FAULT_GOOD         8u            /* retired one at a time before the batch */
#define KEBAB_GPU_FAULT_TRAILING     3u            /* fences queued behind the bad one */
#define KEBAB_GPU_FAULT_WATCHDOG_MS  500u          /* no retirement for so long with work in flight */
#define KEBAB_GPU_FAULT_WAIT_MS      2000u         /* a waiter's own limit: longer than the watchdog */
#define KEBAB_GPU_FAULT_IB_IOVA      0x90010000u   /* region 4 */
#define KEBAB_GPU_FAULT_IB_DWORDS    16u
#define KEBAB_GPU_FAULT_UNMAPPED     0x20000000u   /* the kernel's table maps nothing below 1 GiB */
#define KEBAB_GPU_FAULT_LAND_OFFSET  0x800u        /* in region 4: GPUFAULT's copy lands here */
#define KEBAB_GPU_FAULT_AFTER_OFFSET 0x804u        /* written after the copy or the wait */
#define KEBAB_GPU_FAULT_WAIT_OFFSET  0x808u        /* GPUHANG waits for this word */
#define KEBAB_GPU_FAULT_PAGE_BYTES   4096u         /* region 4's first page: the IB and these words */
#define KEBAB_GPU_FAULT_SENTINEL     0x5a5a0e00u
#define KEBAB_GPU_FAULT_AFTER        0xa65a0afeu
#define KEBAB_GPU_FAULT_WAIT_REF     0xa65a11e5u   /* in memory only once the CPU releases the wait */
#define KEBAB_GPU_FAULT_BATCH_WORDS  (4u + (1u + KEBAB_GPU_FAULT_TRAILING) * KEBAB_GPU_FENCE_WORDS)

/* KGF1's reason (the engine's record): bank 1 recorded a fault. After GPUFAST's KGFR_PROFILE (14). */
enum { KGFR_FAULTED = 15 };

enum { KGE_KIND_FAULT = 1, KGE_KIND_HANG = 2 };
/* phase: how far it got */
enum {
	KGE_EMPTY = 0, KGE_CHECKED = 1,     /* the CP as GPUFAST left it */
	KGE_GOOD = 2,                       /* the 8 fences retired */
	KGE_SUBMITTED = 3,                  /* the batch on the ring */
	KGE_DETECTED = 4,                   /* the waits failed with the verdict */
	KGE_STOPPED = 5,                    /* the driver thread stopped, the interrupt closed, recorded */
	KGE_DRAINED = 6,                    /* GPUHANG: released, the CP idle */
	KGE_DONE = 7
};
/* reason: the check that stopped it */
enum {
	KGER_NONE = 0, KGER_STATE = 1, KGER_ACCESS = 2, KGER_GOOD = 3, KGER_SUBMIT = 4, KGER_VERDICT = 5,
	KGER_DETECT_TIME = 6, KGER_WAITS = 7, KGER_LATE = 8, KGER_STOP = 9, KGER_RECORD = 10, KGER_CLOSE = 11,
	KGER_RELEASE = 12, KGER_DRAIN = 13
};
/* detected_by: the path that gave the verdict */
enum { KGE_BY_NONE = 0, KGE_BY_WATCHDOG = 1, KGE_BY_SERVICE = 2 };

struct kebab_gpu_fault_regs {
	int32_t gate;                       /* the cheap gate's answer when classified */
	uint32_t gfsr, fsr, fsynr0, fsynr1; /* bank 1's, and the global status */
	uint32_t read_error, valid, reserved;
	uint64_t far, at_abs;               /* the faulting address; when it was read */
};

struct kebab_gpu_fault_detail {
	uint32_t magic, schema, bytes, kind, phase, reason, result, verdict;
	uint32_t detected_by, touched, quarantined, ended, good_retired, bad_sequence, batch_start, batch_end;
	uint32_t bad_wait, trailing_wait[KEBAB_GPU_FAULT_TRAILING], late_submit, late_gate_calls, sample_error,
	    mask_error;
	uint32_t fence_at_verdict, shadow_at_verdict, released, drain_polls, landing, after, wait_word, ib_dwords;
	uint32_t spi_disabled, gic_enabled, gic_pending, gic_active, thread_error, thread_stopped, retired,
	    submitted;
	uint64_t detect_us, drain_us, elapsed_us, reserved64;
	struct kebab_gpu_fault_regs fault;
	kebab_gpu_irq_sample sampled;       /* a CP sample after the verdict, if the gate allowed it */
	kebab_gpu_irq_sample drained;       /* GPUHANG: after the release */
	uint32_t ring[KEBAB_GPU_FAULT_BATCH_WORDS];
	uint32_t ib[KEBAB_GPU_FAULT_IB_DWORDS];
};

struct kebab_gpu_fault_observation {
	struct kebab_gpu_fence_observation run;     /* the engine's record (KGF1) */
	struct kebab_gpu_fault_detail detail;       /* KGE1 */
};

#ifdef __cplusplus
static_assert(KEBAB_GPU_FAULT_BATCH_WORDS == 32, "the batch");
static_assert(sizeof(struct kebab_gpu_fault_regs) == 48, "CAP52 regs");
static_assert(sizeof(struct kebab_gpu_fault_detail) == 560, "CAP52 detail");
static_assert(sizeof(struct kebab_gpu_fault_observation) == 1904, "CAP52 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_fault_prepare(uint32_t kind);
int kebab_a650_gpu_fault_snapshot(struct kebab_gpu_fault_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_FAULT_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Fault.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_FAULT_H
#define KEBAB_NATIVE_A650_FAULT_H
/*
 * kebab 0058: stage 2 step 4, faults and hangs (console GPUFAULT or GPUHANG, one of them once per
 * boot, after GPUFAST). Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Space.h. It
 * runs GPUFENCE's engine (KebabNativeA650Fence.h: the driver thread, GPUIRQ's interrupt, sleeping
 * waits) with GPUFAST's cheap gate, from where GPUFAST left the CP (ring word 215, fence 20,009),
 * with the watchdog at 500 ms and a waiter's own limit at 2 s.
 *
 * Memory stores: region 4's first page (GPURENDER's target before; its pixels are in GPURENDER's
 * record): a command buffer and three words. GPU stores: GPUFENCE's (the mask, the latch clear,
 * CP_RB_WPTR); after a fault the gate refuses them and only the SPI is disabled. No SMMU store:
 * bank 1's fault is never acknowledged. The CP is quarantined afterwards, whatever the result.
 */
#include <kern/kebab_gpu_fault.h>

enum {
    KGE_START = (KGF_END + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING,
    KGE_FIRST = KGF_LAST_SEQUENCE + KEBAB_GPU_FENCE_TOTAL + 1,
    KGE_BAD = KGE_FIRST + KEBAB_GPU_FAULT_GOOD,
    KGE_LAST = KGE_BAD + KEBAB_GPU_FAULT_TRAILING,
    KGE_DRAIN_US = 100000,
    KGE_IDLE_SAMPLES = 50,
};
static_assert(KGE_START == 215 && KGE_FIRST == 20010 && KGE_BAD == 20018 && KGE_LAST == 20021,
    "the ring as GPUFAST leaves it");
static_assert(KGE_START + KEBAB_GPU_FAULT_GOOD * KEBAB_GPU_FENCE_WORDS + KEBAB_GPU_FAULT_BATCH_WORDS <
    KEBAB_GPU_FENCE_RING, "no ring wrap");
static_assert(KEBAB_GPU_FAULT_WATCHDOG_MS < KEBAB_GPU_FAULT_WAIT_MS, "the driver decides before a waiter gives up");
static_assert(KEBAB_GPU_FAULT_WAIT_OFFSET < KEBAB_GPU_FAULT_PAGE_BYTES &&
    KEBAB_GPU_FAULT_IB_DWORDS * 4 <= KEBAB_GPU_FAULT_LAND_OFFSET, "region 4's first page");

extern "C" int kebab_rpmh_gpu_cp_fault(KebabA650CpOwnerToken *, uint32_t, uint32_t *, uint32_t *);

static kebab_gpu_fault_observation *kge_observation;
static uint32_t kge_once;
static int kge_result = EAGAIN;

static int
KGEFail(kebab_gpu_fault_detail *d, uint32_t reason, int error)
{
    if (!d->reason) {
        d->reason = reason;
    }
    return error;
}

static int
KGEExpected(const kebab_gpu_fault_detail *d)
{
    return d->kind == KGE_KIND_FAULT ? EFAULT : ETIMEDOUT;
}

static void
KGEFencePage(uint32_t *fence, uint32_t *shadow)
{
    KARAcquireNC();
    const auto *page = (const volatile uint32_t *)kvg_engine.backing.region[5].cpu;
    *shadow = page[0];
    *fence = page[1];
}

/* Region 4's first page: the sentinel everywhere, then the command buffer. GPUFAULT's copies a word
 * from an address nothing maps; GPUHANG's waits for the wait word to equal a value nothing writes.
 * Each then writes the after word. */
static void
KGEBuild(kebab_gpu_fault_detail *d)
{
    auto *page = (volatile uint32_t *)kvg_engine.backing.region[4].cpu;
    for (uint32_t w = 0; w < KEBAB_GPU_FAULT_PAGE_BYTES / 4; ++w) {
        page[w] = KEBAB_GPU_FAULT_SENTINEL;
    }
    uint32_t *ib = d->ib, n = 0;
    memset(ib, 0, sizeof(d->ib));
    if (d->kind == KGE_KIND_FAULT) {
        ib[n++] = KCPType7(0x73, 5);                    /* CP_MEM_TO_MEM */
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_FAULT_IB_IOVA + KEBAB_GPU_FAULT_LAND_OFFSET;
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_FAULT_UNMAPPED;
        ib[n++] = 0;
    } else {
        ib[n++] = KCPType7(0x3c, 6);                    /* CP_WAIT_REG_MEM */
        ib[n++] = 3u | (1u << 4);                       /* WRITE_EQ, POLL_MEMORY */
        ib[n++] = KEBAB_GPU_FAULT_IB_IOVA + KEBAB_GPU_FAULT_WAIT_OFFSET;
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_FAULT_WAIT_REF;
        ib[n++] = 0xffffffffu;                          /* mask */
        ib[n++] = 16;                                   /* delay loop cycles */
    }
    ib[n++] = KCPType7(0x3d, 3);                        /* CP_MEM_WRITE */
    ib[n++] = KEBAB_GPU_FAULT_IB_IOVA + KEBAB_GPU_FAULT_AFTER_OFFSET;
    ib[n++] = 0;
    ib[n++] = KEBAB_GPU_FAULT_AFTER;
    d->ib_dwords = n;
    for (uint32_t w = 0; w < n; ++w) {
        page[w] = ib[w];
    }
    KGFClean(kvg_engine.backing.region[4].cpu, KEBAB_GPU_FAULT_PAGE_BYTES);
}

static void
KGEWords(kebab_gpu_fault_detail *d)
{
    auto *page = (const volatile uint32_t *)kvg_engine.backing.region[4].cpu;
    KARAcquireNC();
    d->landing = page[KEBAB_GPU_FAULT_LAND_OFFSET / 4];
    d->after = page[KEBAB_GPU_FAULT_AFTER_OFFSET / 4];
    d->wait_word = page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4];
}

/* The path works: fences retired one at a time, the submitter asleep until each retires */
static int
KGEGood(kebab_gpu_fault_observation *o)
{
    auto *r = &o->run;
    auto *d = &o->detail;
    for (uint32_t n = 0; n < KEBAB_GPU_FAULT_GOOD; ++n) {
        uint64_t submitted = 0, woke = 0;
        int error = KGFSubmit(r, KGE_FIRST + n, &submitted);
        if (!error) {
            error = KGFWait(r, KGE_FIRST + n, &woke);
        }
        if (error) {
            return KGEFail(d, KGER_GOOD, error);
        }
        KGFStat(&r->stats[KGF_STAT_CLIENT], KGFNs(submitted, woke));
        ++d->good_retired;
    }
    d->phase = KGE_GOOD;
    return 0;
}

/* The batch, one WPTR store: the call into region 4, its fence, the trailing fences */
static int
KGEBad(kebab_gpu_fault_observation *o, uint32_t *ended, uint64_t *submitted)
{
    auto *d = &o->detail;
    uint32_t n = 0;
    d->ring[n++] = KCPType7(0x3f, 3);                   /* CP_INDIRECT_BUFFER */
    d->ring[n++] = KEBAB_GPU_FAULT_IB_IOVA;
    d->ring[n++] = 0;
    d->ring[n++] = d->ib_dwords;
    for (uint32_t k = 0; k <= KEBAB_GPU_FAULT_TRAILING; ++k, n += KEBAB_GPU_FENCE_WORDS) {
        KCPFenceWords(d->ring + n, KGE_BAD + k);
    }
    d->bad_sequence = KGE_BAD;
    d->batch_start = kgf_wptr;
    const int error = KGFSubmitWords(&o->run, d->ring, n, KGE_LAST, submitted);
    if (error) {
        return KGEFail(d, KGER_SUBMIT, error);
    }
    d->batch_end = kgf_wptr;
    *ended = d->ended = 1;              /* from here the GPU ends for this boot */
    d->phase = KGE_SUBMITTED;
    return 0;
}

/* The bad fence's waiter gets the driver's verdict, then each trailing one; a later submission is
 * refused before it reaches the GPU */
static int
KGEVerdict(kebab_gpu_fault_observation *o, uint64_t submitted)
{
    auto *r = &o->run;
    auto *d = &o->detail;
    uint64_t woke = 0;
    d->bad_wait = (uint32_t)KGFWait(r, KGE_BAD, &woke);
    d->detect_us = KGFNs(submitted, mach_absolute_time()) / 1000;
    for (uint32_t k = 0; k < KEBAB_GPU_FAULT_TRAILING; ++k) {
        d->trailing_wait[k] = (uint32_t)KGFWait(r, KGE_BAD + 1 + k, &woke);
    }
    const uint32_t gates = r->stats[KGF_STAT_GATE].count;
    uint64_t late = 0;
    d->late_submit = (uint32_t)KGFSubmit(r, KGE_LAST + 1, &late);
    d->late_gate_calls = r->stats[KGF_STAT_GATE].count - gates;
    d->verdict = __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    d->detected_by = __atomic_load_n(&kgf_verdict_by, __ATOMIC_ACQUIRE);
    KGEFencePage(&d->fence_at_verdict, &d->shadow_at_verdict);
    /* No fence follows the bad call, so no interrupt: the watchdog decides. A fault may also be seen
     * by the driver thread's gate at a delivery; a hang only by the watchdog. */
    const uint32_t expected = (uint32_t)KGEExpected(d);
    const bool by = d->detected_by == KGE_BY_WATCHDOG ||
        (d->kind == KGE_KIND_FAULT && d->detected_by == KGE_BY_SERVICE);
    if (d->bad_wait != expected || d->verdict != expected || !by ||
        r->reason != (d->kind == KGE_KIND_FAULT ? (uint32_t)KGFR_FAULTED : (uint32_t)KGFR_HANG)) {
        return KGEFail(d, KGER_VERDICT, d->bad_wait ? (int)d->bad_wait : EIO);
    }
    if (d->detect_us >= KEBAB_GPU_FAULT_WAIT_MS * 1000ull || (d->detected_by == KGE_BY_WATCHDOG &&
        d->detect_us < KEBAB_GPU_FAULT_WATCHDOG_MS * 1000ull)) {
        return KGEFail(d, KGER_DETECT_TIME, EIO);
    }
    for (uint32_t k = 0; k < KEBAB_GPU_FAULT_TRAILING; ++k) {
        if (d->trailing_wait[k] != expected) {
            return KGEFail(d, KGER_WAITS, EIO);
        }
    }
    if (d->late_submit != expected || d->late_gate_calls ||
        __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) != KGE_LAST) {
        return KGEFail(d, KGER_LATE, EIO);
    }
    d->phase = KGE_DETECTED;
    return 0;
}

/* What can still be read: bank 1's registers as classified, and a CP sample if the gate allows one */
static void
KGERecord(kebab_gpu_fault_observation *o)
{
    auto *d = &o->detail;
    d->fault = kgf_fault;
    IOLockLock(kgf_lock);
    d->sample_error = (uint32_t)KGQSample(&d->sampled);
    IOLockUnlock(kgf_lock);
    KGEWords(d);
}

/* The interrupt closed: the SPI disabled first (no gate needed), then the mask 0 and the latch
 * cleared if the gate allows it; the GIC read until a pending level falls and no delivery is in
 * flight (bounded); only then does the handler stop counting firings (as KGFRestore()) */
static int
KGEClose(kebab_gpu_fault_observation *o)
{
    auto *r = &o->run;
    auto *d = &o->detail;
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
    d->mask_error = (uint32_t)error;
    r->mask_restored = !error && r->final.irq_mask == 0;
    int gic = KGQGic(&r->final_gic);
    for (r->restore_polls = 0; !gic && (r->final_gic.pending || r->final_gic.active) &&
        r->restore_polls < KGQ_POLLS; ++r->restore_polls) {
        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    r->spi_disabled = d->spi_disabled = !gic && !r->final_gic.enabled;
    d->gic_enabled = r->final_gic.enabled;
    d->gic_pending = r->final_gic.pending;
    d->gic_active = r->final_gic.active;
    /* A level may stay pending only if the gate refused to clear it (after a fault): the SPI is off */
    if (gic || !d->spi_disabled || d->gic_active || (d->gic_pending && !d->mask_error)) {
        return KGEFail(d, KGER_CLOSE, gic ? gic : EIO);
    }
    /* After a hang the gate still allows the mask; after a fault it refuses (bank 1's status) */
    if (d->kind == KGE_KIND_HANG && (!r->mask_restored || (r->final.rbbm_irq & ~KEBAB_GPU_IRQ_TS_BIT))) {
        return KGEFail(d, KGER_CLOSE, error ? error : EIO);
    }
    return 0;
}

/* GPUHANG: the awaited value written by the CPU; the CP must run the rest of the batch and go idle */
static int
KGERelease(kebab_gpu_fault_observation *o)
{
    auto *d = &o->detail;
    auto *page = (volatile uint32_t *)kvg_engine.backing.region[4].cpu;
    const uint64_t begin = mach_absolute_time();
    page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4] = KEBAB_GPU_FAULT_WAIT_REF;
    KGFClean(kvg_engine.backing.region[4].cpu, KEBAB_GPU_FAULT_PAGE_BYTES);
    d->released = 1;
    for (;;) {
        uint32_t fence = 0, shadow = 0;
        KGEFencePage(&fence, &shadow);
        ++d->drain_polls;
        if (fence == KGE_LAST && shadow == d->batch_end) {
            break;
        }
        if (KGFNs(begin, mach_absolute_time()) >= (uint64_t)KGE_DRAIN_US * NSEC_PER_USEC) {
            return KGEFail(d, KGER_RELEASE, ETIMEDOUT);
        }
        IODelay(10);
    }
    d->drain_us = KGFNs(begin, mach_absolute_time()) / 1000;
    /* The CP idle: sampled until RBBM_STATUS shows it (bounded), then the trailing fences' latch
     * cleared and the end state sampled */
    auto *r = &o->run;
    const auto &s = d->drained;
    int error = 0;
    for (uint32_t n = 0; n < KGE_IDLE_SAMPLES; ++n) {
        IOLockLock(kgf_lock);
        error = KGQSample(&d->drained);
        IOLockUnlock(kgf_lock);
        ++d->drain_polls;
        if (error || (!(s.status & ~1u) && s.rptr == d->batch_end)) {
            break;
        }
        IODelay(10);
    }
    if (!error) {
        IOLockLock(kgf_lock);
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
        if (!error) {
            error = KGQSample(&r->final);
        }
        IOLockUnlock(kgf_lock);
    }
    if (error) {
        return KGEFail(d, KGER_DRAIN, error);
    }
    if (KGQFaulted(&s, 0) || s.wptr != d->batch_end || s.rptr != d->batch_end || s.shadow != d->batch_end ||
        s.fence != KGE_LAST || (s.status & ~1u) || (s.rbbm_irq & ~KEBAB_GPU_IRQ_TS_BIT) ||
        KGQFaulted(&r->final, 0) || r->final.rbbm_irq || r->final.irq_mask) {
        return KGEFail(d, KGER_DRAIN, EIO);
    }
    d->phase = KGE_DRAINED;
    return 0;
}

/* What the record must show for each kind */
static int
KGECheck(kebab_gpu_fault_observation *o)
{
    auto *r = &o->run;
    auto *d = &o->detail;
    const auto &f = d->fault;
    if (d->good_retired != KEBAB_GPU_FAULT_GOOD || d->retired != KGE_BAD - 1 || d->submitted != KGE_LAST ||
        d->fence_at_verdict != KGE_BAD - 1 || !d->thread_stopped || d->thread_error != (uint32_t)KGEExpected(d) ||
        r->stray || !r->deliveries) {
        return KGEFail(d, KGER_RECORD, EIO);
    }
    if (d->kind == KGE_KIND_FAULT) {
        /* Bank 1: a translation fault (and nothing else) at the unmapped page, no global fault; the CP
         * stopped there, nothing after it written; the gate refusing a sample afterwards */
        if (!f.valid || f.read_error || (KFContextFaultBits(f.fsr) & ~0x80000000u) != 0x2 ||
            (f.far & ~0xfffull) != KEBAB_GPU_FAULT_UNMAPPED || f.gfsr || !d->sample_error ||
            d->landing != KEBAB_GPU_FAULT_SENTINEL || d->after != KEBAB_GPU_FAULT_SENTINEL) {
            return KGEFail(d, KGER_RECORD, EIO);
        }
    } else {
        /* No fault anywhere; the CP still in the batch when sampled (its fence not written); after
         * the release it wrote the after word */
        const auto &a = d->sampled;
        if (f.valid || d->sample_error || KFContextFaultBits(a.fsr) || a.gfsr || a.wptr != d->batch_end ||
            a.fence != KGE_BAD - 1 || !d->released ||
            d->after != KEBAB_GPU_FAULT_AFTER || d->wait_word != KEBAB_GPU_FAULT_WAIT_REF) {
            return KGEFail(d, KGER_RECORD, EIO);
        }
    }
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_fault()), on the console thread */
extern "C" int kebab_a650_gpu_fault_locked(uint32_t kind, uint32_t *touched, uint32_t *ended);
extern "C" int
kebab_a650_gpu_fault_locked(uint32_t kind, uint32_t *touched, uint32_t *ended)
{
    auto *o = kge_observation;
    if (!touched || *touched || !ended || *ended || !o || !kgf_lock) {
        return ENOTSUP;
    }
    auto *r = &o->run;
    auto *d = &o->detail;
    if (kind != d->kind || __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) || kvg_space_ttbr0 ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGEFail(d, KGER_STATE, ENOTSUP);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate; the watchdog at 500 ms */
    kgf_start = KGE_START;
    kgf_first = KGE_FIRST;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    kgf_hang_ms = KEBAB_GPU_FAULT_WATCHDOG_MS;
    kgf_wait_ms = KEBAB_GPU_FAULT_WAIT_MS;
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
        return KGEFail(d, KGER_ACCESS, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KGE_START || i.rptr != KGE_START || i.shadow != KGE_START ||
        i.fence != KGE_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        return KGEFail(d, KGER_STATE, EIO);
    }
    d->phase = KGE_CHECKED;
    KGEBuild(d);
    *touched = d->touched = r->touched = 1;

    uint64_t submitted = 0;
    error = KGFStart(r);
    if (error) {
        KGEFail(d, KGER_ACCESS, error);
    }
    if (!error) {
        error = KGEGood(o);
    }
    if (!error) {
        error = KGEBad(o, ended, &submitted);
    }
    if (!error) {
        error = KGEVerdict(o, submitted);
    }
    const int stop = KGFStop(r);
    d->thread_stopped = r->thread_stopped;
    d->thread_error = r->thread_error;
    KGERecord(o);
    const int close = KGEClose(o);
    if (!error && stop) {
        error = KGEFail(d, KGER_STOP, stop);
    }
    if (!error) {
        error = close;
    }
    if (!error) {
        d->phase = KGE_STOPPED;
        if (d->kind == KGE_KIND_HANG) {
            error = KGERelease(o);
            KGEWords(d);
        }
    }
    r->submitted = d->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = d->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    r->end_wptr = kgf_wptr;
    r->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    r->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    r->elapsed_us = d->elapsed_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (!error) {
        error = KGECheck(o);
    }
    if (!error) {
        d->phase = KGE_DONE;
    }
    return error;
}

extern "C" int
kebab_a650_gpu_fault_prepare(uint32_t kind)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    if (kind != KGE_KIND_FAULT && kind != KGE_KIND_HANG) {
        return EINVAL;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kge_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        if (expected != 2) {
            return EBUSY;
        }
        /* One of the two per boot: the other is refused */
        return kge_observation && kge_observation->detail.kind == kind ? kge_result : EALREADY;
    }
    auto *o = (kebab_gpu_fault_observation *)IOMalloc(sizeof(kebab_gpu_fault_observation));
    if (o) {
        KGFRecordInit(&o->run, KGE_FIRST);
        auto *d = &o->detail;
        memset(d, 0, sizeof(*d));
        d->magic = KEBAB_GPU_FAULT_MAGIC;
        d->schema = KEBAB_GPU_FAULT_SCHEMA;
        d->bytes = sizeof(*d);
        d->kind = kind;
        kge_observation = o;
    }
    if (!o || !kgf_lock) {
        error = ENOMEM;
    } else {
        uint32_t touched = 0, ended = 0;
        error = kebab_rpmh_gpu_cp_fault(&kcp_native.owner, kind, &touched, &ended);
        o->detail.quarantined = o->run.quarantined = touched && (error || ended);
    }
    if (o) {
        o->detail.result = o->run.result = (uint32_t)error;
    }
    kge_result = error;
    __atomic_store_n(&kge_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_fault_snapshot(kebab_gpu_fault_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kge_observation) {
        return kge_result;
    }
    memcpy(out, kge_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_FAULT_H */
''',
}

FENCE_EDITS = [
    (r''' * RBBM_INT_0_MASK (CP_CACHE_FLUSH_TS, 0 again at the end), RBBM_INT_CLEAR_CMD (that bit) and
 * CP_RB_WPTR. No retry, no reset.
 */
#include <kern/kebab_gpu_fence.h>
''',
     r''' * RBBM_INT_0_MASK (CP_CACHE_FLUSH_TS, 0 again at the end), RBBM_INT_CLEAR_CMD (that bit) and
 * CP_RB_WPTR. No retry, no reset.
 *
 * kebab 0058 (stage 2 step 4, KebabNativeA650Fault.h): the watchdog and a waiter's limit are
 * settings (GPUFENCE's and GPUFAST's as before); a submission may carry words before its fence (a
 * command buffer call); and a stop is classified (KGFClassify()): bank 1's fault (EFAULT) or a
 * hang (ETIMEDOUT), from the watchdog or from a gate that refuses. Reads only.
 */
#include <kern/kebab_gpu_fence.h>
#include <kern/kebab_gpu_fault.h>
'''),
    (r'''static uint64_t kgf_progress;           /* when kgf_retired last moved, or work went into an idle ring */
''',
     r'''static uint64_t kgf_progress;           /* when kgf_retired last moved, or work went into an idle ring */
/* kebab 0058: the watchdog's limit, a waiter's own limit; the classified stop and where it came from */
static uint32_t kgf_hang_ms = KGF_HANG_MS, kgf_wait_ms = KGF_WAIT_MS;
static kebab_gpu_fault_regs kgf_fault;  /* bank 1's fault registers, the first time a fault was seen */
static uint32_t kgf_verdict_by;         /* KGE_BY_WATCHDOG, KGE_BY_SERVICE */
'''),
    (r'''#ifndef KGF_HOST
static void
KGFClean(uintptr_t cpu, uint32_t bytes)
''',
     r'''/* kebab 0058: why the GPU refused or stopped; under kgf_lock, nothing written. The cheap gate checks
 * the GPU's power and clocks before it reads the SMMU's fault status, and refuses with 5 only for a
 * fault there; only then are bank 1's fault registers read (the first ones are kept in kgf_fault).
 * EFAULT: bank 1 recorded a fault. 0: the gate passes. Otherwise the gate's answer. */
static int
KGFClassify(void)
{
    const int gate = KCPFastGate();
    if (gate != 5) {
        return gate;
    }
    kebab_gpu_fault_regs f = {};
    f.gate = gate;
    int error = KHO_VM_R32(&kvg_native.owner, 0x48, &f.gfsr);              /* GFSR */
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9058, &f.fsr);              /* CB1 FSR */
    }
    if (!error) {
        error = KHO_VM_R64(&kvg_native.owner, 0x9060, &f.far);              /* CB1 FAR */
    }
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9068, &f.fsynr0);
    }
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x906c, &f.fsynr1);
    }
    f.read_error = (uint32_t)error;
    f.valid = 1;
    f.at_abs = mach_absolute_time();
    if (!kgf_fault.valid) {
        kgf_fault = f;
    }
    return !error && KFContextFaultBits(f.fsr) ? EFAULT : 5;
}

#ifndef KGF_HOST
static void
KGFClean(uintptr_t cpu, uint32_t bytes)
'''),
    (r'''    uint32_t reason = KGFR_ACCESS;
    int error = KGFGate(r);
    if (!error) {
        const uint32_t status = KARReadGpu(KCP_RBBM_INT_0_STATUS);''',
     r'''    uint32_t reason = KGFR_ACCESS;
    int error = KGFGate(r);
    if (error == 5 && KGFClassify() == EFAULT) {
        reason = KGFR_FAULTED;
        error = EFAULT;
        kgf_verdict_by = KGE_BY_SERVICE;
    }
    if (!error) {
        const uint32_t status = KARReadGpu(KCP_RBBM_INT_0_STATUS);'''),
    (r'''/* No delivery for KGF_IDLE_MS. Work in flight and nothing retired for KGF_HANG_MS: the fence page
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
}''',
     r'''/* No delivery for KGF_IDLE_MS. Work in flight and nothing retired for kgf_hang_ms (the watchdog): the
 * fence page tells a lost interrupt (the fence moved) from a stop (it didn't); KGFClassify() tells
 * bank 1's fault from a hang. Reads only. */
static int
KGFIdle(kebab_gpu_fence_observation *r, uint64_t now)
{
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    if (__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) == retired ||
        KGFNs(__atomic_load_n(&kgf_progress, __ATOMIC_ACQUIRE), now) < (uint64_t)kgf_hang_ms * NSEC_PER_MSEC) {
        return 0;
    }
    const uint32_t fence = KGFFence();
    r->last_fence = fence;
    if (fence != retired) {
        return KGFFail(r, KGFR_LOST, EIO);
    }
    IOLockLock(kgf_lock);
    const int why = KGFClassify();
    IOLockUnlock(kgf_lock);
    kgf_verdict_by = KGE_BY_WATCHDOG;
    if (why == EFAULT) {
        return KGFFail(r, KGFR_FAULTED, EFAULT);
    }
    return why ? KGFFail(r, KGFR_ACCESS, why) : KGFFail(r, KGFR_HANG, ETIMEDOUT);
}'''),
    (r'''        if (KGFNs(begin, mach_absolute_time()) >= (uint64_t)KGF_WAIT_MS * NSEC_PER_MSEC) {
            return KGFFail(r, KGFR_TIMEOUT, ETIMEDOUT);
        }
        assert_wait_timeout((event_t)&kgf_retired, THREAD_UNINT, KGF_WAIT_MS, NSEC_PER_MSEC);''',
     r'''        if (KGFNs(begin, mach_absolute_time()) >= (uint64_t)kgf_wait_ms * NSEC_PER_MSEC) {
            return KGFFail(r, KGFR_TIMEOUT, ETIMEDOUT);
        }
        assert_wait_timeout((event_t)&kgf_retired, THREAD_UNINT, kgf_wait_ms, NSEC_PER_MSEC);'''),
    (r'''/* One fence on the ring, wrapping at 1,024 words (a packet may straddle the end, as Linux's do) */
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
        for (unsigned i = 0; i < KEBAB_GPU_FENCE_WORDS; ++i) {''',
     r'''/* Words on the ring with one WPTR store, wrapping at 1,024 words (a packet may straddle the end, as
 * Linux's do); `last` is the last sequence among their fences. After a verdict nothing reaches the
 * GPU: the verdict is returned. kebab 0058: any words, not only one fence. */
static int
KGFSubmitWords(kebab_gpu_fence_observation *r, const uint32_t *words, uint32_t count, uint32_t last,
    uint64_t *submitted)
{
    const int failed = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    if (failed) {
        return failed;
    }
    auto *ring = (volatile uint32_t *)kvg_engine.backing.region[0].cpu;
    IOLockLock(kgf_lock);
    const uint64_t begin = mach_absolute_time();
    uint32_t reason = KGFR_ACCESS;
    int error = KGFGate(r);
    if (error == 5 && KGFClassify() == EFAULT) {
        reason = KGFR_FAULTED;
        error = EFAULT;
    }
    if (!error) {
        for (unsigned i = 0; i < count; ++i) {'''),
    (r'''        __atomic_store_n(&kgf_submitted, sequence, __ATOMIC_RELEASE);
        if (sequence - retired > r->max_inflight) {
            r->max_inflight = sequence - retired;
        }
    }
    KGFStat(&r->stats[KGF_STAT_SUBMIT], KGFNs(begin, mach_absolute_time()));
    IOLockUnlock(kgf_lock);
    return error ? KGFFail(r, KGFR_ACCESS, error) : 0;
}
''',
     r'''        __atomic_store_n(&kgf_submitted, last, __ATOMIC_RELEASE);
        if (last - retired > r->max_inflight) {
            r->max_inflight = last - retired;
        }
    }
    KGFStat(&r->stats[KGF_STAT_SUBMIT], KGFNs(begin, mach_absolute_time()));
    IOLockUnlock(kgf_lock);
    return error ? KGFFail(r, reason, error) : 0;
}

/* One fence */
static int
KGFSubmit(kebab_gpu_fence_observation *r, uint32_t sequence, uint64_t *submitted)
{
    uint32_t words[KEBAB_GPU_FENCE_WORDS];
    KCPFenceWords(words, sequence);
    return KGFSubmitWords(r, words, KEBAB_GPU_FENCE_WORDS, sequence, submitted);
}
'''),
    (r'''static int
KGFRun(kebab_gpu_fence_observation *r)
{
    int error = KGFUnmask(r);
    if (error) {
        return error;
    }
    r->phase = KGF_UNMASKED;
    kgf_stop = kgf_done = kgf_error = 0;
    kgf_submitted = kgf_retired = kgf_first - 1;
    kgf_wptr = kgf_start;''',
     r'''/* The interrupt opened and the driver thread started, from kgf_start and kgf_first (GPUFENCE's and
 * GPUFAST's run; kebab 0058's) */
static int
KGFStart(kebab_gpu_fence_observation *r)
{
    int error = KGFUnmask(r);
    if (error) {
        return error;
    }
    r->phase = KGF_UNMASKED;
    kgf_stop = kgf_done = kgf_error = 0;
    memset(&kgf_fault, 0, sizeof(kgf_fault));
    kgf_verdict_by = KGE_BY_NONE;
    kgf_submitted = kgf_retired = kgf_first - 1;
    kgf_wptr = kgf_start;'''),
    (r'''    kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    r->phase = KGF_RUNNING;

    /* Latency: one fence at a time, the submitter asleep until it retires */''',
     r'''    kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    r->phase = KGF_RUNNING;
    return 0;
}

static int
KGFRun(kebab_gpu_fence_observation *r)
{
    int error = KGFStart(r);
    if (error) {
        return error;
    }

    /* Latency: one fence at a time, the submitter asleep until it retires */'''),
    (r'''/* Whatever happened once touched: the SPI disabled, the mask 0, the latch cleared */
static int
KGFRestore(kebab_gpu_fence_observation *r)
{
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    IOLockLock(kgf_lock);''',
     r'''/* Whatever happened once touched: the SPI disabled, the mask 0, the latch cleared. kebab 0058: the
 * handler's waiting flag only falls once the GIC shows no delivery pending or in flight, so a
 * handler a CPU had already taken counts as a firing, not a stray. */
static int
KGFRestore(kebab_gpu_fence_observation *r)
{
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    IOLockLock(kgf_lock);'''),
    (r'''        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    r->spi_disabled = !gic && !r->final_gic.enabled;
    if (!error) {
        error = gic;
    }''',
     r'''        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    r->spi_disabled = !gic && !r->final_gic.enabled;
    if (!error) {
        error = gic;
    }'''),
]

EDITS = {
    'iokit/Kernel/arm/KebabNativeA650Fence.h': FENCE_EDITS,
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>51)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>52)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE; kebab 0058: 52 is GPUFAULT/GPUHANG */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_space.h \\\n', '\tkebab_gpu_space.h \\\n\tkebab_gpu_fault.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Space.h"        /* kebab 0057 */\n',
         '#include "KebabNativeA650Space.h"        /* kebab 0057 */\n'
         '#include "KebabNativeA650Fault.h"        /* kebab 0058 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));     /* 14: EFAULT, the fault round */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
''', '''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));     /* 14: EFAULT, the fault round */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0058: GPUFAULT (kind 1) and GPUHANG (kind 2), on the CP GPUFAST left: the same lock and CP
 * checks as GPUSPACE. Each leaves the CP stopped by a fault nothing acknowledges, or released from a
 * wait it should never have been given, so once the bad batch is on the ring (*ended) the CP is
 * quarantined whatever the result: the GPU ends for this boot (KebabNativeA650Fault.h). */
extern int kebab_a650_gpu_fault_locked(uint32_t, uint32_t *, uint32_t *);
int kebab_rpmh_gpu_cp_fault(KebabA650CpOwnerToken *token, uint32_t kind, uint32_t *touched, uint32_t *ended);
int
kebab_rpmh_gpu_cp_fault(KebabA650CpOwnerToken *token, uint32_t kind, uint32_t *touched, uint32_t *ended)
{
    if (!touched || *touched || !ended || *ended || (kind != 1 && kind != 2) || !KARSourceBound() ||
        kebab_a650_zap_render_gate()) {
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
        error = kebab_a650_gpu_fault_locked(kind, touched, ended);
    }
    if ((error && *touched) || *ended) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)(error ? error : kind == 1 ? 14 : 60));   /* EFAULT, ETIMEDOUT */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_SPACE 115u         /* kebab 0057 */\n'
         'extern void kebab_a650_gpu_space_hold_prepare(void);\n',
         '#define UD_GPU_SPACE 115u         /* kebab 0057 */\n'
         'extern void kebab_a650_gpu_space_hold_prepare(void);\n'
         '#define UD_GPU_FAULT 116u         /* kebab 0058 */\n'
         '#define UD_GPU_HANG 117u          /* kebab 0058 */\n'
         'extern void kebab_a650_gpu_fault_hold_prepare(uint32_t);\n'),
        ('    if(received==9 && !memcmp(buf,"GPUSPACE\\n",9))return UD_GPU_SPACE;        /* kebab 0057 */\n',
         '    if(received==9 && !memcmp(buf,"GPUSPACE\\n",9))return UD_GPU_SPACE;        /* kebab 0057 */\n'
         '    if(received==9 && !memcmp(buf,"GPUFAULT\\n",9))return UD_GPU_FAULT;        /* kebab 0058 */\n'
         '    if(received==8 && !memcmp(buf,"GPUHANG\\n",8))return UD_GPU_HANG;          /* kebab 0058 */\n'),
        ('\t} else if (command == UD_GPU_SPACE) {        /* kebab 0057 */\n'
         '\t\tkebab_a650_gpu_space_hold_prepare();\n',
         '\t} else if (command == UD_GPU_SPACE) {        /* kebab 0057 */\n'
         '\t\tkebab_a650_gpu_space_hold_prepare();\n'
         '\t} else if (command == UD_GPU_FAULT) {        /* kebab 0058 */\n'
         '\t\tkebab_a650_gpu_fault_hold_prepare(1);\n'
         '\t} else if (command == UD_GPU_HANG) {         /* kebab 0058 */\n'
         '\t\tkebab_a650_gpu_fault_hold_prepare(2);\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''        printf("KEBAB GPUSPACE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
''', r'''        printf("KEBAB GPUSPACE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
/* kebab 0058: GPUFAULT and GPUHANG. The good fences, the batch and the verdict, bank 1's registers,
 * the CP after the verdict, the close, GPUHANG's drain, then the end line, the last one. The whole
 * record is capture source 52. */
#include <kern/kebab_gpu_fault.h>
static void
KebabGpuFaultSample(const char *name, const char *what, uint32_t error, const kebab_gpu_irq_sample *s)
{
    printf("KEBAB %s: %s; error=%u wptr=%u rptr=%u shadow=%u fence=%u status=%#x rbbm_irq=%#x irq_mask=%#x "
        "fsr=%#x gfsr=%#x cp_fault=%#x cp_irq=%#x protect=%#x ahb=%#x valid=%u\n", name, what, error, s->wptr,
        s->rptr, s->shadow, s->fence, s->status, s->rbbm_irq, s->irq_mask, s->fsr, s->gfsr, s->cp_fault,
        s->cp_irq, s->cp_protect, s->ahb_fence, s->valid);
}
extern "C" void kebab_a650_gpu_fault_hold_prepare(uint32_t kind);
extern "C" void
kebab_a650_gpu_fault_hold_prepare(uint32_t kind)
{
    const char *name = kind == KGE_KIND_FAULT ? "GPUFAULT" : "GPUHANG";
    const int result = kebab_a650_gpu_fault_prepare(kind);
    auto *o = (kebab_gpu_fault_observation *)IOMalloc(sizeof(kebab_gpu_fault_observation));
    if (o && !kebab_a650_gpu_fault_snapshot(o) && o->detail.kind == kind) {
        const auto *d = &o->detail;
        const auto *r = &o->run;
        const auto &c = r->stats[KGF_STAT_CLIENT];
        printf("KEBAB %s: good; retired=%u client_avg_us=%llu client_max_us=%llu deliveries=%u\n", name,
            d->good_retired, (unsigned long long)(c.count ? c.sum_ns / c.count / 1000 : 0),
            (unsigned long long)(c.max_ns / 1000), r->deliveries);
        printf("KEBAB %s: batch; bad_sequence=%u ring=%u..%u ib_dwords=%u detect_us=%llu detected_by=%u "
            "verdict=%u bad_wait=%u trailing=%u,%u,%u late=%u late_gates=%u fence=%u shadow=%u\n", name,
            d->bad_sequence, d->batch_start, d->batch_end, d->ib_dwords, (unsigned long long)d->detect_us,
            d->detected_by, d->verdict, d->bad_wait, d->trailing_wait[0], d->trailing_wait[1],
            d->trailing_wait[2], d->late_submit, d->late_gate_calls, d->fence_at_verdict, d->shadow_at_verdict);
        const auto *f = &d->fault;
        printf("KEBAB %s: fault; valid=%u gate=%d gfsr=%#x fsr=%#x far=%#llx fsynr0=%#x fsynr1=%#x "
            "read_error=%u\n", name, f->valid, f->gate, f->gfsr, f->fsr, (unsigned long long)f->far, f->fsynr0,
            f->fsynr1, f->read_error);
        KebabGpuFaultSample(name, "sampled", d->sample_error, &d->sampled);
        printf("KEBAB %s: close; mask_error=%u mask_restored=%u spi_disabled=%u gic=%u,%u,%u restore_polls=%u "
            "thread=%u,%u,%u stray=%u idle_wakeups=%u\n", name, d->mask_error, r->mask_restored, d->spi_disabled,
            d->gic_enabled, d->gic_pending, d->gic_active, r->restore_polls, r->thread_started, d->thread_stopped,
            d->thread_error, r->stray, r->idle_wakeups);
        if (kind == KGE_KIND_HANG) {
            printf("KEBAB GPUHANG: drain; released=%u polls=%u drain_us=%llu\n", d->released, d->drain_polls,
                (unsigned long long)d->drain_us);
            KebabGpuFaultSample(name, "drained", 0, &d->drained);
            KebabGpuFaultSample(name, "final", 0, &r->final);
        }
        printf("KEBAB %s: words; landing=%#x after=%#x wait_word=%#x\n", name, d->landing, d->after,
            d->wait_word);
        printf("KEBAB %s: end; result=%d; phase=%u reason=%u run_reason=%u touched=%u quarantined=%u ended=%u "
            "retired=%u submitted=%u elapsed_us=%llu\n", name, result, d->phase, d->reason, r->reason, d->touched,
            d->quarantined, d->ended, d->retired, d->submitted, (unsigned long long)d->elapsed_us);
    } else {
        printf("KEBAB %s: end; result=%d;\n", name, result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
'''),
        ('''    if(source==51) {        /* kebab 0057: GPUSPACE */
''', '''    if(source==52) {        /* kebab 0058: GPUFAULT or GPUHANG */
        if(argument)return 22;
        auto *data=(kebab_gpu_fault_observation *)IOMalloc(sizeof(kebab_gpu_fault_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_fault_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=52;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==51) {        /* kebab 0057: GPUSPACE */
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
        if 'kebab 0058' in text or 'kebab_gpu_fault.h' in text:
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
