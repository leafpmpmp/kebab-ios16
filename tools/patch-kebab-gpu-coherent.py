#!/usr/bin/env python3
"""Coherent imports: the GPU reads and writes the CPU's cacheable memory through its caches (kebab 0092).

Run 142 in use: the two flush passes that remain after 0091 cost about 7 ms a command buffer under kuc_lock
(3.6 ms before each submission, 3.4 ms after each retirement, about 150 imports a pass). They are needed only
because every GPU mapping is Normal non-cacheable: GPUVM programs bank 1's MAIR0 as 0x44 and every leaf uses
index 0, while processes map their surfaces write-back. Mainline Linux treats the A650 as IO-coherent
(a6xx_catalog.c: ADRENO_QUIRK_HAS_CACHED_COHERENT; msm_gem.c maps such objects with IOMMU_CACHE, which
io-pgtable-arm.c makes MAIR index 1, 0xff, inner shareable, and does no cache maintenance for them), and
sm8250.dtsi marks the GPU's SMMU dma-coherent; its ID0 (0x4c017e06, checked by GPUVM) has CTTW set.

iokit/Kernel/arm/KebabA650GpuVmCore.h, KebabNativeA650GpuVm.h:
  - GPUVM writes bank 1's MAIR0 as kvg_mair0: 0xff44 (index 1 write-back read/write-allocate, index 0 unchanged)
    unless /chosen's hios-gpu-coherent is a 32-bit 0, which keeps 0x44 as before 0092. Read back over 16 bits.

iokit/Kernel/arm/KebabNativeA650Client.h:
  - kuc_coherent: 0 off (KUCFresh()), 1 while the probe runs (only its own space), 2 on for the boot.
  - KUCMapOp(): an import that is not a copy (0080's are the core's own memory, mapped as before) gets AttrIndx 1
    when KUCImportCoherent() says so, and is marked coherent.
  - A coherent import is never flushed: not before a submission, not after a wait (KUCSeen() still runs: what
    the GPU wrote and has retired is in the CPU's view), not when freed. Each is counted instead.
  - The framebuffer's swap (KebabNativeA650Surface.h) is unchanged: it still flushes a surface it copies.

iokit/Kernel/arm/KebabNativeA650Serve.h:
  - kebab_gpu_coherent_probe(), once, right after GPUSERVE began serving: the kernel's own client imports 16 KiB
    of the kernel's (cacheable) memory and maps it coherent; the CPU leaves 32 source lines dirty in its caches
    and holds 32 target and 32 destination lines clean (zero); one submission copies each source word into its
    target (CP_MEM_TO_MEM) and writes a word into each destination (CP_MEM_WRITE); the CPU reads them as they
    are. All 64 right, the import marked coherent with its leaf at index 1, and both of its flushes counted as
    not made: on for the boot. Anything else: off, every import flushed as before.
  - ACCEL?'s report: KEBAB GPUSERVE: coherent; the state, the maps and the flushes not made, the probe's result.

iokit/Kernel/arm/KebabGpuBoot.h: the probe runs after GPUSERVE's end line when it served.

usage: patch-kebab-gpu-coherent.py XNU_TREE
"""
import sys
from pathlib import Path

VMCORE_EDITS = [
    ('''static int KVGProgram(KVGEngine*a)
{
 /* Publish first;''', '''/* kebab 0092: bank 1's MAIR0: 0x44 (index 0 normal non-cacheable, every leaf before 0092), or 0xff44 (index 1
 * write-back read/write-allocate too, for coherent imports) unless /chosen/hios-gpu-coherent is 0
 * (KebabNativeA650GpuVm.h) */
static uint32_t kvg_mair0=0x44;
static int KVGProgram(KVGEngine*a)
{
 if(kvg_mair0!=0x44 && kvg_mair0!=0xff44)return KG_INVALID;   /* kebab 0092 */
 /* Publish first;'''),
    (''' KVG_TRY(KVGPut(a,0x9038,0x44,255));KVG_TRY(KVGPut(a,0x903c,0));
''', ''' KVG_TRY(KVGPut(a,0x9038,kvg_mair0,0xffff));KVG_TRY(KVGPut(a,0x903c,0));   /* kebab 0092: both attributes read back */
'''),
]

