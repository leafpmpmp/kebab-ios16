#!/usr/bin/env python3
"""What the CPU scaler reads and writes, as coarse colours (kebab 0085, stage 3 step 5b). Read-only: no GPU
command, no register; the scaler's copy is unchanged.

The cover sheet is black or dark navy while it moves, right at rest. Every boot SpringBoard copies a full-screen
picture (1125 x 2436 BGRA) through our CPU scaler (0031, 0032; KebabSoftwareScaler.cpp) to 282 x 609 and then
94 x 203: a heavy blur, as even as the moving sheet's navy. The scaler copies at once: it waits for no GPU work
still drawing the source and invalidates none of the CPU's caches over what the GPU wrote, which the
framebuffer's swap does since 0077 (kebab_gpu_surface_ready()). A copy made too early would be black (nothing
yet) or dark (partly drawn), and the sheet would show it until the next copy.

For every transfer, in a new line after the copy:
- the source's colour as the copy read it and the destination's as it wrote it: the mean of B, G, R and A over a
  grid of up to 64 x 64 pixels spread evenly over the whole image, and per mille of those samples empty (all
  zero) and opaque black; BGRA only (another format: samples=0);
- the GPU core's imports whose GPU writes the CPU's view may not show yet (kuc_dirty, read without a lock; a new
  extern "C" kebab_gpu_dirty_now() in KebabNativeA650Surface.h);
- the source looked at again 100 ms and 1 s after the copy, from a thread call holding its own reference to the
  surface (`KEBAB SCALER LATER`). The copy itself brought the source's lines into the CPU's caches, so a later
  look shows the GPU's drawing only once something has cleaned and invalidated them (the GPU core does when its
  import is freed): a later look that is bright where the copy was black proves the race; one still black does
  not rule it out. Up to 16 looks pending; more are dropped and counted.

The new code is in a new header, iokit/Kernel/arm/KebabScalerColour.h (host-tested with KSC_HOST).

usage: patch-kebab-scaler-colour.py XNU_TREE
"""
import sys
from pathlib import Path

SCALER = 'iokit/Kernel/arm/KebabSoftwareScaler.cpp'
SURFACE = 'iokit/Kernel/arm/KebabNativeA650Surface.h'
HEADER = 'iokit/Kernel/arm/KebabScalerColour.h'

