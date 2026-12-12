#!/usr/bin/env python3
"""Each process's GPU objects counted, and a crash's addresses named by their mappings (kebab 0087, stage 3 step 5b).
Counts and log lines only: no GPU command, no register, no change to what any call returns.

Run 128: backboardd (pid 57) died of SIGSEGV after the owner had used the phone a few minutes with a dynamic
wallpaper. Its unified log and ACCEL? showed why: 11.8 s before the crash the core began refusing its BoAlloc
(method 2) with kIOReturnNoResources, 6 times, and 1.87 s before it its BoImport (method 16), 3 times
(CoreAnimation: "nil buffer from memory"); it crashed at the sixth refused allocation. On BoAlloc that result
comes only from the decoder's handle table (KGDSlot(), KebabGpuAbiDecoder.h), which holds at most
KGD_HANDLES_MAX (4,096) live objects a connection. GPU memory mapped had peaked at 1.45 GiB. Nothing counted
objects per connection, so who held them, and of what kind and size, is not known.

Now:
- The decoder counts, per connection (under its lock): objects made, refused by the core and freed, by kind
  (allocations, imports); those held now and their bytes, with peaks; bytes made over its life; and KGDSlot()'s
  refusals, at the cap (`full`) or with a table not grown (`grow_failed`).
- A new header, KebabGpuCensus.h (host-built with KGD_HOST): a connection's census, its counts and the objects
  it holds now by kind, size class (up to 16 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB, 16 MiB, 64 MiB, more), mapped
  or CPU-mapped, and its three commonest exact sizes (taken under the connection's lock, sorted after). Five
  lines, each under the kernel printf's 255 bytes:
    KEBAB GPUSERVE: conn N WHY; pid= name= age_s= state= live= peak= cap= full= grow_failed= calls= refused=
    KEBAB GPUSERVE: conn N objects; allocs= live= refused= imports= live= refused= frees= released= mapped=A,I cpu=
    KEBAB GPUSERVE: conn N kib; alloc= peak= made= import= peak= made=
    KEBAB GPUSERVE: conn N sizes; a=8 counts i=8 counts
    KEBAB GPUSERVE: conn N top; a=KIBkxCOUNT,... of DISTINCT i=... of DISTINCT
- The user client keeps a record per connection (8 records; KebabGpuUserClient.h): the opener's pid and name,
  and after the close what it held then, until the record is wanted for a newer connection. Printed:
  console ACCEL? (every record, after GPUSERVE's lines; WHY open or closed), a connection's own when its peak
  reaches 512, 1,024, 2,048, 3,072 and 4,096 objects (peak), at its first refusal for a full table (full), and
  at its close, before its objects go back (closed). Lock order: the records' lock, then a connection's.
- The crash lines (bsd/kern/kern_exit.c, the selected daemons' first exit): each KEBAB RUNTIME PC line adds the
  mapping the PC falls in (in=1) or the next one above it: start+size, offset in what it maps, tag,
  protections, submap (the shared region), and the file behind it, by its last path component, any run of 12 or
  more hex digits and dashes shown as '*'. A bad access adds two KEBAB RUNTIME FAULT lines: the mapping of the
  byte below the fault address and of the address itself. As proc_pidregionpathinfo() does
  (fill_procregioninfo(), vn_getpath()); the exiting process's map is still whole at proc_prepareexit().

usage: patch-kebab-gpu-census.py XNU_TREE
"""
import sys
from pathlib import Path

ARM = 'iokit/Kernel/arm/'
DECODER = ARM + 'KebabGpuAbiDecoder.h'
CLIENT = ARM + 'KebabGpuUserClient.h'
SERVE = ARM + 'KebabNativeA650Serve.h'
CENSUS = ARM + 'KebabGpuCensus.h'
EXIT = 'bsd/kern/kern_exit.c'

CENSUS_TEXT = r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_CENSUS_H
#define KEBAB_GPU_CENSUS_H
/*
 * kebab 0087: a connection's objects (KebabGpuAbiDecoder.h) counted: its counts as they came and went, and the
 * objects it holds now by kind (allocations, imports), size class and its three commonest exact sizes. Taken
 * under the connection's lock, the sizes sorted after it; printed as five lines, each under the kernel printf's
 * 255 bytes. For the user client's records (KebabGpuUserClient.h): console ACCEL?, a connection's peaks, its
 * first full table and its close. Included after the decoder; host-built with KGD_HOST.
 */

