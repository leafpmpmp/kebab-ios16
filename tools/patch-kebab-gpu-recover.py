#!/usr/bin/env python3
"""Recovery by CP restart: stage 2 step 7 (kebab 0061).

Console GPURECOVER (120), once per boot, after GPUFAST, before GPUSPACE, GPUFAULT, GPUHANG and
GPUCLIENT (each of which ends the GPU or moves the ring). On GPUFENCE's engine with GPUFAST's cheap
gate, three rounds: 8 fences (the first behind a call that writes a proof word), then GPUFAULT's
batch whose call hangs (round 1), reads 0x20000000 (round 2) or writes there (round 3), and the
0058 verdict. Then recovery, with no reset, power cycle or TrustZone call:
  - the driver thread stopped and the interrupt closed;
  - after a fault, bank 1's fault bits written back to its FSR (write-1-to-clear; only a translation
    or permission fault, no global fault, no stall), then the RBBM mask 0 and the latch cleared;
  - CP_SQE_CNTL 0 until RBBM_STATUS is idle; then the bad call and the whole ring CP_NOPs; the ring
    registers written again with GPUCP's values; CP_RB_WPTR set to the read pointer the CP reports;
    CP_ME_INIT (GPUCP's words) and a fence there; CP_SQE_CNTL 1; CP_RB_WPTR past them; awaited.
After round 3 the engine runs GPUFENCE's 10,000 fences from there and stops as GPUFAST does; then
round 1's wait word gets its value and the abandoned wait must not come back. A recovered GPU is left
running, not quarantined; a failure once touched quarantines the CP.

While the boot chain runs, GPURECOVER is refused like the other GPU commands. The record is capture
source 55 (four KGF1 engine records, then KGR1; 8,256 B); the capture protocol's last source becomes 55.

usage: patch-kebab-gpu-recover.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_recover.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0061: GPURECOVER's record (capture source 55). Stage 2 step 7: recovery by CP restart,
 * without a reset or a power cycle, on GPUFENCE's engine with GPUFAST's cheap gate, from where
 * GPUFAST left the CP (ring word 215, fence 20,009). Three rounds:
 *
 *   - 8 fences, each retired before the next; the first behind a call that writes the round's
 *     proof word (the path works, and after a restart works again);
 *   - GPUFAULT's batch (a call into region 4, its fence, 3 more fences, one WPTR store) whose call
 *     waits for a word nothing writes (round 1, a hang), copies from 0x20000000 (round 2, a faulted
 *     read) or writes there (round 3, a faulted write), then writes its after word;
 *   - the verdict as in 0058 (the watchdog at 500 ms, or a refusing gate classified);
 *   - recovery: the driver thread stopped and the interrupt closed; after a fault, bank 1's fault
 *     bits written back to its FSR (write-1-to-clear) and the interrupt closed again; then the CP
 *     restarted: CP_SQE_CNTL 0 until RBBM_STATUS is idle, the bad call and the whole ring CP_NOPs,
 *     the ring registers written again with GPUCP's values, CP_RB_WPTR set to the read pointer
 *     the CP reports, CP_ME_INIT and a fence placed there, CP_SQE_CNTL 1, CP_RB_WPTR past them.
 *
 * After round 3 the engine runs GPUFENCE's whole work (10,000 fences) from where the restart left
 * it and stops as GPUFAST does. Last, round 1's wait word gets its value: the abandoned wait must
 * not come back. A recovered GPU is left running (not quarantined); any failure after the first
 * store quarantines the CP. Once per boot.
 */
#ifndef KEBAB_GPU_RECOVER_H
#define KEBAB_GPU_RECOVER_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>
#include <kern/kebab_gpu_fence.h>
#include <kern/kebab_gpu_fault.h>

#define KEBAB_GPU_RECOVER_MAGIC        0x3152474bu   /* "KGR1" */
#define KEBAB_GPU_RECOVER_SCHEMA       1u
#define KEBAB_GPU_RECOVER_ROUNDS       3u
#define KEBAB_GPU_RECOVER_RUNS         4u            /* the engine's records: a round each, then the final run */
#define KEBAB_GPU_RECOVER_GOOD         8u            /* a round's fences before its batch */
#define KEBAB_GPU_RECOVER_PROOF_IB     0x100u        /* in a round's page: the call that writes the proof word */
#define KEBAB_GPU_RECOVER_PROOF_OFFSET 0x80cu        /* the proof word */
#define KEBAB_GPU_RECOVER_PROOF        0xa65a9e00u   /* | the round */
#define KEBAB_GPU_RECOVER_WRITE        0xa65aba0du   /* round 3's write to 0x20000000 */
#define KEBAB_GPU_RECOVER_INIT_WORDS   16u           /* CP_ME_INIT (9) and a fence (7) */
#define KEBAB_GPU_RECOVER_HALT_US      10000u        /* CP_SQE_CNTL 0 until RBBM_STATUS is idle */
#define KEBAB_GPU_RECOVER_INIT_US      100000u       /* the restart's fence and read pointer */
#define KEBAB_GPU_RECOVER_SETTLE_US    1000u         /* after the acknowledge: does the CP move on its own */
#define KEBAB_GPU_RECOVER_DEAD_US      2000u         /* round 1's wait released: its after word must stay */

enum { KGR_KIND_HANG = 1, KGR_KIND_READ = 2, KGR_KIND_WRITE = 3 };
/* the record's phase: how far it got */
enum {
	KGR_EMPTY = 0, KGR_CHECKED = 1,     /* the CP as GPUFAST left it */
	KGR_ROUND1 = 2, KGR_ROUND2 = 3, KGR_ROUND3 = 4,     /* that round recovered */
	KGR_FINAL = 5,                      /* the 10,000 fences after round 3, the engine stopped */
	KGR_DEAD = 6,                       /* round 1's wait released, nothing came back */
	KGR_DONE = 7
};
/* a round's phase */
enum {
	KGRP_EMPTY = 0, KGRP_RUNNING = 1,   /* the engine started from the round's start */
	KGRP_GOOD = 2,                      /* the proof word and the 8 fences */
	KGRP_SUBMITTED = 3, KGRP_DETECTED = 4,
	KGRP_STOPPED = 5,                   /* the driver thread stopped, the interrupt closed */
	KGRP_ACKED = 6,                     /* bank 1 clear, the mask 0 and the latch clear */
	KGRP_HALTED = 7,                    /* CP_SQE_CNTL 0, RBBM_STATUS idle */
	KGRP_PROGRAMMED = 8,                /* the ring CP_NOPs, its registers written, WPTR at RPTR */
	KGRP_SQE_STARTED = 9,               /* CP_ME_INIT placed, CP_SQE_CNTL 1 */
	KGRP_RESTARTED = 10                 /* its fence and read pointer arrived, the CP idle */
};
/* reason: the check that stopped it */
enum {
	KGRR_NONE = 0, KGRR_STATE = 1, KGRR_ACCESS = 2, KGRR_GOOD = 3, KGRR_PROOF = 4, KGRR_SUBMIT = 5,
	KGRR_VERDICT = 6, KGRR_DETECT_TIME = 7, KGRR_WAITS = 8, KGRR_LATE = 9, KGRR_STOP = 10,
	KGRR_CLOSE = 11, KGRR_ACK = 12, KGRR_HALT = 13, KGRR_PROGRAM = 14, KGRR_RPTR = 15, KGRR_START = 16,
	KGRR_INIT = 17, KGRR_FINAL = 18, KGRR_DEAD = 19
};

struct kebab_gpu_recover_round {
	uint32_t kind, phase, reason, error;
	uint32_t start, first, good_retired, proof_word;
	uint32_t bad_sequence, last_sequence, batch_start, batch_end;
	uint32_t verdict, detected_by, bad_wait, late_submit;
	uint32_t trailing_wait[KEBAB_GPU_FAULT_TRAILING], late_gate_calls;
	uint32_t fence_at_verdict, shadow_at_verdict, landing, after;      /* the CPU's reads at the verdict */
	uint32_t wait_word, sample_error, thread_error, thread_stopped;
	uint32_t mask_error, spi_disabled, gic_pending, gic_active;
	uint32_t ack_error, fsr_before, gfsr_before, fsr_written;
	uint32_t fsr_after, gfsr_after, close_error, close_polls;
	uint32_t halt_polls, writes, rb_cntl, sqe_base;
	uint32_t rptr_programmed, rptr_again, wptr_programmed, wptr_synced;
	uint32_t init_at, init_end, init_sequence, init_polls;
	uint32_t sqe_started, ahb_fence, ib_dwords, reserved;
	uint64_t detect_us, halt_us, init_us, restart_us;
	struct kebab_gpu_fault_regs fault;  /* bank 1's, as the verdict classified them */
	kebab_gpu_irq_sample at_verdict;    /* after the driver thread stopped, if the gate allowed it */
	kebab_gpu_irq_sample acked;         /* bank 1 clear, the mask 0, the latch clear */
	kebab_gpu_irq_sample settled;       /* 1 ms later: did the CP move on its own */
	kebab_gpu_irq_sample halted;        /* CP_SQE_CNTL 0 */
	kebab_gpu_irq_sample programmed;    /* the ring registers written, WPTR at RPTR */
	kebab_gpu_irq_sample started;       /* CP_SQE_CNTL 1, before CP_RB_WPTR moved */
	kebab_gpu_irq_sample restarted;     /* CP_ME_INIT's fence arrived */
	uint32_t ib[KEBAB_GPU_FAULT_IB_DWORDS];
	uint32_t init[KEBAB_GPU_RECOVER_INIT_WORDS];
};

struct kebab_gpu_recover_detail {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, failed_round, touched;
	uint32_t quarantined, recovered, final_error, dead_polls;
	uint32_t dead_after, dead_wait_word, start, first;
	uint32_t end_wptr, end_fence, stray, reserved;
	uint64_t epoch, elapsed_us, final_us, gic_delivered;
	kebab_gpu_irq_sample initial;       /* the CP as GPUFAST left it */
	kebab_gpu_irq_sample final;         /* after round 1's wait was released */
	struct kebab_gpu_recover_round round[KEBAB_GPU_RECOVER_ROUNDS];
};

struct kebab_gpu_recover_observation {
	struct kebab_gpu_fence_observation run[KEBAB_GPU_RECOVER_RUNS];  /* the engine's records (KGF1) */
	struct kebab_gpu_recover_detail detail;                         /* KGR1 */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_recover_round) == 880, "CAP55 round");
static_assert(sizeof(struct kebab_gpu_recover_detail) == 2880, "CAP55 detail");
static_assert(sizeof(struct kebab_gpu_recover_observation) == 8256, "CAP55 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_recover_prepare(void);
int kebab_a650_gpu_recover_snapshot(struct kebab_gpu_recover_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_RECOVER_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Recover.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_RECOVER_H
#define KEBAB_NATIVE_A650_RECOVER_H
/*
 * kebab 0061: stage 2 step 7, recovery by CP restart (console GPURECOVER, once per boot, after
 * GPUFAST; GPUSPACE, GPUFAULT, GPUHANG and GPUCLIENT must not have run). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h. It runs GPUFENCE's engine with
 * GPUFAST's cheap gate and GPUFAULT's watchdog (500 ms) and waiter's limit (2 s), from where
 * GPUFAST left the CP (ring word 215, fence 20,009).
 *
 * Three rounds, a page of region 4 each. 8 fences, the first behind a call that writes the round's
 * proof word; then GPUFAULT's batch, whose call hangs (round 1, GPUHANG's wait), reads (round 2,
 * GPUFAULT's copy) or writes (round 3) 0x20000000, which nothing maps in the kernel's table; the
 * verdict as in 0058. Then recovery:
 *   - the driver thread stopped and the interrupt closed (SPI off, mask 0, latch cleared);
 *   - after a fault: bank 1's fault bits written back to its FSR (write-1-to-clear), only for a
 *     translation or permission fault with no global fault and no stall (bank 1's SCTLR has CFCFG
 *     0, so a faulting access is terminated, never stalled, and CB_RESUME is never needed); then
 *     the mask and the latch, which the gate refused while bank 1 showed the fault;
 *   - the restart: CP_SQE_CNTL 0 (the SQE stopped, as at power-up) until RBBM_STATUS is idle; the
 *     bad call and the whole ring CP_NOPs, so whatever the CP reads next is harmless; the ring
 *     registers written again with GPUCP's values; CP_RB_WPTR set to the read pointer the CP reports
 *     (never behind it, which would replay the ring); CP_ME_INIT (GPUCP's words) and a fence placed
 *     there; CP_SQE_CNTL 1; CP_RB_WPTR past them; the fence and the read pointer awaited.
 * Work in flight at the verdict is not replayed: its waits failed with the verdict, and its fences
 * are passed (the next sequence follows the last submitted). The next round's fences prove the
 * restart. After round 3 the engine runs GPUFENCE's whole work (10,000 fences) from where the
 * restart left it and stops as GPUFAST does (mask 0, SPI off). Last, round 1's wait word gets the
 * value it waited for: the abandoned wait must not come back (its after word stays the sentinel).
 *
 * Memory stores: region 4's first three pages and the ring. GPU stores: GPUFENCE's (the mask, the
 * latch clear, CP_RB_WPTR) and the restart's: CP_SQE_CNTL 0 and 1, CP_SQE_INSTR_BASE, CP_RB_BASE,
 * CP_RB_CNTL and CP_RB_RPTR_ADDR (GPUCP's values only). SMMU store: bank 1's FSR. No reset, no power
 * cycle, no TrustZone call. Any failure once the GPU was touched quarantines the CP (the owner,
 * kebab_rpmh_gpu_cp_recover()); a recovered CP is left running, not quarantined.
 */
#include <kern/kebab_gpu_recover.h>

enum {
    KGR_START = KGE_START,          /* ring word 215, fence 20,009 next to 20,010 */
    KGR_FIRST = KGE_FIRST,
    KGR_RING_BYTES = KEBAB_GPU_FENCE_RING * 4,
    KGR_POLL_US = 10,
};
static_assert(KGR_START == 215 && KGR_FIRST == 20010, "the ring as GPUFAST leaves it");
static_assert(KEBAB_GPU_RECOVER_ROUNDS * KEBAB_GPU_FAULT_PAGE_BYTES <= 0x10000, "region 4's pages");
static_assert(KEBAB_GPU_RECOVER_PROOF_IB + 16 <= KEBAB_GPU_FAULT_LAND_OFFSET &&
    KEBAB_GPU_FAULT_IB_DWORDS * 4 <= KEBAB_GPU_RECOVER_PROOF_IB &&
    KEBAB_GPU_RECOVER_PROOF_OFFSET < KEBAB_GPU_FAULT_PAGE_BYTES, "a round's page");
static_assert(KEBAB_GPU_RECOVER_GOOD * KEBAB_GPU_FENCE_WORDS + 4 + KEBAB_GPU_FAULT_BATCH_WORDS +
    KEBAB_GPU_RECOVER_INIT_WORDS < KEBAB_GPU_FENCE_RING, "a round fits the ring");

extern "C" int kebab_rpmh_gpu_cp_recover(KebabA650CpOwnerToken *, uint32_t *);

static kebab_gpu_recover_observation *kgr_observation;
static uint32_t kgr_once;
static int kgr_result = EAGAIN;

/* The restart's GPU stores: GPUCP's values only */
static bool
KGRWriteAllowed(uint32_t word, uint32_t value)
{
    return (word == KCP_CP_SQE_CNTL && (value == 0 || value == 1)) ||
        (word == KCP_CP_SQE_INSTR_BASE && value == KCP_SQE_IOVA) ||
        (word == KCP_CP_RB_BASE && value == KCP_RING_IOVA) ||
        (word == KCP_CP_RB_RPTR_ADDR && value == KCP_FENCE_IOVA) ||
        ((word == KCP_CP_SQE_INSTR_BASE + 1 || word == KCP_CP_RB_BASE + 1 || word == KCP_CP_RB_RPTR_ADDR + 1) &&
        !value) || (word == KCP_CP_RB_CNTL && value == 0x209) ||
        (word == KCP_CP_RB_WPTR && value < KEBAB_GPU_FENCE_RING);
}

/* Bank 1's FSR: its fault bits only, at least one */
static bool
KGRFsrAllowed(uint32_t value)
{
    return value && !(value & ~KFContextFaultBits(value));
}

#ifndef KGR_HOST
/* GPU registers: one pass of the full CP gate, then the store */
static int
KGRWrite(kebab_gpu_recover_round *x, uint32_t word, uint32_t value)
{
    if (!KGRWriteAllowed(word, value)) {
        return EINVAL;
    }
    const int error = KCPNativeGate(&kcp_native);
    if (error) {
        return error;
    }
    *(volatile uint32_t *)(kcp_native.base + word * 4) = value;
    KCPNativeBarrier(&kcp_native);
    ++x->writes;
    return 0;
}

static int
KGRRead(uint32_t word, uint32_t *out)
{
    return KCPNativeRead(&kcp_native, 0, word * 4, out);
}

/* The AHB fence's error bit after a GPU store (GPUCP's KCPWptr() check) */
static int
KGRAhbFence(uint32_t *out)
{
    return KCPNativeRead(&kcp_native, 1, 0x24c48, out);
}

/* Bank 1's FSR only, its fault bits only, through the VM owner's checks */
static int
KGRFsrWrite(uint32_t value)
{
    if (!KGRFsrAllowed(value)) {
        return EINVAL;
    }
    if (!KebabA650GpuVmNativeQualified || !kvg_native.base || !kvg_native.owner.published) {
        return 95;
    }
    const int error = kebab_a650_gpu_oob_vm_ready_locked(&kvg_native.owner);
    if (error) {
        return error;
    }
    *(volatile uint32_t *)(kvg_native.base + 0x9058) = value;
    KVGNativeBarrier(NULL);
    return 0;
}
#endif

static int
KGRFail(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, uint32_t reason, int error)
{
    if (x && !x->reason) {
        x->reason = reason;
        x->error = (uint32_t)error;
    }
    if (!d->reason) {
        d->reason = reason;
        d->failed_round = x ? (uint32_t)(x - d->round) + 1 : 0;
    }
    return error;
}

static volatile uint32_t *
KGRPage(unsigned k)
{
    return (volatile uint32_t *)(kvg_engine.backing.region[4].cpu + k * KEBAB_GPU_FAULT_PAGE_BYTES);
}

static uint32_t
KGRIova(unsigned k)
{
    return KEBAB_GPU_FAULT_IB_IOVA + k * KEBAB_GPU_FAULT_PAGE_BYTES;
}

static int
KGRExpected(const kebab_gpu_recover_round *x)
{
    return x->kind == KGR_KIND_HANG ? ETIMEDOUT : EFAULT;
}

static int
KGRSample(kebab_gpu_irq_sample *s)
{
    IOLockLock(kgf_lock);
    const int error = KGQSample(s);
    IOLockUnlock(kgf_lock);
    return error;
}

static void
KGRWords(kebab_gpu_recover_round *x, unsigned k)
{
    auto *page = KGRPage(k);
    KARAcquireNC();
    x->landing = page[KEBAB_GPU_FAULT_LAND_OFFSET / 4];
    x->after = page[KEBAB_GPU_FAULT_AFTER_OFFSET / 4];
    x->wait_word = page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4];
    x->proof_word = page[KEBAB_GPU_RECOVER_PROOF_OFFSET / 4];
}

/* A round's page: the sentinel everywhere, the bad call at 0, the proof call at 0x100 */
static void
KGRBuild(kebab_gpu_recover_round *x, unsigned k)
{
    auto *page = KGRPage(k);
    const uint32_t iova = KGRIova(k);
    for (uint32_t w = 0; w < KEBAB_GPU_FAULT_PAGE_BYTES / 4; ++w) {
        page[w] = KEBAB_GPU_FAULT_SENTINEL;
    }
    uint32_t *ib = x->ib, n = 0;
    memset(x->ib, 0, sizeof(x->ib));
    if (x->kind == KGR_KIND_HANG) {
        ib[n++] = KCPType7(0x3c, 6);                    /* CP_WAIT_REG_MEM */
        ib[n++] = 3u | (1u << 4);                       /* WRITE_EQ, POLL_MEMORY */
        ib[n++] = iova + KEBAB_GPU_FAULT_WAIT_OFFSET;
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_FAULT_WAIT_REF;
        ib[n++] = 0xffffffffu;
        ib[n++] = 16;
    } else if (x->kind == KGR_KIND_READ) {
        ib[n++] = KCPType7(0x73, 5);                    /* CP_MEM_TO_MEM */
        ib[n++] = 0;
        ib[n++] = iova + KEBAB_GPU_FAULT_LAND_OFFSET;
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_FAULT_UNMAPPED;
        ib[n++] = 0;
    } else {
        ib[n++] = KCPType7(0x3d, 3);                    /* CP_MEM_WRITE */
        ib[n++] = KEBAB_GPU_FAULT_UNMAPPED;
        ib[n++] = 0;
        ib[n++] = KEBAB_GPU_RECOVER_WRITE;
    }
    ib[n++] = KCPType7(0x3d, 3);                        /* CP_MEM_WRITE: the after word */
    ib[n++] = iova + KEBAB_GPU_FAULT_AFTER_OFFSET;
    ib[n++] = 0;
    ib[n++] = KEBAB_GPU_FAULT_AFTER;
    x->ib_dwords = n;
    for (uint32_t w = 0; w < n; ++w) {
        page[w] = ib[w];
    }
    page[KEBAB_GPU_RECOVER_PROOF_IB / 4] = KCPType7(0x3d, 3);
    page[KEBAB_GPU_RECOVER_PROOF_IB / 4 + 1] = iova + KEBAB_GPU_RECOVER_PROOF_OFFSET;
    page[KEBAB_GPU_RECOVER_PROOF_IB / 4 + 2] = 0;
    page[KEBAB_GPU_RECOVER_PROOF_IB / 4 + 3] = KEBAB_GPU_RECOVER_PROOF | k;
    KGFClean(kvg_engine.backing.region[4].cpu + k * KEBAB_GPU_FAULT_PAGE_BYTES, KEBAB_GPU_FAULT_PAGE_BYTES);
}

/* The CP idle where the last step left it (kgf_start, fence kgf_first - 1), the mask 0, the SPI off */
static int
KGRIdle(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r)
{
    int error = KGRSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
    if (error) {
        return KGRFail(d, x, KGRR_ACCESS, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != kgf_start || i.rptr != kgf_start || i.shadow != kgf_start ||
        i.fence != kgf_first - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        return KGRFail(d, x, KGRR_STATE, EIO);
    }
    return 0;
}

/* The path works: the proof call and its fence, then 7 fences, each retired before the next */
static int
KGRGood(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r, unsigned k)
{
    uint32_t words[4 + KEBAB_GPU_FENCE_WORDS];
    words[0] = KCPType7(0x3f, 3);                       /* CP_INDIRECT_BUFFER */
    words[1] = KGRIova(k) + KEBAB_GPU_RECOVER_PROOF_IB;
    words[2] = 0;
    words[3] = 4;
    for (uint32_t n = 0; n < KEBAB_GPU_RECOVER_GOOD; ++n) {
        const uint32_t sequence = x->first + n;
        uint64_t submitted = 0, woke = 0;
        int error;
        if (!n) {
            KCPFenceWords(words + 4, sequence);
            error = KGFSubmitWords(r, words, 4 + KEBAB_GPU_FENCE_WORDS, sequence, &submitted);
        } else {
            error = KGFSubmit(r, sequence, &submitted);
        }
        if (!error) {
            error = KGFWait(r, sequence, &woke);
        }
        if (error) {
            return KGRFail(d, x, KGRR_GOOD, error);
        }
        KGFStat(&r->stats[KGF_STAT_CLIENT], KGFNs(submitted, woke));
        ++x->good_retired;
        if (!n) {
            KGRWords(x, k);
            if (x->proof_word != (KEBAB_GPU_RECOVER_PROOF | k)) {
                return KGRFail(d, x, KGRR_PROOF, EIO);
            }
        }
    }
    x->phase = KGRP_GOOD;
    return 0;
}

/* The batch, one WPTR store: the call, its fence, the trailing fences */
static int
KGRBad(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r, unsigned k,
    uint64_t *submitted)
{
    uint32_t ring[KEBAB_GPU_FAULT_BATCH_WORDS], n = 0;
    ring[n++] = KCPType7(0x3f, 3);
    ring[n++] = KGRIova(k);
    ring[n++] = 0;
    ring[n++] = x->ib_dwords;
    x->bad_sequence = x->first + KEBAB_GPU_RECOVER_GOOD;
    x->last_sequence = x->bad_sequence + KEBAB_GPU_FAULT_TRAILING;
    for (uint32_t t = 0; t <= KEBAB_GPU_FAULT_TRAILING; ++t, n += KEBAB_GPU_FENCE_WORDS) {
        KCPFenceWords(ring + n, x->bad_sequence + t);
    }
    x->batch_start = kgf_wptr;
    const int error = KGFSubmitWords(r, ring, n, x->last_sequence, submitted);
    if (error) {
        return KGRFail(d, x, KGRR_SUBMIT, error);
    }
    x->batch_end = kgf_wptr;
    x->phase = KGRP_SUBMITTED;
    return 0;
}

/* Every wait in flight gets the verdict, and a later submission gets it before any gate pass */
static int
KGRVerdict(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r,
    uint64_t submitted)
{
    uint64_t woke = 0;
    x->bad_wait = (uint32_t)KGFWait(r, x->bad_sequence, &woke);
    x->detect_us = KGFNs(submitted, mach_absolute_time()) / 1000;
    for (uint32_t t = 0; t < KEBAB_GPU_FAULT_TRAILING; ++t) {
        x->trailing_wait[t] = (uint32_t)KGFWait(r, x->bad_sequence + 1 + t, &woke);
    }
    const uint32_t gates = r->stats[KGF_STAT_GATE].count;
    uint64_t late = 0;
    x->late_submit = (uint32_t)KGFSubmit(r, x->last_sequence + 1, &late);
    x->late_gate_calls = r->stats[KGF_STAT_GATE].count - gates;
    x->verdict = __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    x->detected_by = __atomic_load_n(&kgf_verdict_by, __ATOMIC_ACQUIRE);
    KGEFencePage(&x->fence_at_verdict, &x->shadow_at_verdict);
    const uint32_t expected = (uint32_t)KGRExpected(x);
    const bool by = x->detected_by == KGE_BY_WATCHDOG ||
        (x->kind != KGR_KIND_HANG && x->detected_by == KGE_BY_SERVICE);
    if (x->bad_wait != expected || x->verdict != expected || !by ||
        r->reason != (x->kind == KGR_KIND_HANG ? (uint32_t)KGFR_HANG : (uint32_t)KGFR_FAULTED)) {
        return KGRFail(d, x, KGRR_VERDICT, x->bad_wait ? (int)x->bad_wait : EIO);
    }
    if (x->detect_us >= KEBAB_GPU_FAULT_WAIT_MS * 1000ull || (x->detected_by == KGE_BY_WATCHDOG &&
        x->detect_us < KEBAB_GPU_FAULT_WATCHDOG_MS * 1000ull)) {
        return KGRFail(d, x, KGRR_DETECT_TIME, EIO);
    }
    for (uint32_t t = 0; t < KEBAB_GPU_FAULT_TRAILING; ++t) {
        if (x->trailing_wait[t] != expected) {
            return KGRFail(d, x, KGRR_WAITS, EIO);
        }
    }
    if (x->late_submit != expected || x->late_gate_calls ||
        __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) != x->last_sequence) {
        return KGRFail(d, x, KGRR_LATE, EIO);
    }
    x->phase = KGRP_DETECTED;
    return 0;
}

/* The mask 0 and the latch cleared (if the gate allows it), sampled, and the GIC read until a pending
 * level falls (bounded); the SPI is already off. kgq_waiting falls only then (as KGFRestore()). */
static int
KGRMask(kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r, kebab_gpu_irq_sample *s)
{
    IOLockLock(kgf_lock);
    int error = KGQWrite(KCP_RBBM_INT_0_MASK, 0);
    if (!error) {
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    }
    if (!error) {
        error = KGQSample(s);
    }
    IOLockUnlock(kgf_lock);
    int gic = KGQGic(&r->final_gic);
    for (x->close_polls = 0; !gic && (r->final_gic.pending || r->final_gic.active) && x->close_polls < KGQ_POLLS;
        ++x->close_polls) {
        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    x->spi_disabled = r->spi_disabled = !gic && !r->final_gic.enabled;
    x->gic_pending = r->final_gic.pending;
    x->gic_active = r->final_gic.active;
    return error ? error : gic;
}

/* The driver thread stopped and what can be read recorded; the interrupt closed. After a hang the gate
 * still allows the mask; after a fault it refuses (bank 1's status) until the acknowledge. */
static int
KGRClose(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r, unsigned k)
{
    const int stop = KGFStop(r);
    x->thread_stopped = r->thread_stopped;
    x->thread_error = r->thread_error;
    x->fault = kgf_fault;
    x->sample_error = (uint32_t)KGRSample(&x->at_verdict);
    KGRWords(x, k);
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    const int mask = KGRMask(x, r, &r->final);
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);     /* the SPI is off: no delivery comes */
    x->mask_error = (uint32_t)mask;
    r->mask_restored = !mask && r->final.irq_mask == 0;
    if (stop) {
        return KGRFail(d, x, KGRR_STOP, stop);
    }
    if (!x->thread_stopped || x->thread_error != (uint32_t)KGRExpected(x) || !x->spi_disabled || x->gic_active) {
        return KGRFail(d, x, KGRR_CLOSE, EIO);
    }
    if (x->kind == KGR_KIND_HANG) {
        if (mask || !r->mask_restored || r->final.rbbm_irq || x->gic_pending || x->sample_error ||
            x->fault.valid) {
            return KGRFail(d, x, KGRR_CLOSE, mask ? mask : EIO);
        }
    } else if (mask != 5 || !x->sample_error || !x->fault.valid || x->fault.read_error) {
        /* A fault: the gate must refuse until bank 1 is acknowledged */
        return KGRFail(d, x, KGRR_CLOSE, mask ? mask : EIO);
    }
    x->phase = KGRP_STOPPED;
    return 0;
}

/* After a fault: bank 1's fault bits written back to its FSR (write-1-to-clear), only for a
 * translation or permission fault (and MULTI) with no global fault and no stall, then the mask and
 * the latch. After a hang there is nothing to acknowledge. Then 1 ms: does the CP move on its own? */
static int
KGRAck(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, kebab_gpu_fence_observation *r)
{
    int error = 0;
    if (x->kind != KGR_KIND_HANG) {
        IOLockLock(kgf_lock);
        error = KHO_VM_R32(&kvg_native.owner, 0x48, &x->gfsr_before);
        if (!error) {
            error = KHO_VM_R32(&kvg_native.owner, 0x9058, &x->fsr_before);
        }
        const uint32_t bits = KFContextFaultBits(x->fsr_before);
        if (!error && (x->gfsr_before || !bits || (bits & ~(0x2u | 0x8u | 0x80000000u)))) {
            error = ENOTSUP;    /* a global fault, a stall (SS), or a kind this does not acknowledge */
        }
        if (!error) {
            x->fsr_written = bits;
            error = KGRFsrWrite(bits);
        }
        if (!error) {
            error = KHO_VM_R32(&kvg_native.owner, 0x9058, &x->fsr_after);
        }
        if (!error) {
            error = KHO_VM_R32(&kvg_native.owner, 0x48, &x->gfsr_after);
        }
        IOLockUnlock(kgf_lock);
        x->ack_error = (uint32_t)error;
        if (!error && (KFContextFaultBits(x->fsr_after) || x->gfsr_after)) {
            error = EIO;
        }
        if (error) {
            return KGRFail(d, x, KGRR_ACK, error);
        }
        error = KGRMask(x, r, &x->acked);
        x->close_error = (uint32_t)error;
        if (error || x->acked.irq_mask || x->acked.rbbm_irq || !x->spi_disabled || x->gic_pending ||
            x->gic_active) {
            return KGRFail(d, x, KGRR_ACK, error ? error : EIO);
        }
        r->mask_restored = 1;
    } else {
        error = KGRSample(&x->acked);
        if (error) {
            return KGRFail(d, x, KGRR_ACK, error);
        }
    }
    IODelay(KEBAB_GPU_RECOVER_SETTLE_US);
    error = KGRSample(&x->settled);
    if (error) {
        return KGRFail(d, x, KGRR_ACK, error);
    }
    x->phase = KGRP_ACKED;
    return 0;
}

/* The restart, under kgf_lock with the driver thread stopped and the interrupt closed. The CP's own
 * read pointer is where it will read next: CP_RB_WPTR goes there first (never behind it), and
 * CP_ME_INIT goes there. The ring is all CP_NOPs, so a CP that reads from anywhere else finds
 * nothing to run. */
static int
KGRRestartLocked(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x, unsigned k)
{
    auto *ring = (volatile uint32_t *)kvg_engine.backing.region[0].cpu;
    auto *page = KGRPage(k);
    const uint32_t nop = KCPType7(0x10, 0);

    /* The SQE stopped, as at power-up, until RBBM_STATUS shows nothing busy */
    uint64_t begin = mach_absolute_time();
    int error = KGRWrite(x, KCP_CP_SQE_CNTL, 0);
    for (x->halt_polls = 0; !error;) {
        error = KGQSample(&x->halted);
        ++x->halt_polls;
        if (error || (!(x->halted.status & ~1u) && !x->halted.sqe)) {
            break;
        }
        if (KGFNs(begin, mach_absolute_time()) >= KEBAB_GPU_RECOVER_HALT_US * NSEC_PER_USEC) {
            error = ETIMEDOUT;
            break;
        }
        IODelay(KGR_POLL_US);
    }
    x->halt_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (error) {
        return KGRFail(d, x, KGRR_HALT, error);
    }
    x->phase = KGRP_HALTED;

    /* Only with the SQE stopped: the bad call and the ring all CP_NOPs, the ring's registers GPUCP's
     * values again */
    for (uint32_t w = 0; w < x->ib_dwords; ++w) {
        page[w] = nop;
    }
    KGFClean(kvg_engine.backing.region[4].cpu + k * KEBAB_GPU_FAULT_PAGE_BYTES, KEBAB_GPU_FAULT_PAGE_BYTES);
    for (uint32_t w = 0; w < KEBAB_GPU_FENCE_RING; ++w) {
        ring[w] = nop;
    }
    KGFClean(kvg_engine.backing.region[0].cpu, KGR_RING_BYTES);
    error = KGRWrite(x, KCP_CP_SQE_INSTR_BASE, KCP_SQE_IOVA);
    if (!error) {
        error = KGRWrite(x, KCP_CP_SQE_INSTR_BASE + 1, 0);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_BASE, KCP_RING_IOVA);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_BASE + 1, 0);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_CNTL, 0x209);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_RPTR_ADDR, KCP_FENCE_IOVA);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_RPTR_ADDR + 1, 0);
    }
    if (!error) {
        error = KGRRead(KCP_CP_RB_CNTL, &x->rb_cntl);
    }
    if (!error) {
        error = KGRRead(KCP_CP_SQE_INSTR_BASE, &x->sqe_base);
    }
    if (!error && (x->rb_cntl != 0x209 || x->sqe_base != KCP_SQE_IOVA)) {
        error = EIO;
    }
    if (error) {
        return KGRFail(d, x, KGRR_PROGRAM, error);
    }

    /* Where the CP reads next: read twice, steady, inside the ring */
    error = KGRRead(KCP_CP_RB_RPTR, &x->rptr_programmed);
    if (!error) {
        IODelay(KGR_POLL_US);
        error = KGRRead(KCP_CP_RB_RPTR, &x->rptr_again);
    }
    if (!error) {
        error = KGRRead(KCP_CP_RB_WPTR, &x->wptr_programmed);
    }
    if (!error && (x->rptr_programmed != x->rptr_again || x->rptr_programmed >= KEBAB_GPU_FENCE_RING)) {
        error = EIO;
    }
    if (!error && x->wptr_programmed != x->rptr_programmed) {
        error = KGRWrite(x, KCP_CP_RB_WPTR, x->rptr_programmed);
        x->wptr_synced = 1;
    }
    if (!error) {
        error = KGQSample(&x->programmed);
    }
    if (!error && (x->programmed.rptr != x->rptr_programmed || x->programmed.wptr != x->rptr_programmed)) {
        error = EIO;
    }
    if (error) {
        return KGRFail(d, x, KGRR_RPTR, error);
    }
    x->phase = KGRP_PROGRAMMED;

    /* CP_ME_INIT (GPUCP's words) and a fence there; the SQE started; CP_RB_WPTR past them */
    x->init_sequence = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) + 1;
    x->init_at = x->rptr_programmed;
    x->init_end = (x->init_at + KEBAB_GPU_RECOVER_INIT_WORDS) % KEBAB_GPU_FENCE_RING;
    x->init[0] = KCPType7(0x48, 8);
    x->init[1] = 0x2f;
    x->init[2] = 3;
    x->init[3] = 0x20000000u;
    for (unsigned i = 4; i < 9; ++i) {
        x->init[i] = 0;
    }
    KCPFenceWords(x->init + 9, x->init_sequence);
    for (uint32_t i = 0; i < KEBAB_GPU_RECOVER_INIT_WORDS; ++i) {
        ring[(x->init_at + i) % KEBAB_GPU_FENCE_RING] = x->init[i];
    }
    KGFClean(kvg_engine.backing.region[0].cpu, KGR_RING_BYTES);
    error = KGRWrite(x, KCP_CP_SQE_CNTL, 1);
    if (!error) {
        error = KGRRead(KCP_CP_SQE_CNTL, &x->sqe_started);
    }
    if (!error && (x->sqe_started & 3u) != 1) {
        error = EIO;
    }
    if (!error) {
        IODelay(KGR_POLL_US);
        error = KGQSample(&x->started);
    }
    if (!error) {
        error = KGRWrite(x, KCP_CP_RB_WPTR, x->init_end);
    }
    if (!error) {
        error = KGRAhbFence(&x->ahb_fence);
    }
    if (!error && (x->ahb_fence & 1u)) {
        error = 5;
    }
    if (error) {
        return KGRFail(d, x, KGRR_START, error);
    }
    x->phase = KGRP_SQE_STARTED;
    return 0;
}

/* The restart's fence and read pointer, then the CP idle with nothing latched or faulted */
static int
KGRAwaitInit(kebab_gpu_recover_detail *d, kebab_gpu_recover_round *x)
{
    const uint64_t begin = mach_absolute_time();
    int error = ETIMEDOUT;
    for (x->init_polls = 0;; ++x->init_polls) {
        uint32_t fence = 0, shadow = 0;
        KGEFencePage(&fence, &shadow);
        if (fence == x->init_sequence && shadow == x->init_end) {
            error = KGRSample(&x->restarted);
            if (error || !(x->restarted.status & ~1u)) {
                break;
            }
            error = ETIMEDOUT;
        }
        if (KGFNs(begin, mach_absolute_time()) >= KEBAB_GPU_RECOVER_INIT_US * NSEC_PER_USEC) {
            break;
        }
        IODelay(KGR_POLL_US);
    }
    x->init_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (error == ETIMEDOUT) {
        KGRSample(&x->restarted);       /* where it stood */
    }
    if (error) {
        return KGRFail(d, x, KGRR_INIT, error);
    }
    const auto &s = x->restarted;
    if (KGQFaulted(&s, 0) || s.fence != x->init_sequence || s.shadow != x->init_end || s.rptr != x->init_end ||
        s.wptr != x->init_end || (s.status & ~1u) || s.rbbm_irq) {
        return KGRFail(d, x, KGRR_INIT, EIO);
    }
    x->phase = KGRP_RESTARTED;
    return 0;
}

/* One round: from the CP idle at kgf_start to the CP restarted, idle at its new start */
static int
KGRRound(kebab_gpu_recover_observation *o, unsigned k)
{
    auto *d = &o->detail;
    auto *x = &d->round[k];
    auto *r = &o->run[k];
    r->first_sequence = x->first = kgf_first;
    x->start = kgf_start;
    kgf_hang_ms = KEBAB_GPU_FAULT_WATCHDOG_MS;
    kgf_wait_ms = KEBAB_GPU_FAULT_WAIT_MS;
    kgf_mask_set = kgf_wrap_kept = 0;
    r->epoch = kcp_native.observation->receipt.epoch;
    int error = KGRIdle(d, x, r);
    if (error) {
        return error;
    }
    KGRBuild(x, k);
    error = KGFStart(r);
    if (error) {
        return KGRFail(d, x, KGRR_ACCESS, error);
    }
    x->phase = KGRP_RUNNING;
    uint64_t submitted = 0;
    error = KGRGood(d, x, r, k);
    if (!error) {
        error = KGRBad(d, x, r, k, &submitted);
    }
    if (!error) {
        error = KGRVerdict(d, x, r, submitted);
    }
    const int close = KGRClose(d, x, r, k);
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    r->end_wptr = kgf_wptr;
    if (!error) {
        error = close;
    }
    if (!error) {
        error = KGRAck(d, x, r);
    }
    if (!error) {
        const uint64_t begin = mach_absolute_time();
        IOLockLock(kgf_lock);
        error = KGRRestartLocked(d, x, k);
        IOLockUnlock(kgf_lock);
        if (!error) {
            error = KGRAwaitInit(d, x);
        }
        x->restart_us = KGFNs(begin, mach_absolute_time()) / 1000;
    }
    if (error) {
        return error;
    }
    kgf_start = x->init_end;
    kgf_first = x->init_sequence + 1;
    ++d->recovered;
    return 0;
}

/* After round 3: GPUFENCE's whole work from where the restart left the CP, with GPUFAST's limits,
 * and the stop GPUFAST makes */
static int
KGRFinal(kebab_gpu_recover_observation *o)
{
    auto *d = &o->detail;
    auto *r = &o->run[KEBAB_GPU_RECOVER_ROUNDS];
    r->first_sequence = kgf_first;
    kgf_hang_ms = KGF_HANG_MS;
    kgf_wait_ms = KGF_WAIT_MS;
    kgf_mask_set = kgf_wrap_kept = 0;
    r->epoch = kcp_native.observation->receipt.epoch;
    const uint64_t begin = mach_absolute_time();
    int error = KGRIdle(d, NULL, r);
    if (error) {
        return error;
    }
    r->phase = KGF_CHECKED;
    r->touched = 1;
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
    r->elapsed_us = d->final_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (!error) {
        error = stop;
    }
    if (!error) {
        error = restore;
    }
    d->final_error = (uint32_t)error;
    if (error) {
        return KGRFail(d, NULL, KGRR_FINAL, error);
    }
    const auto &f = r->final;
    if (f.wptr != KGFEnd() || f.rptr != KGFEnd() || f.shadow != KGFEnd() || f.fence != KGFLast() ||
        r->submitted != KGFLast() || r->retired != KGFLast() || r->end_wptr != KGFEnd() ||
        r->wraps != KGFWraps() || !r->deliveries || r->thread_error || !r->thread_stopped ||
        r->stats[KGF_STAT_CLIENT].count != KEBAB_GPU_FENCE_LATENCY ||
        r->stats[KGF_STAT_SUBMIT].count != KEBAB_GPU_FENCE_TOTAL) {
        return KGRFail(d, NULL, KGRR_FINAL, EIO);
    }
    r->phase = KGF_DONE;
    d->phase = KGR_FINAL;
    return 0;
}

/* Round 1's wait word gets the value it waited for: if the abandoned wait were still alive, the CP
 * would write the after word. It must stay the sentinel, and the CP idle where the final run ended. */
static int
KGRDead(kebab_gpu_recover_observation *o)
{
    auto *d = &o->detail;
    auto *page = KGRPage(0);
    page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4] = KEBAB_GPU_FAULT_WAIT_REF;
    KGFClean(kvg_engine.backing.region[4].cpu, KEBAB_GPU_FAULT_PAGE_BYTES);
    const uint64_t begin = mach_absolute_time();
    do {
        ++d->dead_polls;
        KARAcquireNC();
        d->dead_after = page[KEBAB_GPU_FAULT_AFTER_OFFSET / 4];
        if (d->dead_after != KEBAB_GPU_FAULT_SENTINEL) {
            break;
        }
        IODelay(KGR_POLL_US);
    } while (KGFNs(begin, mach_absolute_time()) < KEBAB_GPU_RECOVER_DEAD_US * NSEC_PER_USEC);
    d->dead_wait_word = page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4];
    const int error = KGRSample(&d->final);
    if (error) {
        return KGRFail(d, NULL, KGRR_DEAD, error);
    }
    const auto &f = d->final;
    if (d->dead_after != KEBAB_GPU_FAULT_SENTINEL || d->dead_wait_word != KEBAB_GPU_FAULT_WAIT_REF ||
        KGQFaulted(&f, 0) || f.fence != KGFLast() || f.wptr != KGFEnd() || f.rptr != KGFEnd() ||
        f.shadow != KGFEnd() || (f.status & ~1u) || f.rbbm_irq || f.irq_mask) {
        return KGRFail(d, NULL, KGRR_DEAD, EIO);
    }
    d->phase = KGR_DEAD;
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_recover()), on the console thread */
extern "C" int kebab_a650_gpu_recover_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_recover_locked(uint32_t *touched)
{
    auto *o = kgr_observation;
    if (!touched || *touched || !o || !kgf_lock) {
        return ENOTSUP;
    }
    auto *d = &o->detail;
    if (__atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) || kvg_space_ttbr0 ||
        __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) || __atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGRFail(d, NULL, KGRR_STATE, ENOTSUP);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate */
    kgf_start = KGR_START;
    kgf_first = KGR_FIRST;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    d->start = KGR_START;
    d->first = KGR_FIRST;
    d->epoch = kcp_native.observation->receipt.epoch;
    const uint64_t begin = mach_absolute_time();
    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    const uint64_t delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    int error = KGRSample(&d->initial);
    if (error) {
        return KGRFail(d, NULL, KGRR_ACCESS, error);
    }
    const auto &i = d->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KGR_START || i.rptr != KGR_START || i.shadow != KGR_START ||
        i.fence != KGR_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq ||
        __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        return KGRFail(d, NULL, KGRR_STATE, EIO);
    }
    d->phase = KGR_CHECKED;
    *touched = d->touched = 1;
    for (unsigned k = 0; !error && k < KEBAB_GPU_RECOVER_ROUNDS; ++k) {
        o->run[k].touched = 1;
        error = KGRRound(o, k);
        if (!error) {
            d->phase = KGR_ROUND1 + k;
        }
    }
    if (!error) {
        error = KGRFinal(o);
    }
    if (!error) {
        error = KGRDead(o);
    }
    d->end_wptr = kgf_wptr;
    d->end_fence = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    d->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    d->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    d->elapsed_us = KGFNs(begin, mach_absolute_time()) / 1000;
    if (!error && d->stray) {
        error = KGRFail(d, NULL, KGRR_FINAL, EIO);
    }
    if (!error) {
        d->phase = KGR_DONE;
    }
    return error;
}

extern "C" int
kebab_a650_gpu_recover_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgr_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgr_result : EBUSY;
    }
    auto *o = (kebab_gpu_recover_observation *)IOMalloc(sizeof(kebab_gpu_recover_observation));
    if (o) {
        for (unsigned n = 0; n < KEBAB_GPU_RECOVER_RUNS; ++n) {
            KGFRecordInit(&o->run[n], 0);
        }
        auto *d = &o->detail;
        memset(d, 0, sizeof(*d));
        d->magic = KEBAB_GPU_RECOVER_MAGIC;
        d->schema = KEBAB_GPU_RECOVER_SCHEMA;
        d->bytes = sizeof(*d);
        d->round[0].kind = KGR_KIND_HANG;
        d->round[1].kind = KGR_KIND_READ;
        d->round[2].kind = KGR_KIND_WRITE;
        kgr_observation = o;
    }
    if (!o || !kgf_lock) {
        error = ENOMEM;
    } else {
        uint32_t touched = 0;
        error = kebab_rpmh_gpu_cp_recover(&kcp_native.owner, &touched);
        o->detail.quarantined = touched && error;
        for (unsigned n = 0; n < KEBAB_GPU_RECOVER_RUNS; ++n) {
            o->run[n].quarantined = o->detail.quarantined;
        }
    }
    if (o) {
        o->detail.result = (uint32_t)error;
        for (unsigned n = 0; n < KEBAB_GPU_RECOVER_RUNS; ++n) {
            o->run[n].result = (uint32_t)error;
        }
    }
    kgr_result = error;
    __atomic_store_n(&kgr_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_recover_snapshot(kebab_gpu_recover_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgr_observation) {
        return kgr_result;
    }
    memcpy(out, kgr_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_RECOVER_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('kebab 0059: 53 is GPUCLIENT; kebab 0060: 54 is GPUBOOT */\n',
         'kebab 0059: 53 is GPUCLIENT; kebab 0060: 54 is GPUBOOT; kebab 0061: 55 is GPURECOVER */\n'),
        ('        if(cmd.c || cmd.a<1 || cmd.a>54)err=22;', '        if(cmd.c || cmd.a<1 || cmd.a>55)err=22;'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_boot.h \\\n', '\tkebab_gpu_boot.h \\\n\tkebab_gpu_recover.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabGpuUserClient.h"          /* kebab 0059 */\n',
         '#include "KebabGpuUserClient.h"          /* kebab 0059 */\n'
         '#include "KebabNativeA650Recover.h"      /* kebab 0061 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));    /* EFAULT, the permission fault */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
''', '''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));    /* EFAULT, the permission fault */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0061: GPURECOVER, on the CP GPUFAST left: the same lock and CP checks as GPUFAULT. Its hangs
 * and faults are the test's own and each is recovered by a CP restart (KebabNativeA650Recover.h), so
 * they never quarantine; a failure once the GPU was touched does, as in GPUFAULT. A recovered CP is
 * left idle, its interrupt closed, and stays the owner's. */
extern int kebab_a650_gpu_recover_locked(uint32_t *);
int kebab_rpmh_gpu_cp_recover(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_recover(KebabA650CpOwnerToken *token, uint32_t *touched)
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
        error = kebab_a650_gpu_recover_locked(touched);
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
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_BOOT 119u          /* kebab 0060 */\n#include <kern/kebab_gpu_boot.h>\n',
         '#define UD_GPU_BOOT 119u          /* kebab 0060 */\n#include <kern/kebab_gpu_boot.h>\n'
         '#define UD_GPU_RECOVER 120u       /* kebab 0061 */\n'
         'extern void kebab_a650_gpu_recover_hold_prepare(void);\n'),
        ('    if(received==8 && !memcmp(buf,"GPUBOOT\\n",8))return UD_GPU_BOOT;          /* kebab 0060 */\n',
         '    if(received==8 && !memcmp(buf,"GPUBOOT\\n",8))return UD_GPU_BOOT;          /* kebab 0060 */\n'
         '    if(received==11 && !memcmp(buf,"GPURECOVER\\n",11))return UD_GPU_RECOVER;  /* kebab 0061 */\n'),
        ('\tcase UD_REBOOT_VRMON_OTHER:\n\t\treturn kebab_gpu_boot_refuse() != 0;\n',
         '\tcase UD_REBOOT_VRMON_OTHER: case UD_GPU_RECOVER:        /* kebab 0061 */\n'
         '\t\treturn kebab_gpu_boot_refuse() != 0;\n'),
        ('\t} else if (command == UD_GPU_BOOT) {         /* kebab 0060: read-only */\n\t\tkebab_gpu_boot_report();\n',
         '\t} else if (command == UD_GPU_BOOT) {         /* kebab 0060: read-only */\n\t\tkebab_gpu_boot_report();\n'
         '\t} else if (command == UD_GPU_RECOVER) {      /* kebab 0061 */\n'
         '\t\tkebab_a650_gpu_recover_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('''        printf("KEBAB GPUCLIENT: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
''', '''        printf("KEBAB GPUCLIENT: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0061: GPURECOVER. Per round: the verdict and the CPU's reads at it; bank 1 and its
 * acknowledge; the CP as the stop left it and 1 ms later; the restart. Then the final run, the end
 * line last. The whole record is capture source 55. */
#include <kern/kebab_gpu_recover.h>
static uint64_t
KGRAvgNs(const kebab_gpu_fence_stats *s)
{
    return s->count ? s->sum_ns / s->count : 0;
}
extern "C" void kebab_a650_gpu_recover_hold_prepare(void);
extern "C" void
kebab_a650_gpu_recover_hold_prepare(void)
{
    const int result = kebab_a650_gpu_recover_prepare();
    auto *o = (kebab_gpu_recover_observation *)IOMalloc(sizeof(kebab_gpu_recover_observation));
    if (o && !kebab_a650_gpu_recover_snapshot(o) && o->detail.magic == KEBAB_GPU_RECOVER_MAGIC) {
        const auto *d = &o->detail;
        for (unsigned k = 0; k < KEBAB_GPU_RECOVER_ROUNDS; ++k) {
            const auto *x = &d->round[k];
            const auto *r = &o->run[k];
            if (!x->phase) {
                continue;
            }
            printf("KEBAB GPURECOVER: round %u; kind=%u phase=%u reason=%u error=%u verdict=%u by=%u run_reason=%u "
                "detect_us=%llu seq=%u..%u good=%u proof=%#x batch=%u..%u fence_at_verdict=%u shadow_at_verdict=%u "
                "landing=%#x after=%#x\\n", k + 1, x->kind, x->phase, x->reason, x->error, x->verdict, x->detected_by,
                r->reason, (unsigned long long)x->detect_us, x->first, x->last_sequence, x->good_retired,
                x->proof_word, x->batch_start, x->batch_end, x->fence_at_verdict, x->shadow_at_verdict, x->landing,
                x->after);
            const auto *f = &x->fault;
            printf("KEBAB GPURECOVER: fault %u; valid=%u gate=%d gfsr=%#x fsr=%#x far=%#llx fsynr0=%#x fsynr1=%#x "
                "sample_error=%u mask_error=%u ack_error=%u fsr=%#x,%#x written=%#x gfsr_after=%#x close_error=%u "
                "polls=%u gic=%u,%u,%u\\n", k + 1, f->valid, f->gate, f->gfsr, f->fsr, (unsigned long long)f->far,
                f->fsynr0, f->fsynr1, x->sample_error, x->mask_error, x->ack_error, x->fsr_before, x->fsr_after,
                x->fsr_written, x->gfsr_after, x->close_error, x->close_polls, x->spi_disabled, x->gic_pending,
                x->gic_active);
            const auto *a = &x->acked;
            const auto *s = &x->settled;
            printf("KEBAB GPURECOVER: stopped %u; status=%#x,%#x rptr=%u,%u wptr=%u shadow=%u,%u fence=%u,%u "
                "irq=%#x mask=%#x cp_fault=%#x,%#x cp_irq=%#x,%#x protect=%#x ahb=%#x sqe=%#x\\n", k + 1, a->status,
                s->status, a->rptr, s->rptr, a->wptr, a->shadow, s->shadow, a->fence, s->fence, s->rbbm_irq,
                s->irq_mask, a->cp_fault, s->cp_fault, a->cp_irq, s->cp_irq, s->cp_protect, s->ahb_fence, s->sqe);
            printf("KEBAB GPURECOVER: restart %u; halt_polls=%u halt_us=%llu halted=%#x,%#x,%u rb_cntl=%#x "
                "sqe_base=%#x rptr=%u,%u wptr=%u synced=%u init=%u..%u seq=%u sqe=%#x started=%u,%u,%u,%#x "
                "init_polls=%u init_us=%llu restarted=%#x,%u,%u,%u writes=%u restart_us=%llu\\n", k + 1,
                x->halt_polls, (unsigned long long)x->halt_us, x->halted.status, x->halted.sqe, x->halted.rptr,
                x->rb_cntl, x->sqe_base, x->rptr_programmed, x->rptr_again, x->wptr_programmed, x->wptr_synced,
                x->init_at, x->init_end, x->init_sequence, x->sqe_started, x->started.fence, x->started.shadow,
                x->started.rptr, x->started.status, x->init_polls, (unsigned long long)x->init_us,
                x->restarted.status, x->restarted.rptr, x->restarted.shadow, x->restarted.fence, x->writes,
                (unsigned long long)x->restart_us);
        }
        const auto *r = &o->run[KEBAB_GPU_RECOVER_ROUNDS];
        printf("KEBAB GPURECOVER: final; phase=%u reason=%u error=%u fences=%u..%u retired=%u end=%u wraps=%u "
            "deliveries=%u client_ns=%llu throughput_us=%llu mask_restored=%u spi_disabled=%u final_us=%llu "
            "dead=%#x,%#x,%u\\n", r->phase, r->reason, d->final_error, r->first_sequence, r->submitted, r->retired,
            r->end_wptr, r->wraps, r->deliveries, (unsigned long long)KGRAvgNs(&r->stats[KGF_STAT_CLIENT]),
            (unsigned long long)r->throughput_us, r->mask_restored, r->spi_disabled,
            (unsigned long long)d->final_us, d->dead_after, d->dead_wait_word, d->dead_polls);
        printf("KEBAB GPURECOVER: end; result=%d; phase=%u reason=%u failed_round=%u recovered=%u touched=%u "
            "quarantined=%u end_wptr=%u end_fence=%u stray=%u status=%#x mask=%#x elapsed_us=%llu\\n", result,
            d->phase, d->reason, d->failed_round, d->recovered, d->touched, d->quarantined, d->end_wptr,
            d->end_fence, d->stray, d->final.status, d->final.irq_mask, (unsigned long long)d->elapsed_us);
    } else {
        printf("KEBAB GPURECOVER: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
'''),
        ('''    if(source==54) {        /* kebab 0060: the GPU chain at boot */
''', '''    if(source==55) {        /* kebab 0061: GPURECOVER */
        if(argument)return 22;
        auto *data=(kebab_gpu_recover_observation *)IOMalloc(sizeof(kebab_gpu_recover_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_recover_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=55;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==54) {        /* kebab 0060: the GPU chain at boot */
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
        if 'kebab 0061' in text or 'kebab_gpu_recover.h' in text:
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