HEADER_TEXT = r'''/*
 * kebab 0085 (stage 3 step 5b): what the CPU scaler reads and writes, as coarse colours.
 *
 * SpringBoard makes the cover sheet's moving backdrop by copying a full-screen picture (1125 x 2436 BGRA)
 * through the scaler (KebabSoftwareScaler.cpp), to 282 x 609 and then 94 x 203. The scaler copies at once:
 * it waits for no GPU work still drawing the source and invalidates none of the CPU's caches over what the
 * GPU wrote (kebab_gpu_surface_ready() does both, for the framebuffer's swap since 0077). A copy made too
 * early would be black or dark, and the sheet would show it until the next copy.
 *
 * Read-only: no GPU command, no register; the copy is unchanged. For every transfer:
 *  - the source's colour as the copy read it and the destination's as it wrote it: the mean of B, G, R and A
 *    over a grid of up to KSC_COLOUR_GRID x KSC_COLOUR_GRID pixels spread evenly over the whole image, and per
 *    mille of those samples empty (all zero) and opaque black; BGRA only (another format: no samples);
 *  - the GPU core's imports whose GPU writes the CPU's view may not show yet (kuc_dirty, no lock);
 *  - the source looked at again 100 ms and 1 s later, from a thread call holding its own reference to the
 *    surface. The copy brought the source's lines into the CPU's caches, so a later look shows the GPU's
 *    drawing only once something cleaned and invalidated them (the GPU core does when its import is freed).
 *    Up to KSC_LATER_SLOTS looks pending; more are dropped and counted.
 * Included once, by KebabSoftwareScaler.cpp, after KebabScalerCore.h and KebabSurface.h. KSC_HOST: the host
 * test brings its own ksc_later_look() and stand-ins for the kernel's calls.
 */
#ifndef _KEBAB_SCALER_COLOUR_H
#define _KEBAB_SCALER_COLOUR_H

struct ksc_colour {
    uint32_t n;                         /* samples; 0: not looked at (not BGRA, or not mapped) */
    uint32_t b, g, r, a;                /* means, 0-255 */
    uint32_t zero, black;               /* per mille of the samples: all four bytes zero; B=G=R=0 and A=255 */
};
enum { KSC_COLOUR_GRID = 64, KSC_LATER_SLOTS = 16 };

/* The image's colour from its pixels at `base` (its offset added here); the caller has checked its extent */
static void
ksc_colour_of(const struct ksc_image *im, const uint8_t *base, struct ksc_colour *c)
{
    memset(c, 0, sizeof(*c));
    if (im->format != KSC_BGRA || im->bpe != 4 || !im->width || !im->height) {
        return;
    }
    const uint32_t gx = im->width < KSC_COLOUR_GRID ? im->width : (uint32_t)KSC_COLOUR_GRID;
    const uint32_t gy = im->height < KSC_COLOUR_GRID ? im->height : (uint32_t)KSC_COLOUR_GRID;
    uint64_t sum[4] = {};
    uint32_t zero = 0, black = 0;
    for (uint32_t j = 0; j < gy; j++) {
        const uint64_t y = ((uint64_t)j * 2 + 1) * im->height / ((uint64_t)gy * 2);
        for (uint32_t i = 0; i < gx; i++) {
            const uint64_t x = ((uint64_t)i * 2 + 1) * im->width / ((uint64_t)gx * 2);
            const uint8_t *p = base + im->offset + y * im->stride + x * 4;
            for (unsigned ch = 0; ch < 4; ch++) {
                sum[ch] += p[ch];
            }
            zero += (p[0] | p[1] | p[2] | p[3]) == 0 ? 1 : 0;
            black += (p[0] | p[1] | p[2]) == 0 && p[3] == 255 ? 1 : 0;
        }
    }
    const uint32_t n = gx * gy;
    c->n = n;
    c->b = (uint32_t)(sum[0] / n);
    c->g = (uint32_t)(sum[1] / n);
    c->r = (uint32_t)(sum[2] / n);
    c->a = (uint32_t)(sum[3] / n);
    c->zero = (uint32_t)((uint64_t)zero * 1000 / n);
    c->black = (uint32_t)((uint64_t)black * 1000 / n);
}

#ifndef KSC_HOST
extern "C" uint32_t kebab_gpu_dirty_now(void);  /* KebabNativeA650Surface.h */
#endif

static uint64_t ksc_transfers;                  /* every transfer's number, from 1 */

/* One transfer's line: what it read and what it wrote */
static void
ksc_colour_report(uint64_t seq, uint32_t sid, const struct ksc_image *si, const struct ksc_colour *sc, uint32_t did,
    const struct ksc_image *di, const struct ksc_colour *dc, uint32_t dirty)
{
    IOLog("KEBAB SCALER COLOUR: n=%llu src=%u %ux%u bgra=%u,%u,%u,%u zero=%u black=%u dst=%u %ux%u bgra=%u,%u,%u,%u "
        "zero=%u black=%u samples=%u/%u dirty=%u\n", (unsigned long long)seq, sid, si->width, si->height, sc->b,
        sc->g, sc->r, sc->a, sc->zero, sc->black, did, di->width, di->height, dc->b, dc->g, dc->r, dc->a, dc->zero,
        dc->black, sc->n, dc->n, dirty);
}

struct ksc_later {
    KebabSurface *surface;              /* its own reference; null: a free slot */
    struct ksc_image image;
    uint64_t due, seq;
    uint32_t id, after_ms;
};
static struct ksc_later ksc_later_slot[KSC_LATER_SLOTS];
static IOLock *ksc_later_lock;
static thread_call_t ksc_later_call;
static uint32_t ksc_later_dropped;

#ifdef KSC_HOST
static uint32_t ksc_later_look(KebabSurface *s, const struct ksc_image *im, struct ksc_colour *c);
#else
/* The surface's colour now, through a mapping of its own; 1 if it could be mapped */
static uint32_t
ksc_later_look(KebabSurface *s, const struct ksc_image *im, struct ksc_colour *c)
{
    memset(c, 0, sizeof(*c));
    IOMemoryMap *m = s->memory ? s->memory->createMappingInTask(kernel_task, 0,
        kIOMapAnywhere | kIOMapReadOnly | s->mapCache) : NULL;
    const bool ok = m && m->getVirtualAddress() && m->getLength() >= im->memory_length;
    if (ok) {
        ksc_colour_of(im, (const uint8_t *)(uintptr_t)m->getVirtualAddress(), c);
    }
    OSSafeReleaseNULL(m);
    return ok ? 1 : 0;
}
#endif

/* Under ksc_later_lock: the thread call armed for the earliest pending look */
static void
ksc_later_arm(void)
{
    uint64_t first = UINT64_MAX;
    for (unsigned i = 0; i < KSC_LATER_SLOTS; i++) {
        if (ksc_later_slot[i].surface && ksc_later_slot[i].due < first) {
            first = ksc_later_slot[i].due;
        }
    }
    if (first != UINT64_MAX) {
        thread_call_enter_delayed(ksc_later_call, first);
    }
}

/* After a transfer: its source to be looked at again 100 ms and 1 s later */
static void
ksc_later_add(KebabSurface *s, const struct ksc_image *im, uint32_t id, uint64_t seq)
{
    static const uint32_t after_ms[2] = {100, 1000};
    if (!ksc_later_lock || !ksc_later_call) {
        return;
    }
    IOLockLock(ksc_later_lock);
    for (unsigned k = 0; k < 2; k++) {
        unsigned i = 0;
        while (i < KSC_LATER_SLOTS && ksc_later_slot[i].surface) {
            i++;
        }
        if (i == KSC_LATER_SLOTS) {
            ++ksc_later_dropped;
            continue;
        }
        struct ksc_later *l = &ksc_later_slot[i];
        s->retain();
        l->surface = s;
        l->image = *im;
        l->seq = seq;
        l->id = id;
        l->after_ms = after_ms[k];
        clock_interval_to_deadline(after_ms[k], kMillisecondScale, &l->due);
    }
    ksc_later_arm();
    IOLockUnlock(ksc_later_lock);
}

/* The thread call: the looks now due, outside the lock; then armed again for the rest */
static void
ksc_later_run(thread_call_param_t, thread_call_param_t)
{
    struct ksc_later due[KSC_LATER_SLOTS];
    unsigned n = 0;
    const uint64_t now = mach_absolute_time();
    IOLockLock(ksc_later_lock);
    for (unsigned i = 0; i < KSC_LATER_SLOTS; i++) {
        if (ksc_later_slot[i].surface && ksc_later_slot[i].due <= now) {
            due[n++] = ksc_later_slot[i];
            memset(&ksc_later_slot[i], 0, sizeof(ksc_later_slot[i]));
        }
    }
    const uint32_t dropped = ksc_later_dropped;
    IOLockUnlock(ksc_later_lock);
    for (unsigned k = 0; k < n; k++) {
        struct ksc_colour c;
        const uint32_t mapped = ksc_later_look(due[k].surface, &due[k].image, &c);
        IOLog("KEBAB SCALER LATER: n=%llu src=%u after_ms=%u mapped=%u bgra=%u,%u,%u,%u zero=%u black=%u samples=%u "
            "dirty=%u dropped=%u\n", (unsigned long long)due[k].seq, due[k].id, due[k].after_ms, mapped, c.b, c.g, c.r,
            c.a, c.zero, c.black, c.n, kebab_gpu_dirty_now(), dropped);
        due[k].surface->release();
    }
    IOLockLock(ksc_later_lock);
    ksc_later_arm();
    IOLockUnlock(ksc_later_lock);
}

/* From the scaler's start: the lock and the thread call (none: no later looks) */
static void
ksc_later_init(void)
{
    if (!ksc_later_lock) {
        ksc_later_lock = IOLockAlloc();
    }
    if (ksc_later_lock && !ksc_later_call) {
        ksc_later_call = thread_call_allocate(ksc_later_run, NULL);
    }
}

#endif /* _KEBAB_SCALER_COLOUR_H */
'''

