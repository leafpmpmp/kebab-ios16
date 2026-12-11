#!/usr/bin/env python3
"""Console GPUSPEED, the GPU's speed measured; why imports fail, counted (kebab 0078, stage 3 step 5b; on top of
0077).

Run 112 drew about 10 frames a second, below the CPU's rendering: a 2.68 Mpx pass of 2 draws took 18.6 ms of GPU
time (about 140 Mpx/s). The GMU is given one GPU level, 305 MHz, and nothing has measured what the GPU runs at or
how fast it reaches memory through the SMMU (4 KiB pages, no prefetch set).

GPUSPEED (a GPU command, run on the console's GPU thread like GPUSURF) opens a client through AGXDeviceUserClient
with the kernel as the task and, writing no GPU register:
  - reads RBBM_PERFCTR_CP_0 (the CP's init list sets it to count every CP cycle) against CP_ALWAYS_ON_COUNTER
    (19.2 MHz) by CP_REG_TO_MEM at the start and end of each pass: the GPU's clock;
  - times passes of 64 CP_MEMCPY copies of 16 KiB: three hot (one 16 KiB pair, its pages in the SMMU's TLB),
    four cold (a new 1 MiB pair each, 512 GPU pages never touched), one hot; each its own submission. The cold
    passes run only after hot ones under 50 ms, far inside the watchdog's 500 ms;
  - times empty submissions from the call to the fence: 16 back to back, 8 after 100 ms idle.
It prints
KEBAB GPUSPEED: trips; back_us=min,median,max idle_us=min,median,max landed=
KEBAB GPUSPEED: clock; cntl= sel= cycles= ticks= khz=(a pass each)
KEBAB GPUSPEED: copy; bytes= pass_us=(a pass each) mbs=(a pass each)
KEBAB GPUSPEED: walls; wall_us=(a pass each) skipped=
KEBAB GPUSPEED: end; result= failed_step= why= passes= faults= spaces=

Run 112's black cover sheet: by 225 s, 478 BoImport refusals of kIOReturnError (EFAULT from KUCMemImport). The
import now counts why: no descriptor; prepare(kIODirectionInOut) failing, with its last IOReturn, and of those
the ones whose pages prepare for the device's reads alone (read-only memory: that prepare is completed at once,
and the import fails as before); a page out of the GPU's reach; and failures before the pages, with their last
errno. ACCEL? prints them after GPUSERVE's maps line:
KEBAB GPUSERVE: imports; early= early_errno= nodesc= unprepared= prepare_rc= readonly= badpa=

usage: patch-kebab-gpu-speed.py XNU_TREE
"""
import sys
from pathlib import Path

SPEED = 'iokit/Kernel/arm/KebabNativeA650Speed.h'
CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'
ATTACH = 'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp'
USB = 'bsd/dev/kebab_usb.c'

