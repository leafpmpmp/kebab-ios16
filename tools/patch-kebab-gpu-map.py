#!/usr/bin/env python3
"""GPU page tables that grow and shrink while the GPU is live: stage 2, step 1 (kebab 0054).

GPUMAP (console command 112, once per boot, after GPUIRQ) changes context bank 1's own table (ASID 2,
32-bit GPU addresses, 4 KiB pages) under the CP that GPUIRQ left idle at ring word 474, fence 6.
Until now that table held only GPUVM's six fixed regions (root entry 2, 0x90000000-0x90021000) and
nothing was ever mapped or unmapped after GPUVM.

Before taking the GPU owner's lock it allocates a 16 KiB table chunk and two 64 KiB buffers (A, B),
each four 16 KiB CPU pages, not contiguous. Under the lock (kebab_rpmh_gpu_cp_map(), GPUIRQ's checks)
it checks the CP as GPUIRQ left it and that root entry 0 is empty, fills both buffers with a sentinel
and puts a command buffer in each one's last 4 KiB page (15 x CP_MEM_WRITE, a marker into each other
page). The chunk gives a second-level table (entry 256) and a third-level table for 0x20000000.
Then:

  - round 1: root entry 0 is hooked, the TLB invalidated (TLBIASID 2, TLBSYNC: GPUVM's own two
    stores) and the new tables walked on the CPU as the SMMU will: every 4 KiB page must be the
    OS's own physical address for that offset (getPhysicalSegment, independent of the 16 KiB
    split). The ring calls A's command buffer at 0x2000f000 (CP_INDIRECT_BUFFER) and fences 7;
  - round 2: A's sixteen entries cleared and invalidated, B's written and invalidated, walked; the
    same call runs B's command buffer (fence 8). A stale translation would leave B unmarked;
  - round 3: root entry 0 empty again, the chunk cleared, invalidated; one fence (9) on the fixed
    regions alone.

After each round's fence both buffers are read whole (invalidated first) and every word compared
with what it must hold. The buffers and the chunk are freed only if the GPU never saw them or
everything passed; after a failure past the first store the new tables are unhooked, the TLB
invalidated, the CP quarantined as GPUIRQ does and the memory kept. The interrupt stays masked
(GPUIRQ left the mask 0): completion is polled, as GPURENDER does.

CPU memory is cacheable and cleaned or invalidated around the GPU's use; the walk and the GPU are
non-cacheable (TCR IRGN0/ORGN0 0, MAIR index 0 = 0x44). The GPU's entries carry the fixed regions'
user attributes (KGAttrs(READ|WRITE)): unprivileged read/write, never executable, not global.

The record is capture source 48 (KGM1, 1,584 B; the capture protocol's last source becomes 48);
its reason field names the check that stopped it. KebabA650GpuBacking gains
kebab_a650_gpu_backing_table(): bank 1's root table (CPU address and physical address) for the
holder of the published backing token.

usage: patch-kebab-gpu-map.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_map.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0054: GPUMAP's record (console GPUMAP, capture source 48). Stage 2 step 1: the GPU's page
 * table grows and shrinks while the GPU is live. On the CP that GPUIRQ left (idle at ring word 474,
 * fence 6), in context bank 1's own table (ASID 2, 32-bit GPU addresses, 4 KiB pages):
 *
 *   - a new 16 KiB table chunk gives a second-level table for root entry 0 and a third-level table
 *     for 0x20000000; root entry 0 was empty. Two 64 KiB buffers (A, B) are four 16 KiB CPU pages
 *     each, mapped as sixteen 4 KiB GPU pages; the CPU walks the new tables and checks every page
 *     against the OS's own physical address before the GPU sees it;
 *   - round 1: A at 0x20000000; the CP calls a command buffer that lives in A's last page and
 *     writes a marker into each of A's other fifteen pages (fence 7);
 *   - round 2: A unmapped, the TLB invalidated (TLBIASID 2, TLBSYNC), B mapped at the same address;
 *     the same call now runs B's command buffer and marks B (fence 8). A stale translation would
 *     leave B unmarked;
 *   - round 3: B unmapped, the new tables unhooked (root entry 0 empty again), the TLB invalidated;
 *     one fence (9) shows the original mappings still work. Then the buffers and the chunk are freed.
 *
 * CPU memory is cacheable and cleaned or invalidated around the GPU's use; the GPU maps it Normal
 * non-cacheable, read/write, unprivileged, never executable (the existing regions' attributes).
 */
#ifndef KEBAB_GPU_MAP_H
#define KEBAB_GPU_MAP_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>

#define KEBAB_GPU_MAP_MAGIC     0x314d474bu     /* "KGM1" */
#define KEBAB_GPU_MAP_SCHEMA    1u
#define KEBAB_GPU_MAP_VA        0x20000000u     /* root entry 0, second-level entry 256 */
#define KEBAB_GPU_MAP_BO_BYTES  65536u
#define KEBAB_GPU_MAP_GPU_PAGES 16u             /* 4 KiB */
#define KEBAB_GPU_MAP_CPU_PAGES 4u              /* 16 KiB */
#define KEBAB_GPU_MAP_ROUNDS    3u
#define KEBAB_GPU_MAP_IB_DWORDS 60u             /* 15 x CP_MEM_WRITE (4 dwords) */
#define KEBAB_GPU_MAP_RING      12u             /* ring words kept per round (11 used) */
#define KEBAB_GPU_MAP_MARK_OFFSET 0x40u         /* the marker's byte offset in each 4 KiB page */
#define KEBAB_GPU_MAP_MARK(round, page) (0xa6510000u | ((uint32_t)(round) << 8) | (uint32_t)(page))
#define KEBAB_GPU_MAP_SENTINEL(bo) ((bo) ? 0xa55aa55au : 0x5aa55aa5u)

/* phase: how far it got (KGM_DONE when everything passed) */
enum {
	KGM_EMPTY = 0, KGM_CHECKED = 1, KGM_MAPPED = 2, KGM_ROUND1 = 3, KGM_REMAPPED = 4, KGM_ROUND2 = 5,
	KGM_UNMAPPED = 6, KGM_ROUND3 = 7, KGM_DONE = 8
};
/* reason: the check that stopped it (round number << 8 for a round's checks) */
enum {
	KGMR_NONE = 0, KGMR_STATE = 1, KGMR_ALLOC = 2, KGMR_TABLE = 3, KGMR_WALK = 4, KGMR_TLB = 5,
	KGMR_PRIOR = 6, KGMR_TIMEOUT = 7, KGMR_FAULT = 8, KGMR_CONTENT = 9, KGMR_ACCESS = 10,
	KGMR_RESTORE = 11
};

struct kebab_gpu_map_round {
	uint32_t sequence, start, end, polls;
	uint32_t tlb_polls, mismatches, first_mismatch, first_value;    /* first_mismatch: bo << 24 | word */
	uint32_t markers, words, walked, reserved;
	uint64_t done_us, reserved64;
	struct kebab_gpu_irq_sample after;
	uint32_t ring[KEBAB_GPU_MAP_RING];
};

struct kebab_gpu_map_observation {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, touched, quarantined;
	uint32_t freed, rounds, root_index, l2_index;
	uint32_t gpu_pages, cpu_page_bytes, table_error, restored;
	uint64_t epoch, elapsed_us;
	uint64_t root_pa, table_pa;
	uint64_t root_before, root_entry, root_after, l2_entry;
	uint64_t bo_pa[2][KEBAB_GPU_MAP_CPU_PAGES];
	uint64_t pte[2][KEBAB_GPU_MAP_GPU_PAGES];
	struct kebab_gpu_irq_sample initial, final;
	struct kebab_gpu_map_round round[KEBAB_GPU_MAP_ROUNDS];
	uint32_t ib[2][KEBAB_GPU_MAP_IB_DWORDS];
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_map_round) == 176, "CAP48 round176");
static_assert(sizeof(struct kebab_gpu_map_observation) == 1584, "CAP48 schema1 bytes");
extern "C" {
#else
_Static_assert(sizeof(struct kebab_gpu_map_observation) == 1584, "CAP48 schema1 bytes");
#endif
int kebab_a650_gpu_map_prepare(void);
int kebab_a650_gpu_map_snapshot(struct kebab_gpu_map_observation *);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_MAP_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Map.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_MAP_H
#define KEBAB_NATIVE_A650_MAP_H
/*
 * kebab 0054: stage 2 step 1, GPU page tables that grow and shrink (console GPUMAP, once per boot,
 * after GPUIRQ). Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Irq.h: it uses that
 * file's sampling and fault rule (KGQSample(), KGQFaulted()), the CP access (kcp_native and its
 * gate), the owned backing and SMMU mapping (kvg_engine, kvg_native) and GPUIRQ's final state.
 *
 * Memory stores: root entry 0 of context bank 1's table (empty before and after) and the new 16 KiB
 * table chunk. SMMU stores: bank 1's TLBIASID (ASID 2) and TLBSYNC, as GPUVM already does. GPU
 * stores: CP_RB_WPTR, three times. Everything runs on the console thread under the GPU owner's lock
 * and the CP's gate (kebab_rpmh_gpu_cp_map()). No retry, no reset: a failure after root entry 0 was
 * written unhooks the new tables again, invalidates the TLB and quarantines the CP as GPUIRQ does;
 * the buffers are then kept, never freed.
 */
#include <kern/kebab_gpu_map.h>
#ifndef KGM_HOST
#include <IOKit/IOBufferMemoryDescriptor.h>
#endif

enum {
    KGM_START = KGQ_START + KEBAB_GPU_IRQ_ROUNDS * KEBAB_GPU_IRQ_WORDS,   /* 474, where GPUIRQ ended */
    KGM_FIRST_SEQUENCE = KAR_PASSES + 3 + KEBAB_GPU_IRQ_ROUNDS,           /* 7, after GPUIRQ's 5 and 6 */
    KGM_CPU_PAGE = 16384,
    KGM_GPU_PAGE = 4096,
    KGM_ROOT_INDEX = KEBAB_GPU_MAP_VA >> 30,
    KGM_L2_INDEX = (KEBAB_GPU_MAP_VA >> 21) & 511,
    KGM_IB_PAGE = KEBAB_GPU_MAP_GPU_PAGES - 1,                           /* the command buffer's page */
    KGM_CALL_WORDS = 4 + 7,
    KGM_WAIT_US = 100000,
    KGM_TLB_POLLS = 2000,                                                /* x 1 us, as GPUVM */
};
static_assert(KGM_START + 2 * KGM_CALL_WORDS + 7 < 1024, "no ring wrap");
static_assert(KGM_CALL_WORDS <= KEBAB_GPU_MAP_RING, "ring words kept");
static_assert(KEBAB_GPU_MAP_BO_BYTES == KEBAB_GPU_MAP_CPU_PAGES * KGM_CPU_PAGE, "16 KiB CPU pages");
static_assert(KEBAB_GPU_MAP_BO_BYTES == KEBAB_GPU_MAP_GPU_PAGES * KGM_GPU_PAGE, "4 KiB GPU pages");
static_assert(KEBAB_GPU_MAP_IB_DWORDS == 4 * KGM_IB_PAGE, "one CP_MEM_WRITE per other page");
static_assert(KGM_ROOT_INDEX == 0 && KGM_L2_INDEX == 256 && !(KEBAB_GPU_MAP_VA & 0x1fffff),
    "a 2 MiB block in a 1 GiB slot the fixed regions (root entry 2) don't use");

/* A kernel buffer of whole 16 KiB CPU pages; pa: each CPU page's physical address */
struct KGMBuffer {
    void *memory;
    uintptr_t cpu;
    uint32_t bytes, prepared;
    uint64_t pa[KEBAB_GPU_MAP_CPU_PAGES];
};

static kebab_gpu_map_observation *kgm_observation;
static uint32_t kgm_once;
static int kgm_result = EAGAIN;
static KGMBuffer kgm_bo[2], kgm_table;

static int KGMAlloc(KGMBuffer *, uint32_t);
static uint64_t KGMPhysical(const KGMBuffer *, uint32_t);
static void KGMFree(KGMBuffer *);
static void KGMClean(uintptr_t, uint32_t);
extern "C" int kebab_rpmh_gpu_cp_map(KebabA650CpOwnerToken *, uint32_t *);

#ifndef KGM_HOST
/* Not contiguous: each 16 KiB page on its own, the way a client's buffer will be */
static int
KGMAlloc(KGMBuffer *b, uint32_t bytes)
{
    if (!bytes || bytes % KGM_CPU_PAGE || bytes / KGM_CPU_PAGE > KEBAB_GPU_MAP_CPU_PAGES) {
        return EINVAL;
    }
    IOBufferMemoryDescriptor *m = IOBufferMemoryDescriptor::withOptions(
        kIODirectionInOut | kIOMemoryMapperNone, bytes, KGM_CPU_PAGE);
    if (!m) {
        return ENOMEM;
    }
    b->memory = m;
    b->bytes = bytes;
    b->cpu = (uintptr_t)m->getBytesNoCopy();
    if (m->getLength() != bytes || !b->cpu || (b->cpu & (KGM_CPU_PAGE - 1))) {
        return EFAULT;
    }
    if (m->prepare(kIODirectionInOut)) {
        return EIO;
    }
    b->prepared = 1;
    for (uint32_t page = 0; page < bytes / KGM_CPU_PAGE; ++page) {
        IOByteCount extent = 0;
        const uint64_t pa = m->getPhysicalSegment(page * KGM_CPU_PAGE, &extent, kIOMemoryMapperNone);
        if (!pa || (pa & (KGM_CPU_PAGE - 1)) || extent < KGM_CPU_PAGE || pa < 0x20000 ||
            pa > KG_PA_LIMIT - KGM_CPU_PAGE) {
            return EFAULT;
        }
        b->pa[page] = pa;
    }
    memset((void *)b->cpu, 0, bytes);
    return 0;
}

/* The OS's own answer for one 4 KiB GPU page, independent of the 16 KiB split */
static uint64_t
KGMPhysical(const KGMBuffer *b, uint32_t offset)
{
    IOByteCount extent = 0;
    const uint64_t pa = ((IOBufferMemoryDescriptor *)b->memory)->getPhysicalSegment(offset, &extent,
        kIOMemoryMapperNone);
    return extent >= KGM_GPU_PAGE ? pa : 0;
}

static void
KGMFree(KGMBuffer *b)
{
    auto *m = (IOBufferMemoryDescriptor *)b->memory;
    if (m) {
        if (b->prepared) {
            m->complete(kIODirectionInOut);
        }
        m->release();
    }
    memset(b, 0, sizeof(*b));
}

/* Clean and invalidate to the point of coherency: the SMMU walks and the GPU reads and writes
 * these non-cacheable (TCR IRGN0/ORGN0 0, MAIR index 0 = 0x44) */
static void
KGMClean(uintptr_t cpu, uint32_t bytes)
{
    flush_dcache((vm_offset_t)cpu, bytes, 0);
    KCPNativeBarrier(&kcp_native);
}
#endif /* !KGM_HOST */

static int
KGMFail(kebab_gpu_map_observation *r, unsigned round, uint32_t reason, int error)
{
    if (!r->reason) {
        r->reason = reason | (round << 8);
    }
    return error;
}

static uint64_t
KGMTableEntry(uint64_t pa)
{
    return (pa & KG_PTE_PA) | 3;
}

/* The fixed regions' user attributes: valid page, AF, inner shareable, not global, unprivileged
 * read/write, never executable, MAIR index 0 */
static uint64_t
KGMLeaf(uint64_t pa)
{
    return (pa & KG_PTE_PA) | KGAttrs(KG_READ | KG_WRITE);
}

/* Sixteen 4 KiB GPU pages from four 16 KiB CPU pages */
static void
KGMLeaves(volatile uint64_t *l3, const KGMBuffer *b, uint64_t *kept)
{
    static_assert(KGM_CPU_PAGE / KGM_GPU_PAGE == 4, "four GPU pages per CPU page");
    for (unsigned i = 0; i < KEBAB_GPU_MAP_GPU_PAGES; ++i) {
        const uint64_t pa = b->pa[i / 4] + (uint64_t)(i % 4) * KGM_GPU_PAGE;
        l3[i] = KGMLeaf(pa);
        if (kept) {
            kept[i] = KGMLeaf(pa);
        }
    }
}

/* The new tables walked as the SMMU will below root entry 0, every GPU page compared with the
 * OS's own physical address. Nothing else may be in them. */
static int
KGMWalk(const KGMBuffer *b, uint32_t *walked)
{
    const auto *l2 = (const volatile uint64_t *)kgm_table.cpu;
    const auto *l3 = (const volatile uint64_t *)(kgm_table.cpu + KGM_GPU_PAGE);
    *walked = 0;
    if (l2[KGM_L2_INDEX] != KGMTableEntry(kgm_table.pa[0] + KGM_GPU_PAGE)) {
        return EFAULT;
    }
    for (unsigned i = 0; i < KGM_GPU_PAGE / 8; ++i) {
        if ((i != KGM_L2_INDEX && l2[i]) || (i >= KEBAB_GPU_MAP_GPU_PAGES && l3[i])) {
            return EFAULT;
        }
    }
    for (unsigned i = 0; i < KEBAB_GPU_MAP_GPU_PAGES; ++i) {
        const uint32_t va = KEBAB_GPU_MAP_VA + i * KGM_GPU_PAGE;
        const uint64_t entry = l3[(va >> 12) & 511];
        const uint64_t want = KGMPhysical(b, i * KGM_GPU_PAGE);
        if (!want || (va >> 30) != KGM_ROOT_INDEX || ((va >> 21) & 511) != KGM_L2_INDEX ||
            (entry & ~KG_PTE_PA) != (KGMLeaf(0) & ~KG_PTE_PA) || (entry & KG_PTE_PA) != want) {
            return EFAULT;
        }
        ++*walked;
    }
    return 0;
}

/* Bank 1's TLB for ASID 2 (every entry is not-global), then a sync: GPUVM's own two stores */
static int
KGMTlb(uint32_t *polls)
{
    int error = kebab_a650_gpu_oob_vm_ready_locked(&kvg_native.owner);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x9610, 2);       /* CB1 TLBIASID */
    }
    KVGNativeBarrier(NULL);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x97f0, 0);       /* CB1 TLBSYNC */
    }
    KVGNativeBarrier(NULL);
    for (uint32_t i = 0; !error && i < KGM_TLB_POLLS; ++i) {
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

/* 15 x CP_MEM_WRITE: buffer bo's marker for this round into each of its other pages */
static void
KGMBuildIb(uint32_t *ib, unsigned bo)
{
    for (unsigned page = 0; page < KGM_IB_PAGE; ++page) {
        uint32_t *p = ib + 4 * page;
        p[0] = KCPType7(0x3d, 3);
        p[1] = KEBAB_GPU_MAP_VA + page * KGM_GPU_PAGE + KEBAB_GPU_MAP_MARK_OFFSET;
        p[2] = 0;
        p[3] = KEBAB_GPU_MAP_MARK(bo + 1, page);
    }
}

/* What every word of buffer bo holds once round `round` (1..3) is done */
static uint32_t
KGMExpected(const kebab_gpu_map_observation *r, unsigned bo, unsigned round, uint32_t word)
{
    const uint32_t page = word / (KGM_GPU_PAGE / 4), index = word % (KGM_GPU_PAGE / 4);
    if (page == KGM_IB_PAGE) {
        return index < KEBAB_GPU_MAP_IB_DWORDS ? r->ib[bo][index] : KEBAB_GPU_MAP_SENTINEL(bo);
    }
    if (index == KEBAB_GPU_MAP_MARK_OFFSET / 4 && round >= bo + 1) {
        return KEBAB_GPU_MAP_MARK(bo + 1, page);
    }
    return KEBAB_GPU_MAP_SENTINEL(bo);
}

/* Both buffers, every word, after the round's fence */
static int
KGMCheck(kebab_gpu_map_observation *r, unsigned n)
{
    auto *round = &r->round[n];
    for (unsigned bo = 0; bo < 2; ++bo) {
        KGMClean(kgm_bo[bo].cpu, KEBAB_GPU_MAP_BO_BYTES);
        const auto *words = (const volatile uint32_t *)kgm_bo[bo].cpu;
        for (uint32_t w = 0; w < KEBAB_GPU_MAP_BO_BYTES / 4; ++w) {
            const uint32_t value = words[w], want = KGMExpected(r, bo, n + 1, w);
            if (value != want) {
                if (!round->mismatches) {
                    round->first_mismatch = (bo << 24) | w;
                    round->first_value = value;
                }
                ++round->mismatches;
            } else if ((want & 0xffff0000u) == 0xa6510000u && (w % (KGM_GPU_PAGE / 4)) ==
                KEBAB_GPU_MAP_MARK_OFFSET / 4 && w / (KGM_GPU_PAGE / 4) != KGM_IB_PAGE) {
                ++round->markers;
            }
        }
    }
    return round->mismatches ? KGMFail(r, n + 1, KGMR_CONTENT, EIO) : 0;
}

/* One submission: the call into the mapped buffer's command buffer (rounds 1 and 2) and a fence.
 * Polled, as GPURENDER does: the interrupt stays masked (GPUIRQ left the mask 0). */
static int
KGMSubmit(kebab_gpu_map_observation *r, unsigned n, bool call)
{
    auto *round = &r->round[n];
    const unsigned tag = n + 1;
    uint32_t words = 0;
    round->sequence = KGM_FIRST_SEQUENCE + n;
    round->start = n ? r->round[n - 1].end : (uint32_t)KGM_START;
    if (call) {
        round->ring[words++] = KCPType7(0x3f, 3);       /* CP_INDIRECT_BUFFER */
        round->ring[words++] = KEBAB_GPU_MAP_VA + KGM_IB_PAGE * KGM_GPU_PAGE;
        round->ring[words++] = 0;
        round->ring[words++] = KEBAB_GPU_MAP_IB_DWORDS;
    }
    KCPFenceWords(round->ring + words, round->sequence);
    round->words = words + 7;
    round->end = round->start + round->words;

    kebab_gpu_irq_sample prior = {};
    int error = KGQSample(&prior);
    if (error) {
        return KGMFail(r, tag, KGMR_ACCESS, error);
    }
    if (KGQFaulted(&prior, 0) || prior.wptr != round->start || prior.rptr != round->start ||
        prior.shadow != round->start || prior.fence != round->sequence - 1 || (prior.status & ~1u)) {
        return KGMFail(r, tag, KGMR_PRIOR, EIO);
    }
    const uintptr_t ring = kvg_engine.backing.region[0].cpu;
    memcpy((void *)(ring + round->start * 4), round->ring, round->words * 4);
    KGMClean(ring, 4096);
    error = KCPNativeGate(&kcp_native);
    if (error) {
        return KGMFail(r, tag, KGMR_ACCESS, error);
    }
    const uint64_t begin = KVGNativeNow(NULL);
    *(volatile uint32_t *)(kcp_native.base + KCP_CP_RB_WPTR * 4) = round->end;
    KCPNativeBarrier(&kcp_native);
    for (;;) {
        error = KGQSample(&round->after);
        ++round->polls;
        if (error) {
            return KGMFail(r, tag, KGMR_ACCESS, error);
        }
        const auto &a = round->after;
        const uint64_t now = KVGNativeNow(NULL);
        if (KGQFaulted(&a, 0) || a.wptr != round->end || a.rptr > round->end ||
            a.fence > round->sequence) {
            return KGMFail(r, tag, KGMR_FAULT, EIO);
        }
        if (a.fence == round->sequence && a.rptr == round->end && a.shadow == round->end &&
            !(a.status & ~1u)) {
            round->done_us = now >= begin ? now - begin : UINT64_MAX;
            return 0;
        }
        if (now < begin || now - begin >= KGM_WAIT_US) {
            return KGMFail(r, tag, KGMR_TIMEOUT, ETIMEDOUT);
        }
        IODelay(10);
    }
}

/* Root entry 0 empty again, the new tables cleared, the TLB invalidated */
static int
KGMUnhook(kebab_gpu_map_observation *r, volatile uint64_t *root, uint32_t *polls)
{
    auto *l2 = (volatile uint64_t *)kgm_table.cpu;
    auto *l3 = (volatile uint64_t *)(kgm_table.cpu + KGM_GPU_PAGE);
    root[KGM_ROOT_INDEX] = 0;
    KGMClean((uintptr_t)root, KGM_GPU_PAGE);
    l2[KGM_L2_INDEX] = 0;
    for (unsigned i = 0; i < KEBAB_GPU_MAP_GPU_PAGES; ++i) {
        l3[i] = 0;
    }
    KGMClean(kgm_table.cpu, KGM_CPU_PAGE);
    r->root_after = root[KGM_ROOT_INDEX];
    const int error = KGMTlb(polls);
    r->restored = !error && !r->root_after;
    return error;
}

static int
KGMRun(kebab_gpu_map_observation *r, volatile uint64_t *root)
{
    auto *l2 = (volatile uint64_t *)kgm_table.cpu;
    auto *l3 = (volatile uint64_t *)(kgm_table.cpu + KGM_GPU_PAGE);

    /* Round 1: A at 0x20000000 (its tables were walked before anything pointed at them) */
    root[KGM_ROOT_INDEX] = r->root_entry;
    KGMClean((uintptr_t)root, KGM_GPU_PAGE);
    if (root[KGM_ROOT_INDEX] != r->root_entry || !root[2]) {
        return KGMFail(r, 1, KGMR_TABLE, EIO);
    }
    int error = KGMTlb(&r->round[0].tlb_polls);
    if (error) {
        return KGMFail(r, 1, KGMR_TLB, error);
    }
    r->phase = KGM_MAPPED;
    error = KGMSubmit(r, 0, true);
    if (!error) {
        error = KGMCheck(r, 0);
    }
    if (error) {
        return error;
    }
    r->rounds = 1;
    r->phase = KGM_ROUND1;

    /* Round 2: A unmapped and invalidated, then B at the same address */
    for (unsigned i = 0; i < KEBAB_GPU_MAP_GPU_PAGES; ++i) {
        l3[i] = 0;
    }
    KGMClean(kgm_table.cpu, KGM_CPU_PAGE);
    error = KGMTlb(&r->round[1].tlb_polls);
    if (!error) {
        KGMLeaves(l3, &kgm_bo[1], r->pte[1]);
        KGMClean(kgm_table.cpu, KGM_CPU_PAGE);
        error = KGMTlb(&r->round[1].tlb_polls);
    }
    if (error) {
        return KGMFail(r, 2, KGMR_TLB, error);
    }
    if (KGMWalk(&kgm_bo[1], &r->round[1].walked) || root[KGM_ROOT_INDEX] != r->root_entry) {
        return KGMFail(r, 2, KGMR_WALK, EFAULT);
    }
    r->phase = KGM_REMAPPED;
    error = KGMSubmit(r, 1, true);
    if (!error) {
        error = KGMCheck(r, 1);
    }
    if (error) {
        return error;
    }
    r->rounds = 2;
    r->phase = KGM_ROUND2;

    /* Round 3: everything unhooked; the fixed regions alone still carry a fence */
    error = KGMUnhook(r, root, &r->round[2].tlb_polls);
    if (error || !r->restored || l2[KGM_L2_INDEX]) {
        return KGMFail(r, 3, KGMR_RESTORE, error ? error : EIO);
    }
    r->phase = KGM_UNMAPPED;
    error = KGMSubmit(r, 2, false);
    if (!error) {
        error = KGMCheck(r, 2);
    }
    if (error) {
        return error;
    }
    r->rounds = 3;
    r->phase = KGM_ROUND3;
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_map()), on the console thread */
extern "C" int
kebab_a650_gpu_map_locked(uint32_t *touched)
{
    auto *r = kgm_observation;
    if (!touched || *touched || !r) {
        return ENOTSUP;
    }
    if (__atomic_load_n(&kgm_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result || !kgq_observation ||
        kgq_observation->phase != KGQ_DONE ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified ||
        !kgm_table.memory || !kgm_bo[0].memory || !kgm_bo[1].memory) {
        return KGMFail(r, 0, KGMR_STATE, ENOTSUP);
    }
    const uint64_t begin = KVGNativeNow(NULL);
    r->epoch = kcp_native.observation->receipt.epoch;

    /* Bank 1's live table, through the backing's own token */
    uintptr_t root_cpu = 0;
    uint64_t root_pa = 0;
    r->table_error = (uint32_t)kebab_a650_gpu_backing_table(&kvg_native.bo, &root_cpu, &root_pa);
    if (r->table_error || !root_cpu || root_pa != kvg_engine.backing.root_physical) {
        return KGMFail(r, 0, KGMR_TABLE, EPERM);
    }
    auto *root = (volatile uint64_t *)root_cpu;
    r->root_pa = root_pa;
    r->table_pa = kgm_table.pa[0];

    /* The CP as GPUIRQ left it: idle at ring word 474, fence 6, mask and status 0, no fault */
    int error = KGQSample(&r->initial);
    if (error) {
        return KGMFail(r, 0, KGMR_ACCESS, error);
    }
    if (KGQFaulted(&r->initial, 0) || r->initial.wptr != KGM_START || r->initial.rptr != KGM_START ||
        r->initial.shadow != KGM_START || r->initial.fence != KGM_FIRST_SEQUENCE - 1 ||
        (r->initial.status & ~1u) || r->initial.rbbm_irq) {
        return KGMFail(r, 0, KGMR_STATE, EIO);
    }
    /* Root entry 0 empty; entry 2 is the fixed regions' (0x80000000-0xbfffffff) */
    r->root_before = root[KGM_ROOT_INDEX];
    if (r->root_before || !root[2]) {
        return KGMFail(r, 0, KGMR_TABLE, EEXIST);
    }
    r->phase = KGM_CHECKED;

    /* Built while nothing points at them: the buffers' contents, the chunk's two tables with A */
    for (unsigned bo = 0; bo < 2; ++bo) {
        auto *words = (volatile uint32_t *)kgm_bo[bo].cpu;
        for (uint32_t w = 0; w < KEBAB_GPU_MAP_BO_BYTES / 4; ++w) {
            words[w] = KEBAB_GPU_MAP_SENTINEL(bo);
        }
        KGMBuildIb(r->ib[bo], bo);
        for (uint32_t w = 0; w < KEBAB_GPU_MAP_IB_DWORDS; ++w) {
            words[KGM_IB_PAGE * (KGM_GPU_PAGE / 4) + w] = r->ib[bo][w];
        }
        KGMClean(kgm_bo[bo].cpu, KEBAB_GPU_MAP_BO_BYTES);
        for (unsigned page = 0; page < KEBAB_GPU_MAP_CPU_PAGES; ++page) {
            r->bo_pa[bo][page] = kgm_bo[bo].pa[page];
        }
    }
    auto *l2 = (volatile uint64_t *)kgm_table.cpu;
    auto *l3 = (volatile uint64_t *)(kgm_table.cpu + KGM_GPU_PAGE);
    l2[KGM_L2_INDEX] = r->l2_entry = KGMTableEntry(kgm_table.pa[0] + KGM_GPU_PAGE);
    KGMLeaves(l3, &kgm_bo[0], r->pte[0]);
    KGMClean(kgm_table.cpu, KGM_CPU_PAGE);
    r->root_entry = KGMTableEntry(kgm_table.pa[0]);
    if (KGMWalk(&kgm_bo[0], &r->round[0].walked)) {
        return KGMFail(r, 1, KGMR_WALK, EFAULT);
    }

    *touched = r->touched = 1;
    error = KGMRun(r, root);
    if (error && !r->restored) {
        uint32_t polls = 0;
        if (KGMUnhook(r, root, &polls) || !r->restored) {
            KGMFail(r, 0, KGMR_RESTORE, EIO);
        }
    }
    if (!error) {
        error = KGQSample(&r->final);
        if (error) {
            error = KGMFail(r, 0, KGMR_ACCESS, error);
        } else if (KGQFaulted(&r->final, 0) || r->final.rptr != r->round[2].end ||
            r->final.fence != r->round[2].sequence || (r->final.status & ~1u) || root[KGM_ROOT_INDEX]) {
            error = KGMFail(r, 0, KGMR_RESTORE, EIO);
        }
    }
    const uint64_t end = KVGNativeNow(NULL);
    r->elapsed_us = end >= begin ? end - begin : UINT64_MAX;
    if (error) {
        return error;
    }
    r->phase = KGM_DONE;
    return KCPNativeGate(&kcp_native);
}

extern "C" int
kebab_a650_gpu_map_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgm_once, &expected, 1, 0,
        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgm_result : EBUSY;
    }
    kgm_observation = (kebab_gpu_map_observation *)IOMalloc(sizeof(*kgm_observation));
    if (!kgm_observation) {
        error = ENOMEM;
    } else {
        auto *r = kgm_observation;
        memset(r, 0, sizeof(*r));
        r->magic = KEBAB_GPU_MAP_MAGIC;
        r->schema = KEBAB_GPU_MAP_SCHEMA;
        r->bytes = sizeof(*r);
        r->root_index = KGM_ROOT_INDEX;
        r->l2_index = KGM_L2_INDEX;
        r->gpu_pages = KEBAB_GPU_MAP_GPU_PAGES;
        r->cpu_page_bytes = PAGE_SIZE;
        if (PAGE_SIZE != KGM_CPU_PAGE) {
            error = KGMFail(r, 0, KGMR_STATE, ENOTSUP);
        }
        if (!error) {
            error = KGMAlloc(&kgm_table, KGM_CPU_PAGE);
        }
        for (unsigned bo = 0; bo < 2 && !error; ++bo) {
            error = KGMAlloc(&kgm_bo[bo], KEBAB_GPU_MAP_BO_BYTES);
        }
        if (error && !r->reason) {
            KGMFail(r, 0, KGMR_ALLOC, error);
        }
        if (!error) {
            uint32_t touched = 0;
            error = kebab_rpmh_gpu_cp_map(&kcp_native.owner, &touched);
            r->quarantined = error && touched;
        }
        /* Freed only when the GPU never saw them or everything was unhooked and invalidated */
        if (!r->touched || r->phase == KGM_DONE) {
            for (unsigned bo = 0; bo < 2; ++bo) {
                KGMFree(&kgm_bo[bo]);
            }
            KGMFree(&kgm_table);
            r->freed = 1;
        }
        r->result = (uint32_t)error;
    }
    kgm_result = error;
    __atomic_store_n(&kgm_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_map_snapshot(kebab_gpu_map_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgm_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgm_observation) {
        return kgm_result;
    }
    memcpy(out, kgm_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_MAP_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>47)err=22;    /* kebab 0053: 47 is GPUIRQ */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>48)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_irq.h \\\n', '\tkebab_gpu_irq.h \\\n\tkebab_gpu_map.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabA650GpuBacking.h': [
        ('int kebab_a650_gpu_backing_release_unpublished(void);\n',
         'int kebab_a650_gpu_backing_release_unpublished(void);\n'
         '/* kebab 0054: bank 1\'s root table for the holder of the published token (GPUMAP) */\n'
         'int kebab_a650_gpu_backing_table(const KebabA650GpuBackingToken *,uintptr_t *,uint64_t *);\n'),
    ],
    'iokit/Kernel/arm/KebabA650GpuBacking.cpp': [
        (r''' kagpu_closing=1;KGUnlock(&kagpu_domain);e=KebabGpuSmmuRelease(&kagpu_domain);
 kagpu_record.result=e;kagpu_record.cleaned_for_device=0;kagpu_record.phase=e?KAGPU_FAILED:KAGPU_RELEASED;return e;
}
''', r''' kagpu_closing=1;KGUnlock(&kagpu_domain);e=KebabGpuSmmuRelease(&kagpu_domain);
 kagpu_record.result=e;kagpu_record.cleaned_for_device=0;kagpu_record.phase=e?KAGPU_FAILED:KAGPU_RELEASED;return e;
}
/* kebab 0054: the root table (pool 0, 64 KiB; the root is its first 4 KiB) for the holder of the
 * published token, who changes only root entries it proved empty and empties them again (GPUMAP,
 * under the GPU owner's lock). The pools and their pins are checked as for any holder. */
extern "C" int kebab_a650_gpu_backing_table(const KebabA650GpuBackingToken *t,uintptr_t *cpu,uint64_t *pa)
{
 int e=KGNativeWorker(NULL);if(e)return e;if(!cpu||!pa)return KG_INVALID;*cpu=0;*pa=0;
 KAGPUGuard operation;if(!operation.held)return KG_BUSY;
 if(__atomic_load_n(&kagpu_once,__ATOMIC_ACQUIRE)!=2 || kagpu_result)return KG_STATE;
 if(!KGTry(&kagpu_domain))return KG_BUSY;e=kagpu_token(t);if(!e)e=kagpu_pins();
 if(!e && !kagpu_holder[t->slot].published)e=KG_STATE;
 if(!e){*cpu=(uintptr_t)kagpu_domain.pool[0].address;*pa=kagpu_domain.pool[0].pa;}
 KGUnlock(&kagpu_domain);return e;
}
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Irq.h"          /* kebab 0053 */\n',
         '#include "KebabNativeA650Irq.h"          /* kebab 0053 */\n'
         '#include "KebabNativeA650Map.h"          /* kebab 0054 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        (r'''
/* Read-only, bounded normal-context inventory. This does not open the
''', r'''
/* kebab 0054: GPUMAP, on the CP GPUIRQ left: the same lock, the same CP checks and the same
 * quarantine after a failure that touched the GPU's table. */
extern int kebab_a650_gpu_map_locked(uint32_t *);
int kebab_rpmh_gpu_cp_map(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_map(KebabA650CpOwnerToken *token, uint32_t *touched)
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
        error = kebab_a650_gpu_map_locked(touched);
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
        ('#define UD_GPU_IRQ 111u           /* kebab 0053 */\n'
         'extern void kebab_a650_gpu_irq_hold_prepare(void);\n',
         '#define UD_GPU_IRQ 111u           /* kebab 0053 */\n'
         'extern void kebab_a650_gpu_irq_hold_prepare(void);\n'
         '#define UD_GPU_MAP 112u           /* kebab 0054 */\n'
         'extern void kebab_a650_gpu_map_hold_prepare(void);\n'),
        ('    if(received==7 && !memcmp(buf,"GPUIRQ\\n",7))return UD_GPU_IRQ;            /* kebab 0053 */\n',
         '    if(received==7 && !memcmp(buf,"GPUIRQ\\n",7))return UD_GPU_IRQ;            /* kebab 0053 */\n'
         '    if(received==7 && !memcmp(buf,"GPUMAP\\n",7))return UD_GPU_MAP;            /* kebab 0054 */\n'),
        ('\t} else if (command == UD_GPU_IRQ) {          /* kebab 0053 */\n'
         '\t\tkebab_a650_gpu_irq_hold_prepare();\n',
         '\t} else if (command == UD_GPU_IRQ) {          /* kebab 0053 */\n'
         '\t\tkebab_a650_gpu_irq_hold_prepare();\n'
         '\t} else if (command == UD_GPU_MAP) {          /* kebab 0054 */\n'
         '\t\tkebab_a650_gpu_map_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''        printf("KEBAB GPUIRQ: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
''', r'''        printf("KEBAB GPUIRQ: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
/* kebab 0054: GPUMAP */
#include <kern/kebab_gpu_map.h>
extern "C" void
kebab_a650_gpu_map_hold_prepare(void)
{
    const int result = kebab_a650_gpu_map_prepare();
    auto *r = (kebab_gpu_map_observation *)IOMalloc(sizeof(kebab_gpu_map_observation));
    if (r && !kebab_a650_gpu_map_snapshot(r)) {
        printf("KEBAB GPUMAP: end; result=%d; phase=%u reason=%#x rounds=%u walked=%u,%u "
            "markers=%u,%u,%u mismatches=%u,%u,%u tlb_polls=%u,%u,%u done_us=%llu,%llu,%llu "
            "root=%#llx,%#llx restored=%u freed=%u elapsed_us=%llu\n", result, r->phase, r->reason,
            r->rounds, r->round[0].walked, r->round[1].walked, r->round[0].markers,
            r->round[1].markers, r->round[2].markers, r->round[0].mismatches, r->round[1].mismatches,
            r->round[2].mismatches, r->round[0].tlb_polls, r->round[1].tlb_polls,
            r->round[2].tlb_polls, r->round[0].done_us, r->round[1].done_us, r->round[2].done_us,
            r->root_before, r->root_after, r->restored, r->freed, r->elapsed_us);
    } else {
        printf("KEBAB GPUMAP: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
}
'''),
        ('''    if(source==47) {        /* kebab 0053: GPUIRQ */
''', '''    if(source==48) {        /* kebab 0054: GPUMAP */
        if(argument)return 22;
        auto *data=(kebab_gpu_map_observation *)IOMalloc(sizeof(kebab_gpu_map_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_map_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=48;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==47) {        /* kebab 0053: GPUIRQ */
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
        if 'kebab 0054' in text or 'kebab_gpu_map.h' in text:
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
