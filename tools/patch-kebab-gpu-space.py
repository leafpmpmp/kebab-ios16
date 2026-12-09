#!/usr/bin/env python3
"""Per-client tables: stage 2 step 3 (kebab 0057).

Two loopback clients, A and B, each with their own table for the GPU's context bank (bank 1) and
their own ASID (3 and 4; the kernel's is 2). GPUSPACE (console command 115, once per boot, after
GPUFAST, on the CP GPUFAST left: ring word 215, fence 20,009):

  - both tables are built and walked by the CPU before the GPU sees them: the client's own 64 KiB
    buffer (A at 0x20000000, B at 0x20100000) and the kernel's root entries 1-3 (the ring and the
    fence page), nothing else;
  - the CPU switches tables with the CP idle: bank 1's TTBR0 (root and ASID), read back, then
    TLBIASID for that ASID and TLBSYNC; the full CP gate before and after. Each submission starts
    with CP_EVENT_WRITE CACHE_INVALIDATE, as msm's a6xx_set_pagetable() ends;
  - rounds 1-4: A, B, A, B. Each client's command buffer marks its own pages and copies its own
    secret with CP_MEM_TO_MEM; both buffers are compared whole after every round;
  - round 5: the kernel's table again, a fence on the fixed regions;
  - round 6: A's command buffer reads B's secret at B's address. Bank 1 must record a translation
    fault there and A must not get the secret. Nothing acknowledges the fault: after it nothing is
    written to the GPU or the SMMU again, the CP is quarantined and the GPU ends for this boot.

The full gate's SMMU check (kebab_a650_gpu_oob_vm_live_check_locked()) compared bank 1's TTBR0 with
the attach value; it now compares it with the client table installed (kvg_space_ttbr0) while one
is. New SMMU stores at run time: bank 1's TTBR0 and TLBIASID for ASIDs 2-4.

The record is capture source 51 (KGT1, 2,496 B; the capture protocol's last source becomes 51).

usage: patch-kebab-gpu-space.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_space.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0057: GPUSPACE's record (console GPUSPACE, capture source 51). Stage 2 step 3: per-client
 * tables. On the CP that GPUFAST left (idle at ring word 215, fence 20,009), two loopback clients,
 * A and B, each get their own table for context bank 1 and their own ASID:
 *
 *   - A: ASID 3, a 64 KiB buffer at 0x20000000; B: ASID 4, a 64 KiB buffer at 0x20100000. Each
 *     table maps the client's own buffer and the kernel's fixed regions (the kernel table's root
 *     entries 1-3, shared), nothing else. The CPU walks both before the GPU sees them;
 *   - the CPU switches tables between submissions, with the CP idle: TTBR0 (the new root and ASID),
 *     then TLBIASID for that ASID and TLBSYNC; every submission then starts with CACHE_INVALIDATE,
 *     as the community driver's table switch ends, so nothing cached under the last table is read;
 *   - rounds 1-4: A, B, A, B in turn. Each client's command buffer (in its buffer's last page)
 *     marks its other fifteen pages and copies its secret (page 0) to page 1 with CP_MEM_TO_MEM;
 *     both buffers are compared whole after every round;
 *   - round 5: the kernel's own table again (ASID 2), a fence on the fixed regions alone;
 *   - round 6: A's table; A's command buffer reads B's secret at B's address (CP_MEM_TO_MEM into
 *     A's page 2), then writes a word into A's page 3. In A's table B's address is unmapped: bank 1
 *     must record a translation fault at that address, and A must not get B's secret.
 *
 * Bank 1 aborts a faulting access and records it; nothing here acknowledges a fault. After round 6
 * nothing is written to the GPU or the SMMU again (bank 1's fault registers and both gates' answers
 * are read): the CP is quarantined and the GPU ends for this boot, as the plan has it for every
 * fault until recovery exists. All memory is kept.
 */
#ifndef KEBAB_GPU_SPACE_H
#define KEBAB_GPU_SPACE_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>

#define KEBAB_GPU_SPACE_MAGIC        0x3154474bu   /* "KGT1" */
#define KEBAB_GPU_SPACE_SCHEMA       1u
#define KEBAB_GPU_SPACE_ROUNDS       6u
#define KEBAB_GPU_SPACE_BO_BYTES     65536u        /* 16 GPU pages, 4 CPU pages */
#define KEBAB_GPU_SPACE_VA_A         0x20000000u
#define KEBAB_GPU_SPACE_VA_B         0x20100000u
#define KEBAB_GPU_SPACE_ASID_KERNEL  2u
#define KEBAB_GPU_SPACE_ASID_A       3u
#define KEBAB_GPU_SPACE_ASID_B       4u
#define KEBAB_GPU_SPACE_MARK_OFFSET  0x40u         /* in each of pages 0-14 */
#define KEBAB_GPU_SPACE_SRC_OFFSET   0x100u        /* page 0: the client's secret */
#define KEBAB_GPU_SPACE_COPY_OFFSET  0x104u        /* page 1: CP_MEM_TO_MEM's copy of it */
#define KEBAB_GPU_SPACE_LAND_OFFSET  0x108u        /* page 2: round 6's copy of B's secret, in A */
#define KEBAB_GPU_SPACE_AFTER_OFFSET 0x10cu        /* page 3: written after round 6's read */
#define KEBAB_GPU_SPACE_IB_DWORDS    80u
#define KEBAB_GPU_SPACE_SENTINEL(c)  (0x5a5a0000u | (c))            /* c: 1 A, 2 B */
#define KEBAB_GPU_SPACE_SECRET(c)    (0x5ec0de00u | (c))
#define KEBAB_GPU_SPACE_MARK(c, tag, page) (0xa6580000u | ((c) << 12) | ((tag) << 8) | (page))
#define KEBAB_GPU_SPACE_AFTER        0xa65af7e0u

/* phase: how far it got */
enum {
	KSP_EMPTY = 0, KSP_CHECKED = 1,     /* the CP as GPUFAST left it; both tables built and walked */
	KSP_TURNS = 2,                      /* rounds 1-4 done */
	KSP_KERNEL = 3,                     /* round 5 done: the kernel's table again */
	KSP_FAULTED = 4,                    /* round 6 submitted; the GPU is not touched again */
	KSP_DONE = 5                        /* the fault as expected, nothing of B's reached A */
};
/* reason: (round << 8) | the check that stopped it */
enum {
	KSPR_NONE = 0, KSPR_STATE = 1, KSPR_ACCESS = 2, KSPR_ALLOC = 3, KSPR_TABLE = 4, KSPR_WALK = 5,
	KSPR_SWITCH = 6, KSPR_TLB = 7, KSPR_PRIOR = 8, KSPR_TIMEOUT = 9, KSPR_FAULT = 10, KSPR_CONTENT = 11,
	KSPR_ISOLATION = 12, KSPR_LEAK = 13, KSPR_RESTORE = 14
};

struct kebab_gpu_space_round {
	uint32_t client;                    /* 0 the kernel's table, 1 A, 2 B */
	uint32_t asid, sequence, start, end, words, polls, tlb_polls;
	uint32_t reserved0, markers, mismatches, first_mismatch, first_value, reserved[3];
	uint64_t ttbr0, ttbr0_read, done_us, reserved64;
	kebab_gpu_irq_sample after;         /* when the fence landed (not in round 6) */
	uint32_t ring[16];
};

struct kebab_gpu_space_fault {
	uint32_t fsr, fsynr0, fsynr1, gfsr; /* bank 1's fault status, its syndromes, the global status */
	uint32_t landing, after;            /* A's page 2 and page 3 words after round 6 */
	uint32_t fence, shadow;             /* the fence page after round 6 */
	int32_t full_gate, cheap_gate;      /* both gates' answers after round 6 */
	uint32_t b_changed;                 /* B's words that changed in round 6 */
	uint32_t a_changed;                 /* A's, besides the landing and after words */
	uint32_t completed;                 /* round 6's fence landed */
	uint32_t polls, read_error, reserved;
	uint64_t far, wait_us;
};

struct kebab_gpu_space_observation {
	uint32_t magic, schema, bytes, result, phase, reason, touched, quarantined;
	uint32_t rounds, gpu_ended, restored, restore_error, first_sequence, start, table_error, freed;
	kebab_gpu_irq_sample restore;       /* before switching back after a failure */
	uint64_t epoch, elapsed_us, kernel_root_pa, kernel_ttbr0;
	uint64_t table_pa[2], ttbr0[2];     /* A, B */
	uint64_t bo_pa[2][4];
	uint64_t root_entry[2], l2_entry[2];
	kebab_gpu_irq_sample initial, back; /* before round 1; after round 5 */
	struct kebab_gpu_space_round round[KEBAB_GPU_SPACE_ROUNDS];
	struct kebab_gpu_space_fault fault;
	uint32_t ib_dwords[2], walked[2];
	uint32_t ib[2][KEBAB_GPU_SPACE_IB_DWORDS];  /* each client's last command buffer */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_space_round) == 224, "CAP51 round");
static_assert(sizeof(struct kebab_gpu_space_fault) == 80, "CAP51 fault");
static_assert(sizeof(struct kebab_gpu_space_observation) == 2496, "CAP51 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_space_prepare(void);
int kebab_a650_gpu_space_snapshot(struct kebab_gpu_space_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_SPACE_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Space.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_SPACE_H
#define KEBAB_NATIVE_A650_SPACE_H
/*
 * kebab 0057: stage 2 step 3, per-client tables (console GPUSPACE, once per boot, after GPUFAST).
 * Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Fast.h. It uses GPUMAP's buffers
 * and table entries (KGMAlloc(), KGMLeaves(), KGMClean()), GPUIRQ's samples and fault rule, the CP
 * gate, and GPUFAST's end state (ring word 215, fence 20,009).
 *
 * Memory stores: two new table chunks and two new buffers. SMMU stores: bank 1's TTBR0 (a client's
 * root and ASID, or the kernel's again), TLBIASID for that ASID and TLBSYNC. GPU stores: CP_RB_WPTR,
 * six times. Each submission starts with CP_EVENT_WRITE CACHE_INVALIDATE (0x31), as msm's
 * a6xx_set_pagetable() ends: nothing the UCHE kept under the last table is read under the next. The full gate's SMMU check (kebab_a650_gpu_oob_vm_live_check_locked()) accepts the
 * client table installed here through kvg_space_ttbr0, set in the same breath as the register.
 *
 * Round 6 makes A's command buffer read B's address, which A's table doesn't map: bank 1 records a
 * translation fault and nothing acknowledges it. After that nothing is written to the GPU or the
 * SMMU again (no switch back, no restore): only the fence page, bank 1's fault registers and both
 * gates' answers are read, then the CP is quarantined and the GPU ends for this boot. Any earlier
 * failure switches back to the kernel's table if the gate still allows it. All memory is kept once
 * the GPU has seen it.
 */
#include <kern/kebab_gpu_space.h>

enum {
    KSP_START = (KGF_END + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING,
    KSP_FIRST_SEQUENCE = KGF_LAST_SEQUENCE + KEBAB_GPU_FENCE_TOTAL + 1,
    KSP_GPU_PAGE = 4096,
    KSP_CPU_PAGE = 16384,
    KSP_PAGES = KEBAB_GPU_SPACE_BO_BYTES / KSP_GPU_PAGE,
    KSP_IB_PAGE = KSP_PAGES - 1,
    KSP_PAGE_WORDS = KSP_GPU_PAGE / 4,
    KSP_L2_INDEX = 256,
    KSP_INVALIDATE_WORDS = 2,
    KSP_CALL_WORDS = KSP_INVALIDATE_WORDS + 4 + 7,
    KSP_CACHE_INVALIDATE = 0x31,
    KSP_CLIENT_ROUNDS = 4,          /* rounds 1-4: A, B, A, B */
    KSP_KERNEL_ROUND = 4,           /* round 5 */
    KSP_FAULT_ROUND = 5,            /* round 6 */
    KSP_MARK_IB = 4 * KSP_IB_PAGE + 6,
    KSP_FAULT_IB = 6 + 4,
    KSP_WAIT_US = 100000,
    KSP_TLB_POLLS = 2000,           /* x 1 us, as GPUVM */
};
static_assert(KSP_START == 215 && KSP_FIRST_SEQUENCE == 20010, "the ring as GPUFAST leaves it");
static_assert(KSP_START + KEBAB_GPU_SPACE_ROUNDS * KSP_CALL_WORDS <= KEBAB_GPU_FENCE_RING, "no ring wrap");
static_assert(KSP_CALL_WORDS <= sizeof(((kebab_gpu_space_round *)0)->ring) / 4, "a round's ring words");
static_assert(KEBAB_GPU_SPACE_BO_BYTES == KEBAB_GPU_MAP_BO_BYTES, "GPUMAP's buffers");
static_assert(((KEBAB_GPU_SPACE_VA_A >> 21) & 511) == KSP_L2_INDEX && ((KEBAB_GPU_SPACE_VA_B >> 21) & 511) ==
    KSP_L2_INDEX && !(KEBAB_GPU_SPACE_VA_A >> 30) && !(KEBAB_GPU_SPACE_VA_B >> 30) &&
    ((KEBAB_GPU_SPACE_VA_B >> 12) & 511) >= KSP_PAGES, "both in one third-level table's range, apart");
static_assert(KSP_MARK_IB <= KEBAB_GPU_SPACE_IB_DWORDS && KSP_FAULT_IB <= KEBAB_GPU_SPACE_IB_DWORDS, "IB");

extern "C" int kebab_rpmh_gpu_cp_space(KebabA650CpOwnerToken *, uint32_t *, uint32_t *);

static kebab_gpu_space_observation *ksp_observation;
static uint32_t ksp_once;
static int ksp_result = EAGAIN;
static KGMBuffer ksp_table[2], ksp_bo[2];       /* A, B */

static int
KSPFail(kebab_gpu_space_observation *r, unsigned round, uint32_t reason, int error)
{
    if (!r->reason) {
        r->reason = reason | (round << 8);
    }
    return error;
}

static uint32_t
KSPVa(unsigned c)
{
    return c ? KEBAB_GPU_SPACE_VA_B : KEBAB_GPU_SPACE_VA_A;
}

static uint32_t
KSPAsid(unsigned client)
{
    return client == 1 ? KEBAB_GPU_SPACE_ASID_A : client == 2 ? KEBAB_GPU_SPACE_ASID_B :
        KEBAB_GPU_SPACE_ASID_KERNEL;
}

/* The fence page: what the CP wrote last, without touching the GPU */
static void
KSPFencePage(uint32_t *fence, uint32_t *shadow)
{
    KARAcquireNC();
    const auto *page = (const volatile uint32_t *)kvg_engine.backing.region[5].cpu;
    *shadow = page[0];
    *fence = page[1];
}

/* Client c's table: its own buffer at its address, the kernel's root entries 1-3, nothing else */
static void
KSPBuildTable(unsigned c, const volatile uint64_t *kernel_root)
{
    auto *root = (volatile uint64_t *)ksp_table[c].cpu;
    auto *l2 = root + KSP_PAGE_WORDS / 2;
    auto *l3 = root + KSP_PAGE_WORDS;
    const uint64_t pa = ksp_table[c].pa[0];
    for (unsigned i = 0; i < 3 * KSP_PAGE_WORDS / 2; ++i) {
        root[i] = 0;
    }
    root[0] = KGMTableEntry(pa + KSP_GPU_PAGE);
    for (unsigned i = 1; i < 4; ++i) {
        root[i] = kernel_root[i];
    }
    l2[KSP_L2_INDEX] = KGMTableEntry(pa + 2 * KSP_GPU_PAGE);
    KGMLeaves(l3 + ((KSPVa(c) >> 12) & 511), &ksp_bo[c], NULL);
    KGMClean(ksp_table[c].cpu, KSP_CPU_PAGE);
}

/* Client c's table walked as the SMMU will: every page of its buffer is the OS's own physical
 * address for that offset; the kernel's entries are the kernel's; nothing else, so the other
 * client's address is not mapped. */
static int
KSPWalk(unsigned c, const volatile uint64_t *kernel_root, uint32_t *walked)
{
    const auto *root = (const volatile uint64_t *)ksp_table[c].cpu;
    const auto *l2 = root + KSP_PAGE_WORDS / 2;
    const auto *l3 = root + KSP_PAGE_WORDS;
    const uint64_t pa = ksp_table[c].pa[0];
    const unsigned base = (KSPVa(c) >> 12) & 511;
    *walked = 0;
    if (root[0] != KGMTableEntry(pa + KSP_GPU_PAGE) || l2[KSP_L2_INDEX] != KGMTableEntry(pa + 2 * KSP_GPU_PAGE)) {
        return EFAULT;
    }
    for (unsigned i = 1; i < 512; ++i) {
        if (root[i] != (i < 4 ? kernel_root[i] : 0)) {
            return EFAULT;
        }
    }
    for (unsigned i = 0; i < 512; ++i) {
        if ((i != KSP_L2_INDEX && l2[i]) || ((i < base || i >= base + KSP_PAGES) && l3[i])) {
            return EFAULT;
        }
    }
    for (unsigned i = 0; i < KSP_PAGES; ++i) {
        const uint32_t va = KSPVa(c) + i * KSP_GPU_PAGE;
        const uint64_t entry = l3[(va >> 12) & 511];
        const uint64_t want = KGMPhysical(&ksp_bo[c], i * KSP_GPU_PAGE);
        if (!want || (entry & ~KG_PTE_PA) != (KGMLeaf(0) & ~KG_PTE_PA) || (entry & KG_PTE_PA) != want) {
            return EFAULT;
        }
        ++*walked;
    }
    /* The other client's address: not in this table */
    const uint32_t other = KSPVa(!c);
    return l3[(other >> 12) & 511] ? EFAULT : 0;
}

/* Bank 1's TLB for one ASID (every entry is not-global), then a sync: GPUVM's own two stores */
static int
KSPTlb(uint32_t asid, uint32_t *polls)
{
    int error = kebab_a650_gpu_oob_vm_ready_locked(&kvg_native.owner);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x9610, asid);   /* CB1 TLBIASID */
    }
    KVGNativeBarrier(NULL);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x97f0, 0);      /* CB1 TLBSYNC */
    }
    KVGNativeBarrier(NULL);
    for (uint32_t i = 0; !error && i < KSP_TLB_POLLS; ++i) {
        uint32_t status = 1;
        error = KHO_VM_R32(&kvg_native.owner, 0x97f4, &status); /* CB1 TLBSTATUS */
        ++*polls;
        if (!error && !(status & 1)) {
            return 0;
        }
        IODelay(1);
    }
    return error ? error : ETIMEDOUT;
}

/* With the CP idle: bank 1's TTBR0 to client's table (0: the kernel's) and its ASID's TLB
 * invalidated. The full gate passes before (on the table installed now) and after (on the new
 * one); kvg_space_ttbr0 tells its SMMU check which table that is. */
static int
KSPSwitch(kebab_gpu_space_observation *r, kebab_gpu_space_round *round, unsigned tag, unsigned client)
{
    const uint64_t ttbr0 = client ? r->ttbr0[client - 1] : r->kernel_ttbr0;
    round->client = client;
    round->asid = KSPAsid(client);
    round->ttbr0 = ttbr0;
    int error = KCPNativeGate(&kcp_native);
    if (error) {
        return KSPFail(r, tag, KSPR_ACCESS, error);
    }
    kvg_space_ttbr0 = client ? ttbr0 : 0;
    error = KVGNativeWrite64(&kvg_native, 0x9020, ttbr0);       /* CB1 TTBR0 */
    KVGNativeBarrier(NULL);
    if (!error) {
        error = KVGNativeRead64(&kvg_native, 0x9020, &round->ttbr0_read);
    }
    if (error || ((round->ttbr0_read ^ ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        return KSPFail(r, tag, KSPR_SWITCH, error ? error : EIO);
    }
    error = KSPTlb(round->asid, &round->tlb_polls);
    if (error) {
        return KSPFail(r, tag, KSPR_TLB, error);
    }
    error = KCPNativeGate(&kcp_native);
    return error ? KSPFail(r, tag, KSPR_ACCESS, error) : 0;
}

/* Client c's command buffer for round `tag`: a marker into each of its other fifteen pages, then its
 * secret copied from page 0 to page 1 */
static void
KSPBuildIb(kebab_gpu_space_observation *r, unsigned c, unsigned tag)
{
    uint32_t *ib = r->ib[c];
    const uint32_t va = KSPVa(c);
    for (unsigned page = 0; page < KSP_IB_PAGE; ++page) {
        uint32_t *p = ib + 4 * page;
        p[0] = KCPType7(0x3d, 3);                               /* CP_MEM_WRITE */
        p[1] = va + page * KSP_GPU_PAGE + KEBAB_GPU_SPACE_MARK_OFFSET;
        p[2] = 0;
        p[3] = KEBAB_GPU_SPACE_MARK(c + 1, tag, page);
    }
    uint32_t *p = ib + 4 * KSP_IB_PAGE;
    p[0] = KCPType7(0x73, 5);                                   /* CP_MEM_TO_MEM */
    p[1] = 0;
    p[2] = va + KSP_GPU_PAGE + KEBAB_GPU_SPACE_COPY_OFFSET;
    p[3] = 0;
    p[4] = va + KEBAB_GPU_SPACE_SRC_OFFSET;
    p[5] = 0;
    r->ib_dwords[c] = KSP_MARK_IB;
}

/* Round 6, A's: B's secret at B's address into A's page 2, then a word into A's page 3 */
static void
KSPBuildFaultIb(kebab_gpu_space_observation *r)
{
    uint32_t *p = r->ib[0];
    memset(p, 0, sizeof(r->ib[0]));
    p[0] = KCPType7(0x73, 5);                                   /* CP_MEM_TO_MEM */
    p[1] = 0;
    p[2] = KEBAB_GPU_SPACE_VA_A + 2 * KSP_GPU_PAGE + KEBAB_GPU_SPACE_LAND_OFFSET;
    p[3] = 0;
    p[4] = KEBAB_GPU_SPACE_VA_B + KEBAB_GPU_SPACE_SRC_OFFSET;
    p[5] = 0;
    p[6] = KCPType7(0x3d, 3);                                   /* CP_MEM_WRITE */
    p[7] = KEBAB_GPU_SPACE_VA_A + 3 * KSP_GPU_PAGE + KEBAB_GPU_SPACE_AFTER_OFFSET;
    p[8] = 0;
    p[9] = KEBAB_GPU_SPACE_AFTER;
    r->ib_dwords[0] = KSP_FAULT_IB;
}

static void
KSPWriteIb(const kebab_gpu_space_observation *r, unsigned c)
{
    auto *words = (volatile uint32_t *)(ksp_bo[c].cpu + KSP_IB_PAGE * KSP_GPU_PAGE);
    for (uint32_t w = 0; w < KSP_PAGE_WORDS; ++w) {
        words[w] = w < r->ib_dwords[c] ? r->ib[c][w] : KEBAB_GPU_SPACE_SENTINEL(c + 1);
    }
    KGMClean(ksp_bo[c].cpu, KEBAB_GPU_SPACE_BO_BYTES);
}

/* The last of rounds 0..done-1 (not round 6) in which client c ran, plus one; 0 if none */
static unsigned
KSPLastTag(unsigned c, unsigned done)
{
    unsigned tag = 0;
    for (unsigned n = 0; n < done && n < KSP_CLIENT_ROUNDS; ++n) {
        if (n % 2 == c) {
            tag = n + 1;
        }
    }
    return tag;
}

/* What word w of client c's buffer holds once rounds 0..done-1 are done (round 6 aside) */
static uint32_t
KSPExpected(const kebab_gpu_space_observation *r, unsigned c, unsigned done, uint32_t w)
{
    const uint32_t page = w / KSP_PAGE_WORDS, index = w % KSP_PAGE_WORDS;
    const unsigned tag = KSPLastTag(c, done);
    if (page == KSP_IB_PAGE) {
        return index < r->ib_dwords[c] ? r->ib[c][index] : KEBAB_GPU_SPACE_SENTINEL(c + 1);
    }
    if (page == 0 && index == KEBAB_GPU_SPACE_SRC_OFFSET / 4) {
        return KEBAB_GPU_SPACE_SECRET(c + 1);
    }
    if (page == 1 && index == KEBAB_GPU_SPACE_COPY_OFFSET / 4 && tag) {
        return KEBAB_GPU_SPACE_SECRET(c + 1);
    }
    if (index == KEBAB_GPU_SPACE_MARK_OFFSET / 4 && tag) {
        return KEBAB_GPU_SPACE_MARK(c + 1, tag, page);
    }
    return KEBAB_GPU_SPACE_SENTINEL(c + 1);
}

/* Both buffers, every word. In round 6 A's landing and after words are left to the caller. */
static uint32_t
KSPCompare(kebab_gpu_space_observation *r, kebab_gpu_space_round *round, unsigned c, unsigned done, bool fault)
{
    uint32_t changed = 0;
    KGMClean(ksp_bo[c].cpu, KEBAB_GPU_SPACE_BO_BYTES);
    const auto *words = (const volatile uint32_t *)ksp_bo[c].cpu;
    for (uint32_t w = 0; w < KEBAB_GPU_SPACE_BO_BYTES / 4; ++w) {
        if (fault && !c && (w == 2 * KSP_PAGE_WORDS + KEBAB_GPU_SPACE_LAND_OFFSET / 4 ||
            w == 3 * KSP_PAGE_WORDS + KEBAB_GPU_SPACE_AFTER_OFFSET / 4)) {
            continue;
        }
        const uint32_t value = words[w], want = KSPExpected(r, c, done, w);
        if (value != want) {
            if (!round->mismatches) {
                round->first_mismatch = (c << 24) | w;
                round->first_value = value;
            }
            ++round->mismatches;
            ++changed;
        } else if (w / KSP_PAGE_WORDS != KSP_IB_PAGE && (want & 0xffff0000u) == 0xa6580000u) {
            ++round->markers;                                   /* a marked page, not the IB's copy */
        }
    }
    return changed;
}

/* One submission: UCHE invalidated, the call into client c's command buffer (or none), a fence. Polled: the
 * interrupt stays masked (GPUFAST left the mask 0). Round 6 polls only the fence page. */
static int
KSPSubmit(kebab_gpu_space_observation *r, unsigned n, int c, bool fault)
{
    auto *round = &r->round[n];
    const unsigned tag = n + 1;
    uint32_t words = 0;
    round->sequence = KSP_FIRST_SEQUENCE + n;
    round->start = n ? r->round[n - 1].end : (uint32_t)KSP_START;
    round->ring[words++] = KCPType7(0x46, 1);                   /* CP_EVENT_WRITE */
    round->ring[words++] = KSP_CACHE_INVALIDATE;
    if (c >= 0) {
        round->ring[words++] = KCPType7(0x3f, 3);               /* CP_INDIRECT_BUFFER */
        round->ring[words++] = KSPVa(c) + KSP_IB_PAGE * KSP_GPU_PAGE;
        round->ring[words++] = 0;
        round->ring[words++] = r->ib_dwords[c];
    }
    KCPFenceWords(round->ring + words, round->sequence);
    round->words = words + 7;
    round->end = round->start + round->words;

    kebab_gpu_irq_sample prior = {};
    int error = KGQSample(&prior);
    if (error) {
        return KSPFail(r, tag, KSPR_ACCESS, error);
    }
    if (KGQFaulted(&prior, 0) || prior.wptr != round->start || prior.rptr != round->start ||
        prior.shadow != round->start || prior.fence != round->sequence - 1 || (prior.status & ~1u)) {
        return KSPFail(r, tag, KSPR_PRIOR, EIO);
    }
    const uintptr_t ring = kvg_engine.backing.region[0].cpu;
    memcpy((void *)(ring + round->start * 4), round->ring, round->words * 4);
    KGMClean(ring, 4096);
    error = KCPNativeGate(&kcp_native);
    if (error) {
        return KSPFail(r, tag, KSPR_ACCESS, error);
    }
    const uint64_t begin = KVGNativeNow(NULL);
    *(volatile uint32_t *)(kcp_native.base + KCP_CP_RB_WPTR * 4) = round->end;
    KCPNativeBarrier(&kcp_native);
    if (fault) {
        r->gpu_ended = 1;           /* from here on the GPU is not touched again */
        r->phase = KSP_FAULTED;
    }
    for (;;) {
        const uint64_t now = KVGNativeNow(NULL);
        ++round->polls;
        if (fault) {
            KSPFencePage(&r->fault.fence, &r->fault.shadow);
            ++r->fault.polls;
            if (r->fault.fence == round->sequence && r->fault.shadow == round->end) {
                r->fault.completed = 1;
                r->fault.wait_us = round->done_us = now >= begin ? now - begin : UINT64_MAX;
                return 0;
            }
            if (now < begin || now - begin >= KSP_WAIT_US) {
                r->fault.wait_us = now >= begin ? now - begin : UINT64_MAX;
                return 0;           /* a CP that stopped at the fault is a finding, not a failure */
            }
            IODelay(10);
            continue;
        }
        error = KGQSample(&round->after);
        if (error) {
            return KSPFail(r, tag, KSPR_ACCESS, error);
        }
        const auto &a = round->after;
        if (KGQFaulted(&a, 0) || a.wptr != round->end || a.rptr > round->end || a.fence > round->sequence) {
            return KSPFail(r, tag, KSPR_FAULT, EIO);
        }
        if (a.fence == round->sequence && a.rptr == round->end && a.shadow == round->end && !(a.status & ~1u)) {
            round->done_us = now >= begin ? now - begin : UINT64_MAX;
            return 0;
        }
        if (now < begin || now - begin >= KSP_WAIT_US) {
            return KSPFail(r, tag, KSPR_TIMEOUT, ETIMEDOUT);
        }
        IODelay(10);
    }
}

/* Rounds 1-5: A, B, A, B, then the kernel's table */
static int
KSPTurns(kebab_gpu_space_observation *r)
{
    for (unsigned n = 0; n <= KSP_KERNEL_ROUND; ++n) {
        auto *round = &r->round[n];
        const unsigned client = n < KSP_CLIENT_ROUNDS ? n % 2 + 1 : 0;
        if (client) {
            KSPBuildIb(r, client - 1, n + 1);
            KSPWriteIb(r, client - 1);
        }
        int error = KSPSwitch(r, round, n + 1, client);
        if (!error) {
            error = KSPSubmit(r, n, client ? (int)client - 1 : -1, false);
        }
        if (error) {
            return error;
        }
        KSPCompare(r, round, 0, n + 1, false);
        KSPCompare(r, round, 1, n + 1, false);
        if (round->mismatches) {
            return KSPFail(r, n + 1, KSPR_CONTENT, EIO);
        }
        r->rounds = n + 1;
        if (n == KSP_CLIENT_ROUNDS - 1) {
            r->phase = KSP_TURNS;
        }
    }
    int error = KGQSample(&r->back);
    if (error) {
        return KSPFail(r, KSP_KERNEL_ROUND + 1, KSPR_ACCESS, error);
    }
    if (KGQFaulted(&r->back, 0) || r->back.rptr != r->round[KSP_KERNEL_ROUND].end ||
        r->back.fence != r->round[KSP_KERNEL_ROUND].sequence || (r->back.status & ~1u) || kvg_space_ttbr0) {
        return KSPFail(r, KSP_KERNEL_ROUND + 1, KSPR_STATE, EIO);
    }
    r->phase = KSP_KERNEL;
    return 0;
}

/* Round 6: A reads B's address. Afterwards only memory, bank 1's fault registers and the gates are read. */
static int
KSPFault(kebab_gpu_space_observation *r)
{
    const unsigned n = KSP_FAULT_ROUND, tag = n + 1;
    auto *round = &r->round[n];
    auto *f = &r->fault;
    KSPBuildFaultIb(r);
    KSPWriteIb(r, 0);
    int error = KSPSwitch(r, round, tag, 1);
    if (!error) {
        error = KSPSubmit(r, n, 0, true);
    }
    if (error) {
        return error;
    }
    int read = KHO_VM_R32(&kvg_native.owner, 0x9058, &f->fsr);  /* CB1 FSR */
    if (!read) {
        read = KHO_VM_R64(&kvg_native.owner, 0x9060, &f->far);  /* CB1 FAR */
    }
    if (!read) {
        read = KHO_VM_R32(&kvg_native.owner, 0x9068, &f->fsynr0);
    }
    if (!read) {
        read = KHO_VM_R32(&kvg_native.owner, 0x906c, &f->fsynr1);
    }
    if (!read) {
        read = KHO_VM_R32(&kvg_native.owner, 0x48, &f->gfsr);   /* GFSR */
    }
    f->read_error = (uint32_t)read;
    f->full_gate = KCPNativeGate(&kcp_native);
    f->cheap_gate = KCPFastGate();
    f->a_changed = KSPCompare(r, round, 0, KSP_KERNEL_ROUND + 1, true);
    f->b_changed = KSPCompare(r, round, 1, KSP_KERNEL_ROUND + 1, false);
    const auto *a = (const volatile uint32_t *)ksp_bo[0].cpu;
    f->landing = a[2 * KSP_PAGE_WORDS + KEBAB_GPU_SPACE_LAND_OFFSET / 4];
    f->after = a[3 * KSP_PAGE_WORDS + KEBAB_GPU_SPACE_AFTER_OFFSET / 4];
    r->rounds = n + 1;
    if (f->landing == KEBAB_GPU_SPACE_SECRET(2)) {
        return KSPFail(r, tag, KSPR_LEAK, EIO);
    }
    /* A translation fault (and nothing else) at B's secret's page, no global fault, both gates
     * closed by it, nothing else written */
    if (read || (KFContextFaultBits(f->fsr) & ~0x80000000u) != 0x2 ||
        (f->far & ~(uint64_t)(KSP_GPU_PAGE - 1)) != KEBAB_GPU_SPACE_VA_B || f->gfsr || !f->full_gate ||
        !f->cheap_gate || f->b_changed || f->a_changed) {
        return KSPFail(r, tag, KSPR_ISOLATION, EIO);
    }
    r->phase = KSP_DONE;
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_space()), on the console thread */
extern "C" int kebab_a650_gpu_space_locked(uint32_t *touched, uint32_t *ended);
extern "C" int
kebab_a650_gpu_space_locked(uint32_t *touched, uint32_t *ended)
{
    auto *r = ksp_observation;
    if (!touched || *touched || !ended || *ended || !r) {
        return ENOTSUP;
    }
    if (__atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || kvg_space_ttbr0 ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified ||
        !ksp_table[0].memory || !ksp_table[1].memory || !ksp_bo[0].memory || !ksp_bo[1].memory) {
        return KSPFail(r, 0, KSPR_STATE, ENOTSUP);
    }
    const uint64_t begin = KVGNativeNow(NULL);
    r->epoch = kcp_native.observation->receipt.epoch;

    /* Bank 1's own table, through the backing's token, and the TTBR0 GPUVM installed */
    uintptr_t root_cpu = 0;
    uint64_t root_pa = 0;
    r->table_error = (uint32_t)kebab_a650_gpu_backing_table(&kvg_native.bo, &root_cpu, &root_pa);
    if (r->table_error || !root_cpu || root_pa != kvg_engine.backing.root_physical) {
        return KSPFail(r, 0, KSPR_TABLE, EPERM);
    }
    const auto *kernel_root = (const volatile uint64_t *)root_cpu;
    r->kernel_root_pa = root_pa;
    r->kernel_ttbr0 = root_pa | ((uint64_t)KEBAB_GPU_SPACE_ASID_KERNEL << 48);
    uint64_t live = 0;
    int error = KCPNativeGate(&kcp_native);
    if (!error) {
        error = KVGNativeRead64(&kvg_native, 0x9020, &live);
    }
    if (error) {
        return KSPFail(r, 0, KSPR_ACCESS, error);
    }
    const uint64_t mask = KG_PTE_PA | 0xffff000000000000ULL;
    if (((live ^ r->kernel_ttbr0) & mask) || ((kvg_engine.after.cb[1].ttbr0 ^ r->kernel_ttbr0) & mask) ||
        kernel_root[0] || !kernel_root[2]) {
        return KSPFail(r, 0, KSPR_TABLE, EEXIST);
    }

    /* The CP as GPUFAST left it: idle at ring word 215, fence 20,009, mask and status 0, no fault */
    error = KGQSample(&r->initial);
    if (error) {
        return KSPFail(r, 0, KSPR_ACCESS, error);
    }
    if (KGQFaulted(&r->initial, 0) || r->initial.wptr != KSP_START || r->initial.rptr != KSP_START ||
        r->initial.shadow != KSP_START || r->initial.fence != KSP_FIRST_SEQUENCE - 1 ||
        (r->initial.status & ~1u) || r->initial.rbbm_irq) {
        return KSPFail(r, 0, KSPR_STATE, EIO);
    }

    /* Built while nothing points at them: the buffers (sentinel, secret), both tables, walked */
    for (unsigned c = 0; c < 2; ++c) {
        auto *words = (volatile uint32_t *)ksp_bo[c].cpu;
        for (uint32_t w = 0; w < KEBAB_GPU_SPACE_BO_BYTES / 4; ++w) {
            words[w] = KEBAB_GPU_SPACE_SENTINEL(c + 1);
        }
        words[KEBAB_GPU_SPACE_SRC_OFFSET / 4] = KEBAB_GPU_SPACE_SECRET(c + 1);
        r->ib_dwords[c] = 0;
        KGMClean(ksp_bo[c].cpu, KEBAB_GPU_SPACE_BO_BYTES);
        KSPBuildTable(c, kernel_root);
        r->table_pa[c] = ksp_table[c].pa[0];
        r->ttbr0[c] = r->table_pa[c] | ((uint64_t)KSPAsid(c + 1) << 48);
        r->root_entry[c] = ((const volatile uint64_t *)ksp_table[c].cpu)[0];
        r->l2_entry[c] = ((const volatile uint64_t *)ksp_table[c].cpu)[KSP_PAGE_WORDS / 2 + KSP_L2_INDEX];
        for (unsigned page = 0; page < KEBAB_GPU_MAP_CPU_PAGES; ++page) {
            r->bo_pa[c][page] = ksp_bo[c].pa[page];
        }
        if (KSPWalk(c, kernel_root, &r->walked[c])) {
            return KSPFail(r, 0, KSPR_WALK, EFAULT);
        }
    }
    r->phase = KSP_CHECKED;

    *touched = r->touched = 1;
    error = KSPTurns(r);
    if (!error) {
        error = KSPFault(r);
    }
    if (error && !r->gpu_ended && kvg_space_ttbr0) {
        /* Back to the kernel's table, only with the CP idle and unfaulted and the gate allowing it */
        int back_error = KGQSample(&r->restore);
        if (!back_error && (KGQFaulted(&r->restore, 0) || r->restore.rptr != r->restore.wptr ||
            r->restore.shadow != r->restore.wptr || (r->restore.status & ~1u))) {
            back_error = EBUSY;
        }
        if (!back_error) {
            kebab_gpu_space_round back = {};
            back_error = KSPSwitch(r, &back, 0, 0);
        }
        r->restore_error = (uint32_t)back_error;
        r->restored = !back_error && !kvg_space_ttbr0;
    }
    *ended = r->gpu_ended;
    const uint64_t end = KVGNativeNow(NULL);
    r->elapsed_us = end >= begin ? end - begin : UINT64_MAX;
    return error;
}

extern "C" int
kebab_a650_gpu_space_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&ksp_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? ksp_result : EBUSY;
    }
    ksp_observation = (kebab_gpu_space_observation *)IOMalloc(sizeof(*ksp_observation));
    if (!ksp_observation) {
        error = ENOMEM;
    } else {
        auto *r = ksp_observation;
        memset(r, 0, sizeof(*r));
        r->magic = KEBAB_GPU_SPACE_MAGIC;
        r->schema = KEBAB_GPU_SPACE_SCHEMA;
        r->bytes = sizeof(*r);
        r->first_sequence = KSP_FIRST_SEQUENCE;
        r->start = KSP_START;
        if (PAGE_SIZE != KSP_CPU_PAGE) {
            error = KSPFail(r, 0, KSPR_STATE, ENOTSUP);
        }
        for (unsigned c = 0; c < 2 && !error; ++c) {
            error = KGMAlloc(&ksp_table[c], KSP_CPU_PAGE);
            if (!error) {
                error = KGMAlloc(&ksp_bo[c], KEBAB_GPU_SPACE_BO_BYTES);
            }
        }
        if (error && !r->reason) {
            KSPFail(r, 0, KSPR_ALLOC, error);
        }
        uint32_t touched = 0, ended = 0;
        if (!error) {
            error = kebab_rpmh_gpu_cp_space(&kcp_native.owner, &touched, &ended);
            r->quarantined = touched && (error || ended);
        }
        /* Freed only if the GPU never saw them: afterwards bank 1 may still point at A's table */
        if (!r->touched) {
            for (unsigned c = 0; c < 2; ++c) {
                KGMFree(&ksp_table[c]);
                KGMFree(&ksp_bo[c]);
            }
            r->freed = 1;
        }
        r->result = (uint32_t)error;
    }
    ksp_result = error;
    __atomic_store_n(&ksp_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_space_snapshot(kebab_gpu_space_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!ksp_observation) {
        return ksp_result;
    }
    memcpy(out, ksp_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_SPACE_H */
''',
}

EDITS = {
    'iokit/Kernel/arm/KebabNativeA650GpuOob.h': [
        ('extern "C" int kebab_a650_gpu_oob_vm_live_check_locked(const KebabA650GpuVmOwnerToken*vm)\n',
         '/* kebab 0057: bank 1\'s TTBR0 while a client\'s table is installed (GPUSPACE,\n'
         ' * KebabNativeA650Space.h), set with the register under the GPU owner\'s lock; 0 while the\n'
         ' * kernel\'s table is. The live check compares bank 1 with it. */\n'
         'static uint64_t kvg_space_ttbr0;\n'
         'extern "C" int kebab_a650_gpu_oob_vm_live_check_locked(const KebabA650GpuVmOwnerToken*vm)\n'),
        ('  if((wide^kvg_engine.after.cb[n].ttbr0)&(KG_PTE_PA|0xffff000000000000ULL))return 13;\n',
         '  if((wide^(n==1 && kvg_space_ttbr0?kvg_space_ttbr0:kvg_engine.after.cb[n].ttbr0))&(KG_PTE_PA|0xffff000000000000ULL))'
         'return 13;   /* kebab 0057 */\n'),
    ],
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>50)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>51)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_fast.h \\\n', '\tkebab_gpu_fast.h \\\n\tkebab_gpu_space.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Fast.h"         /* kebab 0056 */\n',
         '#include "KebabNativeA650Fast.h"         /* kebab 0056 */\n'
         '#include "KebabNativeA650Space.h"        /* kebab 0057 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
''', '''    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0057: GPUSPACE, on the CP GPUFAST left: the same lock and CP checks. Its last round faults
 * bank 1 on purpose and nothing acknowledges the fault, so once it has run (*ended) the CP is
 * quarantined whatever the result, as after any failure that touched the GPU: the GPU ends for
 * this boot (KebabNativeA650Space.h). */
extern int kebab_a650_gpu_space_locked(uint32_t *, uint32_t *);
int kebab_rpmh_gpu_cp_space(KebabA650CpOwnerToken *token, uint32_t *touched, uint32_t *ended);
int
kebab_rpmh_gpu_cp_space(KebabA650CpOwnerToken *token, uint32_t *touched, uint32_t *ended)
{
    if (!touched || *touched || !ended || *ended || !KARSourceBound() || kebab_a650_zap_render_gate()) {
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
        error = kebab_a650_gpu_space_locked(touched, ended);
    }
    if ((error && *touched) || *ended) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));     /* 14: EFAULT, the fault round */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_FAST 114u          /* kebab 0056 */\n'
         'extern void kebab_a650_gpu_fast_hold_prepare(void);\n',
         '#define UD_GPU_FAST 114u          /* kebab 0056 */\n'
         'extern void kebab_a650_gpu_fast_hold_prepare(void);\n'
         '#define UD_GPU_SPACE 115u         /* kebab 0057 */\n'
         'extern void kebab_a650_gpu_space_hold_prepare(void);\n'),
        ('    if(received==8 && !memcmp(buf,"GPUFAST\\n",8))return UD_GPU_FAST;          /* kebab 0056 */\n',
         '    if(received==8 && !memcmp(buf,"GPUFAST\\n",8))return UD_GPU_FAST;          /* kebab 0056 */\n'
         '    if(received==9 && !memcmp(buf,"GPUSPACE\\n",9))return UD_GPU_SPACE;        /* kebab 0057 */\n'),
        ('\t} else if (command == UD_GPU_FAST) {         /* kebab 0056 */\n'
         '\t\tkebab_a650_gpu_fast_hold_prepare();\n',
         '\t} else if (command == UD_GPU_FAST) {         /* kebab 0056 */\n'
         '\t\tkebab_a650_gpu_fast_hold_prepare();\n'
         '\t} else if (command == UD_GPU_SPACE) {        /* kebab 0057 */\n'
         '\t\tkebab_a650_gpu_space_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''        printf("KEBAB GPUFAST: end; result=%d;\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
''', r'''        printf("KEBAB GPUFAST: end; result=%d;\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0057: GPUSPACE. The tables, each round, the fault, then the end line, the last one. No
 * physical addresses: those are in the record (capture source 51). */
#include <kern/kebab_gpu_space.h>
extern "C" void
kebab_a650_gpu_space_hold_prepare(void)
{
    const int result = kebab_a650_gpu_space_prepare();
    auto *r = (kebab_gpu_space_observation *)IOMalloc(sizeof(kebab_gpu_space_observation));
    if (r && !kebab_a650_gpu_space_snapshot(r)) {
        printf("KEBAB GPUSPACE: tables; walked=%u,%u asid=%u,%u kernel_asid=%u start=%u first_sequence=%u "
            "table_error=%u\n", r->walked[0], r->walked[1], (unsigned)(r->ttbr0[0] >> 48),
            (unsigned)(r->ttbr0[1] >> 48), (unsigned)(r->kernel_ttbr0 >> 48), r->start, r->first_sequence,
            r->table_error);
        const unsigned shown = r->rounds > (r->reason >> 8) ? r->rounds : (r->reason >> 8);   /* and a failed one */
        for (unsigned n = 0; n < shown && n < KEBAB_GPU_SPACE_ROUNDS; ++n) {
            const auto *x = &r->round[n];
            printf("KEBAB GPUSPACE: round %u; client=%u asid=%u sequence=%u ring=%u..%u ttbr0_read=%u "
                "tlb_polls=%u polls=%u markers=%u mismatches=%u first=%#x,%#x done_us=%llu\n", n + 1,
                x->client, x->asid, x->sequence, x->start, x->end, x->ttbr0_read == x->ttbr0, x->tlb_polls,
                x->polls, x->markers, x->mismatches, x->first_mismatch, x->first_value,
                (unsigned long long)x->done_us);
        }
        const auto *f = &r->fault;
        printf("KEBAB GPUSPACE: fault; fsr=%#x far=%#llx fsynr0=%#x fsynr1=%#x gfsr=%#x read_error=%u "
            "landing=%#x after=%#x fence=%u shadow=%u completed=%u wait_us=%llu polls=%u gates=%d,%d "
            "changed=%u,%u\n", f->fsr, (unsigned long long)f->far, f->fsynr0, f->fsynr1, f->gfsr,
            f->read_error, f->landing, f->after, f->fence, f->shadow, f->completed,
            (unsigned long long)f->wait_us, f->polls, f->full_gate, f->cheap_gate, f->a_changed,
            f->b_changed);
        printf("KEBAB GPUSPACE: end; result=%d; phase=%u reason=%#x rounds=%u touched=%u quarantined=%u "
            "ended=%u restored=%u,%u freed=%u elapsed_us=%llu\n", result, r->phase, r->reason, r->rounds,
            r->touched, r->quarantined, r->gpu_ended, r->restored, r->restore_error, r->freed,
            (unsigned long long)r->elapsed_us);
    } else {
        printf("KEBAB GPUSPACE: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
'''),
        ('''    if(source==50) {        /* kebab 0056: GPUFAST */
''', '''    if(source==51) {        /* kebab 0057: GPUSPACE */
        if(argument)return 22;
        auto *data=(kebab_gpu_space_observation *)IOMalloc(sizeof(kebab_gpu_space_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_space_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=51;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==50) {        /* kebab 0056: GPUFAST */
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
        if 'kebab 0057' in text or 'kebab_gpu_space.h' in text:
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
