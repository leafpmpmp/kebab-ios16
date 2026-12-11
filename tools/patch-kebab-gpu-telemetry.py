#!/usr/bin/env python3
"""The plug-in's telemetry table and the user client's refusals in console ACCEL? (kebab 0074, stage 3
step 5b; on top of 0073).

Run 108b published the device: backboardd composited with Metal, about 0.5 frames a second on the home
screen, and after the App Library its runtime reported DeviceLost on every surface import, while our
core saw no fault, hang or recovery. Two things to know were missing:
  - houji's AdrenoMetal resends its telemetry table every 6 s as markers: 0xc000|row starts a row
    (48 rows at most), 0x8000|(a<<7)|b adds two characters (b 0 for none), rows at most 90
    characters. It holds where the time goes (pipeline making, the shader cache, commit to
    completion, the GPU's span, the waits) and what failed (the first and last error texts, the
    runtime's last warning). Kept as markers, about 2,200 every 6 s filled the code table and the
    trails and were lost. They are now decoded into the table instead.
  - Turnip takes any reply of ours other than success, a timeout or busy as the device lost. Which
    call we refused, and with what, was not kept. The serving user client (AGXDeviceUserClient) now
    records each refusal it returns to its process: per method and result, counted, with the first
    and last time and the first pid. Timeouts are only counted (Turnip waits in 1 ms slices). The
    boot self-tests' deliberate refusals go through the same decoder but not through this client,
    so they are not recorded.

KebabGpuAccelOpens.h (plain data, host tested) keeps one table being built and the last finished one.
A row start from 0 to 47 is the table's; one beyond (a kern_return half such as 0xe000 after 0x4f01)
is kept as an ordinary marker, as is a pair with no row of the same process being built. Row 0, a
row lower than the one being built, or another process's row starts a new table; the one being built
becomes the finished table if it began at row 0, otherwise it is counted as dropped. Characters outside printable ASCII are kept as '?', and past 90 a row is cut. Nothing
else changes: the same opens are refused, and no GPU access is added.

usage: patch-kebab-gpu-telemetry.py XNU_TREE
"""
import sys
from pathlib import Path

OPENS = 'iokit/Kernel/arm/KebabGpuAccelOpens.h'
ACCEL = 'iokit/Kernel/arm/KebabNoAccelerator.cpp'
USER = 'iokit/Kernel/arm/KebabGpuUserClient.h'

