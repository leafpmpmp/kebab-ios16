#!/usr/bin/env python3
"""The GPU's interrupt, INTID 332, armed and proven on the phone's held CP (kebab 0053).

GPUIRQ (console command 111, once per boot, after GPURENDER): INTID 332 is the GPU's interrupt
(kgsl_3d0_irq in the phone's device tree: GIC SPI 300, level high), raised by the RBBM when an
unmasked RBBM_INT_0 bit is set. Nothing in the kernel handled it.

The command checks the CP as GPURENDER left it (idle at ring word 460, fence 4, RBBM_INT_0 mask and
status 0, no fault) and the line at the distributor (level, not enabled, pending or active). It
claims INTID 332 through 0037's kebab_spi_claim() (boot CPU, priority 0xa0, left disabled). The
group registers are Secure-only here (GICD_CTLR.DS is 0) and read as 0 from the kernel, so instead,
before any GPU store, the SPI is enabled, read back and disabled again: the enable sticks only for a
non-secure SPI, and with the GPU's mask still 0 the line is low. Then only CP_CACHE_FLUSH_TS (bit 20)
is unmasked. That bit latches even while masked (the CP's and GPURENDER's fences already set it) and
the status reads through the mask, so it is cleared first and, if it shows after the unmask, again
until the status and the GIC's pending bit are 0; the SPI is still disabled then. Then two rounds, each one fence in the
render's own words (CP_SCRATCH2, then CP_EVENT_WRITE CACHE_FLUSH_TS with its IRQ bit; fences 5 and 6
at ring words 460 and 467):

  - the SPI is enabled and the console thread waits (assert_wait before the WPTR store, 100 ms);
  - at interrupt level the handler masks the SPI at the GIC, keeps the time and wakes the thread.
    It touches no GPU register: the line stays high until the thread clears it, as with 0037's
    radio vectors (a threaded, one-shot handler in Linux's terms);
  - the thread checks one delivery of INTID 332 after the WPTR store, the fence, RPTR and its shadow
    at the end of the round, the CP idle, status exactly bit 20 and no fault; it clears that bit
    (RBBM_INT_CLEAR_CMD) and checks that the status and the GIC's pending bit drop.

Afterwards the mask is 0 again and the SPI disabled (the claim stays, for the later driver). The
GPU stores are RBBM_INT_0_MASK, RBBM_INT_CLEAR_CMD and CP_RB_WPTR only, all on the console thread
under the GPU owner's lock and the CP's gate (kebab_rpmh_gpu_cp_irq(), GPURENDER's checks). No retry
and no reset; a failure after the first store quarantines the CP as GPURENDER's does. The record is
capture source 47 (KGQ1, 1,256 B; the capture protocol's last source becomes 47); its reason field
names the check that stopped it, and the end line shows the line's distributor bits.

pe_fiq.c gains kebab_spi_state(), a read of one SPI's distributor state (group, modifier, enable,
pending, active, trigger, priority, route) for the record; group and modifier read as 0 here.

usage: patch-kebab-gpu-irq.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_irq.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0053: GPUIRQ's record (console GPUIRQ, capture source 47). The GPU's interrupt, INTID 332
 * (kgsl_3d0_irq, GIC SPI 300, level high), proven on the CP GPURENDER left held: claimed through
 * kebab_spi_claim() (0037), only RBBM_INT_0 CP_CACHE_FLUSH_TS unmasked, and two fences, each
 * delivered at interrupt level, masked at the GIC, woken on the console thread, cleared at the GPU
 * and unmasked again. Afterwards the mask is 0 again and the SPI is disabled (the claim stays).
 * The group registers are Secure-only (GICD_CTLR.DS is 0) and read as 0 from the kernel: they are
 * recorded, not checked; an enable that sticks (probe) shows the SPI is the kernel's.
 * CP_CACHE_FLUSH_TS latches while masked (the CP's and GPURENDER's fences set it) and the status
 * reads through the mask: it is cleared before and, if it shows, after the unmask (stale).
 */
#ifndef KEBAB_GPU_IRQ_H
#define KEBAB_GPU_IRQ_H
#include <stdint.h>

#define KEBAB_GPU_IRQ_MAGIC     0x3151474bu     /* "KGQ1" */
#define KEBAB_GPU_IRQ_SCHEMA    1u
#define KEBAB_GPU_IRQ_INTID     332u
#define KEBAB_GPU_IRQ_ROUNDS    2u
#define KEBAB_GPU_IRQ_WORDS     7u              /* KCPFenceWords(): CP_SCRATCH2, CP_EVENT_WRITE CACHE_FLUSH_TS|IRQ */
#define KEBAB_GPU_IRQ_TS_BIT    (1u << 20)      /* RBBM_INT_0 CP_CACHE_FLUSH_TS */

/* phase: how far it got (KGQ_DONE when everything passed) */
enum {
	KGQ_EMPTY = 0, KGQ_CHECKED = 1, KGQ_CLAIMED = 2, KGQ_UNMASKED = 3, KGQ_ROUND1 = 4, KGQ_ROUND2 = 5,
	KGQ_RESTORED = 6, KGQ_DONE = 7
};
/* reason: the check that stopped it (round number << 8 for a round's checks) */
enum {
	KGQR_NONE = 0, KGQR_STATE = 1, KGQR_GIC = 2, KGQR_CLAIM = 3, KGQR_CLAIMED = 4, KGQR_UNMASK = 5,
	KGQR_PRIOR = 6, KGQR_ARM = 7, KGQR_TIMEOUT = 8, KGQR_DELIVERY = 9, KGQR_COMPLETION = 10,
	KGQR_CLEAR = 11, KGQR_RESTORE = 12, KGQR_ACCESS = 13
};

/* INTID 332 at the distributor as the kernel (non-secure) reads it; read only. group and modifier
 * read as 0 here (Secure-only registers). */
struct kebab_gpu_irq_gic {
	uint32_t group, modifier, enabled, pending, active, edge, priority, valid;
	uint64_t route;
};

struct kebab_gpu_irq_sample {
	uint32_t wptr, rptr, shadow, fence, marker, status;
	uint32_t rbbm_irq, irq_mask, cp_fault, cp_irq, cp_protect, ahb_fence;
	uint32_t gfsr, fsr, sqe, valid;
};

struct kebab_gpu_irq_round {
	uint32_t sequence, start, end, wait_result;
	uint32_t fired, delivered, handler_intid, handler_mpidr;
	uint32_t status_seen, cleared, polls, line_polls;
	uint64_t submit_abs, handler_abs, wake_abs, latency_ns, wake_ns;
	struct kebab_gpu_irq_gic armed, enabled, delivered_gic, cleared_gic;
	struct kebab_gpu_irq_sample after, cleared_sample;
};

struct kebab_gpu_irq_observation {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, touched, quarantined;
	uint32_t claim_error, intid, rounds, mask_set;
	uint32_t mask_restored, spi_disabled, stray, stale;    /* stale: the status the unmask showed */
	uint64_t epoch, elapsed_us, deliveries, settle_polls;
	struct kebab_gpu_irq_gic before, claimed, probe, final;
	struct kebab_gpu_irq_sample initial, unmasked, restored;
	struct kebab_gpu_irq_round round[KEBAB_GPU_IRQ_ROUNDS];
	uint32_t commands[KEBAB_GPU_IRQ_ROUNDS][KEBAB_GPU_IRQ_WORDS];
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_irq_gic) == 40, "CAP47 gic40");
static_assert(sizeof(struct kebab_gpu_irq_sample) == 64, "CAP47 sample64");
static_assert(sizeof(struct kebab_gpu_irq_round) == 376, "CAP47 round376");
static_assert(sizeof(struct kebab_gpu_irq_observation) == 1256, "CAP47 schema1 bytes");
extern "C" {
#else
_Static_assert(sizeof(struct kebab_gpu_irq_observation) == 1256, "CAP47 schema1 bytes");
#endif
int kebab_a650_gpu_irq_prepare(void);
int kebab_a650_gpu_irq_snapshot(struct kebab_gpu_irq_observation *);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_IRQ_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Irq.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_IRQ_H
#define KEBAB_NATIVE_A650_IRQ_H
/*
 * kebab 0053: the GPU's interrupt (INTID 332), proven on the CP that GPURENDER left held. Included
 * in KebabGpuFirstAttachNative.cpp after KebabNativeA650Render.h: it uses that file's CP access
 * (kcp_native and its gate), the owned backing (kvg_engine) and GPURENDER's state.
 *
 * At interrupt level only the GIC is touched: KGQFires() masks INTID 332, keeps the time and wakes
 * the console thread. The line is level-triggered and stays high until the thread, under the GPU
 * owner's lock and gate, clears the status at the GPU; the next round unmasks the SPI again. The
 * GPU stores are RBBM_INT_0_MASK (CP_CACHE_FLUSH_TS, then 0 again), RBBM_INT_CLEAR_CMD (that bit)
 * and CP_RB_WPTR (one fence per round, the render's own fence words). No retry, no reset.
 */
#include <kern/kebab_gpu_irq.h>

#define KGQ_RBBM_INT_CLEAR_CMD  0x0037u
#define KGQ_WAIT_MS             100u
#define KGQ_POLLS               1000u           /* x 1 us */
#ifndef KGQ_MPIDR
#define KGQ_MPIDR()             ((uint32_t)(__builtin_arm_rsr64("MPIDR_EL1") & 0xffffffu))
#endif
enum { KGQ_START = KAR_RING_START + KAR_PASSES * KAR_WORDS };
static_assert(KGQ_START + KEBAB_GPU_IRQ_ROUNDS * KEBAB_GPU_IRQ_WORDS < 1024, "no ring wrap");

extern "C" {
int kebab_spi_claim(uint32_t first, uint32_t count, void (*function)(void *, uint32_t), void *argument);
void kebab_spi_enable(uint32_t intid);
void kebab_spi_disable(uint32_t intid, bool settle);
uint64_t kebab_spi_delivered(uint32_t intid);
int kebab_spi_state(uint32_t intid, uint32_t *words, uint64_t *route);
int kebab_rpmh_gpu_cp_irq(KebabA650CpOwnerToken *, uint32_t *);
}

static kebab_gpu_irq_observation *kgq_observation;
static uint32_t kgq_once;
static int kgq_result = EAGAIN;
static uint32_t kgq_waiting;            /* a round waits for its fence's delivery */
static uint32_t kgq_fired;              /* deliveries the waiting round has had; the wait event */
static uint32_t kgq_stray;              /* deliveries while no round waited */
static uint32_t kgq_handler_intid, kgq_handler_mpidr;
static uint64_t kgq_handler_abs;

/* At interrupt level (sleh_irq(), kebab_spi_dispatch()), on the boot CPU, before the EOI. */
static void
KGQFires(void *, uint32_t intid)
{
    kebab_spi_disable(intid, false);
    if (!__atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        __atomic_add_fetch(&kgq_stray, 1, __ATOMIC_RELAXED);
        return;
    }
    const uint32_t fired = __atomic_load_n(&kgq_fired, __ATOMIC_RELAXED);
    if (!fired) {
        kgq_handler_abs = mach_absolute_time();
        kgq_handler_intid = intid;
        kgq_handler_mpidr = KGQ_MPIDR();
    }
    __atomic_store_n(&kgq_fired, fired + 1, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&kgq_fired);
}

static int
KGQFail(kebab_gpu_irq_observation *r, unsigned round, uint32_t reason, int error)
{
    if (!r->reason) {
        r->reason = reason | (round << 8);
    }
    return error;
}

/* The render's reads (KARSampleHardware()) without its pass timestamps */
static int
KGQSample(kebab_gpu_irq_sample *s)
{
    int error = KCPNativeGate(&kcp_native);
    if (error) {
        return error;
    }
    const auto *fence = (volatile const uint32_t *)kvg_engine.backing.region[5].cpu;
    s->fence = fence[1];
    KARAcquireNC();
    s->shadow = fence[0];
    s->marker = fence[16];
    s->wptr = KARReadGpu(KCP_CP_RB_WPTR);
    s->rptr = KARReadGpu(KCP_CP_RB_RPTR);
    s->status = KARReadGpu(KCP_RBBM_STATUS);
    s->rbbm_irq = KARReadGpu(KCP_RBBM_INT_0_STATUS);
    s->irq_mask = KARReadGpu(KCP_RBBM_INT_0_MASK);
    s->cp_fault = KARReadGpu(KCP_CP_HW_FAULT);
    s->cp_irq = KARReadGpu(KCP_CP_INTERRUPT_STATUS);
    s->cp_protect = KARReadGpu(KCP_CP_PROTECT_STATUS);
    s->sqe = KARReadGpu(KCP_CP_SQE_CNTL);
    error = KCPNativeRead(&kcp_native, 1, 0x24c48, &s->ahb_fence);
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x48, &s->gfsr);
    }
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9058, &s->fsr);
    }
    s->valid = !error;
    return error;
}

/* The render's fault rule, with the interrupt mask expected instead of 0 */
static bool
KGQFaulted(const kebab_gpu_irq_sample *s, uint32_t mask)
{
    constexpr uint32_t rbbm_faults = (1u << 1) | (1u << 7) | (1u << 9) |
        (1u << 23) | (1u << 24) | (1u << 25);
    return (s->rbbm_irq & rbbm_faults) || s->cp_fault || (s->cp_irq & 0xf7u) || s->cp_protect ||
           (s->ahb_fence & 1u) || s->gfsr || KFContextFaultBits(s->fsr) ||
           s->marker != KCP_MARKER || s->irq_mask != mask || s->sqe != 1;
}

static int
KGQGic(kebab_gpu_irq_gic *g)
{
    uint32_t words[7] = {};
    uint64_t route = 0;
    const int error = kebab_spi_state(KEBAB_GPU_IRQ_INTID, words, &route);
    if (error) {
        return error;
    }
    g->group = words[0];
    g->modifier = words[1];
    g->enabled = words[2];
    g->pending = words[3];
    g->active = words[4];
    g->edge = words[5];
    g->priority = words[6];
    g->route = route;
    g->valid = 1;
    return 0;
}

/* The two RBBM interrupt registers only; CP_RB_WPTR is stored by KGQRound() itself */
static int
KGQWrite(uint32_t word, uint32_t value)
{
    if (word != KGQ_RBBM_INT_CLEAR_CMD && word != KCP_RBBM_INT_0_MASK) {
        return EINVAL;
    }
    const int error = KCPNativeGate(&kcp_native);
    if (error) {
        return error;
    }
    *(volatile uint32_t *)(kcp_native.base + word * 4) = value;
    KCPNativeBarrier(&kcp_native);
    return 0;
}

static int
KGQRound(kebab_gpu_irq_observation *r, unsigned n)
{
    auto *round = &r->round[n];
    const unsigned tag = n + 1;
    const uint32_t start = KGQ_START + n * KEBAB_GPU_IRQ_WORDS;
    const uint32_t end = start + KEBAB_GPU_IRQ_WORDS;
    const uint32_t sequence = KAR_PASSES + 3 + n;       /* after the CP's 1, 2 and the render's 3, 4 */
    round->sequence = sequence;
    round->start = start;
    round->end = end;

    kebab_gpu_irq_sample prior = {};
    int error = KGQSample(&prior);
    if (error) {
        return KGQFail(r, tag, KGQR_ACCESS, error);
    }
    if (KGQFaulted(&prior, KEBAB_GPU_IRQ_TS_BIT) || prior.wptr != start || prior.rptr != start ||
        prior.shadow != start || prior.fence != sequence - 1 || (prior.status & ~1u) || prior.rbbm_irq) {
        return KGQFail(r, tag, KGQR_PRIOR, EIO);
    }
    error = KGQGic(&round->armed);
    if (error) {
        return KGQFail(r, tag, KGQR_ACCESS, error);
    }
    if (round->armed.enabled || round->armed.pending || round->armed.active) {
        return KGQFail(r, tag, KGQR_ARM, EIO);
    }
    static_assert(KEBAB_GPU_IRQ_WORDS == 7, "KCPFenceWords() writes 7 words");
    KCPFenceWords(r->commands[n], sequence);
    const uintptr_t ring = kvg_engine.backing.region[0].cpu;
    memcpy((void *)(ring + start * 4), r->commands[n], sizeof r->commands[n]);
    flush_dcache((vm_offset_t)ring, 4096, 0);
    KCPNativeBarrier(&kcp_native);

    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    const uint64_t delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    __atomic_store_n(&kgq_fired, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&kgq_waiting, 1, __ATOMIC_RELEASE);
    kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    error = KGQGic(&round->enabled);
    if (!error && (!round->enabled.enabled || round->enabled.pending || round->enabled.active ||
        __atomic_load_n(&kgq_fired, __ATOMIC_ACQUIRE))) {
        error = EIO;
    }
    if (!error) {
        error = KCPNativeGate(&kcp_native);
    }
    if (error) {
        __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
        kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
        return KGQFail(r, tag, KGQR_ARM, error);
    }

    /* The wait is asserted before the fence goes in: a delivery before thread_block() makes it
     * return at once. Between the two only the WPTR store and its barrier. */
    assert_wait_timeout((event_t)&kgq_fired, THREAD_UNINT, KGQ_WAIT_MS, NSEC_PER_MSEC);
    round->submit_abs = mach_absolute_time();
    *(volatile uint32_t *)(kcp_native.base + KCP_CP_RB_WPTR * 4) = end;
    KCPNativeBarrier(&kcp_native);
    round->wait_result = (uint32_t)thread_block(THREAD_CONTINUE_NULL);
    round->wake_abs = mach_absolute_time();
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);       /* (the handler did, if it came) */

    round->fired = __atomic_load_n(&kgq_fired, __ATOMIC_ACQUIRE);
    round->delivered = (uint32_t)(kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered);
    if (round->fired) {
        round->handler_abs = kgq_handler_abs;
        round->handler_intid = kgq_handler_intid;
        round->handler_mpidr = kgq_handler_mpidr;
        if (round->handler_abs >= round->submit_abs) {
            absolutetime_to_nanoseconds(round->handler_abs - round->submit_abs, &round->latency_ns);
        }
    }
    if (round->wake_abs >= round->submit_abs) {
        absolutetime_to_nanoseconds(round->wake_abs - round->submit_abs, &round->wake_ns);
    }

    /* The fence and the status the delivery stands for (bounded: RPTR and its shadow can trail) */
    for (round->polls = 0;;) {
        error = KGQSample(&round->after);
        if (error) {
            return KGQFail(r, tag, KGQR_ACCESS, error);
        }
        const auto &a = round->after;
        if ((a.fence == sequence && a.rptr == end && a.shadow == end && !(a.status & ~1u) &&
            (a.rbbm_irq & KEBAB_GPU_IRQ_TS_BIT)) || ++round->polls >= KGQ_POLLS) {
            break;
        }
        IODelay(1);
    }
    error = KGQGic(&round->delivered_gic);
    if (error) {
        return KGQFail(r, tag, KGQR_ACCESS, error);
    }
    round->status_seen = round->after.rbbm_irq;

    /* Cleared at the GPU, only the bit that was unmasked; then the line drops (bounded) */
    if (round->after.rbbm_irq & KEBAB_GPU_IRQ_TS_BIT) {
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
        if (error) {
            return KGQFail(r, tag, KGQR_ACCESS, error);
        }
        round->cleared = 1;
    }
    for (round->line_polls = 0;;) {
        error = KGQSample(&round->cleared_sample);
        if (!error) {
            error = KGQGic(&round->cleared_gic);
        }
        if (error) {
            return KGQFail(r, tag, KGQR_ACCESS, error);
        }
        if ((!round->cleared_sample.rbbm_irq && !round->cleared_gic.pending && !round->cleared_gic.active) ||
            ++round->line_polls >= KGQ_POLLS) {
            break;
        }
        IODelay(1);
    }

    if (round->wait_result != THREAD_AWAKENED || !round->fired) {
        return KGQFail(r, tag, KGQR_TIMEOUT, ETIMEDOUT);
    }
    if (round->fired != 1 || round->delivered != 1 || round->handler_intid != KEBAB_GPU_IRQ_INTID ||
        round->handler_abs < round->submit_abs || __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) != stray) {
        return KGQFail(r, tag, KGQR_DELIVERY, EIO);
    }
    const auto &a = round->after;
    if (KGQFaulted(&a, KEBAB_GPU_IRQ_TS_BIT) || a.wptr != end || a.fence != sequence || a.rptr != end ||
        a.shadow != end || (a.status & ~1u) || a.rbbm_irq != KEBAB_GPU_IRQ_TS_BIT ||
        round->delivered_gic.enabled) {
        return KGQFail(r, tag, KGQR_COMPLETION, EIO);
    }
    if (KGQFaulted(&round->cleared_sample, KEBAB_GPU_IRQ_TS_BIT) || round->cleared_sample.rbbm_irq ||
        round->cleared_gic.enabled || round->cleared_gic.pending || round->cleared_gic.active) {
        return KGQFail(r, tag, KGQR_CLEAR, EIO);
    }
    return 0;
}

static int
KGQRun(kebab_gpu_irq_observation *r)
{
    /* CP_CACHE_FLUSH_TS latches whatever the mask (the CP's and GPURENDER's fences raised it) and
     * RBBM_INT_0_STATUS reads through the mask (run 77). Cleared while still masked; if it shows
     * after the unmask, cleared again until the status and the GIC's pending bit are 0. The SPI is
     * disabled at the GIC all the while: nothing is delivered. */
    int error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    if (!error) {
        error = KGQWrite(KCP_RBBM_INT_0_MASK, KEBAB_GPU_IRQ_TS_BIT);
    }
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    r->mask_set = 1;
    error = KGQSample(&r->unmasked);
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    r->stale = r->unmasked.rbbm_irq;
    if (KGQFaulted(&r->unmasked, KEBAB_GPU_IRQ_TS_BIT) || (r->unmasked.rbbm_irq & ~KEBAB_GPU_IRQ_TS_BIT)) {
        return KGQFail(r, 0, KGQR_UNMASK, EIO);
    }
    kebab_gpu_irq_sample settled = r->unmasked;
    kebab_gpu_irq_gic line = {};
    for (r->settle_polls = 0;;) {
        if (settled.rbbm_irq) {
            error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
        }
        if (!error) {
            error = KGQSample(&settled);
        }
        if (!error) {
            error = KGQGic(&line);
        }
        if (error) {
            return KGQFail(r, 0, KGQR_ACCESS, error);
        }
        if ((!settled.rbbm_irq && !line.pending && !line.active) || ++r->settle_polls >= KGQ_POLLS) {
            break;
        }
        IODelay(1);
    }
    if (KGQFaulted(&settled, KEBAB_GPU_IRQ_TS_BIT) || settled.rbbm_irq || line.enabled || line.pending ||
        line.active) {
        return KGQFail(r, 0, KGQR_UNMASK, EIO);
    }
    r->phase = KGQ_UNMASKED;
    for (unsigned n = 0; n < KEBAB_GPU_IRQ_ROUNDS; ++n) {
        error = KGQRound(r, n);
        if (error) {
            return error;
        }
        r->rounds = n + 1;
        r->phase = KGQ_ROUND1 + n;
    }
    return 0;
}

/* Whatever happened once the claim was had: the SPI disabled and the mask 0 again */
static int
KGQRestore(kebab_gpu_irq_observation *r)
{
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    int error = r->mask_set ? KGQWrite(KCP_RBBM_INT_0_MASK, 0) : 0;
    if (!error) {
        error = KGQSample(&r->restored);
    }
    if (!error) {
        error = KGQGic(&r->final);
    }
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    r->mask_restored = r->restored.irq_mask == 0;
    r->spi_disabled = !r->final.enabled;
    if (!r->mask_restored || !r->spi_disabled || r->restored.rbbm_irq || r->final.pending ||
        r->final.active || KGQFaulted(&r->restored, 0)) {
        return KGQFail(r, 0, KGQR_RESTORE, EIO);
    }
    if (r->phase == KGQ_ROUND1 + KEBAB_GPU_IRQ_ROUNDS - 1) {
        r->phase = KGQ_RESTORED;
    }
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_irq()), on the console thread */
extern "C" int
kebab_a650_gpu_irq_locked(uint32_t *touched)
{
    auto *r = kgq_observation;
    if (!touched || *touched || !r) {
        return ENOTSUP;
    }
    if (__atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kar_once, __ATOMIC_ACQUIRE) != 2 || kar_result || !kar_observation ||
        kar_observation->completed != KAR_PASSES ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGQFail(r, 0, KGQR_STATE, ENOTSUP);
    }
    const uint64_t begin = KVGNativeNow(NULL);
    r->epoch = kcp_native.observation->receipt.epoch;
    int error = KGQSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    /* The CP as GPURENDER left it: idle at the end of its second pass, mask and status 0 */
    if (KGQFaulted(&r->initial, 0) || r->initial.wptr != KGQ_START || r->initial.rptr != KGQ_START ||
        r->initial.shadow != KGQ_START || r->initial.fence != KAR_PASSES + 2 ||
        (r->initial.status & ~1u) || r->initial.rbbm_irq) {
        return KGQFail(r, 0, KGQR_STATE, EIO);
    }
    /* The line: level, not enabled, pending or active. Its group cannot be read from here (the group
     * registers are Secure-only and read as 0); the probe below shows whether the SPI is ours. */
    if (r->before.edge || r->before.enabled || r->before.pending || r->before.active) {
        return KGQFail(r, 0, KGQR_GIC, EPERM);
    }
    r->phase = KGQ_CHECKED;
    r->claim_error = (uint32_t)kebab_spi_claim(KEBAB_GPU_IRQ_INTID, 1, KGQFires, NULL);
    if (r->claim_error) {
        return KGQFail(r, 0, KGQR_CLAIM, (int)r->claim_error);
    }
    error = KGQGic(&r->claimed);
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    if (r->claimed.priority != 0xa0 || r->claimed.enabled || r->claimed.pending || r->claimed.active) {
        return KGQFail(r, 0, KGQR_CLAIMED, EIO);
    }
    /* Probe, before any GPU store: the enable sticks only for a non-secure SPI (one of TrustZone's
     * ignores the kernel's writes). The GPU's mask is still 0, so the line is low: nothing comes. */
    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    kebab_spi_enable(KEBAB_GPU_IRQ_INTID);
    error = KGQGic(&r->probe);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    if (error) {
        return KGQFail(r, 0, KGQR_ACCESS, error);
    }
    if (!r->probe.enabled || r->probe.pending || r->probe.active ||
        __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) != stray) {
        return KGQFail(r, 0, KGQR_GIC, EPERM);
    }
    r->phase = KGQ_CLAIMED;
    *touched = r->touched = 1;
    error = KGQRun(r);
    const int restore = KGQRestore(r);
    r->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    r->deliveries = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    const uint64_t end = KVGNativeNow(NULL);
    r->elapsed_us = end >= begin ? end - begin : UINT64_MAX;
    if (!error) {
        error = restore;
    }
    if (error) {
        return error;
    }
    r->phase = KGQ_DONE;
    return KCPNativeGate(&kcp_native);
}

extern "C" int
kebab_a650_gpu_irq_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgq_once, &expected, 1, 0,
        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgq_result : EBUSY;
    }
    kgq_observation = (kebab_gpu_irq_observation *)IOMalloc(sizeof(*kgq_observation));
    if (!kgq_observation) {
        error = ENOMEM;
    } else {
        auto *r = kgq_observation;
        memset(r, 0, sizeof(*r));
        r->magic = KEBAB_GPU_IRQ_MAGIC;
        r->schema = KEBAB_GPU_IRQ_SCHEMA;
        r->bytes = sizeof(*r);
        r->intid = KEBAB_GPU_IRQ_INTID;
        uint32_t touched = 0;
        error = kebab_rpmh_gpu_cp_irq(&kcp_native.owner, &touched);
        r->quarantined = error && touched;
        r->result = (uint32_t)error;
    }
    kgq_result = error;
    __atomic_store_n(&kgq_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_irq_snapshot(kebab_gpu_irq_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgq_observation) {
        return kgq_result;
    }
    memcpy(out, kgq_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_IRQ_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>46)err=22;\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>47)err=22;    /* kebab 0053: 47 is GPUIRQ */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_low_dma.h \\\n', '\tkebab_low_dma.h \\\n\tkebab_gpu_irq.h \\\n'),
    ],
    'pexpert/arm/pe_fiq.c': [
        (r'''			kebab_spi_claims[i].function(kebab_spi_claims[i].argument, intid);
			return true;
		}
	}
	return false;
}
#endif /* KEBAB */
''', r'''			kebab_spi_claims[i].function(kebab_spi_claims[i].argument, intid);
			return true;
		}
	}
	return false;
}

/*
 * kebab 0053: one SPI's state at the distributor as the kernel (non-secure) reads it, any SPI, read
 * only (the GPU's record). words: group, group modifier, enabled, pending, active, edge-triggered,
 * priority; route: GICD_IROUTER. With GICD_CTLR.DS 0 (this phone) the group registers are
 * Secure-only and group and modifier read as 0 for every SPI, the kernel's included.
 */
int kebab_spi_state(uint32_t intid, uint32_t *words, uint64_t *route);
int
kebab_spi_state(uint32_t intid, uint32_t *words, uint64_t *route)
{
	uint32_t word = intid / 32, bit = 1u << (intid % 32);

	if (words == NULL || route == NULL || intid < 32 || intid >= 1020) {
		return 22;                      /* EINVAL */
	}
	if (gicd_base == 0) {
		return 6;                       /* ENXIO */
	}
	if (intid >= 32 * ((gicd_read32(4) & 31) + 1)) {
		return 22;
	}
	words[0] = (gicd_read32(0x080 + 4 * word) & bit) != 0;                          /* GICD_IGROUPR */
	words[1] = (gicd_read32(0xd00 + 4 * word) & bit) != 0;                          /* GICD_IGRPMODR */
	words[2] = (gicd_read32(0x100 + 4 * word) & bit) != 0;                          /* GICD_ISENABLER */
	words[3] = (gicd_read32(0x200 + 4 * word) & bit) != 0;                          /* GICD_ISPENDR */
	words[4] = (gicd_read32(0x300 + 4 * word) & bit) != 0;                          /* GICD_ISACTIVER */
	words[5] = (gicd_read32(0xc00 + 4 * (intid / 16)) >> (2 * (intid % 16) + 1)) & 1;  /* GICD_ICFGR */
	words[6] = *(volatile uint8_t *)(gicd_base + 0x400 + intid);                    /* GICD_IPRIORITYR */
	*route = *(volatile uint64_t *)(gicd_base + 0x6000 + 8 * intid);                /* GICD_IROUTER */
	return 0;
}
#endif /* KEBAB */
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Render.h"\n',
         '#include "KebabNativeA650Render.h"\n#include "KebabNativeA650Irq.h"          /* kebab 0053 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        (r'''
/* Read-only, bounded normal-context inventory. This does not open the
''', r'''
/* kebab 0053: GPUIRQ, on the CP GPURENDER left held: the same lock, the same CP checks and the
 * same quarantine after a failure that touched the GPU. */
extern int kebab_a650_gpu_irq_locked(uint32_t *);
int kebab_rpmh_gpu_cp_irq(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_irq(KebabA650CpOwnerToken *token, uint32_t *touched)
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
        error = kebab_a650_gpu_irq_locked(touched);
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
        ('#define UD_SUPER_GET 110u         /* kebab 0049 */\n',
         '#define UD_SUPER_GET 110u         /* kebab 0049 */\n'
         '#define UD_GPU_IRQ 111u           /* kebab 0053 */\n'
         'extern void kebab_a650_gpu_irq_hold_prepare(void);\n'),
        (r'''    if(received==10 && !memcmp(buf,"GPURENDER\n",10))return UD_GPU_RENDER;
''', r'''    if(received==10 && !memcmp(buf,"GPURENDER\n",10))return UD_GPU_RENDER;
    if(received==7 && !memcmp(buf,"GPUIRQ\n",7))return UD_GPU_IRQ;            /* kebab 0053 */
'''),
        ('/* END A650_GPURENDER_DISPATCH */\n',
         '/* END A650_GPURENDER_DISPATCH */\n'
         '\t} else if (command == UD_GPU_IRQ) {          /* kebab 0053 */\n'
         '\t\tkebab_a650_gpu_irq_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''    printf("KEBAB GPURENDER: end; result=%d\n", result);
}
''', r'''    printf("KEBAB GPURENDER: end; result=%d\n", result);
}
/* kebab 0053: GPUIRQ */
#include <kern/kebab_gpu_irq.h>
extern "C" void
kebab_a650_gpu_irq_hold_prepare(void)
{
    const int result = kebab_a650_gpu_irq_prepare();
    auto *r = (kebab_gpu_irq_observation *)IOMalloc(sizeof(kebab_gpu_irq_observation));
    if (r && !kebab_a650_gpu_irq_snapshot(r)) {
        printf("KEBAB GPUIRQ: end; result=%d; phase=%u reason=%#x rounds=%u latency_ns=%llu,%llu "
            "wake_ns=%llu,%llu stray=%u restored=%u gic=edge%u,en%u,pend%u,act%u probe=%u\n", result,
            r->phase, r->reason, r->rounds, r->round[0].latency_ns, r->round[1].latency_ns,
            r->round[0].wake_ns, r->round[1].wake_ns, r->stray, r->mask_restored && r->spi_disabled,
            r->before.edge, r->before.enabled, r->before.pending, r->before.active, r->probe.enabled);
    } else {
        printf("KEBAB GPUIRQ: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
'''),
        ('''    if(source==46) {
''', '''    if(source==47) {        /* kebab 0053: GPUIRQ */
        if(argument)return 22;
        auto *data=(kebab_gpu_irq_observation *)IOMalloc(sizeof(kebab_gpu_irq_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_irq_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=47;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==46) {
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
        if 'kebab 0053' in text or 'kebab_gpu_irq.h' in text:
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
