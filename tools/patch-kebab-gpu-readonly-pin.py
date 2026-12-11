#!/usr/bin/env python3
"""Read-only memory no file backs is pinned and read live; a file's is still copied (kebab 0082, stage 3 step 5b;
on top of 0081).

Run 116 (0081's kinds): every read-only import was Core Animation's memory (user tag 51). Most of the bytes (58 of
70 MiB) were memory shared with another process and backed by no file, and their copies were 99 % zero pages at the
import, 10 of 23 entirely blank: that process (most likely SpringBoard) draws into the memory after backboardd
imports it, and 0080's snapshot kept the zeros, transparent black, for the import's life (15 s on average). The
file-backed kinds had their content.

Now a read-only import is pinned for the device's reads and read live, as 0079 did, when the region holding it is
known, no file backs any object of its shadow chain (the short region query's external_pager), and the object
lies within that region. Its pages are cleaned and invalidated before each submission like every mapped import's,
so the GPU sees what the other process last wrote; every map of it is read-only; it is completed for the device's
reads when freed. Otherwise (a file's pages, an unknown region, an object running past its region) it is copied as
0080 does.

Why this does not bring back run 114's deadlock: an I/O wiring holds its object's activity count for its whole
life only when the object is I/O-tracked (UPL_TRACKED_BY_OBJECT: object->io_tracking, set for vnode objects on
mounts with I/O scheduling); that count is what vm_object_destroy waited for when backboardd unmapped a file's last
mapping. An internal object's wiring holds it only during the request.

ACCEL?: the `ro;` line adds `pinned=` and `pinned_kib=`, each kind's line `pinned=`. A pinned import's pages are not
read by the core, so `zero_pages` and `blank` count copies alone. `prep_us_max` covers the pins' prepares too.

usage: patch-kebab-gpu-readonly-pin.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint64_t ro_born;                   /* kebab 0081: when that copy was made (mach time) */
''',
r'''    uint64_t ro_born;                   /* kebab 0081: when that copy was made (mach time) */
    uint32_t ro_pinned;                 /* kebab 0082: not a copy: the task's pages, no file's, prepared for the
                                         * device's reads and read live */
'''),
(r'''struct KUCRoKindCount {
    KUCRoKind kind;
    uint32_t imports, pages, zero_pages, blank, again;
    uint64_t kib;
};
''',
r'''struct KUCRoKindCount {
    KUCRoKind kind;
    uint32_t imports, pages, zero_pages, blank, again;
    uint64_t kib;
    uint32_t pinned;                    /* kebab 0082 */
};
'''),
(r'''static uint32_t kuc_ro_recent_next;
''',
r'''static uint32_t kuc_ro_recent_next;
/* kebab 0082: the read-only imports pinned and read live, and their KiB */
static uint32_t kuc_ro_pinned;
static uint64_t kuc_ro_pinned_kib;
'''),
(r'''    kuc_ro_recent_next = 0;
''',
r'''    kuc_ro_recent_next = 0;
    kuc_ro_pinned = 0;                  /* kebab 0082 */
    kuc_ro_pinned_kib = 0;
'''),
(r'''    const uint32_t pages = (uint32_t)(b->bytes / KUC_PAGE);
    uint32_t zero = 0, again = 0;
    for (uint32_t p = 0; p < pages; ++p) {
''',
r'''    const uint32_t pages = (uint32_t)(b->bytes / KUC_PAGE);
    uint32_t zero = 0, again = 0;
    for (uint32_t p = 0; p < pages && !b->ro_pinned; ++p) {    /* kebab 0082: a copy's pages alone */
'''),
(r'''    const uint32_t blank = zero == pages ? 1 : 0;
''',
r'''    const uint32_t blank = zero == pages && !b->ro_pinned ? 1 : 0;
'''),
(r'''    c->again += again;
    c->kib += b->bytes >> 10;
}
''',
r'''    c->again += again;
    c->kib += b->bytes >> 10;
    c->pinned += b->ro_pinned;          /* kebab 0082 */
}
'''),
(r'''    b->memory = m;
    const IOReturn prepared = m->prepare(kIODirectionInOut);
    if (prepared) {
        /* kebab 0078: counted. kebab 0079: memory its task may only read (run 113: every refusal, 0x2,
         * KERN_PROTECTION_FAILURE) kept, read-only. kebab 0080: copied instead, the task's descriptor let go */
        ++kuc_import_unprepared;
        kuc_import_prepare_rc = (uint32_t)prepared;
        b->memory = nullptr;
        KUCRoKind kind = {};
        uint32_t spans = 0;
        const bool known = KUCRoRegion(task, address, b->bytes, &kind, &spans);   /* kebab 0081 */
        const int copied = KUCMemCopyIn(b, m, (IOByteCount)(address - first));
        m->release();
        if (!copied) {
            KUCRoNote(b, known ? &kind : nullptr, spans, address);
        }
        return copied;
    }
    b->prepared = 1;
''',
r'''    b->memory = m;
    KUCRoKind kind = {};
    uint32_t spans = 0;
    const IOReturn prepared = m->prepare(kIODirectionInOut);
    if (prepared) {
        /* kebab 0078: counted. kebab 0079: memory its task may only read (run 113: every refusal, 0x2,
         * KERN_PROTECTION_FAILURE) kept, read-only. kebab 0080: copied instead, the task's descriptor let go */
        ++kuc_import_unprepared;
        kuc_import_prepare_rc = (uint32_t)prepared;
        const bool known = KUCRoRegion(task, address, b->bytes, &kind, &spans);   /* kebab 0081 */
        if (!known || kind.file || spans) {
            /* kebab 0082: a file's pages, or memory not known to be none's, copied */
            b->memory = nullptr;
            const int copied = KUCMemCopyIn(b, m, (IOByteCount)(address - first));
            m->release();
            if (!copied) {
                KUCRoNote(b, known ? &kind : nullptr, spans, address);
            }
            return copied;
        }
        /* kebab 0082: memory no file backs (run 116: Core Animation's, shared with the process that draws into it,
         * its copies 99 % zeros) pinned for the device's reads and read live, as 0079 did. An internal object's
         * wiring does not hold it past the request (only an I/O-tracked one's does: run 114's deadlock) */
        const uint64_t begin = mach_absolute_time();
        const IOReturn pinned = m->prepare(kIODirectionOut);
        KUCRoMax(&kuc_ro_prep_us_max, begin, mach_absolute_time());
        if (pinned != kIOReturnSuccess) {
            ++kuc_import_ro_failed;
            return EFAULT;
        }
        b->read_only = 1;
        b->ro_pinned = 1;
    }
    b->prepared = 1;
'''),
(r'''            ++kuc_import_badpa;         /* kebab 0078 */
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    return 0;
}
''',
r'''            ++kuc_import_badpa;         /* kebab 0078 */
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    if (b->ro_pinned) {
        ++kuc_ro_pinned;                /* kebab 0082 */
        kuc_ro_pinned_kib += b->bytes >> 10;
        KUCRoNote(b, &kind, spans, address);
    }
    return 0;
}
'''),
(r'''            m->complete(kIODirectionInOut);     /* kebab 0080: a read-only import's copy too, as allocated */
''',
r'''            m->complete(b->ro_pinned ? kIODirectionOut : kIODirectionInOut);   /* kebab 0080, 0082: as prepared */
'''),
(r'''        if (b->mapped && !b->read_only) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read. kebab 0080: not a
                                         * copy: cleaned when made, no CPU writes it */
        }
''',
r'''        if (b->mapped && (!b->read_only || b->ro_pinned)) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read. kebab 0080: not a
                                         * copy: cleaned when made, no CPU writes it. kebab 0082: a pinned one is
                                         * cleaned: another process writes it */
        }
'''),
]

SERVE_EDITS = [
(r'''    printf("KEBAB GPUSERVE: ro; kinds=%u other=%u unknown=%u spans=%u again=%u blank=%u freed=%u life_ms_max=%u "
        "life_ms_avg=%llu alloc_us_max=%u prep_us_max=%u copy_us_max=%u\n", kuc_ro_kinds, kuc_ro_other,
        kuc_ro_unknown, kuc_ro_spans, kuc_ro_again, kuc_ro_blank, kuc_ro_freed, kuc_ro_life_ms_max,
        (unsigned long long)(kuc_ro_freed ? kuc_ro_life_ms_sum / kuc_ro_freed : 0), kuc_ro_alloc_us_max,
        kuc_ro_prep_us_max, kuc_ro_copy_us_max);
''',
r'''    printf("KEBAB GPUSERVE: ro; kinds=%u other=%u unknown=%u spans=%u again=%u blank=%u freed=%u life_ms_max=%u "
        "life_ms_avg=%llu alloc_us_max=%u prep_us_max=%u copy_us_max=%u pinned=%u pinned_kib=%llu\n", kuc_ro_kinds,
        kuc_ro_other, kuc_ro_unknown, kuc_ro_spans, kuc_ro_again, kuc_ro_blank, kuc_ro_freed, kuc_ro_life_ms_max,
        (unsigned long long)(kuc_ro_freed ? kuc_ro_life_ms_sum / kuc_ro_freed : 0), kuc_ro_alloc_us_max,
        kuc_ro_prep_us_max, kuc_ro_copy_us_max, kuc_ro_pinned,
        (unsigned long long)kuc_ro_pinned_kib);  /* kebab 0082 */
'''),
(r'''        printf("KEBAB GPUSERVE: ro kind %u; tag=%u file=%u share=%u prot=%u/%u depth=%u imports=%u kib=%llu "
            "pages=%u zero_pages=%u blank=%u again=%u\n", n, c->kind.tag, c->kind.file, c->kind.share, c->kind.prot,
            c->kind.maxprot, c->kind.depth, c->imports, (unsigned long long)c->kib, c->pages, c->zero_pages,
            c->blank, c->again);
''',
r'''        printf("KEBAB GPUSERVE: ro kind %u; tag=%u file=%u share=%u prot=%u/%u depth=%u imports=%u kib=%llu "
            "pages=%u zero_pages=%u blank=%u again=%u pinned=%u\n", n, c->kind.tag, c->kind.file, c->kind.share,
            c->kind.prot, c->kind.maxprot, c->kind.depth, c->imports, (unsigned long long)c->kib, c->pages,
            c->zero_pages, c->blank, c->again, c->pinned);  /* kebab 0082 */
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
        if 'kebab 0082' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0081' not in text:
            raise SystemExit(f'{name}: 0081 first')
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
