#!/usr/bin/env python3
"""The GPU's commands on a thread of their own, and a report of a GPU register access that never ends
(kebab 0066), after runs 93 and 94.

Runs 93 and 94: GPURESET, sent while iOS was still starting, hung. Run 94's trace stopped after
"cp read" (the watchdog's third look at the CP's position, 756 ms into B3) and before "cp read
done": the driver thread never came back from taking kgf_lock, the cheap gate's reads or the CP's
registers, and which one is unknown. The console thread runs every command itself, so FASTBOOT was
never read and the phone needed its buttons both times. Run 95, the same kernel once iOS had
settled, passed.

1. The native driver's commands (GPUIRQ to GPURESET, kebab 0053-0064) run on a thread of their own
   (bsd/dev/kebab_usb.c). The console thread goes on reading commands while one runs. Until it
   ends, another command that takes the GPU's owners or sends an RPMh vote is refused (it would
   wait for the same owners), and a capture waits; everything else, FASTBOOT and REBOOT included,
   runs as before.
2. Each read of the GPU's registers (the GPU, its SMMU, the GMU and CX block, the GPU's clock
   controller, the RSCC), each read of GCC by the driver, each wait for kgf_lock and each cache flush
   and barrier records where it is before it starts, in memory: three slots (the driver thread, the
   other threads, interrupt context), each with the site, the offset, the CPU and the start, and the
   access before it. kgf_lock's holder is recorded too (KebabNativeA650Where.h).
3. The console thread checks the slots every millisecond (kebab_gpu_where_check()). An access that
   has not ended after 400 ms is reported once, and again at 5 s and 60 s: "KEBAB GPUSTALL: ..."
   lines with every slot, the lock's holder, and four GCC registers the driver already reads (the
   GPU's block reset and three clock branches), through a read-only map of GCC's page 0x171000,
   outside the GPU. No register of the GPU's own is read for the report.

No change to what the driver does with the GPU. Nothing new on the host (the records compile to
nothing there).

usage: patch-kebab-gpu-where.py XNU_TREE (after patch-kebab-gpu-trace.py)
"""
import sys
from pathlib import Path

WHERE_H = r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_WHERE_H
#define KEBAB_NATIVE_A650_WHERE_H
/*
 * kebab 0066: where the GPU driver's threads are in their accesses to the GPU's registers, for a
 * report when one never ends. Runs 93 and 94: GPURESET, sent while iOS was starting, hung at the
 * watchdog's look at the CP's position (taking kgf_lock, the cheap gate's reads or the CP's
 * registers: the trace could not tell which).
 *
 * Each read of the GPU's registers (the GPU, its SMMU, the GMU and CX block, the GPU's clock
 * controller, the RSCC), each read of GCC by the driver, each wait for kgf_lock and each cache flush
 * and barrier records, before it starts, its site, its offset, its CPU and the time, and clears the
 * site when it ends. Three slots: the driver thread (KGFThread), the other threads (the console's
 * GPU commands, the boot chain) and interrupt context. Memory only; kgf_lock's holder too.
 * kebab_gpu_where_check() (KebabGpuFirstAttachNative.cpp), on the console thread, reports an access
 * that has not ended. Nothing on the host.
 */
enum : uint32_t {
    KGW_NONE, KGW_GPU, KGW_SMMU, KGW_GMU, KGW_CC, KGW_RSCC, KGW_GCC, KGW_LOCK, KGW_FLUSH, KGW_BARRIER,
    KGW_SITES
};
enum : unsigned { KGW_DRIVER, KGW_COMMAND, KGW_INTERRUPT, KGW_SLOTS };

#if defined(KERNEL) && !defined(KGF_HOST)
#include <kern/cpu_number.h>
#include <kern/thread.h>
#include <machine/machine_routines.h>
#include <mach/mach_time.h>

