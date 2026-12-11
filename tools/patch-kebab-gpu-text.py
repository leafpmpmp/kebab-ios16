#!/usr/bin/env python3
"""The plug-in's report lines in console ACCEL? (kebab 0073, stage 3 step 5; on top of 0072).

houji's AdrenoMetal reports to the kernel in two ways besides its progress markers, and run 106 lost
both:
  - text as markers: 0x7fff (a line for its report2 row) or 0x7ffe (its report row), then 0x70cc for
    each character, at most 63. These filled the code table and the trails, so Turnip's line and the
    bridge's progress fell out of the middle. They are now decoded into lines instead.
  - the user test's summary, sent by SetMetadata on handle 1, which the connection never holds.
    houji's driver records the text before it checks the handle; ours refused it and kept nothing.
    A well-formed text on a handle the connection doesn't hold is now kept as a line, and still
    refused.

KebabGpuAccelOpens.h (plain data, host tested) keeps one cursor, as houji's driver does: a start ends
the line being built; a character from the process of the line being built is added to it; one from
any other process, or with no line being built, is kept as an ordinary marker and counted as stray
(the kern_return halves after 0x4f01 can be any value). A line ends at 63 characters or at the next
start. The first 8 lines are kept, then the last 8 in a ring; characters outside printable ASCII are
kept as '?'. The code table keeps 128 codes, up from 64 (run 106 had more than 64 without its
text). Nothing else changes: the same opens are refused, and no GPU access is added.

usage: patch-kebab-gpu-text.py XNU_TREE
"""
import sys
from pathlib import Path

OPENS = 'iokit/Kernel/arm/KebabGpuAccelOpens.h'
ACCEL = 'iokit/Kernel/arm/KebabNoAccelerator.cpp'
DECODER = 'iokit/Kernel/arm/KebabGpuAbiDecoder.h'
CLIENT = 'iokit/Kernel/arm/KebabNativeA650Client.h'

