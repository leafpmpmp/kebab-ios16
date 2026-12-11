#!/usr/bin/env python3
"""The swap's wait (kebab 0070, stage 3 step 4c; on top of 0069).

A process draws into an IOSurface (wired kernel memory, mapped cacheable into its task) by importing
its pages into its GPU space and submitting work that writes them; CoreAnimation then swaps it without
waiting. The framebuffer's swap is a CPU copy, and the GPU's writes reach memory past the CPU's caches,
so a swap could show a frame the GPU has not finished, or old lines the CPU still caches.

The core (KebabNativeA650Client.h): an import mapped writable carries the fence of its space's last
submission (written) and the fence up to which the CPU's view of it is known to show what the GPU wrote
(seen). A client's wait, whose flush already makes the CPU's view coherent, sets seen; kuc_dirty counts
the imports with written != seen. A submission names only command buffers (houji's ABI, unchanged), so a
space's every writable import counts as written by each of its submissions, and by one still to run when
the import is mapped. A fence 2^31 or more before the next counts as retired.

kebab_gpu_surface_ready() (new KebabNativeA650Surface.h), called by present() (KebabFramebuffer.cpp)
before it copies a buffer surface region that is not empty, with what is left of KEBAB_FB_GPU_WAIT_MS
(100 ms) for the whole vsync tick (or the power-off drain; fGpuDeadline): at once while the core is not
serving or kuc_dirty is 0 (no lock taken: today's swaps cost nothing); otherwise, within the budget, the
surface's 16 KiB pages hashed, the latest written fence of the dirty imports with a page in it (every
space's, and those released or kept) waited for, the surface's whole pages cleaned and invalidated, and
each import wholly inside it whose fence had retired before the flush marked seen (never otherwise: once
the GPU is lost each swap of a surface with a dirty import flushes it). No waiting while a verdict is
pending or the GPU is lost (ENXIO), or while an earlier wait of 40 ms or more ran out and no fence has
retired since (EBUSY); a lock not got in time gives EAGAIN with nothing done. The core's lock is tried
once only while a verdict is pending or the GPU is lost, and after a call that had 40 ms or more went
without it, until a call gets it. The copy always goes ahead.

Console GPUSURF (126, on the GPU command thread; a GPU command; for a GPU no process draws on): through
AGXDeviceUserClient with the kernel as the task, a framebuffer-sized surface buffer imported and mapped
writable; the GPU's word in the CPU's view after the call (the CPU's line read while a CP_WAIT_REG_MEM
holds the job; that stale value printed, not checked); the call waiting for a job held until a thread
(holding its own reference to the command buffer's memory) releases it 20 ms later; another surface left
alone while the first is dirty; a last call with nothing to do for the surface, before and after the
close; the space back. The surface is kept for the boot if the core may still pin it. ACCEL? prints
"KEBAB GPUSURF: report; ..." after GPUSERVE's state.

Host-tested on t69's GPUSERVE model with 0065's CPU cache model for imports (the flush, the wait, apart
surfaces, a timeout then stuck, a hang recovered, the core's lock busy, an import half in a surface, one
released before its fence, a process killed while dirty, a surface too large for the hash, framebuffer-
sized surfaces, two surfaces in one space, the core's lock held long, no budget left, an import mapped
while its space's job is still to run, the GPU lost with a job still to end and between the flush and
the mark); GPUSERVE's, GPURESET's and 0059's models unchanged.

usage: patch-kebab-gpu-surface.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'iokit/Kernel/arm/KebabNativeA650Surface.h': r'''/*
 * kebab 0070 (stage 3 step 4c): the swap's wait.
 *
 * A process draws into an IOSurface (KebabSurface.cpp: wired kernel memory, mapped cacheable into its
 * task) by importing the surface's pages into its GPU space (KGA_BO_IMPORT) and submitting work that
 * writes them. CoreAnimation then swaps the surface without waiting for that work: on Apple's GPUs the
 * display waits. Here the swap is a CPU copy (KebabFramebuffer.cpp, present()), and the GPU's writes
 * reach memory past the CPU's caches, so before it copies a surface the framebuffer calls
 * kebab_gpu_surface_ready() with what is left of the vsync tick's budget (KEBAB_FB_GPU_WAIT_MS for every
 * surface the tick copies, not for each), which
 *   - returns at once while the core is not serving or no import has GPU writes the CPU's view may not
 *     show (kuc_dirty, read without the lock): the swap costs nothing until a process draws on the GPU;
 *   - otherwise takes its own lock and the core's within the budget (a submission can hold the core's
 *     through a drain, a recovery holds it throughout; not got in time: EAGAIN, nothing done). The
 *     core's is tried once only while the GPU has a verdict not yet taken in or is lost, and after a
 *     call that had KSF_LONG_NS (40 ms) or more did not get it, until a call gets it;
 *   - puts the surface's 16 KiB pages in a hash (a surface of more than KSF_PAGES_MAX pages, one whose
 *     segments add more than KSF_FILL_MAX, or one whose pages cannot be read, is taken to hold part of
 *     every import), and finds the latest `written` fence of the imports with a page in the surface and
 *     written != seen: every space's, and those released or kept;
 *   - waits for that fence within the budget, unless the GPU has a verdict not yet taken in or is lost
 *     (ENXIO at once), or an earlier wait of KSF_LONG_NS or more ran out and no fence has retired since
 *     (stuck: EBUSY at once);
 *     the watchdog's verdict and a client's next call recover the GPU, never the swap;
 *   - cleans and invalidates the surface's whole 16 KiB pages, whatever the wait returned, and then marks
 *     seen each import wholly inside the surface whose fence had retired before the flush began. Once the
 *     GPU is lost nothing is marked: each swap of a surface with a dirty import flushes it.
 * It returns 0 (nothing to do, or what the GPU wrote is now in the CPU's view), ETIMEDOUT (the wait ran
 * out), ENXIO (the GPU has a verdict or is lost), EBUSY (stuck) or EAGAIN (a lock not got in time).
 * Whatever it returns, the caller copies: a frame may be shown before the GPU finished it, never lost.
 * The hash and the flush are not in the budget: a framebuffer-sized surface's are ~1 ms (to be measured).
 *
 * Console GPUSURF (126; a GPU command) tests it through AGXDeviceUserClient with the kernel as the task,
 * on a GPU no process draws on: a framebuffer-sized surface buffer, made as KebabSurface.cpp makes them,
 * imported and mapped writable; the GPU's word in the CPU's view after the call (the CPU's line read
 * while a CP_WAIT_REG_MEM holds the job, its fence then waited for with no flush: the stale value
 * printed, not checked, since the line may have left the cache); the call waiting for a job held until
 * a thread releases it 20 ms later; another surface left alone while the first is dirty; a last call
 * with nothing to do for the surface, before and after the close.
 * ACCEL? prints the counts.
 */
#ifndef KEBAB_NATIVE_A650_SURFACE_H
#define KEBAB_NATIVE_A650_SURFACE_H

enum : uint32_t {
    KSF_SLOTS = 4096,                   /* the hash of a surface's 16 KiB pages */
    KSF_PAGES_MAX = KSF_SLOTS / 2,      /* 32 MiB of surface */
    KSF_FILL_MAX = KSF_SLOTS * 3 / 4,   /* pages a segment's ends may add */
    KSF_APART = 0, KSF_SOME = 1, KSF_INSIDE = 2,
};

struct kebab_gpu_surface_note {
    uint32_t looked, dirty, apart, waited, flushed, marked, all, stuck, busy;
    int32_t wait_error;
    uint64_t fence, walk_us, wait_us, flush_us;
};

static struct {
    uint64_t calls, looked, apart, waits, timeouts, lost, stuck, busy, flushes, all, marked;
    uint64_t walk_us_max, wait_us_max, flush_us_max, flush_us_sum;
} ksf;
static uint64_t ksf_hash[KSF_SLOTS];    /* 16 KiB page numbers; 0, none (no page below 0x20000 is a surface's) */
static IOLock *ksf_lock;                /* ksf_hash, the stuck and missed states, the counts but `calls`, `busy` */
static uint32_t ksf_stuck, ksf_stuck_retired, ksf_core_missed;
#define KSF_LONG_NS (40ull * NSEC_PER_MSEC)     /* a wait or a try this long that fails: something holds on */

#ifndef KGF_HOST
static uint64_t
KSFSegment(void *memory, uint64_t offset, uint64_t *length)
{
    IOByteCount extent = 0;
    const uint64_t pa = ((IOMemoryDescriptor *)memory)->getPhysicalSegment((IOByteCount)offset, &extent,
        kIOMemoryMapperNone);
    *length = extent;
    return pa;
}
/* Clean and invalidate to the point of coherency through the kernel's (cacheable) mapping: whole pages */
static void
KSFFlush(uintptr_t kernel, uint64_t bytes)
{
    while (bytes) {
        const uint32_t n = bytes > (1ull << 30) ? (1u << 30) : (uint32_t)bytes;
        flush_dcache((vm_offset_t)kernel, n, FALSE);
        kernel += n;
        bytes -= n;
    }
    KCPNativeBarrier(&kcp_native);
}
#endif /* !KGF_HOST */

static uint64_t
KSFUs(uint64_t since)
{
    return KGFNs(since, mach_absolute_time()) / NSEC_PER_USEC;
}

static IOLock *
KSFOwnLock(void)
{
    IOLock *lock = __atomic_load_n(&ksf_lock, __ATOMIC_ACQUIRE);
    if (!lock) {
        IOLock *fresh = IOLockAlloc();
        IOLock *expected = nullptr;
        if (fresh && __atomic_compare_exchange_n(&ksf_lock, &expected, fresh, false, __ATOMIC_ACQ_REL,
            __ATOMIC_ACQUIRE)) {
            lock = fresh;
        } else {
            if (fresh) {
                IOLockFree(fresh);
            }
            lock = expected;
        }
    }
    return lock;
}

/* The lock, or false once `budget_ns` since `begin` has gone */
static bool
KSFTake(IOLock *lock, uint64_t begin, uint64_t budget_ns)
{
    while (!IOLockTryLock(lock)) {
        if (KGFNs(begin, mach_absolute_time()) >= budget_ns) {
            return false;
        }
        IOSleep(1);
    }
    return true;
}

/* Under ksf_lock: the core's lock within what is left of the budget; one try while the GPU has a verdict or
 * is lost (a recovery to come holds it), or since a call with KSF_LONG_NS left went without it */
static bool
KSFTakeCore(uint64_t begin, uint64_t budget)
{
    const uint64_t spent = KGFNs(begin, mach_absolute_time());
    const bool once = ksf_core_missed || __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kuc_lost, __ATOMIC_ACQUIRE);
    if (KSFTake(kuc_lock, begin, once ? 0 : budget)) {
        ksf_core_missed = 0;
        return true;
    }
    if (!once && spent < budget && budget - spent >= KSF_LONG_NS) {
        ksf_core_missed = 1;
    }
    return false;
}

static uint32_t
KSFSlot(uint64_t page)
{
    return (uint32_t)((page * 0x9e3779b97f4a7c15ull) >> 52) & (KSF_SLOTS - 1);
}
static bool
KSFAdd(uint64_t page)
{
    for (uint32_t i = KSFSlot(page);; i = (i + 1) & (KSF_SLOTS - 1)) {
        if (!ksf_hash[i]) {
            ksf_hash[i] = page;
            return true;
        }
        if (ksf_hash[i] == page) {
            return false;
        }
    }
}
static bool
KSFHas(uint64_t page)
{
    for (uint32_t i = KSFSlot(page); ksf_hash[i]; i = (i + 1) & (KSF_SLOTS - 1)) {
        if (ksf_hash[i] == page) {
            return true;
        }
    }
    return false;
}

/* Under ksf_lock: the surface's pages in the hash; false when it cannot be (too large, a page unread) */
static bool
KSFPages(void *memory, uint64_t bytes)
{
    memset(ksf_hash, 0, sizeof(ksf_hash));
    if ((bytes + KUC_CPU_PAGE - 1) / KUC_CPU_PAGE > KSF_PAGES_MAX) {
        return false;
    }
    uint32_t added = 0;
    for (uint64_t offset = 0; offset < bytes;) {
        uint64_t length = 0;
        const uint64_t pa = KSFSegment(memory, offset, &length);
        if (!pa || !length || (pa >> 14) == 0) {
            return false;
        }
        if (length > bytes - offset) {
            length = bytes - offset;
        }
        for (uint64_t page = pa >> 14; page <= (pa + length - 1) >> 14; ++page) {
            if (KSFAdd(page) && ++added > KSF_FILL_MAX) {
                return false;
            }
        }
        offset += length;
    }
    return true;
}

/* Under ksf_lock: how much of an import's GPU pages are the surface's */
static uint32_t
KSFWhere(const KUCBo *b, bool all)
{
    if (all) {
        return KSF_SOME;
    }
    uint32_t in = 0;
    for (uint32_t i = 0; i < b->pages; ++i) {
        in += KSFHas(b->pa[i] >> 14) ? 1 : 0;
    }
    return !in ? KSF_APART : in == b->pages ? KSF_INSIDE : KSF_SOME;
}

struct KSFScanState {
    bool all, mark;
    uint32_t retired, dirty, apart, marked;
    uint64_t fence;
};
/* Under both locks */
static void
KSFVisit(KUCBo *b, KSFScanState *st)
{
    if (b->written == b->seen) {
        return;
    }
    ++st->dirty;
    const uint32_t where = KSFWhere(b, st->all);
    if (where == KSF_APART) {
        ++st->apart;
        return;
    }
    if (b->written > st->fence) {
        st->fence = b->written;
    }
    if (st->mark && where == KSF_INSIDE) {
        const uint64_t before = b->seen;
        KUCSeen(b, st->retired);
        st->marked += b->seen != before ? 1 : 0;
    }
}
/* Under both locks: every space's imports, then those released and waiting for their fence, then kept */
static void
KSFScan(KSFScanState *st)
{
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        for (KUCBo *b = kuc_space[slot].used ? kuc_space[slot].imports : nullptr; b; b = b->inext) {
            KSFVisit(b, st);
        }
    }
    for (KUCBo *b = kuc_grave; b; b = b->next) {
        if (b->imported) {
            KSFVisit(b, st);
        }
    }
    for (KUCBo *b = kuc_kept; b; b = b->next) {
        if (b->imported) {
            KSFVisit(b, st);
        }
    }
}

static void
KSFMax(uint64_t *max, uint64_t value)
{
    if (value > *max) {
        *max = value;
    }
}

extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    kebab_gpu_surface_note *note);
extern "C" int
kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    kebab_gpu_surface_note *note)
{
    kebab_gpu_surface_note n = {};
    if (note) {
        *note = n;
    }
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE) || !memory || !kernel || !bytes) {
        return 0;
    }
    __atomic_add_fetch(&ksf.calls, 1, __ATOMIC_RELAXED);
    if (!__atomic_load_n(&kuc_dirty, __ATOMIC_ACQUIRE)) {
        return 0;
    }
    const uint64_t begin = mach_absolute_time(), budget = budget_ns;
    n.looked = 1;
    IOLock *own = KSFOwnLock();
    if (!own || !KSFTake(own, begin, budget)) {
        __atomic_add_fetch(&ksf.busy, 1, __ATOMIC_RELAXED);
        n.busy = 1;
        if (note) {
            *note = n;
        }
        return EAGAIN;
    }
    ++ksf.looked;

    /* The surface's pages; the latest fence of a dirty import with a page in it */
    uint64_t t = mach_absolute_time();
    KSFScanState st = {};
    st.all = !KSFPages(memory, bytes);
    n.all = st.all;
    n.walk_us = KSFUs(t);
    KSFMax(&ksf.walk_us_max, n.walk_us);
    ksf.all += st.all ? 1 : 0;
    int error = 0;
    if (!KSFTakeCore(begin, budget)) {
        error = EAGAIN;
    } else {
        KSFScan(&st);
        IOLockUnlock(kuc_lock);
    }
    n.dirty = st.dirty;
    n.fence = st.fence;
    if (error || !st.fence) {
        n.busy = error ? 1 : 0;
        n.apart = error ? 0 : 1;
        __atomic_add_fetch(&ksf.busy, error ? 1 : 0, __ATOMIC_RELAXED);
        ksf.apart += error ? 0 : 1;
        IOLockUnlock(own);
        if (note) {
            *note = n;
        }
        return error;
    }

    /* The wait, within what is left of the budget */
    uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    if (KUCRetired(st.fence, retired)) {
        ksf_stuck = 0;
    } else if (__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE) || __atomic_load_n(&kuc_lost, __ATOMIC_ACQUIRE)) {
        error = ENXIO;                  /* a verdict not yet taken in, or the GPU lost: no waiting */
        ++ksf.lost;
    } else if (ksf_stuck && retired == ksf_stuck_retired) {
        error = EBUSY;
        n.stuck = 1;
        ++ksf.stuck;
    } else {
        ksf_stuck = 0;
        const uint64_t spent = KGFNs(begin, mach_absolute_time()), left = spent < budget ? budget - spent : 0;
        t = mach_absolute_time();
        error = KUCWaitSeq((uint32_t)st.fence, left);
        n.waited = 1;
        n.wait_us = KSFUs(t);
        ++ksf.waits;
        KSFMax(&ksf.wait_us_max, n.wait_us);
        if (error == ETIMEDOUT) {
            if (left >= KSF_LONG_NS) {  /* a wait with little of the tick left proves nothing */
                ksf_stuck = 1;
                ksf_stuck_retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
            }
            ++ksf.timeouts;
        } else if (error) {
            ++ksf.lost;
        }
    }
    n.wait_error = error;

    /* The flush of the surface's whole pages, whatever the wait said; then what is now in the CPU's view */
    retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    t = mach_absolute_time();
    const uintptr_t first = kernel & ~(uintptr_t)(KUC_CPU_PAGE - 1);
    KSFFlush(first, ((kernel + bytes + KUC_CPU_PAGE - 1) & ~(uintptr_t)(KUC_CPU_PAGE - 1)) - first);
    n.flushed = 1;
    n.flush_us = KSFUs(t);
    ++ksf.flushes;
    ksf.flush_us_sum += n.flush_us;
    KSFMax(&ksf.flush_us_max, n.flush_us);
    if (KSFTakeCore(begin, budget)) {
        KSFScanState mark = {};
        mark.all = st.all;
        mark.mark = true;
        mark.retired = retired;
        KSFScan(&mark);
        IOLockUnlock(kuc_lock);
        n.marked = mark.marked;
        ksf.marked += mark.marked;
    }
    IOLockUnlock(own);
    if (note) {
        *note = n;
    }
    return error;
}

extern "C" void kebab_gpu_surface_report(void);
extern "C" void
kebab_gpu_surface_report(void)
{
    printf("KEBAB GPUSURF: report; calls=%llu looked=%llu apart=%llu waits=%llu timeouts=%llu lost=%llu stuck=%llu "
        "busy=%llu flushes=%llu all=%llu marked=%llu dirty_now=%u us_max=%llu,%llu,%llu flush_us_avg=%llu\n",
        (unsigned long long)__atomic_load_n(&ksf.calls, __ATOMIC_RELAXED), (unsigned long long)ksf.looked,
        (unsigned long long)ksf.apart, (unsigned long long)ksf.waits, (unsigned long long)ksf.timeouts,
        (unsigned long long)ksf.lost, (unsigned long long)ksf.stuck,
        (unsigned long long)__atomic_load_n(&ksf.busy, __ATOMIC_RELAXED),
        (unsigned long long)ksf.flushes, (unsigned long long)ksf.all, (unsigned long long)ksf.marked,
        __atomic_load_n(&kuc_dirty, __ATOMIC_ACQUIRE), (unsigned long long)ksf.walk_us_max,
        (unsigned long long)ksf.wait_us_max, (unsigned long long)ksf.flush_us_max,
        (unsigned long long)(ksf.flushes ? ksf.flush_us_sum / ksf.flushes : 0));
}

#ifndef KGF_HOST
/* ---- console GPUSURF ---- */
static uint32_t ksf_gate_runs, ksf_gate_done;     /* the release thread's run, set once it let the job go */
struct KSFGateRelease {
    IOMemoryDescriptor *memory;         /* the command buffer's object's memory, retained for the thread */
    volatile uint32_t *gate;            /* the CP_WAIT_REG_MEM word in it */
    uint32_t run;
};

static void
KSFGate(volatile uint32_t *gate, uint32_t value)
{
    *gate = value;
    KGMClean((uintptr_t)gate, 4);
}
static void
KSFRelease(void *param, wait_result_t)
{
    auto *r = (KSFGateRelease *)param;
    IOSleep(20);
    KSFGate(r->gate, 1);
    __atomic_store_n(&ksf_gate_done, r->run, __ATOMIC_RELEASE);
    r->memory->release();
    IOFree(r, sizeof(*r));
    thread_terminate(current_thread());
}

/* `count` words at `offset` into the command buffer's object, submitted; the fence in *fence */
static IOReturn
KSFSubmit(IOUserClient *c, uint64_t ib, uint64_t ib_va, volatile uint32_t *ib_cpu, uint32_t offset,
    const uint32_t *words, uint32_t count, uint64_t *fence)
{
    for (uint32_t i = 0; i < count; ++i) {
        ib_cpu[offset / 4 + i] = words[i];
    }
    KGMClean((uintptr_t)(ib_cpu + offset / 4), count * 4);
    kga_submit submit = {};
    kga_fence done = {};
    submit.buffer_count = 1;
    submit.buffers[0].handle = ib;
    submit.buffers[0].iova = ib_va + offset;
    submit.buffers[0].bytes = count * 4;
    const IOReturn rt = KSVCall(c, KGA_SUBMIT, &submit, sizeof(submit), &done, sizeof(done));
    *fence = done.fence;
    return rt;
}

/* CP_WAIT_REG_MEM until the gate word is 1, then CP_MEM_WRITE of `value` at `va`: 11 words */
static uint32_t
KSFGatedWrite(uint32_t *words, uint64_t gate_va, uint64_t va, uint32_t value)
{
    words[0] = KCPType7(0x3c, 6);                       /* CP_WAIT_REG_MEM: memory, equal */
    words[1] = 3u | (1u << 4);
    words[2] = (uint32_t)gate_va;
    words[3] = (uint32_t)(gate_va >> 32);
    words[4] = 1;
    words[5] = 0xffffffffu;
    words[6] = 16;
    return 7 + KUCWrite(words + 7, (uint32_t)va, value);
}

extern "C" void kebab_gpu_surface_test(void);
extern "C" void
kebab_gpu_surface_test(void)
{
    uint32_t failed = 0, step = 0, before = 0, after = 0, stale = 0, dirty = ~0u, run = 0, kept = 0;
    uint32_t word[3] = {};
    int result[6] = {-1, -1, -1, -1, -1, -1};
    kebab_gpu_surface_note note[6] = {};
    IOReturn why = kIOReturnSuccess, rt = kIOReturnSuccess;
    uint64_t fence[3] = {}, faults = ~0ull;
    const uint32_t value[3] = {0xa69c0070u, 0xa69c0071u, 0xa69c0072u};
    const uint64_t wait = 1000ull * NSEC_PER_MSEC;     /* more than a tick's, so that only a hang fails it */
    const uint64_t bytes = ((uint64_t)1125 * 2436 * 4 + KUC_CPU_PAGE - 1) & ~(uint64_t)(KUC_CPU_PAGE - 1);
    const uint64_t other_bytes = 4 * KUC_CPU_PAGE;
    IOService *service = nullptr;
    IOUserClient *c = nullptr;
    IOMemoryDescriptor *mib = nullptr;
    IOBufferMemoryDescriptor *surface = nullptr, *other = nullptr;
    bool gate_started = false;
    volatile uint32_t *gate = nullptr;
#define KSF_CHECK(cond, ret) do { ++step; if (!failed && !(cond)) { failed = step; why = (ret); } } while (0)
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE)) {
        printf("KEBAB GPUSURF: end; result=%d; the core is not serving\n", ENODEV);
        return;
    }
    __atomic_add_fetch(&ksv_tests, 1, __ATOMIC_RELAXED);
    OSDictionary *match = IOService::serviceMatching("AGXAccelerator");
    if (match) {
        service = IOService::copyMatchingService(match);
        match->release();
    }
    before = KSVSpacesUsed();
    /* 1-2: a client; its device */
    rt = service ? service->newUserClient(kernel_task, kernel_task, KGA_OPEN_TYPE, nullptr, &c) : kIOReturnNotFound;
    KSF_CHECK(!rt && c, rt ? rt : kIOReturnNotAttached);
    if (rt) {
        c = nullptr;
    }
    kga_device_info info = {};
    rt = c ? KSVCall(c, KGA_GET_DEVICE_INFO, nullptr, 0, &info, sizeof(info)) : kIOReturnNotOpen;
    KSF_CHECK(!rt && info.va_size >= 0x4000000, rt ? rt : kIOReturnNoSpace);
    /* 3: two surfaces, made as KebabSurface.cpp makes them */
    surface = IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task, kIODirectionInOut | kIOMemoryKernelUserShared,
        bytes, page_size);
    other = IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task, kIODirectionInOut | kIOMemoryKernelUserShared,
        other_bytes, page_size);
    KSF_CHECK(surface && other, kIOReturnNoMemory);
    const uintptr_t kva = surface ? (uintptr_t)surface->getBytesNoCopy() : 0;
    const uintptr_t other_kva = other ? (uintptr_t)other->getBytesNoCopy() : 0;
    if (!failed) {
        bzero((void *)kva, bytes);
        bzero((void *)other_kva, other_bytes);
    }
    /* 4-7: a command buffer's object; the first surface imported and mapped writable */
    const uint64_t ib_va = info.va_start + 0x100000, surface_va = info.va_start + 0x1000000;
    const uint64_t off = (bytes / 2) & ~(uint64_t)63;
    kga_handle ib = {}, imported = {};
    volatile uint32_t *ib_cpu = nullptr;
    if (c && !failed) {
        kga_bo_alloc alloc = {};
        alloc.bytes = 16384;
        alloc.align_log2 = 12;
        rt = KSVCall(c, KGA_BO_ALLOC, &alloc, sizeof(alloc), &ib, sizeof(ib));
        KSF_CHECK(!rt && ib.handle, rt);
        kga_bo_map map = {};
        kga_bo_map_reply placed = {};
        map.handle = ib.handle;
        map.iova = ib_va;
        map.permissions = 1;
        map.shareability = 3;
        rt = failed ? kIOReturnError : KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
        KSF_CHECK(!rt && placed.iova == ib_va, rt);
        ib_cpu = failed ? nullptr : KSVMemory(c, ib.handle, 16384, &mib, &rt);
        KSF_CHECK(ib_cpu, rt);
        kga_bo_import import = {};
        import.address = kva;
        import.bytes = bytes;
        rt = failed ? kIOReturnError : KSVCall(c, KGA_BO_IMPORT, &import, sizeof(import), &imported, sizeof(imported));
        if (!rt) {
            map.handle = imported.handle;
            map.iova = surface_va;
            map.permissions = 3;
            rt = KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
        }
        KSF_CHECK(!rt && imported.handle && placed.iova == surface_va, rt);
    }
    volatile uint32_t *const cpu_word = (volatile uint32_t *)(kva + off);
    const uint64_t gate_va = ib_va + 0x2000;
    /* 8-9: the GPU's word, held back while the CPU reads its line (the submission cleaned and invalidated the
     * import's pages first), released here, its fence waited for here with no flush: the CPU's line still
     * holds the old value (stale, printed) until the call, which waits for nothing and flushes */
    if (c && !failed) {
        gate = ib_cpu + 0x2000 / 4;
        KSFGate(gate, 0);
        uint32_t words[11];
        const uint32_t count = KSFGatedWrite(words, gate_va, surface_va + off, value[0]);
        rt = KSFSubmit(c, ib.handle, ib_va, ib_cpu, 0, words, count, &fence[0]);
        stale = *cpu_word;
        KSFGate(gate, 1);
        KSF_CHECK(!rt && fence[0] && KUCWaitSeq((uint32_t)fence[0], 1000ull * NSEC_PER_MSEC) == 0, rt ? rt :
            kIOReturnTimeout);
        stale = *cpu_word;
        result[0] = kebab_gpu_surface_ready(surface, kva, bytes, wait, &note[0]);
        word[0] = *cpu_word;
        KSF_CHECK(!result[0] && note[0].flushed && !note[0].waited && note[0].marked == 1 && word[0] == value[0],
            kIOReturnIOError);
    }
    /* 10: a job held by CP_WAIT_REG_MEM until a thread releases it 20 ms on: the call waits for it. The thread
     * holds its own reference to the command buffer's memory, so a late one writes nothing freed */
    if (c && !failed) {
        KSFGate(gate, 0);
        run = __atomic_add_fetch(&ksf_gate_runs, 1, __ATOMIC_RELAXED);
        uint32_t words[11];
        const uint32_t count = KSFGatedWrite(words, gate_va, surface_va + off, value[1]);
        rt = KSFSubmit(c, ib.handle, ib_va, ib_cpu, 0x100, words, count, &fence[1]);
        thread_t thread = THREAD_NULL;
        auto *release = rt ? nullptr : (KSFGateRelease *)IOMalloc(sizeof(KSFGateRelease));
        if (release) {
            mib->retain();
            release->memory = mib;
            release->gate = gate;
            release->run = run;
            gate_started = kernel_thread_start(KSFRelease, release, &thread) == KERN_SUCCESS;
            if (!gate_started) {
                mib->release();
                IOFree(release, sizeof(*release));
            }
        }
        if (!rt && !gate_started) {
            KSFGate(gate, 1);           /* no thread: the job let go at once, so it cannot hang */
        }
        if (gate_started) {
            thread_deallocate(thread);
            result[1] = kebab_gpu_surface_ready(surface, kva, bytes, wait, &note[1]);
            word[1] = *cpu_word;
        }
        KSF_CHECK(gate_started && !result[1] && note[1].waited && note[1].wait_us >= 10000 && note[1].flushed &&
            word[1] == value[1], rt ? rt : gate_started ? kIOReturnIOError : kIOReturnNoResources);
    }
    /* 11-12: the first surface written again, not waited for: the other surface's call does nothing; the first's
     * waits if it must and flushes */
    if (c && !failed) {
        uint32_t words[4];
        const uint32_t count = KUCWrite(words, (uint32_t)(surface_va + off), value[2]);
        rt = KSFSubmit(c, ib.handle, ib_va, ib_cpu, 0x200, words, count, &fence[2]);
        result[2] = rt ? -1 : kebab_gpu_surface_ready(other, other_kva, other_bytes, wait, &note[2]);
        KSF_CHECK(!result[2] && note[2].looked && note[2].apart && !note[2].waited && !note[2].flushed,
            rt ? rt : kIOReturnIOError);
        result[3] = kebab_gpu_surface_ready(surface, kva, bytes, wait, &note[3]);
        word[2] = *cpu_word;
        KSF_CHECK(!result[3] && note[3].flushed && word[2] == value[2], kIOReturnIOError);
    }
    /* 13: nothing left to do for the surface (no import of it dirty; another process's may be) */
    if (c && !failed) {
        result[4] = kebab_gpu_surface_ready(surface, kva, bytes, wait, &note[4]);
        dirty = __atomic_load_n(&kuc_dirty, __ATOMIC_ACQUIRE);
        KSF_CHECK(!result[4] && (!note[4].looked || (!note[4].fence && !note[4].flushed)), kIOReturnIOError);
        kga_status status = {};
        rt = KSVCall(c, KGA_GET_STATUS, nullptr, 0, &status, sizeof(status));
        faults = status.faults;
    }
    /* 14: no fault; 15: closed, the space back and nothing to do for the surface */
    KSF_CHECK(c && !rt && !faults, rt ? rt : kIOReturnIOError);
    for (uint32_t i = 0; gate_started && i < 1000 && __atomic_load_n(&ksf_gate_done, __ATOMIC_ACQUIRE) != run; ++i) {
        IOSleep(1);
    }
    if (mib) {
        mib->release();
    }
    if (c) {
        c->clientClose();
        c->release();
    }
    after = KSVSpacesUsed();
    result[5] = surface ? kebab_gpu_surface_ready(surface, kva, bytes, wait, &note[5]) : -1;
    KSF_CHECK(after == before && !result[5] && !note[5].fence, kIOReturnStillOpen);
    /* The surface kept for the boot while the core may still pin or map its pages (its import released before
     * its fence, kept, or the GPU lost), as GPUCLIENT and GPURESET keep theirs */
    if (surface) {
        uint64_t length = 0;
        const uint64_t page = KSFSegment(surface, 0, &length) >> 14;
        IOLockLock(kuc_lock);
        kept = kuc_lost ? 1 : 0;
        for (KUCBo *b = kuc_grave; b && !kept; b = b->next) {
            kept = b->imported && b->pages && (b->pa[0] >> 14) == page ? 1 : 0;
        }
        for (KUCBo *b = kuc_kept; b && !kept; b = b->next) {
            kept = b->imported && b->pages && (b->pa[0] >> 14) == page ? 1 : 0;
        }
        IOLockUnlock(kuc_lock);
        if (kept) {
            surface = nullptr;
        }
    }
    OSSafeReleaseNULL(surface);
    OSSafeReleaseNULL(other);
    if (service) {
        service->release();
    }
#undef KSF_CHECK
    printf("KEBAB GPUSURF: end; result=%d; failed_step=%u why=%#x bytes=%llu stale=%#x words=%#x,%#x,%#x "
        "results=%d,%d,%d,%d,%d,%d fences=%llu,%llu,%llu waited_us=%llu walk_us=%llu,%llu flush_us=%llu,%llu,%llu "
        "marked=%u,%u,%u faults=%llu spaces=%u,%u dirty=%u kept=%u\n", failed ? EIO : 0, failed, (unsigned)why,
        (unsigned long long)bytes, stale, word[0], word[1], word[2], result[0], result[1], result[2], result[3],
        result[4], result[5], (unsigned long long)fence[0], (unsigned long long)fence[1], (unsigned long long)fence[2],
        (unsigned long long)note[1].wait_us, (unsigned long long)note[0].walk_us, (unsigned long long)note[2].walk_us,
        (unsigned long long)note[0].flush_us, (unsigned long long)note[1].flush_us,
        (unsigned long long)note[3].flush_us, note[0].marked, note[1].marked, note[3].marked,
        (unsigned long long)faults, before, after, dirty, kept);
}
#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_SURFACE_H */
''',
}

EDITS = {
    'bsd/dev/kebab_usb.c': [
        (r'''extern void kebab_gpu_accel_report(void);   /* kebab 0068 */
#define UD_GPU_USER 125u           /* kebab 0069 */
extern void kebab_gpu_user_test(void);   /* kebab 0069 */
extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */
extern void kebab_framebuffer_records(void);   /* kebab 0025 */
extern void kebab_battery_empty_test(void);   /* kebab 0027 */
''',
         r'''extern void kebab_gpu_accel_report(void);   /* kebab 0068 */
#define UD_GPU_USER 125u           /* kebab 0069 */
extern void kebab_gpu_user_test(void);   /* kebab 0069 */
#define UD_GPU_SURF 126u           /* kebab 0070 */
extern void kebab_gpu_surface_test(void);        /* kebab 0070 */
extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */
extern void kebab_framebuffer_records(void);   /* kebab 0025 */
extern void kebab_battery_empty_test(void);   /* kebab 0027 */
'''),
        (r'''		if (ud_command_seen(buf, received, "GPUUSER\n", sizeof("GPUUSER\n") - 1)) {
			return UD_GPU_USER;           /* kebab 0069 */
		}
		if (ud_command_seen(buf, received, "FBCHECK\n", sizeof("FBCHECK\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
''',
         r'''		if (ud_command_seen(buf, received, "GPUUSER\n", sizeof("GPUUSER\n") - 1)) {
			return UD_GPU_USER;           /* kebab 0069 */
		}
		if (ud_command_seen(buf, received, "GPUSURF\n", sizeof("GPUSURF\n") - 1)) {
			return UD_GPU_SURF;           /* kebab 0070 */
		}
		if (ud_command_seen(buf, received, "FBCHECK\n", sizeof("FBCHECK\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
'''),
        (r'''	case UD_GPU_CYCLE:                                       /* kebab 0063 */
	case UD_GPU_RESET:                                       /* kebab 0064 */
	case UD_GPU_USER:                                        /* kebab 0069: the serving core's test */
		return TRUE;
	default:
		return FALSE;
''',
         r'''	case UD_GPU_CYCLE:                                       /* kebab 0063 */
	case UD_GPU_RESET:                                       /* kebab 0064 */
	case UD_GPU_USER:                                        /* kebab 0069: the serving core's test */
	case UD_GPU_SURF:                                        /* kebab 0070: the swap's wait */
		return TRUE;
	default:
		return FALSE;
'''),
        (r'''	case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE: case UD_GPU_FAULT:
	case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_GPU_BOOT: case UD_GPU_RECOVER: case UD_GPU_GXOFF: case UD_GPU_CYCLE:
	case UD_GPU_RESET: case UD_GPU_USER:                     /* kebab 0069 */
		return TRUE;
	default:
		return FALSE;
''',
         r'''	case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE: case UD_GPU_FAULT:
	case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_GPU_BOOT: case UD_GPU_RECOVER: case UD_GPU_GXOFF: case UD_GPU_CYCLE:
	case UD_GPU_RESET: case UD_GPU_USER:                     /* kebab 0069 */
	case UD_GPU_SURF:                                        /* kebab 0070 */
		return TRUE;
	default:
		return FALSE;
'''),
        (r'''		kebab_a650_gpu_reset_hold_prepare();
	} else if (command == UD_GPU_USER) {         /* kebab 0069 */
		kebab_gpu_user_test();
	} else if (command == UD_ZAP_EXIT) {
		int result=kebab_secure_exit_prepare();
		printf("KEBAB ZAPEXIT: end; worker=%d; separate hardware completion receipt\n",result);
''',
         r'''		kebab_a650_gpu_reset_hold_prepare();
	} else if (command == UD_GPU_USER) {         /* kebab 0069 */
		kebab_gpu_user_test();
	} else if (command == UD_GPU_SURF) {         /* kebab 0070 */
		kebab_gpu_surface_test();
	} else if (command == UD_ZAP_EXIT) {
		int result=kebab_secure_exit_prepare();
		printf("KEBAB ZAPEXIT: end; worker=%d; separate hardware completion receipt\n",result);
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        (r''' * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside
 * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.
 * kebab 0069: or for the rest of the boot after GPUSERVE (KebabNativeA650Serve.h), the lock held.
 *
 * kebab 0064 (stage 2 step 8): with recovery on (kuc_recover, GPURESET only), the call that takes the
 * verdict in recovers (KebabNativeA650Reset.h: the GPU power-cycled, the engine restarted) instead,
''',
         r''' * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside
 * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.
 * kebab 0069: or for the rest of the boot after GPUSERVE (KebabNativeA650Serve.h), the lock held.
 *
 * kebab 0070 (stage 3 step 4c): an import mapped writable carries the fence of its space's last
 * submission (written) and the fence up to which the CPU's view of it is known to show what the GPU
 * wrote (seen: set when a flush began after `written` had retired). kuc_dirty counts the imports
 * with written != seen, so a framebuffer swap (KebabNativeA650Surface.h) knows without the lock
 * whether the GPU may have written a surface the CPU is about to copy.
 *
 * kebab 0064 (stage 2 step 8): with recovery on (kuc_recover, GPURESET only), the call that takes the
 * verdict in recovers (KebabNativeA650Reset.h: the GPU power-cycled, the engine restarted) instead,
'''),
        (r'''    KUCBo *next;
    uint64_t charged;                   /* kebab 0065: the bytes it pins, counted against its space */
    KUCBo *inext;                       /* kebab 0065: its space's imports */
};
struct KUCSpace {
    uint32_t used, slot, asid, closing, chunks, pages_used, bos, lost;  /* kebab 0064: lost, its context */
''',
         r'''    KUCBo *next;
    uint64_t charged;                   /* kebab 0065: the bytes it pins, counted against its space */
    KUCBo *inext;                       /* kebab 0065: its space's imports */
    uint64_t written, seen;             /* kebab 0070: the last submission with it mapped writable; the CPU's
                                         * view known to show what the GPU wrote up to this fence */
};
struct KUCSpace {
    uint32_t used, slot, asid, closing, chunks, pages_used, bos, lost;  /* kebab 0064: lost, its context */
'''),
        (r'''/* kebab 0065: pinned bytes and their limits (KUCLimits()); a switch that failed part-way; the counts */
static uint64_t kuc_pinned, kuc_pin_space_limit, kuc_pin_all_limit;
static uint32_t kuc_unsure, kuc_core_verdicts, kuc_import_flushes, kuc_pin_refused;

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
''',
         r'''/* kebab 0065: pinned bytes and their limits (KUCLimits()); a switch that failed part-way; the counts */
static uint64_t kuc_pinned, kuc_pin_space_limit, kuc_pin_all_limit;
static uint32_t kuc_unsure, kuc_core_verdicts, kuc_import_flushes, kuc_pin_refused;
static uint32_t kuc_dirty;              /* kebab 0070: imports with written != seen; changed under kuc_lock */

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
'''),
        (r'''KUCRetired(uint64_t fence, uint32_t retired)
{
    return (int32_t)(retired - (uint32_t)fence) >= 0;
}

/* Under kuc_lock: the GPU lost, blamed on the client whose table was installed */
''',
         r'''KUCRetired(uint64_t fence, uint32_t retired)
{
    return (int32_t)(retired - (uint32_t)fence) >= 0;
}

/* kebab 0070: under kuc_lock. A submission of its space with it mapped writable */
static void
KUCWritten(KUCBo *b, uint64_t fence)
{
    if (b->written == b->seen) {
        __atomic_add_fetch(&kuc_dirty, 1, __ATOMIC_RELEASE);
    }
    b->written = fence;
}
/* kebab 0070: under kuc_lock. Its pages were cleaned and invalidated by a flush that began once
 * `retired` had been read: what the GPU wrote up to there is in the CPU's view. A fence 2^31 or more
 * before the next has retired, whatever the 32-bit comparison says (the ring runs in order) */
static void
KUCSeen(KUCBo *b, uint32_t retired)
{
    if (b->written != b->seen && (kuc_next_fence - b->written >= (1ull << 31) || KUCRetired(b->written, retired))) {
        b->seen = b->written;
        __atomic_sub_fetch(&kuc_dirty, 1, __ATOMIC_RELEASE);
    }
}

/* Under kuc_lock: the GPU lost, blamed on the client whose table was installed */
'''),
        (r'''    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
    if (b->space) {
        b->space->pinned -= b->charged;
    }
''',
         r'''    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
    if (b->written != b->seen) {
        __atomic_sub_fetch(&kuc_dirty, 1, __ATOMIC_RELEASE);   /* kebab 0070: freed once its fence retired */
    }
    if (b->space) {
        b->space->pinned -= b->charged;
    }
'''),
        (r'''    KUCLimits();
    kuc_unsure = kuc_core_verdicts = kuc_import_flushes = kuc_pin_refused = 0;
    kgf_cp_moves = kgf_late_deliveries = 0;
}

/* ---- the core's calls (KGDCore) ---- */
''',
         r'''    KUCLimits();
    kuc_unsure = kuc_core_verdicts = kuc_import_flushes = kuc_pin_refused = 0;
    kgf_cp_moves = kgf_late_deliveries = 0;
    __atomic_store_n(&kuc_dirty, 0, __ATOMIC_RELEASE);  /* kebab 0070: no imports yet */
}

/* ---- the core's calls (KGDCore) ---- */
'''),
        (r'''        b->iova = iova;
        b->mapped = 1;
        b->writable = writable;
        KUCD()->pages_mapped += b->pages;
    } else {
        ++KUCD()->core_refused;
''',
         r'''        b->iova = iova;
        b->mapped = 1;
        b->writable = writable;
        if (b->imported && writable && s->last_fence &&
            !KUCRetired(s->last_fence, __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE))) {
            KUCWritten(b, s->last_fence);   /* kebab 0070: its space's job still to run may write through it */
        }
        KUCD()->pages_mapped += b->pages;
    } else {
        ++KUCD()->core_refused;
'''),
        (r'''            *fence = kuc_next_fence++;
            s->last_fence = *fence;
            ++d->submissions;
            break;
        }
        if (KUCFail(error)) {
''',
         r'''            *fence = kuc_next_fence++;
            s->last_fence = *fence;
            ++d->submissions;
            for (KUCBo *b = s->imports; b; b = b->inext) {
                if (b->mapped && b->writable) {
                    KUCWritten(b, *fence);      /* kebab 0070: a swap of its pages waits for it */
                }
            }
            break;
        }
        if (KUCFail(error)) {
'''),
        (r'''KUCWaitFlush(KUCSpace *s)
{
    IOLockLock(kuc_lock);
    for (KUCBo *b = s->used && !s->closing ? s->imports : nullptr; b; b = b->inext) {
        if (b->mapped && b->writable) {
            KUCMemFlush(b);
        }
    }
    IOLockUnlock(kuc_lock);
''',
         r'''KUCWaitFlush(KUCSpace *s)
{
    IOLockLock(kuc_lock);
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);   /* kebab 0070: before the flushes */
    for (KUCBo *b = s->used && !s->closing ? s->imports : nullptr; b; b = b->inext) {
        if (b->mapped && b->writable) {
            KUCMemFlush(b);
            KUCSeen(b, retired);        /* kebab 0070 */
        }
    }
    IOLockUnlock(kuc_lock);
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        (r'''#include "KebabNativeA650Cycle.h"        /* kebab 0063 */
#include "KebabNativeA650Reset.h"        /* kebab 0064 */
#include "KebabNativeA650Serve.h"        /* kebab 0069 */

/* kebab 0066: the report of a GPU register access that never ends (KebabNativeA650Where.h), from the
 * console thread every millisecond. Memory only, and four GCC registers the driver already reads
''',
         r'''#include "KebabNativeA650Cycle.h"        /* kebab 0063 */
#include "KebabNativeA650Reset.h"        /* kebab 0064 */
#include "KebabNativeA650Serve.h"        /* kebab 0069 */
#include "KebabNativeA650Surface.h"      /* kebab 0070 */

/* kebab 0066: the report of a GPU register access that never ends (KebabNativeA650Where.h), from the
 * console thread every millisecond. Memory only, and four GCC registers the driver already reads
'''),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        (r'''#include <kern/kebab_capture.h>

static void kebab_publish_canvas(IOService *provider, uint32_t width, uint32_t height);
extern "C" int kebab_display_start(IOService *provider);

extern "C" int kebab_boot_logo_matches_framebuffer(uintptr_t, uint32_t, uint32_t, uint32_t);
''',
         r'''#include <kern/kebab_capture.h>

static void kebab_publish_canvas(IOService *provider, uint32_t width, uint32_t height);

/* kebab 0070 (stage 3 step 4c): before a surface is copied, what the GPU wrote to it is waited for and put in
 * the CPU's view (KebabNativeA650Surface.h): KEBAB_FB_GPU_WAIT_MS for all the surfaces a vsync tick (or the
 * power-off drain) copies, each given what is left (fGpuDeadline). It returns at once while no process draws
 * on the GPU; whatever it returns, the copy goes ahead. */
struct kebab_gpu_surface_note;
extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    struct kebab_gpu_surface_note *note);
#define KEBAB_FB_GPU_WAIT_MS            100
extern "C" int kebab_display_start(IOService *provider);

extern "C" int kebab_boot_logo_matches_framebuffer(uintptr_t, uint32_t, uint32_t, uint32_t);
'''),
        (r'''	uint32_t      fLastID, fPrevLayer0;     /* its id; layer 0's surface before it */
	bool          fHaveLast, fRepaintWanted;
	uint64_t      fLastPresentTime, fLastSwapTime;
	uint64_t      fWaitOK, fWaitAlready, fWaitTimeout, fWaitNotFound;
	uint32_t      fWaitNotFoundID, fWaitNotFoundQueued;
	uint64_t      fWaitArgs[3];
''',
         r'''	uint32_t      fLastID, fPrevLayer0;     /* its id; layer 0's surface before it */
	bool          fHaveLast, fRepaintWanted;
	uint64_t      fLastPresentTime, fLastSwapTime;
	uint64_t      fGpuDeadline;             /* kebab 0070: the GPU waits' end for this tick's copies */
	uint64_t      fWaitOK, fWaitAlready, fWaitTimeout, fWaitNotFound;
	uint32_t      fWaitNotFoundID, fWaitNotFoundQueued;
	uint64_t      fWaitArgs[3];
'''),
        (r'''	AppleCLCD *fb = (AppleCLCD *)owner;
    uint32_t irq[16];kebab_display_irq_snapshot(irq);
    uint64_t now=mach_absolute_time(),max_age;nanoseconds_to_absolutetime(100000000,&max_age);
    uint64_t events=(uint64_t)irq[4]|((uint64_t)irq[5]<<32),last_irq=(uint64_t)irq[6]|((uint64_t)irq[7]<<32);
    KebabVblankDecision decision=KebabVblankStep(&fb->fVblankClock,irq[0],events,last_irq,now,max_age);
    __atomic_store_n(&kebab_fb_clock_mode,fb->fVblankClock.mode,__ATOMIC_RELEASE);
''',
         r'''	AppleCLCD *fb = (AppleCLCD *)owner;
    uint32_t irq[16];kebab_display_irq_snapshot(irq);
    uint64_t now=mach_absolute_time(),max_age;nanoseconds_to_absolutetime(100000000,&max_age);
    uint64_t gpu_budget;nanoseconds_to_absolutetime(KEBAB_FB_GPU_WAIT_MS*NSEC_PER_MSEC,&gpu_budget);
    fb->fGpuDeadline=now+gpu_budget;    /* kebab 0070 */
    uint64_t events=(uint64_t)irq[4]|((uint64_t)irq[5]<<32),last_irq=(uint64_t)irq[6]|((uint64_t)irq[7]<<32);
    KebabVblankDecision decision=KebabVblankStep(&fb->fVblankClock,irq[0],events,last_irq,now,max_age);
    __atomic_store_n(&kebab_fb_clock_mode,fb->fVblankClock.mode,__ATOMIC_RELEASE);
'''),
        (r'''    }
    IOLockUnlock(fb->fLock);
    if (drain) {
        fb->present(pending, id);
        if (panic_active()) return kIOReturnNotReady;
        IOLockLock(fb->fLock);
''',
         r'''    }
    IOLockUnlock(fb->fLock);
    if (drain) {
        uint64_t gpu_budget;
        nanoseconds_to_absolutetime(KEBAB_FB_GPU_WAIT_MS * NSEC_PER_MSEC, &gpu_budget);
        fb->fGpuDeadline = mach_absolute_time() + gpu_budget;  /* kebab 0070 */
        fb->present(pending, id);
        if (panic_active()) return kIOReturnNotReady;
        IOLockLock(fb->fLock);
'''),
        (r'''            if (bottom > cb) bottom = cb;
            if (right < left) right = left;
            if (bottom < top) bottom = top;
            /* kebab 0008: the horizontal mapping once per layer, then one
             * 32-bit load and one 32-bit volatile store per BGRA pixel. */
            bool table = right <= KEBAB_FB_XOFF_MAX;
''',
         r'''            if (bottom > cb) bottom = cb;
            if (right < left) right = left;
            if (bottom < top) bottom = top;
            if (right > left && bottom > top && OSDynamicCast(IOBufferMemoryDescriptor, s->memory) != NULL) {
                const uint64_t at = mach_absolute_time();       /* kebab 0070: within what is left of the tick's */
                uint64_t budget = 0;
                if (fGpuDeadline > at) absolutetime_to_nanoseconds(fGpuDeadline - at, &budget);
                (void)kebab_gpu_surface_ready(s->memory, src, s->memory->getLength(), budget, NULL);
            }
            /* kebab 0008: the horizontal mapping once per layer, then one
             * 32-bit load and one 32-bit volatile store per BGRA pixel. */
            bool table = right <= KEBAB_FB_XOFF_MAX;
'''),
    ],
    'iokit/Kernel/arm/KebabNoAccelerator.cpp': [
        (r'''extern "C" IOReturn kebab_gpu_user_client_new(IOService *provider, task_t task, void *security, UInt32 type,
    IOUserClient **handler);
extern "C" void kebab_gpu_serve_report(void);

IOReturn
AGXAccelerator::newUserClient(task_t task, void *security, UInt32 type, OSDictionary *, IOUserClient **handler)
''',
         r'''extern "C" IOReturn kebab_gpu_user_client_new(IOService *provider, task_t task, void *security, UInt32 type,
    IOUserClient **handler);
extern "C" void kebab_gpu_serve_report(void);
extern "C" void kebab_gpu_surface_report(void);   /* kebab 0070: the swaps' waits */

IOReturn
AGXAccelerator::newUserClient(task_t task, void *security, UInt32 type, OSDictionary *, IOUserClient **handler)
'''),
        (r'''        }
    }
    kebab_gpu_serve_report();           /* kebab 0069 */
    printf("KEBAB ACCEL: end\n");
    IOFree(o, sizeof(*o));
}
''',
         r'''        }
    }
    kebab_gpu_serve_report();           /* kebab 0069 */
    kebab_gpu_surface_report();         /* kebab 0070 */
    printf("KEBAB ACCEL: end\n");
    IOFree(o, sizeof(*o));
}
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
        if 'kebab 0070' in text or 'KebabNativeA650Surface.h' in text:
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