struct KGWSlot {
    uint32_t site, arg, cpu, count;     /* the access under way (KGW_NONE: none); accesses begun */
    uint64_t since;                     /* when it began */
    uint32_t last_site, last_arg;       /* the access before it, and when that ended */
    uint64_t left;
};
static KGWSlot kgw_slot[KGW_SLOTS];
static thread_t kgw_driver;             /* KGFThread, while it runs */
static uint32_t kgw_holder;             /* kgf_lock's holder: its slot + 1, 0 for none */

static inline unsigned
KGWSlotOf(void)
{
    if (ml_at_interrupt_context()) {
        return KGW_INTERRUPT;
    }
    return current_thread() == __atomic_load_n(&kgw_driver, __ATOMIC_RELAXED) ? KGW_DRIVER : KGW_COMMAND;
}
static inline void
KGWEnter(uint32_t site, uint32_t arg)
{
    KGWSlot *s = &kgw_slot[KGWSlotOf()];
    s->arg = arg;
    s->cpu = (uint32_t)cpu_number();
    s->since = mach_absolute_time();
    __atomic_store_n(&s->count, s->count + 1, __ATOMIC_RELAXED);
    __atomic_store_n(&s->site, site, __ATOMIC_RELEASE);
}
static inline void
KGWLeave(void)
{
    KGWSlot *s = &kgw_slot[KGWSlotOf()];
    s->last_site = s->site;
    s->last_arg = s->arg;
    s->left = mach_absolute_time();
    __atomic_store_n(&s->site, (uint32_t)KGW_NONE, __ATOMIC_RELEASE);
}
#define KGWHold(on) __atomic_store_n(&kgw_holder, (on) ? KGWSlotOf() + 1 : 0u, __ATOMIC_RELAXED)
#define KGWSetDriver(thread) __atomic_store_n(&kgw_driver, (thread), __ATOMIC_RELAXED)
#else
#define KGWEnter(site, arg) do { } while (0)
#define KGWLeave() do { } while (0)
#define KGWHold(on) do { } while (0)
#define KGWSetDriver(thread) do { } while (0)
#endif

/* One register read at base + off, recorded with its offset */
static inline uint32_t
KGWRead32(uint32_t site, uintptr_t base, uint32_t off)
{
    KGWEnter(site, off);
    const uint32_t v = *(volatile const uint32_t *)(base + off);
    KGWLeave();
    return v;
}
static inline uint64_t
KGWRead64(uint32_t site, uintptr_t base, uint32_t off)
{
    KGWEnter(site, off);
    const uint64_t v = *(volatile const uint64_t *)(base + off);
    KGWLeave();
    return v;
}
#endif
'''

LOCK_FILES = [
    'iokit/Kernel/arm/KebabNativeA650Fence.h',
    'iokit/Kernel/arm/KebabNativeA650Fast.h',
    'iokit/Kernel/arm/KebabNativeA650Client.h',
    'iokit/Kernel/arm/KebabNativeA650Fault.h',
    'iokit/Kernel/arm/KebabNativeA650Reset.h',
    'iokit/Kernel/arm/KebabNativeA650Cycle.h',
    'iokit/Kernel/arm/KebabNativeA650Recover.h',
]

EDITS = {
    'iokit/Kernel/arm/KebabNativeA650Render.h': [
        ('''#include "KebabA650RenderNative.h"
#include <kern/KebabA650RenderBinding.h>
''', '''#include "KebabA650RenderNative.h"
#include <kern/KebabA650RenderBinding.h>
#include "KebabNativeA650Where.h"       /* kebab 0066 */
'''),
        ('''static uint32_t