OPENS_EDITS = [
(''' *   - type 0x4147xxxx (any other with 0x4147 in the high half), a marker: counted per code (the low
 *     16 bits; the first 64 codes kept), and the first 64 and the last 64 kept in order with the
''',
''' *   - type 0x4147xxxx (any other with 0x4147 in the high half), a marker: counted per code (the low
 *     16 bits; the first 128 codes kept since kebab 0073), and the first 64 and the last 64 kept in order with the
'''),
('''    KGA_CODES = 64,
''',
'''    KGA_CODES = 128,                    /* kebab 0073: was 64; run 106 had more progress codes */
'''),
(''' *   - any other type: counted per type (the first 16 types kept), with the first opener's name.
 *
 * Plain data and inline functions only: no allocation, no lock (the caller holds its own), no
 * printing. Included by KebabNoAccelerator.cpp and by the host test.
 */
#include <stdint.h>
''',
''' *   - any other type: counted per type (the first 16 types kept), with the first opener's name.
 *
 * kebab 0073 (stage 3 step 5): the plug-in's report lines. houji's AdrenoMetal also sends text as
 * markers: 0x7fff (a line for its report2 row) or 0x7ffe (its report row), then 0x70cc for each
 * character, at most 63, a line going out whole within a process. They are decoded into lines here
 * instead of filling the code table and the trails (run 106 lost Turnip's line and the bridge's
 * progress that way). One cursor, as houji's driver keeps: a start ends the line being built; a
 * character from the process of the line being built is added to it; one from any other process, or
 * with no line being built, is kept as an ordinary marker and counted as stray (the kern_return
 * halves after 0x4f01 can be any value). A line ends at 63 characters or at the next start. The
 * SetMetadata text sent on a handle the connection doesn't hold (the user test's summary, on handle
 * 1: houji's driver records it before it checks the handle) is kept as a line of its own. The first
 * 8 lines are kept, then the last 8 in a ring. Characters outside printable ASCII are kept as '?'.
 *
 * Plain data and inline functions only: no allocation, no lock (the caller holds its own), no
 * printing. Included by KebabNoAccelerator.cpp and by the host test.
 */
#include <stdint.h>
'''),
('''enum { KGA_OPEN_CLIENT = 0, KGA_OPEN_MARKER = 1, KGA_OPEN_OTHER = 2 };
''',
'''enum { KGA_OPEN_CLIENT = 0, KGA_OPEN_MARKER = 1, KGA_OPEN_OTHER = 2 };
/* kebab 0073: text markers and lines */
enum {
    KGA_TEXT_CHAR = 0x70u,              /* the high byte of a character marker 0x70cc */
    KGA_TEXT_REPORT = 0x7ffeu,          /* a line starts, for houji's report row (its GPU7) */
    KGA_TEXT_REPORT2 = 0x7fffu,         /* a line starts, for its report2 row (its GPU8) */
    KGA_LINE_CHARS = 63,
    KGA_LINES = 8,
};
enum { KGA_LINE_NONE = 0, KGA_LINE_REPORT = 1, KGA_LINE_REPORT2 = 2, KGA_LINE_METADATA = 3 };
struct kga_line {
    uint64_t first_us, last_us;
    int32_t pid;
    uint32_t kind, chars;
    char text[KGA_LINE_CHARS + 1];
};
'''),
('''    struct kga_mark last[KGA_TRAIL];   /* a ring: last_next is the oldest once last_count is full */
};
''',
'''    struct kga_mark last[KGA_TRAIL];   /* a ring: last_next is the oldest once last_count is full */
    /* kebab 0073: the text markers and the lines they make; notes are SetMetadata's texts */
    uint64_t text_marks, text_stray, lines, notes, notes_cut;
    uint32_t first_lines, last_line_next;
    struct kga_line building;           /* kind KGA_LINE_NONE: no line being built */
    struct kga_line first_line[KGA_LINES];
    struct kga_line last_line[KGA_LINES];   /* a ring of the lines after the first KGA_LINES */
};
'''),
('''/* One open, recorded; returns its class. *new_kind is 1 for an other type seen the first time. */
static inline uint32_t
KGARecord(struct kga_opens *o, uint32_t type, int32_t pid, const char *name, uint64_t us, uint32_t *new_kind)
{
    const uint32_t kind = KGAClassify(type);
    *new_kind = 0;
    ++o->opens;
    if (kind == KGA_OPEN_CLIENT) {
        ++o->clients;
    } else if (kind == KGA_OPEN_MARKER) {
        KGAMarker(o, type & 0xffffu, pid, us);
    } else {
''',
'''/* kebab 0073: the plug-in's lines */
static inline char
KGAPrintable(uint32_t c)
{
    return c >= 0x20 && c < 0x7f ? (char)c : '?';
}

static inline uint32_t
KGAIsText(uint32_t code)
{
    return (code >> 8) == KGA_TEXT_CHAR || code == KGA_TEXT_REPORT || code == KGA_TEXT_REPORT2;
}

static inline void
KGALineDone(struct kga_opens *o, const struct kga_line *l)
{
    ++o->lines;
    if (o->first_lines < KGA_LINES) {
        o->first_line[o->first_lines++] = *l;
    } else {
        o->last_line[o->last_line_next] = *l;
        o->last_line_next = (o->last_line_next + 1) % KGA_LINES;
    }
}

static inline void
KGALineEnd(struct kga_opens *o)
{
    if (o->building.kind != KGA_LINE_NONE) {
        KGALineDone(o, &o->building);
        o->building.kind = KGA_LINE_NONE;
    }
}

/* A text marker; returns 0 for a character no line takes (the caller keeps it as an ordinary marker) */
static inline uint32_t
KGAText(struct kga_opens *o, uint32_t code, int32_t pid, uint64_t us)
{
    struct kga_line *b = &o->building;
    if (code == KGA_TEXT_REPORT || code == KGA_TEXT_REPORT2) {
        KGALineEnd(o);
        b->first_us = b->last_us = us;
        b->pid = pid;
        b->kind = code == KGA_TEXT_REPORT ? KGA_LINE_REPORT : KGA_LINE_REPORT2;
        b->chars = 0;
        b->text[0] = 0;
        ++o->text_marks;
        return 1;
    }
    if (b->kind == KGA_LINE_NONE || b->pid != pid) {
        ++o->text_stray;
        return 0;
    }
    b->text[b->chars++] = KGAPrintable(code & 0xffu);
    b->text[b->chars] = 0;
    b->last_us = us;
    ++o->text_marks;
    if (b->chars == KGA_LINE_CHARS) {
        KGALineEnd(o);
    }
    return 1;
}

/* SetMetadata's text on a handle the connection doesn't hold: a line of its own */
static inline void
KGANote(struct kga_opens *o, const uint8_t *text, uint32_t bytes, int32_t pid, uint64_t us)
{
    struct kga_line l = {};
    ++o->notes;
    if (bytes > KGA_LINE_CHARS) {
        ++o->notes_cut;
        bytes = KGA_LINE_CHARS;
    }
    while (l.chars < bytes && text[l.chars]) {
        l.text[l.chars] = KGAPrintable(text[l.chars]);
        ++l.chars;
    }
    l.text[l.chars] = 0;
    l.first_us = l.last_us = us;
    l.pid = pid;
    l.kind = KGA_LINE_METADATA;
    KGALineDone(o, &l);
}

/* The kept lines in order: the first KGA_LINES, then the ring's oldest to newest */
static inline uint32_t
KGALinesKept(const struct kga_opens *o)
{
    const uint64_t after = o->lines - o->first_lines;
    return o->first_lines + (after < KGA_LINES ? (uint32_t)after : (uint32_t)KGA_LINES);
}

static inline const struct kga_line *
KGALineAt(const struct kga_opens *o, uint32_t i)
{
    if (i < o->first_lines) {
        return &o->first_line[i];
    }
    const uint64_t after = o->lines - o->first_lines;
    const uint32_t oldest = after >= KGA_LINES ? o->last_line_next : 0;
    return &o->last_line[(oldest + i - o->first_lines) % KGA_LINES];
}

/* The i-th kept line's number since boot, from 1 */
static inline uint64_t
KGALineNumber(const struct kga_opens *o, uint32_t i)
{
    return i < o->first_lines ? (uint64_t)i + 1 : o->lines - (KGALinesKept(o) - i) + 1;
}

static inline const char *
KGALineKind(uint32_t kind)
{
    return kind == KGA_LINE_REPORT ? "report" : kind == KGA_LINE_REPORT2 ? "report2" :
           kind == KGA_LINE_METADATA ? "metadata" : "none";
}

/* One open, recorded; returns its class. *new_kind is 1 for an other type seen the first time. */
static inline uint32_t
KGARecord(struct kga_opens *o, uint32_t type, int32_t pid, const char *name, uint64_t us, uint32_t *new_kind)
{
    const uint32_t kind = KGAClassify(type);
    *new_kind = 0;
    ++o->opens;
    if (kind == KGA_OPEN_CLIENT) {
        ++o->clients;
    } else if (kind == KGA_OPEN_MARKER) {
        const uint32_t code = type & 0xffffu;
        if (KGAIsText(code) && KGAText(o, code, pid, us)) {   /* kebab 0073 */
            ++o->markers;
        } else {
            KGAMarker(o, code, pid, us);
        }
    } else {
'''),
]

