#!/usr/bin/env python3
"""What backs the read-only imports, and whether their copies are blank (kebab 0081, stage 3 step 5b; on top of
0080).

Run 115: 165 read-only imports copied (0080), none refused, no fault, no freeze, and the cover sheet still black.
So the refused imports were not its cause, or not its only one. Two readings fit: the read-only memory is files
(decoded images; run 114's deadlock was a file's pages) and something else draws the sheet black; or it is
memory another process writes and backboardd only reads, and a copy taken at the import is blank and stays so.

A diagnostic, nothing else changed. For each read-only import copied, the region holding its first byte in its
task's map, by the kernel's short region query (mach_vm_region_recurse with the short info: no page walk; the
map read-locked, the top object's lock taken briefly, as prepare already does under the core's lock): its user
tag (VM_MEMORY_*, the allocator's kind), whether a pager outside the VM backs it (a file), its share mode, its
protection and the most it may ever have, how deep in submaps. Up to 8 kinds are told apart, the rest counted as
`other`; a failed query as `unknown`; an object running past its region's end as `spans`. Per kind: imports, KiB,
4 KiB pages, those all zeros, copies all zeros (`blank`), and imports of an address and size among the last 32
read-only imports (`again`, the same memory imported anew). The copy's phases are timed apart (allocation,
prepare, copy), and a copy's life from its import to its free. Nothing is printed but counts and these kinds; no
address.

ACCEL? adds, after the imports line:
KEBAB GPUSERVE: ro; kinds= other= unknown= spans= again= blank= freed= life_ms_max= life_ms_avg= alloc_us_max=
prep_us_max= copy_us_max=
KEBAB GPUSERVE: ro kind N; tag= file= share= prot=P/MAX depth= imports= kib= pages= zero_pages= blank= again=

usage: patch-kebab-gpu-readonly-kinds.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint32_t read_only;                 /* kebab 0079: an import its task may only read, every map of it
                                         * read-only. kebab 0080: a copy of the core's own, made at the import */
''',
r'''    uint32_t read_only;                 /* kebab 0079: an import its task may only read, every map of it
                                         * read-only. kebab 0080: a copy of the core's own, made at the import */
    uint64_t ro_born;                   /* kebab 0081: when that copy was made (mach time) */
'''),
(r'''static uint32_t kuc_import_ro_failed, kuc_import_ro_us_max;
static uint64_t kuc_import_ro_kib;
''',
r'''static uint32_t kuc_import_ro_failed, kuc_import_ro_us_max;
static uint64_t kuc_import_ro_kib;
/* kebab 0081: what backs the read-only imports (run 115: 165 copied, the cover sheet still black). A kind: the
 * region holding the object's first byte in its task's map: its user tag, whether a pager outside the VM backs it
 * (a file), its share mode, its protection and the most it may ever have, how deep in submaps. Per kind: imports,
 * KiB, 4 KiB pages, those all zeros, copies all zeros, and imports of an address and size among the last
 * KUC_RO_RECENT read-only imports. The copy's phases timed apart; a copy's life from its import to its free.
 * Changed under kuc_lock; ACCEL? reads them without it (counts only) */
struct KUCRoKind {
    uint32_t tag, file, share, prot, maxprot, depth;
};
struct KUCRoKindCount {
    KUCRoKind kind;
    uint32_t imports, pages, zero_pages, blank, again;
    uint64_t kib;
};
enum { KUC_RO_KINDS = 8, KUC_RO_RECENT = 32 };
static KUCRoKindCount kuc_ro_kind[KUC_RO_KINDS];
static uint32_t kuc_ro_kinds, kuc_ro_other, kuc_ro_unknown, kuc_ro_spans, kuc_ro_again, kuc_ro_blank;
static uint32_t kuc_ro_alloc_us_max, kuc_ro_prep_us_max, kuc_ro_copy_us_max, kuc_ro_freed, kuc_ro_life_ms_max;
static uint64_t kuc_ro_life_ms_sum;
static uint64_t kuc_ro_recent[KUC_RO_RECENT][2];
static uint32_t kuc_ro_recent_next;
'''),
(r'''    kuc_import_ro_failed = kuc_import_ro_us_max = 0;    /* kebab 0080 */
    kuc_import_ro_kib = 0;
''',
r'''    kuc_import_ro_failed = kuc_import_ro_us_max = 0;    /* kebab 0080 */
    kuc_import_ro_kib = 0;
    memset(kuc_ro_kind, 0, sizeof(kuc_ro_kind));        /* kebab 0081 */
    memset(kuc_ro_recent, 0, sizeof(kuc_ro_recent));
    kuc_ro_kinds = kuc_ro_other = kuc_ro_unknown = kuc_ro_spans = kuc_ro_again = kuc_ro_blank = 0;
    kuc_ro_alloc_us_max = kuc_ro_prep_us_max = kuc_ro_copy_us_max = kuc_ro_freed = kuc_ro_life_ms_max = 0;
    kuc_ro_life_ms_sum = 0;
    kuc_ro_recent_next = 0;
'''),
(r'''    const uint64_t begin = mach_absolute_time();
    int error = KUCMemWire(b, 0, KUC_CPU_PAGE);     /* before the task's pages are held */
    if (!error) {
        if (from->prepare(kIODirectionOut) != kIOReturnSuccess) {
            error = EFAULT;
        } else {
            if (from->readBytes(offset, (void *)b->cpu, (IOByteCount)b->bytes) != (IOByteCount)b->bytes) {
                error = EFAULT;
            }
            from->complete(kIODirectionOut);
        }
    }
''',
r'''    const uint64_t begin = mach_absolute_time();
    int error = KUCMemWire(b, 0, KUC_CPU_PAGE);     /* before the task's pages are held */
    const uint64_t wired = mach_absolute_time();    /* kebab 0081: the phases apart */
    uint64_t prepared = wired, copied = wired;
    if (!error) {
        const IOReturn rc = from->prepare(kIODirectionOut);
        prepared = copied = mach_absolute_time();
        if (rc != kIOReturnSuccess) {
            error = EFAULT;
        } else {
            if (from->readBytes(offset, (void *)b->cpu, (IOByteCount)b->bytes) != (IOByteCount)b->bytes) {
                error = EFAULT;
            }
            from->complete(kIODirectionOut);
            copied = mach_absolute_time();
        }
    }
    KUCRoMax(&kuc_ro_alloc_us_max, begin, wired);
    KUCRoMax(&kuc_ro_prep_us_max, wired, prepared);
    KUCRoMax(&kuc_ro_copy_us_max, prepared, copied);
'''),
(r'''/* The caller's whole 16 KiB pages pinned; only the 4 KiB pages asked for are the object's */
static int
KUCMemImport(KUCBo *b, void *task, uint64_t address)
''',
r'''/* kebab 0081: the region holding `address` in the task's map, by the short query (no page walk). False if none
 * holds it; *spans if the object runs past its end */
static bool
KUCRoRegion(void *task, uint64_t address, uint64_t bytes, KUCRoKind *k, uint32_t *spans)
{
    mach_vm_address_t at = address;
    mach_vm_size_t size = 0;
    uint32_t depth = 4;
    vm_region_submap_short_info_data_64_t info = {};
    mach_msg_type_number_t count = VM_REGION_SUBMAP_SHORT_INFO_COUNT_64;
    if (mach_vm_region_recurse(get_task_map((task_t)task), &at, &size, &depth, (vm_region_recurse_info_t)&info,
        &count) != KERN_SUCCESS || at > address || address - at >= size) {
        return false;
    }
    k->tag = info.user_tag;
    k->file = info.external_pager;
    k->share = info.share_mode;
    k->prot = (uint32_t)info.protection;
    k->maxprot = (uint32_t)info.max_protection;
    k->depth = depth;
    *spans = address + bytes - at > size ? 1 : 0;
    return true;
}
/* The caller's whole 16 KiB pages pinned; only the 4 KiB pages asked for are the object's */
static int
KUCMemImport(KUCBo *b, void *task, uint64_t address)
'''),
(r'''        b->memory = nullptr;
        const int copied = KUCMemCopyIn(b, m, (IOByteCount)(address - first));
        m->release();
        return copied;
''',
r'''        b->memory = nullptr;
        KUCRoKind kind = {};
        uint32_t spans = 0;
        const bool known = KUCRoRegion(task, address, b->bytes, &kind, &spans);   /* kebab 0081 */
        const int copied = KUCMemCopyIn(b, m, (IOByteCount)(address - first));
        m->release();
        if (!copied) {
            KUCRoNote(b, known ? &kind : nullptr, spans, address);
        }
        return copied;
'''),
(r'''#include <IOKit/IOBufferMemoryDescriptor.h>
#include <mach/vm_param.h>
''',
r'''#include <IOKit/IOBufferMemoryDescriptor.h>
#include <mach/vm_param.h>
#include <mach/vm_region.h>             /* kebab 0081 */
extern "C" kern_return_t mach_vm_region_recurse(vm_map_t, mach_vm_address_t *, mach_vm_size_t *, uint32_t *,
    vm_region_recurse_info_t, mach_msg_type_number_t *);
extern "C" vm_map_t get_task_map(task_t);
'''),
(r'''static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
''',
r'''/* kebab 0081: the longest of a phase */
static void
KUCRoMax(uint32_t *max, uint64_t from, uint64_t to)
{
    const uint64_t us = KGFNs(from, to) / NSEC_PER_USEC;
    if (us > *max) {
        *max = us > UINT32_MAX ? UINT32_MAX : (uint32_t)us;
    }
}
/* kebab 0081: a read-only import just copied: its copy's zero pages, whether its address and size are among the
 * last read-only imports, its kind (null: the region query failed) */
static void
KUCRoNote(KUCBo *b, const KUCRoKind *k, uint32_t spans, uint64_t address)
{
    const uint32_t pages = (uint32_t)(b->bytes / KUC_PAGE);
    uint32_t zero = 0, again = 0;
    for (uint32_t p = 0; p < pages; ++p) {
        const uint64_t *w = (const uint64_t *)(b->cpu + (uintptr_t)p * KUC_PAGE);
        uint64_t any = 0;
        for (uint32_t i = 0; i < KUC_PAGE / 8; ++i) {
            any |= w[i];
        }
        zero += any ? 0 : 1;
    }
    for (uint32_t i = 0; i < KUC_RO_RECENT; ++i) {
        again |= kuc_ro_recent[i][0] == address && kuc_ro_recent[i][1] == b->bytes ? 1 : 0;
    }
    kuc_ro_recent[kuc_ro_recent_next][0] = address;
    kuc_ro_recent[kuc_ro_recent_next][1] = b->bytes;
    kuc_ro_recent_next = (kuc_ro_recent_next + 1) % KUC_RO_RECENT;
    const uint32_t blank = zero == pages ? 1 : 0;
    kuc_ro_again += again;
    kuc_ro_spans += spans;
    kuc_ro_blank += blank;
    b->ro_born = mach_absolute_time();
    if (!k) {
        ++kuc_ro_unknown;
        return;
    }
    KUCRoKindCount *c = nullptr;
    for (uint32_t i = 0; i < kuc_ro_kinds && !c; ++i) {
        c = !memcmp(&kuc_ro_kind[i].kind, k, sizeof(*k)) ? &kuc_ro_kind[i] : nullptr;
    }
    if (!c && kuc_ro_kinds < KUC_RO_KINDS) {
        c = &kuc_ro_kind[kuc_ro_kinds++];
        c->kind = *k;
    }
    if (!c) {
        ++kuc_ro_other;
        return;
    }
    ++c->imports;
    c->pages += pages;
    c->zero_pages += zero;
    c->blank += blank;
    c->again += again;
    c->kib += b->bytes >> 10;
}
/* kebab 0081: a read-only import's copy freed: its life */
static void
KUCRoFreed(const KUCBo *b)
{
    const uint64_t ms = KGFNs(b->ro_born, mach_absolute_time()) / NSEC_PER_MSEC;
    ++kuc_ro_freed;
    kuc_ro_life_ms_sum += ms;
    if (ms > kuc_ro_life_ms_max) {
        kuc_ro_life_ms_max = ms > UINT32_MAX ? UINT32_MAX : (uint32_t)ms;
    }
}

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
'''),
(r'''    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
''',
r'''    if (b->imported && b->writable && b->prepared) {
        KUCMemFlush(b);                 /* kebab 0065: what the GPU wrote, seen through the caller's mappings */
    }
    if (b->read_only && b->ro_born) {
        KUCRoFreed(b);                  /* kebab 0081 */
    }
'''),
]

SERVE_EDITS = [
(r'''        kuc_import_ro_us_max);         /* kebab 0079, 0080 */
''',
r'''        kuc_import_ro_us_max);         /* kebab 0079, 0080 */
    /* kebab 0081: what backs the read-only imports */
    printf("KEBAB GPUSERVE: ro; kinds=%u other=%u unknown=%u spans=%u again=%u blank=%u freed=%u life_ms_max=%u "
        "life_ms_avg=%llu alloc_us_max=%u prep_us_max=%u copy_us_max=%u\n", kuc_ro_kinds, kuc_ro_other,
        kuc_ro_unknown, kuc_ro_spans, kuc_ro_again, kuc_ro_blank, kuc_ro_freed, kuc_ro_life_ms_max,
        (unsigned long long)(kuc_ro_freed ? kuc_ro_life_ms_sum / kuc_ro_freed : 0), kuc_ro_alloc_us_max,
        kuc_ro_prep_us_max, kuc_ro_copy_us_max);
    for (uint32_t n = 0; n < kuc_ro_kinds && n < KUC_RO_KINDS; ++n) {
        const KUCRoKindCount *c = &kuc_ro_kind[n];
        printf("KEBAB GPUSERVE: ro kind %u; tag=%u file=%u share=%u prot=%u/%u depth=%u imports=%u kib=%llu "
            "pages=%u zero_pages=%u blank=%u again=%u\n", n, c->kind.tag, c->kind.file, c->kind.share, c->kind.prot,
            c->kind.maxprot, c->kind.depth, c->imports, (unsigned long long)c->kib, c->pages, c->zero_pages,
            c->blank, c->again);
    }
'''),
]

EDITS = {CLIENT: CLIENT_EDITS, SERVE: SERVE_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0081' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0080' not in text and 'kebab 0079, 0080' not in text:
            raise SystemExit(f'{name}: 0080 first')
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
