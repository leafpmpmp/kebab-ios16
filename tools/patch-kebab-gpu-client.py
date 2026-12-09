#!/usr/bin/env python3
"""The user client: stage 2 step 5 (kebab 0059).

Adds houji's version 1 ABI (osfmk/kern/kebab_gpu_abi.h), its decoder (KebabGpuAbiDecoder.h: the 17
methods plus SubmitBatch, direct or through the NTNL tunnel), the A650 core under it
(KebabNativeA650Client.h: a table and ASID per connection, objects at the client's own addresses,
table switches on the ring, frees deferred to the last fence that could use them) and
AGXDeviceUserClient (KebabGpuUserClient.h), registered but matched by nothing until stage 3.

Client tables carry the kernel's ring and fence pages privileged-only (AP[1] clear) and its SQE
pages as the kernel maps them; CP_APRIV_CNTL is 0x6e since GPUCP, so the ring's own fetch, packets
and RPTR write-back are privileged and a command buffer's accesses are not.

GPUCLIENT (console command 118), once per boot, after GPUFAST, on the CP GPUFAST left (ring word
215, fence 20,009), drives three loopback connections through the decoder and core on GPUFENCE's
engine: C's whole life; A and B at the same GPU addresses in their own tables, SubmitBatch, an
import, metadata, a CPU-map token, queues, status and calls that must be refused; then A's command
buffer writes a word of the fence page, a permission fault in bank 1: A is told, B is not, the GPU
ends for the boot (the CP is quarantined, code 14).

The record is capture source 53 (KGF1 and KGC1, 2,600 B; the capture protocol's last source becomes
53).

usage: patch-kebab-gpu-client.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_abi.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_ABI_H
#define KEBAB_GPU_ABI_H
/*
 * kebab 0059: the user client's wire records, version 1 plus SubmitBatch (stage 2, step 5).
 *
 * Facts taken from houji's NativeAdrenoABI.h (lonzzi/UniXNU-houji, graphics/include, MIT,
 * "NativeAdreno contributors") and its Turnip backend (tu_knl_darwin.cc, MIT): the method numbers,
 * every record's fields and size, the Query and DeviceInfo flags, the tunnel {'NTNL', method,
 * payload} with method 0xffffffff as a probe, and open type 0x4147. Written here from those facts;
 * houji's kernel side is not public, so the sizes each method accepts are the records' own.
 *
 * All little endian; both sides are arm64. Every array is inside one fixed record. Unknown methods,
 * versions, flags and nonzero reserved fields are refused, never ignored.
 */
#include <stdint.h>

enum {
    KGA_VERSION = 1,
    KGA_MAX_BUFFERS = 16,               /* method 5 */
    KGA_MAX_BATCH_BUFFERS = 128,        /* method 17 */
    KGA_MAX_BO_SHIFT = 28,              /* 256 MiB per object */
    KGA_METADATA_BYTES = 64,
    KGA_MAX_QUEUES = 8,                 /* queue 0, created by open, and up to 7 more */

    KGA_QUERY = 1,
    KGA_BO_ALLOC = 2,
    KGA_BO_MAP = 3,
    KGA_BO_FREE = 4,
    KGA_SUBMIT = 5,
    KGA_WAIT_FENCE = 6,
    KGA_GET_TIMESTAMP = 7,
    KGA_GET_STATUS = 8,
    KGA_SET_METADATA = 9,
    KGA_GET_METADATA = 10,
    KGA_CREATE_QUEUE = 11,
    KGA_CLOSE_QUEUE = 12,
    KGA_BO_CPU_MAP = 13,
    KGA_BO_CPU_UNMAP = 14,
    KGA_GET_DEVICE_INFO = 15,
    KGA_BO_IMPORT = 16,
    KGA_SUBMIT_BATCH = 17,
    KGA_METHODS = 17,
};
#define KGA_TUNNEL_MAGIC 0x4e544e4cu    /* 'NTNL', the first word of a tunnelled call */
#define KGA_PROBE 0xffffffffu           /* a tunnelled method that only proves the selector was admitted */
#define KGA_OPEN_TYPE 0x4147u

/* Query's reply */
typedef struct {
    uint32_t abi_version;
    uint32_t input_bits;                /* GPU addresses below 2^input_bits */
    uint32_t output_bits;               /* physical address bits */
    uint32_t flags;                     /* KGA_PARAMS_* */
    uint64_t max_bo_bytes;
} kga_params;
#define KGA_PARAMS_HOST_IMPORT 1u       /* BoImport pins the caller's own pages */
#define KGA_PARAMS_SUBMIT_BATCH 2u      /* method 17 takes up to 128 command buffers */

typedef struct {
    uint64_t bytes;                     /* a 4 KiB multiple, at most max_bo_bytes */
    uint32_t align_log2;                /* 12..24 */
    uint32_t contiguous;                /* 1: one physical span */
} kga_bo_alloc;

typedef struct {
    uint64_t handle;                    /* opaque, nonzero; BoAlloc's and BoImport's reply, BoFree's input */
} kga_handle;

typedef struct {
    uint64_t address;                   /* 4 KiB aligned, in the caller's task */
    uint64_t bytes;                     /* a 4 KiB multiple, at most max_bo_bytes */
} kga_bo_import;

typedef struct {
    uint64_t handle;
    uint64_t iova;                      /* 4 KiB aligned, inside the client's window */
    uint32_t permissions;               /* bit 0 read (required), bit 1 write */
    uint32_t writeback;                 /* 0 normal non-coherent, 1 write-back */
    uint32_t shareability;              /* 2 outer, 3 inner */
    uint32_t reserved;
} kga_bo_map;

typedef struct {
    uint64_t iova;
} kga_bo_map_reply;

typedef struct {
    uint64_t handle;
    uint64_t iova;
    uint64_t bytes;                     /* a 4-byte multiple: the dword count is bytes / 4 */
} kga_submit_buffer;

typedef struct {
    uint32_t buffer_count;              /* 1..16 */
    uint32_t reserved;
    uint64_t queue;                     /* an open queue; 0 is created by open */
    uint64_t wait_fence;                /* 0 or an earlier fence of this client */
    uint64_t wait_timeout_ns;           /* only with a wait_fence */
    kga_submit_buffer buffers[KGA_MAX_BUFFERS];
} kga_submit;

typedef struct {
    uint32_t buffer_count;              /* 1..128 */
    uint32_t reserved;
    uint64_t queue;
    uint64_t wait_fence;
    uint64_t wait_timeout_ns;
    kga_submit_buffer buffers[KGA_MAX_BATCH_BUFFERS];
} kga_submit_batch;

typedef struct {
    uint64_t fence;                     /* Submit's and SubmitBatch's reply: nonzero */
} kga_fence;

typedef struct {
    uint64_t fence;
    uint64_t timeout_ns;                /* 0 polls once */
} kga_wait;

typedef struct {
    uint64_t ticks;
} kga_timestamp;

typedef struct {
    uint64_t faults;                    /* monotonic; a change means this client's context was lost */
    uint64_t suspends;
} kga_status;

typedef struct {
    uint64_t handle;
    uint32_t bytes;                     /* set: the length; get: the capacity in, the length out */
    uint32_t reserved;
    uint8_t text[KGA_METADATA_BYTES];   /* raw bytes */
} kga_metadata;

typedef struct {
    uint64_t queue;                     /* create: 0; close: an open id */
} kga_queue;

typedef struct {
    uint64_t handle;
} kga_cpu_map;

typedef struct {
    uint32_t token;                     /* clientMemoryForType's type */
    uint32_t reserved;
    uint64_t bytes;                     /* what the mapping covers: whole 16 KiB pages */
} kga_cpu_map_reply;

typedef struct {
    uint64_t handle;
    uint32_t token;
    uint32_t reserved;
} kga_cpu_unmap;

typedef struct {
    uint32_t chip_id;
    uint32_t gmem_bytes;
    uint64_t gmem_base;
    uint64_t uche_trap_base;
    uint64_t va_start;                  /* the client's window */
    uint64_t va_size;
    uint32_t highest_bank_bit;
    uint32_t ubwc_swizzle;
    uint32_t macrotile_mode;
    uint32_t ubwc_version;
    uint32_t flags;                     /* KGA_DEVICE_* */
    uint32_t reserved;
} kga_device_info;
#define KGA_DEVICE_CLIENT_IOVA 1u       /* the client chooses BO addresses */
#define KGA_DEVICE_CACHED_COHERENT 2u

#ifdef __cplusplus
static_assert(sizeof(kga_params) == 24 && sizeof(kga_bo_alloc) == 16 && sizeof(kga_handle) == 8 &&
    sizeof(kga_bo_import) == 16 && sizeof(kga_bo_map) == 32 && sizeof(kga_bo_map_reply) == 8 &&
    sizeof(kga_submit_buffer) == 24 && sizeof(kga_submit) == 416 && sizeof(kga_submit_batch) == 3104 &&
    sizeof(kga_fence) == 8 && sizeof(kga_wait) == 16 && sizeof(kga_timestamp) == 8 && sizeof(kga_status) == 16 &&
    sizeof(kga_metadata) == 80 && sizeof(kga_queue) == 8 && sizeof(kga_cpu_map) == 8 &&
    sizeof(kga_cpu_map_reply) == 16 && sizeof(kga_cpu_unmap) == 16 && sizeof(kga_device_info) == 64,
    "houji's version 1 record sizes");
#endif
#endif /* KEBAB_GPU_ABI_H */
''',
    'osfmk/kern/kebab_gpu_client.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0059: GPUCLIENT's record (capture source 53). Stage 2 step 5: the user client.
 *
 * The decoder (KebabGpuAbiDecoder.h) speaks houji's version 1 records plus SubmitBatch, tunnelled or
 * not; under it the A650 core (KebabNativeA650Client.h) gives each connection its own table and
 * ASID, maps objects at the addresses the client chooses inside its window, puts each submission on
 * the ring behind a table switch when the client changes (drain, TTBR0, TLBIASID), and frees an
 * object only once the last fence that could use it has retired. Every client table carries the
 * kernel's ring and fence pages privileged-only (AP[1] clear): CP_APRIV_CNTL (0x6e since GPUCP)
 * makes the ring's own fetch, packets and RPTR write-back privileged, so they work, while a command
 * buffer's accesses are not. AGXDeviceUserClient is registered with this decoder over this core, but
 * nothing matches it until stage 3.
 *
 * GPUCLIENT (console, once per boot, after GPUFAST, GPU-ending) drives three loopback connections
 * through the same decoder and core, on GPUFENCE's engine with the cheap gate from where GPUFAST
 * left the CP (ring word 215, fence 20,009):
 *   - C: a whole life: objects, a mapping, a command buffer writing its own object, the wait, the
 *     frees and the close, after which its table and objects are gone and the kernel's table is back;
 *   - A and B: objects at the same GPU addresses in their own tables, command buffers writing them
 *     in turn (each change of client a switch), SubmitBatch, an import of kernel pages, metadata, a
 *     CPU-map token, queues, timestamps, status, and calls the decoder or the core must refuse
 *     before anything reaches the GPU;
 *   - then A's command buffer writes a word of the fence page: a permission fault in bank 1. A is
 *     told (GetStatus faults 1), B is not; the GPU is lost for everyone and ends for this boot.
 */
#ifndef KEBAB_GPU_CLIENT_H
#define KEBAB_GPU_CLIENT_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>
#include <kern/kebab_gpu_fence.h>
#include <kern/kebab_gpu_fault.h>

#define KEBAB_GPU_CLIENT_MAGIC        0x3143474bu   /* "KGC1" */
#define KEBAB_GPU_CLIENT_SCHEMA       1u
#define KEBAB_GPU_CLIENT_VA_START     0x01000000u   /* every client's window */
#define KEBAB_GPU_CLIENT_VA_END       0x80000000u
#define KEBAB_GPU_CLIENT_ASID_BASE    16u
#define KEBAB_GPU_CLIENT_SPACES       4u
#define KEBAB_GPU_CLIENT_CMD          0x10000000u   /* the loopback clients' addresses */
#define KEBAB_GPU_CLIENT_DATA         0x10100000u
#define KEBAB_GPU_CLIENT_SMALL        0x10200000u
#define KEBAB_GPU_CLIENT_RO           0x10300000u
#define KEBAB_GPU_CLIENT_IMPORT       0x10400000u
#define KEBAB_GPU_CLIENT_PRIV_IOVA    0x90020100u   /* a spare word of the fence page */
#define KEBAB_GPU_CLIENT_BAD          0xbad0f00du
#define KEBAB_GPU_CLIENT_MARK(c, n)   (0xa65c0000u | ((uint32_t)(c) << 8) | (uint32_t)(n))
#define KEBAB_GPU_CLIENT_LOG          96u

enum {
	KGC_EMPTY = 0, KGC_CHECKED = 1, KGC_RUNNING = 2, KGC_C_DONE = 3, KGC_AB_DONE = 4, KGC_REFUSED = 5,
	KGC_PRIVILEGE = 6, KGC_STOPPED = 7, KGC_DONE = 8,
};
enum {
	KGCR_NONE = 0, KGCR_STATE = 1, KGCR_ACCESS = 2, KGCR_TABLE = 3, KGCR_LEAVES = 4, KGCR_STEP = 5,
	KGCR_WORDS = 6, KGCR_CORE = 7, KGCR_TOUCHED = 8, KGCR_PRIVILEGE = 9, KGCR_STATUS = 10, KGCR_STOP = 11,
	KGCR_CLOSE = 12, KGCR_RECORD = 13, KGCR_REGISTER = 14,
};
enum { KGC_CALL_OK = 1, KGC_CALL_EITHER = 2 };

struct kebab_gpu_client_call {
	uint8_t step, conn, method, flags;  /* conn 1 C, 2 A, 3 B; method 0 open, 32 close, 33 memory-for-token */
	uint32_t result;                    /* the IOReturn */
};

struct kebab_gpu_client_detail {
	uint32_t magic, schema, bytes, result, phase, reason, failed_step, touched;
	uint32_t quarantined, ended, registered, lost, priv_path, detected_by, verdict, gpu_untouched;
	uint32_t apriv, s2cr0, sctlr1, table_error;
	/* the kernel's ring, SQE and fence leaves: in the kernel's table, and in a client's */
	uint64_t kernel_ring_leaf, kernel_sqe_leaf, kernel_fence_leaf;
	uint64_t client_ring_leaf, client_sqe_leaf, client_fence_leaf;
	/* the core's counts */
	uint32_t spaces_opened, spaces_freed, spaces_kept, switches;
	uint32_t switch_tlb_polls, idle_polls, unmap_tlb_polls, tlbi;
	uint32_t bos_allocated, bos_freed, bos_kept, imports;
	uint32_t pages_mapped, pages_unmapped, table_pages, deferred;
	uint32_t submissions, ring_waits, inflight_max, core_refused;
	uint64_t ttbr0[3];                  /* C, A, B */
	uint64_t fence_c, fence_a1, fence_b1, fence_a2, fence_a3, fence_a5, retired_at_end, submitted_at_end;
	/* words written by the GPU, read back by the CPU */
	uint32_t c_word, a_data[5], a_small, b_data[2], import_word, import_neighbour, priv_before;
	uint32_t priv_after, a_faults, b_faults, b_late_wait, b_late_submit, a_late_submit, meta_bytes, cpu_token;
	uint32_t calls, refused, probes, tunnelled, cpu_bytes, log_count, mask_error, sqe_pages;
	struct kebab_gpu_fault_regs fault;  /* bank 1's, as the engine classified the stop */
	uint64_t ticks[2], elapsed_us, reserved64;
	struct kebab_gpu_client_call log[KEBAB_GPU_CLIENT_LOG];
};

struct kebab_gpu_client_observation {
	struct kebab_gpu_fence_observation run;     /* the engine's record (KGF1) */
	struct kebab_gpu_client_detail detail;      /* KGC1 */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_client_call) == 8, "CAP53 call");
static_assert(sizeof(struct kebab_gpu_client_detail) == 1256, "CAP53 detail");
static_assert(sizeof(struct kebab_gpu_client_observation) == 2600, "CAP53 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_client_prepare(void);
int kebab_a650_gpu_client_snapshot(struct kebab_gpu_client_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_CLIENT_H */
''',
    'iokit/Kernel/arm/KebabGpuAbiDecoder.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_ABI_DECODER_H
#define KEBAB_GPU_ABI_DECODER_H
/*
 * kebab 0059: the user client's decoder (stage 2, step 5). One connection's calls, in the records of
 * <kern/kebab_gpu_abi.h> (houji's version 1 plus SubmitBatch), whether they come as a selector of
 * their own or through the tunnel ({'NTNL', method, payload} on any admitted selector). Every record
 * has its exact size in and out; reserved fields are zero; unknown methods and flags are refused.
 *
 * The decoder keeps the connection's handles (generation and slot, so a freed or foreign handle is
 * refused), its queues, each object's metadata and its CPU-map token, and the last fence it was
 * given. What touches memory or the GPU is the core's (KGDCore): in the kernel the A650 core
 * (KebabNativeA650Client.h), on the host a model. An object is handed back to the core with the
 * connection's last fence: the core unmaps and frees it once that fence has retired. On close every
 * object goes back that way, then the space; a wait still running finishes the close when it returns.
 *
 * No kernel headers here beyond IOReturn's, so the host can build it as it is.
 */
#include <kern/kebab_gpu_abi.h>
#ifndef KGD_HOST
#include <IOKit/IOReturn.h>
#endif

/* What the decoder asks of the core. Errors are errnos: ENXIO the GPU is lost, ENODEV no core is
 * running, EEXIST an address already mapped, ENOSPC out of spaces, tables or ring. */
struct KGDCore {
    void *cookie;
    int (*open)(void *cookie, void *task, void **space, uint64_t *va_start, uint64_t *va_size);
    void (*close)(void *cookie, void *space, uint64_t last_fence);
    int (*alloc)(void *cookie, void *space, uint64_t bytes, uint32_t align_log2, uint32_t contiguous, void **bo,
        uint64_t *cpu_bytes);
    int (*import)(void *cookie, void *space, uint64_t address, uint64_t bytes, void **bo);
    int (*map)(void *cookie, void *space, void *bo, uint64_t iova, uint32_t writable);
    void (*release)(void *cookie, void *space, void *bo, uint64_t last_fence);
    int (*submit)(void *cookie, void *space, const uint64_t *iova, const uint32_t *dwords, uint32_t count,
        uint64_t *fence);
    int (*wait)(void *cookie, void *space, uint64_t fence, uint64_t timeout_ns);
    uint64_t (*now)(void *cookie);
    void (*status)(void *cookie, void *space, uint64_t *faults, uint64_t *suspends);
    void *(*memory)(void *cookie, void *bo);        /* an allocation's memory for a CPU map, retained */
    void *(*zalloc)(size_t bytes);
    void (*free)(void *p, size_t bytes);
    void *(*lock_new)(void);
    void (*lock_free)(void *lock);
    void (*lock)(void *lock);
    void (*unlock)(void *lock);
};

enum {
    KGD_HANDLES_FIRST = 64,
    KGD_HANDLES_MAX = 4096,
    KGD_TOKEN_BASE = 0x1000,
    KGD_IB_DWORDS_MAX = 0xfffff,        /* CP_INDIRECT_BUFFER's size field */
    KGDE_USED = 1, KGDE_MAPPED = 2, KGDE_IMPORTED = 4, KGDE_CPU = 8,
    KGDC_NONE = 0, KGDC_OPEN = 1, KGDC_CLOSING = 2, KGDC_CLOSED = 3,
};
/* The device's fixed facts (DeviceInfo): this phone's Android DT and the K40 port agree on them */
enum : uint32_t {
    KGD_CHIP_ID = 0x06050002u,          /* A650 */
    KGD_GMEM_BYTES = 0x120000u,
    KGD_HIGHEST_BANK_BIT = 16,
    KGD_UBWC_SWIZZLE = 6,
    KGD_MACROTILE = 1,                  /* eight channels */
    KGD_UBWC_VERSION = 4,
    KGD_INPUT_BITS = 32,                /* bank 1's TCR: 32-bit GPU addresses */
    KGD_OUTPUT_BITS = 36,
};
#define KGD_UCHE_TRAP_BASE 0x1fffffffff000ull

struct KGDEntry {
    void *bo;
    uint64_t iova, bytes, cpu_bytes;
    uint8_t *meta;
    uint32_t gen, flags, meta_bytes, reserved;
};

struct KGDConnection {
    const KGDCore *core;
    void *lock, *space, *task;
    uint64_t va_start, va_size, last_fence;
    KGDEntry *entries;
    uint32_t capacity, live, queues, state, waiters;
    uint32_t calls, refused, probes, tunnelled, released;
    uint64_t sub_iova[KGA_MAX_BATCH_BUFFERS];
    uint32_t sub_dwords[KGA_MAX_BATCH_BUFFERS];
};

static IOReturn
KGDReturn(int error)
{
    switch (error) {
    case 0: return kIOReturnSuccess;
    case EINVAL: case EEXIST: case ERANGE: return kIOReturnBadArgument;
    case ENOMEM: return kIOReturnNoMemory;
    case ENOSPC: return kIOReturnNoResources;
    case ETIMEDOUT: return kIOReturnTimeout;
    case EBUSY: return kIOReturnBusy;
    case ENOTSUP: return kIOReturnUnsupported;
    case EPERM: return kIOReturnNotPermitted;
    case ENODEV: return kIOReturnNotReady;
    case ENXIO: return kIOReturnIOError;        /* the GPU is lost */
    default: return kIOReturnError;
    }
}

/* The exact sizes, by method: what comes in, what goes out */
static const uint16_t kgd_in[KGA_METHODS + 1] = {0, 0, sizeof(kga_bo_alloc), sizeof(kga_bo_map), sizeof(kga_handle),
    sizeof(kga_submit), sizeof(kga_wait), 0, 0, sizeof(kga_metadata), sizeof(kga_metadata), sizeof(kga_queue),
    sizeof(kga_queue), sizeof(kga_cpu_map), sizeof(kga_cpu_unmap), 0, sizeof(kga_bo_import),
    sizeof(kga_submit_batch)};
static const uint16_t kgd_out[KGA_METHODS + 1] = {0, sizeof(kga_params), sizeof(kga_handle), sizeof(kga_bo_map_reply),
    0, sizeof(kga_fence), 0, sizeof(kga_timestamp), sizeof(kga_status), 0, sizeof(kga_metadata), sizeof(kga_queue), 0,
    sizeof(kga_cpu_map_reply), 0, sizeof(kga_device_info), sizeof(kga_handle), sizeof(kga_fence)};

/* A handle's entry, or none: the slot in range and in use, the generation the same */
static KGDEntry *
KGDFind(KGDConnection *c, uint64_t handle)
{
    const uint32_t slot = (uint32_t)handle, gen = (uint32_t)(handle >> 32);
    if (!slot || slot > c->capacity) {
        return nullptr;
    }
    KGDEntry *e = &c->entries[slot - 1];
    return (e->flags & KGDE_USED) && e->gen == gen ? e : nullptr;
}

static uint64_t
KGDHandle(const KGDConnection *c, const KGDEntry *e)
{
    return ((uint64_t)e->gen << 32) | (uint64_t)(e - c->entries + 1);
}

/* A free entry, growing the table (doubling, up to KGD_HANDLES_MAX); under the lock */
static KGDEntry *
KGDSlot(KGDConnection *c)
{
    if (c->live < c->capacity) {
        for (uint32_t i = 0; i < c->capacity; ++i) {
            if (!(c->entries[i].flags & KGDE_USED)) {
                return &c->entries[i];
            }
        }
    }
    if (c->capacity >= KGD_HANDLES_MAX) {
        return nullptr;
    }
    const uint32_t grown = c->capacity * 2;
    auto *e = (KGDEntry *)c->core->zalloc(grown * sizeof(KGDEntry));
    if (!e) {
        return nullptr;
    }
    memcpy(e, c->entries, c->capacity * sizeof(KGDEntry));
    for (uint32_t i = c->capacity; i < grown; ++i) {
        e[i].gen = 1;
    }
    c->core->free(c->entries, c->capacity * sizeof(KGDEntry));
    c->entries = e;
    const uint32_t first = c->capacity;
    c->capacity = grown;
    return &c->entries[first];
}

/* An object handed back to the core: it goes once the connection's work so far has retired */
static void
KGDRelease(KGDConnection *c, KGDEntry *e)
{
    c->core->release(c->core->cookie, c->space, e->bo, c->last_fence);
    if (e->meta) {
        c->core->free(e->meta, KGA_METADATA_BYTES);
    }
    const uint32_t gen = e->gen + 1 ? e->gen + 1 : 1;
    memset(e, 0, sizeof(*e));
    e->gen = gen;
    --c->live;
    ++c->released;
}

static IOReturn
KGDOpen(KGDConnection *c, const KGDCore *core, void *task)
{
    memset(c, 0, sizeof(*c));
    c->core = core;
    c->task = task;
    c->lock = core->lock_new();
    c->entries = (KGDEntry *)core->zalloc(KGD_HANDLES_FIRST * sizeof(KGDEntry));
    if (!c->lock || !c->entries) {
        return kIOReturnNoMemory;
    }
    c->capacity = KGD_HANDLES_FIRST;
    for (uint32_t i = 0; i < c->capacity; ++i) {
        c->entries[i].gen = 1;
    }
    const int error = core->open(core->cookie, task, &c->space, &c->va_start, &c->va_size);
    if (error) {
        return KGDReturn(error);
    }
    c->queues = 1;                      /* queue 0 */
    c->state = KGDC_OPEN;
    return kIOReturnSuccess;
}

/* The space goes back to the core once nothing is waiting in it; not under the lock */
static void
KGDFinish(KGDConnection *c)
{
    c->core->close(c->core->cookie, c->space, c->last_fence);
    c->core->lock(c->lock);
    c->core->free(c->entries, c->capacity * sizeof(KGDEntry));
    c->entries = nullptr;
    c->capacity = 0;
    c->space = nullptr;
    c->state = KGDC_CLOSED;
    c->core->unlock(c->lock);
}

static IOReturn
KGDClose(KGDConnection *c)
{
    c->core->lock(c->lock);
    if (c->state != KGDC_OPEN) {
        c->core->unlock(c->lock);
        return kIOReturnNotOpen;
    }
    c->state = KGDC_CLOSING;
    for (uint32_t i = 0; i < c->capacity; ++i) {
        if (c->entries[i].flags & KGDE_USED) {
            KGDRelease(c, &c->entries[i]);
        }
    }
    const bool finish = !c->waiters;
    c->core->unlock(c->lock);
    if (finish) {
        KGDFinish(c);
    }
    return kIOReturnSuccess;
}

/* After close (or a failed open): the lock goes too */
static void
KGDDestroy(KGDConnection *c)
{
    if (c->state == KGDC_OPEN) {
        KGDClose(c);
    }
    if (c->entries) {
        c->core->free(c->entries, c->capacity * sizeof(KGDEntry));
        c->entries = nullptr;
    }
    if (c->lock) {
        c->core->lock_free(c->lock);
        c->lock = nullptr;
    }
}

/* The CPU-map token's memory (clientMemoryForType), retained by the core, or none */
static void *
KGDMemoryForToken(KGDConnection *c, uint32_t token)
{
    void *memory = nullptr;
    c->core->lock(c->lock);
    const uint32_t slot = token - KGD_TOKEN_BASE;
    if (c->state == KGDC_OPEN && token >= KGD_TOKEN_BASE && slot < c->capacity &&
        (c->entries[slot].flags & (KGDE_USED | KGDE_CPU)) == (KGDE_USED | KGDE_CPU)) {
        memory = c->core->memory(c->core->cookie, c->entries[slot].bo);
    }
    c->core->unlock(c->lock);
    return memory;
}

/* Submit and SubmitBatch: every command buffer inside a mapping of this connection */
static IOReturn
KGDSubmit(KGDConnection *c, const uint8_t *in, uint32_t max, uint8_t *reply)
{
    kga_submit head;
    memcpy(&head, in, offsetof(kga_submit, buffers));
    if (!head.buffer_count || head.buffer_count > max || head.reserved || head.queue >= KGA_MAX_QUEUES ||
        !(c->queues & (1u << head.queue)) || (head.wait_fence && head.wait_fence > c->last_fence)) {
        return kIOReturnBadArgument;
    }
    /* One ring, in order: an earlier fence of this client has retired before anything after it runs */
    for (uint32_t i = 0; i < head.buffer_count; ++i) {
        kga_submit_buffer b;
        memcpy(&b, in + offsetof(kga_submit, buffers) + i * sizeof(b), sizeof(b));
        const KGDEntry *e = KGDFind(c, b.handle);
        if (!e || !(e->flags & KGDE_MAPPED) || !b.bytes || (b.bytes & 3) || (b.iova & 3) ||
            b.bytes / 4 > KGD_IB_DWORDS_MAX || b.iova < e->iova || b.iova - e->iova > e->bytes ||
            b.bytes > e->bytes - (b.iova - e->iova)) {
            return kIOReturnBadArgument;
        }
        c->sub_iova[i] = b.iova;
        c->sub_dwords[i] = (uint32_t)(b.bytes / 4);
    }
    uint64_t fence = 0;
    const int error = c->core->submit(c->core->cookie, c->space, c->sub_iova, c->sub_dwords, head.buffer_count, &fence);
    if (error) {
        return KGDReturn(error);
    }
    c->last_fence = fence;
    const kga_fence f = {fence};
    memcpy(reply, &f, sizeof(f));
    return kIOReturnSuccess;
}

/* One method, its records already the right size; under the lock (WaitFence lets it go to wait) */
static IOReturn
KGDDispatch(KGDConnection *c, uint32_t method, const uint8_t *in, uint8_t *out)
{
    const KGDCore *k = c->core;
    switch (method) {
    case KGA_QUERY: {
        kga_params p = {KGA_VERSION, KGD_INPUT_BITS, KGD_OUTPUT_BITS, KGA_PARAMS_HOST_IMPORT | KGA_PARAMS_SUBMIT_BATCH,
            1ull << KGA_MAX_BO_SHIFT};
        memcpy(out, &p, sizeof(p));
        return kIOReturnSuccess;
    }
    case KGA_GET_DEVICE_INFO: {
        kga_device_info d = {KGD_CHIP_ID, KGD_GMEM_BYTES, 0, KGD_UCHE_TRAP_BASE, c->va_start, c->va_size,
            KGD_HIGHEST_BANK_BIT, KGD_UBWC_SWIZZLE, KGD_MACROTILE, KGD_UBWC_VERSION, KGA_DEVICE_CLIENT_IOVA, 0};
        memcpy(out, &d, sizeof(d));
        return kIOReturnSuccess;
    }
    case KGA_BO_ALLOC: {
        kga_bo_alloc a;
        memcpy(&a, in, sizeof(a));
        if (!a.bytes || (a.bytes & 4095) || a.bytes > (1ull << KGA_MAX_BO_SHIFT) || a.align_log2 < 12 ||
            a.align_log2 > 24 || a.contiguous > 1) {
            return kIOReturnBadArgument;
        }
        KGDEntry *e = KGDSlot(c);
        if (!e) {
            return kIOReturnNoResources;
        }
        void *bo = nullptr;
        uint64_t cpu_bytes = 0;
        const int error = k->alloc(k->cookie, c->space, a.bytes, a.align_log2, a.contiguous, &bo, &cpu_bytes);
        if (error) {
            return KGDReturn(error);
        }
        e->bo = bo;
        e->bytes = a.bytes;
        e->cpu_bytes = cpu_bytes;
        e->flags = KGDE_USED;
        ++c->live;
        const kga_handle h = {KGDHandle(c, e)};
        memcpy(out, &h, sizeof(h));
        return kIOReturnSuccess;
    }
    case KGA_BO_IMPORT: {
        kga_bo_import a;
        memcpy(&a, in, sizeof(a));
        if (!a.bytes || (a.bytes & 4095) || (a.address & 4095) || a.bytes > (1ull << KGA_MAX_BO_SHIFT) ||
            a.address + a.bytes < a.address) {
            return kIOReturnBadArgument;
        }
        KGDEntry *e = KGDSlot(c);
        if (!e) {
            return kIOReturnNoResources;
        }
        void *bo = nullptr;
        const int error = k->import(k->cookie, c->space, a.address, a.bytes, &bo);
        if (error) {
            return KGDReturn(error);
        }
        e->bo = bo;
        e->bytes = a.bytes;
        e->flags = KGDE_USED | KGDE_IMPORTED;
        ++c->live;
        const kga_handle h = {KGDHandle(c, e)};
        memcpy(out, &h, sizeof(h));
        return kIOReturnSuccess;
    }
    case KGA_BO_MAP: {
        kga_bo_map m;
        memcpy(&m, in, sizeof(m));
        KGDEntry *e = KGDFind(c, m.handle);
        if (m.writeback == 1) {
            return kIOReturnUnsupported;        /* no IO-coherent memory yet */
        }
        if (!e || (e->flags & KGDE_MAPPED) || (m.iova & 4095) || !(m.permissions & 1) || (m.permissions & ~3u) ||
            m.writeback || (m.shareability != 2 && m.shareability != 3) || m.reserved || m.iova < c->va_start ||
            m.iova - c->va_start > c->va_size || e->bytes > c->va_size - (m.iova - c->va_start)) {
            return kIOReturnBadArgument;
        }
        const int error = k->map(k->cookie, c->space, e->bo, m.iova, (m.permissions >> 1) & 1);
        if (error) {
            return KGDReturn(error);
        }
        e->iova = m.iova;
        e->flags |= KGDE_MAPPED;
        const kga_bo_map_reply r = {m.iova};
        memcpy(out, &r, sizeof(r));
        return kIOReturnSuccess;
    }
    case KGA_BO_FREE: {
        kga_handle h;
        memcpy(&h, in, sizeof(h));
        KGDEntry *e = KGDFind(c, h.handle);
        if (!e) {
            return kIOReturnBadArgument;
        }
        KGDRelease(c, e);
        return kIOReturnSuccess;
    }
    case KGA_SUBMIT:
        return KGDSubmit(c, in, KGA_MAX_BUFFERS, out);
    case KGA_SUBMIT_BATCH:
        return KGDSubmit(c, in, KGA_MAX_BATCH_BUFFERS, out);
    case KGA_GET_TIMESTAMP: {
        const kga_timestamp t = {k->now(k->cookie)};
        memcpy(out, &t, sizeof(t));
        return kIOReturnSuccess;
    }
    case KGA_GET_STATUS: {
        kga_status s = {};
        k->status(k->cookie, c->space, &s.faults, &s.suspends);
        memcpy(out, &s, sizeof(s));
        return kIOReturnSuccess;
    }
    case KGA_SET_METADATA: {
        kga_metadata m;
        memcpy(&m, in, sizeof(m));
        KGDEntry *e = KGDFind(c, m.handle);
        if (!e || m.bytes > KGA_METADATA_BYTES || m.reserved) {
            return kIOReturnBadArgument;
        }
        if (!e->meta && !(e->meta = (uint8_t *)k->zalloc(KGA_METADATA_BYTES))) {
            return kIOReturnNoMemory;
        }
        memset(e->meta, 0, KGA_METADATA_BYTES);
        memcpy(e->meta, m.text, m.bytes);
        e->meta_bytes = m.bytes;
        return kIOReturnSuccess;
    }
    case KGA_GET_METADATA: {
        kga_metadata m;
        memcpy(&m, in, sizeof(m));
        const KGDEntry *e = KGDFind(c, m.handle);
        if (!e || m.bytes > KGA_METADATA_BYTES || m.reserved) {
            return kIOReturnBadArgument;
        }
        if (e->meta_bytes > m.bytes) {
            return kIOReturnNoSpace;
        }
        memset(m.text, 0, sizeof(m.text));
        if (e->meta) {
            memcpy(m.text, e->meta, e->meta_bytes);
        }
        m.bytes = e->meta_bytes;
        memcpy(out, &m, sizeof(m));
        return kIOReturnSuccess;
    }
    case KGA_CREATE_QUEUE: {
        kga_queue q;
        memcpy(&q, in, sizeof(q));
        if (q.queue) {
            return kIOReturnBadArgument;
        }
        for (uint32_t id = 1; id < KGA_MAX_QUEUES; ++id) {
            if (!(c->queues & (1u << id))) {
                c->queues |= 1u << id;
                q.queue = id;
                memcpy(out, &q, sizeof(q));
                return kIOReturnSuccess;
            }
        }
        return kIOReturnNoResources;
    }
    case KGA_CLOSE_QUEUE: {
        kga_queue q;
        memcpy(&q, in, sizeof(q));
        if (!q.queue || q.queue >= KGA_MAX_QUEUES || !(c->queues & (1u << q.queue))) {
            return kIOReturnBadArgument;
        }
        c->queues &= ~(1u << q.queue);
        return kIOReturnSuccess;
    }
    case KGA_BO_CPU_MAP: {
        kga_cpu_map m;
        memcpy(&m, in, sizeof(m));
        KGDEntry *e = KGDFind(c, m.handle);
        if (!e || (e->flags & KGDE_IMPORTED)) {
            return kIOReturnBadArgument;        /* an import keeps the caller's own mapping */
        }
        e->flags |= KGDE_CPU;
        const kga_cpu_map_reply r = {(uint32_t)(KGD_TOKEN_BASE + (e - c->entries)), 0, e->cpu_bytes};
        memcpy(out, &r, sizeof(r));
        return kIOReturnSuccess;
    }
    case KGA_BO_CPU_UNMAP: {
        kga_cpu_unmap m;
        memcpy(&m, in, sizeof(m));
        KGDEntry *e = KGDFind(c, m.handle);
        if (!e || m.reserved || !(e->flags & KGDE_CPU) || m.token != KGD_TOKEN_BASE + (uint32_t)(e - c->entries)) {
            return kIOReturnBadArgument;
        }
        e->flags &= ~KGDE_CPU;
        return kIOReturnSuccess;
    }
    default:
        return kIOReturnUnsupported;
    }
}

/* WaitFence: checked under the lock, then waited for without it */
static IOReturn
KGDWait(KGDConnection *c, const uint8_t *in)
{
    kga_wait w;
    memcpy(&w, in, sizeof(w));
    if (!w.fence || w.fence > c->last_fence) {
        c->core->unlock(c->lock);
        return kIOReturnBadArgument;
    }
    ++c->waiters;
    void *space = c->space;
    c->core->unlock(c->lock);
    const int error = c->core->wait(c->core->cookie, space, w.fence, w.timeout_ns);
    c->core->lock(c->lock);
    const bool finish = !--c->waiters && c->state == KGDC_CLOSING;
    c->core->unlock(c->lock);
    if (finish) {
        KGDFinish(c);
    }
    return KGDReturn(error);
}

/* One method by number, its records exactly their size */
static IOReturn
KGDMethod(KGDConnection *c, uint32_t method, const void *in, uint32_t in_size, void *out, uint32_t out_size)
{
    if (!method || method > KGA_METHODS) {
        return kIOReturnUnsupported;
    }
    if (in_size != kgd_in[method] || out_size != kgd_out[method] || (in_size && !in) || (out_size && !out)) {
        return kIOReturnBadArgument;
    }
    c->core->lock(c->lock);
    if (c->state != KGDC_OPEN) {
        c->core->unlock(c->lock);
        return kIOReturnNotOpen;
    }
    if (method == KGA_WAIT_FENCE) {
        return KGDWait(c, (const uint8_t *)in);         /* unlocks */
    }
    const IOReturn result = KGDDispatch(c, method, (const uint8_t *)in, (uint8_t *)out);
    c->core->unlock(c->lock);
    return result;
}

/* An external method: the tunnel's header if it starts with 'NTNL', else the selector is the method */
static IOReturn
KGDCall(KGDConnection *c, uint32_t selector, const void *in, uint32_t in_size, void *out, uint32_t out_size)
{
    IOReturn result;
    __atomic_add_fetch(&c->calls, 1, __ATOMIC_RELAXED);
    uint32_t head[2] = {};
    if (in && in_size >= sizeof(head)) {
        memcpy(head, in, sizeof(head));
    }
    if (in && in_size >= sizeof(head) && head[0] == KGA_TUNNEL_MAGIC) {
        if (head[1] == KGA_PROBE) {
            __atomic_add_fetch(&c->probes, 1, __ATOMIC_RELAXED);
            return in_size == sizeof(head) && !out_size ? kIOReturnSuccess : kIOReturnBadArgument;
        }
        __atomic_add_fetch(&c->tunnelled, 1, __ATOMIC_RELAXED);
        result = KGDMethod(c, head[1], (const uint8_t *)in + sizeof(head), in_size - (uint32_t)sizeof(head), out, out_size);
    } else {
        result = KGDMethod(c, selector, in, in_size, out, out_size);
    }
    if (result) {
        __atomic_add_fetch(&c->refused, 1, __ATOMIC_RELAXED);
    }
    return result;
}
#endif /* KEBAB_GPU_ABI_DECODER_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Client.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_CLIENT_H
#define KEBAB_NATIVE_A650_CLIENT_H
/*
 * kebab 0059: stage 2 step 5, the user client's core (KGDCore for KebabGpuAbiDecoder.h) and GPUCLIENT
 * (console, once per boot, after GPUFAST, GPU-ending; <kern/kebab_gpu_client.h>). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Fault.h. It runs on GPUFENCE's engine
 * (KebabNativeA650Fence.h) with GPUFAST's cheap gate, from where GPUFAST left the CP, and builds on
 * GPUMAP's buffers and table entries (KGMAlloc(), KGMTableEntry()), GPUSPACE's switch (drain,
 * TTBR0 with kvg_space_ttbr0, TLBIASID, TLBSYNC) and GPUFAULT's classified stop.
 *
 * The core: a space per connection, with its own table and ASID (16 + slot) and the window
 * [16 MiB, 2 GiB) the client places its objects in. Its root entry 2 holds the kernel's ring, SQE
 * and fence pages in a third-level table of its own: the ring read-only and the fence page
 * read/write, both privileged-only (AP[1] clear), the SQE's eight pages as in the kernel's table
 * (CP_APRIV_CNTL leaves its instruction fetch unprivileged). The kernel's IB page and region 4 are
 * not there. CP_APRIV_CNTL
 * (0x6e since GPUCP) makes the ring's fetch, its packets and the RPTR write-back privileged; a
 * command buffer's accesses are not, so a client can neither read the ring nor write a fence. The
 * kernel's own table is left as it is: the kernel's command buffers still write region 4 and the
 * fence page's marker word.
 *
 * Objects are whole 16 KiB CPU pages mapped as 4 KiB GPU pages (only as many as asked for), read
 * or read/write, executable, non-cacheable. An import pins the caller's whole 16 KiB pages and
 * maps only its 4 KiB ones. A submission is CACHE_INVALIDATE, one CP_INDIRECT_BUFFER per command
 * buffer and a fence, behind a table switch when the client changes (the CP drained and idle
 * first, as GPUSPACE does). A released object is unmapped (leaves cleared, TLBIASID) and freed once
 * the fence it was released with has retired; a closed space once its last fence has, after which
 * its ASID's TLB entries are dropped and the kernel's table is back if it was installed.
 *
 * A fault, a hang or any GPU error ends the GPU for the boot (recovery is step 7): it is blamed on
 * the client whose table was installed, as all work since a switch is that client's, and nothing
 * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside
 * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.
 *
 * Memory stores: client tables, objects, region 5's spare word read only. SMMU stores: bank 1's
 * TTBR0, TLBIASID, TLBSYNC. GPU stores: GPUFENCE's (the mask, the latch clear, CP_RB_WPTR).
 */
#include <kern/kebab_gpu_abi.h>
#include <kern/kebab_gpu_client.h>
#include "KebabGpuAbiDecoder.h"

enum {
    KUC_START = (KGF_END + KEBAB_GPU_FENCE_TOTAL * KEBAB_GPU_FENCE_WORDS) % KEBAB_GPU_FENCE_RING,
    KUC_FIRST = KGF_LAST_SEQUENCE + KEBAB_GPU_FENCE_TOTAL + 1,
    KUC_PAGE = 4096,
    KUC_CPU_PAGE = 16384,
    KUC_CHUNKS = 64,                    /* 16 KiB table chunks per space: 256 table pages */
    KUC_KERNEL_ROOT = 2,                /* 0x90000000: root entry 2, second-level entry 128 */
    KUC_KERNEL_L2 = 128,
    KUC_RING_L3 = 0,
    KUC_SQE_L3 = 8,
    KUC_SQE_PAGES = 8,                  /* the SQE's 31,960 bytes: regions 2 and 3, 16 KiB each */
    KUC_FENCE_L3 = 32,
    KUC_RING_LIMIT = KEBAB_GPU_FENCE_RING - 32,
    KUC_INFLIGHT = 64,
    KUC_WORDS_MAX = 2 + 4 * KGA_MAX_BATCH_BUFFERS + KEBAB_GPU_FENCE_WORDS,
    KUC_IDLE_POLLS = 50,                /* x 10 us */
    KUC_TLB_POLLS = 2000,               /* x 1 us, as GPUVM */
    KUC_DRAIN_MS = 2000,
    KUC_CACHE_INVALIDATE = 0x31,
    KUC_KERNEL_ASID = 2,
    KUC_FENCE_SPARE = (KEBAB_GPU_CLIENT_PRIV_IOVA - 0x90020000u) / 4,
};
static_assert(KUC_START == 215 && KUC_FIRST == 20010, "the ring as GPUFAST leaves it");
static_assert(KUC_WORDS_MAX < KUC_RING_LIMIT, "one submission fits the ring");
static_assert((0x90000000u >> 30) == KUC_KERNEL_ROOT && ((0x90000000u >> 21) & 511) == KUC_KERNEL_L2,
    "the kernel's block");
static_assert(KEBAB_GPU_CLIENT_VA_END <= (uint32_t)KUC_KERNEL_ROOT << 30 && !(KEBAB_GPU_CLIENT_VA_START & 0xfff),
    "the window ends below the kernel's root entry");
static_assert(KUC_FENCE_SPARE == 64, "a word of the fence page no one uses");

struct KUCSpace;
struct KUCBo {
    KUCSpace *space;
    void *memory;                       /* IOBufferMemoryDescriptor, or an import's IOMemoryDescriptor */
    uintptr_t cpu;                      /* the kernel's address of an allocation */
    uint64_t *pa;                       /* each 4 KiB GPU page */
    uint64_t bytes, cpu_bytes, iova, release_fence;
    uint32_t pages, mapped, writable, imported, prepared, pa_bytes;
    KUCBo *next;
};
struct KUCSpace {
    uint32_t used, slot, asid, closing, chunks, pages_used, bos, reserved;
    void *task;
    volatile uint64_t *root;
    uint64_t root_pa, ttbr0, faults, last_fence, close_fence;
    KGMBuffer chunk[KUC_CHUNKS];
};

static kebab_gpu_client_observation *kuc_observation;
static uint32_t kuc_once;
static int kuc_result = EAGAIN;
static IOLock *kuc_lock;                /* the core's state; taken under a connection's lock, never the other way */
static uint32_t kuc_live, kuc_lost, kuc_blamed;
static KUCSpace kuc_space[KEBAB_GPU_CLIENT_SPACES];
static KUCSpace *kuc_installed;         /* bank 1's table: a client's, or none (the kernel's) */
static KUCBo *kuc_grave;                /* released, waiting for their fence */
static KUCBo *kuc_kept;                 /* released, but the GPU was lost before they could go */
static uint64_t kuc_next_fence, kuc_kernel_ttbr0;
static uint64_t kuc_ring_leaf, kuc_sqe_leaf[KUC_SQE_PAGES], kuc_fence_leaf;    /* for client tables */
static struct { uint32_t seq, words; } kuc_ring[KUC_INFLIGHT];
static uint32_t kuc_ring_head, kuc_ring_count, kuc_ring_words;
static uint32_t kuc_words[KUC_WORDS_MAX];

static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);
static int KUCMemImport(KUCBo *, void *task, uint64_t address);
static void KUCMemFree(KUCBo *);
static void KUCMemRetain(void *memory);
static void KUCMemRelease(void *memory);
static int KUCClassRegistered(void);
extern "C" int kebab_rpmh_gpu_cp_client(KebabA650CpOwnerToken *, uint32_t *, uint32_t *);

#ifndef KGF_HOST
#include <IOKit/IOBufferMemoryDescriptor.h>
extern "C" task_t kernel_task;
#define KUC_LOOPBACK_TASK ((void *)kernel_task)
/* Whole 16 KiB pages; one physical span if asked */
static int
KUCMemAlloc(KUCBo *b, uint32_t contiguous, uint64_t align)
{
    IOBufferMemoryDescriptor *m = IOBufferMemoryDescriptor::withOptions(kIODirectionInOut | kIOMemoryMapperNone |
        (contiguous ? kIOMemoryPhysicallyContiguous : 0), b->cpu_bytes, align);
    if (!m) {
        return ENOMEM;
    }
    b->memory = m;
    b->cpu = (uintptr_t)m->getBytesNoCopy();
    if (m->getLength() != b->cpu_bytes || !b->cpu || (b->cpu & (KUC_CPU_PAGE - 1))) {
        return EFAULT;
    }
    if (m->prepare(kIODirectionInOut)) {
        return EIO;
    }
    b->prepared = 1;
    for (uint32_t i = 0; i < b->pages; ++i) {
        IOByteCount extent = 0;
        const uint64_t pa = m->getPhysicalSegment((IOByteCount)i * KUC_PAGE, &extent, kIOMemoryMapperNone);
        if (!pa || (pa & (KUC_PAGE - 1)) || extent < KUC_PAGE || pa < 0x20000 || pa > KG_PA_LIMIT - KUC_PAGE ||
            (contiguous && i && pa != b->pa[0] + (uint64_t)i * KUC_PAGE)) {
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    memset((void *)b->cpu, 0, b->cpu_bytes);
    KGMClean(b->cpu, (uint32_t)b->cpu_bytes);
    return 0;
}
/* The caller's whole 16 KiB pages pinned; only the 4 KiB pages asked for are the object's */
static int
KUCMemImport(KUCBo *b, void *task, uint64_t address)
{
    const uint64_t first = address & ~(uint64_t)(KUC_CPU_PAGE - 1);
    const uint64_t end = (address + b->bytes + KUC_CPU_PAGE - 1) & ~(uint64_t)(KUC_CPU_PAGE - 1);
    IOMemoryDescriptor *m = IOMemoryDescriptor::withAddressRange(first, end - first, kIODirectionInOut, (task_t)task);
    if (!m) {
        return ENOMEM;
    }
    b->memory = m;
    if (m->prepare(kIODirectionInOut)) {
        return EFAULT;
    }
    b->prepared = 1;
    for (uint32_t i = 0; i < b->pages; ++i) {
        IOByteCount extent = 0;
        const uint64_t pa = m->getPhysicalSegment((IOByteCount)(address - first) + (IOByteCount)i * KUC_PAGE, &extent,
            kIOMemoryMapperNone);
        if (!pa || (pa & (KUC_PAGE - 1)) || extent < KUC_PAGE || pa < 0x20000 || pa > KG_PA_LIMIT - KUC_PAGE) {
            return EFAULT;
        }
        b->pa[i] = pa;
    }
    return 0;
}
static void KUCMemRetain(void *memory) { ((IOMemoryDescriptor *)memory)->retain(); }
static void KUCMemRelease(void *memory) { ((IOMemoryDescriptor *)memory)->release(); }
static void
KUCMemFree(KUCBo *b)
{
    auto *m = (IOMemoryDescriptor *)b->memory;
    if (m) {
        if (b->prepared) {
            m->complete(kIODirectionInOut);
        }
        m->release();
    }
    b->memory = nullptr;
    b->prepared = 0;
}
#endif /* !KGF_HOST */

static kebab_gpu_client_detail *
KUCD(void)
{
    return &kuc_observation->detail;
}

static bool
KUCRetired(uint64_t fence, uint32_t retired)
{
    return (int32_t)(retired - (uint32_t)fence) >= 0;
}

/* Under kuc_lock: the GPU lost, blamed on the client whose table was installed */
static void
KUCLose(int why)
{
    if (!kuc_lost) {
        kuc_lost = (uint32_t)(why ? why : EIO);
    }
    if (!kuc_blamed) {
        kuc_blamed = 1;
        if (kuc_installed) {
            ++kuc_installed->faults;
        }
    }
}

/* Under kuc_lock: the engine's verdict taken in; ENXIO once the GPU is lost */
static int
KUCCheck(void)
{
    const int verdict = (int)__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    if (verdict) {
        KUCLose(verdict);
    }
    return kuc_lost ? ENXIO : 0;
}

/* Until `seq` retires, the GPU is lost, or the time is up. Retired first: a fence that completed
 * before the GPU was lost still completed. */
static int
KUCWaitSeq(uint32_t seq, uint64_t timeout_ns)
{
    const uint64_t begin = mach_absolute_time();
    for (;;) {
        if ((int32_t)(__atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) - seq) >= 0) {
            return 0;
        }
        if (__atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE) || __atomic_load_n(&kuc_lost, __ATOMIC_ACQUIRE)) {
            return ENXIO;
        }
        const uint64_t spent = KGFNs(begin, mach_absolute_time());
        if (spent >= timeout_ns) {
            return ETIMEDOUT;
        }
        uint64_t ms = (timeout_ns - spent + NSEC_PER_MSEC - 1) / NSEC_PER_MSEC;
        if (ms > KGF_IDLE_MS) {
            ms = KGF_IDLE_MS;
        }
        assert_wait_timeout((event_t)&kgf_retired, THREAD_UNINT, (uint32_t)ms, NSEC_PER_MSEC);
        if ((int32_t)(__atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) - seq) >= 0 ||
            __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE)) {
            clear_wait(current_thread(), THREAD_AWAKENED);
        } else {
            thread_block(THREAD_CONTINUE_NULL);
        }
    }
}

/* Bank 1's TLB for one ASID, then a sync; under kgf_lock after a gate pass */
static int
KUCTlb(uint32_t asid, uint32_t *polls)
{
    ++KUCD()->tlbi;
    int error = kebab_a650_gpu_oob_vm_ready_locked(&kvg_native.owner);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x9610, asid);   /* CB1 TLBIASID */
    }
    KVGNativeBarrier(NULL);
    if (!error) {
        error = KVGNativeWrite32(&kvg_native, 0x97f0, 0);      /* CB1 TLBSYNC */
    }
    KVGNativeBarrier(NULL);
    for (uint32_t i = 0; !error && i < KUC_TLB_POLLS; ++i) {
        uint32_t status = 1;
        error = KHO_VM_R32(&kvg_native.owner, 0x97f4, &status); /* CB1 TLBSTATUS */
        ++*polls;
        if (!error && !(status & 1)) {
            return 0;
        }
        IODelay(1);
    }
    return error ? error : ETIMEDOUT;
}

/* Under kuc_lock: bank 1 to space s's table (none: the kernel's), with the CP drained and idle and
 * the full gate passing before and after, as GPUSPACE switches */
static int
KUCSwitch(KUCSpace *s)
{
    auto *d = KUCD();
    const uint32_t last = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    int error = KUCWaitSeq(last, (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC);
    kebab_gpu_irq_sample idle = {};
    for (uint32_t n = 0; !error; ++n) {
        IOLockLock(kgf_lock);
        error = KGQSample(&idle);
        IOLockUnlock(kgf_lock);
        ++d->idle_polls;
        if (!error && KGQFaulted(&idle, KEBAB_GPU_IRQ_TS_BIT)) {
            error = EIO;
        }
        if (error || (idle.fence == last && idle.wptr == kgf_wptr && idle.rptr == idle.wptr &&
            idle.shadow == idle.wptr && !(idle.status & ~1u))) {
            break;
        }
        if (n >= KUC_IDLE_POLLS) {
            error = EBUSY;
            break;
        }
        IODelay(10);
    }
    if (error) {
        return error;
    }
    const uint64_t ttbr0 = s ? s->ttbr0 : kuc_kernel_ttbr0;
    uint64_t back = 0;
    IOLockLock(kgf_lock);
    error = KCPNativeGate(&kcp_native);
    if (!error) {
        kvg_space_ttbr0 = s ? ttbr0 : 0;
        error = KVGNativeWrite64(&kvg_native, 0x9020, ttbr0);   /* CB1 TTBR0 */
        KVGNativeBarrier(NULL);
    }
    if (!error) {
        error = KVGNativeRead64(&kvg_native, 0x9020, &back);
    }
    if (!error && ((back ^ ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        error = EIO;
    }
    if (!error) {
        error = KUCTlb(s ? s->asid : (uint32_t)KUC_KERNEL_ASID, &d->switch_tlb_polls);
    }
    if (!error) {
        error = KCPNativeGate(&kcp_native);
    }
    IOLockUnlock(kgf_lock);
    if (!error) {
        kuc_installed = s;
        ++d->switches;
    }
    return error;
}

/* A zeroed table page from space s's chunks (four to a 16 KiB chunk) */
static int
KUCTablePage(KUCSpace *s, uint64_t *pa, volatile uint64_t **cpu)
{
    if (s->pages_used == s->chunks * 4) {
        if (s->chunks == KUC_CHUNKS) {
            return ENOSPC;
        }
        if (KGMAlloc(&s->chunk[s->chunks], KUC_CPU_PAGE)) {
            KGMFree(&s->chunk[s->chunks]);
            return ENOMEM;
        }
        KGMClean(s->chunk[s->chunks].cpu, KUC_CPU_PAGE);
        ++s->chunks;
    }
    const uint32_t k = s->pages_used++;
    *pa = s->chunk[k / 4].pa[0] + (uint64_t)(k % 4) * KUC_PAGE;
    *cpu = (volatile uint64_t *)(s->chunk[k / 4].cpu + (k % 4) * KUC_PAGE);
    ++KUCD()->table_pages;
    return 0;
}

/* The CPU's view of the table an entry points to, if it is one of this space's pages */
static volatile uint64_t *
KUCTableCpu(const KUCSpace *s, uint64_t entry)
{
    if ((entry & 3) != 3) {
        return nullptr;
    }
    const uint64_t pa = entry & KG_PTE_PA;
    for (uint32_t i = 0; i < s->chunks; ++i) {
        if (pa >= s->chunk[i].pa[0] && pa - s->chunk[i].pa[0] < KUC_CPU_PAGE) {
            return (volatile uint64_t *)(s->chunk[i].cpu + (uintptr_t)(pa - s->chunk[i].pa[0]));
        }
    }
    return nullptr;
}

/* The leaf for va in space s, making its tables if asked */
static volatile uint64_t *
KUCLeaf(KUCSpace *s, uint32_t va, bool make, int *error)
{
    volatile uint64_t *table = s->root;
    for (unsigned level = 0; level < 2; ++level) {
        const unsigned index = level ? (va >> 21) & 511 : va >> 30;
        if (!table[index]) {
            uint64_t pa = 0;
            volatile uint64_t *cpu = nullptr;
            if (!make) {
                return nullptr;
            }
            *error = KUCTablePage(s, &pa, &cpu);
            if (*error) {
                return nullptr;
            }
            table[index] = KGMTableEntry(pa);
            KGMClean((uintptr_t)&table[index], 8);
        }
        table = KUCTableCpu(s, table[index]);
        if (!table) {
            *error = EFAULT;
            return nullptr;
        }
    }
    return &table[(va >> 12) & 511];
}

/* Leaves cleared and cleaned, one third-level table at a time */
static void
KUCUnmapLeaves(KUCBo *b)
{
    volatile uint64_t *run = nullptr;
    for (uint32_t i = 0; i < b->pages; ++i) {
        int error = 0;
        const uint32_t va = (uint32_t)(b->iova + (uint64_t)i * KUC_PAGE);
        volatile uint64_t *leaf = KUCLeaf(b->space, va, false, &error);
        if (leaf) {
            *leaf = 0;
            if (!run) {
                run = leaf;
            }
        }
        if (run && (i + 1 == b->pages || !(((va >> 12) + 1) & 511))) {
            KGMClean((uintptr_t)run, (uint32_t)((leaf ? leaf : run) - run + 1) * 8);
            run = nullptr;
        }
    }
    b->mapped = 0;
    KUCD()->pages_unmapped += b->pages;
}

static void
KUCBoFree(KUCBo *b)
{
    KUCMemFree(b);
    if (b->pa) {
        IOFree(b->pa, b->pa_bytes);
    }
    if (b->space) {
        --b->space->bos;
    }
    IOFree(b, sizeof(*b));
}

static void KUCFreeSpaces(void);

/* Under kuc_lock: released objects whose fence has retired are unmapped (their ASIDs' TLB entries
 * dropped) and freed; closed spaces too. Nothing once the GPU is lost. */
static void
KUCReap(void)
{
    auto *d = KUCD();
    if (kuc_lost) {
        return;
    }
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    uint32_t asids = 0;
    KUCBo *done = nullptr, **link = &kuc_grave;
    while (*link) {
        KUCBo *b = *link;
        if (KUCRetired(b->release_fence, retired)) {
            *link = b->next;
            if (b->mapped) {
                KUCUnmapLeaves(b);
                asids |= 1u << b->space->slot;
            }
            b->next = done;
            done = b;
        } else {
            link = &b->next;
        }
    }
    int error = 0;
    if (asids) {
        IOLockLock(kgf_lock);
        error = KCPFastGate();
        for (uint32_t slot = 0; !error && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
            if (asids & (1u << slot)) {
                error = KUCTlb(kuc_space[slot].asid, &d->unmap_tlb_polls);
            }
        }
        IOLockUnlock(kgf_lock);
    }
    while (done) {
        KUCBo *b = done;
        done = b->next;
        if (error) {
            b->next = kuc_kept;
            kuc_kept = b;
            ++d->bos_kept;
        } else {
            KUCBoFree(b);
            ++d->bos_freed;
        }
    }
    if (error) {
        KUCLose(error);
        return;
    }
    KUCFreeSpaces();
}

/* Under kuc_lock: a closed space with no objects and its last fence retired goes: the kernel's table
 * back if it was installed, else its ASID's TLB entries dropped; then its table pages */
static void
KUCFreeSpaces(void)
{
    auto *d = KUCD();
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES && !kuc_lost; ++slot) {
        KUCSpace *s = &kuc_space[slot];
        if (!s->used || !s->closing || s->bos ||
            !KUCRetired(s->close_fence, __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE))) {
            continue;
        }
        int error = kuc_installed == s ? KUCSwitch(nullptr) : 0;
        if (!error) {
            IOLockLock(kgf_lock);
            error = KCPFastGate();
            if (!error) {
                error = KUCTlb(s->asid, &d->unmap_tlb_polls);
            }
            IOLockUnlock(kgf_lock);
        }
        if (error) {
            KUCLose(error);
            return;
        }
        for (uint32_t i = 0; i < s->chunks; ++i) {
            KGMFree(&s->chunk[i]);
        }
        memset(s, 0, sizeof(*s));
        ++d->spaces_freed;
    }
}

/* ---- the core's calls (KGDCore) ---- */
static int
KUCUsable(const KUCSpace *s)
{
    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE) || !s) {
        return ENODEV;
    }
    return s->used && !s->closing ? 0 : EINVAL;
}

static int
KUCOpenOp(void *, void *task, void **space, uint64_t *va_start, uint64_t *va_size)
{
    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE)) {
        return ENODEV;
    }
    auto *d = KUCD();
    IOLockLock(kuc_lock);
    int error = KUCCheck();
    KUCSpace *s = nullptr;
    for (uint32_t slot = 0; !error && !s && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        if (!kuc_space[slot].used) {
            s = &kuc_space[slot];
            memset(s, 0, sizeof(*s));
            s->used = 1;
            s->slot = slot;
            s->asid = KEBAB_GPU_CLIENT_ASID_BASE + slot;
            s->task = task;
        }
    }
    if (!error && !s) {
        error = ENOSPC;
    }
    uint64_t root = 0, l2 = 0, l3 = 0;
    volatile uint64_t *l2_cpu = nullptr, *l3_cpu = nullptr;
    if (!error) {
        error = KUCTablePage(s, &root, &s->root);
    }
    if (!error) {
        error = KUCTablePage(s, &l2, &l2_cpu);
    }
    if (!error) {
        error = KUCTablePage(s, &l3, &l3_cpu);
    }
    if (!error) {
        /* The kernel's pages in a third-level table of this space's own */
        s->root[KUC_KERNEL_ROOT] = KGMTableEntry(l2);
        l2_cpu[KUC_KERNEL_L2] = KGMTableEntry(l3);
        l3_cpu[KUC_RING_L3] = kuc_ring_leaf;
        for (uint32_t i = 0; i < KUC_SQE_PAGES; ++i) {
            l3_cpu[KUC_SQE_L3 + i] = kuc_sqe_leaf[i];
        }
        l3_cpu[KUC_FENCE_L3] = kuc_fence_leaf;
        KGMClean(s->chunk[0].cpu, KUC_CPU_PAGE);
        s->root_pa = root;
        s->ttbr0 = root | ((uint64_t)s->asid << 48);
        *space = s;
        *va_start = KEBAB_GPU_CLIENT_VA_START;
        *va_size = KEBAB_GPU_CLIENT_VA_END - KEBAB_GPU_CLIENT_VA_START;
        ++d->spaces_opened;
    } else if (s) {
        for (uint32_t i = 0; i < s->chunks; ++i) {
            KGMFree(&s->chunk[i]);
        }
        memset(s, 0, sizeof(*s));
    }
    IOLockUnlock(kuc_lock);
    return error;
}

static void
KUCCloseOp(void *, void *space, uint64_t last_fence)
{
    auto *s = (KUCSpace *)space;
    IOLockLock(kuc_lock);
    if (s && s->used && !s->closing) {
        s->closing = 1;
        s->close_fence = last_fence;
        KUCCheck();
        KUCReap();
    }
    IOLockUnlock(kuc_lock);
}

static KUCBo *
KUCNewBo(KUCSpace *s, uint64_t bytes)
{
    auto *b = (KUCBo *)IOMalloc(sizeof(KUCBo));
    if (!b) {
        return nullptr;
    }
    memset(b, 0, sizeof(*b));
    b->space = s;
    b->bytes = bytes;
    b->cpu_bytes = (bytes + KUC_CPU_PAGE - 1) & ~(uint64_t)(KUC_CPU_PAGE - 1);
    b->pages = (uint32_t)(bytes / KUC_PAGE);
    b->pa_bytes = b->pages * 8;
    b->pa = (uint64_t *)IOMalloc(b->pa_bytes);
    if (!b->pa) {
        IOFree(b, sizeof(*b));
        return nullptr;
    }
    memset(b->pa, 0, b->pa_bytes);
    ++s->bos;
    return b;
}

static int
KUCAllocOp(void *, void *space, uint64_t bytes, uint32_t align_log2, uint32_t contiguous, void **bo, uint64_t *cpu_bytes)
{
    auto *s = (KUCSpace *)space;
    if (!bytes || (bytes & (KUC_PAGE - 1)) || bytes > (1ull << KGA_MAX_BO_SHIFT) || align_log2 > 24) {
        return EINVAL;
    }
    IOLockLock(kuc_lock);
    int error = KUCUsable(s);
    if (!error) {
        error = KUCCheck();
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (!error) {
        const uint64_t align = contiguous && align_log2 > 14 ? 1ull << align_log2 : (uint64_t)KUC_CPU_PAGE;
        error = KUCMemAlloc(b, contiguous, align);
        if (error) {
            KUCBoFree(b);
            ++KUCD()->core_refused;
        } else {
            ++KUCD()->bos_allocated;
            *bo = b;
            *cpu_bytes = b->cpu_bytes;
        }
    }
    IOLockUnlock(kuc_lock);
    return error;
}

static int
KUCImportOp(void *, void *space, uint64_t address, uint64_t bytes, void **bo)
{
    auto *s = (KUCSpace *)space;
    if (!bytes || (bytes & (KUC_PAGE - 1)) || (address & (KUC_PAGE - 1)) || bytes > (1ull << KGA_MAX_BO_SHIFT)) {
        return EINVAL;
    }
    IOLockLock(kuc_lock);
    int error = KUCUsable(s);
    if (!error) {
        error = KUCCheck();
    }
    KUCBo *b = error ? nullptr : KUCNewBo(s, bytes);
    if (!error && !b) {
        error = ENOMEM;
    }
    if (!error) {
        b->imported = 1;
        error = KUCMemImport(b, s->task, address);
        if (error) {
            KUCBoFree(b);
            ++KUCD()->core_refused;
        } else {
            ++KUCD()->imports;
            *bo = b;
        }
    }
    IOLockUnlock(kuc_lock);
    return error;
}

/* Every page's leaf free first (tables made as needed), then all written, cleaned per table */
static int
KUCMapOp(void *, void *space, void *bo, uint64_t iova, uint32_t writable)
{
    auto *s = (KUCSpace *)space;
    auto *b = (KUCBo *)bo;
    IOLockLock(kuc_lock);
    int error = KUCUsable(s);
    if (!error && (!b || b->space != s || b->mapped || (iova & (KUC_PAGE - 1)) ||
        iova < KEBAB_GPU_CLIENT_VA_START || iova > KEBAB_GPU_CLIENT_VA_END ||
        b->bytes > KEBAB_GPU_CLIENT_VA_END - iova)) {
        error = EINVAL;
    }
    if (!error) {
        error = KUCCheck();
    }
    for (uint32_t i = 0; !error && i < b->pages; ++i) {
        volatile uint64_t *leaf = KUCLeaf(s, (uint32_t)(iova + (uint64_t)i * KUC_PAGE), true, &error);
        if (!error && (!leaf || *leaf)) {
            error = leaf ? EEXIST : EFAULT;
        }
    }
    if (!error) {
        const uint64_t attrs = KGAttrs(KG_READ | (writable ? KG_WRITE : 0) | KG_EXEC);
        volatile uint64_t *run = nullptr, *leaf = nullptr;
        for (uint32_t i = 0; i < b->pages; ++i) {
            const uint32_t va = (uint32_t)(iova + (uint64_t)i * KUC_PAGE);
            leaf = KUCLeaf(s, va, false, &error);
            *leaf = (b->pa[i] & KG_PTE_PA) | attrs;
            if (!run) {
                run = leaf;
            }
            if (i + 1 == b->pages || !(((va >> 12) + 1) & 511)) {
                KGMClean((uintptr_t)run, (uint32_t)(leaf - run + 1) * 8);
                run = nullptr;
            }
        }
        b->iova = iova;
        b->mapped = 1;
        b->writable = writable;
        KUCD()->pages_mapped += b->pages;
    } else {
        ++KUCD()->core_refused;
    }
    IOLockUnlock(kuc_lock);
    return error;
}

static void
KUCReleaseOp(void *, void *, void *bo, uint64_t last_fence)
{
    auto *b = (KUCBo *)bo;
    IOLockLock(kuc_lock);
    b->release_fence = last_fence;
    b->next = kuc_grave;
    kuc_grave = b;
    ++KUCD()->deferred;
    KUCCheck();
    KUCReap();
    IOLockUnlock(kuc_lock);
}

/* Under kuc_lock: room on the ring for `words`, waiting for the oldest submissions if need be */
static int
KUCRoom(uint32_t words)
{
    auto *d = KUCD();
    for (;;) {
        const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
        while (kuc_ring_count && (int32_t)(retired - kuc_ring[kuc_ring_head].seq) >= 0) {
            kuc_ring_words -= kuc_ring[kuc_ring_head].words;
            kuc_ring_head = (kuc_ring_head + 1) % KUC_INFLIGHT;
            --kuc_ring_count;
        }
        if (kuc_ring_words + words <= KUC_RING_LIMIT && kuc_ring_count < KUC_INFLIGHT) {
            return 0;
        }
        ++d->ring_waits;
        const int error = KUCWaitSeq(kuc_ring[kuc_ring_head].seq, (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC);
        if (error) {
            return error;
        }
    }
}

static int
KUCSubmitOp(void *, void *space, const uint64_t *iova, const uint32_t *dwords, uint32_t count, uint64_t *fence)
{
    auto *s = (KUCSpace *)space;
    auto *d = KUCD();
    if (!count || count > KGA_MAX_BATCH_BUFFERS) {
        return EINVAL;
    }
    IOLockLock(kuc_lock);
    int error = KUCUsable(s);
    if (!error) {
        error = KUCCheck();
    }
    if (!error) {
        KUCReap();
        error = KUCCheck();
    }
    if (!error && kuc_installed != s) {
        error = KUCSwitch(s);
        if (error) {
            KUCLose(error);
            error = ENXIO;
        }
    }
    uint32_t n = 0;
    if (!error) {
        kuc_words[n++] = KCPType7(0x46, 1);                     /* CP_EVENT_WRITE CACHE_INVALIDATE */
        kuc_words[n++] = KUC_CACHE_INVALIDATE;
        for (uint32_t i = 0; i < count; ++i) {
            kuc_words[n++] = KCPType7(0x3f, 3);                 /* CP_INDIRECT_BUFFER */
            kuc_words[n++] = (uint32_t)iova[i];
            kuc_words[n++] = (uint32_t)(iova[i] >> 32);
            kuc_words[n++] = dwords[i];
        }
        error = KUCRoom(n + KEBAB_GPU_FENCE_WORDS);
        if (error) {
            KUCLose(error);
            error = ENXIO;
        }
    }
    if (!error) {
        const uint32_t seq = (uint32_t)kuc_next_fence;
        KCPFenceWords(kuc_words + n, seq);
        n += KEBAB_GPU_FENCE_WORDS;
        uint64_t at = 0;
        error = KGFSubmitWords(&kuc_observation->run, kuc_words, n, seq, &at);
        if (error) {
            KUCLose(error);
            error = ENXIO;
        } else {
            const uint32_t slot = (kuc_ring_head + kuc_ring_count) % KUC_INFLIGHT;
            kuc_ring[slot].seq = seq;
            kuc_ring[slot].words = n;
            ++kuc_ring_count;
            kuc_ring_words += n;
            if (kuc_ring_count > d->inflight_max) {
                d->inflight_max = kuc_ring_count;
            }
            *fence = kuc_next_fence++;
            s->last_fence = *fence;
            ++d->submissions;
        }
    }
    IOLockUnlock(kuc_lock);
    return error;
}

static int
KUCWaitOp(void *, void *space, uint64_t fence, uint64_t timeout_ns)
{
    auto *s = (KUCSpace *)space;
    if (!__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE)) {
        return ENODEV;
    }
    if (!s || !fence || fence > s->last_fence) {
        return EINVAL;
    }
    const uint64_t limit = 60ull * 1000 * NSEC_PER_MSEC;
    const int error = KUCWaitSeq((uint32_t)fence, timeout_ns < limit ? timeout_ns : limit);
    if (error == ENXIO) {
        IOLockLock(kuc_lock);
        KUCCheck();
        IOLockUnlock(kuc_lock);
    }
    return error;
}

static uint64_t
KUCNowOp(void *)
{
    return mach_absolute_time();        /* the 19.2 MHz generic timer */
}

static void
KUCStatusOp(void *, void *space, uint64_t *faults, uint64_t *suspends)
{
    auto *s = (KUCSpace *)space;
    IOLockLock(kuc_lock);
    if (__atomic_load_n(&kuc_live, __ATOMIC_ACQUIRE)) {
        KUCCheck();
    }
    *faults = s ? s->faults : 0;
    *suspends = 0;
    IOLockUnlock(kuc_lock);
}

/* Retained: called under the connection's lock, before a BoFree can let the object go */
static void *
KUCMemoryOp(void *, void *bo)
{
    auto *b = (KUCBo *)bo;
    if (!b || b->imported || !b->memory) {
        return nullptr;
    }
    KUCMemRetain(b->memory);
    return b->memory;
}

static void *
KUCZalloc(size_t bytes)
{
    void *p = IOMalloc(bytes);
    if (p) {
        memset(p, 0, bytes);
    }
    return p;
}
static void KUCFreeMem(void *p, size_t bytes) { IOFree(p, bytes); }
static void *KUCLockNew(void) { return IOLockAlloc(); }
static void KUCLockFree(void *l) { IOLockFree((IOLock *)l); }
static void KUCLockOp(void *l) { IOLockLock((IOLock *)l); }
static void KUCUnlockOp(void *l) { IOLockUnlock((IOLock *)l); }

static const KGDCore kuc_core = {nullptr, KUCOpenOp, KUCCloseOp, KUCAllocOp, KUCImportOp, KUCMapOp, KUCReleaseOp,
    KUCSubmitOp, KUCWaitOp, KUCNowOp, KUCStatusOp, KUCMemoryOp, KUCZalloc, KUCFreeMem, KUCLockNew, KUCLockFree,
    KUCLockOp, KUCUnlockOp};

/* ---- GPUCLIENT ---- */

/* The kernel's leaf for va, walked in its 64 KiB pool; 0 if not there */
static uint64_t
KUCKernelLeaf(uintptr_t cpu, uint64_t pa, uint32_t va)
{
    const volatile uint64_t *table = (const volatile uint64_t *)cpu;
    for (unsigned level = 0; level < 2; ++level) {
        const uint64_t e = table[level ? (va >> 21) & 511 : va >> 30];
        const uint64_t at = e & KG_PTE_PA;
        if ((e & ~KG_PTE_PA) != 3 || at < pa || at - pa > 65536 - KUC_PAGE) {
            return 0;
        }
        table = (const volatile uint64_t *)(cpu + (uintptr_t)(at - pa));
    }
    return table[(va >> 12) & 511];
}

/* The kernel's ring, SQE and fence leaves as GPUVM built them (each at its region's pages), and the
 * client tables' versions: the same pages, the ring and fence privileged-only */
static int
KUCLeaves(kebab_gpu_client_detail *d)
{
    uintptr_t cpu = 0;
    uint64_t pa = 0;
    const auto &b = kvg_engine.backing;
    d->table_error = (uint32_t)kebab_a650_gpu_backing_table(&kvg_native.bo, &cpu, &pa);
    if (d->table_error || !cpu || pa != b.root_physical) {
        return EPERM;
    }
    kuc_kernel_ttbr0 = pa | ((uint64_t)KUC_KERNEL_ASID << 48);
    d->kernel_ring_leaf = KUCKernelLeaf(cpu, pa, KCP_RING_IOVA);
    d->kernel_sqe_leaf = KUCKernelLeaf(cpu, pa, KCP_SQE_IOVA);
    d->kernel_fence_leaf = KUCKernelLeaf(cpu, pa, KCP_FENCE_IOVA);
    if (b.region[0].iova != KCP_RING_IOVA || b.region[2].iova != KCP_SQE_IOVA ||
        b.region[3].iova != KCP_SQE_IOVA + KUC_CPU_PAGE || b.region[5].iova != KCP_FENCE_IOVA ||
        d->kernel_ring_leaf != ((b.region[0].physical & KG_PTE_PA) | KGAttrs(KG_READ)) ||
        d->kernel_fence_leaf != ((b.region[5].physical & KG_PTE_PA) | KGAttrs(KG_READ | KG_WRITE))) {
        return EFAULT;
    }
    for (uint32_t i = 0; i < KUC_SQE_PAGES; ++i) {
        const auto &r = b.region[2 + i / 4];
        const uint64_t want = ((r.physical + (uint64_t)(i % 4) * KUC_PAGE) & KG_PTE_PA) | KGAttrs(KG_READ | KG_EXEC);
        kuc_sqe_leaf[i] = KUCKernelLeaf(cpu, pa, KCP_SQE_IOVA + i * KUC_PAGE);
        if (kuc_sqe_leaf[i] != want) {
            return EFAULT;
        }
        ++d->sqe_pages;
    }
    kuc_ring_leaf = d->client_ring_leaf = (d->kernel_ring_leaf & KG_PTE_PA) | KGAttrs(KG_READ | KG_PRIV);
    d->client_sqe_leaf = kuc_sqe_leaf[0];
    kuc_fence_leaf = d->client_fence_leaf = (d->kernel_fence_leaf & KG_PTE_PA) | KGAttrs(KG_READ | KG_WRITE | KG_PRIV);
    return 0;
}

struct KUCScript {
    kebab_gpu_client_observation *o;
    KGDConnection conn[3];              /* C, A, B */
    uint32_t step, failed;
    uint8_t tbuf[8 + sizeof(kga_submit_batch)];
    kga_submit_batch batch;
};
enum { KUC_C = 0, KUC_A = 1, KUC_B = 2, KUC_CLOSE = 32, KUC_TOKEN = 33 };

static void
KUCLog(KUCScript *x, unsigned conn, uint32_t method, uint32_t result, uint32_t flags)
{
    auto *d = &x->o->detail;
    if (d->log_count < KEBAB_GPU_CLIENT_LOG) {
        auto *e = &d->log[d->log_count++];
        e->step = (uint8_t)x->step;
        e->conn = (uint8_t)(conn + 1);
        e->method = (uint8_t)method;
        e->flags = (uint8_t)flags;
        e->result = result;
    }
}

static int
KUCStepFail(KUCScript *x, uint32_t reason)
{
    auto *d = &x->o->detail;
    if (!d->failed_step) {
        d->failed_step = x->step;
    }
    if (!d->reason) {
        d->reason = reason;
    }
    x->failed = 1;
    return EIO;
}

/* One call, through the tunnel (or the method's own selector), its result logged and compared */
static bool
KUCCall(KUCScript *x, unsigned conn, uint32_t method, const void *in, uint32_t in_size, void *out, uint32_t out_size,
    IOReturn want, bool direct = false)
{
    IOReturn r;
    if (direct) {
        r = KGDCall(&x->conn[conn], method, in, in_size, out, out_size);
    } else {
        const uint32_t head[2] = {KGA_TUNNEL_MAGIC, method};
        memcpy(x->tbuf, head, sizeof(head));
        if (in_size) {
            memcpy(x->tbuf + sizeof(head), in, in_size);
        }
        r = KGDCall(&x->conn[conn], 77, x->tbuf, (uint32_t)sizeof(head) + in_size, out, out_size);
    }
    KUCLog(x, conn, method, (uint32_t)r, r == want ? KGC_CALL_OK : 0);
    return r == want;
}
#define KUC_EXPECT(conn, method, in, isz, out, osz, want) \
    do { if (!KUCCall(x, conn, method, in, isz, out, osz, want)) return KUCStepFail(x, KGCR_STEP); } while (0)

static KUCBo *
KUCBoOf(KUCScript *x, unsigned conn, uint64_t handle)
{
    const KGDEntry *e = KGDFind(&x->conn[conn], handle);
    return e ? (KUCBo *)e->bo : nullptr;
}

static int
KUCAlloc(KUCScript *x, unsigned conn, uint64_t bytes, uint32_t contiguous, uint64_t *handle)
{
    const kga_bo_alloc a = {bytes, contiguous ? 16u : 12u, contiguous};
    kga_handle h = {};
    KUC_EXPECT(conn, KGA_BO_ALLOC, &a, sizeof(a), &h, sizeof(h), kIOReturnSuccess);
    *handle = h.handle;
    return 0;
}

static int
KUCMapAt(KUCScript *x, unsigned conn, uint64_t handle, uint64_t iova, uint32_t permissions, IOReturn want,
    uint32_t writeback = 0)
{
    const kga_bo_map m = {handle, iova, permissions, writeback, 3, 0};
    kga_bo_map_reply r = {};
    KUC_EXPECT(conn, KGA_BO_MAP, &m, sizeof(m), &r, sizeof(r), want);
    if (!want && r.iova != iova) {
        return KUCStepFail(x, KGCR_STEP);
    }
    return 0;
}

static int
KUCSubmit(KUCScript *x, unsigned conn, const kga_submit_buffer *buffers, uint32_t count, uint64_t *fence,
    IOReturn want, uint32_t method = KGA_SUBMIT, uint64_t queue = 0)
{
    memset(&x->batch, 0, sizeof(x->batch));
    x->batch.buffer_count = count;
    x->batch.queue = queue;
    for (uint32_t i = 0; i < count && i < KGA_MAX_BATCH_BUFFERS; ++i) {
        x->batch.buffers[i] = buffers[i < 16 ? i : 0];
    }
    kga_fence f = {};
    const uint32_t bytes = method == KGA_SUBMIT ? (uint32_t)sizeof(kga_submit) : (uint32_t)sizeof(kga_submit_batch);
    KUC_EXPECT(conn, method, &x->batch, bytes, &f, sizeof(f), want);
    if (fence) {
        *fence = f.fence;
    }
    return 0;
}

static int
KUCWait(KUCScript *x, unsigned conn, uint64_t fence, IOReturn want)
{
    const kga_wait w = {fence, 2000ull * NSEC_PER_MSEC};
    KUC_EXPECT(conn, KGA_WAIT_FENCE, &w, sizeof(w), nullptr, 0, want);
    return 0;
}

static int
KUCFreeBo(KUCScript *x, unsigned conn, uint64_t handle, IOReturn want = kIOReturnSuccess)
{
    const kga_handle h = {handle};
    KUC_EXPECT(conn, KGA_BO_FREE, &h, sizeof(h), nullptr, 0, want);
    return 0;
}

static uint32_t
KUCWord(const KUCBo *b, uint32_t offset)
{
    KGMClean(b->cpu, KUC_PAGE);
    return ((const volatile uint32_t *)b->cpu)[offset / 4];
}

/* CP_MEM_WRITE */
static uint32_t
KUCWrite(uint32_t *ib, uint32_t iova, uint32_t value)
{
    ib[0] = KCPType7(0x3d, 3);
    ib[1] = iova;
    ib[2] = 0;
    ib[3] = value;
    return 4;
}

static void
KUCPutIb(KUCBo *b, uint32_t offset, const uint32_t *words, uint32_t count)
{
    for (uint32_t i = 0; i < count; ++i) {
        ((volatile uint32_t *)(b->cpu + offset))[i] = words[i];
    }
    KGMClean(b->cpu + offset, count * 4);
}

static uint32_t
KUCPrivWord(void)
{
    KARAcquireNC();
    return ((const volatile uint32_t *)kvg_engine.backing.region[5].cpu)[KUC_FENCE_SPARE];
}

/* C: a whole life, ending with its table and objects gone and the kernel's table back */
static int
KUCConnectionC(KUCScript *x)
{
    auto *d = &x->o->detail;
    uint64_t cmd = 0, data = 0;
    x->step = 2;
    KUC_EXPECT(KUC_C, KGA_PROBE, nullptr, 0, nullptr, 0, kIOReturnSuccess);
    x->step = 3;
    kga_params p = {};
    KUC_EXPECT(KUC_C, KGA_QUERY, nullptr, 0, &p, sizeof(p), kIOReturnSuccess);
    if (p.abi_version != 1 || p.flags != 3 || p.input_bits != 32 || p.max_bo_bytes != 1ull << 28) {
        return KUCStepFail(x, KGCR_STEP);
    }
    kga_params q = {};
    if (!KUCCall(x, KUC_C, KGA_QUERY, nullptr, 0, &q, sizeof(q), kIOReturnSuccess, true) || memcmp(&p, &q, sizeof(p))) {
        return KUCStepFail(x, KGCR_STEP);
    }
    x->step = 4;
    kga_device_info info = {};
    KUC_EXPECT(KUC_C, KGA_GET_DEVICE_INFO, nullptr, 0, &info, sizeof(info), kIOReturnSuccess);
    if (info.chip_id != 0x06050002u || info.va_start != KEBAB_GPU_CLIENT_VA_START ||
        info.va_start + info.va_size != KEBAB_GPU_CLIENT_VA_END || info.flags != KGA_DEVICE_CLIENT_IOVA) {
        return KUCStepFail(x, KGCR_STEP);
    }
    x->step = 5;
    if (KUCAlloc(x, KUC_C, 16384, 0, &cmd) || KUCAlloc(x, KUC_C, 16384, 0, &data) ||
        KUCMapAt(x, KUC_C, cmd, KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_C, data, KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    x->step = 6;
    uint32_t ib[4];
    KUCWrite(ib, KEBAB_GPU_CLIENT_DATA, KEBAB_GPU_CLIENT_MARK(1, 1));
    KUCPutIb(KUCBoOf(x, KUC_C, cmd), 0, ib, 4);
    const kga_submit_buffer one = {cmd, KEBAB_GPU_CLIENT_CMD, 16};
    if (KUCSubmit(x, KUC_C, &one, 1, &d->fence_c, kIOReturnSuccess) || KUCWait(x, KUC_C, d->fence_c, kIOReturnSuccess)) {
        return EIO;
    }
    d->ttbr0[0] = kuc_space[0].ttbr0;
    x->step = 7;
    d->c_word = KUCWord(KUCBoOf(x, KUC_C, data), 0);
    if (d->c_word != KEBAB_GPU_CLIENT_MARK(1, 1)) {
        return KUCStepFail(x, KGCR_WORDS);
    }
    x->step = 8;
    if (KUCFreeBo(x, KUC_C, data) || KUCFreeBo(x, KUC_C, cmd)) {
        return EIO;
    }
    const IOReturn closed = KGDClose(&x->conn[KUC_C]);
    KUCLog(x, KUC_C, KUC_CLOSE, (uint32_t)closed, !closed ? KGC_CALL_OK : 0);
    if (closed || d->spaces_freed != 1 || d->bos_freed != 2 || kuc_installed || kvg_space_ttbr0) {
        return KUCStepFail(x, KGCR_CORE);
    }
    d->phase = KGC_C_DONE;
    return 0;
}

/* A and B: their own tables, the same addresses; every method that has a use here */
static int
KUCConnectionsAB(KUCScript *x, uint64_t *h, uint32_t **kbuf)
{
    auto *d = &x->o->detail;
    enum { ACMD, ADATA, ASMALL, ARO, BCMD, BDATA, AIMPORT, ASPARE };
    x->step = 9;
    if (KUCAlloc(x, KUC_A, 65536, 1, &h[ACMD]) || KUCAlloc(x, KUC_A, 16384, 0, &h[ADATA]) ||
        KUCAlloc(x, KUC_A, 4096, 0, &h[ASMALL]) || KUCAlloc(x, KUC_A, 4096, 0, &h[ARO]) ||
        KUCAlloc(x, KUC_B, 16384, 0, &h[BCMD]) || KUCAlloc(x, KUC_B, 16384, 0, &h[BDATA])) {
        return EIO;
    }
    x->step = 10;
    if (KUCMapAt(x, KUC_A, h[ACMD], KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_A, h[ADATA], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_A, h[ASMALL], KEBAB_GPU_CLIENT_SMALL, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_A, h[ARO], KEBAB_GPU_CLIENT_RO, 1, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_B, h[BCMD], KEBAB_GPU_CLIENT_CMD, 3, kIOReturnSuccess) ||
        KUCMapAt(x, KUC_B, h[BDATA], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnSuccess)) {
        return EIO;
    }
    /* The command buffers, written by the CPU */
    x->step = 11;
    KUCBo *acmd = KUCBoOf(x, KUC_A, h[ACMD]), *bcmd = KUCBoOf(x, KUC_B, h[BCMD]);
    uint32_t ib[16], n = 0;
    n = KUCWrite(ib, KEBAB_GPU_CLIENT_DATA, KEBAB_GPU_CLIENT_MARK(2, 1));
    n += KUCWrite(ib + n, KEBAB_GPU_CLIENT_SMALL, KEBAB_GPU_CLIENT_MARK(2, 2));
    KUCPutIb(acmd, 0x0000, ib, n);
    ib[0] = KCPType7(0x73, 5);                                  /* CP_MEM_TO_MEM: data+4 from data+0 */
    ib[1] = 0;
    ib[2] = KEBAB_GPU_CLIENT_DATA + 4;
    ib[3] = 0;
    ib[4] = KEBAB_GPU_CLIENT_DATA;
    ib[5] = 0;
    KUCPutIb(acmd, 0x1000, ib, 6);
    n = KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + 8, KEBAB_GPU_CLIENT_MARK(2, 3));
    KUCPutIb(acmd, 0x2000, ib, n);
    n = KUCWrite(ib, KEBAB_GPU_CLIENT_IMPORT, KEBAB_GPU_CLIENT_MARK(2, 4));
    KUCPutIb(acmd, 0x3000, ib, n);
    n = KUCWrite(ib, KEBAB_GPU_CLIENT_DATA + 12, KEBAB_GPU_CLIENT_MARK(2, 5));
    n += KUCWrite(ib + n, KEBAB_GPU_CLIENT_PRIV_IOVA, KEBAB_GPU_CLIENT_BAD);
    n += KUCWrite(ib + n, KEBAB_GPU_CLIENT_DATA + 16, KEBAB_GPU_CLIENT_MARK(2, 6));
    KUCPutIb(acmd, 0x4000, ib, n);
    n = KUCWrite(ib, KEBAB_GPU_CLIENT_DATA, KEBAB_GPU_CLIENT_MARK(3, 1));
    KUCPutIb(bcmd, 0x0000, ib, n);
    /* A, B, A: each change of client a switch */
    x->step = 12;
    const kga_submit_buffer a12[2] = {{h[ACMD], KEBAB_GPU_CLIENT_CMD, 32}, {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0x1000, 24}};
    if (KUCSubmit(x, KUC_A, a12, 2, &d->fence_a1, kIOReturnSuccess)) {
        return EIO;
    }
    d->ttbr0[1] = kuc_installed ? kuc_installed->ttbr0 : 0;
    x->step = 13;
    const kga_submit_buffer b1 = {h[BCMD], KEBAB_GPU_CLIENT_CMD, 16};
    if (KUCSubmit(x, KUC_B, &b1, 1, &d->fence_b1, kIOReturnSuccess)) {
        return EIO;
    }
    d->ttbr0[2] = kuc_installed ? kuc_installed->ttbr0 : 0;
    x->step = 14;
    const kga_submit_buffer a3 = {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0x2000, 16};
    if (KUCSubmit(x, KUC_A, &a3, 1, &d->fence_a2, kIOReturnSuccess, KGA_SUBMIT_BATCH)) {
        return EIO;
    }
    x->step = 15;
    if (KUCFreeBo(x, KUC_A, h[ARO])) {                          /* released with fence a2 */
        return EIO;
    }
    x->step = 16;
    if (KUCWait(x, KUC_A, d->fence_a2, kIOReturnSuccess) || KUCWait(x, KUC_B, d->fence_b1, kIOReturnSuccess)) {
        return EIO;
    }
    x->step = 17;
    const KUCBo *adata = KUCBoOf(x, KUC_A, h[ADATA]), *bdata = KUCBoOf(x, KUC_B, h[BDATA]);
    for (uint32_t i = 0; i < 3; ++i) {
        d->a_data[i] = KUCWord(adata, i * 4);
    }
    d->a_small = KUCWord(KUCBoOf(x, KUC_A, h[ASMALL]), 0);
    d->b_data[0] = KUCWord(bdata, 0);
    d->b_data[1] = KUCWord(bdata, 4);
    if (d->a_data[0] != KEBAB_GPU_CLIENT_MARK(2, 1) || d->a_data[1] != KEBAB_GPU_CLIENT_MARK(2, 1) ||
        d->a_data[2] != KEBAB_GPU_CLIENT_MARK(2, 3) || d->a_small != KEBAB_GPU_CLIENT_MARK(2, 2) ||
        d->b_data[0] != KEBAB_GPU_CLIENT_MARK(3, 1) || d->b_data[1]) {
        return KUCStepFail(x, KGCR_WORDS);
    }
    x->step = 18;
    if (KUCFreeBo(x, KUC_A, h[ASMALL])) {
        return EIO;
    }
    /* An import: the CPU's own pages, one 4 KiB page of a 16 KiB one */
    x->step = 19;
#ifndef KGF_HOST
    *kbuf = (uint32_t *)IOMallocAligned(KUC_CPU_PAGE, KUC_CPU_PAGE);
#else
    *kbuf = (uint32_t *)aligned_alloc(KUC_CPU_PAGE, KUC_CPU_PAGE);
#endif
    if (!*kbuf) {
        return KUCStepFail(x, KGCR_CORE);
    }
    memset(*kbuf, 0, KUC_CPU_PAGE);
    KGMClean((uintptr_t)*kbuf, KUC_CPU_PAGE);
    const kga_bo_import imp = {(uint64_t)(uintptr_t)*kbuf + KUC_PAGE, KUC_PAGE};
    kga_handle ih = {};
    KUC_EXPECT(KUC_A, KGA_BO_IMPORT, &imp, sizeof(imp), &ih, sizeof(ih), kIOReturnSuccess);
    h[AIMPORT] = ih.handle;
    const kga_submit_buffer a4 = {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0x3000, 16};
    if (KUCMapAt(x, KUC_A, h[AIMPORT], KEBAB_GPU_CLIENT_IMPORT, 3, kIOReturnSuccess) ||
        KUCSubmit(x, KUC_A, &a4, 1, &d->fence_a3, kIOReturnSuccess) ||
        KUCWait(x, KUC_A, d->fence_a3, kIOReturnSuccess)) {
        return EIO;
    }
    KGMClean((uintptr_t)*kbuf, KUC_CPU_PAGE);
    d->import_word = ((volatile uint32_t *)*kbuf)[KUC_PAGE / 4];
    d->import_neighbour = ((volatile uint32_t *)*kbuf)[0] | ((volatile uint32_t *)*kbuf)[2 * KUC_PAGE / 4];
    if (d->import_word != KEBAB_GPU_CLIENT_MARK(2, 4) || d->import_neighbour) {
        return KUCStepFail(x, KGCR_WORDS);
    }
    if (KUCFreeBo(x, KUC_A, h[AIMPORT])) {
        return EIO;
    }
    /* Metadata */
    x->step = 20;
    kga_metadata m = {h[ADATA], 15, 0, {}};
    memcpy(m.text, "kebab-gpuclient", 15);
    KUC_EXPECT(KUC_A, KGA_SET_METADATA, &m, sizeof(m), nullptr, 0, kIOReturnSuccess);
    kga_metadata g = {h[ADATA], 64, 0, {}}, r = {};
    KUC_EXPECT(KUC_A, KGA_GET_METADATA, &g, sizeof(g), &r, sizeof(r), kIOReturnSuccess);
    d->meta_bytes = r.bytes;
    if (r.bytes != 15 || memcmp(r.text, "kebab-gpuclient", 15)) {
        return KUCStepFail(x, KGCR_STEP);
    }
    g.bytes = 8;
    KUC_EXPECT(KUC_A, KGA_GET_METADATA, &g, sizeof(g), &r, sizeof(r), kIOReturnNoSpace);
    /* A CPU-map token and the memory behind it */
    x->step = 21;
    const kga_cpu_map cm = {h[ADATA]};
    kga_cpu_map_reply cr = {};
    KUC_EXPECT(KUC_A, KGA_BO_CPU_MAP, &cm, sizeof(cm), &cr, sizeof(cr), kIOReturnSuccess);
    d->cpu_token = cr.token;
    d->cpu_bytes = (uint32_t)cr.bytes;
    void *memory = KGDMemoryForToken(&x->conn[KUC_A], cr.token);
    const bool same = memory && memory == KUCBoOf(x, KUC_A, h[ADATA])->memory;
    KUCLog(x, KUC_A, KUC_TOKEN, same, same ? KGC_CALL_OK : 0);
    if (memory) {
        KUCMemRelease(memory);
    }
    if (!same || cr.bytes != 16384) {
        return KUCStepFail(x, KGCR_STEP);
    }
    kga_cpu_unmap cu = {h[ADATA], cr.token + 1, 0};
    KUC_EXPECT(KUC_A, KGA_BO_CPU_UNMAP, &cu, sizeof(cu), nullptr, 0, kIOReturnBadArgument);
    cu.token = cr.token;
    KUC_EXPECT(KUC_A, KGA_BO_CPU_UNMAP, &cu, sizeof(cu), nullptr, 0, kIOReturnSuccess);
    const kga_cpu_map stale = {h[ASMALL]};
    KUC_EXPECT(KUC_A, KGA_BO_CPU_MAP, &stale, sizeof(stale), &cr, sizeof(cr), kIOReturnBadArgument);
    /* Queues */
    x->step = 22;
    kga_queue qn = {0}, qr = {};
    KUC_EXPECT(KUC_A, KGA_CREATE_QUEUE, &qn, sizeof(qn), &qr, sizeof(qr), kIOReturnSuccess);
    if (qr.queue != 1 || KUCSubmit(x, KUC_A, &a3, 1, nullptr, kIOReturnBadArgument, KGA_SUBMIT, 2)) {
        return KUCStepFail(x, KGCR_STEP);
    }
    KUC_EXPECT(KUC_A, KGA_CLOSE_QUEUE, &qr, sizeof(qr), nullptr, 0, kIOReturnSuccess);
    KUC_EXPECT(KUC_A, KGA_CLOSE_QUEUE, &qr, sizeof(qr), nullptr, 0, kIOReturnBadArgument);
    /* Timestamps and status */
    x->step = 23;
    kga_timestamp t = {};
    KUC_EXPECT(KUC_A, KGA_GET_TIMESTAMP, nullptr, 0, &t, sizeof(t), kIOReturnSuccess);
    d->ticks[0] = t.ticks;
    KUC_EXPECT(KUC_B, KGA_GET_TIMESTAMP, nullptr, 0, &t, sizeof(t), kIOReturnSuccess);
    d->ticks[1] = t.ticks;
    if (!d->ticks[0] || d->ticks[1] < d->ticks[0]) {
        return KUCStepFail(x, KGCR_STEP);
    }
    x->step = 24;
    kga_status st = {};
    KUC_EXPECT(KUC_A, KGA_GET_STATUS, nullptr, 0, &st, sizeof(st), kIOReturnSuccess);
    if (st.faults || st.suspends) {
        return KUCStepFail(x, KGCR_STATUS);
    }
    d->phase = KGC_AB_DONE;
    return 0;
}

/* Calls the decoder or the core refuses: nothing reaches the GPU */
static int
KUCRefusals(KUCScript *x, uint64_t *h)
{
    auto *d = &x->o->detail;
    enum { ACMD, ADATA, ASMALL, ARO, BCMD, BDATA, AIMPORT, ASPARE };
    const uint32_t submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE), submissions = d->submissions;
    x->step = 25;
    kga_params p = {};
    const uint32_t four = 0;
    KUC_EXPECT(KUC_A, KGA_QUERY, &four, 4, &p, sizeof(p), kIOReturnBadArgument);
    x->step = 26;
    KUC_EXPECT(KUC_A, 18, nullptr, 0, nullptr, 0, kIOReturnUnsupported);
    x->step = 27;
    const kga_bo_alloc odd = {4097, 12, 0};
    kga_handle hh = {};
    KUC_EXPECT(KUC_A, KGA_BO_ALLOC, &odd, sizeof(odd), &hh, sizeof(hh), kIOReturnBadArgument);
    x->step = 28;
    if (KUCAlloc(x, KUC_A, 4096, 0, &h[ASPARE]) ||
        KUCMapAt(x, KUC_A, h[ASPARE], KCP_FENCE_IOVA, 3, kIOReturnBadArgument) ||
        KUCMapAt(x, KUC_A, h[ASPARE], KEBAB_GPU_CLIENT_DATA, 3, kIOReturnBadArgument) ||
        KUCMapAt(x, KUC_A, h[ASPARE], KEBAB_GPU_CLIENT_SMALL, 3, kIOReturnUnsupported, 1)) {
        return EIO;
    }
    x->step = 29;
    const kga_submit_buffer outside = {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0xfffc, 8};
    const kga_submit_buffer foreign = {h[ASPARE], KEBAB_GPU_CLIENT_CMD, 16};
    if (KUCSubmit(x, KUC_A, &outside, 1, nullptr, kIOReturnBadArgument) ||
        KUCSubmit(x, KUC_B, &foreign, 1, nullptr, kIOReturnBadArgument)) {
        return EIO;
    }
    x->step = 30;
    if (KUCWait(x, KUC_A, 0, kIOReturnBadArgument) ||
        KUCWait(x, KUC_A, x->conn[KUC_A].last_fence + 1, kIOReturnBadArgument)) {
        return EIO;
    }
    x->step = 31;
    const kga_submit_buffer seventeen[16] = {{h[ACMD], KEBAB_GPU_CLIENT_CMD, 16}};
    if (KUCSubmit(x, KUC_A, seventeen, 17, nullptr, kIOReturnBadArgument)) {
        return EIO;
    }
    x->step = 32;
    const kga_submit_buffer gone = {h[ASMALL], KEBAB_GPU_CLIENT_SMALL, 16};
    if (KUCSubmit(x, KUC_A, &gone, 1, nullptr, kIOReturnBadArgument)) {
        return EIO;
    }
    d->gpu_untouched = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) == submitted && d->submissions == submissions;
    if (!d->gpu_untouched) {
        return KUCStepFail(x, KGCR_TOUCHED);
    }
    d->phase = KGC_REFUSED;
    return 0;
}

/* A's command buffer writes a word of the fence page, which A's table maps privileged-only */
static int
KUCPrivilege(KUCScript *x, uint64_t *h, uint32_t *ended)
{
    auto *d = &x->o->detail;
    enum { ACMD, ADATA, ASMALL, ARO, BCMD, BDATA, AIMPORT, ASPARE };
    x->step = 33;
    d->priv_before = KUCPrivWord();
    const kga_submit_buffer a5 = {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0x4000, 48};
    if (KUCSubmit(x, KUC_A, &a5, 1, &d->fence_a5, kIOReturnSuccess)) {
        return EIO;
    }
    *ended = d->ended = 1;              /* from here the GPU ends for this boot */
    x->step = 34;
    const kga_wait w = {d->fence_a5, 2000ull * NSEC_PER_MSEC};
    const IOReturn waited = KGDCall(&x->conn[KUC_A], KGA_WAIT_FENCE, &w, sizeof(w), nullptr, 0);
    KUCLog(x, KUC_A, KGA_WAIT_FENCE, (uint32_t)waited, KGC_CALL_EITHER |
        (waited == kIOReturnIOError || waited == kIOReturnSuccess ? KGC_CALL_OK : 0));
    d->priv_after = KUCPrivWord();
    const KUCBo *adata = KUCBoOf(x, KUC_A, h[ADATA]);
    d->a_data[3] = KUCWord(adata, 12);
    d->a_data[4] = KUCWord(adata, 16);
    if (waited == kIOReturnIOError) {
        d->priv_path = 1;               /* the engine's verdict reached the wait */
    } else if (waited == kIOReturnSuccess) {
        d->priv_path = 2;               /* the fence landed first: the next submission meets the fault */
        x->step = 35;
        const kga_submit_buffer a3 = {h[ACMD], KEBAB_GPU_CLIENT_CMD + 0x2000, 16};
        if (KUCSubmit(x, KUC_A, &a3, 1, nullptr, kIOReturnIOError)) {
            return EIO;
        }
    } else {
        return KUCStepFail(x, KGCR_PRIVILEGE);
    }
    x->step = 36;
    kga_status st = {};
    KUC_EXPECT(KUC_A, KGA_GET_STATUS, nullptr, 0, &st, sizeof(st), kIOReturnSuccess);
    d->a_faults = (uint32_t)st.faults;
    KUC_EXPECT(KUC_B, KGA_GET_STATUS, nullptr, 0, &st, sizeof(st), kIOReturnSuccess);
    d->b_faults = (uint32_t)st.faults;
    x->step = 37;
    const kga_wait bw = {d->fence_b1, 0};
    d->b_late_wait = (uint32_t)KGDCall(&x->conn[KUC_B], KGA_WAIT_FENCE, &bw, sizeof(bw), nullptr, 0);
    KUCLog(x, KUC_B, KGA_WAIT_FENCE, d->b_late_wait, d->b_late_wait == kIOReturnSuccess ? KGC_CALL_OK : 0);
    const kga_submit_buffer b1 = {h[BCMD], KEBAB_GPU_CLIENT_CMD, 16};
    if (KUCSubmit(x, KUC_B, &b1, 1, nullptr, kIOReturnIOError)) {
        return EIO;
    }
    d->b_late_submit = kIOReturnIOError;
    if (d->a_faults != 1 || d->b_faults || d->b_late_wait != kIOReturnSuccess) {
        return KUCStepFail(x, KGCR_STATUS);
    }
    d->phase = KGC_PRIVILEGE;
    return 0;
}

/* The interrupt closed as GPUFAULT closes it: the SPI first, the mask if the gate allows */
static int
KUCCloseIrq(kebab_gpu_client_observation *o)
{
    auto *r = &o->run;
    kebab_spi_disable(KEBAB_GPU_IRQ_INTID, true);
    IOLockLock(kgf_lock);
    int error = kgf_mask_set ? KGQWrite(KCP_RBBM_INT_0_MASK, 0) : 0;
    if (!error) {
        error = KGQWrite(KGQ_RBBM_INT_CLEAR_CMD, KEBAB_GPU_IRQ_TS_BIT);
    }
    if (!error) {
        error = KGQSample(&r->final);
    }
    IOLockUnlock(kgf_lock);
    o->detail.mask_error = (uint32_t)error;
    r->mask_restored = !error && r->final.irq_mask == 0;
    int gic = KGQGic(&r->final_gic);
    for (r->restore_polls = 0; !gic && (r->final_gic.pending || r->final_gic.active) &&
        r->restore_polls < KGQ_POLLS; ++r->restore_polls) {
        IODelay(1);
        gic = KGQGic(&r->final_gic);
    }
    __atomic_store_n(&kgq_waiting, 0, __ATOMIC_RELEASE);
    r->spi_disabled = !gic && !r->final_gic.enabled;
    if (gic || !r->spi_disabled || r->final_gic.active || (r->final_gic.pending && !error)) {
        return gic ? gic : EIO;
    }
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_client()), on the console thread */
extern "C" int kebab_a650_gpu_client_locked(uint32_t *touched, uint32_t *ended);
extern "C" int
kebab_a650_gpu_client_locked(uint32_t *touched, uint32_t *ended)
{
    auto *o = kuc_observation;
    if (!touched || *touched || !ended || *ended || !o || !kgf_lock || !kuc_lock) {
        return ENOTSUP;
    }
    auto *r = &o->run;
    auto *d = &o->detail;
    auto fail = [&](uint32_t reason, int error) {
        if (!d->reason) {
            d->reason = reason;
        }
        return error;
    };
    if (__atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) || kvg_space_ttbr0 ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return fail(KGCR_STATE, ENOTSUP);
    }
    d->registered = (uint32_t)KUCClassRegistered();
    if (!d->registered) {
        return fail(KGCR_REGISTER, ENOENT);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate; the watchdog at 500 ms */
    kgf_start = KUC_START;
    kgf_first = KUC_FIRST;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    kgf_hang_ms = KEBAB_GPU_FAULT_WATCHDOG_MS;
    kgf_wait_ms = KEBAB_GPU_FAULT_WAIT_MS;
    kgf_mask_set = kgf_wrap_kept = 0;

    const uint64_t begin = mach_absolute_time();
    r->epoch = kcp_native.observation->receipt.epoch;
    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    const uint64_t delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    int error = KGQSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
    /* Reads only: APRIV, stream 0's S2CR, bank 1's SCTLR; the kernel's leaves */
    if (!error) {
        error = KCPNativeGate(&kcp_native);
    }
    if (!error) {
        d->apriv = KARReadGpu(KCP_CP_APRIV_CNTL);
        error = KHO_VM_R32(&kvg_native.owner, 0xc00, &d->s2cr0);
    }
    if (!error) {
        error = KHO_VM_R32(&kvg_native.owner, 0x9000, &d->sctlr1);
    }
    if (error) {
        return fail(KGCR_ACCESS, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KUC_START || i.rptr != KUC_START || i.shadow != KUC_START ||
        i.fence != KUC_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE) || d->apriv != 0x6e) {
        return fail(KGCR_STATE, EIO);
    }
    error = KUCLeaves(d);
    if (error) {
        return fail(error == EPERM ? KGCR_TABLE : KGCR_LEAVES, error);
    }
    uint64_t live = 0;
    error = KVGNativeRead64(&kvg_native, 0x9020, &live);
    if (error || ((live ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL)) ||
        ((kvg_engine.after.cb[1].ttbr0 ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        return fail(KGCR_TABLE, error ? error : EEXIST);
    }
    auto *x = (KUCScript *)IOMalloc(sizeof(KUCScript));
    if (!x) {
        return fail(KGCR_STATE, ENOMEM);
    }
    memset(x, 0, sizeof(*x));
    x->o = o;
    d->phase = KGC_CHECKED;
    *touched = d->touched = r->touched = 1;

    /* The core from here: the engine, the spaces */
    memset(kuc_space, 0, sizeof(kuc_space));
    kuc_installed = nullptr;
    kuc_grave = kuc_kept = nullptr;
    kuc_lost = kuc_blamed = 0;
    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;
    kuc_next_fence = KUC_FIRST;
    error = KGFStart(r);
    if (error) {
        fail(KGCR_ACCESS, error);
    }
    uint64_t h[8] = {};
    uint32_t *kbuf = nullptr;
    if (!error) {
        __atomic_store_n(&kuc_live, 1, __ATOMIC_RELEASE);
        d->phase = KGC_RUNNING;
        x->step = 1;
        for (unsigned c = 0; c < 3 && !error; ++c) {
            const IOReturn opened = KGDOpen(&x->conn[c], &kuc_core, KUC_LOOPBACK_TASK);
            KUCLog(x, c, 0, (uint32_t)opened, !opened ? KGC_CALL_OK : 0);
            if (opened) {
                error = KUCStepFail(x, KGCR_STEP);
            }
        }
    }
    if (!error) {
        error = KUCConnectionC(x);
    }
    if (!error) {
        error = KUCConnectionsAB(x, h, &kbuf);
    }
    if (!error) {
        error = KUCRefusals(x, h);
    }
    if (!error) {
        error = KUCPrivilege(x, h, ended);
    }
    /* Every connection closed: what the GPU may still use is kept */
    x->step = 38;
    for (unsigned c = 0; c < 3; ++c) {
        if (x->conn[c].state == KGDC_OPEN) {
            const IOReturn closed = KGDClose(&x->conn[c]);
            KUCLog(x, c, KUC_CLOSE, (uint32_t)closed, !closed ? KGC_CALL_OK : 0);
        }
        d->calls += x->conn[c].calls;
        d->refused += x->conn[c].refused;
        d->probes += x->conn[c].probes;
        d->tunnelled += x->conn[c].tunnelled;
        KGDDestroy(&x->conn[c]);
    }
    /* With the GPU still there, what the closes left waiting for a fence goes once it retires */
    IOLockLock(kuc_lock);
    if (!KUCCheck() && !KUCWaitSeq(__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE),
        (uint64_t)KUC_DRAIN_MS * NSEC_PER_MSEC)) {
        KUCReap();
    }
    KUCCheck();
    IOLockUnlock(kuc_lock);
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        d->spaces_kept += kuc_space[slot].used;
    }
    __atomic_store_n(&kuc_live, 0, __ATOMIC_RELEASE);
    /* The import's pages stay with the boot if the GPU may still hold them */
    if (kbuf && !d->ended && !kuc_lost && !d->imports) {
#ifndef KGF_HOST
        IOFreeAligned(kbuf, KUC_CPU_PAGE);
#else
        free(kbuf);
#endif
    }
    const int stop = KGFStop(r);
    if (!error && !stop) {
        d->phase = KGC_STOPPED;
    }
    d->fault = kgf_fault;
    d->verdict = __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE);
    d->detected_by = __atomic_load_n(&kgf_verdict_by, __ATOMIC_ACQUIRE);
    d->lost = kuc_lost;
    const int close = KUCCloseIrq(o);
    if (!error && stop) {
        error = fail(KGCR_STOP, stop);
    }
    if (!error && close) {
        error = fail(KGCR_CLOSE, close);
    }
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    d->submitted_at_end = r->submitted;
    d->retired_at_end = r->retired;
    r->end_wptr = kgf_wptr;
    r->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    r->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    r->elapsed_us = d->elapsed_us = KGFNs(begin, mach_absolute_time()) / 1000;
    IOFree(x, sizeof(*x));
    if (!error) {
        /* The record: the privileged pages; bank 1's permission fault at the fence page's word, nothing
         * written there; A's word before the bad one landed; A blamed, B not */
        const auto &f = d->fault;
        if ((d->client_ring_leaf & 0x40) || (d->client_fence_leaf & 0x40) || !(d->kernel_ring_leaf & 0x40) ||
            !(d->kernel_fence_leaf & 0x40) || !f.valid || f.read_error ||
            (KFContextFaultBits(f.fsr) & ~0x80000000u) != 0x8 || (f.far & ~0xfffull) != KCP_FENCE_IOVA || f.gfsr ||
            d->priv_after != d->priv_before || d->priv_after == KEBAB_GPU_CLIENT_BAD ||
            d->a_data[3] != KEBAB_GPU_CLIENT_MARK(2, 5) || d->lost != EFAULT || d->verdict != EFAULT ||
            d->spaces_freed != 1 || d->spaces_kept != 2 || r->stray || !r->deliveries) {
            error = fail(KGCR_RECORD, EIO);
        }
    }
    if (!error) {
        d->phase = KGC_DONE;
    }
    return error;
}

extern "C" int
kebab_a650_gpu_client_prepare(void)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kuc_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kuc_result : EBUSY;
    }
    auto *o = (kebab_gpu_client_observation *)IOMalloc(sizeof(kebab_gpu_client_observation));
    if (!kuc_lock) {
        kuc_lock = IOLockAlloc();
    }
    if (o) {
        KGFRecordInit(&o->run, KUC_FIRST);
        auto *d = &o->detail;
        memset(d, 0, sizeof(*d));
        d->magic = KEBAB_GPU_CLIENT_MAGIC;
        d->schema = KEBAB_GPU_CLIENT_SCHEMA;
        d->bytes = sizeof(*d);
        kuc_observation = o;
    }
    if (!o || !kgf_lock || !kuc_lock) {
        error = ENOMEM;
    } else if (PAGE_SIZE != KUC_CPU_PAGE) {
        error = ENOTSUP;
    } else {
        uint32_t touched = 0, ended = 0;
        error = kebab_rpmh_gpu_cp_client(&kcp_native.owner, &touched, &ended);
        o->detail.quarantined = o->run.quarantined = touched && (error || ended);
    }
    if (o) {
        o->detail.result = o->run.result = (uint32_t)error;
    }
    kuc_result = error;
    __atomic_store_n(&kuc_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_client_snapshot(kebab_gpu_client_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kuc_observation) {
        return kuc_result;
    }
    memcpy(out, kuc_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_CLIENT_H */
''',
    'iokit/Kernel/arm/KebabGpuUserClient.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_USER_CLIENT_H
#define KEBAB_GPU_USER_CLIENT_H
/*
 * kebab 0059: AGXDeviceUserClient, the user client houji's Turnip opens (open type 0x4147), with the
 * name the stock sandbox profiles admit. Every call goes to KebabGpuAbiDecoder.h (houji's version 1
 * records plus SubmitBatch, direct or through the NTNL tunnel) over the A650 core
 * (KebabNativeA650Client.h); a CPU map's token comes back through clientMemoryForType(),
 * write-combined.
 *
 * Registered (its metaclass exists from boot), but nothing creates one until stage 3: no service
 * names it as its IOUserClientClass and none of ours makes one in newUserClient(). Until the core
 * runs for good, opening one fails (the core answers ENODEV outside GPUCLIENT). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h.
 */
#include <IOKit/IOUserClient.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSymbol.h>

class AGXDeviceUserClient : public IOUserClient {
	OSDeclareDefaultStructors(AGXDeviceUserClient);

	KGDConnection *fConnection;
	task_t fTask;
	bool fOpened;

public:
	bool initWithTask(task_t owningTask, void *securityID, UInt32 type) APPLE_KEXT_OVERRIDE;
	bool start(IOService *provider) APPLE_KEXT_OVERRIDE;
	void free() APPLE_KEXT_OVERRIDE;
	IOReturn clientClose(void) APPLE_KEXT_OVERRIDE;
	IOReturn clientDied(void) APPLE_KEXT_OVERRIDE;
	IOReturn externalMethod(uint32_t selector, IOExternalMethodArguments *args, IOExternalMethodDispatch *dispatch,
	    OSObject *target, void *reference) APPLE_KEXT_OVERRIDE;
	IOReturn clientMemoryForType(UInt32 type, IOOptionBits *options, IOMemoryDescriptor **memory) APPLE_KEXT_OVERRIDE;
};

OSDefineMetaClassAndStructors(AGXDeviceUserClient, IOUserClient);

bool
AGXDeviceUserClient::initWithTask(task_t owningTask, void *securityID, UInt32 type)
{
	fConnection = NULL;
	fTask = NULL;
	fOpened = false;
	if (type != KGA_OPEN_TYPE || !owningTask || !IOUserClient::initWithTask(owningTask, securityID, type)) {
		return false;
	}
	fTask = owningTask;
	return true;
}

bool
AGXDeviceUserClient::start(IOService *provider)
{
	if (!IOUserClient::start(provider)) {
		return false;
	}
	fConnection = (KGDConnection *)IOMalloc(sizeof(KGDConnection));
	if (!fConnection) {
		return false;
	}
	if (KGDOpen(fConnection, &kuc_core, fTask) != kIOReturnSuccess) {
		KGDDestroy(fConnection);
		IOFree(fConnection, sizeof(KGDConnection));
		fConnection = NULL;
		return false;
	}
	fOpened = true;
	return true;
}

/* Everything the connection holds goes back to the core, freed once its last fence has retired */
IOReturn
AGXDeviceUserClient::clientClose(void)
{
	if (fConnection && fOpened) {
		KGDClose(fConnection);
	}
	terminate();
	return kIOReturnSuccess;
}

IOReturn
AGXDeviceUserClient::clientDied(void)
{
	return clientClose();
}

void
AGXDeviceUserClient::free()
{
	if (fConnection) {
		KGDDestroy(fConnection);
		IOFree(fConnection, sizeof(KGDConnection));
		fConnection = NULL;
	}
	IOUserClient::free();
}

/* Structures only, inline (the largest record, SubmitBatch's, is 3,104 bytes plus the tunnel's 8) */
IOReturn
AGXDeviceUserClient::externalMethod(uint32_t selector, IOExternalMethodArguments *args, IOExternalMethodDispatch *,
    OSObject *, void *)
{
	if (!fConnection || !fOpened) {
		return kIOReturnNotOpen;
	}
	if (!args || args->scalarInputCount || args->scalarOutputCount || args->structureInputDescriptor ||
	    args->structureOutputDescriptor || args->asyncWakePort) {
		return kIOReturnBadArgument;
	}
	return KGDCall(fConnection, selector, args->structureInput, args->structureInputSize, args->structureOutput,
	           args->structureOutputSize);
}

/* A BoCpuMap token: the object's memory, write-combined in the caller's task */
IOReturn
AGXDeviceUserClient::clientMemoryForType(UInt32 type, IOOptionBits *options, IOMemoryDescriptor **memory)
{
	if (!fConnection || !fOpened || !options || !memory) {
		return kIOReturnBadArgument;
	}
	auto *m = (IOMemoryDescriptor *)KGDMemoryForToken(fConnection, type);     /* retained */
	if (!m) {
		return kIOReturnBadArgument;
	}
	*options = kIOMapWriteCombineCache;
	*memory = m;
	return kIOReturnSuccess;
}

/* GPUCLIENT's check that the class above is registered */
static int
KUCClassRegistered(void)
{
	const OSSymbol *name = OSSymbol::withCString("AGXDeviceUserClient");
	if (!name) {
		return 0;
	}
	const OSMetaClass *meta = OSMetaClass::getMetaClassWithName(name);
	name->release();
	return meta == AGXDeviceUserClient::metaClass &&
	       meta->getSuperClass() == IOUserClient::metaClass ? 1 : 0;
}
#endif /* KEBAB_GPU_USER_CLIENT_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>52)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE; kebab 0058: 52 is GPUFAULT/GPUHANG */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>53)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE; kebab 0058: 52 is GPUFAULT/GPUHANG; kebab 0059: 53 is GPUCLIENT */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_fault.h \\\n', '\tkebab_gpu_fault.h \\\n\tkebab_gpu_abi.h \\\n\tkebab_gpu_client.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Fault.h"        /* kebab 0058 */\n',
         '#include "KebabNativeA650Fault.h"        /* kebab 0058 */\n'
         '#include "KebabNativeA650Client.h"       /* kebab 0059 */\n'
         '#include "KebabGpuUserClient.h"          /* kebab 0059 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''        kebab_gmu_boot_quarantine((unsigned)(error ? error : kind == 1 ? 14 : 60));   /* EFAULT, ETIMEDOUT */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
''', '''        kebab_gmu_boot_quarantine((unsigned)(error ? error : kind == 1 ? 14 : 60));   /* EFAULT, ETIMEDOUT */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0059: GPUCLIENT, on the CP GPUFAST left: the same lock and CP checks as GPUFAULT. Its last
 * command buffer makes a permission fault nothing acknowledges, so once client work is on the ring
 * (*ended) the CP is quarantined whatever the result: the GPU ends for this boot
 * (KebabNativeA650Client.h). */
extern int kebab_a650_gpu_client_locked(uint32_t *, uint32_t *);
int kebab_rpmh_gpu_cp_client(KebabA650CpOwnerToken *token, uint32_t *touched, uint32_t *ended);
int
kebab_rpmh_gpu_cp_client(KebabA650CpOwnerToken *token, uint32_t *touched, uint32_t *ended)
{
    if (!touched || *touched || !ended || *ended || !KARSourceBound() || kebab_a650_zap_render_gate()) {
        return 95;
    }
    if (__atomic_exchange_n(&kebab_rpmh_global_lock.busy, 1, __ATOMIC_ACQ_REL)) {
        return 16;
    }
    int error = kebab_rpmh_gpu_cp_check_locked(token);
    if (!error && (!kebab_gpu_cp_book.complete || !kebab_gpu_cp_record->held ||
        kebab_gpu_cp_record->phase != KCP_EXECUTED || kebab_gpu_cp_record->result ||
        kebab_gpu_cp_record->epoch != 1 || kebab_gpu_cp_record->final_fence != 2 ||
        kebab_gpu_cp_record->final_rptr != KCP_FINAL_WPTR ||
        !kebab_gpu_cp_record->GPU_DMA_observed || !kebab_gpu_cp_record->namespace_unchanged)) {
        error = 95;
    }
    if (!error) {
        error = kebab_a650_gpu_client_locked(touched, ended);
    }
    if ((error && *touched) || *ended) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)(error ? error : 14));    /* EFAULT, the permission fault */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_HANG 117u          /* kebab 0058 */\n'
         'extern void kebab_a650_gpu_fault_hold_prepare(uint32_t);\n',
         '#define UD_GPU_HANG 117u          /* kebab 0058 */\n'
         'extern void kebab_a650_gpu_fault_hold_prepare(uint32_t);\n'
         '#define UD_GPU_CLIENT 118u        /* kebab 0059 */\n'
         'extern void kebab_a650_gpu_client_hold_prepare(void);\n'),
        ('    if(received==8 && !memcmp(buf,"GPUHANG\\n",8))return UD_GPU_HANG;          /* kebab 0058 */\n',
         '    if(received==8 && !memcmp(buf,"GPUHANG\\n",8))return UD_GPU_HANG;          /* kebab 0058 */\n'
         '    if(received==10 && !memcmp(buf,"GPUCLIENT\\n",10))return UD_GPU_CLIENT;    /* kebab 0059 */\n'),
        ('\t} else if (command == UD_GPU_HANG) {         /* kebab 0058 */\n'
         '\t\tkebab_a650_gpu_fault_hold_prepare(2);\n',
         '\t} else if (command == UD_GPU_HANG) {         /* kebab 0058 */\n'
         '\t\tkebab_a650_gpu_fault_hold_prepare(2);\n'
         '\t} else if (command == UD_GPU_CLIENT) {       /* kebab 0059 */\n'
         '\t\tkebab_a650_gpu_client_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('''        printf("KEBAB %s: end; result=%d;\\n", name, result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
''', '''        printf("KEBAB %s: end; result=%d;\\n", name, result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0059: GPUCLIENT. The checks, the core's counts, the words the GPU wrote, the privilege test
 * and bank 1's registers, the close, then the end line, the last one. The whole record, with every
 * call's result, is capture source 53. */
#include <kern/kebab_gpu_client.h>
extern "C" void kebab_a650_gpu_client_hold_prepare(void);
extern "C" void
kebab_a650_gpu_client_hold_prepare(void)
{
    const int result = kebab_a650_gpu_client_prepare();
    auto *o = (kebab_gpu_client_observation *)IOMalloc(sizeof(kebab_gpu_client_observation));
    if (o && !kebab_a650_gpu_client_snapshot(o) && o->detail.magic == KEBAB_GPU_CLIENT_MAGIC) {
        const auto *d = &o->detail;
        const auto *r = &o->run;
        printf("KEBAB GPUCLIENT: checks; registered=%u apriv=%#x s2cr0=%#x sctlr1=%#x table_error=%u "
            "sqe_pages=%u kernel_leaves=%#llx,%#llx,%#llx client_leaves=%#llx,%#llx,%#llx\\n", d->registered,
            d->apriv, d->s2cr0, d->sctlr1, d->table_error, d->sqe_pages, (unsigned long long)d->kernel_ring_leaf,
            (unsigned long long)d->kernel_sqe_leaf, (unsigned long long)d->kernel_fence_leaf,
            (unsigned long long)d->client_ring_leaf, (unsigned long long)d->client_sqe_leaf,
            (unsigned long long)d->client_fence_leaf);
        printf("KEBAB GPUCLIENT: core; spaces=%u/%u/%u switches=%u tlbi=%u polls=%u,%u,%u bos=%u/%u/%u "
            "imports=%u pages=%u/%u tables=%u deferred=%u submissions=%u ring_waits=%u inflight=%u "
            "core_refused=%u\\n", d->spaces_opened, d->spaces_freed, d->spaces_kept, d->switches, d->tlbi,
            d->switch_tlb_polls, d->idle_polls, d->unmap_tlb_polls, d->bos_allocated, d->bos_freed, d->bos_kept,
            d->imports, d->pages_mapped, d->pages_unmapped, d->table_pages, d->deferred, d->submissions,
            d->ring_waits, d->inflight_max, d->core_refused);
        printf("KEBAB GPUCLIENT: calls; calls=%u refused=%u probes=%u tunnelled=%u logged=%u untouched=%u "
            "meta_bytes=%u token=%#x cpu_bytes=%u\\n", d->calls, d->refused, d->probes, d->tunnelled,
            d->log_count, d->gpu_untouched, d->meta_bytes, d->cpu_token, d->cpu_bytes);
        printf("KEBAB GPUCLIENT: words; c=%#x a=%#x,%#x,%#x small=%#x b=%#x,%#x import=%#x,%#x fences=%llu,%llu,"
            "%llu,%llu,%llu\\n", d->c_word, d->a_data[0], d->a_data[1], d->a_data[2], d->a_small, d->b_data[0],
            d->b_data[1], d->import_word, d->import_neighbour, (unsigned long long)d->fence_c,
            (unsigned long long)d->fence_a1, (unsigned long long)d->fence_b1, (unsigned long long)d->fence_a2,
            (unsigned long long)d->fence_a3);
        printf("KEBAB GPUCLIENT: privilege; fence=%llu before=%#x after=%#x a=%#x,%#x path=%u verdict=%u by=%u "
            "lost=%u faults=%u,%u b_late=%#x,%#x\\n", (unsigned long long)d->fence_a5, d->priv_before,
            d->priv_after, d->a_data[3], d->a_data[4], d->priv_path, d->verdict, d->detected_by, d->lost,
            d->a_faults, d->b_faults, d->b_late_wait, d->b_late_submit);
        const auto *f = &d->fault;
        printf("KEBAB GPUCLIENT: fault; valid=%u gate=%d gfsr=%#x fsr=%#x far=%#llx fsynr0=%#x fsynr1=%#x "
            "read_error=%u\\n", f->valid, f->gate, f->gfsr, f->fsr, (unsigned long long)f->far, f->fsynr0,
            f->fsynr1, f->read_error);
        printf("KEBAB GPUCLIENT: close; mask_error=%u mask_restored=%u spi_disabled=%u restore_polls=%u "
            "thread=%u,%u,%u deliveries=%u stray=%u idle_wakeups=%u\\n", d->mask_error, r->mask_restored,
            r->spi_disabled, r->restore_polls, r->thread_started, r->thread_stopped, r->thread_error,
            r->deliveries, r->stray, r->idle_wakeups);
        printf("KEBAB GPUCLIENT: end; result=%d; phase=%u reason=%u step=%u run_reason=%u touched=%u "
            "quarantined=%u ended=%u retired=%llu submitted=%llu elapsed_us=%llu\\n", result, d->phase, d->reason,
            d->failed_step, r->reason, d->touched, d->quarantined, d->ended, (unsigned long long)d->retired_at_end,
            (unsigned long long)d->submitted_at_end, (unsigned long long)d->elapsed_us);
    } else {
        printf("KEBAB GPUCLIENT: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
'''),
        ('''    if(source==52) {        /* kebab 0058: GPUFAULT or GPUHANG */
''', '''    if(source==53) {        /* kebab 0059: GPUCLIENT */
        if(argument)return 22;
        auto *data=(kebab_gpu_client_observation *)IOMalloc(sizeof(kebab_gpu_client_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_client_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=53;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==52) {        /* kebab 0058: GPUFAULT or GPUHANG */
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name in NEW_FILES:
        if (tree / name).exists():
            raise SystemExit(f'{name}: already exists')
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0059' in text or 'kebab_gpu_client.h' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in NEW_FILES.items():
        (tree / name).write_text(text)
        print('created', tree / name)
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
