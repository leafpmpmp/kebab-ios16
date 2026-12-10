#!/usr/bin/env python3
"""The code review's fixes to the GPU driver (kebab 0065), and GPURESET's checks of them.

A review of 0049-0064 found five things to fix before stage 3 lets real clients in:
  1. an import (an IOSurface, any caller memory) is mapped cacheable by its caller and non-cacheable
     by the GPU, and nothing kept the two in step: the core now cleans and invalidates an import's
     pages to the point of coherency (flush_dcache() by physical address) before every submission of
     its space, and those mapped writable again once a wait of the space returns and when freed;
  2. the watchdog called any job that ran past its time a hang: it now reads the CP's position
     (Linux's a6xx_progress(): CP_IB1/IB2_BASE and _REM_SIZE with the ROQ's REM, CP_RB_RPTR) at half
     the time and at the end, and a move stretches the window by half the time, at most three times
     per retirement (Linux's DRM_MSM_HANGCHECK_PROGRESS_RETRIES); a job that stands still is a hang
     as before. Reads only;
  3. a fence whose interrupt never came was a verdict (and, with recovery, a power cycle that blamed
     the installed client): where the core asks for it (GPURESET), a fence on the fence page at two
     idle ticks running is served as a delivery and counted;
  4. with recovery on, a failure that was not an engine verdict still lost the GPU: a drain now waits
     as long as fences keep retiring (giving up only after 2 s without one), and any GPU error of a
     core step (the drain, the CP not idle for a switch, TTBR0, a TLB sync, a gate) becomes the
     verdict (by: CORE, 3) and is recovered from; a switch that failed part-way leaves
     kvg_space_ttbr0 and the installed space as bank 1 reads, and the next submission switches again;
  5. a client could pin all memory: a space may pin a quarter of max_mem, all spaces half
     (kIOReturnNoMemory past that).

GPURESET (capture source 58, KGZ1 schema 2, 6,968 bytes) adds, after B's 1,000 rounds: B's pin limit
lowered for one 32 KiB allocation, which must be refused; then B3, a job of four CP_WAIT_REG_MEMs, each
behind 2,046 words of CP_NOP, which the CPU releases 200 ms apart (longer than the 500 ms watchdog, but
moving), that first copies a word the CPU wrote into an import without cleaning it and last writes a word
into the import that the CPU had read into its cache while B3 ran. It must retire with no recovery, the
CP's moves counted and both words right; the run's counts (CP moves, late deliveries, core verdicts,
import flushes, pin refusals) are recorded and printed. GPU accesses beyond 0064's: reads of
CP_IB1_BASE, CP_IB1_REM_SIZE, CP_IB2_BASE, CP_IB2_REM_SIZE, CP_ROQ_AVAIL_IB1/IB2 and CP_RB_RPTR.

usage: patch-kebab-gpu-review.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = {
    'osfmk/kern/kebab_gpu_fault.h': [
        (r'''};
/* detected_by: the path that gave the verdict */
enum { KGE_BY_NONE = 0, KGE_BY_WATCHDOG = 1, KGE_BY_SERVICE = 2 };

struct kebab_gpu_fault_regs {
''',
         r'''};
/* detected_by: the path that gave the verdict */
enum { KGE_BY_NONE = 0, KGE_BY_WATCHDOG = 1, KGE_BY_SERVICE = 2, KGE_BY_CORE = 3 };   /* kebab 0065: CORE */

struct kebab_gpu_fault_regs {
'''),
    ],
    'osfmk/kern/kebab_gpu_reset.h': [
        (r''' *   - C (opened afterwards, in A's slot) writes a word (C1), then C2 copies from an address C has not
 *     mapped: bank 1's fault stops the CP; C's own wait takes the verdict in: recovery 2. C: faults 1.
 *   - B: 1,000 submissions, each writing its own word; then everyone frees and closes.
 * Not quarantined at the end: the GPU is left running.
 *
''',
         r''' *   - C (opened afterwards, in A's slot) writes a word (C1), then C2 copies from an address C has not
 *     mapped: bank 1's fault stops the CP; C's own wait takes the verdict in: recovery 2. C: faults 1.
 *   - B: 1,000 submissions, each writing its own word;
 *   - kebab 0065 (schema 2): B's pin limit lowered to what it holds plus 16 KiB, a 32 KiB allocation
 *     refused (kIOReturnNoMemory), the limit back; then B3, longer than the watchdog's time but moving:
 *     four CP_WAIT_REG_MEMs, each behind 2,046 words of CP_NOP, which the CPU releases 200 ms apart;
 *     first a copy of a word the CPU wrote into an import without cleaning it (the core cleans it
 *     before the submission), last a word written into the import, which the CPU had read into its
 *     cache while B3 ran (the core invalidates it once the wait returns). No recovery; the CP moved;
 *   - then everyone frees and closes.
 * Not quarantined at the end: the GPU is left running.
 *
'''),
        (r'''
#define KEBAB_GPU_RESET_MAGIC       0x315a474bu   /* "KGZ1" */
#define KEBAB_GPU_RESET_SCHEMA      1u
#define KEBAB_GPU_RESET_MAX         4u            /* recoveries per run */
#define KEBAB_GPU_RESET_ROUNDS      1000u         /* B's submissions at the end */
''',
         r'''
#define KEBAB_GPU_RESET_MAGIC       0x315a474bu   /* "KGZ1" */
#define KEBAB_GPU_RESET_SCHEMA      2u            /* kebab 0065: B3, the pin limit, the counts */
#define KEBAB_GPU_RESET_MAX         4u            /* recoveries per run */
#define KEBAB_GPU_RESET_ROUNDS      1000u         /* B's submissions at the end */
'''),
        (r'''#define KEBAB_GPU_RESET_C2_LAND     0x08u
#define KEBAB_GPU_RESET_C2_AFTER    0x0cu

/* the record's phase: how far it got */
''',
         r'''#define KEBAB_GPU_RESET_C2_LAND     0x08u
#define KEBAB_GPU_RESET_C2_AFTER    0x0cu
/* kebab 0065: B3 */
#define KEBAB_GPU_RESET_LONG_CMD    0x10020000u   /* B's third command object, 64 KiB */
#define KEBAB_GPU_RESET_LONG_IMPORT 0x10420000u   /* one 4 KiB page of a kernel 16 KiB one, read/write */
#define KEBAB_GPU_RESET_LONG_WAITS  4u
#define KEBAB_GPU_RESET_LONG_GAP_MS 200u          /* between the CPU's releases */
#define KEBAB_GPU_RESET_LONG_PAD    1023u         /* each wait behind two CP_NOPs of so many words */
#define KEBAB_GPU_RESET_LONG_WAIT(k) (0x100u + 4u * (uint32_t)(k))    /* in B's data object */
#define KEBAB_GPU_RESET_LONG_COPY   0x140u        /* in B's data object: the import's word, as the GPU read it */
#define KEBAB_GPU_RESET_LONG_SRC    0x00u         /* in the import: the CPU's word */
#define KEBAB_GPU_RESET_LONG_DST    0x40u         /* in the import, the next cache line: the GPU's word */

/* the record's phase: how far it got */
'''),
        (r'''	KGZ_RESET2 = 7,                     /* C2 faulted, recovered */
	KGZ_ROUNDS = 8,                     /* B's 1,000 */
	KGZ_CLOSED = 9,                     /* everyone closed, everything freed */
	KGZ_STOPPED = 10,                   /* the engine stopped, the interrupt closed */
	KGZ_DONE = 11,
};
/* why the run stopped */
''',
         r'''	KGZ_RESET2 = 7,                     /* C2 faulted, recovered */
	KGZ_ROUNDS = 8,                     /* B's 1,000 */
	KGZ_LONG = 9,                       /* kebab 0065 (schema 2): the pin limit, B3 */
	KGZ_CLOSED = 10,                    /* everyone closed, everything freed */
	KGZ_STOPPED = 11,                   /* the engine stopped, the interrupt closed */
	KGZ_DONE = 12,
};
/* why the run stopped */
'''),
        (r'''	uint64_t b2_us, c2_us, rounds_us, elapsed_us;    /* B2's submission and C2's wait: through a recovery */
	struct kebab_gpu_reset_event event[KEBAB_GPU_RESET_MAX];
};

''',
         r'''	uint64_t b2_us, c2_us, rounds_us, elapsed_us;    /* B2's submission and C2's wait: through a recovery */
	struct kebab_gpu_reset_event event[KEBAB_GPU_RESET_MAX];
	/* kebab 0065 (schema 2): B3; the pin limit; the run's counts (the engine's and the core's) */
	uint32_t long_wait, long_copy, long_dst, long_dst_seen;    /* dst_seen: the CPU's read while B3 ran */
	uint32_t long_resets, long_moves, pin_alloc, pin_refused;  /* during B3; B's allocation past the limit */
	uint32_t cp_moves, late_deliveries, core_verdicts, import_flushes;
	uint64_t fence_long, long_us;                               /* from the submission to the wait's return */
};

'''),
        (r'''#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_reset_event) == 176, "CAP58 event");
static_assert(sizeof(struct kebab_gpu_reset_detail) == 976, "CAP58 detail");
static_assert(sizeof(struct kebab_gpu_reset_observation) == 6904, "CAP58 schema1 bytes");
extern "C" {
#endif
''',
         r'''#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_reset_event) == 176, "CAP58 event");
static_assert(sizeof(struct kebab_gpu_reset_detail) == 1040, "CAP58 detail");
static_assert(sizeof(struct kebab_gpu_reset_observation) == 6968, "CAP58 schema2 bytes");
extern "C" {
#endif
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Fence.h': [
        (r''' * command buffer call); and a stop is classified (KGFClassify()): bank 1's fault (EFAULT) or a
 * hang (ETIMEDOUT), from the watchdog or from a gate that refuses. Reads only.
 */
#include <kern/kebab_gpu_fence.h>
''',
         r''' * command buffer call); and a stop is classified (KGFClassify()): bank 1's fault (EFAULT) or a
 * hang (ETIMEDOUT), from the watchdog or from a gate that refuses. Reads only.
 *
 * kebab 0065 (the code review's fixes): the watchdog looks at the CP before it calls a stop a hang.
 * Its position (Linux's a6xx_progress(): CP_IB1/IB2_BASE and _REM_SIZE, what the ROQ still holds of
 * each, and CP_RB_RPTR) is read at half the watchdog's time without a retirement and again at the
 * full time; if it moved, the window goes on for half the time more, at most KGF_CP_MOVES times per
 * retirement (Linux's DRM_MSM_HANGCHECK_PROGRESS_RETRIES), so a job of many packets may run
 * 2.5 times the watchdog's time while one that stands still is a hang as before. And, where the
 * user client's core asks for it (kgf_late_ok, GPURESET's run), a fence the fence page shows at two
 * idle ticks running without a delivery is served as one (an interrupt that never came), counted,
 * not a verdict. Reads only, as before.
 */
#include <kern/kebab_gpu_fence.h>
'''),
        (r'''static uint32_t kgf_hang_ms = KGF_HANG_MS, kgf_wait_ms = KGF_WAIT_MS;
static kebab_gpu_fault_regs kgf_fault;  /* bank 1's fault registers, the first time a fault was seen */
static uint32_t kgf_verdict_by;         /* KGE_BY_WATCHDOG, KGE_BY_SERVICE */

/* kebab 0056: the run's plan. GPUFENCE runs from word 503, fence 10, with the full CP gate on every
''',
         r'''static uint32_t kgf_hang_ms = KGF_HANG_MS, kgf_wait_ms = KGF_WAIT_MS;
static kebab_gpu_fault_regs kgf_fault;  /* bank 1's fault registers, the first time a fault was seen */
static uint32_t kgf_verdict_by;         /* KGE_BY_WATCHDOG, KGE_BY_SERVICE; kebab 0065: KGE_BY_CORE */
/* kebab 0065: the CP's position (a6xx.xml's offsets; the ROQ's REM in bits 16-31) and the watchdog's
 * windows; late deliveries. All on the driver thread, except kgf_late_ok (set before it starts). */
enum : uint32_t {
    KGF_CP_IB1_BASE = 0x928, KGF_CP_IB1_REM = 0x92a, KGF_CP_IB2_BASE = 0x92b, KGF_CP_IB2_REM = 0x92d,
    KGF_CP_ROQ_IB1 = 0x949, KGF_CP_ROQ_IB2 = 0x94a, KGF_CP_MOVES = 3,
};
struct KGFCp {
    uint32_t ib1_lo, ib1_hi, ib1_rem, ib2_lo, ib2_hi, ib2_rem, rptr;   /* no padding: compared whole */
};
static KGFCp kgf_cp;                    /* the last sample in this window */
static uint64_t kgf_cp_window;          /* the kgf_progress the samples belong to */
static uint64_t kgf_cp_extra_ns;        /* how far the CP's moves have stretched this window */
static uint32_t kgf_cp_have, kgf_cp_retries;
static uint32_t kgf_late_ok, kgf_late;  /* a fence on the page without its delivery: allowed; seen once */
static uint32_t kgf_cp_moves, kgf_late_deliveries;     /* the run's counts, for the records */

/* kebab 0056: the run's plan. GPUFENCE runs from word 503, fence 10, with the full CP gate on every
'''),
        (r'''KGFService(kebab_gpu_fence_observation *r, uint64_t handler, uint64_t woke)
{
    IOLockLock(kgf_lock);
    const uint64_t begin = mach_absolute_time();
''',
         r'''KGFService(kebab_gpu_fence_observation *r, uint64_t handler, uint64_t woke)
{
    kgf_late = 0;                       /* kebab 0065: on the driver thread, as KGFIdle() */
    IOLockLock(kgf_lock);
    const uint64_t begin = mach_absolute_time();
'''),
        (r'''}

/* No delivery for KGF_IDLE_MS. Work in flight and nothing retired for kgf_hang_ms (the watchdog): the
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
''',
         r'''}

/* kebab 0065: the CP's position; under kgf_lock after a gate pass */
static void
KGFCpRead(KGFCp *cp)
{
    cp->ib1_lo = KARReadGpu(KGF_CP_IB1_BASE);
    cp->ib1_hi = KARReadGpu(KGF_CP_IB1_BASE + 1);
    cp->ib1_rem = KARReadGpu(KGF_CP_IB1_REM) + (KARReadGpu(KGF_CP_ROQ_IB1) >> 16);
    cp->ib2_lo = KARReadGpu(KGF_CP_IB2_BASE);
    cp->ib2_hi = KARReadGpu(KGF_CP_IB2_BASE + 1);
    cp->ib2_rem = KARReadGpu(KGF_CP_IB2_REM) + (KARReadGpu(KGF_CP_ROQ_IB2) >> 16);
    cp->rptr = KARReadGpu(KCP_CP_RB_RPTR);
}

/* No delivery for KGF_IDLE_MS. Work in flight and nothing retired for kgf_hang_ms (the watchdog): the
 * fence page tells a lost interrupt (the fence moved) from a stop (it didn't); KGFClassify() tells
 * bank 1's fault from a hang. Reads only. kebab 0065: the CP's position read at half the time and at
 * the end; a move stretches the window by half the time, KGF_CP_MOVES times at most. With kgf_late_ok,
 * a fence on the page at two idle ticks running is served (KGFService()) and counted. */
static int
KGFIdle(kebab_gpu_fence_observation *r, uint64_t now)
{
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    if (__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) == retired) {
        kgf_late = 0;
        return 0;
    }
    if (kgf_late_ok) {
        if (KGFFence() != retired) {
            if (!kgf_late) {
                kgf_late = 1;           /* its interrupt may still be on the way */
                return 0;
            }
            ++kgf_late_deliveries;
            return KGFService(r, now, now);
        }
        kgf_late = 0;
    }
    const uint64_t window = __atomic_load_n(&kgf_progress, __ATOMIC_ACQUIRE);
    if (window != kgf_cp_window) {      /* something retired, or work went into an idle ring */
        kgf_cp_window = window;
        kgf_cp_have = kgf_cp_retries = 0;
        kgf_cp_extra_ns = 0;
    }
    const uint64_t hang = (uint64_t)kgf_hang_ms * NSEC_PER_MSEC, stalled = KGFNs(window, now);
    if (stalled < hang / 2 || (kgf_cp_have && stalled < hang + kgf_cp_extra_ns)) {
        return 0;
    }
    KGFCp cp = {};
    IOLockLock(kgf_lock);
    const int gate = KCPFastGate();
    if (!gate) {
        KGFCpRead(&cp);
    }
    IOLockUnlock(kgf_lock);
    if (!gate && !kgf_cp_have) {
        kgf_cp = cp;                    /* the first look in this window */
        kgf_cp_have = 1;
        return 0;
    }
    if (!gate && memcmp(&cp, &kgf_cp, sizeof(cp)) && kgf_cp_retries < KGF_CP_MOVES) {
        kgf_cp = cp;                    /* it moved: the window goes on */
        ++kgf_cp_retries;
        ++kgf_cp_moves;
        kgf_cp_extra_ns += hang / 2;
        return 0;
    }
    if (gate && stalled < hang) {
        return 0;                       /* no look at the CP: the verdict waits for the full time */
    }
    const uint32_t fence = KGFFence();
    r->last_fence = fence;
    if (fence != retired) {
        return kgf_late_ok ? 0 : KGFFail(r, KGFR_LOST, EIO);
    }
    IOLockLock(kgf_lock);
'''),
        (r'''    kgf_submitted = kgf_retired = kgf_first - 1;
    kgf_wptr = kgf_start;
    __atomic_store_n(&kgf_progress, mach_absolute_time(), __ATOMIC_RELEASE);
    __atomic_store_n(&kgq_fired, 0, __ATOMIC_RELEASE);
''',
         r'''    kgf_submitted = kgf_retired = kgf_first - 1;
    kgf_wptr = kgf_start;
    kgf_cp_window = kgf_cp_extra_ns = 0;  /* kebab 0065 */
    kgf_cp_have = kgf_cp_retries = kgf_late = 0;
    __atomic_store_n(&kgf_progress, mach_absolute_time(), __ATOMIC_RELEASE);
    __atomic_store_n(&kgq_fired, 0, __ATOMIC_RELEASE);
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        (r''' * verdict (the switch's drain, the ring's room, the submission) runs once more after the recovery.
 * A recovery that fails loses the GPU as before.
 *
 * Memory stores: client tables, objects, region 5's spare word read only. SMMU stores: bank 1's
''',
         r''' * verdict (the switch's drain, the ring's room, the submission) runs once more after the recovery.
 * A recovery that fails loses the GPU as before.
 *
 * kebab 0065 (the code review's fixes):
 *   - an import's pages are cleaned and invalidated to the point of coherency before every submission
 *     of its space, and those mapped writable again once a wait of the space returns and when they
 *     are freed: the caller's mappings are cacheable, the GPU's are not, and nothing snoops;
 *   - a space may pin at most a quarter of the memory in objects, all spaces together half
 *     (kIOReturnNoMemory past that);
 *   - a drain (a table switch, the ring's room) waits as long as fences keep retiring, and gives up
 *     only once none has for KUC_DRAIN_MS, longer than the watchdog's longest window;
 *   - with recovery on, any GPU error of a core step (that drain, the CP not idle for a switch, TTBR0,
 *     a TLB sync, a gate) becomes the verdict (KGE_BY_CORE) unless the engine has one, and is
 *     recovered from (KUCFail()); a switch that failed part-way leaves kvg_space_ttbr0 and
 *     kuc_installed as bank 1 reads, and the next submission switches again (kuc_unsure).
 *
 * Memory stores: client tables, objects, region 5's spare word read only. SMMU stores: bank 1's
'''),
        (r'''    uint32_t pages, mapped, writable, imported, prepared, pa_bytes;
    KUCBo *next;
};
struct KUCSpace {
''',
         r'''    uint32_t pages, mapped, writable, imported, prepared, pa_bytes;
    KUCBo *next;
    uint64_t charged;                   /* kebab 0065: the bytes it pins, counted against its space */
    KUCBo *inext;                       /* kebab 0065: its space's imports */
};
struct KUCSpace {
'''),
        (r'''    uint64_t lost_first, lost_last;     /* kebab 0064: the fences a recovery lost */
    KGMBuffer chunk[KUC_CHUNKS];
};

''',
         r'''    uint64_t lost_first, lost_last;     /* kebab 0064: the fences a recovery lost */
    KGMBuffer chunk[KUC_CHUNKS];
    uint64_t pinned;                    /* kebab 0065: its objects' bytes */
    KUCBo *imports;                     /* kebab 0065: not yet released */
};

'''),
        (r''' * verdict set; 0 once the GPU runs again (the guilty space told), otherwise the GPU is lost */
static int (*kuc_recover)(int verdict);

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
static void KUCMemFree(KUCBo *);
static void KUCMemRetain(void *memory);
static void KUCMemRelease(void *memory);
''',
         r''' * verdict set; 0 once the GPU runs again (the guilty space told), otherwise the GPU is lost */
static int (*kuc_recover)(int verdict);
/* kebab 0065: pinned bytes and their limits (KUCLimits()); a switch that failed part-way; the counts */
static uint64_t kuc_pinned, kuc_pin_space_limit, kuc_pin_all_limit;
static uint32_t kuc_unsure, kuc_core_verdicts, kuc_import_flushes, kuc_pin_refused;

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
static void KUCMemFree(KUCBo *);
static void KUCMemFlush(KUCBo *);
static void KUCLimits(void);
static void KUCMemRetain(void *memory);
static void KUCMemRelease(void *memory);
'''),
        (r'''#ifndef KGF_HOST
#include <IOKit/IOBufferMemoryDescriptor.h>
extern "C" task_t kernel_task;
#define KUC_LOOPBACK_TASK ((void *)kernel_task)
''',
         r'''#ifndef KGF_HOST
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <mach/vm_param.h>
extern "C" task_t kernel_task;
#define KUC_LOOPBACK_TASK ((void *)kernel_task)
'''),
        (r'''    b->prepared = 0;
}
#endif /* !KGF_HOST */

''',
         r'''    b->prepared = 0;
}
/* kebab 0065: an import's pages cleaned and invalidated to the point of coherency by physical address,
 * a run of contiguous pages at a time */
static void
KUCMemFlush(KUCBo *b)
{
    for (uint32_t i = 0; i < b->pages;) {
        uint32_t n = 1;
        while (i + n < b->pages && b->pa[i + n] == b->pa[i] + (uint64_t)n * KUC_PAGE) {
            ++n;
        }
        flush_dcache((vm_offset_t)b->pa[i], n * KUC_PAGE, TRUE);
        i += n;
    }
    KCPNativeBarrier(&kcp_native);
    ++kuc_import_flushes;
}
/* kebab 0065: a quarter of the memory per space, half for all */
static void
KUCLimits(void)
{
    kuc_pin_space_limit = max_mem / 4;
    kuc_pin_all_limit = max_mem / 2;
}
#endif /* !KGF_HOST */

'''),
        (r'''}

/* kebab 0064: under kuc_lock, after a step failed: 0 if there was a verdict to recover from and the GPU
 * runs again, so the step may run once more */
static int
KUCRecovered(void)
{
    if (!kuc_recover || kuc_lost || !__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE)) {
        return EIO;
    }
    return KUCCheck();
}

''',
         r'''}

/* kebab 0065: under kuc_lock, a core step's GPU error. With recovery on it becomes the engine's verdict
 * (KGE_BY_CORE) unless there is one already, and is recovered from: 0 once the GPU runs again.
 * Otherwise, or if the recovery fails, the GPU is lost: ENXIO. */
static int
KUCFail(int error)
{
    if (kuc_recover && !kuc_lost) {
        uint32_t none = 0;
        if (__atomic_compare_exchange_n(&kgf_error, &none, (uint32_t)(error ? error : EIO), false, __ATOMIC_ACQ_REL,
            __ATOMIC_ACQUIRE)) {
            __atomic_store_n(&kgf_verdict_by, (uint32_t)KGE_BY_CORE, __ATOMIC_RELEASE);
            ++kuc_core_verdicts;
        }
        return KUCCheck();
    }
    KUCLose(error);
    return ENXIO;
}

'''),
        (r'''}

/* Bank 1's TLB for one ASID, then a sync; under kgf_lock after a gate pass */
static int
''',
         r'''}

/* kebab 0065: until `seq` retires, for as long as fences keep retiring: ETIMEDOUT only once none has for
 * KUC_DRAIN_MS, longer than the watchdog's longest window (kgf_hang_ms stretched KGF_CP_MOVES times) */
static int
KUCDrainSeq(uint32_t seq)
{
    for (;;) {
        const uint32_t before = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
        const int error = KUCWaitSeq(seq, (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC);
        if (error != ETIMEDOUT || __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) == before) {
            return error;
        }
    }
}

/* Bank 1's TLB for one ASID, then a sync; under kgf_lock after a gate pass */
static int
'''),
        (r'''
/* Under kuc_lock: bank 1 to space s's table (none: the kernel's), with the CP drained and idle and
 * the full gate passing before and after, as GPUSPACE switches */
static int
KUCSwitch(KUCSpace *s)
''',
         r'''
/* Under kuc_lock: bank 1 to space s's table (none: the kernel's), with the CP drained and idle and
 * the full gate passing before and after, as GPUSPACE switches. kebab 0065: kvg_space_ttbr0 once
 * TTBR0 reads back; after a failure there, it and kuc_installed follow what bank 1 reads, and
 * kuc_unsure stays until a switch completes. */
static int
KUCSwitch(KUCSpace *s)
'''),
        (r'''    auto *d = KUCD();
    const uint32_t last = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    int error = KUCWaitSeq(last, (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC);
    kebab_gpu_irq_sample idle = {};
    for (uint32_t n = 0; !error; ++n) {
''',
         r'''    auto *d = KUCD();
    const uint32_t last = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    int error = KUCDrainSeq(last);
    kebab_gpu_irq_sample idle = {};
    for (uint32_t n = 0; !error; ++n) {
'''),
        (r'''    }
    const uint64_t ttbr0 = s ? s->ttbr0 : kuc_kernel_ttbr0;
    uint64_t back = 0;
    IOLockLock(kgf_lock);
    error = KCPNativeGate(&kcp_native);
    if (!error) {
        kvg_space_ttbr0 = s ? ttbr0 : 0;
        error = KVGNativeWrite64(&kvg_native, 0x9020, ttbr0);   /* CB1 TTBR0 */
        KVGNativeBarrier(NULL);
''',
         r'''    }
    const uint64_t ttbr0 = s ? s->ttbr0 : kuc_kernel_ttbr0;
    const uint64_t mask = KG_PTE_PA | 0xffff000000000000ULL;
    uint64_t back = 0;
    bool wrote = false;
    IOLockLock(kgf_lock);
    error = KCPNativeGate(&kcp_native);
    if (!error) {
        kuc_unsure = 1;
        wrote = true;
        error = KVGNativeWrite64(&kvg_native, 0x9020, ttbr0);   /* CB1 TTBR0 */
        KVGNativeBarrier(NULL);
'''),
        (r'''        error = KVGNativeRead64(&kvg_native, 0x9020, &back);
    }
    if (!error && ((back ^ ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        error = EIO;
    }
    if (!error) {
        error = KUCTlb(s ? s->asid : (uint32_t)KUC_KERNEL_ASID, &d->switch_tlb_polls);
    }
''',
         r'''        error = KVGNativeRead64(&kvg_native, 0x9020, &back);
    }
    if (!error && ((back ^ ttbr0) & mask)) {
        error = EIO;
    }
    if (!error) {
        kvg_space_ttbr0 = s ? ttbr0 : 0;
        kuc_installed = s;
        error = KUCTlb(s ? s->asid : (uint32_t)KUC_KERNEL_ASID, &d->switch_tlb_polls);
    }
'''),
        (r'''        error = KCPNativeGate(&kcp_native);
    }
    IOLockUnlock(kgf_lock);
    if (!error) {
        kuc_installed = s;
        ++d->switches;
    }
''',
         r'''        error = KCPNativeGate(&kcp_native);
    }
    if (error && wrote && kuc_installed != s && !KVGNativeRead64(&kvg_native, 0x9020, &back) &&
        !((back ^ ttbr0) & mask)) {
        kvg_space_ttbr0 = s ? ttbr0 : 0;        /* the new table is in after all */
        kuc_installed = s;
    }
    IOLockUnlock(kgf_lock);
    if (!error) {
        kuc_unsure = 0;
        ++d->switches;
    }
'''),
        (r'''}

static void
KUCBoFree(KUCBo *b)
{
    KUCMemFree(b);
    if (b->pa) {
''',
         r'''}

/* kebab 0065: off its space's import list */
static void
KUCUnlinkImport(KUCBo *b)
{
    for (KUCBo **link = b->space ? &b->space->imports : nullptr; link && *link; link = &(*link)->inext) {
        if (*link == b) {
            *link = b->inext;
            break;
        }
    }
    b->inext = nullptr;
}

static void
KUCBoFree(KUCBo *b)
{
    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
    if (b->space) {
        b->space->pinned -= b->charged;
    }
    kuc_pinned -= b->charged;
    b->charged = 0;
    KUCMemFree(b);
    if (b->pa) {
'''),
        (r'''
static void KUCFreeSpaces(void);

/* Under kuc_lock: released objects whose fence has retired are unmapped (their ASIDs' TLB entries
''',
         r'''
static void KUCFreeSpaces(void);

/* The TLB entries of the spaces in `slots` dropped, under kgf_lock after a pass of the cheap gate */
static int
KUCTlbSpaces(uint32_t slots, uint32_t *polls)
{
    IOLockLock(kgf_lock);
    int error = KCPFastGate();
    for (uint32_t slot = 0; !error && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        if (slots & (1u << slot)) {
            error = KUCTlb(kuc_space[slot].asid, polls);
        }
    }
    IOLockUnlock(kgf_lock);
    return error;
}

/* Under kuc_lock: released objects whose fence has retired are unmapped (their ASIDs' TLB entries
'''),
        (r'''        }
    }
    int error = 0;
    if (asids) {
        IOLockLock(kgf_lock);
        error = KCPFastGate();
        for (uint32_t slot = 0; !error && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
            if (asids & (1u << slot)) {
                error = KUCTlb(kuc_space[slot].asid, &d->unmap_tlb_polls);
            }
        }
        IOLockUnlock(kgf_lock);
    }
    while (done) {
''',
         r'''        }
    }
    int error = asids ? KUCTlbSpaces(asids, &d->unmap_tlb_polls) : 0;
    if (error && !KUCFail(error)) {
        error = KUCTlbSpaces(asids, &d->unmap_tlb_polls);     /* kebab 0065: recovered from: once more */
    }
    while (done) {
'''),
        (r'''            continue;
        }
        int error = kuc_installed == s ? KUCSwitch(nullptr) : 0;
        if (!error) {
            IOLockLock(kgf_lock);
            error = KCPFastGate();
            if (!error) {
                error = KUCTlb(s->asid, &d->unmap_tlb_polls);
            }
            IOLockUnlock(kgf_lock);
        }
        if (error) {
''',
         r'''            continue;
        }
        int error = 0;
        for (uint32_t tries = 0;; ++tries) {
            error = kuc_installed == s ? KUCSwitch(nullptr) : 0;
            if (!error) {
                error = KUCTlbSpaces(1u << slot, &d->unmap_tlb_polls);
            }
            if (!error || tries || KUCFail(error)) {
                break;                  /* kebab 0065: once more after a recovery */
            }
        }
        if (error) {
'''),
        (r'''        ++d->spaces_freed;
    }
}

''',
         r'''        ++d->spaces_freed;
    }
}

/* kebab 0065: a run's new state: nothing pinned, the limits, the switch sure, the counts 0 */
static void
KUCFresh(void)
{
    kuc_pinned = 0;
    KUCLimits();
    kuc_unsure = kuc_core_verdicts = kuc_import_flushes = kuc_pin_refused = 0;
    kgf_cp_moves = kgf_late_deliveries = 0;
}

'''),
        (r'''}

static int
KUCAllocOp(void *, void *space, uint64_t bytes, uint32_t align_log2, uint32_t contiguous, void **bo, uint64_t *cpu_bytes)
''',
         r'''}

/* kebab 0065: under kuc_lock, room for `bytes` more pinned by space s */
static int
KUCPinCheck(const KUCSpace *s, uint64_t bytes)
{
    if (bytes > kuc_pin_space_limit - (s->pinned < kuc_pin_space_limit ? s->pinned : kuc_pin_space_limit) ||
        bytes > kuc_pin_all_limit - (kuc_pinned < kuc_pin_all_limit ? kuc_pinned : kuc_pin_all_limit)) {
        ++kuc_pin_refused;
        ++KUCD()->core_refused;
        return ENOMEM;
    }
    return 0;
}

static void
KUCCharge(KUCBo *b, uint64_t bytes)
{
    b->charged = bytes;
    b->space->pinned += bytes;
    kuc_pinned += bytes;
}

static int
KUCAllocOp(void *, void *space, uint64_t bytes, uint32_t align_log2, uint32_t contiguous, void **bo, uint64_t *cpu_bytes)
'''),
        (r'''    if (!error) {
        error = KUCCheck();
    }
    if (!error) {
        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (!error) {
        const uint64_t align = contiguous && align_log2 > 14 ? 1ull << align_log2 : (uint64_t)KUC_CPU_PAGE;
''',
         r'''    if (!error) {
        error = KUCCheck();
    }
    if (!error) {
        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    if (!error) {
        error = KUCPinCheck(s, (bytes + KUC_CPU_PAGE - 1) & ~(uint64_t)(KUC_CPU_PAGE - 1));
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (!error) {
        const uint64_t align = contiguous && align_log2 > 14 ? 1ull << align_log2 : (uint64_t)KUC_CPU_PAGE;
'''),
        (r'''            ++KUCD()->core_refused;
        } else {
            ++KUCD()->bos_allocated;
            *bo = b;
''',
         r'''            ++KUCD()->core_refused;
        } else {
            KUCCharge(b, b->cpu_bytes);
            ++KUCD()->bos_allocated;
            *bo = b;
'''),
        (r'''        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
''',
         r'''        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    /* kebab 0065: the caller's whole 16 KiB pages */
    const uint64_t pinned = ((address + bytes + KUC_CPU_PAGE - 1) & ~(uint64_t)(KUC_CPU_PAGE - 1)) -
        (address & ~(uint64_t)(KUC_CPU_PAGE - 1));
    if (!error) {
        error = KUCPinCheck(s, pinned);
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
'''),
        (r'''            ++KUCD()->core_refused;
        } else {
            ++KUCD()->imports;
            *bo = b;
''',
         r'''            ++KUCD()->core_refused;
        } else {
            KUCCharge(b, pinned);
            b->inext = s->imports;
            s->imports = b;
            ++KUCD()->imports;
            *bo = b;
'''),
        (r'''    auto *b = (KUCBo *)bo;
    IOLockLock(kuc_lock);
    b->release_fence = last_fence;
    b->next = kuc_grave;
''',
         r'''    auto *b = (KUCBo *)bo;
    IOLockLock(kuc_lock);
    if (b->imported) {
        KUCUnlinkImport(b);             /* kebab 0065 */
    }
    b->release_fence = last_fence;
    b->next = kuc_grave;
'''),
        (r'''        }
        ++d->ring_waits;
        const int error = KUCWaitSeq(kuc_ring[kuc_ring_head].seq, (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC);
        if (error) {
            return error;
''',
         r'''        }
        ++d->ring_waits;
        const int error = KUCDrainSeq(kuc_ring[kuc_ring_head].seq);
        if (error) {
            return error;
'''),
        (r'''        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    uint32_t n = 0;
    if (!error) {
''',
         r'''        error = KUCUsable(s);           /* kebab 0064: a recovery just now may have lost its context */
    }
    for (KUCBo *b = error ? nullptr : s->imports; b; b = b->inext) {
        if (b->mapped) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read */
        }
    }
    uint32_t n = 0;
    if (!error) {
'''),
        (r'''    /* The switch, the ring's room, the submission. kebab 0064: a verdict met on the way (the switch's
     * drain waits for the installed client's work) is recovered from, then the steps run once more; if
     * the work lost was this space's, its context is (ENXIO). Any other failure loses the GPU. */
    for (uint32_t tries = 0; !error; ++tries) {
        if (kuc_installed != s) {
            error = KUCSwitch(s);
        }
''',
         r'''    /* The switch, the ring's room, the submission. kebab 0064: a verdict met on the way (the switch's
     * drain waits for the installed client's work) is recovered from, then the steps run once more; if
     * the work lost was this space's, its context is (ENXIO). Any other failure loses the GPU.
     * kebab 0065: any failure is recovered from (KUCFail()); a second one in this call gives EIO. */
    for (uint32_t tries = 0; !error; ++tries) {
        if (kuc_installed != s || kuc_unsure) {
            error = KUCSwitch(s);
        }
'''),
        (r'''            break;
        }
        if (!tries && !KUCRecovered()) {
            error = KUCUsable(s);
            continue;
        }
        KUCLose(error);
        error = ENXIO;
    }
    IOLockUnlock(kuc_lock);
    return error;
}

''',
         r'''            break;
        }
        if (KUCFail(error)) {
            error = ENXIO;
            break;
        }
        error = KUCUsable(s);
        if (!error && tries) {
            error = EIO;
        }
    }
    IOLockUnlock(kuc_lock);
    return error;
}

/* kebab 0065: once a wait returns, the space's imports mapped writable cleaned and invalidated, so the
 * caller's cacheable mappings see what the GPU wrote */
static void
KUCWaitFlush(KUCSpace *s)
{
    IOLockLock(kuc_lock);
    for (KUCBo *b = s->used && !s->closing ? s->imports : nullptr; b; b = b->inext) {
        if (b->mapped && b->writable) {
            KUCMemFlush(b);
        }
    }
    IOLockUnlock(kuc_lock);
}

'''),
        (r'''        const uint64_t spent = KGFNs(begin, mach_absolute_time());
        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0);
        if (error == ETIMEDOUT || (!error && !kuc_recover)) {
            return error;
''',
         r'''        const uint64_t spent = KGFNs(begin, mach_absolute_time());
        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0);
        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
        }
        if (error == ETIMEDOUT || (!error && !kuc_recover)) {
            return error;
'''),
        (r'''    kuc_next_fence = KUC_FIRST;
    kuc_recover = nullptr;              /* kebab 0064: GPUCLIENT keeps step 5's rule */
    error = KGFStart(r);
    if (error) {
''',
         r'''    kuc_next_fence = KUC_FIRST;
    kuc_recover = nullptr;              /* kebab 0064: GPUCLIENT keeps step 5's rule */
    KUCFresh();                         /* kebab 0065 */
    error = KGFStart(r);
    if (error) {
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Reset.h': [
        (r''' * A failure anywhere loses the GPU (the core blames the installed client, as in step 5) and the run
 * quarantines. At most KEBAB_GPU_RESET_MAX recoveries per run.
 *
 * Stores: those of 0062's power-off and 0063b's power-on (their allow-lists), GPUFENCE's (the mask,
''',
         r''' * A failure anywhere loses the GPU (the core blames the installed client, as in step 5) and the run
 * quarantines. At most KEBAB_GPU_RESET_MAX recoveries per run.
 *
 * kebab 0065 (the code review's fixes): the engine serves late deliveries here (kgf_late_ok) and looks at
 * the CP before it calls a stop a hang; a core step's own GPU error is recovered from too (by: CORE).
 * GPURESET adds, after B's rounds: B's pin limit lowered for one allocation, which is refused; then B3,
 * a job that runs longer than the watchdog's time but keeps moving (four waits the CPU releases 200 ms
 * apart), through an import the CPU wrote without cleaning and read while B3 ran: no recovery, the
 * CP's moves counted, the words right. The record is schema 2.
 *
 * Stores: those of 0062's power-off and 0063b's power-on (their allow-lists), GPUFENCE's (the mask,
'''),
        (r'''    }
    z->phase = KGZ_ROUNDS;

    /* Everyone frees and closes: all tables and objects gone, the kernel's table back */
    x->step = 11;
    if (KUCFreeBo(x, KUC_B, h[RDATA]) || KUCFreeBo(x, KUC_B, h[RCMD]) || KUCFreeBo(x, KUC_B, h[BDATA]) ||
        KUCFreeBo(x, KUC_B, h[BCMD]) || KUCFreeBo(x, KUC_C, h[CDATA]) || KUCFreeBo(x, KUC_C, h[CCMD])) {
        return EIO;
''',
         r'''    }
    z->phase = KGZ_ROUNDS;
    return 0;
}

/* kebab 0065: B's pin limit lowered for one allocation; then B3, longer than the watchdog's time but
 * moving, through an import the CPU wrote without cleaning and read while B3 ran */
static int
KGZLong(KUCScript *x, kebab_gpu_reset_detail *z, uint64_t *h, uint32_t **kbuf)
{
    enum { BDATA = 3, LCMD = 8, LIMPORT = 9 };
    x->step = 11;
    IOLockLock(kuc_lock);
    const uint64_t limit = kuc_pin_space_limit;
    kuc_pin_space_limit = kuc_space[1].pinned + KUC_CPU_PAGE;
    IOLockUnlock(kuc_lock);
    const kga_bo_alloc big = {2 * KUC_CPU_PAGE, 12, 0};
    kga_handle hh = {};
    const IOReturn refused = KGDCall(&x->conn[KUC_B], KGA_BO_ALLOC, &big, sizeof(big), &hh, sizeof(hh));
    KUCLog(x, KUC_B, KGA_BO_ALLOC, (uint32_t)refused, refused == kIOReturnNoMemory ? KGC_CALL_OK : 0);
    IOLockLock(kuc_lock);
    kuc_pin_space_limit = limit;
    IOLockUnlock(kuc_lock);
    z->pin_alloc = (uint32_t)refused;
    if (refused != kIOReturnNoMemory || kuc_pin_refused != 1) {
        return KGZStepFail(x, z, KGZR_CORE);
    }

    /* The import; then its word written by the CPU and left in its cache */
#ifndef KGF_HOST
    *kbuf = (uint32_t *)IOMallocAligned(KUC_CPU_PAGE, KUC_CPU_PAGE);
#else
    *kbuf = (uint32_t *)aligned_alloc(KUC_CPU_PAGE, KUC_CPU_PAGE);
#endif
    if (!*kbuf) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
    memset(*kbuf, 0, KUC_CPU_PAGE);
    KGMClean((uintptr_t)*kbuf, KUC_CPU_PAGE);
    volatile uint32_t *page = *kbuf + KUC_PAGE / 4;
    const kga_bo_import imp = {(uint64_t)(uintptr_t)*kbuf + KUC_PAGE, KUC_PAGE};
    kga_handle ih = {};
    KUC_EXPECT(KUC_B, KGA_BO_IMPORT, &imp, sizeof(imp), &ih, sizeof(ih), kIOReturnSuccess);
    h[LIMPORT] = ih.handle;
    if (KUCMapAt(x, KUC_B, h[LIMPORT], KEBAB_GPU_RESET_LONG_IMPORT, 3, kIOReturnSuccess) ||
        KUCAlloc(x, KUC_B, 65536, 0, &h[LCMD]) ||
        KUCMapAt(x, KUC_B, h[LCMD], KEBAB_GPU_RESET_LONG_CMD, 3, kIOReturnSuccess)) {
        return EIO;
    }
    page[KEBAB_GPU_RESET_LONG_SRC / 4] = KEBAB_GPU_CLIENT_MARK(3, 6);
    KUCBo *cmd = KUCBoOf(x, KUC_B, h[LCMD]);
    KUCBo *bdata = KUCBoOf(x, KUC_B, h[BDATA]);
    if (!cmd || !bdata) {
        return KUCStepFail(x, KGCR_STEP);
    }

    /* B3: the import's word copied; four waits, each behind two CP_NOPs; a word into the import */
    auto *w = (volatile uint32_t *)cmd->cpu;
    uint32_t n = 0;
    w[n++] = KCPType7(0x73, 5);                         /* CP_MEM_TO_MEM */
    w[n++] = 0;
    w[n++] = KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_LONG_COPY;
    w[n++] = 0;
    w[n++] = KEBAB_GPU_RESET_LONG_IMPORT + KEBAB_GPU_RESET_LONG_SRC;
    w[n++] = 0;
    for (uint32_t k = 0; k < KEBAB_GPU_RESET_LONG_WAITS; ++k) {
        for (uint32_t p = 0; p < 2; ++p) {
            w[n++] = KCPType7(0x10, KEBAB_GPU_RESET_LONG_PAD);      /* CP_NOP */
            for (uint32_t i = 0; i < KEBAB_GPU_RESET_LONG_PAD; ++i) {
                w[n++] = 0;
            }
        }
        w[n++] = KCPType7(0x3c, 6);                     /* CP_WAIT_REG_MEM, as A2's */
        w[n++] = 3u | (1u << 4);
        w[n++] = KEBAB_GPU_CLIENT_DATA + KEBAB_GPU_RESET_LONG_WAIT(k);
        w[n++] = 0;
        w[n++] = KEBAB_GPU_RESET_WAIT_REF;
        w[n++] = 0xffffffffu;
        w[n++] = 16;
    }
    uint32_t tail[4];
    KUCWrite(tail, KEBAB_GPU_RESET_LONG_IMPORT + KEBAB_GPU_RESET_LONG_DST, KEBAB_GPU_CLIENT_MARK(3, 7));
    for (uint32_t i = 0; i < 4; ++i) {
        w[n++] = tail[i];
    }
    static_assert(6 + KEBAB_GPU_RESET_LONG_WAITS * (2 * (1 + KEBAB_GPU_RESET_LONG_PAD) + 7) + 4 <= 65536 / 4,
        "B3 fits its command object");
    KGMClean(cmd->cpu, 65536);
    const uint32_t resets = z->resets, moves = kgf_cp_moves;
    const kga_submit_buffer one = {h[LCMD], KEBAB_GPU_RESET_LONG_CMD, n * 4ull};
    if (KUCSubmit(x, KUC_B, &one, 1, &z->fence_long, kIOReturnSuccess)) {
        return EIO;
    }
    const uint64_t begin = mach_absolute_time();
    for (uint32_t k = 0; k < KEBAB_GPU_RESET_LONG_WAITS; ++k) {
        KGXSleepMs(KEBAB_GPU_RESET_LONG_GAP_MS);
        if (k == 1) {
            z->long_dst_seen = page[KEBAB_GPU_RESET_LONG_DST / 4];   /* now in the CPU's cache */
        }
        KGZPutWord(bdata, KEBAB_GPU_RESET_LONG_WAIT(k), KEBAB_GPU_RESET_WAIT_REF);
    }
    z->long_wait = KGZWait(x, KUC_B, z->fence_long, kIOReturnSuccess);
    z->long_us = KGFNs(begin, mach_absolute_time()) / 1000;
    z->long_dst = page[KEBAB_GPU_RESET_LONG_DST / 4];  /* no clean here: the core's, once the wait returned */
    z->long_copy = KUCWord(bdata, KEBAB_GPU_RESET_LONG_COPY);
    z->long_resets = z->resets - resets;
    z->long_moves = kgf_cp_moves - moves;
    if (z->long_wait != (uint32_t)kIOReturnSuccess || z->long_copy != KEBAB_GPU_CLIENT_MARK(3, 6) ||
        z->long_dst != KEBAB_GPU_CLIENT_MARK(3, 7) || z->long_dst_seen) {
        return KGZStepFail(x, z, KGZR_WORDS);
    }
    if (z->long_resets || !z->long_moves || z->long_us < (uint64_t)KEBAB_GPU_FAULT_WATCHDOG_MS * 1000) {
        return KGZStepFail(x, z, KGZR_RESETS);
    }
    z->phase = KGZ_LONG;
    return 0;
}

/* Everyone frees and closes: all tables and objects gone, the kernel's table back */
static int
KGZClose(KUCScript *x, kebab_gpu_reset_detail *z, uint64_t *h)
{
    enum { BCMD = 2, BDATA = 3, CCMD = 4, CDATA = 5, RCMD = 6, RDATA = 7, LCMD = 8, LIMPORT = 9 };
    auto *d = &x->o->detail;
    x->step = 12;
    if (KUCFreeBo(x, KUC_B, h[LIMPORT]) || KUCFreeBo(x, KUC_B, h[LCMD]) ||
        KUCFreeBo(x, KUC_B, h[RDATA]) || KUCFreeBo(x, KUC_B, h[RCMD]) || KUCFreeBo(x, KUC_B, h[BDATA]) ||
        KUCFreeBo(x, KUC_B, h[BCMD]) || KUCFreeBo(x, KUC_C, h[CDATA]) || KUCFreeBo(x, KUC_C, h[CCMD])) {
        return EIO;
'''),
        (r'''    z->bos_kept = d->bos_kept;
    z->installed_end = kuc_installed ? kuc_installed->slot + 1 : 0;
    if (d->spaces_freed != 3 || d->bos_freed != 8 || d->bos_kept || kuc_installed || kvg_space_ttbr0 ||
        kuc_grave || kuc_kept) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
''',
         r'''    z->bos_kept = d->bos_kept;
    z->installed_end = kuc_installed ? kuc_installed->slot + 1 : 0;
    if (d->spaces_freed != 3 || d->bos_freed != 10 || d->bos_kept || kuc_installed || kvg_space_ttbr0 ||
        kuc_grave || kuc_kept || kuc_pinned || kuc_import_flushes != 3) {
        return KGZStepFail(x, z, KGZR_CORE);
    }
'''),
        (r'''
static int
KGZScript(KUCScript *x, kebab_gpu_reset_detail *z)
{
    uint64_t h[8] = {};
    static const unsigned opening[2] = {KUC_A, KUC_B};    /* A in slot 0, B in slot 1 */
    x->step = 1;
''',
         r'''
static int
KGZScript(KUCScript *x, kebab_gpu_reset_detail *z, uint32_t **kbuf)
{
    uint64_t h[10] = {};
    static const unsigned opening[2] = {KUC_A, KUC_B};    /* A in slot 0, B in slot 1 */
    x->step = 1;
'''),
        (r'''    if (!error) {
        error = KGZRounds(x, z, h);
    }
    return error;
''',
         r'''    if (!error) {
        error = KGZRounds(x, z, h);
    }
    if (!error) {
        error = KGZLong(x, z, h, kbuf);     /* kebab 0065 */
    }
    if (!error) {
        error = KGZClose(x, z, h);
    }
    return error;
'''),
        (r'''    kgz_begin = begin;
    kuc_recover = KGZRecover;
    error = KGFStart(r);
    if (error) {
''',
         r'''    kgz_begin = begin;
    kuc_recover = KGZRecover;
    KUCFresh();                         /* kebab 0065 */
    kgf_late_ok = 1;
    uint32_t *kbuf = nullptr;
    error = KGFStart(r);
    if (error) {
'''),
        (r'''        d->phase = KGC_RUNNING;
        z->phase = KGZ_RUNNING;
        error = KGZScript(x, z);
    }
    /* Whatever is still open closes; with the GPU there, what waits for a fence goes once it retires */
    x->step = 12;
    for (unsigned c = 0; c < 3; ++c) {
        if (x->conn[c].state == KGDC_OPEN) {
''',
         r'''        d->phase = KGC_RUNNING;
        z->phase = KGZ_RUNNING;
        error = KGZScript(x, z, &kbuf);
    }
    /* Whatever is still open closes; with the GPU there, what waits for a fence goes once it retires */
    x->step = 13;
    for (unsigned c = 0; c < 3; ++c) {
        if (x->conn[c].state == KGDC_OPEN) {
'''),
        (r'''    __atomic_store_n(&kuc_live, 0, __ATOMIC_RELEASE);
    kuc_recover = nullptr;
    const int stop = KGFStop(r);
    if (!error && !stop) {
        d->phase = KGC_STOPPED;
''',
         r'''    __atomic_store_n(&kuc_live, 0, __ATOMIC_RELEASE);
    kuc_recover = nullptr;
    /* kebab 0065: the import's page stays with the boot unless everything was freed */
    if (kbuf && z->phase == KGZ_CLOSED && !kuc_lost && !kuc_kept && !kuc_grave) {
#ifndef KGF_HOST
        IOFreeAligned(kbuf, KUC_CPU_PAGE);
#else
        free(kbuf);
#endif
    }
    const int stop = KGFStop(r);
    kgf_late_ok = 0;
    z->cp_moves = kgf_cp_moves;         /* kebab 0065: the run's counts */
    z->late_deliveries = kgf_late_deliveries;
    z->core_verdicts = kuc_core_verdicts;
    z->import_flushes = kuc_import_flushes;
    z->pin_refused = kuc_pin_refused;
    if (!error && !stop) {
        d->phase = KGC_STOPPED;
'''),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''            z->c1_word, z->c2_wait, (unsigned long long)z->c2_us, z->c_faults, z->c2_land, z->c2_after,
            (unsigned long long)z->fence_c1, (unsigned long long)z->fence_c2);
        printf("KEBAB GPURESET: core; spaces=%u/%u/%u switches=%u tlbi=%u bos=%u/%u/%u pages=%u/%u tables=%u "
            "deferred=%u submissions=%u ring_waits=%u inflight=%u installed_end=%u calls=%u refused=%u\n",
''',
         r'''            z->c1_word, z->c2_wait, (unsigned long long)z->c2_us, z->c_faults, z->c2_land, z->c2_after,
            (unsigned long long)z->fence_c1, (unsigned long long)z->fence_c2);
        /* kebab 0065: the pin limit, B3, the run's counts */
        printf("KEBAB GPURESET: long; pin=%#x wait=%#x copy=%#x dst=%#x seen=%#x resets=%u moves=%u long_us=%llu "
            "fence=%llu; cp_moves=%u late=%u core_verdicts=%u flushes=%u pin_refused=%u\n", z->pin_alloc, z->long_wait,
            z->long_copy, z->long_dst, z->long_dst_seen, z->long_resets, z->long_moves, (unsigned long long)z->long_us,
            (unsigned long long)z->fence_long, z->cp_moves, z->late_deliveries, z->core_verdicts, z->import_flushes,
            z->pin_refused);
        printf("KEBAB GPURESET: core; spaces=%u/%u/%u switches=%u tlbi=%u bos=%u/%u/%u pages=%u/%u tables=%u "
            "deferred=%u submissions=%u ring_waits=%u inflight=%u installed_end=%u calls=%u refused=%u\n",
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0065' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