NEW_FILES = {SPEED: r'''/*
 * kebab 0078 (stage 3 step 5b): console GPUSPEED (129; a GPU command), the GPU's speed measured.
 *
 * Run 112 drew about 10 frames a second: a 2.68 Mpx pass of 2 draws took 18.6 ms of GPU time (about
 * 140 Mpx/s), with the GMU given one GPU level, 305 MHz. Through AGXDeviceUserClient with the kernel as the
 * task, as GPUSURF, and writing no GPU register, this measures
 *  - the GPU's clock: RBBM_PERFCTR_CP_0, which the CP's init list sets to count every CP cycle
 *    (RBBM_PERFCTR_CNTL 1, CP_PERFCTR_CP_SEL_0 0 = PERF_CP_ALWAYS_COUNT; both read back), against
 *    CP_ALWAYS_ON_COUNTER's 19.2 MHz, both read by CP_REG_TO_MEM at a pass's start and end, as Turnip reads
 *    them. A command buffer may read all four registers: CP_PROTECT keeps 0x400 and 0x980 from writes only,
 *    and 0x500 and 0x8d0 not at all;
 *  - CP_MEMCPY's speed: a pass is KSP_COPIES copies of 16 KiB (1 MiB copied), then CP_WAIT_MEM_WRITES. Hot:
 *    every copy from the same 16 KiB to the same 16 KiB (past the cold passes' 4 MiB), so its 8 GPU pages stay
 *    in the SMMU's TLB. Cold: each copy from the next 16 KiB to the next, a 1 MiB pair of its own each pass:
 *    512 GPU pages the GPU has not touched. Three hot passes, four cold, one hot; each its own submission, waited for. A hot pass longer
 *    than KSP_HOT_LIMIT_MS (by the GPU's clock or the CPU's) skips the cold ones, which so stay far inside the
 *    watchdog's 500 ms;
 *  - the round trip of an empty submission (one CP_MEM_WRITE), from the call to its fence: KSP_BACK back to
 *    back, then KSP_IDLE each after KSP_IDLE_MS with nothing of this client's.
 * The words of a pass (KSPPass) and their reading (KSPRead) are host-tested on the GPU model (t78).
 */
#ifndef KEBAB_NATIVE_A650_SPEED_H
#define KEBAB_NATIVE_A650_SPEED_H

enum : uint32_t {
    KSP_COPY_BYTES = 16384,
    KSP_COPIES = 64,
    KSP_PASS_BYTES = KSP_COPY_BYTES * KSP_COPIES,       /* 1 MiB copied a pass */
    KSP_HOT = 3, KSP_COLD = 4, KSP_PASSES = KSP_HOT + KSP_COLD + 1,
    KSP_BACK = 16, KSP_IDLE = 8, KSP_IDLE_MS = 100,
    KSP_HOT_LIMIT_MS = 50,
    KSP_PASS_WORDS = 6 * 4 + KSP_COPIES * 6 + 1,       /* 6 register reads, the copies, the wait */
    KSP_SLOT_BYTES = 64,                /* a pass's results: the 4 counter reads, then the two registers */
    KSP_REG_CYCLES = 0x400,             /* RBBM_PERFCTR_CP_0, 64 bits */
    KSP_REG_PERF_CNTL = 0x500,          /* RBBM_PERFCTR_CNTL */
    KSP_REG_CP_SEL0 = 0x8d0,            /* CP_PERFCTR_CP_SEL_0 */
    KSP_REG_ALWAYS_ON = 0x980,          /* CP_ALWAYS_ON_COUNTER, 64 bits, 19.2 MHz */
    KSP_AON_KHZ = 19200,
};

/* CP_REG_TO_MEM: `count` registers from `reg` to va; two as one 64-bit read (Turnip's CNT 2 and 64B) */
static uint32_t
KSPRegToMem(uint32_t *w, uint32_t reg, uint32_t count, uint64_t va)
{
    w[0] = KCPType7(0x3e, 3);
    w[1] = reg | (count << 18) | (count == 2 ? 1u << 30 : 0);
    w[2] = (uint32_t)va;
    w[3] = (uint32_t)(va >> 32);
    return 4;
}
/* CP_MEMCPY: `dwords` from src to dst */
static uint32_t
KSPMemcpy(uint32_t *w, uint32_t dwords, uint64_t src, uint64_t dst)
{
    w[0] = KCPType7(0x75, 5);
    w[1] = dwords;
    w[2] = (uint32_t)src;
    w[3] = (uint32_t)(src >> 32);
    w[4] = (uint32_t)dst;
    w[5] = (uint32_t)(dst >> 32);
    return 6;
}
/* A pass's KSP_PASS_WORDS words: the two registers and the counters, KSP_COPIES copies of KSP_COPY_BYTES from
 * src to dst, both on by `stride` a copy, CP_WAIT_MEM_WRITES, the counters again; into the KSP_SLOT_BYTES at
 * `slot`: cycles and ticks at the start (bytes 0 and 8) and the end (16 and 24), the registers at 32 and 36 */
static uint32_t
KSPPass(uint32_t *w, uint64_t src, uint64_t dst, uint32_t stride, uint64_t slot)
{
    uint32_t n = 0;
    n += KSPRegToMem(w + n, KSP_REG_PERF_CNTL, 1, slot + 32);
    n += KSPRegToMem(w + n, KSP_REG_CP_SEL0, 1, slot + 36);
    n += KSPRegToMem(w + n, KSP_REG_CYCLES, 2, slot);
    n += KSPRegToMem(w + n, KSP_REG_ALWAYS_ON, 2, slot + 8);
    for (uint32_t i = 0; i < KSP_COPIES; ++i) {
        n += KSPMemcpy(w + n, KSP_COPY_BYTES / 4, src + (uint64_t)i * stride, dst + (uint64_t)i * stride);
    }
    w[n++] = KCPType7(0x12, 0);         /* CP_WAIT_MEM_WRITES: the copies' writes done */
    n += KSPRegToMem(w + n, KSP_REG_CYCLES, 2, slot + 16);
    n += KSPRegToMem(w + n, KSP_REG_ALWAYS_ON, 2, slot + 24);
    return n;
}
struct KSPPassResult {
    uint64_t cycles, ticks;             /* the pass's CP cycles and always-on ticks */
    uint32_t perf_cntl, cp_sel0;
};
static void
KSPRead(const volatile uint32_t *slot, KSPPassResult *r)
{
    uint64_t q[4];
    for (uint32_t i = 0; i < 4; ++i) {
        q[i] = (uint64_t)slot[2 * i] | (uint64_t)slot[2 * i + 1] << 32;
    }
    r->cycles = q[2] - q[0];
    r->ticks = q[3] - q[1];
    r->perf_cntl = slot[8];
    r->cp_sel0 = slot[9];
}
/* The CP's clock in kHz; a span of ticks in microseconds; MB/s (10^6 bytes) copied */
static uint64_t KSPKhz(const KSPPassResult *r) { return r->ticks ? r->cycles * KSP_AON_KHZ / r->ticks : 0; }
static uint64_t KSPUs(uint64_t ticks) { return ticks * 1000 / KSP_AON_KHZ; }
static uint64_t KSPMBs(uint64_t bytes, uint64_t ticks) { return ticks ? bytes * KSP_AON_KHZ / (1000 * ticks) : 0; }

#ifndef KGF_HOST
static uint32_t ksp_words[KSP_PASS_WORDS];      /* the console runs one GPU command at a time */

static void
KSPSort(uint64_t *v, uint32_t n)
{
    for (uint32_t i = 1; i < n; ++i) {
        const uint64_t x = v[i];
        uint32_t j = i;
        for (; j && v[j - 1] > x; --j) {
            v[j] = v[j - 1];
        }
        v[j] = x;
    }
}
/* One submission of `count` words at `offset` into the command buffers' object, waited for; its time from the
 * call to the fence in *us */
static IOReturn
KSPRun(IOUserClient *c, uint64_t ib, uint64_t ib_va, volatile uint32_t *ib_cpu, uint32_t offset,
    const uint32_t *words, uint32_t count, uint64_t *us)
{
    uint64_t fence = 0;
    const uint64_t start = mach_absolute_time();
    IOReturn rt = KSFSubmit(c, ib, ib_va, ib_cpu, offset, words, count, &fence);
    if (!rt && (!fence || KUCWaitSeq((uint32_t)fence, 1000ull * NSEC_PER_MSEC))) {
        rt = kIOReturnTimeout;
    }
    *us = KGFNs(start, mach_absolute_time()) / 1000;
    return rt;
}

extern "C" void kebab_gpu_speed_test(void);
extern "C" void
kebab_gpu_speed_test(void)
{
    uint32_t failed = 0, step = 0, before = 0, after = 0, passes = 0, skipped = 0, landed = 0;
    IOReturn why = kIOReturnSuccess, rt = kIOReturnSuccess;
    uint64_t faults = ~0ull, back_us[KSP_BACK] = {}, idle_us[KSP_IDLE] = {}, wall_us[KSP_PASSES] = {};
    KSPPassResult pass[KSP_PASSES] = {};
    IOService *service = nullptr;
    IOUserClient *c = nullptr;
    IOMemoryDescriptor *mib = nullptr;
#define KSP_CHECK(cond, ret) do { ++step; if (!failed && !(cond)) { failed = step; why = (ret); } } while (0)
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE)) {
        printf("KEBAB GPUSPEED: end; result=%d; the core is not serving\n", ENODEV);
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
    KSP_CHECK(!rt && c, rt ? rt : kIOReturnNotAttached);
    if (rt) {
        c = nullptr;
    }
    kga_device_info info = {};
    rt = c ? KSVCall(c, KGA_GET_DEVICE_INFO, nullptr, 0, &info, sizeof(info)) : kIOReturnNotOpen;
    KSP_CHECK(!rt && info.va_size >= 0x4000000, rt ? rt : kIOReturnNoSpace);
    /* 3-5: the command buffers' object (the GPU writes the results into it too), the copies' source and their
     * destination, each mapped; 6: the first's memory */
    const uint64_t ib_bytes = 0x10000, hot_base = (uint64_t)KSP_COLD * KSP_PASS_BYTES,
        copy_bytes = hot_base + KSP_COPY_BYTES;
    const uint32_t trip_off = 0xb000, result_off = 0xc000, pass_off = 0x1000, pass_step = 0x800;
    const uint64_t va[3] = {info.va_start + 0x100000, info.va_start + 0x1000000, info.va_start + 0x1800000};
    const uint64_t bytes[3] = {ib_bytes, copy_bytes, copy_bytes};
    const uint32_t permissions[3] = {3, 1, 3};
    kga_handle h[3] = {};
    for (uint32_t i = 0; i < 3; ++i) {
        rt = kIOReturnError;
        if (c && !failed) {
            kga_bo_alloc alloc = {};
            alloc.bytes = bytes[i];
            alloc.align_log2 = 12;
            rt = KSVCall(c, KGA_BO_ALLOC, &alloc, sizeof(alloc), &h[i], sizeof(h[i]));
            if (!rt) {
                kga_bo_map map = {};
                kga_bo_map_reply placed = {};
                map.handle = h[i].handle;
                map.iova = va[i];
                map.permissions = permissions[i];
                map.shareability = 3;
                rt = KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
                rt = !rt && placed.iova != va[i] ? kIOReturnNoSpace : rt;
            }
        }
        KSP_CHECK(!rt && h[i].handle, rt ? rt : kIOReturnNoMemory);
    }
    const uint64_t ib_va = va[0], src_va = va[1], dst_va = va[2];
    volatile uint32_t *ib_cpu = failed ? nullptr : KSVMemory(c, h[0].handle, ib_bytes, &mib, &rt);
    KSP_CHECK(ib_cpu, rt);
    if (ib_cpu) {
        for (uint32_t i = trip_off / 4; i < ib_bytes / 4; ++i) {
            ib_cpu[i] = 0;
        }
        KGMClean((uintptr_t)(ib_cpu + trip_off / 4), (uint32_t)(ib_bytes - trip_off));
    }
    /* 7: the round trips, back to back, then each after an idle KSP_IDLE_MS; every word landed */
    rt = kIOReturnSuccess;
    for (uint32_t i = 0; i < KSP_BACK + KSP_IDLE && ib_cpu && !failed && !rt; ++i) {
        if (i >= KSP_BACK) {
            IOSleep(KSP_IDLE_MS);
        }
        uint32_t words[4];
        const uint32_t count = KUCWrite(words, (uint32_t)(ib_va + trip_off + 4 * i), 0xa69c0078u + i);
        rt = KSPRun(c, h[0].handle, ib_va, ib_cpu, 0, words, count, i < KSP_BACK ? &back_us[i] :
            &idle_us[i - KSP_BACK]);
    }
    if (ib_cpu && !failed) {
        KGMClean((uintptr_t)(ib_cpu + trip_off / 4), 4 * (KSP_BACK + KSP_IDLE));
        for (uint32_t i = 0; i < KSP_BACK + KSP_IDLE; ++i) {
            landed += ib_cpu[trip_off / 4 + i] == 0xa69c0078u + i ? 1 : 0;
        }
    }
    KSP_CHECK(ib_cpu && !rt && landed == KSP_BACK + KSP_IDLE, rt ? rt : kIOReturnIOError);
    /* 8: the passes; the cold ones only after hot ones well inside the watchdog */
    uint64_t hot_us = 0;
    rt = kIOReturnSuccess;
    for (uint32_t p = 0; p < KSP_PASSES && ib_cpu && !failed && !rt; ++p) {
        const bool cold = p >= KSP_HOT && p < KSP_HOT + KSP_COLD;
        if (cold && hot_us > KSP_HOT_LIMIT_MS * 1000ull) {
            ++skipped;
            continue;
        }
        const uint64_t base = cold ? (uint64_t)(p - KSP_HOT) * KSP_PASS_BYTES : hot_base;
        const uint32_t slot = result_off + p * KSP_SLOT_BYTES;
        const uint32_t count = KSPPass(ksp_words, src_va + base, dst_va + base, cold ? KSP_COPY_BYTES : 0,
            ib_va + slot);
        rt = KSPRun(c, h[0].handle, ib_va, ib_cpu, pass_off + p * pass_step, ksp_words, count, &wall_us[p]);
        if (!rt) {
            KGMClean((uintptr_t)(ib_cpu + slot / 4), KSP_SLOT_BYTES);
            KSPRead(ib_cpu + slot / 4, &pass[p]);
            ++passes;
            if (!cold) {
                const uint64_t us = KSPUs(pass[p].ticks) > wall_us[p] ? KSPUs(pass[p].ticks) : wall_us[p];
                hot_us = us > hot_us ? us : hot_us;
            }
        }
    }
    KSP_CHECK(ib_cpu && !rt, rt ? rt : kIOReturnIOError);
    /* 9: no fault; 10: closed, the space back */
    if (c && !failed) {
        kga_status status = {};
        rt = KSVCall(c, KGA_GET_STATUS, nullptr, 0, &status, sizeof(status));
        faults = rt ? ~0ull : status.faults;
    }
    KSP_CHECK(c && !rt && !faults, rt ? rt : kIOReturnIOError);
    if (mib) {
        mib->release();
    }
    if (c) {
        c->clientClose();
        c->release();
    }
    after = KSVSpacesUsed();
    KSP_CHECK(after == before, kIOReturnStillOpen);
    if (service) {
        service->release();
    }
#undef KSP_CHECK
    KSPSort(back_us, KSP_BACK);
    KSPSort(idle_us, KSP_IDLE);
    printf("KEBAB GPUSPEED: trips; back_us=%llu,%llu,%llu idle_us=%llu,%llu,%llu landed=%u\n",
        (unsigned long long)back_us[0], (unsigned long long)back_us[KSP_BACK / 2],
        (unsigned long long)back_us[KSP_BACK - 1], (unsigned long long)idle_us[0],
        (unsigned long long)idle_us[KSP_IDLE / 2], (unsigned long long)idle_us[KSP_IDLE - 1], landed);
    uint64_t khz[KSP_PASSES], us[KSP_PASSES], mbs[KSP_PASSES];
    for (uint32_t p = 0; p < KSP_PASSES; ++p) {
        khz[p] = KSPKhz(&pass[p]);
        us[p] = KSPUs(pass[p].ticks);
        mbs[p] = KSPMBs(KSP_PASS_BYTES, pass[p].ticks);
    }
    printf("KEBAB GPUSPEED: clock; cntl=%#x sel=%#x cycles=%llu ticks=%llu khz=%llu,%llu,%llu,%llu,%llu,%llu,%llu,"
        "%llu\n", pass[0].perf_cntl, pass[0].cp_sel0, (unsigned long long)pass[0].cycles,
        (unsigned long long)pass[0].ticks, (unsigned long long)khz[0], (unsigned long long)khz[1],
        (unsigned long long)khz[2], (unsigned long long)khz[3], (unsigned long long)khz[4],
        (unsigned long long)khz[5], (unsigned long long)khz[6], (unsigned long long)khz[7]);
    printf("KEBAB GPUSPEED: copy; bytes=%u pass_us=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu mbs=%llu,%llu,%llu,%llu,"
        "%llu,%llu,%llu,%llu\n", (unsigned)KSP_PASS_BYTES, (unsigned long long)us[0], (unsigned long long)us[1],
        (unsigned long long)us[2], (unsigned long long)us[3], (unsigned long long)us[4], (unsigned long long)us[5],
        (unsigned long long)us[6], (unsigned long long)us[7], (unsigned long long)mbs[0], (unsigned long long)mbs[1],
        (unsigned long long)mbs[2], (unsigned long long)mbs[3], (unsigned long long)mbs[4], (unsigned long long)mbs[5],
        (unsigned long long)mbs[6], (unsigned long long)mbs[7]);
    printf("KEBAB GPUSPEED: walls; wall_us=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu skipped=%u\n",
        (unsigned long long)wall_us[0], (unsigned long long)wall_us[1], (unsigned long long)wall_us[2],
        (unsigned long long)wall_us[3], (unsigned long long)wall_us[4], (unsigned long long)wall_us[5],
        (unsigned long long)wall_us[6], (unsigned long long)wall_us[7], skipped);
    printf("KEBAB GPUSPEED: end; result=%d failed_step=%u why=%#x passes=%u faults=%llu spaces=%u,%u\n",
        failed ? EIO : 0, failed, (unsigned)why, passes, (unsigned long long)faults, before, after);
}
#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_SPEED_H */
'''}

