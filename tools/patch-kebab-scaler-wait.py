#!/usr/bin/env python3
"""The CPU scaler waits for the GPU's writes to its source before it copies (kebab 0086, stage 3 step 5b).
No GPU command and no register: it waits only on fences of work already submitted, and cleans and invalidates
the source's pages, as the framebuffer's swap has since 0077.

Run 127 (0085's colours): after the owner chose a new wallpaper, SpringBoard took four new snapshots of it,
each 1125 x 2436 BGRA, and had our CPU scaler (0031, 0032; KebabSoftwareScaler.cpp) copy them to 282 x 609 and
94 x 203 for the cover sheet's moving backdrop. Each source was empty (every sample zero) when the scaler copied
it and had content 100 ms or 1 s later: the GPU drew the snapshot after the copy. On Apple's hardware the scaler
waits for the GPU's writes to a surface; ours copied at once. Its own writes do reach the GPU (an import's pages
are cleaned and invalidated before every submission); nothing waited for the GPU's writes to the source, and
nothing invalidated the CPU's cached view of them.

Now, before the copy, kebab_gpu_surface_ready() on the source (its memory, the scaler's kernel mapping of it,
the mapping's length) with a budget of KSC_GPU_WAIT_MS (200 ms):
- it returns at once while the GPU core is not serving or no import has GPU writes the CPU's view may not show;
- otherwise it finds the latest `written` fence of the imports with a page in the source, waits for it within
  the budget, then cleans and invalidates the source's whole 16 KiB pages, whatever the wait returned;
- whatever it returns, the scaler copies: a copy may be made before the GPU finished, never refused.
The flush goes through the scaler's read-only mapping: DC CIVAC needs only read permission.

A new line for every transfer, before its COLOUR line, with the same number:
  KEBAB SCALER WAIT: n= src= result= dirty=before,after looked= busy= imports= apart= fence= waited=W,USus
  stuck= flushed=F,USus marked= all=
(at most 240 bytes with 10-digit numbers; the kernel's printf cuts at 255)
(result: 0, or ETIMEDOUT 60, ENXIO 6, EBUSY 16, EAGAIN 35; imports: the dirty imports looked at, apart: those
with no page in the source, fence 0: none had one). The COLOUR line's dirty= is now the count after the wait.
The LATER looks stay: one with content where the copy was empty now means the render was not yet submitted
when SpringBoard asked.

struct kebab_gpu_surface_note moves from KebabNativeA650Surface.h to a new header, KebabGpuSurfaceNote.h, so
the scaler can read it without the GPU core's header. The scaler's part is a new header, KebabScalerWait.h
(host-tested with KSC_HOST).

usage: patch-kebab-scaler-wait.py XNU_TREE
"""
import sys
from pathlib import Path

ARM = 'iokit/Kernel/arm/'
SCALER = ARM + 'KebabSoftwareScaler.cpp'
SURFACE = ARM + 'KebabNativeA650Surface.h'
NOTE = ARM + 'KebabGpuSurfaceNote.h'
WAIT = ARM + 'KebabScalerWait.h'

NOTE_TEXT = r'''/*
 * kebab 0086: what kebab_gpu_surface_ready() (KebabNativeA650Surface.h, 0070) did for one surface, in its own
 * header so the CPU scaler (KebabScalerWait.h) can read it without the GPU core's header. The includer brings
 * the integer types.
 */
#ifndef KEBAB_GPU_SURFACE_NOTE_H
#define KEBAB_GPU_SURFACE_NOTE_H

struct kebab_gpu_surface_note {
    uint32_t looked, dirty, apart, waited, flushed, marked, all, stuck, busy;
    int32_t wait_error;
    uint64_t fence, walk_us, wait_us, flush_us;
};

extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    struct kebab_gpu_surface_note *note);

#endif /* KEBAB_GPU_SURFACE_NOTE_H */
'''

