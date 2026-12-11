#!/usr/bin/env python3
"""Memory its task may only read is imported for the GPU to read, and every map of it is read-only (kebab 0079,
stage 3 step 5b; on top of 0078).

Run 112's black cover sheet: while the sheet moves it is black, its buttons drawn. 0078 counted why imports fail.
Run 113: 96 BoImport refusals while the owner pulled the sheet down about 5 times, every one the same:
prepare(kIODirectionInOut) failed with 0x2 (KERN_PROTECTION_FAILURE), and the same pages prepared for the
device's reads alone (kIODirectionOut). The plug-in's no-copy buffers over memory the task may only read (most
likely image data mapped read-only) could not be imported, so what they hold never reached the GPU.

Now such an import is kept: its pages prepared for the device's reads (completed the same way when it is freed),
and the object marked read-only. A map of it asking for writing is made read-only and counted: houji's Turnip
maps every host import read-write (tu_knl_darwin.cc), and the GPU must never write memory its process cannot
write. A GPU write there faults (the SMMU's permission check) instead. Nothing else changes for such an object:
like every mapped import its pages are cleaned and invalidated before each submission, and as an import not
mapped writable it is never counted as written by the GPU, so the swap's wait and the flushes after waits pass
it by.

ACCEL?'s imports line: `readonly` counts the read-only imports kept (0078 counted the ones refused), and
`ro_maps` the maps made read-only:
KEBAB GPUSERVE: imports; early= early_errno= nodesc= unprepared= prepare_rc= readonly= badpa= ro_maps=

usage: patch-kebab-gpu-readonly-import.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'
SERVE = 'iokit/Kernel/arm/KebabNativeA650Serve.h'

CLIENT_EDITS = [
(r'''    uint64_t written, seen;             /* kebab 0070: the last submission with it mapped writable; the CPU's
                                         * view known to show what the GPU wrote up to this fence */
};
''',
r'''    uint64_t written, seen;             /* kebab 0070: the last submission with it mapped writable; the CPU's
                                         * view known to show what the GPU wrote up to this fence */
    uint32_t read_only;                 /* kebab 0079: an import its task may only read: prepared for the
                                         * device's reads alone, every map of it read-only */
};
'''),
(r'''static uint32_t kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
    kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa;
''',
r'''static uint32_t kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
    kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa;
/* kebab 0079: kuc_import_readonly now counts the read-only imports kept; the maps asking for writing made
 * read-only */
static uint32_t kuc_import_ro_maps;
'''),
(r'''    kuc_import_prepare_rc = kuc_import_readonly = kuc_import_badpa = 0;
''',
r'''    kuc_import_prepare_rc = kuc_import_readonly = kuc_import_badpa = 0;
    kuc_import_ro_maps = 0;             /* kebab 0079 */
'''),
(r'''    const IOReturn prepared = m->prepare(kIODirectionInOut);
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
''',
r'''    const IOReturn prepared = m->prepare(kIODirectionInOut);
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
'''),
(r'''        if (b->prepared) {
            m->complete(kIODirectionInOut);
        }
''',
r'''        if (b->prepared) {
            m->complete(b->read_only ? kIODirectionOut : kIODirectionInOut);    /* kebab 0079: as prepared */
        }
'''),
(r'''    if (!error) {
        const uint64_t attrs = KGAttrs(KG_READ | (writable ? KG_WRITE : 0) | KG_EXEC);
''',
r'''    if (!error) {
        if (b->read_only && writable) {
            writable = 0;               /* kebab 0079: the GPU never writes what its task may only read */
            ++kuc_import_ro_maps;
        }
        const uint64_t attrs = KGAttrs(KG_READ | (writable ? KG_WRITE : 0) | KG_EXEC);
'''),
]

SERVE_EDITS = [
(r'''    printf("KEBAB GPUSERVE: imports; early=%u early_errno=%u nodesc=%u unprepared=%u prepare_rc=%#x readonly=%u "
        "badpa=%u\n", kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
        kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa);
''',
r'''    printf("KEBAB GPUSERVE: imports; early=%u early_errno=%u nodesc=%u unprepared=%u prepare_rc=%#x readonly=%u "
        "badpa=%u ro_maps=%u\n", kuc_import_early, kuc_import_early_errno, kuc_import_nodesc, kuc_import_unprepared,
        kuc_import_prepare_rc, kuc_import_readonly, kuc_import_badpa, kuc_import_ro_maps);   /* kebab 0079 */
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
        if 'kebab 0079' in text:
            raise SystemExit(f'{name}: already patched')
        if 'kebab 0078' not in text:
            raise SystemExit(f'{name}: 0078 first')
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