enum : uint32_t {
    KGC_SIZES = 8,                      /* up to 16 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB, 16 MiB, 64 MiB; more */
    KGC_TOP = 3,
};

struct KGCKind {
    uint32_t live, mapped, cpu, distinct;       /* distinct: exact sizes */
    uint32_t size[KGC_SIZES];
    uint64_t top_bytes[KGC_TOP];
    uint32_t top_count[KGC_TOP];                /* the commonest sizes, most first; the smaller on a tie */
};

struct KGCCensus {
    uint32_t state, capacity, live, released, calls, refused, scanned;
    KGDCount count;
    KGCKind kind[2];                    /* 0 allocations, 1 imports */
};

static uint32_t
KGCSizeClass(uint64_t bytes)
{
    uint32_t n = 0;
    for (uint64_t top = 16384; n + 1 < KGC_SIZES && bytes > top; top <<= 2) {
        ++n;
    }
    return n;
}

static void
KGCSift(uint64_t *v, uint32_t root, uint32_t n)
{
    for (;;) {
        uint32_t child = 2 * root + 1;
        if (child >= n) {
            return;
        }
        if (child + 1 < n && v[child + 1] > v[child]) {
            ++child;
        }
        if (v[root] >= v[child]) {
            return;
        }
        const uint64_t t = v[root];
        v[root] = v[child];
        v[child] = t;
        root = child;
    }
}

/* Ascending, in place (heapsort: no allocation, no recursion) */
static void
KGCSort(uint64_t *v, uint32_t n)
{
    for (uint32_t i = n / 2; i-- > 0;) {
        KGCSift(v, i, n);
    }
    for (uint32_t end = n; end > 1; --end) {
        const uint64_t t = v[0];
        v[0] = v[end - 1];
        v[end - 1] = t;
        KGCSift(v, 0, end - 1);
    }
}

/* Sorted kind-and-size words (the kind in bit 63): each kind's distinct sizes and its commonest */
static void
KGCTop(KGCCensus *z, const uint64_t *v, uint32_t n)
{
    for (uint32_t i = 0; i < n;) {
        uint32_t j = i + 1;
        while (j < n && v[j] == v[i]) {
            ++j;
        }
        KGCKind *k = &z->kind[v[i] >> 63];
        const uint64_t bytes = v[i] & ~(1ull << 63);
        const uint32_t count = j - i;
        ++k->distinct;
        for (uint32_t t = 0; t < KGC_TOP; ++t) {
            if (count > k->top_count[t]) {
                for (uint32_t u = KGC_TOP - 1; u > t; --u) {
                    k->top_count[u] = k->top_count[u - 1];
                    k->top_bytes[u] = k->top_bytes[u - 1];
                }
                k->top_count[t] = count;
                k->top_bytes[t] = bytes;
                break;
            }
        }
        i = j;
    }
}

/* Connection c's census into z: under its lock its counts, and each object it holds into v (room for
 * KGD_HANDLES_MAX words, the caller's alone); after it, the sizes sorted. A closed connection has none */
static void
KGCTake(KGDConnection *c, KGCCensus *z, uint64_t *v)
{
    memset(z, 0, sizeof(*z));
    uint32_t n = 0;
    c->core->lock(c->lock);
    z->state = c->state;
    z->capacity = c->capacity;
    z->live = c->live;
    z->released = c->released;
    z->calls = __atomic_load_n(&c->calls, __ATOMIC_RELAXED);
    z->refused = __atomic_load_n(&c->refused, __ATOMIC_RELAXED);
    z->count = c->count;
    for (uint32_t i = 0; c->entries && i < c->capacity && n < KGD_HANDLES_MAX; ++i) {
        const KGDEntry *e = &c->entries[i];
        if (!(e->flags & KGDE_USED)) {
            continue;
        }
        const uint32_t kind = (e->flags & KGDE_IMPORTED) ? 1u : 0u;
        KGCKind *k = &z->kind[kind];
        ++k->live;
        ++k->size[KGCSizeClass(e->bytes)];
        k->mapped += (e->flags & KGDE_MAPPED) ? 1u : 0u;
        k->cpu += (e->flags & KGDE_CPU) ? 1u : 0u;
        v[n++] = ((uint64_t)kind << 63) | e->bytes;
    }
    c->core->unlock(c->lock);
    z->scanned = n;
    KGCSort(v, n);
    KGCTop(z, v, n);
}