WAIT_TEXT = r'''/*
 * kebab 0086 (stage 3 step 5b): the CPU scaler waits for the GPU's writes to its source before it copies.
 *
 * Run 127: SpringBoard's snapshots of a new wallpaper were empty when the scaler copied them and had content
 * 100 ms later; the GPU drew them after the copy. Apple's scaler waits for a surface's GPU writes; ours copied
 * at once. Now kebab_gpu_surface_ready() runs on the source first, as for the framebuffer's swap (0077): it
 * waits within KSC_GPU_WAIT_MS for the latest fence of the GPU's writes to the source's pages, then cleans and
 * invalidates them. No GPU command, no register. Whatever it returns, the scaler copies.
 *
 * A line for every transfer (`KEBAB SCALER WAIT`), before its COLOUR line and with the same number.
 * Included once, by KebabSoftwareScaler.cpp, after KebabScalerColour.h. KSC_HOST: the host test brings
 * stand-ins for kebab_gpu_surface_ready(), kebab_gpu_dirty_now() and IOLog().
 */
#ifndef _KEBAB_SCALER_WAIT_H
#define _KEBAB_SCALER_WAIT_H

#include "KebabGpuSurfaceNote.h"

enum { KSC_GPU_WAIT_MS = 200 };

struct ksc_wait {
    int result;
    uint32_t dirty_before, dirty_after;     /* the GPU core's dirty imports (kuc_dirty, no lock) around the wait */
    struct kebab_gpu_surface_note note;
};

/* The source's GPU writes waited for and its pages made the CPU's view; the caller copies whatever this says */
static void
ksc_source_wait(void *memory, uintptr_t kernel, uint64_t bytes, struct ksc_wait *w)
{
    memset(w, 0, sizeof(*w));
    w->dirty_before = kebab_gpu_dirty_now();
    w->result = kebab_gpu_surface_ready(memory, kernel, bytes, (uint64_t)KSC_GPU_WAIT_MS * 1000000ull, &w->note);
    w->dirty_after = kebab_gpu_dirty_now();
}

static void
ksc_wait_report(uint64_t seq, uint32_t sid, const struct ksc_wait *w)
{
    const struct kebab_gpu_surface_note *n = &w->note;
    IOLog("KEBAB SCALER WAIT: n=%llu src=%u result=%d dirty=%u,%u looked=%u busy=%u imports=%u apart=%u fence=%llu "
        "waited=%u,%lluus stuck=%u flushed=%u,%lluus marked=%u all=%u\n", (unsigned long long)seq, sid,
        w->result, w->dirty_before, w->dirty_after, n->looked, n->busy, n->dirty, n->apart,
        (unsigned long long)n->fence, n->waited, (unsigned long long)n->wait_us, n->stuck, n->flushed,
        (unsigned long long)n->flush_us, n->marked, n->all);
}

#endif /* _KEBAB_SCALER_WAIT_H */
'''

SURFACE_EDITS = [
(r'''struct kebab_gpu_surface_note {
    uint32_t looked, dirty, apart, waited, flushed, marked, all, stuck, busy;
    int32_t wait_error;
    uint64_t fence, walk_us, wait_us, flush_us;
};
''',
r'''#include "KebabGpuSurfaceNote.h"     /* kebab 0086: struct kebab_gpu_surface_note, for the scaler too */
'''),
]

SCALER_EDITS = [
(r'''#include "KebabScalerColour.h"             /* kebab 0085 */
''',
r'''#include "KebabScalerColour.h"             /* kebab 0085 */
#include "KebabScalerWait.h"               /* kebab 0086 */
'''),
(r'''    {   /* kebab 0085: the source as the copy reads it */
        struct ksc_colour sc,dc;const uint32_t dirty=kebab_gpu_dirty_now();
        ksc_colour_of(&si,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),&sc);
        ksc_run(&plan,&si,&di,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),(uint8_t *)(uintptr_t)dm->getVirtualAddress());
        ksc_colour_of(&di,(const uint8_t *)(uintptr_t)dm->getVirtualAddress(),&dc);
        const uint64_t seq=__atomic_add_fetch(&ksc_transfers,1,__ATOMIC_RELAXED);
        ksc_colour_report(seq,ksc_u32(q),&si,&sc,ksc_u32(q+4),&di,&dc,dirty);
        ksc_later_add(s,&si,ksc_u32(q),seq);
    }
''',
r'''    {   /* kebab 0085: the source as the copy reads it; kebab 0086: once the GPU's writes to it are waited for */
        struct ksc_colour sc,dc;struct ksc_wait w;
        const uint64_t seq=__atomic_add_fetch(&ksc_transfers,1,__ATOMIC_RELAXED);
        ksc_source_wait(s->memory,(uintptr_t)sm->getVirtualAddress(),sm->getLength(),&w);
        ksc_colour_of(&si,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),&sc);
        ksc_run(&plan,&si,&di,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),(uint8_t *)(uintptr_t)dm->getVirtualAddress());
        ksc_colour_of(&di,(const uint8_t *)(uintptr_t)dm->getVirtualAddress(),&dc);
        ksc_wait_report(seq,ksc_u32(q),&w);
        ksc_colour_report(seq,ksc_u32(q),&si,&sc,ksc_u32(q+4),&di,&dc,w.dirty_after);
        ksc_later_add(s,&si,ksc_u32(q),seq);
    }
'''),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    for new in (NOTE, WAIT):
        if (tree / new).exists():
            raise SystemExit(f'{new}: already there')
    if not (tree / (ARM + 'KebabScalerColour.h')).exists():
        raise SystemExit('0085 first')
    texts = {}
    for name, edits in ((SURFACE, SURFACE_EDITS), (SCALER, SCALER_EDITS)):
        text = (tree / name).read_text()
        if 'kebab 0086' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    for name, text in ((NOTE, NOTE_TEXT), (WAIT, WAIT_TEXT)):
        (tree / name).write_text(text)
        print('created', tree / name)


if __name__ == '__main__':
    main()