OPENS_EDITS = [
(''' * 8 lines are kept, then the last 8 in a ring. Characters outside printable ASCII are kept as '?'.
 *
''',
''' * 8 lines are kept, then the last 8 in a ring. Characters outside printable ASCII are kept as '?'.
 *
 * kebab 0074 (stage 3 step 5b): the plug-in's telemetry table and the user client's refusals. Once it
 * publishes, houji's AdrenoMetal resends a table every 6 s as markers: 0xc000|row starts a row (48
 * rows at most), 0x8000|(a<<7)|b adds two characters (b 0 for none), rows at most 90 characters.
 * One table is kept being built and the last finished one. A row start from 0 to 47 is the table's;
 * one beyond (a kern_return half such as 0xe000) is an ordinary marker, as is a pair with no row of
 * the same process being built. Row 0, a row lower than the one being built, or another process's
 * row starts a new table: the one being built becomes the finished table if it began at row 0,
 * otherwise it is counted as dropped. Past 90 characters a row is cut. The
 * serving user client's refusals (KebabGpuUserClient.h): per method and result, counted, with the
 * first and last time and the first pid, the first 16 kinds kept; timeouts only counted.
 *
'''),
('''enum { KGA_LINE_NONE = 0, KGA_LINE_REPORT = 1, KGA_LINE_REPORT2 = 2, KGA_LINE_METADATA = 3 };
struct kga_line {
    uint64_t first_us, last_us;
    int32_t pid;
    uint32_t kind, chars;
    char text[KGA_LINE_CHARS + 1];
};
''',
'''enum { KGA_LINE_NONE = 0, KGA_LINE_REPORT = 1, KGA_LINE_REPORT2 = 2, KGA_LINE_METADATA = 3 };
struct kga_line {
    uint64_t first_us, last_us;
    int32_t pid;
    uint32_t kind, chars;
    char text[KGA_LINE_CHARS + 1];
};
/* kebab 0074: the telemetry table, and the user client's refusals */
enum {
    KGA_TABLE_PAIR = 0x8000u,           /* 0x8000|(a<<7)|b: two characters, b 0 for none */
    KGA_TABLE_ROW = 0xc000u,            /* 0xc000|row: a row starts */
    KGA_TABLE_ROWS = 48,
    KGA_TABLE_CHARS = 90,
    KGA_REFUSALS = 16,
    KGA_REFUSAL_CPU_MAP = 0x100u,       /* clientMemoryForType()'s refusal, not a method */
};
struct kga_table {
    uint64_t first_us, last_us;
    int32_t pid;
    uint32_t from, rows, row;           /* rows 0: no table; else the first row seen, the highest + 1, the row added to */
    uint8_t chars[KGA_TABLE_ROWS];
    char text[KGA_TABLE_ROWS][KGA_TABLE_CHARS + 1];
};
struct kga_refusal {
    uint32_t method, result, count;
    int32_t first_pid;
    uint64_t first_us, last_us;
};
'''),
('''    struct kga_line first_line[KGA_LINES];
    struct kga_line last_line[KGA_LINES];   /* a ring of the lines after the first KGA_LINES */
};
''',
'''    struct kga_line first_line[KGA_LINES];
    struct kga_line last_line[KGA_LINES];   /* a ring of the lines after the first KGA_LINES */
    /* kebab 0074: the telemetry table being built and the last finished one; the client's refusals */
    uint64_t table_marks, table_stray, table_cut, tables, tables_dropped;
    struct kga_table table, table_done;
    uint64_t refusals, refusals_full, timeouts;
    uint32_t refusal_kinds;
    struct kga_refusal refusal[KGA_REFUSALS];
};
'''),
('''/* One open, recorded; returns its class. *new_kind is 1 for an other type seen the first time. */
''',
'''/* kebab 0074: the telemetry table */
static inline uint32_t
KGAIsTable(uint32_t code)
{
    return code >= KGA_TABLE_PAIR && code <= 0xffffu;
}

static inline void
KGATableStart(struct kga_opens *o, int32_t pid, uint32_t row, uint64_t us)
{
    struct kga_table *t = &o->table;
    if (t->rows) {
        if (t->from == 0) {
            o->table_done = *t;
            ++o->tables;
        } else {
            ++o->tables_dropped;
        }
    }
    t->first_us = t->last_us = us;
    t->pid = pid;
    t->from = row;
    t->rows = 0;
    t->row = row;
    for (uint32_t i = 0; i < KGA_TABLE_ROWS; ++i) {
        t->chars[i] = 0;
        t->text[i][0] = 0;
    }
}

/* A telemetry marker; returns 0 for one no table takes (the caller keeps it as an ordinary marker) */
static inline uint32_t
KGATable(struct kga_opens *o, uint32_t code, int32_t pid, uint64_t us)
{
    struct kga_table *t = &o->table;
    if (code >= KGA_TABLE_ROW) {
        const uint32_t row = code & 0x3fffu;
        if (row >= KGA_TABLE_ROWS) {
            ++o->table_stray;
            return 0;
        }
        if (!t->rows || row == 0 || row < t->row || t->pid != pid) {
            KGATableStart(o, pid, row, us);
        }
        t->row = row;
        if (row + 1 > t->rows) {
            t->rows = row + 1;
        }
        t->chars[row] = 0;
        t->text[row][0] = 0;
        t->last_us = us;
        ++o->table_marks;
        return 1;
    }
    if (!t->rows || t->pid != pid) {
        ++o->table_stray;
        return 0;
    }
    char *s = t->text[t->row];
    uint32_t n = t->chars[t->row];
    const uint32_t two[2] = { (code >> 7) & 0x7fu, code & 0x7fu };
    for (uint32_t i = 0; i < 2; ++i) {
        if (!two[i]) {
            continue;
        }
        if (n < KGA_TABLE_CHARS) {
            s[n++] = KGAPrintable(two[i]);
        } else {
            ++o->table_cut;
        }
    }
    s[n] = 0;
    t->chars[t->row] = (uint8_t)n;
    t->last_us = us;
    ++o->table_marks;
    return 1;
}

/* kebab 0074: a refusal the serving user client returned to its process (timeouts only counted) */
static inline void
KGARefusal(struct kga_opens *o, uint32_t method, uint32_t result, int32_t pid, uint64_t us)
{
    if (result == 0xe00002d6u) {        /* kIOReturnTimeout */
        ++o->timeouts;
        return;
    }
    ++o->refusals;
    uint32_t i = 0;
    while (i < o->refusal_kinds && (o->refusal[i].method != method || o->refusal[i].result != result)) {
        ++i;
    }
    if (i < o->refusal_kinds) {
        ++o->refusal[i].count;
        o->refusal[i].last_us = us;
    } else if (o->refusal_kinds < KGA_REFUSALS) {
        struct kga_refusal *r = &o->refusal[o->refusal_kinds++];
        r->method = method;
        r->result = result;
        r->count = 1;
        r->first_pid = pid;
        r->first_us = r->last_us = us;
    } else {
        ++o->refusals_full;
    }
}

/* One open, recorded; returns its class. *new_kind is 1 for an other type seen the first time. */
'''),
('''        if (KGAIsText(code) && KGAText(o, code, pid, us)) {   /* kebab 0073 */
            ++o->markers;
        } else {
''',
'''        if (KGAIsText(code) && KGAText(o, code, pid, us)) {   /* kebab 0073 */
            ++o->markers;
        } else if (KGAIsTable(code) && KGATable(o, code, pid, us)) {   /* kebab 0074 */
            ++o->markers;
        } else {
'''),
]