KARReadGpu(uint32_t word)
{
    return *(volatile const uint32_t *)(kcp_native.base + word * 4);
}
''', '''static uint32_t
KARReadGpu(uint32_t word)
{
    return KGWRead32(KGW_GPU, kcp_native.base, word * 4);      /* kebab 0066: recorded */
}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Cp.h': [
        (''' uint32_t sp=*(volatile const uint32_t*)(g+0x14340),ao=*(volatile const uint32_t*)(g+0x24c14);
 uint32_t info=*(volatile const uint32_t*)(g+0x14648),cfg=*(volatile const uint32_t*)(c+0x1010),cx=*(volatile const uint32_t*)(c+0x106c);
''', ''' /* kebab 0066: each read recorded (KebabNativeA650Where.h) */
 uint32_t sp=KGWRead32(KGW_GMU,g,0x14340),ao=KGWRead32(KGW_GMU,g,0x24c14);
 uint32_t info=KGWRead32(KGW_GMU,g,0x14648),cfg=KGWRead32(KGW_CC,c,0x1010),cx=KGWRead32(KGW_CC,c,0x106c);
'''),
        (''' if(!base)return 22;*out=*(volatile const uint32_t*)(base+off);return 0;
}
static void KCPNativeBarrier(void*)
{
#if defined(__aarch64__)
 __asm__ volatile("dsb sy":::"memory");
#else
 OSMemoryBarrier();
#endif
}
''', ''' if(!base)return 22;*out=KGWRead32(base==kho_native.base?KGW_GMU:KGW_GPU,base,off);return 0;
}
static void KCPNativeBarrier(void*)
{
 KGWEnter(KGW_BARRIER,0);
#if defined(__aarch64__)
 __asm__ volatile("dsb sy":::"memory");
#else
 OSMemoryBarrier();
#endif
 KGWLeave();
}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650GpuVm.h': [
        (''' if(!n || !n->clock[i])return 95;*out=*(volatile const uint32_t*)(n->clock[i]+off-base);return 0;
}
static int KVGNativeClockBarrier(void*)
{
 if(KFNativeWorker(NULL))return 95;
#if defined(__aarch64__)
 __asm__ volatile("dsb sy":::"memory");
#else
 OSMemoryBarrier();
#endif
 return 0;
}
''', ''' if(!n || !n->clock[i])return 95;*out=KGWRead32(i==3?KGW_CC:KGW_GCC,n->clock[i]-base,off);return 0;   /* kebab 0066: recorded */
}
static int KVGNativeClockBarrier(void*)
{
 if(KFNativeWorker(NULL))return 95;
 KGWEnter(KGW_BARRIER,1);
#if defined(__aarch64__)
 __asm__ volatile("dsb sy":::"memory");
#else
 OSMemoryBarrier();
#endif
 KGWLeave();
 return 0;
}
'''),
        ('''kebab_a650_gpu_vm_ready_locked(&n->owner))return KG_CLOSED;*out=*(volatile const uint32_t*)(n->base+off);return 0;}
''', '''kebab_a650_gpu_vm_ready_locked(&n->owner))return KG_CLOSED;*out=KGWRead32(KGW_SMMU,n->base,off);return 0;}
'''),
        ('''kebab_a650_gpu_vm_ready_locked(&n->owner))return KG_CLOSED;*out=*(volatile const uint64_t*)(n->base+off);return 0;}
''', '''kebab_a650_gpu_vm_ready_locked(&n->owner))return KG_CLOSED;*out=KGWRead64(KGW_SMMU,n->base,off);return 0;}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Fast.h': [
        ('''    const uintptr_t clock = kvg_native.clock[3];
    const uint32_t cfg = *(volatile const uint32_t *)(clock + 0x1010);
    const uint32_t cx = *(volatile const uint32_t *)(clock + 0x106c);
''', '''    const uintptr_t clock = kvg_native.clock[3];
    const uint32_t cfg = KGWRead32(KGW_CC, clock, 0x1010);     /* kebab 0066: recorded */
    const uint32_t cx = KGWRead32(KGW_CC, clock, 0x106c);
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650GxOff.h': [
        ('''    *out = *(volatile const uint32_t *)(kcp_native.base + word * 4);
    return 0;
}

static int
KGXRawGpuStore(uint32_t word, uint32_t value)
''', '''    *out = KGWRead32(KGW_GPU, kcp_native.base, word * 4);      /* kebab 0066: recorded */
    return 0;
}