/* Record `slot`'s five lines; why: open, closed, peak or full */
static void
KGCPrint(uint32_t slot, const char *why, int32_t pid, const char *name, uint64_t age_ms, const KGCCensus *z)
{
    const KGDCount *n = &z->count;
    const KGCKind *a = &z->kind[0], *i = &z->kind[1];
    printf("KEBAB GPUSERVE: conn %u %s; pid=%d name=%.16s age_s=%llu state=%u live=%u peak=%u cap=%u full=%u "
        "grow_failed=%u calls=%u refused=%u\n", slot, why, pid, name, (unsigned long long)(age_ms / 1000), z->state,
        z->live, n->peak, z->capacity, n->full, n->grow_failed, z->calls, z->refused);
    printf("KEBAB GPUSERVE: conn %u objects; allocs=%u live=%u refused=%u imports=%u live=%u refused=%u frees=%u "
        "released=%u mapped=%u,%u cpu=%u\n", slot, n->allocs, n->live_alloc, n->alloc_refused, n->imports,
        n->live_import, n->import_refused, n->frees, z->released, a->mapped, i->mapped, a->cpu);
    printf("KEBAB GPUSERVE: conn %u kib; alloc=%llu peak=%llu made=%llu import=%llu peak=%llu made=%llu\n", slot,
        (unsigned long long)(n->alloc_bytes >> 10), (unsigned long long)(n->alloc_bytes_peak >> 10),
        (unsigned long long)(n->alloc_made >> 10), (unsigned long long)(n->import_bytes >> 10),
        (unsigned long long)(n->import_bytes_peak >> 10), (unsigned long long)(n->import_made >> 10));
    printf("KEBAB GPUSERVE: conn %u sizes; a=%u,%u,%u,%u,%u,%u,%u,%u i=%u,%u,%u,%u,%u,%u,%u,%u\n", slot,
        a->size[0], a->size[1], a->size[2], a->size[3], a->size[4], a->size[5], a->size[6], a->size[7],
        i->size[0], i->size[1], i->size[2], i->size[3], i->size[4], i->size[5], i->size[6], i->size[7]);
    printf("KEBAB GPUSERVE: conn %u top; a=%llukx%u,%llukx%u,%llukx%u of %u i=%llukx%u,%llukx%u,%llukx%u of %u\n",
        slot, (unsigned long long)(a->top_bytes[0] >> 10), a->top_count[0],
        (unsigned long long)(a->top_bytes[1] >> 10), a->top_count[1],
        (unsigned long long)(a->top_bytes[2] >> 10), a->top_count[2], a->distinct,
        (unsigned long long)(i->top_bytes[0] >> 10), i->top_count[0],
        (unsigned long long)(i->top_bytes[1] >> 10), i->top_count[1],
        (unsigned long long)(i->top_bytes[2] >> 10), i->top_count[2], i->distinct);
}
#endif /* KEBAB_GPU_CENSUS_H */
'''

DECODER_EDITS = [
    ('''struct KGDConnection {
    const KGDCore *core;
    void *lock, *space, *task;
    uint64_t va_start, va_size, last_fence;
    KGDEntry *entries;
    uint32_t capacity, live, queues, state, waiters;
    uint32_t calls, refused, probes, tunnelled, released;
''', '''/* kebab 0087: a connection's objects as they come and go, under its lock; for its census (KebabGpuCensus.h) */
struct KGDCount {
    uint32_t peak;                      /* the most objects held at once */
    uint32_t full, grow_failed;         /* KGDSlot() found no entry: at KGD_HANDLES_MAX, or the table not grown */
    uint32_t allocs, imports;           /* made */
    uint32_t alloc_refused, import_refused;     /* by the core */
    uint32_t frees;                     /* BoFree's; the close's are the rest of `released` */
    uint32_t live_alloc, live_import;   /* held now */
    uint64_t alloc_bytes, import_bytes;         /* held now */
    uint64_t alloc_bytes_peak, import_bytes_peak;
    uint64_t alloc_made, import_made;   /* over the connection's life */
};

struct KGDConnection {
    const KGDCore *core;
    void *lock, *space, *task;
    uint64_t va_start, va_size, last_fence;
    KGDEntry *entries;
    uint32_t capacity, live, queues, state, waiters;
    uint32_t calls, refused, probes, tunnelled, released;
    KGDCount count;                     /* kebab 0087 */
'''),
    ('''static uint64_t
KGDHandle(const KGDConnection *c, const KGDEntry *e)
{
    return ((uint64_t)e->gen << 32) | (uint64_t)(e - c->entries + 1);
}
''', '''static uint64_t
KGDHandle(const KGDConnection *c, const KGDEntry *e)
{
    return ((uint64_t)e->gen << 32) | (uint64_t)(e - c->entries + 1);
}

/* kebab 0087: an object made, in the connection's counts; under the lock, after ++c->live */
static void
KGDCountMade(KGDConnection *c, const KGDEntry *e)
{
    KGDCount *n = &c->count;
    if (c->live > n->peak) {
        n->peak = c->live;
    }
    if (e->flags & KGDE_IMPORTED) {
        ++n->imports;
        ++n->live_import;
        n->import_bytes += e->bytes;
        n->import_made += e->bytes;
        if (n->import_bytes > n->import_bytes_peak) {
            n->import_bytes_peak = n->import_bytes;
        }
    } else {
        ++n->allocs;
        ++n->live_alloc;
        n->alloc_bytes += e->bytes;
        n->alloc_made += e->bytes;
        if (n->alloc_bytes > n->alloc_bytes_peak) {
            n->alloc_bytes_peak = n->alloc_bytes;
        }
    }
}

/* kebab 0087: an object handed back; under the lock */
static void
KGDCountGone(KGDConnection *c, const KGDEntry *e)
{
    KGDCount *n = &c->count;
    if (e->flags & KGDE_IMPORTED) {
        --n->live_import;
        n->import_bytes -= e->bytes;
    } else {
        --n->live_alloc;
        n->alloc_bytes -= e->bytes;
    }
}
'''),
    ('''    if (c->capacity >= KGD_HANDLES_MAX) {
        return nullptr;
    }
    const uint32_t grown = c->capacity * 2;
    auto *e = (KGDEntry *)c->core->zalloc(grown * sizeof(KGDEntry));
    if (!e) {
        return nullptr;
    }
''', '''    if (c->capacity >= KGD_HANDLES_MAX) {
        ++c->count.full;                /* kebab 0087 */
        return nullptr;
    }
    const uint32_t grown = c->capacity * 2;
    auto *e = (KGDEntry *)c->core->zalloc(grown * sizeof(KGDEntry));
    if (!e) {
        ++c->count.grow_failed;         /* kebab 0087 */
        return nullptr;
    }
'''),
    ('''static void
KGDRelease(KGDConnection *c, KGDEntry *e)
{
''', '''static void
KGDRelease(KGDConnection *c, KGDEntry *e)
{
    KGDCountGone(c, e);                 /* kebab 0087 */
'''),
    ('''        const int error = k->alloc(k->cookie, c->space, a.bytes, a.align_log2, a.contiguous, &bo, &cpu_bytes);
        if (error) {
            return KGDReturn(error);
        }
''', '''        const int error = k->alloc(k->cookie, c->space, a.bytes, a.align_log2, a.contiguous, &bo, &cpu_bytes);
        if (error) {
            ++c->count.alloc_refused;   /* kebab 0087 */
            return KGDReturn(error);
        }
'''),
    ('''        e->flags = KGDE_USED;
        ++c->live;
''', '''        e->flags = KGDE_USED;
        ++c->live;
        KGDCountMade(c, e);             /* kebab 0087 */
'''),
    ('''        const int error = k->import(k->cookie, c->space, a.address, a.bytes, &bo);
        if (error) {
            return KGDReturn(error);
        }
''', '''        const int error = k->import(k->cookie, c->space, a.address, a.bytes, &bo);
        if (error) {
            ++c->count.import_refused;  /* kebab 0087 */
            return KGDReturn(error);
        }
'''),
    ('''        e->flags = KGDE_USED | KGDE_IMPORTED;
        ++c->live;
''', '''        e->flags = KGDE_USED | KGDE_IMPORTED;
        ++c->live;
        KGDCountMade(c, e);             /* kebab 0087 */
'''),
    ('''        if (!e) {
            return kIOReturnBadArgument;
        }
        KGDRelease(c, e);
        return kIOReturnSuccess;
    }
    case KGA_SUBMIT:
''', '''        if (!e) {
            return kIOReturnBadArgument;
        }
        ++c->count.frees;               /* kebab 0087 */
        KGDRelease(c, e);
        return kIOReturnSuccess;
    }
    case KGA_SUBMIT:
'''),
]

CLIENT_EDITS = [
    (''' * method 0x100.
 */
#include <IOKit/IOUserClient.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSymbol.h>
''', ''' * method 0x100.
 *
 * kebab 0087: a record per connection, by process (KGR*, below), and its census (KebabGpuCensus.h): printed by
 * console ACCEL?, when the connection's peak reaches 512, 1,024, 2,048, 3,072 and 4,096 objects, at its first
 * refusal for a full table and at its close, before its objects go back.
 */
#include <IOKit/IOUserClient.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSymbol.h>
#include "KebabGpuCensus.h"             /* kebab 0087 */
'''),
    ('''	KGDConnection *fConnection;
	task_t fTask;
	bool fOpened;
	IOReturn fOpenError;                /* kebab 0069: why start() failed, for newUserClient() */
''', '''	KGDConnection *fConnection;
	task_t fTask;
	bool fOpened;
	IOReturn fOpenError;                /* kebab 0069: why start() failed, for newUserClient() */
	int32_t fRecord;                    /* kebab 0087: its KGR record, or -1 */
	uint32_t fNextNote, fFullNoted;     /* kebab 0087: the peak that prints the census next; full printed */
'''),
    ('''extern "C" void kebab_gpu_accel_refusal(uint32_t method, uint32_t result);   /* kebab 0074 */
''', '''extern "C" void kebab_gpu_accel_refusal(uint32_t method, uint32_t result);   /* kebab 0074 */

/* kebab 0087: each user client's connection by process, kept after its close (its census then) until the record
 * is wanted for a newer one. Lock order: kgr_lock, then a connection's lock (the decoder never takes kgr_lock) */
extern "C" int proc_selfpid(void);
extern "C" void proc_selfname(char *buf, int size);
enum : uint32_t { KGR_SLOTS = 8 };
struct KGRRecord {
	KGDConnection *conn;                /* while open */
	int32_t pid;
	uint32_t used;
	char name[20];
	uint64_t opened, closed;            /* mach_absolute_time() */
	KGCCensus last;                     /* at its close */
};
static KGRRecord kgr_record[KGR_SLOTS];
static IOLock *kgr_lock;
static uint32_t kgr_unrecorded;
static uint64_t kgr_sizes[KGD_HANDLES_MAX];     /* the census's sorting room; under kgr_lock */
static KGCCensus kgr_now;                       /* an open connection's census; under kgr_lock */

static IOLock *
KGRLock(void)
{
	IOLock *lock = __atomic_load_n(&kgr_lock, __ATOMIC_ACQUIRE);
	if (!lock) {
		IOLock *made = IOLockAlloc();
		if (!made) {
			return NULL;
		}
		IOLock *none = NULL;
		if (__atomic_compare_exchange_n(&kgr_lock, &none, made, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
			lock = made;
		} else {
			IOLockFree(made);
			lock = none;
		}
	}
	return lock;
}

static uint64_t
KGRMs(uint64_t from, uint64_t to)
{
	return KGFNs(from, to) / NSEC_PER_MSEC;
}

/* The next peak to print at: 512, 1,024, 2,048, 3,072, 4,096, then none */
static uint32_t
KGRNextNote(uint32_t peak)
{
	static const uint32_t notes[] = {512, 1024, 2048, 3072, KGD_HANDLES_MAX};
	for (uint32_t i = 0; i < sizeof(notes) / sizeof(notes[0]); ++i) {
		if (peak < notes[i]) {
			return notes[i];
		}
	}
	return UINT32_MAX;
}

/* A record for a connection just opened, in the opener's context: a free one, else the one closed longest
 * ago; -1 if every record's connection is open */
static int32_t
KGRAdd(KGDConnection *c)
{
	IOLock *lock = KGRLock();
	if (!lock) {
		__atomic_add_fetch(&kgr_unrecorded, 1, __ATOMIC_RELAXED);
		return -1;
	}
	IOLockLock(lock);
	int32_t slot = -1;
	for (uint32_t i = 0; i < KGR_SLOTS; ++i) {
		const KGRRecord *r = &kgr_record[i];
		if (!r->used) {
			slot = (int32_t)i;
			break;
		}
		if (!r->conn && (slot < 0 || r->closed < kgr_record[slot].closed)) {
			slot = (int32_t)i;
		}
	}
	if (slot >= 0) {
		KGRRecord *r = &kgr_record[slot];
		memset(r, 0, sizeof(*r));
		r->used = 1;
		r->conn = c;
		r->pid = proc_selfpid();
		proc_selfname(r->name, (int)sizeof(r->name));
		r->opened = mach_absolute_time();
	} else {
		__atomic_add_fetch(&kgr_unrecorded, 1, __ATOMIC_RELAXED);
	}
	IOLockUnlock(lock);
	return slot;
}

/* Record `slot`'s connection c, still open: its census printed (why: peak or full) */
static void
KGRNote(int32_t slot, KGDConnection *c, const char *why)
{
	IOLock *lock = __atomic_load_n(&kgr_lock, __ATOMIC_ACQUIRE);
	if (!c || !lock || slot < 0 || slot >= (int32_t)KGR_SLOTS) {
		return;
	}
	IOLockLock(lock);
	KGRRecord *r = &kgr_record[slot];
	if (r->conn == c) {
		KGCTake(c, &kgr_now, kgr_sizes);
		KGCPrint((uint32_t)slot, why, r->pid, r->name, KGRMs(r->opened, mach_absolute_time()), &kgr_now);
	}
	IOLockUnlock(lock);
}

/* Connection c closing (or its client freed): the record keeps its census, printed, and lets go of it */
static void
KGRClosing(int32_t slot, KGDConnection *c)
{
	IOLock *lock = __atomic_load_n(&kgr_lock, __ATOMIC_ACQUIRE);
	if (!c || !lock || slot < 0 || slot >= (int32_t)KGR_SLOTS) {
		return;
	}
	IOLockLock(lock);
	KGRRecord *r = &kgr_record[slot];
	if (r->conn == c) {
		KGCTake(c, &r->last, kgr_sizes);
		r->closed = mach_absolute_time();
		r->conn = NULL;
		KGCPrint((uint32_t)slot, "closed", r->pid, r->name, KGRMs(r->opened, r->closed), &r->last);
	}
	IOLockUnlock(lock);
}

/* Console ACCEL?: every record */
static void
KGRReport(void)
{
	IOLock *lock = __atomic_load_n(&kgr_lock, __ATOMIC_ACQUIRE);
	if (!lock) {
		printf("KEBAB GPUSERVE: conns; records=0 open=0 unrecorded=%u max=%u\\n",
		    __atomic_load_n(&kgr_unrecorded, __ATOMIC_RELAXED), (uint32_t)KGD_HANDLES_MAX);
		return;
	}
	IOLockLock(lock);
	uint32_t used = 0, open = 0;
	for (uint32_t i = 0; i < KGR_SLOTS; ++i) {
		used += kgr_record[i].used ? 1u : 0u;
		open += kgr_record[i].conn ? 1u : 0u;
	}
	printf("KEBAB GPUSERVE: conns; records=%u open=%u unrecorded=%u max=%u\\n", used, open,
	    __atomic_load_n(&kgr_unrecorded, __ATOMIC_RELAXED), (uint32_t)KGD_HANDLES_MAX);
	for (uint32_t i = 0; i < KGR_SLOTS; ++i) {
		KGRRecord *r = &kgr_record[i];
		if (!r->used) {
			continue;
		}
		if (r->conn) {
			KGCTake(r->conn, &kgr_now, kgr_sizes);
			KGCPrint(i, "open", r->pid, r->name, KGRMs(r->opened, mach_absolute_time()), &kgr_now);
		} else {
			KGCPrint(i, "closed", r->pid, r->name, KGRMs(r->opened, r->closed), &r->last);
		}
	}
	IOLockUnlock(lock);
}
'''),
    ('''	fConnection = NULL;
	fTask = NULL;
	fOpened = false;
	fOpenError = kIOReturnSuccess;
''', '''	fConnection = NULL;
	fTask = NULL;
	fOpened = false;
	fOpenError = kIOReturnSuccess;
	fRecord = -1;                       /* kebab 0087 */
	fNextNote = KGRNextNote(0);
	fFullNoted = 0;
'''),
    ('''	fOpened = true;
	return true;
}
''', '''	fOpened = true;
	fRecord = KGRAdd(fConnection);      /* kebab 0087 */
	return true;
}
'''),
    ('''	if (fConnection && fOpened) {
		KGDClose(fConnection);
	}
''', '''	if (fConnection && fOpened) {
		KGRClosing(fRecord, fConnection);       /* kebab 0087: what it holds, before it goes back */
		KGDClose(fConnection);
	}
'''),
    ('''	if (fConnection) {
		KGDDestroy(fConnection);
''', '''	if (fConnection) {
		KGRClosing(fRecord, fConnection);       /* kebab 0087: if not closed; the record lets go of it */
		KGDDestroy(fConnection);
'''),
    ('''		kebab_gpu_accel_refusal(method, (uint32_t)result);
	}
	return result;
}
''', '''		kebab_gpu_accel_refusal(method, (uint32_t)result);
	}
	/* kebab 0087: the census at the peaks and at the first refusal for a full table */
	const uint32_t peak = __atomic_load_n(&fConnection->count.peak, __ATOMIC_RELAXED);
	uint32_t next = __atomic_load_n(&fNextNote, __ATOMIC_RELAXED);
	if (peak >= next && __atomic_compare_exchange_n(&fNextNote, &next, KGRNextNote(peak), false, __ATOMIC_RELAXED,
	    __ATOMIC_RELAXED)) {
		KGRNote(fRecord, fConnection, "peak");
	}
	if (result == kIOReturnNoResources && __atomic_load_n(&fConnection->count.full, __ATOMIC_RELAXED) &&
	    !__atomic_exchange_n(&fFullNoted, 1u, __ATOMIC_RELAXED)) {
		KGRNote(fRecord, fConnection, "full");
	}
	return result;
}
'''),
]

SERVE_EDITS = [
    ('''            (unsigned long long)e->total_us);
    }
}