ACCEL_EDITS = [
(''' * first open of each other type, and console ACCEL? prints the record. Nothing can be set on
 * AGXAccelerator's properties (setProperties is refused). */
''',
''' * first open of each other type, and console ACCEL? prints the record. Nothing can be set on
 * AGXAccelerator's properties (setProperties is refused). */
/* kebab 0073 (stage 3 step 5): ACCEL? also prints the plug-in's report lines, decoded from its text
 * markers and from SetMetadata's text on a handle the connection doesn't hold (KebabGpuAccelOpens.h;
 * the decoder hands those texts here through kebab_gpu_accel_note()). */
'''),
('''static void
KGAClient(int32_t error)
''',
'''/* kebab 0073: SetMetadata's text on a handle the connection doesn't hold (KebabGpuAbiDecoder.h), from
 * the caller's own thread */
extern "C" void kebab_gpu_accel_note(const uint8_t *text, uint32_t bytes);
extern "C" void
kebab_gpu_accel_note(const uint8_t *text, uint32_t bytes)
{
    const int32_t pid = proc_selfpid();
    const uint64_t now = KGANowUs();
    if (kga_lock && text) {
        IOSimpleLockLock(kga_lock);
        KGANote(&kga_record, text, bytes, pid, now);
        IOSimpleLockUnlock(kga_lock);
    }
}

static void
KGAClient(int32_t error)
'''),
('''            printf("KEBAB ACCEL: markers %s;%s\\n", pass ? "last" : "first", line);
        }
    }
''',
'''            printf("KEBAB ACCEL: markers %s;%s\\n", pass ? "last" : "first", line);
        }
    }
    /* kebab 0073: the plug-in's lines */
    printf("KEBAB ACCEL: text; marks=%llu stray=%llu lines=%llu notes=%llu notes_cut=%llu\\n", o->text_marks,
        o->text_stray, o->lines, o->notes, o->notes_cut);
    const uint32_t kept = KGALinesKept(o);
    for (uint32_t i = 0; i < kept; ++i) {
        const struct kga_line *l = KGALineAt(o, i);
        if (i == o->first_lines && KGALineNumber(o, i) > (uint64_t)i + 1) {
            printf("KEBAB ACCEL: lines %u-%llu not kept\\n", i + 1, KGALineNumber(o, i) - 1);
        }
        printf("KEBAB ACCEL: line %llu; %s pid=%d ms=%llu-%llu chars=%u: %s\\n", KGALineNumber(o, i),
            KGALineKind(l->kind), l->pid, l->first_us / 1000, l->last_us / 1000, l->chars, l->text);
    }
    if (o->building.kind != KGA_LINE_NONE) {
        printf("KEBAB ACCEL: line building; %s pid=%d ms=%llu-%llu chars=%u: %s\\n", KGALineKind(o->building.kind),
            o->building.pid, o->building.first_us / 1000, o->building.last_us / 1000, o->building.chars,
            o->building.text);
    }
'''),
]