CLIENT_EDITS = [
(r'''static uint32_t kuc_tables_peak, kuc_leaves, kuc_leaves_peak;
''',
r'''static uint32_t kuc_tables_peak, kuc_leaves, kuc_leaves_peak;
/* kebab 0078: why imports fail (run 112: 478 BoImport refusals of kIOReturnError by 225 s, the black cover
 * sheet's likely cause). Before the pages: the last errno and the count; no descriptor; prepare's failure and
 * its last IOReturn, and of those, the ones whose pages prepare for the device's reads alone (read-only
 * memory); a page outside the GPU's reach */
static uint32_t kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
    kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa;
'''),
(r'''    kuc_tables_peak = kuc_leaves = kuc_leaves_peak = 0;   /* kebab 0076 */
    kgf_cp_moves''',
r'''    kuc_tables_peak = kuc_leaves = kuc_leaves_peak = 0;   /* kebab 0076 */
    kuc_import_early = kuc_import_early_errno = kuc_import_nodesc = kuc_import_unprepared = 0;   /* kebab 0078 */
    kuc_import_prepare_rc = kuc_import_readonly = kuc_import_badpa = 0;
    kgf_cp_moves'''),
(r'''    IOMemoryDescriptor *m = IOMemoryDescriptor::withAddressRange(first, end - first, kIODirectionInOut, (task_t)task);
    if (!m) {
        return ENOMEM;
    }
    b->memory = m;
    if (m->prepare(kIODirectionInOut)) {
        return EFAULT;
    }
''',
r'''    IOMemoryDescriptor *m = IOMemoryDescriptor::withAddressRange(first, end - first, kIODirectionInOut, (task_t)task);
    if (!m) {
        ++kuc_import_nodesc;            /* kebab 0078 */
        return ENOMEM;
    }
    b->memory = m;
    const IOReturn prepared = m->prepare(kIODirectionInOut);
    if (prepared) {
        /* kebab 0078: counted; whether the pages prepare for the device's reads alone, that prepare completed
         * at once: the import fails as before */
        ++kuc_import_unprepared;
        kuc_import_prepare_rc = (uint32_t)prepared;
        if (m->prepare(kIODirectionOut) == kIOReturnSuccess) {
            ++kuc_import_readonly;
            m->complete(kIODirectionOut);
        }
        return EFAULT;
    }
'''),
(r'''        if (!pa || (pa & (KUC_PAGE - 1)) || extent < KUC_PAGE || pa < 0x20000 || pa > KG_PA_LIMIT - KUC_PAGE) {
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    return 0;
}
static void KUCMemRetain''',
r'''        if (!pa || (pa & (KUC_PAGE - 1)) || extent < KUC_PAGE || pa < 0x20000 || pa > KG_PA_LIMIT - KUC_PAGE) {
            ++kuc_import_badpa;         /* kebab 0078 */
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    return 0;
}
static void KUCMemRetain'''),
(r'''    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (!error) {
        b->imported = 1;
        error = KUCMemImport(b, s->task, address);''',
r'''    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (error) {
        ++kuc_import_early;             /* kebab 0078 */
        kuc_import_early_errno = (uint32_t)error;
    }
    if (!error) {
        b->imported = 1;
        error = KUCMemImport(b, s->task, address);'''),
]

