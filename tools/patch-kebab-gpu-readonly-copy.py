#!/usr/bin/env python3
"""Memory its task may only read is copied at the import, not kept pinned (kebab 0080, stage 3 step 5b; on top of
0079).

Run 114: 0079 kept such an import prepared for the device's reads for as long as it lived. 136 were kept and
mapped read-only without a fault, then backboardd froze, and SpringBoard's watchdog panicked the phone 180 s
later. BBOARD? showed one of backboardd's threads waiting uninterruptibly in the kernel: mach_vm_deallocate,
vm_object_deallocate, vnode_pager_last_unmap, vnode_put, vnode_reclaim_internal, vclean, ubc_destroy_named,
vm_object_destroy, vm_object_paging_wait. backboardd had unmapped the last mapping of a file being reclaimed
(most likely a deleted file holding image data). Destroying the file's VM object waits for the I/O wiring of its
pages to end, and the import's prepared descriptor held exactly that. Only freeing the import ends it, and
backboardd, which frees it, was the thread waiting.

Now no page of the task's stays wired past the import call. The core allocates memory of its own (as BoAlloc's,
prepared, its pages found), prepares the task's pages for the device's reads, copies the object's bytes
(IOMemoryDescriptor::readBytes, through the kernel's cacheable view, so it sees what the CPU last wrote),
completes the task's descriptor and releases it. The copy's tail past the object is zeroed and the whole copy
cleaned to the point of coherency. The GPU reads the copy, a snapshot taken at the import: the task cannot change
memory it may only read through its own mapping.

The object stays an import (no CPU map of it, as before) and read-only: every map of it still read-only (0079).
Its pages are no longer cleaned before each submission: no CPU writes the copy once it is made. It is freed as an
allocation is (completed for both directions). Memory that does not prepare for the device's reads is refused as
before, and so is a copy that fails.

ACCEL?'s imports line: `readonly` now counts the copies made; `ro_failed` the read-only imports refused (the
task's pages not prepared, no memory, or a short copy); `ro_kib` the KiB copied; `ro_us_max` the longest import of
one (allocation, prepare, copy, clean):
KEBAB GPUSERVE: imports; early= early_errno= nodesc= unprepared= prepare_rc= readonly= badpa= ro_maps= ro_failed=
ro_kib= ro_us_max=

usage: patch-kebab-gpu-readonly-copy.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint32_t read_only;                 /* kebab 0079: an import its task may only read: prepared for the
                                         * device's reads alone, every map of it read-only */
''',
r'''    uint32_t read_only;                 /* kebab 0079: an import its task may only read, every map of it
                                         * read-only. kebab 0080: a copy of the core's own, made at the import */
'''),
(r'''static uint32_t kuc_import_ro_maps;
''',
r'''static uint32_t kuc_import_ro_maps;
/* kebab 0080: kuc_import_readonly now counts the copies made; the read-only imports refused, the KiB copied, the
 * longest import of one */
static uint32_t kuc_import_ro_failed, kuc_import_ro_us_max;
static uint64_t kuc_import_ro_kib;
'''),
(r'''    kuc_import_ro_maps = 0;             /* kebab 0079 */
''',
r'''    kuc_import_ro_maps = 0;             /* kebab 0079 */
    kuc_import_ro_failed = kuc_import_ro_us_max = 0;    /* kebab 0080 */
    kuc_import_ro_kib = 0;
'''),
(r'''/* Whole 16 KiB pages; one physical span if asked */
static int
KUCMemAlloc(KUCBo *b, uint32_t contiguous, uint64_t align)
{
''',
r'''/* Whole 16 KiB pages; one physical span if asked. kebab 0080: its bytes not yet set */
static int
KUCMemWire(KUCBo *b, uint32_t contiguous, uint64_t align)
{
'''),
(r'''        b->pa[i] = pa;
    }
    memset((void *)b->cpu, 0, b->cpu_bytes);
    KGMClean(b->cpu, (uint32_t)b->cpu_bytes);
    return 0;
}
''',
r'''        b->pa[i] = pa;
    }
    return 0;
}
/* Zeroed */
static int
KUCMemAlloc(KUCBo *b, uint32_t contiguous, uint64_t align)
{
    const int error = KUCMemWire(b, contiguous, align);     /* kebab 0080: apart */
    if (!error) {
        memset((void *)b->cpu, 0, b->cpu_bytes);
        KGMClean(b->cpu, (uint32_t)b->cpu_bytes);
    }
    return error;
}
/* kebab 0080: an import its task may only read, copied into memory of the core's own. Run 114: kept prepared
 * (0079), such an import held a file's pages wired; backboardd, unmapping that file for the last time, waited in
 * vm_object_destroy for the import to let them go, and only backboardd frees it. Now the task's pages are
 * prepared for the copy alone and completed at once; the GPU reads the copy, made when the import was. `from`
 * is the task's descriptor, `offset` the object's first byte in it. On a failure the caller frees the object,
 * and with it the copy's memory */
static int
KUCMemCopyIn(KUCBo *b, IOMemoryDescriptor *from, IOByteCount offset)
{
    const uint64_t begin = mach_absolute_time();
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
    if (error) {
        ++kuc_import_ro_failed;
        return error;
    }
    memset((void *)(b->cpu + b->bytes), 0, b->cpu_bytes - b->bytes);
    KGMClean(b->cpu, (uint32_t)b->cpu_bytes);
    b->read_only = 1;
    ++kuc_import_readonly;
    kuc_import_ro_kib += b->bytes >> 10;
    const uint64_t us = KGFNs(begin, mach_absolute_time()) / NSEC_PER_USEC;
    if (us > kuc_import_ro_us_max) {
        kuc_import_ro_us_max = us > UINT32_MAX ? UINT32_MAX : (uint32_t)us;
    }
    return 0;
}
'''),
(r'''    const IOReturn prepared = m->prepare(kIODirectionInOut);
    if (prepared) {
        /* kebab 0078: counted. kebab 0079: memory its task may only read (run 113: every refusal, 0x2,
         * KERN_PROTECTION_FAILURE) prepared for the device's reads alone and kept, read-only */
        ++kuc_import_unprepared;
        kuc_import_prepare_rc = (uint32_t)prepared;
        if (m->prepare(kIODirectionOut) != kIOReturnSuccess) {
            return EFAULT;
        }
        ++kuc_import_readonly;
        b->read_only = 1;
    }
    b->prepared = 1;
''',
r'''    const IOReturn prepared = m->prepare(kIODirectionInOut);
    if (prepared) {
        /* kebab 0078: counted. kebab 0079: memory its task may only read (run 113: every refusal, 0x2,
         * KERN_PROTECTION_FAILURE) kept, read-only. kebab 0080: copied instead, the task's descriptor let go */
        ++kuc_import_unprepared;
        kuc_import_prepare_rc = (uint32_t)prepared;
        b->memory = nullptr;
        const int copied = KUCMemCopyIn(b, m, (IOByteCount)(address - first));
        m->release();
        return copied;
    }
    b->prepared = 1;
'''),
(r'''            m->complete(b->read_only ? kIODirectionOut : kIODirectionInOut);    /* kebab 0079: as prepared */
''',
r'''            m->complete(kIODirectionInOut);     /* kebab 0080: a read-only import's copy too, as allocated */
'''),
(r'''        if (b->mapped) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read */
        }
''',
r'''        if (b->mapped && !b->read_only) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read. kebab 0080: not a
                                         * copy: cleaned when made, no CPU writes it */
        }
'''),
]

SERVE_EDITS = [
(r'''    printf("KEBAB GPUSERVE: imports; early=%u early_errno=%u nodesc=%u unprepared=%u prepare_rc=%#x readonly=%u "
        "badpa=%u ro_maps=%u\n", kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
        kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa, kuc_import_ro_maps);   /* kebab 0079 */
''',
r'''    printf("KEBAB GPUSERVE: imports; early=%u early_errno=%u nodesc=%u unprepared=%u prepare_rc=%#x readonly=%u "
        "badpa=%u ro_maps=%u ro_failed=%u ro_kib=%llu ro_us_max=%u\n", kuc_import_early, kuc_import_early_errno,
        kuc_import_nodesc, kuc_import_unprepared, kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa,
        kuc_import_ro_maps, kuc_import_ro_failed, (unsigned long long)kuc_import_ro_kib,
        kuc_import_ro_us_max);         /* kebab 0079, 0080 */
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
        if 'kebab 0080' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0079' not in text:
            raise SystemExit(f'{name}: 0079 first')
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
