#!/usr/bin/env python3
"""Recovery in the driver: stage 2 step 8 (kebab 0064).

A watchdog verdict or a fault no longer ends the GPU for the boot. The call into the user client's core
that takes the verdict in (KUCCheck(), under the core's lock) recovers instead (KebabNativeA650Reset.h):
  1. the engine's thread joined, the SPI off; bank 1's fault acknowledged as 0061 does (GFSR 0, only
     TF/PF/MULTI, the fault bits written back to CB1's FSR); the RBBM mask 0, the latch cleared, the GIC
     drained;
  2. 0062's power-off from where the CP stopped (GPUCYCLE's checks before it, its settle after);
  3. the fence page with GX off: what completed stands, the rest was the installed client's (the core
     drains the CP before every table switch);
  4. 0063b's power-on to the secure exit, the client's table left in bank 1 (KGYUp(), split out of
     KGYPowerOn());
  5. CP_APRIV_CNTL 0x6e and bank 1's table as before; CP_ME_INIT took the core's next fence number;
  6. the engine restarted; the guilty client told: faults + 1, its lost fences' waits and every later
     submission, allocation, import and mapping refused (ENXIO, kIOReturnIOError); the others carry
     on. A step that met the verdict (the switch's drain, the ring's room) runs once more.
A recovery that fails loses the GPU as before; at most 4 per run. Recovery is only on inside the new
console command GPURESET (123), once per boot, after GPUFAST, in place of GPUCLIENT, GPUGXOFF and GPUCYCLE
(their once flags are taken): GPUCLIENT keeps step 5's rule.

GPURESET's script, three loopback clients: A and B; A hangs (CP_WAIT_REG_MEM on a word only the CPU
writes) with one more submission behind it, B submits through recovery 1; A is told, A's late calls
refused, the released wait never comes back; A closes; C opens in A's slot and faults (CP_MEM_TO_MEM
from an address it has not mapped), recovery 2 acknowledges CB1's FSR (0061's write, first time on the
phone); B then submits 1,000 times; everyone closes. The record is capture source 58 (KGF1, KGC1, KGZ1,
KGX1, KGY1); the capture protocol's last source becomes 58.

usage: patch-kebab-gpu-reset.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_reset.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0064: GPURESET's record (capture source 58). Stage 2 step 8: recovery in the driver.
 *
 * The user client's core (KebabNativeA650Client.h) no longer loses the GPU at the engine's verdict
 * when recovery is on (GPURESET only; GPUCLIENT keeps step 5's rule). The next core call that takes
 * the verdict in recovers, under the core's lock (KebabNativeA650Reset.h):
 *   - the engine's thread joined, the SPI off; bank 1's fault acknowledged if there is one (its fault
 *     bits written back to CB1's FSR, 0061's rule); the RBBM mask 0 and its latch cleared;
 *   - 0062's power-off from where the CP stopped; the fence page read: what retired stands;
 *   - 0063b's power-on to the secure exit, with the installed client's table left in bank 1 (it maps
 *     the ring, the SQE and the fence page as the kernel's table does); CP_APRIV_CNTL 0x6e again;
 *   - the engine restarted from where the power-on left the CP (CP_ME_INIT's fence is the next one).
 * The core drains the CP before every table switch, so the work in flight is the installed client's:
 * its unretired fences are lost, its GetStatus faults goes up, its context is lost (submissions,
 * mappings and waits on the lost fences give kIOReturnIOError); it can still free and close, and
 * everything it had is freed. Other clients lose nothing. At most four recoveries per run; one that
 * fails ends the GPU for the boot.
 *
 * GPURESET (console, once per boot, after GPUFAST) drives three loopback connections:
 *   - B writes a word (B1); A writes one (A1), then A2 waits on its own word forever and A3 writes
 *     behind it; B2 needs a table switch, so it waits behind A2 until the watchdog's verdict: recovery
 *     1; B2 runs. A: A1 stands, A2 and A3 are lost, faults 1, refused afterwards; A3 never written,
 *     not even once the CPU releases A2's wait. A frees and closes: freed.
 *   - C (opened afterwards, in A's slot) writes a word (C1), then C2 copies from an address C has not
 *     mapped: bank 1's fault stops the CP; C's own wait takes the verdict in: recovery 2. C: faults 1.
 *   - B: 1,000 submissions, each writing its own word; then everyone frees and closes.
 * Not quarantined at the end: the GPU is left running.
 *
 * The record: GPUCLIENT's (KGF1 for the engine, KGC1 for the core), then KGZ1, then the last
 * recovery's power-off (KGX1) and power-on (KGY1) details.
 */
#ifndef KEBAB_GPU_RESET_H
#define KEBAB_GPU_RESET_H
#include <stdint.h>
#include <kern/kebab_gpu_client.h>
#include <kern/kebab_gpu_cycle.h>

#define KEBAB_GPU_RESET_MAGIC       0x315a474bu   /* "KGZ1" */
#define KEBAB_GPU_RESET_SCHEMA      1u
#define KEBAB_GPU_RESET_MAX         4u            /* recoveries per run */
#define KEBAB_GPU_RESET_ROUNDS      1000u         /* B's submissions at the end */
#define KEBAB_GPU_RESET_ROUNDS_CMD  0x10010000u   /* B's second command buffer and data */
#define KEBAB_GPU_RESET_ROUNDS_DATA 0x10110000u
#define KEBAB_GPU_RESET_UNMAPPED    0x20000000u   /* in no client's table here: C2's source */
#define KEBAB_GPU_RESET_WAIT_REF    0xa65a11e5u   /* A2 waits for this word; only the CPU writes it */
#define KEBAB_GPU_RESET_ROUND(n)    (0x5a000000u | (uint32_t)(n))
/* the words in each client's data object */
#define KEBAB_GPU_RESET_A1_WORD     0x00u
#define KEBAB_GPU_RESET_A2_WAIT     0x40u
#define KEBAB_GPU_RESET_A3_WORD     0x80u
#define KEBAB_GPU_RESET_B1_WORD     0x00u
#define KEBAB_GPU_RESET_B2_WORD     0x04u
#define KEBAB_GPU_RESET_C1_WORD     0x00u
#define KEBAB_GPU_RESET_C2_LAND     0x08u
#define KEBAB_GPU_RESET_C2_AFTER    0x0cu

/* the record's phase: how far it got */
enum {
	KGZ_EMPTY = 0, KGZ_CHECKED = 1, KGZ_RUNNING = 2,
	KGZ_BASELINE = 3,                   /* B1 and A1 */
	KGZ_RESET1 = 4,                     /* A2 hung, recovered, B2 ran */
	KGZ_TOLD = 5,                       /* A told, refused; A3 never written */
	KGZ_A_CLOSED = 6,                   /* A's objects and table freed */
	KGZ_RESET2 = 7,                     /* C2 faulted, recovered */
	KGZ_ROUNDS = 8,                     /* B's 1,000 */
	KGZ_CLOSED = 9,                     /* everyone closed, everything freed */
	KGZ_STOPPED = 10,                   /* the engine stopped, the interrupt closed */
	KGZ_DONE = 11,
};
/* why the run stopped */
enum {
	KGZR_NONE = 0, KGZR_STATE = 1, KGZR_ACCESS = 2, KGZR_TABLE = 3, KGZR_LEAVES = 4, KGZR_STEP = 5,
	KGZR_WORDS = 6, KGZR_CORE = 7, KGZR_RESETS = 8, KGZR_STOP = 9, KGZR_CLOSE = 10, KGZR_RECORD = 11,
	KGZR_REGISTER = 12,
};
/* why a recovery failed */
enum {
	KGZE_NONE = 0, KGZE_LIMIT = 1, KGZE_STOP = 2, KGZE_ACK = 3, KGZE_MASK = 4, KGZE_OFF_STATE = 5,
	KGZE_DOWN = 6, KGZE_FENCE = 7, KGZE_BLAME = 8, KGZE_UP = 9, KGZE_CHECK = 10, KGZE_SEQUENCE = 11,
	KGZE_START = 12,
};

/* One recovery */
struct kebab_gpu_reset_event {
	uint32_t verdict, by, guilty, done;         /* by: KGE_BY_*; guilty: the slot + 1, 0 none */
	uint32_t reason, error, lost, thread_error; /* reason: KGZE_*; lost: the guilty client's fences */
	uint32_t submitted, retired, fence, shadow; /* the engine's at the verdict; the fence page with GX off */
	uint32_t init_sequence, zap_end, apriv, mask_error;
	uint32_t gfsr, fsr_before, fsr_written, fsr_after;
	uint32_t down_reason, down_error, up_reason, up_error;
	uint64_t lost_first, lost_last;             /* the client's fence numbers */
	uint64_t ttbr0, far;                        /* bank 1's table through the recovery; the fault's address */
	uint64_t at_us, stop_us, down_us, up_us, total_us;
	uint32_t rbbm_irq, reserved;                 /* RBBM_INT_0_STATUS once masked (recorded) */
};

struct kebab_gpu_reset_detail {
	uint32_t magic, schema, bytes, result, phase, reason, failed_step, touched;
	uint32_t quarantined, resets, refused, calls;
	/* what each client was told (IOReturns), and the words its GPU work left */
	uint32_t a1_wait, a2_wait, a3_wait, a_faults;
	uint32_t a_late_submit, a_late_alloc, a1_word, a3_word;
	uint32_t a3_after_release, b1_word, b2_submit, b2_wait;
	uint32_t b2_word, b_faults, c1_word, c2_wait;
	uint32_t c_faults, c2_land, c2_after, b_faults_end;
	uint32_t rounds, rounds_bad, rounds_first_bad, rounds_value;
	uint32_t spaces_freed, bos_freed, bos_kept, installed_end;
	uint32_t rounds_waits, reserved[3];
	uint64_t fence_a1, fence_a2, fence_a3, fence_b1, fence_b2, fence_c1, fence_c2, fence_rounds;
	uint64_t b2_us, c2_us, rounds_us, elapsed_us;    /* B2's submission and C2's wait: through a recovery */
	struct kebab_gpu_reset_event event[KEBAB_GPU_RESET_MAX];
};

struct kebab_gpu_reset_observation {
	struct kebab_gpu_client_observation client; /* KGF1 (the engine) and KGC1 (the core), as GPUCLIENT's */
	struct kebab_gpu_reset_detail detail;       /* KGZ1 */
	struct kebab_gpu_gxoff_detail down;         /* KGX1: the last recovery's power-off */
	struct kebab_gpu_cycle_detail up;           /* KGY1: the last recovery's power-on */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_reset_event) == 176, "CAP58 event");
static_assert(sizeof(struct kebab_gpu_reset_detail) == 976, "CAP58 detail");
static_assert(sizeof(struct kebab_gpu_reset_observation) == 6904, "CAP58 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_reset_prepare(const struct kebab_gpu_cycle_gmu *gmu);
int kebab_a650_gpu_reset_snapshot(struct kebab_gpu_reset_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_RESET_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Reset.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_RESET_H
#define KEBAB_NATIVE_A650_RESET_H
/*
 * kebab 0064: stage 2 step 8, recovery in the driver (console GPURESET, once per boot, after GPUFAST;
 * GPUGXOFF, GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG, GPUCLIENT and GPUCYCLE must not have run, and it
 * takes their once flags). Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Cycle.h: it
 * runs the user client's core (KebabNativeA650Client.h) with recovery switched on (kuc_recover).
 *
 * The recovery (KGZRecover()), under the core's lock, in the call that takes the engine's verdict in:
 *   1. the engine's thread joined, the SPI off; bank 1's fault, if any, acknowledged as 0061's
 *      KGRAck() does (GFSR 0, only TF/PF/MULTI, its fault bits written back to CB1's FSR, which must
 *      then read without them); the RBBM mask 0 and its latch cleared through the full gate, the GIC
 *      until nothing is pending or active;
 *   2. 0062's power-off (KGXPowerOff()) from where the CP stopped, with GPUCYCLE's checks before it
 *      (GX on, the CM3 running) and its settle after;
 *   3. the fence page with the SQE halted and GX off: the fences up to it completed and stand; the
 *      rest after it, up to the last submitted, are the installed client's (the core drains the CP
 *      before every table switch) and are lost;
 *   4. 0063b's power-on to the secure exit (KGYUp()), the installed client's table left in bank 1;
 *   5. CP_APRIV_CNTL 0x6e and bank 1's TTBR0 as before, through the full gate; CP_ME_INIT's fence is
 *      the core's next fence number;
 *   6. the engine restarted from the secure exit's ring word and the next fence; then the guilty
 *      client is told: faults + 1, its context lost, its lost fences recorded.
 * A failure anywhere loses the GPU (the core blames the installed client, as in step 5) and the run
 * quarantines. At most KEBAB_GPU_RESET_MAX recoveries per run.
 *
 * Stores: those of 0062's power-off and 0063b's power-on (their allow-lists), GPUFENCE's (the mask,
 * the latch clear, CP_RB_WPTR), GPUCLIENT's core (client tables, TTBR0, TLBIASID, TLBSYNC), 0061's
 * CB1 FSR write (only after a fault), and the CPU's write of A2's awaited word (client memory).
 */
#include <kern/kebab_gpu_reset.h>

extern "C" int kebab_rpmh_gpu_cp_reset(KebabA650CpOwnerToken *, uint32_t *);

static kebab_gpu_reset_observation *kgz_observation;
static uint32_t kgz_once;
static int kgz_result = EAGAIN;
static uint64_t kgz_begin;

static int
KGZFail(kebab_gpu_reset_detail *z, uint32_t reason, int error)
{
    if (!z->reason) {
        z->reason = reason;
    }
    return error;
}

static int
KGZEvent(kebab_gpu_reset_event *e, uint32_t reason, int error)
{
    if (!e->reason) {
        e->reason = reason;
        e->error = (uint32_t)error;
    }
    return error;
}

/* Bank 1's fault acknowledged, if there is one (0061's KGRAck()) */
static int
KGZAck(kebab_gpu_reset_event *e)
{
    IOLockLock(kgf_lock);
    int error = KHO_VM_R32(&kvg_native.owner, 0x48, &e->gfsr);
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9058, &e->fsr_before);
    }
    const uint32_t bits = KFContextFaultBits(e->fsr_before);
    if (!error && (e->gfsr || (bits & ~(0x2u | 0x8u | 0x80000000u)))) {
        error = ENOTSUP;        /* a global fault, a stall (SS), or a kind 0061 does not acknowledge */
    }
    if (!error && bits) {
        e->fsr_written = bits;
        error = KGRFsrWrite(bits);
        if (!error) {
            error = KHO_VM_R32(&kvg_native.owner, 0x9058, &e->fsr_after);
        }
        if (!error && KFContextFaultBits(e->fsr_after)) {
            error = EIO;
        }
    }
    IOLockUnlock(kgf_lock);
    return error ? KGZEvent(e, KGZE_ACK, error) : 0;
}

/* The RBBM mask 0 and the latch cleared (the gate passes again), then the GIC until nothing is pending
 * or active; the handler's flag falls last (0058's order). The SPI is already off. */
static int
KGZMask(kebab_gpu_reset_event *e, kebab_gpu_fence_observation *r)
{
    IOLockLock(kgf_lock);
    int error = KGQWrite(KCP_RBBM_INT_0_MASK, 0);
    if (!error) {
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    }
    if (!error) {
        error = KGQSample(&r->final);
    }
    IOLockUnlock(kgf_lock);
    kebab_gpu_irq_gic g = {};
    int gic = KGQGic(&g);
    for (uint32_t polls = 0; !gic && (g.pending || g.active) && polls < KGQ_POLLS; ++polls) {
        IODelay(1);
        gic = KGQGic(&g);
    }
    r->final_gic = g;
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    kgf_mask_set = 0;
    e->mask_error = (uint32_t)error;
    e->rbbm_irq = r->final.rbbm_irq;   /* recorded only: the power-off resets the RBBM */
    if (!error) {
        error = gic;
    }
    if (!error && (g.enabled || g.pending || g.active || r->final.irq_mask)) {
        error = EIO;
    }
    return error ? KGZEvent(e, KGZE_MASK, error) : 0;
}

/* After the power-on: CP_APRIV_CNTL as GPUCP's table set it, bank 1's table as before */
static int
KGZCheckUp(kebab_gpu_reset_event *e)
{
    uint64_t live = 0;
    IOLockLock(kgf_lock);
    int error = KCPNativeGate(&kcp_native);
    if (!error) {
        e->apriv = KARReadGpu(KCP_CP_APRIV_CNTL);
        error = KVGNativeRead64(&kvg_native, 0x9020, &live);
    }
    IOLockUnlock(kgf_lock);
    const uint64_t want = kvg_space_ttbr0 ? kvg_space_ttbr0 : kuc_kernel_ttbr0;
    if (!error && (e->apriv != 0x6e || ((live ^ want) & (KG_PTE_PA | 0xffff000000000000ULL)) ||
        ((live ^ e->ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL)))) {
        error = EIO;
    }
    return error ? KGZEvent(e, KGZE_CHECK, error) : 0;
}

static void
KGZDetails(kebab_gpu_gxoff_detail *x, kebab_gpu_cycle_detail *y)
{
    memset(x, 0, sizeof(*x));
    x->magic = KEBAB_GPU_GXOFF_MAGIC;
    x->schema = KEBAB_GPU_GXOFF_SCHEMA;
    x->bytes = sizeof(*x);
    x->epoch = kcp_native.observation->receipt.epoch;
    memset(y, 0, sizeof(*y));
    y->magic = KEBAB_GPU_CYCLE_MAGIC;
    y->schema = KEBAB_GPU_CYCLE_SCHEMA;
    y->bytes = sizeof(*y);
    y->epoch = x->epoch;
}

/* Under kuc_lock, from KUCCheck(), with the engine's verdict set: 0 once the GPU runs again */
static int
KGZRecover(int verdict)
{
    auto *o = kgz_observation;
    auto *z = &o->detail;
    auto *r = &kuc_observation->run;
    if (z->resets >= KEBAB_GPU_RESET_MAX) {
        ++z->refused;
        return EBUSY;
    }
    auto *e = &z->event[z->resets++];
    memset(e, 0, sizeof(*e));
    const uint64_t begin = KGYNow();
    e->at_us = KGFNs(kgz_begin, begin) / 1000;
    e->verdict = (uint32_t)verdict;
    e->by = __atomic_load_n(&kgf_verdict_by, __ATOMIC_ACQUIRE);
    e->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    e->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    KUCSpace *guilty = kuc_installed;
    e->guilty = guilty ? guilty->slot + 1 : 0;
    uint64_t live = 0;

    /* 1. the engine's thread joined; the interrupt off; bank 1's fault acknowledged; the mask 0 */
    int error = KGFStop(r);
    e->thread_error = r->thread_error;
    e->far = kgf_fault.far;
    if (error) {
        return KGZEvent(e, KGZE_STOP, error);
    }
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    error = KGZAck(e);
    if (!error) {
        error = KGZMask(e, r);
    }
    if (!error) {
        IOLockLock(kgf_lock);
        error = KVGNativeRead64(&kvg_native, 0x9020, &live);
        IOLockUnlock(kgf_lock);
        e->ttbr0 = live;
        if (error) {
            KGZEvent(e, KGZE_CHECK, error);
        }
    }
    e->stop_us = KGYUs(begin);
    if (error) {
        return error;
    }

    /* 2. 0062's power-off, with GPUCYCLE's checks before it and its settle after */
    auto *x = &o->down;
    auto *y = &o->up;
    KGZDetails(x, y);
    KGXCx(x, &x->cx[KGX_CX_BEFORE], begin);
    const auto &c = x->cx[KGX_CX_BEFORE];
    if (!c.valid || (c.cm3_reset & 1u) || !(c.gx_gdscr & KGX_PWR_ON) || (c.gx_gdscr & KGX_SW_COLLAPSE) ||
        (c.sptprac & KGX_GX_OFF_BITS) || KGXGxGate(x)) {
        return KGZEvent(e, KGZE_OFF_STATE, EIO);
    }
    x->phase = KGX_HUNG;
    x->touched = 1;
    error = KGXPowerOff(x, begin);
    KGXCx(x, &x->cx[KGX_CX_END], begin);
    KGXSleepMs(KEBAB_GPU_GXOFF_SETTLE_MS);
    KGXCx(x, &x->cx[KGX_CX_SETTLED], begin);
    x->elapsed_us = e->down_us = KGYUs(begin);
    e->down_reason = x->reason;
    e->down_error = x->error;
    if (error) {
        return KGZEvent(e, KGZE_DOWN, error);
    }
    x->phase = KGX_DONE;

    /* 3. what completed stands; the rest was the installed client's */
    KGEFencePage(&e->fence, &e->shadow);
    if ((int32_t)(e->fence - e->retired) < 0 || (int32_t)(e->fence - e->submitted) > 0) {
        return KGZEvent(e, KGZE_FENCE, EIO);
    }
    e->lost = e->submitted - e->fence;
    if (e->submitted != (uint32_t)(kuc_next_fence - 1) || (e->lost && !guilty)) {
        return KGZEvent(e, KGZE_BLAME, EIO);
    }

    /* 4. 0063b's power-on, to the secure exit */
    y->touched = 1;
    error = KGYUp(y, begin);
    KGYCx(y, KGY_CX_END, begin);
    e->up_us = y->up_us;
    e->up_reason = y->reason;
    e->up_error = y->error;
    e->init_sequence = y->init_sequence;
    e->zap_end = y->zap_end;
    if (error) {
        return KGZEvent(e, KGZE_UP, error);
    }

    /* 5. the CP's privilege and bank 1's table as before; CP_ME_INIT took the next fence number */
    error = KGZCheckUp(e);
    if (error) {
        return error;
    }
    if (y->init_sequence != (uint32_t)kuc_next_fence) {
        return KGZEvent(e, KGZE_SEQUENCE, EIO);
    }

    /* 6. the engine again, from the secure exit */
    kgf_start = y->zap_end;
    kgf_first = y->init_sequence + 1;
    kgf_mask_set = kgf_wrap_kept = 0;
    r->thread_started = r->thread_stopped = r->thread_error = 0;
    error = KGFStart(r);
    if (error) {
        return KGZEvent(e, KGZE_START, error);
    }
    /* the guilty client told; the core's ring empty; CP_ME_INIT's number used */
    if (guilty && (e->lost || verdict == EFAULT)) {
        ++guilty->faults;
        guilty->lost = 1;
        if (e->lost) {
            guilty->lost_last = kuc_next_fence - 1;
            guilty->lost_first = kuc_next_fence - e->lost;
            e->lost_first = guilty->lost_first;
            e->lost_last = guilty->lost_last;
        }
    }
    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;
    ++kuc_next_fence;
    e->done = 1;
    e->total_us = KGYUs(begin);
    thread_wakeup((event_t)&kgf_retired);  /* waiters see the restart now, not at their next idle tick */
    return 0;
}

/* ---- GPURESET ---- */

static int
KGZStepFail(KUCScript *x, kebab_gpu_reset_detail *z, uint32_t reason)
{
    KUCStepFail(x, KGCR_STEP);
    if (!z->failed_step) {
        z->failed_step = x->step;
    }
    return KGZFail(z, reason, EIO);
}

/* One status call; the faults count */
static int
KGZFaults(KUCScript *x, unsigned conn, uint32_t *faults)
{
    kga_status st = {};
    KUC_EXPECT(conn, KGA_GET_STATUS, nullptr, 0, &st, sizeof(st), kIOReturnSuccess);
    *faults = (uint32_t)st.faults;
    return 0;
}

/* A wait whose result is recorded, whatever it is */
static uint32_t
KGZWait(KUCScript *x, unsigned conn, uint64_t fence, IOReturn want)
{
    const kga_wait w = {fence, 2000ull * NSEC_PER_MSEC};
    const IOReturn r = KGDCall(&x->conn[conn], KGA_WAIT_FENCE, &w, sizeof(w), nullptr, 0);
    KUCLog(x, conn, KGA_WAIT_FENCE, (uint32_t)r, r == want ? KGC_CALL_OK : 0);
    return (uint32_t)r;
}

/* A command buffer of `count` words at offset `at` of a client's command object, submitted */
static int
KGZSubmit(KUCScript *x, unsigned conn, uint64_t cmd, uint32_t base, uint32_t at, const uint32_t *words,
    uint32_t count, uint64_t *fence, IOReturn want = kIOReturnSuccess)
{
    KUCBo *b = KUCBoOf(x, conn, cmd);
    if (!b) {
        return KUCStepFail(x, KGCR_STEP);
    }
    KUCPutIb(b, at, words, count);
    const kga_submit_buffer one = {cmd, (uint64_t)base + at, count * 4ull};
    return KUCSubmit(x, conn, &one, 1, fence, want);
}

static void
KGZPutWord(KUCBo *b, uint32_t offset, uint32_t value)
{
    ((volatile uint32_t *)b->cpu)[offset / 4] = value;
    KGMClean(b->cpu, KUC_PAGE);
}

/* B and A first; A2 hangs; B2 behind it; recovery 1 */
static int
KGZFirst(KUCScript *x, kebab_gpu_reset_detail *z, uint64_t *h)
{
    enum { ACMD, ADATA, BCMD, BDATA };
    auto *d = &x->o->detail;
    uint32_t ib[8];
    x->step = 2;
    if (KUCAlloc(x, KUC_B, 16384, 0, &h[BCMD]) || KUCAlloc(x, KUC_B, 16384, 0, &h[BDATA]) ||
        KUCMapAt(x, KUC_B, h[BCMD], KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_B, h[BDATA], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_B1_WORD, KEBAB_GPU_CLIENT_MARK(3, 1));
    if (KGZSubmit(x, KUC_B, h[BCMD], KEBAB_GPU_CLIENT_CMD, 0, ib, 4, &z->fence_b1) ||
        KUCWait(x, KUC_B, z->fence_b1, kIOReturnSuccess)) {
        return EIO;
    }
    z->b1_word = KUCWord(KUCBoOf(x, KUC_B, h[BDATA]), KEBAB_GPU_RESET_B1_WORD);
    if (z->b1_word != KEBAB_GPU_CLIENT_MARK(3, 1)) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    x->step = 3;
    if (KUCAlloc(x, KUC_A, 16384, 0, &h[ACMD]) || KUCAlloc(x, KUC_A, 16384, 0, &h[ADATA]) ||
        KUCMapAt(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_A, h[ADATA], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_A1_WORD, KEBAB_GPU_CLIENT_MARK(2, 1));
    if (KGZSubmit(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 0, ib, 4, &z->fence_a1) ||
        KUCWait(x, KUC_A, z->fence_a1, kIOReturnSuccess)) {
        return EIO;
    }
    z->a1_word = KUCWord(KUCBoOf(x, KUC_A, h[ADATA]), KEBAB_GPU_RESET_A1_WORD);
    if (z->a1_word != KEBAB_GPU_CLIENT_MARK(2, 1) || z->resets) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    z->phase = KGZ_BASELINE;

    /* A2: CP_WAIT_REG_MEM on A's own word for a value only the CPU will write; A3 behind it */
    x->step = 4;
    ib[0] = KCPType7(0x3c, 6);
    ib[1] = 3u | (1u << 4);                     /* WRITE_EQ, POLL_MEMORY */
    ib[2] = KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_A2_WAIT;
    ib[3] = 0;
    ib[4] = KEBAB_GPU_RESET_WAIT_REF;
    ib[5] = 0xffffffffu;
    ib[6] = 16;
    if (KGZSubmit(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 0x100, ib, 7, &z->fence_a2)) {
        return EIO;
    }
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_A3_WORD, KEBAB_GPU_CLIENT_MARK(2, 3));
    if (KGZSubmit(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 0x200, ib, 4, &z->fence_a3)) {
        return EIO;
    }

    /* B2 needs B's table: its switch waits for A's work, the watchdog's verdict comes, recovery 1 */
    x->step = 5;
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_B2_WORD, KEBAB_GPU_CLIENT_MARK(3, 2));
    const uint64_t b2 = mach_absolute_time();
    if (KGZSubmit(x, KUC_B, h[BCMD], KEBAB_GPU_CLIENT_CMD, 0x100, ib, 4, &z->fence_b2)) {
        z->b2_submit = d->log_count ? d->log[d->log_count - 1].result : 0;
        return EIO;
    }
    z->b2_us = KGFNs(b2, mach_absolute_time()) / 1000;
    z->b2_wait = KGZWait(x, KUC_B, z->fence_b2, kIOReturnSuccess);
    z->b2_word = KUCWord(KUCBoOf(x, KUC_B, h[BDATA]), KEBAB_GPU_RESET_B2_WORD);
    if (z->b2_wait != (uint32_t)kIOReturnSuccess || z->b2_word != KEBAB_GPU_CLIENT_MARK(3, 2)) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    const auto &e = z->event[0];
    if (z->resets != 1 || !e.done || e.verdict != ETIMEDOUT || e.by != KGE_BY_WATCHDOG || e.guilty != 1 ||
        e.lost != 2 || e.lost_first != z->fence_a2 || e.lost_last != z->fence_a3 || e.fsr_written ||
        z->fence_b2 != z->fence_a3 + 2) {
        return KGZStepFail(x, z, KGZR_RESETS);
    }
    z->phase = KGZ_RESET1;

    /* A told: A1 stands, A2 and A3 lost, faults 1, its context gone; B untouched */
    x->step = 6;
    z->a1_wait = KGZWait(x, KUC_A, z->fence_a1, kIOReturnSuccess);
    z->a2_wait = KGZWait(x, KUC_A, z->fence_a2, kIOReturnIOError);
    z->a3_wait = KGZWait(x, KUC_A, z->fence_a3, kIOReturnIOError);
    if (KGZFaults(x, KUC_A, &z->a_faults) || KGZFaults(x, KUC_B, &z->b_faults)) {
        return EIO;
    }
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_A1_WORD, KEBAB_GPU_CLIENT_MARK(2, 4));
    if (KGZSubmit(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 0x300, ib, 4, nullptr, kIOReturnIOError)) {
        return EIO;
    }
    z->a_late_submit = kIOReturnIOError;
    const kga_bo_alloc a = {16384, 12, 0};
    kga_handle hh = {};
    KUC_EXPECT(KUC_A, KGA_BO_ALLOC, &a, sizeof(a), &hh, sizeof(hh), kIOReturnIOError);
    z->a_late_alloc = kIOReturnIOError;
    /* The CPU releases A2's wait: nothing comes back (the ring was rewritten by the power-on) */
    KUCBo *adata = KUCBoOf(x, KUC_A, h[ADATA]);
    z->a3_word = KUCWord(adata, KEBAB_GPU_RESET_A3_WORD);
    KGZPutWord(adata, KEBAB_GPU_RESET_A2_WAIT, KEBAB_GPU_RESET_WAIT_REF);
    IODelay(1000);
    z->a3_after_release = KUCWord(adata, KEBAB_GPU_RESET_A3_WORD);
    if (z->a1_wait != (uint32_t)kIOReturnSuccess || z->a2_wait != (uint32_t)kIOReturnIOError || z->a3_wait != (uint32_t)kIOReturnIOError ||
        z->a_faults != 1 || z->b_faults || z->a3_word || z->a3_after_release ||
        KUCWord(adata, KEBAB_GPU_RESET_A1_WORD) != KEBAB_GPU_CLIENT_MARK(2, 1)) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    z->phase = KGZ_TOLD;

    /* A frees and closes: its objects and table go (the GPU is there to make sure) */
    x->step = 7;
    const uint32_t freed = d->spaces_freed, bos = d->bos_freed;
    if (KUCFreeBo(x, KUC_A, h[ADATA]) || KUCFreeBo(x, KUC_A, h[ACMD])) {
        return EIO;
    }
    const IOReturn closed = KGDClose(&x->conn[KUC_A]);
    KUCLog(x, KUC_A, KUC_CLOSE, (uint32_t)closed, !closed ? KGC_CALL_OK : 0);
    if (closed || d->spaces_freed != freed + 1 || d->bos_freed != bos + 2 || d->bos_kept ||
        kuc_space[0].used || kuc_installed != &kuc_space[1]) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
    z->phase = KGZ_A_CLOSED;
    return 0;
}

/* C, in A's slot: C1, then C2's copy from an address C has not mapped; C's wait takes the verdict in */
static int
KGZSecond(KUCScript *x, kebab_gpu_reset_detail *z, uint64_t *h)
{
    enum { CCMD = 4, CDATA = 5 };
    uint32_t ib[12];
    x->step = 8;
    const IOReturn opened = KGDOpen(&x->conn[KUC_C], &kuc_core, KUC_LOOPBACK_TASK);
    KUCLog(x, KUC_C, 0, (uint32_t)opened, !opened ? KGC_CALL_OK : 0);
    if (opened || !kuc_space[0].used || kuc_space[0].lost || kuc_space[0].faults) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
    if (KUCAlloc(x, KUC_C, 16384, 0, &h[CCMD]) || KUCAlloc(x, KUC_C, 16384, 0, &h[CDATA]) ||
        KUCMapAt(x, KUC_C, h[CCMD], KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_C, h[CDATA], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_C1_WORD, KEBAB_GPU_CLIENT_MARK(1, 1));
    if (KGZSubmit(x, KUC_C, h[CCMD], KEBAB_GPU_CLIENT_CMD, 0, ib, 4, &z->fence_c1) ||
        KUCWait(x, KUC_C, z->fence_c1, kIOReturnSuccess)) {
        return EIO;
    }
    z->c1_word = KUCWord(KUCBoOf(x, KUC_C, h[CDATA]), KEBAB_GPU_RESET_C1_WORD);
    if (z->c1_word != KEBAB_GPU_CLIENT_MARK(1, 1)) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }

    x->step = 9;
    uint32_t n = 0;
    ib[n++] = KCPType7(0x73, 5);                        /* CP_MEM_TO_MEM */
    ib[n++] = 0;
    ib[n++] = KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_C2_LAND;
    ib[n++] = 0;
    ib[n++] = KEBAB_GPU_RESET_UNMAPPED;
    ib[n++] = 0;
    n += KUCWrite(ib + n, KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_C2_AFTER, KEBAB_GPU_CLIENT_MARK(1, 2));
    if (KGZSubmit(x, KUC_C, h[CCMD], KEBAB_GPU_CLIENT_CMD, 0x100, ib, n, &z->fence_c2)) {
        return EIO;
    }
    const uint64_t c2 = mach_absolute_time();
    z->c2_wait = KGZWait(x, KUC_C, z->fence_c2, kIOReturnIOError);
    z->c2_us = KGFNs(c2, mach_absolute_time()) / 1000;
    if (KGZFaults(x, KUC_C, &z->c_faults) || KGZFaults(x, KUC_B, &z->b_faults_end)) {
        return EIO;
    }
    const KUCBo *cdata = KUCBoOf(x, KUC_C, h[CDATA]);
    z->c2_land = KUCWord(cdata, KEBAB_GPU_RESET_C2_LAND);
    z->c2_after = KUCWord(cdata, KEBAB_GPU_RESET_C2_AFTER);
    const auto &e = z->event[1];
    if (z->c2_wait != (uint32_t)kIOReturnIOError || z->c_faults != 1 || z->b_faults_end || z->c2_land || z->c2_after) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    if (z->resets != 2 || !e.done || e.verdict != EFAULT || e.guilty != 1 || e.lost != 1 ||
        e.lost_first != z->fence_c2 || e.lost_last != z->fence_c2 || !(e.fsr_written & 0x2u) ||
        KFContextFaultBits(e.fsr_after) || (e.far & ~0xfffull) != KEBAB_GPU_RESET_UNMAPPED) {
        return KGZStepFail(x, z, KGZR_RESETS);
    }
    z->phase = KGZ_RESET2;
    return 0;
}

/* B's 1,000 submissions from a second command object, each writing its own word; then the closes */
static int
KGZRounds(KUCScript *x, kebab_gpu_reset_detail *z, uint64_t *h)
{
    enum { BCMD = 2, BDATA = 3, CCMD = 4, CDATA = 5, RCMD = 6, RDATA = 7 };
    auto *d = &x->o->detail;
    x->step = 10;
    if (KUCAlloc(x, KUC_B, 16384, 0, &h[RCMD]) || KUCAlloc(x, KUC_B, 16384, 0, &h[RDATA]) ||
        KUCMapAt(x, KUC_B, h[RCMD], KEBAB_GPU_RESET_ROUNDS_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_B, h[RDATA], KEBAB_GPU_RESET_ROUNDS_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    KUCBo *cmd = KUCBoOf(x, KUC_B, h[RCMD]);
    const KUCBo *data = KUCBoOf(x, KUC_B, h[RDATA]);
    static_assert(KEBAB_GPU_RESET_ROUNDS * 16 <= 16384, "one command object");
    for (uint32_t i = 0; i < KEBAB_GPU_RESET_ROUNDS; ++i) {
        uint32_t ib[4];
        KUCWrite(ib, KEBAB_GPU_RESET_ROUNDS_DATA + 4 * i, KEBAB_GPU_RESET_ROUND(i));
        for (uint32_t k = 0; k < 4; ++k) {
            ((volatile uint32_t *)cmd->cpu)[4 * i + k] = ib[k];
        }
    }
    KGMClean(cmd->cpu, 16384);
    const uint32_t waits = d->ring_waits;
    const uint64_t begin = mach_absolute_time();
    for (uint32_t i = 0; i < KEBAB_GPU_RESET_ROUNDS; ++i) {
        memset(&x->batch, 0, sizeof(x->batch));
        x->batch.buffer_count = 1;
        x->batch.buffers[0] = {h[RCMD], KEBAB_GPU_RESET_ROUNDS_CMD + 16ull * i, 16};
        kga_fence f = {};
        const IOReturn r = KGDCall(&x->conn[KUC_B], KGA_SUBMIT, &x->batch, sizeof(kga_submit), &f, sizeof(f));
        if (r) {
            KUCLog(x, KUC_B, KGA_SUBMIT, (uint32_t)r, 0);
            z->rounds = i;
            return KGZStepFail(x, z, KGZR_STEP);
        }
        z->fence_rounds = f.fence;
    }
    z->rounds = KEBAB_GPU_RESET_ROUNDS;
    if (KUCWait(x, KUC_B, z->fence_rounds, kIOReturnSuccess)) {
        return EIO;
    }
    z->rounds_us = KGFNs(begin, mach_absolute_time()) / 1000;
    z->rounds_waits = d->ring_waits - waits;
    KGMClean(data->cpu, 16384);
    for (uint32_t i = 0; i < KEBAB_GPU_RESET_ROUNDS; ++i) {
        const uint32_t v = ((const volatile uint32_t *)data->cpu)[i];
        if (v != KEBAB_GPU_RESET_ROUND(i)) {
            if (!z->rounds_bad++) {
                z->rounds_first_bad = i;
                z->rounds_value = v;
            }
        }
    }
    if (z->rounds_bad || z->resets != 2) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    z->phase = KGZ_ROUNDS;

    /* Everyone frees and closes: all tables and objects gone, the kernel's table back */
    x->step = 11;
    if (KUCFreeBo(x, KUC_B, h[RDATA]) || KUCFreeBo(x, KUC_B, h[RCMD]) || KUCFreeBo(x, KUC_B, h[BDATA]) ||
        KUCFreeBo(x, KUC_B, h[BCMD]) || KUCFreeBo(x, KUC_C, h[CDATA]) || KUCFreeBo(x, KUC_C, h[CCMD])) {
        return EIO;
    }
    static const unsigned closing[2] = {KUC_B, KUC_C};
    for (unsigned c : closing) {
        const IOReturn closed = KGDClose(&x->conn[c]);
        KUCLog(x, c, KUC_CLOSE, (uint32_t)closed, !closed ? KGC_CALL_OK : 0);
        if (closed) {
            return KGZStepFail(x, z, KGZR_CORE);
        }
    }
    z->spaces_freed = d->spaces_freed;
    z->bos_freed = d->bos_freed;
    z->bos_kept = d->bos_kept;
    z->installed_end = kuc_installed ? kuc_installed->slot + 1 : 0;
    if (d->spaces_freed != 3 || d->bos_freed != 8 || d->bos_kept || kuc_installed || kvg_space_ttbr0 ||
        kuc_grave || kuc_kept) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
    z->phase = KGZ_CLOSED;
    return 0;
}

static int
KGZScript(KUCScript *x, kebab_gpu_reset_detail *z)
{
    uint64_t h[8] = {};
    static const unsigned opening[2] = {KUC_A, KUC_B};    /* A in slot 0, B in slot 1 */
    x->step = 1;
    for (unsigned c : opening) {
        const IOReturn opened = KGDOpen(&x->conn[c], &kuc_core, KUC_LOOPBACK_TASK);
        KUCLog(x, c, 0, (uint32_t)opened, !opened ? KGC_CALL_OK : 0);
        if (opened) {
            return KGZStepFail(x, z, KGZR_STEP);
        }
    }
    int error = KGZFirst(x, z, h);
    if (!error) {
        error = KGZSecond(x, z, h);
    }
    if (!error) {
        error = KGZRounds(x, z, h);
    }
    return error;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_reset()), on the console thread */
extern "C" int kebab_a650_gpu_reset_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_reset_locked(uint32_t *touched)
{
    auto *o = kgz_observation;
    if (!touched || *touched || !o || !kgf_lock || !kuc_lock || !kgy_gmu || kuc_observation != &o->client) {
        return ENOTSUP;
    }
    auto *z = &o->detail;
    auto *r = &o->client.run;
    auto *d = &o->client.detail;
    if (__atomic_load_n(&kgz_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgx_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgy_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || kvg_space_ttbr0 || kuc_recover ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGZFail(z, KGZR_STATE, ENOTSUP);
    }
    d->registered = (uint32_t)KUCClassRegistered();
    if (!d->registered) {
        return KGZFail(z, KGZR_REGISTER, ENOENT);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate; the watchdog at 500 ms */
    kgf_start = KUC_START;
    kgf_first = KUC_FIRST;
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
    if (!error) {
        error = KCPNativeGate(&kcp_native);
    }
    if (!error) {
        d->apriv = KARReadGpu(KCP_CP_APRIV_CNTL);
        error = KHO_VM_R32(&kvg_native.owner, 0xc00, &d->s2cr0);
    }
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9000, &d->sctlr1);
    }
    if (error) {
        return KGZFail(z, KGZR_ACCESS, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KUC_START || i.rptr != KUC_START || i.shadow != KUC_START ||
        i.fence != KUC_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE) || d->apriv != 0x6e) {
        return KGZFail(z, KGZR_STATE, EIO);
    }
    error = KUCLeaves(d);
    if (error) {
        return KGZFail(z, error == EPERM ? KGZR_TABLE : KGZR_LEAVES, error);
    }
    uint64_t live = 0;
    error = KVGNativeRead64(&kvg_native, 0x9020, &live);
    if (error || ((live ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL)) ||
        ((kvg_engine.after.cb[1].ttbr0 ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        return KGZFail(z, KGZR_TABLE, error ? error : EEXIST);
    }
    auto *x = (KUCScript *)IOMalloc(sizeof(KUCScript));
    if (!x) {
        return KGZFail(z, KGZR_STATE, ENOMEM);
    }
    memset(x, 0, sizeof(*x));
    x->o = &o->client;
    d->phase = KGC_CHECKED;
    z->phase = KGZ_CHECKED;
    *touched = z->touched = d->touched = r->touched = 1;

    /* The core with recovery on, the engine */
    memset(kuc_space, 0, sizeof(kuc_space));
    kuc_installed = nullptr;
    kuc_grave = kuc_kept = nullptr;
    kuc_lost = kuc_blamed = 0;
    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;
    kuc_next_fence = KUC_FIRST;
    kgz_begin = begin;
    kuc_recover = KGZRecover;
    error = KGFStart(r);
    if (error) {
        KGZFail(z, KGZR_ACCESS, error);
    } else {
        __atomic_store_n(&kuc_live, 1, __ATOMIC_RELEASE);
        d->phase = KGC_RUNNING;
        z->phase = KGZ_RUNNING;
        error = KGZScript(x, z);
    }
    /* Whatever is still open closes; with the GPU there, what waits for a fence goes once it retires */
    x->step = 12;
    for (unsigned c = 0; c < 3; ++c) {
        if (x->conn[c].state == KGDC_OPEN) {
            const IOReturn closed = KGDClose(&x->conn[c]);
            KUCLog(x, c, KUC_CLOSE, (uint32_t)closed, !closed ? KGC_CALL_OK : 0);
        }
        d->calls += x->conn[c].calls;
        d->refused += x->conn[c].refused;
        d->probes += x->conn[c].probes;
        d->tunnelled += x->conn[c].tunnelled;
        KGDDestroy(&x->conn[c]);
    }
    IOLockLock(kuc_lock);
    if (!KUCCheck() && !KUCWaitSeq(__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE),
        (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC)) {
        KUCReap();
    }
    KUCCheck();
    IOLockUnlock(kuc_lock);
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        d->spaces_kept += kuc_space[slot].used;
    }
    __atomic_store_n(&kuc_live, 0, __ATOMIC_RELEASE);
    kuc_recover = nullptr;
    const int stop = KGFStop(r);
    if (!error && !stop) {
        d->phase = KGC_STOPPED;
    }
    d->fault = kgf_fault;
    d->verdict = __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    d->detected_by = __atomic_load_n(&kgf_verdict_by, __ATOMIC_ACQUIRE);
    d->lost = kuc_lost;
    const int close = KUCCloseIrq(&o->client);
    if (!error && stop) {
        error = KGZFail(z, KGZR_STOP, stop);
    }
    if (!error && close) {
        error = KGZFail(z, KGZR_CLOSE, close);
    }
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    d->submitted_at_end = r->submitted;
    d->retired_at_end = r->retired;
    r->end_wptr = kgf_wptr;
    r->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    r->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    r->elapsed_us = d->elapsed_us = z->elapsed_us = KGFNs(begin, mach_absolute_time()) / 1000;
    z->calls = d->calls;
    if (!z->failed_step && d->failed_step) {
        z->failed_step = d->failed_step;
        KGZFail(z, KGZR_STEP, EIO);
    }
    IOFree(x, sizeof(*x));
    if (!error) {
        /* The record: two recoveries, nothing lost for good, nothing kept, the CP idle and clean */
        const auto &f = r->final;
        if (z->resets != 2 || z->refused || d->lost || d->verdict || d->spaces_kept || d->bos_kept ||
            r->stray || !r->deliveries || r->submitted != r->retired || f.wptr != kgf_wptr || f.rptr != kgf_wptr ||
            f.shadow != kgf_wptr || f.fence != r->retired || (f.status & ~1u) || KGQFaulted(&f, 0) ||
            kvg_space_ttbr0) {
            error = KGZFail(z, KGZR_RECORD, EIO);
        }
    }
    if (!error) {
        d->phase = KGC_DONE;
        z->phase = KGZ_DONE;
    }
    return error;
}

extern "C" int
kebab_a650_gpu_reset_prepare(const kebab_gpu_cycle_gmu *gmu)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgz_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgz_result : EBUSY;
    }
    /* GPUCLIENT, GPUGXOFF and GPUCYCLE share what this runs: their once flags are taken too */
    uint32_t *const others[3] = {&kuc_once, &kgx_once, &kgy_once};
    bool claimed[3] = {};
    for (unsigned n = 0; n < 3; ++n) {
        expected = 0;
        claimed[n] = __atomic_compare_exchange_n(others[n], &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
    }
    auto *o = (kebab_gpu_reset_observation *)IOMalloc(sizeof(kebab_gpu_reset_observation));
    if (!kuc_lock) {
        kuc_lock = IOLockAlloc();
    }
    if (o) {
        memset(o, 0, sizeof(*o));
        KGFRecordInit(&o->client.run, KUC_FIRST);
        auto *d = &o->client.detail;
        d->magic = KEBAB_GPU_CLIENT_MAGIC;
        d->schema = KEBAB_GPU_CLIENT_SCHEMA;
        d->bytes = sizeof(*d);
        auto *z = &o->detail;
        z->magic = KEBAB_GPU_RESET_MAGIC;
        z->schema = KEBAB_GPU_RESET_SCHEMA;
        z->bytes = sizeof(*z);
        KGZDetails(&o->down, &o->up);
        kgz_observation = o;
        if (claimed[0]) {
            kuc_observation = &o->client;
        }
    }
    if (!o || !kgf_lock || !kuc_lock) {
        error = ENOMEM;
    } else if (!claimed[0] || !claimed[1] || !claimed[2]) {
        error = KGZFail(&o->detail, KGZR_STATE, EBUSY);
    } else if (PAGE_SIZE != KUC_CPU_PAGE) {
        error = ENOTSUP;
    } else if (!gmu || !gmu->irq_mask || !gmu->irq_rearm || !gmu->tcm_word || !gmu->hfi_read || !gmu->hfi_write ||
        !gmu->hfi_barrier) {
        error = EINVAL;
    } else {
        kgy_gmu = gmu;
        kgx_irq_mask = gmu->irq_mask;
        error = KGXMap();
        if (error) {
            KGZFail(&o->detail, KGZR_ACCESS, error);
        } else {
            uint32_t touched = 0;
            error = kebab_rpmh_gpu_cp_reset(&kcp_native.owner, &touched);
            o->detail.quarantined = o->client.detail.quarantined = o->client.run.quarantined = touched && error;
        }
        KGXUnmap();
        kgx_irq_mask = NULL;
        kgy_gmu = NULL;
    }
    if (o) {
        o->detail.result = o->client.detail.result = o->client.run.result = (uint32_t)error;
    }
    /* GPUCLIENT, GPUGXOFF, GPUCYCLE: GPURESET ran */
    int *const results[3] = {&kuc_result, &kgx_result, &kgy_result};
    for (unsigned n = 0; n < 3; ++n) {
        if (claimed[n]) {
            *results[n] = EALREADY;
            __atomic_store_n(others[n], 2, __ATOMIC_RELEASE);
        }
    }
    kgz_result = error;
    __atomic_store_n(&kgz_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_reset_snapshot(kebab_gpu_reset_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgz_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgz_observation) {
        return kgz_result;
    }
    memcpy(out, kgz_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_RESET_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('kebab 0062: 56 is GPUGXOFF; kebab 0063: 57 is GPUCYCLE */\n',
         'kebab 0062: 56 is GPUGXOFF; kebab 0063: 57 is GPUCYCLE; kebab 0064: 58 is GPURESET */\n'),
        ('        if(cmd.c || cmd.a<1 || cmd.a>57)err=22;', '        if(cmd.c || cmd.a<1 || cmd.a>58)err=22;'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_cycle.h \\\n', '\tkebab_gpu_cycle.h \\\n\tkebab_gpu_reset.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Cycle.h"        /* kebab 0063 */\n',
         '#include "KebabNativeA650Cycle.h"        /* kebab 0063 */\n'
         '#include "KebabNativeA650Reset.h"        /* kebab 0064 */\n'),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        (" * A fault, a hang or any GPU error ends the GPU for the boot (recovery is step 7): it is blamed on\n * the client whose table was installed, as all work since a switch is that client's, and nothing\n * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside\n * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.\n",
         " * A fault, a hang or any GPU error ends the GPU for the boot (recovery is step 7): it is blamed on\n * the client whose table was installed, as all work since a switch is that client's, and nothing\n * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside\n * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.\n *\n * kebab 0064 (stage 2 step 8): with recovery on (kuc_recover, GPURESET only), the call that takes the\n * verdict in recovers (KebabNativeA650Reset.h: the GPU power-cycled, the engine restarted) instead,\n * and only the installed client's context is lost: faults + 1, its unretired fences lost, its later\n * submissions and mappings refused with ENXIO, waits on its lost fences too. A step that met the\n * verdict (the switch's drain, the ring's room, the submission) runs once more after the recovery.\n * A recovery that fails loses the GPU as before.\n"),
        ('    uint32_t used, slot, asid, closing, chunks, pages_used, bos, reserved;\n    void *task;\n    volatile uint64_t *root;\n    uint64_t root_pa, ttbr0, faults, last_fence, close_fence;\n',
         '    uint32_t used, slot, asid, closing, chunks, pages_used, bos, lost;  /* kebab 0064: lost, its context */\n    void *task;\n    volatile uint64_t *root;\n    uint64_t root_pa, ttbr0, faults, last_fence, close_fence;\n    uint64_t lost_first, lost_last;     /* kebab 0064: the fences a recovery lost */\n'),
        ('static uint32_t kuc_ring_head, kuc_ring_count, kuc_ring_words;\nstatic uint32_t kuc_words[KUC_WORDS_MAX];\n',
         "static uint32_t kuc_ring_head, kuc_ring_count, kuc_ring_words;\nstatic uint32_t kuc_words[KUC_WORDS_MAX];\n/* kebab 0064: recovery (KebabNativeA650Reset.h), on only in GPURESET: under kuc_lock, with the engine's\n * verdict set; 0 once the GPU runs again (the guilty space told), otherwise the GPU is lost */\nstatic int (*kuc_recover)(int verdict);\n"),
        ("/* Under kuc_lock: the engine's verdict taken in; ENXIO once the GPU is lost */\nstatic int\nKUCCheck(void)\n{\n    const int verdict = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);\n    if (verdict) {\n        KUCLose(verdict);\n    }\n    return kuc_lost ? ENXIO : 0;\n}\n",
         "/* Under kuc_lock: the engine's verdict taken in; ENXIO once the GPU is lost. kebab 0064: with recovery\n * on, recovered from instead; a recovery that fails loses the GPU. */\nstatic int\nKUCCheck(void)\n{\n    const int verdict = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);\n    if (verdict && kuc_recover && !kuc_lost) {\n        const int error = kuc_recover(verdict);\n        if (error) {\n            KUCLose(error);\n        }\n    } else if (verdict) {\n        KUCLose(verdict);\n    }\n    return kuc_lost ? ENXIO : 0;\n}\n\n/* kebab 0064: under kuc_lock, after a step failed: 0 if there was a verdict to recover from and the GPU\n * runs again, so the step may run once more */\nstatic int\nKUCRecovered(void)\n{\n    if (!kuc_recover || kuc_lost || !__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE)) {\n        return EIO;\n    }\n    return KUCCheck();\n}\n\n/* kebab 0064: a fence of space s that a recovery lost */\nstatic bool\nKUCFenceLost(const KUCSpace *s, uint64_t fence)\n{\n    return s->lost && s->lost_last && fence >= s->lost_first && fence <= s->lost_last;\n}\n"),
        ('    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE) || !s) {\n        return ENODEV;\n    }\n    return s->used && !s->closing ? 0 : EINVAL;\n}\n',
         '    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE) || !s) {\n        return ENODEV;\n    }\n    if (!s->used || s->closing) {\n        return EINVAL;\n    }\n    return s->lost ? ENXIO : 0;         /* kebab 0064: its context lost in a recovery */\n}\n'),
        ('    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n    if (!error) {\n        KUCReap();\n        error = KUCCheck();\n    }\n    if (!error && kuc_installed != s) {\n        error = KUCSwitch(s);\n        if (error) {\n            KUCLose(error);\n            error = ENXIO;\n        }\n    }\n    uint32_t n = 0;\n    if (!error) {\n        kuc_words[n++] = KCPType7(0x46, 1);                     /* CP_EVENT_WRITE CACHE_INVALIDATE */\n        kuc_words[n++] = KUC_CACHE_INVALIDATE;\n        for (uint32_t i = 0; i < count; ++i) {\n            kuc_words[n++] = KCPType7(0x3f, 3);                 /* CP_INDIRECT_BUFFER */\n            kuc_words[n++] = (uint32_t)iova[i];\n            kuc_words[n++] = (uint32_t)(iova[i] >> 32);\n            kuc_words[n++] = dwords[i];\n        }\n        error = KUCRoom(n + KEBAB_GPU_FENCE_WORDS);\n        if (error) {\n            KUCLose(error);\n            error = ENXIO;\n        }\n    }\n    if (!error) {\n        const uint32_t seq = (uint32_t)kuc_next_fence;\n        KCPFenceWords(kuc_words + n, seq);\n        n += KEBAB_GPU_FENCE_WORDS;\n        uint64_t at = 0;\n        error = KGFSubmitWords(&kuc_observation->run, kuc_words, n, seq, &at);\n        if (error) {\n            KUCLose(error);\n            error = ENXIO;\n        } else {\n            const uint32_t slot = (kuc_ring_head + kuc_ring_count) % KUC_INFLIGHT;\n            kuc_ring[slot].seq = seq;\n            kuc_ring[slot].words = n;\n            ++kuc_ring_count;\n            kuc_ring_words += n;\n            if (kuc_ring_count > d->inflight_max) {\n                d->inflight_max = kuc_ring_count;\n            }\n            *fence = kuc_next_fence++;\n            s->last_fence = *fence;\n            ++d->submissions;\n        }\n    }\n    IOLockUnlock(kuc_lock);\n    return error;\n}\n\n',
         "    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n    if (!error) {\n        KUCReap();\n        error = KUCCheck();\n    }\n    if (!error) {\n        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */\n    }\n    uint32_t n = 0;\n    if (!error) {\n        kuc_words[n++] = KCPType7(0x46, 1);                     /* CP_EVENT_WRITE CACHE_INVALIDATE */\n        kuc_words[n++] = KUC_CACHE_INVALIDATE;\n        for (uint32_t i = 0; i < count; ++i) {\n            kuc_words[n++] = KCPType7(0x3f, 3);                 /* CP_INDIRECT_BUFFER */\n            kuc_words[n++] = (uint32_t)iova[i];\n            kuc_words[n++] = (uint32_t)(iova[i] >> 32);\n            kuc_words[n++] = dwords[i];\n        }\n    }\n    /* The switch, the ring's room, the submission. kebab 0064: a verdict met on the way (the switch's\n     * drain waits for the installed client's work) is recovered from, then the steps run once more; if\n     * the work lost was this space's, its context is (ENXIO). Any other failure loses the GPU. */\n    for (uint32_t tries = 0; !error; ++tries) {\n        if (kuc_installed != s) {\n            error = KUCSwitch(s);\n        }\n        if (!error) {\n            error = KUCRoom(n + KEBAB_GPU_FENCE_WORDS);\n        }\n        const uint32_t seq = (uint32_t)kuc_next_fence;\n        if (!error) {\n            KCPFenceWords(kuc_words + n, seq);\n            uint64_t at = 0;\n            error = KGFSubmitWords(&kuc_observation->run, kuc_words, n + KEBAB_GPU_FENCE_WORDS, seq, &at);\n        }\n        if (!error) {\n            const uint32_t slot = (kuc_ring_head + kuc_ring_count) % KUC_INFLIGHT;\n            kuc_ring[slot].seq = seq;\n            kuc_ring[slot].words = n + KEBAB_GPU_FENCE_WORDS;\n            ++kuc_ring_count;\n            kuc_ring_words += n + KEBAB_GPU_FENCE_WORDS;\n            if (kuc_ring_count > d->inflight_max) {\n                d->inflight_max = kuc_ring_count;\n            }\n            *fence = kuc_next_fence++;\n            s->last_fence = *fence;\n            ++d->submissions;\n            break;\n        }\n        if (!tries && !KUCRecovered()) {\n            error = KUCUsable(s);\n            continue;\n        }\n        KUCLose(error);\n        error = ENXIO;\n    }\n    IOLockUnlock(kuc_lock);\n    return error;\n}\n\n"),
        ('static int\nKUCWaitOp(void *, void *space, uint64_t fence, uint64_t timeout_ns)\n{\n    auto *s = (KUCSpace *)space;\n    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE)) {\n        return ENODEV;\n    }\n    if (!s || !fence || fence > s->last_fence) {\n        return EINVAL;\n    }\n    const uint64_t limit = 60ull * 1000 * NSEC_PER_MSEC;\n    const int error = KUCWaitSeq((uint32_t)fence, timeout_ns < limit ? timeout_ns : limit);\n    if (error == ENXIO) {\n        IOLockLock(kuc_lock);\n        KUCCheck();\n        IOLockUnlock(kuc_lock);\n    }\n    return error;\n}\n\n',
         "static int\nKUCWaitOp(void *, void *space, uint64_t fence, uint64_t timeout_ns)\n{\n    auto *s = (KUCSpace *)space;\n    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE)) {\n        return ENODEV;\n    }\n    if (!s || !fence || fence > s->last_fence) {\n        return EINVAL;\n    }\n    const uint64_t limit = 60ull * 1000 * NSEC_PER_MSEC;\n    const uint64_t total = timeout_ns < limit ? timeout_ns : limit, begin = mach_absolute_time();\n    for (;;) {\n        const uint64_t spent = KGFNs(begin, mach_absolute_time());\n        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0);\n        if (error == ETIMEDOUT || (!error && !kuc_recover)) {\n            return error;\n        }\n        /* The verdict taken in (kebab 0064: recovered from, with recovery on); a fence a recovery lost\n         * means this space's context is lost */\n        IOLockLock(kuc_lock);\n        if (error) {\n            KUCCheck();\n        }\n        const bool lost = kuc_lost || KUCFenceLost(s, fence);\n        IOLockUnlock(kuc_lock);\n        if (lost || !error) {\n            return lost ? ENXIO : 0;\n        }\n        /* recovered, and this fence was not lost: it has retired, as the wait will now say */\n    }\n}\n\n"),
        ('    kuc_lost = kuc_blamed = 0;\n    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;\n    kuc_next_fence = KUC_FIRST;\n    error = KGFStart(r);\n',
         "    kuc_lost = kuc_blamed = 0;\n    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;\n    kuc_next_fence = KUC_FIRST;\n    kuc_recover = nullptr;              /* kebab 0064: GPUCLIENT keeps step 5's rule */\n    error = KGFStart(r);\n"),
        ('align_log2 > 24) {\n        return EINVAL;\n    }\n    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n',
         'align_log2 > 24) {\n        return EINVAL;\n    }\n    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n    if (!error) {\n        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */\n    }\n'),
        ('bytes > (1ull << KGA_MAX_BO_SHIFT)) {\n        return EINVAL;\n    }\n    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n',
         'bytes > (1ull << KGA_MAX_BO_SHIFT)) {\n        return EINVAL;\n    }\n    IOLockLock(kuc_lock);\n    int error = KUCUsable(s);\n    if (!error) {\n        error = KUCCheck();\n    }\n    if (!error) {\n        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */\n    }\n'),
        ('    if (!error) {\n        error = KUCCheck();\n    }\n    for (uint32_t i = 0; !error && i < b->pages; ++i) {',
         '    if (!error) {\n        error = KUCCheck();\n    }\n    if (!error) {\n        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */\n    }\n    for (uint32_t i = 0; !error && i < b->pages; ++i) {'),
    ],
    'iokit/Kernel/arm/KebabNativeA650Cycle.h': [
        ("/* The power-on, from where 0062's power-off left GX */\nstatic int\nKGYPowerOn(kebab_gpu_cycle_observation *o, uint64_t begin)\n{\n    auto *d = &o->detail;\n    const uint64_t up = KGYNow();\n    int error = KGYOff(d, begin);\n    d->off_us = KGYUs(begin);\n    if (!error) {\n        error = KGYTcm(d);\n    }\n    if (!error) {\n        error = KGYIrq(d);\n    }\n    if (!error) {\n        error = KGYFirmware(d, begin);\n    }\n    if (!error) {\n        error = KGYHfi(d, begin);\n    }\n    if (!error) {\n        error = KGYOob(d, begin);\n    }\n    if (!error) {\n        error = KGYGxCheck(d);\n    }\n    if (!error) {\n        error = KGYHw(d);\n    }\n    if (!error) {\n        IOLockLock(kgf_lock);\n        error = KGYStart(d);\n        IOLockUnlock(kgf_lock);\n    }\n    if (!error) {\n        error = KGYInit(d);\n    }\n    if (!error) {\n        error = KGYSecure(d);\n    }\n    d->up_us = KGYUs(up);\n    if (!error) {\n        KGYCx(d, KGY_CX_CP, begin);\n        error = KGYFinal(o);\n    }\n    if (!error) {\n        error = KGYDead(d);\n    }\n    return error;\n}\n\n",
         "/* The power-on, from where 0062's power-off left GX, to the secure exit (steps 1 to 10). kebab 0064: the\n * driver's recovery (KebabNativeA650Reset.h) runs this part alone. */\nstatic int\nKGYUp(kebab_gpu_cycle_detail *d, uint64_t begin)\n{\n    const uint64_t up = KGYNow();\n    int error = KGYOff(d, begin);\n    d->off_us = KGYUs(begin);\n    if (!error) {\n        error = KGYTcm(d);\n    }\n    if (!error) {\n        error = KGYIrq(d);\n    }\n    if (!error) {\n        error = KGYFirmware(d, begin);\n    }\n    if (!error) {\n        error = KGYHfi(d, begin);\n    }\n    if (!error) {\n        error = KGYOob(d, begin);\n    }\n    if (!error) {\n        error = KGYGxCheck(d);\n    }\n    if (!error) {\n        error = KGYHw(d);\n    }\n    if (!error) {\n        IOLockLock(kgf_lock);\n        error = KGYStart(d);\n        IOLockUnlock(kgf_lock);\n    }\n    if (!error) {\n        error = KGYInit(d);\n    }\n    if (!error) {\n        error = KGYSecure(d);\n    }\n    d->up_us = KGYUs(up);\n    if (!error) {\n        KGYCx(d, KGY_CX_CP, begin);\n    }\n    return error;\n}\n\n/* The power-on, then GPUFENCE's whole work and the abandoned wait's check */\nstatic int\nKGYPowerOn(kebab_gpu_cycle_observation *o, uint64_t begin)\n{\n    auto *d = &o->detail;\n    int error = KGYUp(d, begin);\n    if (!error) {\n        error = KGYFinal(o);\n    }\n    if (!error) {\n        error = KGYDead(d);\n    }\n    return error;\n}\n\n"),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_cycle_locked);
}
''', '''    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_cycle_locked);
}
/* kebab 0064: GPURESET, on the CP GPUFAST left: the same lock and CP checks. The user client's core
 * with recovery on (KebabNativeA650Reset.h); quarantined only on a failure once the GPU was touched. */
extern int kebab_a650_gpu_reset_locked(uint32_t *);
int kebab_rpmh_gpu_cp_reset(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_reset(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_reset_locked);
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_CYCLE 122u         /* kebab 0063 */\nextern void kebab_a650_gpu_cycle_hold_prepare(void);\n',
         '#define UD_GPU_CYCLE 122u         /* kebab 0063 */\nextern void kebab_a650_gpu_cycle_hold_prepare(void);\n'
         '#define UD_GPU_RESET 123u         /* kebab 0064 */\n'
         'extern void kebab_a650_gpu_reset_hold_prepare(void);\n'),
        ('    if(received==9 && !memcmp(buf,"GPUCYCLE\\n",9))return UD_GPU_CYCLE;          /* kebab 0063 */\n',
         '    if(received==9 && !memcmp(buf,"GPUCYCLE\\n",9))return UD_GPU_CYCLE;          /* kebab 0063 */\n'
         '    if(received==9 && !memcmp(buf,"GPURESET\\n",9))return UD_GPU_RESET;          /* kebab 0064 */\n'),
        ('\tcase UD_GPU_CYCLE:                                       /* kebab 0063 */\n',
         '\tcase UD_GPU_CYCLE:                                       /* kebab 0063 */\n'
         '\tcase UD_GPU_RESET:                                       /* kebab 0064 */\n'),
        ('\t} else if (command == UD_GPU_CYCLE) {        /* kebab 0063 */\n\t\tkebab_a650_gpu_cycle_hold_prepare();\n',
         '\t} else if (command == UD_GPU_CYCLE) {        /* kebab 0063 */\n\t\tkebab_a650_gpu_cycle_hold_prepare();\n'
         '\t} else if (command == UD_GPU_RESET) {        /* kebab 0064 */\n'
         '\t\tkebab_a650_gpu_reset_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('''        printf("KEBAB GPUCYCLE: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
''', '''        printf("KEBAB GPUCYCLE: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0064: GPURESET. It borrows GPUCYCLE's GMU side (kebab_a650_gpu_cycle_gmu above: the GMU
 * interrupt's owner and the GMU backing), then reports the core, each recovery and the clients; the
 * whole record is capture source 58. */
#include <kern/kebab_gpu_reset.h>
extern "C" void kebab_a650_gpu_reset_hold_prepare(void);
extern "C" void
kebab_a650_gpu_reset_hold_prepare(void)
{
    const int result = kebab_a650_gpu_reset_prepare(&kebab_a650_gpu_cycle_gmu);
    auto *o = (kebab_gpu_reset_observation *)IOMalloc(sizeof(kebab_gpu_reset_observation));
    if (o && !kebab_a650_gpu_reset_snapshot(o) && o->detail.magic == KEBAB_GPU_RESET_MAGIC) {
        const auto *z = &o->detail;
        const auto *d = &o->client.detail;
        const auto *r = &o->client.run;
        printf("KEBAB GPURESET: checks; registered=%u apriv=%#x s2cr0=%#x sctlr1=%#x table_error=%u sqe_pages=%u\\n",
            d->registered, d->apriv, d->s2cr0, d->sctlr1, d->table_error, d->sqe_pages);
        for (unsigned n = 0; n < z->resets && n < KEBAB_GPU_RESET_MAX; ++n) {
            const auto *e = &z->event[n];
            printf("KEBAB GPURESET: reset %u; done=%u reason=%u error=%u verdict=%u by=%u guilty=%u lost=%u "
                "fences=%llu..%llu engine=%u,%u page=%u,%u thread=%u mask=%u,%#x gfsr=%#x fsr=%#x,%#x,%#x far=%#llx\\n",
                n + 1, e->done, e->reason, e->error, e->verdict, e->by, e->guilty, e->lost,
                (unsigned long long)e->lost_first, (unsigned long long)e->lost_last, e->submitted, e->retired,
                e->fence, e->shadow, e->thread_error, e->mask_error, e->rbbm_irq, e->gfsr, e->fsr_before, e->fsr_written,
                e->fsr_after, (unsigned long long)e->far);
            printf("KEBAB GPURESET: reset %u times; at_us=%llu stop_us=%llu down=%u,%u down_us=%llu up=%u,%u "
                "up_us=%llu init=%u zap_end=%u apriv=%#x total_us=%llu\\n", n + 1, (unsigned long long)e->at_us,
                (unsigned long long)e->stop_us, e->down_reason, e->down_error, (unsigned long long)e->down_us,
                e->up_reason, e->up_error, (unsigned long long)e->up_us, e->init_sequence, e->zap_end, e->apriv,
                (unsigned long long)e->total_us);
        }
        const auto *x = &o->down;
        const auto *y = &o->up;
        if (z->resets) {
            printf("KEBAB GPURESET: last down; phase=%u reason=%u error=%u gdscr=%#x,%#x cfg=%#x gdsc_us=%llu "
                "misc=%#x,%#x ack=%#x,%#x,%#x tcs_timeouts=%u us=%llu\\n", x->phase, x->reason, x->error,
                x->gdscr_before, x->gdscr_written, x->gdsc_cfg, (unsigned long long)x->gdsc_us, x->misc_before,
                x->misc_readback, x->ack_last[0], x->ack_last[1], x->ack_last[2], x->tcs_timeouts,
                (unsigned long long)x->elapsed_us);
            printf("KEBAB GPURESET: last up; phase=%u reason=%u error=%u sleep=%#x,%#x polls=%u rscc=%#x polls=%u "
                "fw=%#x polls=%u hfi=%#x version=%#x oob=%#x polls=%u gdscr=%#x misc=%#x tcm_bad=%u init=%u,%u "
                "zap=%u,%u up_us=%llu\\n", y->phase, y->reason, y->error, y->rsc_status_before, y->rsc_status_asleep,
                y->sleep_polls, y->rscc_ack, y->rscc_polls, y->fw_init_result, y->fw_init_polls, y->hfi_status,
                y->returned_version, y->oob_info_ack, y->oob_polls, y->up_gdscr, y->up_misc, y->tcm_mismatches,
                y->init_sequence, y->init_polls, y->zap_value, y->zap_polls, (unsigned long long)y->up_us);
        }
        printf("KEBAB GPURESET: a; waits=%#x,%#x,%#x faults=%u late=%#x,%#x words=%#x,%#x,%#x fences=%llu,%llu,%llu\\n",
            z->a1_wait, z->a2_wait, z->a3_wait, z->a_faults, z->a_late_submit, z->a_late_alloc, z->a1_word,
            z->a3_word, z->a3_after_release, (unsigned long long)z->fence_a1, (unsigned long long)z->fence_a2,
            (unsigned long long)z->fence_a3);
        printf("KEBAB GPURESET: b; words=%#x,%#x b2=%#x,%#x b2_us=%llu faults=%u,%u fences=%llu,%llu rounds=%u "
            "bad=%u first_bad=%u,%#x ring_waits=%u rounds_us=%llu last=%llu\\n", z->b1_word, z->b2_word, z->b2_submit,
            z->b2_wait, (unsigned long long)z->b2_us, z->b_faults, z->b_faults_end, (unsigned long long)z->fence_b1,
            (unsigned long long)z->fence_b2, z->rounds, z->rounds_bad, z->rounds_first_bad, z->rounds_value,
            z->rounds_waits, (unsigned long long)z->rounds_us, (unsigned long long)z->fence_rounds);
        printf("KEBAB GPURESET: c; word=%#x c2_wait=%#x c2_us=%llu faults=%u land=%#x after=%#x fences=%llu,%llu\\n",
            z->c1_word, z->c2_wait, (unsigned long long)z->c2_us, z->c_faults, z->c2_land, z->c2_after,
            (unsigned long long)z->fence_c1, (unsigned long long)z->fence_c2);
        printf("KEBAB GPURESET: core; spaces=%u/%u/%u switches=%u tlbi=%u bos=%u/%u/%u pages=%u/%u tables=%u "
            "deferred=%u submissions=%u ring_waits=%u inflight=%u installed_end=%u calls=%u refused=%u\\n",
            d->spaces_opened, d->spaces_freed, d->spaces_kept, d->switches, d->tlbi, d->bos_allocated, d->bos_freed,
            d->bos_kept, d->pages_mapped, d->pages_unmapped, d->table_pages, d->deferred, d->submissions,
            d->ring_waits, d->inflight_max, z->installed_end, d->calls, d->refused);
        printf("KEBAB GPURESET: close; mask_error=%u mask_restored=%u spi_disabled=%u thread=%u,%u,%u deliveries=%u "
            "stray=%u idle_wakeups=%u verdict=%u lost=%u retired=%llu submitted=%llu wptr=%u\\n", d->mask_error,
            r->mask_restored, r->spi_disabled, r->thread_started, r->thread_stopped, r->thread_error, r->deliveries,
            r->stray, r->idle_wakeups, d->verdict, d->lost, (unsigned long long)d->retired_at_end,
            (unsigned long long)d->submitted_at_end, r->end_wptr);
        printf("KEBAB GPURESET: end; result=%d; phase=%u reason=%u step=%u client=%u,%u,%u touched=%u quarantined=%u "
            "resets=%u refused=%u elapsed_us=%llu\\n", result, z->phase, z->reason, z->failed_step, d->phase, d->reason,
            d->failed_step, z->touched, z->quarantined, z->resets, z->refused, (unsigned long long)z->elapsed_us);
    } else {
        printf("KEBAB GPURESET: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
'''),
        ('''    if(source==57) {        /* kebab 0063: GPUCYCLE */
''', '''    if(source==58) {        /* kebab 0064: GPURESET */
        if(argument)return 22;
        auto *data=(kebab_gpu_reset_observation *)IOMalloc(sizeof(kebab_gpu_reset_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_reset_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=58;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==57) {        /* kebab 0063: GPUCYCLE */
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
        if 'kebab 0064' in text or 'kebab_gpu_reset.h' in text:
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