#ifndef KGF_HOST
/* ---- console GPUUSER ---- */
''', '''            (unsigned long long)e->total_us);
    }
#ifndef KGF_HOST
    KGRReport();                        /* kebab 0087: every user client's connection, by process */
#endif
}

#ifndef KGF_HOST
/* ---- console GPUUSER ---- */
'''),
]

EXIT_EDITS = [
    ('''/* First real exit per selected daemon, including ordinary status0/1 exits.
''', '''/* kebab 0087: the user mapping an address falls in, or the next one above it (found 0: none): its start, size,
 * offset in what it maps, tag, protections, whether a submap (the shared region), and the file behind it by its
 * last path component, any run of 12 or more hex digits and dashes shown as '*'. As proc_pidregionpathinfo(). */
struct kebab_runtime_region {
	uint64_t start, size, offset;
	uint32_t found, tag, prot, maxprot, submap;
	char file[40];
};

static void
kebab_runtime_file(const char *path, char *out, size_t size)
{
	if (!size) {
		return;
	}
	const char *base = path;
	for (const char *s = path; *s; s++) {
		if (*s == '/') {
			base = s + 1;
		}
	}
	size_t n = 0;
	for (size_t i = 0; base[i] && n + 1 < size;) {
		size_t run = 0;
		for (char ch; (ch = base[i + run]) && (ch == '-' || (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') ||
		    (ch >= 'A' && ch <= 'F')); run++) {
		}
		if (run >= 12) {
			out[n++] = '*';
		} else {
			for (size_t j = 0; j < run && n + 1 < size; j++) {
				out[n++] = base[i + j];
			}
		}
		if (run) {
			i += run;
			continue;
		}
		const char ch = base[i++];
		out[n++] = ch > ' ' && ch < 127 ? ch : '?';
	}
	out[n] = 0;
}

static void
kebab_runtime_region(proc_t p, uint64_t address, struct kebab_runtime_region *r)
{
	struct proc_regioninfo_internal info;
	uintptr_t vnodeaddr = 0;
	uint32_t vid = 0;
	bzero(r, sizeof(*r));
	bzero(&info, sizeof(info));
	if (!fill_procregioninfo(proc_task(p), address, &info, &vnodeaddr, &vid)) {
		return;
	}
	r->found = 1;
	r->start = info.pri_address;
	r->size = info.pri_size;
	r->offset = info.pri_offset;
	r->tag = info.pri_user_tag;
	r->prot = info.pri_protection;
	r->maxprot = info.pri_max_protection;
	r->submap = (info.pri_flags & PROC_REGION_SUBMAP) ? 1 : 0;
	if (vnodeaddr) {
		vnode_t vp = (vnode_t)vnodeaddr;
		if (vnode_getwithvid(vp, vid) == 0) {
			char *path = kalloc_data(MAXPATHLEN, Z_WAITOK | Z_ZERO);
			int length = MAXPATHLEN;
			if (path && vn_getpath(vp, path, &length) == 0) {
				path[MAXPATHLEN - 1] = 0;
				kebab_runtime_file(path, r->file, sizeof(r->file));
			}
			vnode_put(vp);
			if (path) {
				kfree_data(path, MAXPATHLEN);
			}
		}
	}
}

static unsigned
kebab_runtime_in(const struct kebab_runtime_region *r, uint64_t address)
{
	return r->found && address >= r->start && address - r->start < r->size;
}

/* First real exit per selected daemon, including ordinary status0/1 exits.
'''),
    ('''   for(unsigned j=0;j<count;j++)printf("KEBAB RUNTIME PC: name=%s pid=%d depth=%u pc=0x%llx\\n",p->p_comm,proc_getpid(p),j,(unsigned long long)frames[j]);
  }
''', '''   for(unsigned j=0;j<count;j++){struct kebab_runtime_region r;kebab_runtime_region(p,frames[j],&r); /* kebab 0087 */
    printf("KEBAB RUNTIME PC: name=%s pid=%d depth=%u pc=0x%llx in=%u region=0x%llx+0x%llx off=0x%llx tag=%u prot=%u/%u sub=%u file=%s\\n",p->p_comm,proc_getpid(p),j,(unsigned long long)frames[j],kebab_runtime_in(&r,frames[j]),(unsigned long long)r.start,(unsigned long long)r.size,(unsigned long long)r.offset,r.tag,r.prot,r.maxprot,r.submap,r.file[0]?r.file:"none");}
   if(fault&&ut->uu_exception==EXC_BAD_ACCESS&&ut->uu_subcode){ /* kebab 0087: the byte below the address, and the address */
    const uint64_t a=(uint64_t)ut->uu_subcode;struct kebab_runtime_region r;
    for(unsigned k=0;k<2;k++){const uint64_t at=a-(k?0:1);kebab_runtime_region(p,at,&r);
     printf("KEBAB RUNTIME FAULT: pid=%d addr=0x%llx %s in=%u region=0x%llx+0x%llx off=0x%llx tag=%u prot=%u/%u sub=%u file=%s\\n",proc_getpid(p),(unsigned long long)a,k?"at":"below",kebab_runtime_in(&r,at),(unsigned long long)r.start,(unsigned long long)r.size,(unsigned long long)r.offset,r.tag,r.prot,r.maxprot,r.submap,r.file[0]?r.file:"none");}
   }
  }
'''),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    if (tree / CENSUS).exists():
        raise SystemExit(f'{CENSUS}: already there')
    if not (tree / (ARM + 'KebabScalerWait.h')).exists():
        raise SystemExit('0086 first')
    texts = {}
    for name, edits in ((DECODER, DECODER_EDITS), (CLIENT, CLIENT_EDITS), (SERVE, SERVE_EDITS), (EXIT, EXIT_EDITS)):
        text = (tree / name).read_text()
        if 'kebab 0087' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    (tree / CENSUS).write_text(CENSUS_TEXT)
    print('created', tree / CENSUS)


if __name__ == '__main__':
    main()