VMNATIVE_EDITS = [
    ('''extern "C" int kebab_a650_gpu_vm_attach(void)
{
''', '''/* kebab 0092: /chosen's hios-gpu-coherent: 0 keeps bank 1's MAIR0 at 0x44, as before 0092 (no import is coherent);
 * absent, short or anything else, 0xff44 */
#include <pexpert/device_tree.h>
static uint32_t KVGCoherentAsked(void)
{
 DTEntry entry;const void*data=nullptr;unsigned int size=0;uint32_t value=1;
 if(SecureDTLookupEntry(nullptr,"/chosen",&entry)==kSuccess &&
 SecureDTGetProperty(entry,"hios-gpu-coherent",&data,&size)==kSuccess && data && size>=sizeof(value))memcpy(&value,data,sizeof(value));
 return value?1u:0u;
}
extern "C" int kebab_a650_gpu_vm_attach(void)
{
'''),
    (''' return KVGAttach(&kvg_engine,&kf_namespace,&kf_attachment,&p,&o);
}
''', ''' kvg_mair0=KVGCoherentAsked()?0xff44u:0x44u;   /* kebab 0092 */
 return KVGAttach(&kvg_engine,&kf_namespace,&kf_attachment,&p,&o);
}
'''),
]

CLIENT_EDITS = [
    # The import's mark
    ('''    uint64_t fl_issued;                 /* kebab 0091: kuc_next_fence then */
};
''', '''    uint64_t fl_issued;                 /* kebab 0091: kuc_next_fence then */
    uint32_t coherent;                  /* kebab 0092: mapped write-back (MAIR index 1), so never flushed */
};
'''),
    # The state, the counts, the probe's record
    ('''static uint32_t kuc_flush_skip = 1;     /* kebab 0091: /chosen's hios-gpu-flush-skip, read by KUCFresh() */
''', '''static uint32_t kuc_flush_skip = 1;     /* kebab 0091: /chosen's hios-gpu-flush-skip, read by KUCFresh() */
/* kebab 0092: coherent imports. kuc_coherent: 0 off; 1 while the probe runs, for its own space only
 * (kuc_coherent_probe); 2 on, every import but a copy. Under kuc_lock: the imports mapped coherent, and the flushes
 * not made for them before a submission, after a wait and when freed. The probe's record
 * (kebab_gpu_coherent_probe(), KebabNativeA650Serve.h) */
#define KUC_ATTR_WB (1ull << 2)        /* AttrIndx 1: MAIR0's 0xff, write-back read/write-allocate */
#define KUC_ATTR_INDEX (7ull << 2)
#define KUC_CO_LINES 32u
struct KUCCoherentRecord {
    int32_t result;                     /* 0: on; else why not (EAGAIN: not run) */
    uint32_t asked, mair0, step, why, bo_coherent, copied, written, mem_copied, mem_written;
    uint64_t leaf_attrs, us;
};
static uint32_t kuc_coherent;
static const void *kuc_coherent_probe;
static uint64_t kuc_co_maps, kuc_co_submit, kuc_co_wait, kuc_co_free;
static KUCCoherentRecord kuc_co_record;
'''),
    # The rule, after KUCFlushPass()
    ('''    if (ns > c->ns_max) {
        c->ns_max = ns;
    }
}
/* kebab 0091: /chosen's hios-gpu-flush-skip''', '''    if (ns > c->ns_max) {
        c->ns_max = ns;
    }
}
/* kebab 0092: under kuc_lock. Whether an import is mapped write-back and never flushed: not a copy (0080: the
 * core's own memory, cleaned once when made, mapped as before), and coherency on, or the probe's own space while it
 * runs */
static bool
KUCImportCoherent(const KUCBo *b, const void *space)
{
    if (!b->imported || (b->read_only && !b->ro_pinned)) {
        return false;
    }
    return kuc_coherent == 2 || (kuc_coherent == 1 && space && space == kuc_coherent_probe);
}
/* kebab 0091: /chosen's hios-gpu-flush-skip'''),
    # Freed
    ('''    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
''', '''    if (b->imported && b->writable && b->prepared && b->coherent) {
        ++kuc_co_free;                  /* kebab 0092: what the GPU wrote is in the CPU's view already */
    } else if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
'''),
    # Each run starts with it off
    ('''    kuc_wt_calls = kuc_wt_polls = kuc_wt_ok = kuc_wt_timeouts = kuc_wt_other = kuc_wt_ns = 0;
#ifndef KGF_HOST
    kuc_flush_skip = KUCFlushSkipAsked();
#endif
}
''', '''    kuc_wt_calls = kuc_wt_polls = kuc_wt_ok = kuc_wt_timeouts = kuc_wt_other = kuc_wt_ns = 0;
#ifndef KGF_HOST
    kuc_flush_skip = KUCFlushSkipAsked();
#endif
    kuc_coherent = 0;                   /* kebab 0092: off until the probe turns it on */
    kuc_coherent_probe = nullptr;
    kuc_co_maps = kuc_co_submit = kuc_co_wait = kuc_co_free = 0;
    memset(&kuc_co_record, 0, sizeof(kuc_co_record));
    kuc_co_record.result = EAGAIN;
}
'''),
    # Mapped
    ('''        const uint64_t attrs = KGAttrs(KG_READ | (writable ? KG_WRITE : 0) | KG_EXEC);
        volatile uint64_t *run = nullptr, *leaf = nullptr;
''', '''        const bool coherent = KUCImportCoherent(b, s);  /* kebab 0092 */
        const uint64_t attrs = KGAttrs(KG_READ | (writable ? KG_WRITE : 0) | KG_EXEC) | (coherent ? KUC_ATTR_WB : 0);
        volatile uint64_t *run = nullptr, *leaf = nullptr;
'''),
    ('''        b->mapped = 1;
        b->writable = writable;
        if (b->imported && writable && s->last_fence &&
''', '''        b->mapped = 1;
        b->writable = writable;
        b->coherent = coherent ? 1 : 0;     /* kebab 0092 */
        kuc_co_maps += coherent ? 1 : 0;
        if (b->imported && writable && s->last_fence &&
'''),
    # Before a submission
    ('''        if (b->mapped && (!b->read_only || b->ro_pinned)) {
            KUCFlushImport(b, flush_retired, &kuc_fl_submit);   /* kebab 0065: what the CPU wrote, for the GPU to
''', '''        if (b->mapped && (!b->read_only || b->ro_pinned) && b->coherent) {
            ++kuc_co_submit;            /* kebab 0092: the GPU's reads see the CPU's caches */
        } else if (b->mapped && (!b->read_only || b->ro_pinned)) {
            KUCFlushImport(b, flush_retired, &kuc_fl_submit);   /* kebab 0065: what the CPU wrote, for the GPU to
'''),
    # After a wait
    ('''        if (b->mapped && b->writable) {
            if (kuc_flush_skip && KUCFlushedAt(b, retired)) {
''', '''        if (b->mapped && b->writable) {
            if (b->coherent) {
                ++kuc_co_wait;          /* kebab 0092: what the GPU wrote and has retired is in the CPU's view */
            } else if (kuc_flush_skip && KUCFlushedAt(b, retired)) {
'''),
]