SCALER_EDITS = [
(r'''#include "KebabScalerCore.h"
extern "C" int kebab_scaler_start(IOService *provider);
''',
r'''#include "KebabScalerCore.h"
#include <kern/thread_call.h>
#include "KebabScalerColour.h"             /* kebab 0085 */
extern "C" int kebab_scaler_start(IOService *provider);
'''),
(r'''    IOLog("KEBAB SCALER: CPU BGRA8/w40a/w30r copy/scale registered, no GPU/compressed/HDR display capability\n");
    registerService();return true;
''',
r'''    ksc_later_init();                       /* kebab 0085 */
    IOLog("KEBAB SCALER: CPU BGRA8/w40a/w30r copy/scale registered, no GPU/compressed/HDR display capability\n");
    registerService();return true;
'''),
(r'''    if(fCompleted<2)ksc_report_storage(&si,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),"source");
    ksc_run(&plan,&si,&di,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),(uint8_t *)(uintptr_t)dm->getVirtualAddress());
    if(fCompleted<2)ksc_report_storage(&di,(const uint8_t *)(uintptr_t)dm->getVirtualAddress(),"destination");
    OSMemoryBarrier();
    kebab_surface_did_write(d);
''',
r'''    if(fCompleted<2)ksc_report_storage(&si,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),"source");
    {   /* kebab 0085: the source as the copy reads it */
        struct ksc_colour sc,dc;const uint32_t dirty=kebab_gpu_dirty_now();
        ksc_colour_of(&si,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),&sc);
        ksc_run(&plan,&si,&di,(const uint8_t *)(uintptr_t)sm->getVirtualAddress(),(uint8_t *)(uintptr_t)dm->getVirtualAddress());
        ksc_colour_of(&di,(const uint8_t *)(uintptr_t)dm->getVirtualAddress(),&dc);
        const uint64_t seq=__atomic_add_fetch(&ksc_transfers,1,__ATOMIC_RELAXED);
        ksc_colour_report(seq,ksc_u32(q),&si,&sc,ksc_u32(q+4),&di,&dc,dirty);
        ksc_later_add(s,&si,ksc_u32(q),seq);
    }
    if(fCompleted<2)ksc_report_storage(&di,(const uint8_t *)(uintptr_t)dm->getVirtualAddress(),"destination");
    OSMemoryBarrier();
    kebab_surface_did_write(d);
'''),
]

SURFACE_EDITS = [
(r'''extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    kebab_gpu_surface_note *note);
''',
r'''/* kebab 0085: the imports whose GPU writes the CPU's view may not show yet, now; no lock (for the scaler's log) */
extern "C" uint32_t kebab_gpu_dirty_now(void);
extern "C" uint32_t
kebab_gpu_dirty_now(void)
{
    return __atomic_load_n(&kuc_dirty, __ATOMIC_ACQUIRE);
}

extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    kebab_gpu_surface_note *note);
'''),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    header = tree / HEADER
    if header.exists():
        raise SystemExit(f'{HEADER}: already there')
    texts = {}
    for name, edits in ((SCALER, SCALER_EDITS), (SURFACE, SURFACE_EDITS)):
        text = (tree / name).read_text()
        if 'kebab 0085' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    if 'kebab_gpu_surface_ready' not in texts[SURFACE] or 'static uint32_t kuc_dirty;' not in (
            tree / 'iokit/Kernel/arm/KebabNativeA650Client.h').read_text():
        raise SystemExit('0070 and 0077 first')
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    header.write_text(HEADER_TEXT)
    print('created', header)


if __name__ == '__main__':
    main()