static int
KGXRawGpuStore(uint32_t word, uint32_t value)
'''),
        ('''    if (!base || off >= limit || (off & 3u)) {
        return 95;
    }
    *out = *(volatile const uint32_t *)(base + off);
    return 0;
}
''', '''    if (!base || off >= limit || (off & 3u)) {
        return 95;
    }
    *out = KGWRead32(space == KGX_GMU ? KGW_GMU : space == KGX_CC ? KGW_CC : KGW_RSCC, base, off);   /* kebab 0066 */
    return 0;
}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Map.h': [
        ('''static void
KGMClean(uintptr_t cpu, uint32_t bytes)
{
    flush_dcache((vm_offset_t)cpu, bytes, 0);
    KCPNativeBarrier(&kcp_native);
}
''', '''static void
KGMClean(uintptr_t cpu, uint32_t bytes)
{
    KGWEnter(KGW_FLUSH, bytes);         /* kebab 0066: recorded */
    flush_dcache((vm_offset_t)cpu, bytes, 0);
    KGWLeave();
    KCPNativeBarrier(&kcp_native);
}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        ('''        flush_dcache((vm_offset_t)b->pa[i], n * KUC_PAGE, TRUE);
        i += n;
''', '''        KGWEnter(KGW_FLUSH, n * KUC_PAGE);     /* kebab 0066: recorded */
        flush_dcache((vm_offset_t)b->pa[i], n * KUC_PAGE, TRUE);
        KGWLeave();
        i += n;
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Fence.h': [
        ('''static IOLock *kgf_lock;                /* one GPU access at a time: the gate, the registers, the ring */
''', '''static IOLock *kgf_lock;                /* one GPU access at a time: the gate, the registers, the ring */
#include "KebabNativeA650Where.h"       /* kebab 0066 */
/* kebab 0066: kgf_lock taken and given back with its wait and its holder recorded */
static inline void
KGFLock(void)
{
    KGWEnter(KGW_LOCK, 0);
    IOLockLock(kgf_lock);
    KGWLeave();
    KGWHold(1);
}
static inline void
KGFUnlock(void)
{
    KGWHold(0);
    IOLockUnlock(kgf_lock);
}
'''),
        ('''    auto *r = (kebab_gpu_fence_observation *)argument;
    __atomic_store_n(&r->thread_started, 1, __ATOMIC_RELEASE);
''', '''    auto *r = (kebab_gpu_fence_observation *)argument;
    KGWSetDriver(current_thread());     /* kebab 0066: its accesses in the driver's slot */
    __atomic_store_n(&r->thread_started, 1, __ATOMIC_RELEASE);
'''),
        ('''    __atomic_store_n(&r->thread_stopped, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&kgf_done, 1, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&kgf_done);
    thread_terminate(current_thread());
''', '''    KGWSetDriver(THREAD_NULL);          /* kebab 0066 */
    __atomic_store_n(&r->thread_stopped, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&kgf_done, 1, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&kgf_done);
    thread_terminate(current_thread());
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('''#include "KebabNativeA650GpuVm.h"
''', '''#include "KebabNativeA650Where.h"       /* kebab 0066 */
#include "KebabNativeA650GpuVm.h"
'''),
        ('''#include "KebabNativeA650Reset.h"        /* kebab 0064 */
''', '''#include "KebabNativeA650Reset.h"        /* kebab 0064 */

/* kebab 0066: the report of a GPU register access that never ends (KebabNativeA650Where.h), from the
 * console thread every millisecond. Memory only, and four GCC registers the driver already reads
 * (the GPU's block reset and three clock branches) through a read-only map of GCC's page 0x171000:
 * outside the GPU, and no register of the GPU's own. */
enum { KGW_STALL_MS = 400 };
static const char *const kgw_site_names[KGW_SITES] = {"nothing", "GPU register read", "SMMU read", "GMU/CX read",
    "GPU clock controller read", "RSCC read", "GCC read", "wait for kgf_lock", "cache flush", "barrier"};
static const char *const kgw_slot_names[KGW_SLOTS] = {"driver thread", "command thread", "interrupt"};
static uint32_t kgw_told_count[KGW_SLOTS], kgw_told_level[KGW_SLOTS];
static IOMemoryDescriptor *kgw_gcc_memory;
static IOMemoryMap *kgw_gcc_map;

static unsigned long long
KGWMs(uint64_t from, uint64_t to)
{
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(to > from ? to - from : 0, &ns);
    return (unsigned long long)(ns / NSEC_PER_MSEC);
}

static const char *
KGWSiteName(uint32_t site)
{
    return site < KGW_SITES ? kgw_site_names[site] : "?";
}

static void
KGWReport(unsigned stuck, uint32_t site, uint64_t now)
{
    const KGWSlot *s = &kgw_slot[stuck];
    const uint32_t holder = __atomic_load_n(&kgw_holder, __ATOMIC_RELAXED);
    printf("KEBAB GPUSTALL: the %s's %s at %#x (word %#x) on CPU %u has not ended after %llu ms; kgf_lock is held "
        "by %s\\n", kgw_slot_names[stuck], KGWSiteName(site), s->arg, s->arg / 4, s->cpu, KGWMs(s->since, now),
        holder && holder <= KGW_SLOTS ? kgw_slot_names[holder - 1] : "nobody");
    for (unsigned i = 0; i < KGW_SLOTS; ++i) {
        const KGWSlot *o = &kgw_slot[i];
        const uint32_t now_site = __atomic_load_n(&o->site, __ATOMIC_ACQUIRE);
        printf("KEBAB GPUSTALL: %s: accesses=%u now=%s,%#x cpu=%u for_ms=%llu; before=%s,%#x ended_ms_ago=%llu\\n",
            kgw_slot_names[i], o->count, KGWSiteName(now_site), now_site ? o->arg : 0, now_site ? o->cpu : 0,
            now_site ? KGWMs(o->since, now) : 0ull, KGWSiteName(o->last_site), o->last_arg,
            o->left ? KGWMs(o->left, now) : 0ull);
    }
    if (!kgw_gcc_map) {
        kgw_gcc_memory = IOMemoryDescriptor::withPhysicalAddress(0x171000, 0x1000, kIODirectionIn);
        if (kgw_gcc_memory) {
            kgw_gcc_map = kgw_gcc_memory->map(kIOMapAnywhere | kIOMapInhibitCache | kIOMapReadOnly);
        }
    }
    if (kgw_gcc_map && kgw_gcc_map->getLength() == 0x1000 && kgw_gcc_map->getVirtualAddress()) {
        const uintptr_t g = kgw_gcc_map->getVirtualAddress();
        printf("KEBAB GPUSTALL: GCC 0x71000=%#x 0x71004=%#x 0x7100c=%#x 0x71154=%#x\\n",
            *(volatile const uint32_t *)(g + 0x000), *(volatile const uint32_t *)(g + 0x004),
            *(volatile const uint32_t *)(g + 0x00c), *(volatile const uint32_t *)(g + 0x154));
    } else {
        printf("KEBAB GPUSTALL: GCC not mapped\\n");
    }
}

extern "C" void kebab_gpu_where_check(void);
extern "C" void
kebab_gpu_where_check(void)
{
    const uint64_t now = mach_absolute_time();
    for (unsigned i = 0; i < KGW_SLOTS; ++i) {
        const KGWSlot *s = &kgw_slot[i];
        const uint32_t site = __atomic_load_n(&s->site, __ATOMIC_ACQUIRE);
        if (site == KGW_NONE) {
            continue;
        }
        const unsigned long long ms = KGWMs(s->since, now);
        const uint32_t level = ms >= 60000 ? 3 : ms >= 5000 ? 2 : ms >= KGW_STALL_MS ? 1 : 0;
        const uint32_t count = __atomic_load_n(&s->count, __ATOMIC_RELAXED);
        if (!level || (count == kgw_told_count[i] && level <= kgw_told_level[i])) {
            continue;
        }
        kgw_told_count[i] = count;
        kgw_told_level[i] = level;
        KGWReport(i, site, now);
    }
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('''#include <kern/thread.h>
''', '''#include <kern/thread.h>
#include <kern/sched_prim.h>    /* kebab 0066 */
'''),
        ('''static boolean_t
ud_gpu_boot_refused(uint32_t command)
{
	switch (command) {
''', '''static boolean_t
ud_gpu_owner_command(uint32_t command)
{
	switch (command) {
'''),
        ('''	case UD_GPU_RESET:                                       /* kebab 0064 */
		return kebab_gpu_boot_refuse() != 0;
	default:
		return FALSE;
	}
}
''', '''	case UD_GPU_RESET:                                       /* kebab 0064 */
		return TRUE;
	default:
		return FALSE;
	}
}

static boolean_t
ud_gpu_boot_refused(uint32_t command)
{
	return ud_gpu_owner_command(command) && kebab_gpu_boot_refuse() != 0;
}

/*
 * kebab 0066: the native GPU driver's commands (GPUIRQ to GPURESET, kebab 0053-0064) run on a thread
 * of their own, so the console thread goes on reading commands while one runs (runs 93 and 94: a
 * GPURESET that never ended held the console thread, FASTBOOT was never read, and the phone needed
 * its buttons). Until it ends, another command that takes the GPU's owners or sends an RPMh vote is
 * refused, and a capture waits; everything else, FASTBOOT and REBOOT included, runs as before.
 */
static struct {
	uint32_t command;       /* the GPU command running, or about to; 0 for none */
	uint32_t started;       /* its thread runs */
	uint64_t since;
} ud_gpu;

extern void kebab_gpu_where_check(void);

static boolean_t
ud_gpu_native_command(uint32_t command)
{
	switch (command) {
	case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE: case UD_GPU_FAULT:
	case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_GPU_BOOT: case UD_GPU_RECOVER: case UD_GPU_GXOFF: case UD_GPU_CYCLE:
	case UD_GPU_RESET:
		return TRUE;
	default:
		return FALSE;
	}
}

static unsigned long long
ud_gpu_ms(void)
{
	uint64_t ns = 0;
	absolutetime_to_nanoseconds(mach_absolute_time() - ud_gpu.since, &ns);
	return (unsigned long long)(ns / 1000000);
}
'''),
        ('''static void
ud_thread(void *arg __unused, wait_result_t wr __unused)
{
''', '''/* kebab 0066: the GPU command thread; the timeout covers a wakeup between the load and the wait */
static void
ud_gpu_worker(void *arg __unused, wait_result_t wr __unused)
{
	for (;;) {
		const uint32_t command = __atomic_load_n(&ud_gpu.command, __ATOMIC_ACQUIRE);
		if (command == 0) {
			assert_wait_timeout((event_t)&ud_gpu.command, THREAD_UNINT, 100, NSEC_PER_MSEC);
			(void)thread_block(THREAD_CONTINUE_NULL);
			continue;
		}
		ud_run_reboot_command(command, FALSE);
		__atomic_store_n(&ud_gpu.command, 0u, __ATOMIC_RELEASE);
	}
}

static void
ud_gpu_start(void)
{
	thread_t thread = THREAD_NULL;
	if (ud_gpu.started) {
		return;
	}
	if (kernel_thread_start((thread_continue_t)ud_gpu_worker, NULL, &thread) != KERN_SUCCESS) {
		printf("KEBAB CONSOLE: no GPU command thread; GPU commands run on the console thread\\n");
		return;
	}
	thread_deallocate(thread);
	ud_gpu.started = 1;
}

/* kebab 0066: one console command, from the console thread */
static void
ud_console_command(uint32_t command)
{
	const uint32_t running = __atomic_load_n(&ud_gpu.command, __ATOMIC_ACQUIRE);
	if (ud_gpu.started && ud_gpu_native_command(command)) {
		if (running) {
			printf("KEBAB CONSOLE: command %u refused: GPU command %u has run %llu ms\\n", command, running,
			    ud_gpu_ms());
			return;
		}
		ud_gpu.since = mach_absolute_time();
		__atomic_store_n(&ud_gpu.command, command, __ATOMIC_RELEASE);
		thread_wakeup((event_t)&ud_gpu.command);
		return;
	}
	if (running && ud_gpu_owner_command(command)) {
		printf("KEBAB CONSOLE: command %u refused: GPU command %u has run %llu ms\\n", command, running,
		    ud_gpu_ms());
		return;
	}
	if (running && (command == UD_REBOOT_FASTBOOT || command == UD_REBOOT_FASTBOOT2 ||
	    command == UD_REBOOT_PLAIN)) {
		printf("KEBAB CONSOLE: reset asked for while GPU command %u has run %llu ms\\n", running, ud_gpu_ms());
	}
	ud_run_reboot_command(command, FALSE);
}

static void
ud_thread(void *arg __unused, wait_result_t wr __unused)
{
'''),
        ('''            if(ud.cap_pending && !ud.cap_wire_len) {
''', '''            if(ud.cap_pending && !ud.cap_wire_len && !__atomic_load_n(&ud_gpu.command,__ATOMIC_ACQUIRE)) {  /* kebab 0066 */
'''),
        ('''		if (command != 0) ud_run_reboot_command(command, FALSE);
''', '''		if (command != 0) ud_console_command(command);    /* kebab 0066 */
'''),
        ('''		kebab_vol_poll();
		ud.vol_stream = kebab_vol_active();
		ud_sleep_ms(1);
''', '''		kebab_vol_poll();
		ud.vol_stream = kebab_vol_active();
		kebab_gpu_where_check();        /* kebab 0066 */
		ud_sleep_ms(1);
'''),
        ('''	if (ud.failed) return;
	ud.running = true;
	if (kernel_thread_start((thread_continue_t)ud_thread, NULL, &thread) != KERN_SUCCESS) {
''', '''	if (ud.failed) return;
	ud_gpu_start();                 /* kebab 0066: before the console thread reads a command */
	ud.running = true;
	if (kernel_thread_start((thread_continue_t)ud_thread, NULL, &thread) != KERN_SUCCESS) {
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    where = tree / 'iokit/Kernel/arm/KebabNativeA650Where.h'
    if where.exists():
        raise SystemExit(f'{where}: already there')
    texts = {}
    for name in set(EDITS) | set(LOCK_FILES):
        text = (tree / name).read_text()
        if 'kebab 0066' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in EDITS.get(name, []):
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        if name in LOCK_FILES:
            locks, unlocks = text.count('IOLockLock(kgf_lock)'), text.count('IOLockUnlock(kgf_lock)')
            if not locks or locks != unlocks:
                raise SystemExit(f'{name}: {locks} locks and {unlocks} unlocks of kgf_lock')
            # The wrappers themselves (Fence.h) keep the raw calls.
            body = text.split('KGFUnlock(void)\n{\n    KGWHold(0);\n    IOLockUnlock(kgf_lock);\n}\n', 1)
            if len(body) == 2:
                head, tail = body
                tail = tail.replace('IOLockLock(kgf_lock)', 'KGFLock()').replace('IOLockUnlock(kgf_lock)', 'KGFUnlock()')
                text = head + 'KGFUnlock(void)\n{\n    KGWHold(0);\n    IOLockUnlock(kgf_lock);\n}\n' + tail
            else:
                text = text.replace('IOLockLock(kgf_lock)', 'KGFLock()').replace('IOLockUnlock(kgf_lock)', 'KGFUnlock()')
        texts[name] = text
    for name, text in sorted(texts.items()):
        (tree / name).write_text(text)
        print('patched', tree / name)
    where.write_text(WHERE_H)
    print('wrote', where)


if __name__ == '__main__':
    main()