SERVE_EDITS = [
    ('''    /* kebab 0078: why imports failed */
''', '''    /* kebab 0092: coherent imports */
    printf("KEBAB GPUSERVE: coherent; state=%u maps=%llu submit_skipped=%llu wait_skipped=%llu free_skipped=%llu "
        "probe=%d step=%u copied=%u written=%u\\n", kuc_coherent, (unsigned long long)kuc_co_maps,
        (unsigned long long)kuc_co_submit, (unsigned long long)kuc_co_wait, (unsigned long long)kuc_co_free,
        (int)kuc_co_record.result, kuc_co_record.step, kuc_co_record.copied, kuc_co_record.written);
    /* kebab 0078: why imports failed */
'''),
    ('''#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_SERVE_H */
''', '''
/*
 * kebab 0092: the coherency probe, once, on the boot thread right after GPUSERVE began serving (KebabGpuBoot.h).
 * With GPUVM's MAIR0 at 0xff44, the kernel's own client imports 16 KiB of the kernel's (cacheable) memory and maps
 * it coherent (kuc_coherent 1: that space only). From then on nothing cleans or invalidates that memory:
 *   - the CPU writes a word in each of 32 source lines (dirty in its caches) and reads 32 target and 32
 *     destination lines (zero, clean in its caches);
 *   - one submission copies each source word into its target (CP_MEM_TO_MEM: the GPU's read must see the CPU's
 *     dirty line, its write must reach the CPU's view of a line the CPU holds) and writes a word into each
 *     destination (CP_MEM_WRITE);
 *   - the CPU reads the targets and destinations as they are.
 * All 64 right, the import marked coherent with its leaf at index 1, and its flushes counted as not made on both
 * sides: coherency on for the boot (2). Anything else: off (0), every import flushed as before. For the record the
 * targets and destinations are read once more after cleaning and invalidating them: what reached memory. The
 * memory stays the probe's for the boot, so no import can outlive it.
 */
static uint32_t ksv_co_once;
static uint32_t *ksv_co_buffer;
enum { KSV_CO_S = 0x0000, KSV_CO_T = 0x1000, KSV_CO_W = 0x2000 };
static uint32_t KSVCoP(uint32_t k) { return 0xa6920100u + k; }
static uint32_t KSVCoQ(uint32_t k) { return 0xa6920200u + k; }

extern "C" void kebab_gpu_coherent_probe(void);
extern "C" void
kebab_gpu_coherent_probe(void)
{
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&ksv_co_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return;
    }
    KUCCoherentRecord p = {};
    const uint64_t begin = mach_absolute_time();
    p.mair0 = kvg_engine.after.cb[1].mair0;
    p.asked = kvg_mair0 == 0xff44u ? 1 : 0;
    KGDConnection conn;
    bool opened = false;
    uint64_t ib = 0, data = 0, co_submit = 0, co_wait = 0;
    uint32_t step = 0, failed = 0, why = 0, count = 0;
    int error = 0;
    IOReturn rt = kIOReturnSuccess;
    volatile uint32_t *q = nullptr;
#define KSV_CO(cond, e, w) do { ++step; if (!failed && !(cond)) { failed = step; error = (e); why = (uint32_t)(w); } } \\
    while (0)
    /* 1-3: asked, GPUVM's MAIR0, serving */
    KSV_CO(p.asked, ENOTSUP, 0);
    KSV_CO(p.mair0 == 0xff44u, ENOTSUP, p.mair0);
    KSV_CO(__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE), ENODEV, 0);
    /* 4: the memory, zero, none of it in the caches */
    if (!failed) {
        ksv_co_buffer = (uint32_t *)IOMallocAligned(KUC_CPU_PAGE, KUC_CPU_PAGE);
        if (ksv_co_buffer) {
            memset(ksv_co_buffer, 0, KUC_CPU_PAGE);
            KGMClean((uintptr_t)ksv_co_buffer, KUC_CPU_PAGE);
        }
    }
    KSV_CO(ksv_co_buffer, ENOMEM, 0);
    volatile uint32_t *const w = ksv_co_buffer;
    /* 5: a space of the kernel's; coherent maps in it only */
    if (!failed) {
        rt = KGDOpen(&conn, &kuc_core, KUC_LOOPBACK_TASK);
        opened = true;
    }
    KSV_CO(!rt, EIO, rt);
    if (!failed) {
        IOLockLock(kuc_lock);
        kuc_coherent_probe = conn.space;
        kuc_coherent = 1;
        IOLockUnlock(kuc_lock);
    }
    /* 6-9: the command buffer's object, mapped read-only; the memory imported, mapped writable */
    if (!failed) {
        const kga_bo_alloc a = {KUC_CPU_PAGE, 12, 0};
        kga_handle h = {};
        rt = KGDCall(&conn, KGA_BO_ALLOC, &a, sizeof(a), &h, sizeof(h));
        ib = h.handle;
    }
    KSV_CO(!rt && ib, EIO, rt);
    if (!failed) {
        const kga_bo_map m = {ib, KEBAB_GPU_CLIENT_CMD, 1, 0, 3, 0};
        kga_bo_map_reply r = {};
        rt = KGDCall(&conn, KGA_BO_MAP, &m, sizeof(m), &r, sizeof(r));
        KSV_CO(!rt && r.iova == KEBAB_GPU_CLIENT_CMD, EIO, rt);
    } else {
        ++step;
    }
    if (!failed) {
        const kga_bo_import imp = {(uint64_t)(uintptr_t)ksv_co_buffer, KUC_CPU_PAGE};
        kga_handle h = {};
        rt = KGDCall(&conn, KGA_BO_IMPORT, &imp, sizeof(imp), &h, sizeof(h));
        data = h.handle;
    }
    KSV_CO(!rt && data, EIO, rt);
    if (!failed) {
        const kga_bo_map m = {data, KEBAB_GPU_CLIENT_DATA, 3, 0, 3, 0};
        kga_bo_map_reply r = {};
        rt = KGDCall(&conn, KGA_BO_MAP, &m, sizeof(m), &r, sizeof(r));
        KSV_CO(!rt && r.iova == KEBAB_GPU_CLIENT_DATA, EIO, rt);
    } else {
        ++step;
    }
    /* 10: the import marked coherent, its leaf at index 1 */
    if (!failed) {
        const KGDEntry *e = KGDFind(&conn, data);
        const KUCBo *b = e ? (const KUCBo *)e->bo : nullptr;
        int le = 0;
        IOLockLock(kuc_lock);
        p.bo_coherent = b ? b->coherent : 0;
        volatile uint64_t *leaf = KUCLeaf((KUCSpace *)conn.space, KEBAB_GPU_CLIENT_DATA, false, &le);
        p.leaf_attrs = !le && leaf ? (*leaf & ~KG_PTE_PA) : 0;
        co_submit = kuc_co_submit;
        co_wait = kuc_co_wait;
        IOLockUnlock(kuc_lock);
    }
    KSV_CO(p.bo_coherent && (p.leaf_attrs & KUC_ATTR_INDEX) == KUC_ATTR_WB, EINVAL, p.leaf_attrs);
    /* 11: the command buffer: a copy and a write for each line */
    if (!failed) {
        const KGDEntry *e = KGDFind(&conn, ib);
        const KUCBo *b = e ? (const KUCBo *)e->bo : nullptr;
        q = b && b->cpu ? (volatile uint32_t *)b->cpu : nullptr;
    }
    KSV_CO(q, EINVAL, 0);
    if (!failed) {
        for (uint32_t k = 0; k < KUC_CO_LINES; ++k) {
            uint32_t words[4];
            q[count++] = KCPType7(0x73, 5);                     /* CP_MEM_TO_MEM: target k from source k */
            q[count++] = 0;
            q[count++] = KEBAB_GPU_CLIENT_DATA + KSV_CO_T + k * 64;
            q[count++] = 0;
            q[count++] = KEBAB_GPU_CLIENT_DATA + KSV_CO_S + k * 64;
            q[count++] = 0;
            const uint32_t n = KUCWrite(words, KEBAB_GPU_CLIENT_DATA + KSV_CO_W + k * 64, KSVCoQ(k));
            for (uint32_t j = 0; j < n; ++j) {
                q[count++] = words[j];
            }
        }
        KGMClean((uintptr_t)q, count * 4);
    }
    /* 12: the CPU's caches: the sources dirty, the targets and destinations held clean */
    uint32_t sum = 0;
    if (!failed) {
        for (uint32_t k = 0; k < KUC_CO_LINES; ++k) {
            w[(KSV_CO_S + k * 64) / 4] = KSVCoP(k);
            sum |= w[(KSV_CO_T + k * 64) / 4] | w[(KSV_CO_W + k * 64) / 4];
        }
        KCPNativeBarrier(&kcp_native);
    }
    KSV_CO(!sum, EIO, sum);
    /* 13-14: the submission and its wait */
    uint64_t fence = 0;
    if (!failed) {
        kga_submit s = {};
        s.buffer_count = 1;
        s.buffers[0].handle = ib;
        s.buffers[0].iova = KEBAB_GPU_CLIENT_CMD;
        s.buffers[0].bytes = count * 4;
        kga_fence f = {};
        rt = KGDCall(&conn, KGA_SUBMIT, &s, sizeof(s), &f, sizeof(f));
        fence = f.fence;
    }
    KSV_CO(!rt && fence, EIO, rt);
    if (!failed) {
        const kga_wait wt = {fence, 1000ull * NSEC_PER_MSEC};
        rt = KGDCall(&conn, KGA_WAIT_FENCE, &wt, sizeof(wt), nullptr, 0);
    }
    KSV_CO(!rt, EIO, rt);
    /* 15: the import's flushes counted as not made on both sides */
    if (!failed) {
        IOLockLock(kuc_lock);
        co_submit = kuc_co_submit - co_submit;
        co_wait = kuc_co_wait - co_wait;
        IOLockUnlock(kuc_lock);
    }
    KSV_CO(co_submit && co_wait, EINVAL, (co_submit << 8) | co_wait);
    /* 16: the CPU's view as it is, then what reached memory */
    if (!failed) {
        for (uint32_t k = 0; k < KUC_CO_LINES; ++k) {
            p.copied += w[(KSV_CO_T + k * 64) / 4] == KSVCoP(k) ? 1 : 0;
            p.written += w[(KSV_CO_W + k * 64) / 4] == KSVCoQ(k) ? 1 : 0;
        }
        KGMClean((uintptr_t)ksv_co_buffer + KSV_CO_T, KUC_CO_LINES * 64);
        KGMClean((uintptr_t)ksv_co_buffer + KSV_CO_W, KUC_CO_LINES * 64);
        for (uint32_t k = 0; k < KUC_CO_LINES; ++k) {
            p.mem_copied += w[(KSV_CO_T + k * 64) / 4] == KSVCoP(k) ? 1 : 0;
            p.mem_written += w[(KSV_CO_W + k * 64) / 4] == KSVCoQ(k) ? 1 : 0;
        }
    }
    KSV_CO(p.copied == KUC_CO_LINES && p.written == KUC_CO_LINES, EIO, (p.copied << 8) | p.written);
#undef KSV_CO
    /* The probe's objects go (the import unflushed if coherent); the state for the boot */
    if (opened) {
        KGDDestroy(&conn);
    }
    p.result = error;
    p.step = failed;
    p.why = why;
    p.us = KGFNs(begin, mach_absolute_time()) / NSEC_PER_USEC;
    IOLockLock(kuc_lock);
    kuc_coherent = error ? 0 : 2;
    kuc_coherent_probe = nullptr;
    kuc_co_record = p;
    IOLockUnlock(kuc_lock);
    printf("KEBAB GPUSERVE: coherent probe; result=%d state=%u asked=%u mair0=%#x step=%u why=%#x bo=%u attrs=%#llx "
        "copied=%u written=%u mem_copied=%u mem_written=%u us=%llu\\n", p.result, error ? 0u : 2u, p.asked, p.mair0,
        p.step, p.why, p.bo_coherent, (unsigned long long)p.leaf_attrs, p.copied, p.written, p.mem_copied,
        p.mem_written, (unsigned long long)p.us);
}
#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_SERVE_H */
'''),
]