ACCEL_EDITS = [
('''static void
KGAClient(int32_t error)
{
''',
'''/* kebab 0074: a refusal the serving user client (KebabGpuUserClient.h) returned, from the caller's thread */
extern "C" void kebab_gpu_accel_refusal(uint32_t method, uint32_t result);
extern "C" void
kebab_gpu_accel_refusal(uint32_t method, uint32_t result)
{
    const int32_t pid = proc_selfpid();
    const uint64_t now = KGANowUs();
    if (kga_lock) {
        IOSimpleLockLock(kga_lock);
        KGARefusal(&kga_record, method, result, pid, now);
        IOSimpleLockUnlock(kga_lock);
    }
}

static void
KGAClient(int32_t error)
{
'''),
('''    if (o->building.kind != KGA_LINE_NONE) {
        printf("KEBAB ACCEL: line building; %s pid=%d ms=%llu-%llu chars=%u: %s\\n", KGALineKind(o->building.kind),
            o->building.pid, o->building.first_us / 1000, o->building.last_us / 1000, o->building.chars,
            o->building.text);
    }
''',
'''    if (o->building.kind != KGA_LINE_NONE) {
        printf("KEBAB ACCEL: line building; %s pid=%d ms=%llu-%llu chars=%u: %s\\n", KGALineKind(o->building.kind),
            o->building.pid, o->building.first_us / 1000, o->building.last_us / 1000, o->building.chars,
            o->building.text);
    }
    /* kebab 0074: the serving user client's refusals, and the plug-in's last finished telemetry table */
    printf("KEBAB ACCEL: refusals; count=%llu kinds=%u full=%llu timeouts=%llu\\n", o->refusals, o->refusal_kinds,
        o->refusals_full, o->timeouts);
    for (uint32_t i = 0; i < o->refusal_kinds; ++i) {
        const struct kga_refusal *r = &o->refusal[i];
        printf("KEBAB ACCEL: refusal; method=%u result=%#x count=%u first=%d ms=%llu-%llu\\n", r->method, r->result,
            r->count, r->first_pid, r->first_us / 1000, r->last_us / 1000);
    }
    printf("KEBAB ACCEL: table; marks=%llu stray=%llu cut=%llu tables=%llu dropped=%llu\\n", o->table_marks,
        o->table_stray, o->table_cut, o->tables, o->tables_dropped);
    const struct kga_table *t = o->tables ? &o->table_done : &o->table;
    if (t->rows) {
        printf("KEBAB ACCEL: table %s; pid=%d ms=%llu-%llu rows=%u-%u\\n", o->tables ? "finished" : "building", t->pid,
            t->first_us / 1000, t->last_us / 1000, t->from, t->rows - 1);
        for (uint32_t r = t->from; r < t->rows; ++r) {
            printf("KEBAB ACCEL: row %u: %s\\n", r, t->text[r]);
        }
    }
    if (o->tables && o->table.rows) {
        printf("KEBAB ACCEL: table building; pid=%d ms=%llu-%llu rows=%u-%u\\n", o->table.pid,
            o->table.first_us / 1000, o->table.last_us / 1000, o->table.from, o->table.rows - 1);
    }
'''),
]