DECODER_EDITS = [
('''    void (*lock)(void *lock);
    void (*unlock)(void *lock);
};
''',
'''    void (*lock)(void *lock);
    void (*unlock)(void *lock);
    /* kebab 0073: SetMetadata's text on a handle the connection doesn't hold, for the accelerator's
     * report (houji's user test sends its summary on handle 1); may be null */
    void (*note)(void *cookie, const uint8_t *text, uint32_t bytes);
};
'''),
('''        KGDEntry *e = KGDFind(c, m.handle);
        if (!e || m.bytes > KGA_METADATA_BYTES || m.reserved) {
            return kIOReturnBadArgument;
        }
        if (!e->meta && !(e->meta = (uint8_t *)k->zalloc(KGA_METADATA_BYTES))) {
''',
'''        KGDEntry *e = KGDFind(c, m.handle);
        if (!e || m.bytes > KGA_METADATA_BYTES || m.reserved) {
            if (!e && m.bytes <= KGA_METADATA_BYTES && !m.reserved && k->note) {
                k->note(k->cookie, m.text, m.bytes);     /* kebab 0073: kept as a report line, still refused */
            }
            return kIOReturnBadArgument;
        }
        if (!e->meta && !(e->meta = (uint8_t *)k->zalloc(KGA_METADATA_BYTES))) {
'''),
]

CLIENT_EDITS = [
('''static const KGDCore kuc_core = {nullptr, KUCOpenOp, KUCCloseOp, KUCAllocOp, KUCImportOp, KUCMapOp, KUCReleaseOp,
    KUCSubmitOp, KUCWaitOp, KUCNowOp, KUCStatusOp, KUCMemoryOp, KUCZalloc, KUCFreeMem, KUCLockNew, KUCLockFree,
    KUCLockOp, KUCUnlockOp};
''',
'''/* kebab 0073: SetMetadata's report text, kept by the accelerator for console ACCEL? (KebabNoAccelerator.cpp) */
#ifndef KGF_HOST
extern "C" void kebab_gpu_accel_note(const uint8_t *text, uint32_t bytes);
static void KUCNoteOp(void *, const uint8_t *text, uint32_t bytes) { kebab_gpu_accel_note(text, bytes); }
#else
static void KUCNoteOp(void *, const uint8_t *, uint32_t) {}
#endif

static const KGDCore kuc_core = {nullptr, KUCOpenOp, KUCCloseOp, KUCAllocOp, KUCImportOp, KUCMapOp, KUCReleaseOp,
    KUCSubmitOp, KUCWaitOp, KUCNowOp, KUCStatusOp, KUCMemoryOp, KUCZalloc, KUCFreeMem, KUCLockNew, KUCLockFree,
    KUCLockOp, KUCUnlockOp, KUCNoteOp};
'''),
]

EDITS = {OPENS: OPENS_EDITS, ACCEL: ACCEL_EDITS, DECODER: DECODER_EDITS, CLIENT: CLIENT_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0073' in text:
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