SERVE_EDITS = [
(r'''        kuc_map_waits, kuc_map_held, (unsigned long long)kuc_map_wait_us_max, kuc_tables_peak, kuc_leaves,
        kuc_leaves_peak);
''',
r'''        kuc_map_waits, kuc_map_held, (unsigned long long)kuc_map_wait_us_max, kuc_tables_peak, kuc_leaves,
        kuc_leaves_peak);
    /* kebab 0078: why imports failed */
    printf("KEBAB GPUSERVE: imports; early=%u early_errno=%u nodesc=%u unprepared=%u prepare_rc=%#x readonly=%u "
        "badpa=%u\n", kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
        kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa);
'''),
]

ATTACH_EDITS = [
(r'''#include "KebabNativeA650Surface.h"      /* kebab 0070 */
''',
r'''#include "KebabNativeA650Surface.h"      /* kebab 0070 */
#include "KebabNativeA650Speed.h"        /* kebab 0078 */
'''),
]

USB_EDITS = [
(r'''#define UD_GPU_OVERLAY_REPORT 128u /* kebab 0072 */
extern void kebab_gpu_overlay_report(void);      /* kebab 0072 */
''',
r'''#define UD_GPU_OVERLAY_REPORT 128u /* kebab 0072 */
extern void kebab_gpu_overlay_report(void);      /* kebab 0072 */
#define UD_GPU_SPEED 129u          /* kebab 0078 */
extern void kebab_gpu_speed_test(void);          /* kebab 0078 */
'''),
(r'''		if (ud_command_seen(buf, received, "OVERLAY?\n", sizeof("OVERLAY?\n") - 1)) {
			return UD_GPU_OVERLAY_REPORT; /* kebab 0072 */
		}
''',
r'''		if (ud_command_seen(buf, received, "OVERLAY?\n", sizeof("OVERLAY?\n") - 1)) {
			return UD_GPU_OVERLAY_REPORT; /* kebab 0072 */
		}
		if (ud_command_seen(buf, received, "GPUSPEED\n", sizeof("GPUSPEED\n") - 1)) {
			return UD_GPU_SPEED;          /* kebab 0078 */
		}
'''),
(r'''	case UD_GPU_SURF:                                        /* kebab 0070: the swap's wait */
		return TRUE;
''',
r'''	case UD_GPU_SURF:                                        /* kebab 0070: the swap's wait */
	case UD_GPU_SPEED:                                       /* kebab 0078: the GPU's speed */
		return TRUE;
'''),
(r'''	case UD_GPU_SURF:                                        /* kebab 0070 */
		return TRUE;
''',
r'''	case UD_GPU_SURF:                                        /* kebab 0070 */
	case UD_GPU_SPEED:                                       /* kebab 0078 */
		return TRUE;
'''),
(r'''	} else if (command == UD_GPU_SURF) {         /* kebab 0070 */
		kebab_gpu_surface_test();
''',
r'''	} else if (command == UD_GPU_SURF) {         /* kebab 0070 */
		kebab_gpu_surface_test();
	} else if (command == UD_GPU_SPEED) {        /* kebab 0078 */
		kebab_gpu_speed_test();
'''),
]

EDITS = {CLIENT: CLIENT_EDITS, SERVE: SERVE_EDITS, ATTACH: ATTACH_EDITS, USB: USB_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    for name in NEW_FILES:
        if (tree / name).exists():
            raise SystemExit(f'{name}: already exists')
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0078' in text:
            raise SystemExit(f'{name}: already patched')
        if name == SERVE and 'kebab 0077' not in text:
            raise SystemExit(f'{name}: 0077 first')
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