USER_EDITS = [
(''' * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h.
 */
''',
''' * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h.
 *
 * kebab 0074: every refusal this client returns to its process (any result but success) goes to the
 * accelerator's record for console ACCEL? (KebabNoAccelerator.cpp): Turnip takes any reply other than
 * success, a timeout or busy as the device lost. A map clientMemoryForType() refuses is recorded as
 * method 0x100.
 */
'''),
('''OSDefineMetaClassAndStructors(AGXDeviceUserClient, IOUserClient);
''',
'''OSDefineMetaClassAndStructors(AGXDeviceUserClient, IOUserClient);

extern "C" void kebab_gpu_accel_refusal(uint32_t method, uint32_t result);   /* kebab 0074 */
'''),
('''	return KGDCall(fConnection, selector, args->structureInput, args->structureInputSize, args->structureOutput,
	           args->structureOutputSize);
}
''',
'''	const IOReturn result = KGDCall(fConnection, selector, args->structureInput, args->structureInputSize,
	    args->structureOutput, args->structureOutputSize);
	if (result != kIOReturnSuccess) {
		/* kebab 0074: the method the decoder ran: the tunnel's, or the selector */
		uint32_t head[2] = {};
		uint32_t method = selector;
		if (args->structureInput && args->structureInputSize >= sizeof(head)) {
			memcpy(head, args->structureInput, sizeof(head));
			if (head[0] == KGA_TUNNEL_MAGIC) {
				method = head[1];
			}
		}
		kebab_gpu_accel_refusal(method, (uint32_t)result);
	}
	return result;
}
'''),
('''	auto *m = (IOMemoryDescriptor *)KGDMemoryForToken(fConnection, type);     /* retained */
	if (!m) {
		return kIOReturnBadArgument;
	}
''',
'''	auto *m = (IOMemoryDescriptor *)KGDMemoryForToken(fConnection, type);     /* retained */
	if (!m) {
		kebab_gpu_accel_refusal(0x100u, (uint32_t)kIOReturnBadArgument);   /* kebab 0074: KGA_REFUSAL_CPU_MAP */
		return kIOReturnBadArgument;
	}
'''),
]

EDITS = {OPENS: OPENS_EDITS, ACCEL: ACCEL_EDITS, USER: USER_EDITS}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0074' in text:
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