BOOT_EDITS = [
    ('''static void
KGBServeHold(void)
{
    printf("KEBAB GPUSERVE: end; result=%d\\n", KGBServeResult());
}
''', '''extern "C" void kebab_gpu_coherent_probe(void);    /* kebab 0092 */
static void
KGBServeHold(void)
{
    const int result = KGBServeResult();
    printf("KEBAB GPUSERVE: end; result=%d\\n", result);
    if (!result) {
        kebab_gpu_coherent_probe();     /* kebab 0092: coherent imports, if GPUVM made MAIR index 1 write-back */
    }
}
'''),
]


def patch(path, edits):
    raw = path.read_bytes()
    if b'\r\n' in raw:
        raise SystemExit(f'{path}: CRLF line endings; this script writes LF only')
    text = raw.decode()
    if 'kebab 0092' in text:
        raise SystemExit(f'{path}: already patched')
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    return text


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    arm = Path(sys.argv[1]) / 'iokit/Kernel/arm'
    plan = [
        (arm / 'KebabA650GpuVmCore.h', VMCORE_EDITS),
        (arm / 'KebabNativeA650GpuVm.h', VMNATIVE_EDITS),
        (arm / 'KebabNativeA650Client.h', CLIENT_EDITS),
        (arm / 'KebabNativeA650Serve.h', SERVE_EDITS),
        (arm / 'KebabGpuBoot.h', BOOT_EDITS),
    ]
    texts = [(path, patch(path, edits)) for path, edits in plan]
    for path, text in texts:
        path.write_bytes(text.encode())
        print('patched', path)


if __name__ == '__main__':
    main()
