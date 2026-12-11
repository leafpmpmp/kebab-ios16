#!/usr/bin/env python3
"""The core serves user clients for the rest of the boot (kebab 0069, stage 3 step 4b; on top of 0068).

GPUSERVE (new KebabNativeA650Serve.h) sets the user client's core up exactly as GPURESET does: the same
checks of where GPUFAST left the CP, GPUFENCE's engine with the cheap gate, the watchdog at 500 ms, late
deliveries served, recovery on (KGZRecover(), at most KEBAB_GPU_RESET_MAX per boot), but runs no script
and never stops. It takes the once flags of GPURESET, GPUCLIENT, GPUGXOFF and GPUCYCLE; its record is a
GPURESET record.

The RPMh lock (owner, 2026-12-11: "Hold it for good"): every GPU access passes the cheap gate, which
refuses unless kebab_rpmh_global_lock is held. kebab_rpmh_gpu_cp_serve() (KebabA650CpOwner.inc) runs
the same owner and CP checks as kebab_rpmh_gpu_cp_run() and keeps the lock when GPUSERVE succeeds; on a
failure it lets it go as before, quarantining only once the GPU was touched. From then on every RPMh
vote in that boot is refused; Wi-Fi's boot votes are over before the GPU chain starts.

At boot (KebabGpuBoot.h): after a chain that passed, when /chosen/hios-gpu-metal is 1 or 2 and
AGXAccelerator was published (kebab_gpu_accel_agx()), the gpu-boot thread runs GPUMAP, GPUFENCE and GPUFAST (the console's wrappers and end lines), then GPUSERVE, before
the console's GPU commands are let through. New lines: "KEBAB GPUBOOT: serve step N NAME; ...",
"KEBAB GPUSERVE: end; result=..." and "KEBAB GPUSERVE: boot; ...", also printed by console GPUBOOT.

AGXAccelerator's open of type 0x4147 (KebabNoAccelerator.cpp) now goes to kebab_gpu_user_client_new():
while the core serves, an AGXDeviceUserClient attached beneath the service and started (a space of the
core's); before that kIOReturnNotReady; with no space free the core's answer, kIOReturnNoResources
(AGXDeviceUserClient keeps its open error). Every open now reaps first, as a submission does: a
space whose process was killed while its job hung is found once the verdict is in. ACCEL? prints the client's last refusal as an IOReturn and
then GPUSERVE's state and each recovery.

A space's WaitFence wait while serving is THREAD_INTERRUPTIBLE: it ends at its thread's abort (the
process killed) with EINTR, kIOReturnAborted; a signal does not end it. Everything else waits as before.

Console GPUUSER (125, on the GPU command thread; refused while the boot chain or another GPU command
runs): the user client through its IOKit objects with the kernel as the task: the service's class chain
(IOGPU, IOAcceleratorES); type 1 and a marker refused; type 0x4147 made beneath the service; Query and
DeviceInfo; two objects allocated and mapped, their memory through clientMemoryForType(); a
CP_MEM_WRITE of a word into the other; Submit, WaitFence, the word, GetStatus (no faults); spaces opened
until the core refuses; all closed (the first through clientDied()); the spaces back to their count.
One line: "KEBAB GPUUSER: end; result=...".

Host tested on t66's GPURESET model (with the gates refusing unless the lock is held): served after
GPUFAST, no GPU access while idle, a hang recovered while serving, an aborted waiter answered at once,
the killed process's close recovering the next hang, spaces out at four, everything freed, the lock
still held; a process killed while its job hangs, its space found by the next open after the verdict
(kIOReturnNoResources without the open's reap); refused cleanly after GPURESET and before GPUFAST. GPURESET's model and 0059's client model
pass unchanged.

usage: patch-kebab-gpu-serve.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'iokit/Kernel/arm/KebabNativeA650Serve.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_SERVE_H
#define KEBAB_NATIVE_A650_SERVE_H
/*
 * kebab 0069: stage 3 step 4b, the core serves user clients for the rest of the boot (GPUSERVE).
 * Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Reset.h.
 *
 * GPUSERVE runs once per boot, from the gpu-boot thread after GPUMAP, GPUFENCE and GPUFAST
 * (KebabGpuBoot.h, when /chosen/hios-gpu-metal is 1 or 2). It sets the core up exactly as GPURESET
 * does (the same checks of where GPUFAST left the CP, the same engine with the cheap gate, the
 * watchdog at 500 ms, late deliveries served, recovery on through KGZRecover()), but runs no script
 * and never stops: the engine, the core and the GX power-off/on maps stay for the boot.
 *
 * The RPMh lock: every GPU access goes through the cheap gate, which refuses unless
 * kebab_rpmh_global_lock is held. GPUSERVE takes it through kebab_rpmh_gpu_cp_serve(), which keeps
 * it once GPUSERVE succeeds (owner: "Hold it for good"). From then on every RPMh vote is refused,
 * and with it every console command that takes the GPU's owners. Wi-Fi's boot votes are over before
 * the chain starts (the chain waits for them, and nothing votes after them).
 *
 * GPUSERVE takes the once flags of GPURESET, GPUCLIENT, GPUGXOFF and GPUCYCLE, as GPURESET takes the
 * last three; GPURECOVER, GPUSPACE, GPUFAULT and GPUHANG must not have run. Its record is a GPURESET
 * record (kgz_observation): KGZRecover() writes each recovery there, at most KEBAB_GPU_RESET_MAX per
 * boot; past that the GPU is lost for the boot and every client is told (ENXIO).
 *
 * The user client: AGXAccelerator (KebabNoAccelerator.cpp) asks kebab_gpu_user_client_new() for open
 * type 0x4147. While the core serves it makes AGXDeviceUserClient, attached beneath the service (so a
 * sandbox check sees IOGPU above it) and started (a space of the core's); otherwise it answers
 * kIOReturnNotReady. A space's WaitFence wait ends when its thread is aborted while serving (EINTR,
 * kIOReturnAborted), so a process being killed does not sit in it; a signal does not end it.
 *
 * Console GPUUSER (on the GPU command thread, any number of times while serving): the user client
 * through its IOKit objects, as a process would reach it, with the kernel as the task: the service's
 * class chain; type 1 and a marker refused; type 0x4147 made, attached beneath the service; Query and
 * DeviceInfo; two objects allocated, mapped, their memory through clientMemoryForType(); a command
 * buffer writing a word into the other; Submit, WaitFence, the word, GetStatus; spaces opened until
 * the core refuses; all closed (one through clientDied()), and the spaces back to their count before.
 * failed_step counts those checks from 1 (the class chain). Console ACCEL? prints GPUSERVE's state after
 * the opens.
 *
 * Not yet for several processes at once: 0066's access recorder (KebabNativeA650Where.h) keeps one slot
 * for every thread but the engine's, so with processes calling the core together it keeps only the
 * latest access, and an access that never ends may not be the one reported. Per-thread records come
 * before real clients do.
 */
#ifndef KGF_HOST
#include <IOKit/IOBufferMemoryDescriptor.h>
#endif

static uint32_t ksv_once;
static int ksv_result = EAGAIN;
static kebab_gpu_reset_observation *ksv_observation;
static uint64_t ksv_since;
static uint64_t ksv_made, ksv_refused, ksv_tests;

extern "C" int kebab_rpmh_gpu_cp_serve(KebabA650CpOwnerToken *, uint32_t *);

/* Under the RPMh lock (kebab_rpmh_gpu_cp_serve()), kept on success */
extern "C" int kebab_a650_gpu_serve_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_serve_locked(uint32_t *touched)
{
    auto *o = ksv_observation;
    if (!touched || *touched || !o || kgz_observation != o || !kgf_lock || !kuc_lock || !kgy_gmu ||
        kuc_observation != &o->client) {
        return ENOTSUP;
    }
    auto *z = &o->detail;
    auto *r = &o->client.run;
    auto *d = &o->client.detail;
    if (__atomic_load_n(&ksv_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgz_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgx_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgy_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) || __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || kvg_space_ttbr0 || kuc_recover || __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGZFail(z, KGZR_STATE, ENOTSUP);
    }
    d->registered = (uint32_t)KUCClassRegistered();
    if (!d->registered) {
        return KGZFail(z, KGZR_REGISTER, ENOENT);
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
    int error = KGQSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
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
        return KGZFail(z, KGZR_ACCESS, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != KUC_START || i.rptr != KUC_START || i.shadow != KUC_START ||
        i.fence != KUC_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE) || d->apriv != 0x6e) {
        return KGZFail(z, KGZR_STATE, EIO);
    }
    error = KUCLeaves(d);
    if (error) {
        return KGZFail(z, error == EPERM ? KGZR_TABLE : KGZR_LEAVES, error);
    }
    uint64_t live = 0;
    error = KVGNativeRead64(&kvg_native, 0x9020, &live);
    if (error || ((live ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL)) ||
        ((kvg_engine.after.cb[1].ttbr0 ^ kuc_kernel_ttbr0) & (KG_PTE_PA | 0xffff000000000000ULL))) {
        return KGZFail(z, KGZR_TABLE, error ? error : EEXIST);
    }
    d->phase = KGC_CHECKED;
    z->phase = KGZ_CHECKED;
    *touched = z->touched = d->touched = r->touched = 1;

    /* The core with recovery on, the engine; nothing stops them */
    memset(kuc_space, 0, sizeof(kuc_space));
    kuc_installed = nullptr;
    kuc_grave = kuc_kept = nullptr;
    kuc_lost = kuc_blamed = 0;
    kuc_ring_head = kuc_ring_count = kuc_ring_words = 0;
    kuc_next_fence = KUC_FIRST;
    kgz_begin = begin;
    kuc_recover = KGZRecover;
    KUCFresh();
    kgf_late_ok = 1;
    error = KGFStart(r);
    if (error) {
        KGFStop(r);                     /* as GPURESET after a failed start: the mask back, the SPI off */
        KUCCloseIrq(&o->client);
        kuc_recover = nullptr;
        kgf_late_ok = 0;
        return KGZFail(z, KGZR_ACCESS, error);
    }
    __atomic_store_n(&kuc_live, 1, __ATOMIC_RELEASE);
    d->phase = KGC_RUNNING;
    z->phase = KGZ_RUNNING;
    __atomic_store_n(&kuc_serving, 1, __ATOMIC_RELEASE);
    return 0;
}

extern "C" int kebab_a650_gpu_serve_prepare(const kebab_gpu_cycle_gmu *gmu);
extern "C" int
kebab_a650_gpu_serve_prepare(const kebab_gpu_cycle_gmu *gmu)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&ksv_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? ksv_result : EBUSY;
    }
    /* GPURESET, GPUCLIENT, GPUGXOFF and GPUCYCLE share what this runs: their once flags are taken too */
    uint32_t *const others[4] = {&kgz_once, &kuc_once, &kgx_once, &kgy_once};
    bool claimed[4] = {};
    for (unsigned n = 0; n < 4; ++n) {
        expected = 0;
        claimed[n] = __atomic_compare_exchange_n(others[n], &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
    }
    auto *o = (kebab_gpu_reset_observation *)IOMalloc(sizeof(kebab_gpu_reset_observation));
    if (!kuc_lock) {
        kuc_lock = IOLockAlloc();
    }
    if (o) {
        memset(o, 0, sizeof(*o));
        KGFRecordInit(&o->client.run, KUC_FIRST);
        auto *d = &o->client.detail;
        d->magic = KEBAB_GPU_CLIENT_MAGIC;
        d->schema = KEBAB_GPU_CLIENT_SCHEMA;
        d->bytes = sizeof(*d);
        auto *z = &o->detail;
        z->magic = KEBAB_GPU_RESET_MAGIC;
        z->schema = KEBAB_GPU_RESET_SCHEMA;
        z->bytes = sizeof(*z);
        KGZDetails(&o->down, &o->up);
        ksv_observation = o;
        if (claimed[0]) {
            kgz_observation = o;
        }
        if (claimed[1]) {
            kuc_observation = &o->client;
        }
    }
    if (!o || !kgf_lock || !kuc_lock) {
        error = ENOMEM;
    } else if (!claimed[0] || !claimed[1] || !claimed[2] || !claimed[3]) {
        error = KGZFail(&o->detail, KGZR_STATE, EBUSY);
    } else if (PAGE_SIZE != KUC_CPU_PAGE) {
        error = ENOTSUP;
    } else if (!gmu || !gmu->irq_mask || !gmu->irq_rearm || !gmu->tcm_word || !gmu->hfi_read || !gmu->hfi_write ||
        !gmu->hfi_barrier) {
        error = EINVAL;
    } else {
        kgy_gmu = gmu;
        kgx_irq_mask = gmu->irq_mask;
        error = KGXMap();
        if (error) {
            KGZFail(&o->detail, KGZR_ACCESS, error);
        } else {
            uint32_t touched = 0;
            error = kebab_rpmh_gpu_cp_serve(&kcp_native.owner, &touched);
            o->detail.quarantined = o->client.detail.quarantined = o->client.run.quarantined = touched && error;
        }
        if (error) {
            KGXUnmap();                 /* as GPURESET: a partial map too */
            kgx_irq_mask = NULL;
            kgy_gmu = NULL;
        }
    }
    if (o) {
        o->detail.result = o->client.detail.result = o->client.run.result = (uint32_t)error;
    }
    /* GPURESET, GPUCLIENT, GPUGXOFF, GPUCYCLE: GPUSERVE ran */
    int *const results[4] = {&kgz_result, &kuc_result, &kgx_result, &kgy_result};
    for (unsigned n = 0; n < 4; ++n) {
        if (claimed[n]) {
            *results[n] = EALREADY;
            __atomic_store_n(others[n], 2, __ATOMIC_RELEASE);
        }
    }
    if (!error) {
        ksv_since = mach_absolute_time();
    }
    ksv_result = error;
    __atomic_store_n(&ksv_once, 2, __ATOMIC_RELEASE);
    return error;
}

#ifndef KGF_HOST
/* AGXAccelerator's open of type 0x4147: the user client, attached beneath `provider` and started */
extern "C" IOReturn kebab_gpu_user_client_new(IOService *provider, task_t task, void *security, UInt32 type,
    IOUserClient **handler);
extern "C" IOReturn
kebab_gpu_user_client_new(IOService *provider, task_t task, void *security, UInt32 type, IOUserClient **handler)
{
    if (!handler) {
        return kIOReturnBadArgument;
    }
    *handler = NULL;
    if (!provider || !task || type != KGA_OPEN_TYPE) {
        return kIOReturnBadArgument;
    }
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE)) {
        return kIOReturnNotReady;
    }
    AGXDeviceUserClient *client = new AGXDeviceUserClient;
    if (!client) {
        __atomic_add_fetch(&ksv_refused, 1, __ATOMIC_RELAXED);
        return kIOReturnNoMemory;
    }
    IOReturn result = kIOReturnSuccess;
    if (!client->initWithTask(task, security, type)) {
        result = kIOReturnBadArgument;
    } else if (!client->attach(provider)) {
        result = kIOReturnError;
    } else if (!client->start(provider)) {
        result = client->openError() ? client->openError() : kIOReturnError;
        client->detach(provider);
    }
    if (result) {
        client->release();
        __atomic_add_fetch(&ksv_refused, 1, __ATOMIC_RELAXED);
        return result;
    }
    *handler = client;
    __atomic_add_fetch(&ksv_made, 1, __ATOMIC_RELAXED);
    return kIOReturnSuccess;
}
#endif /* !KGF_HOST */

static uint32_t
KSVSpacesUsed(void)
{
    uint32_t used = 0;
    IOLockLock(kuc_lock);
    if (!KUCCheck()) {
        KUCReap();                      /* a space closed before its last fence retired goes first */
    }
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        used += kuc_space[slot].used ? 1u : 0u;
    }
    IOLockUnlock(kuc_lock);
    return used;
}

/* Console ACCEL? after the opens: GPUSERVE's state, read without the core's lock (counts only) */
extern "C" void kebab_gpu_serve_report(void);
extern "C" void
kebab_gpu_serve_report(void)
{
    const uint32_t once = __atomic_load_n(&ksv_once, __ATOMIC_ACQUIRE);
    const auto *o = ksv_observation;
    if (once != 2 || !o) {
        printf("KEBAB GPUSERVE: report; ran=%u\n", once);
        return;
    }
    const auto *z = &o->detail;
    uint32_t used = 0;
    for (uint32_t slot = 0; slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        used += kuc_space[slot].used ? 1u : 0u;
    }
    const uint64_t since_ms = ksv_since ? KGFNs(ksv_since, mach_absolute_time()) / NSEC_PER_MSEC : 0;
    printf("KEBAB GPUSERVE: report; result=%d serving=%u since_ms=%llu made=%llu refused=%llu tests=%llu spaces=%u "
        "submitted=%u retired=%u recoveries=%u,%u lost=%u verdict=%u late=%u core_verdicts=%u flushes=%u "
        "pin_refused=%u cp_moves=%u reason=%u\n", ksv_result, __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE),
        (unsigned long long)since_ms, (unsigned long long)ksv_made, (unsigned long long)ksv_refused,
        (unsigned long long)ksv_tests, used, __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE), z->resets, z->refused, kuc_lost,
        __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE), kgf_late_deliveries, kuc_core_verdicts, kuc_import_flushes,
        kuc_pin_refused, kgf_cp_moves, z->reason);
    for (uint32_t n = 0; n < z->resets && n < KEBAB_GPU_RESET_MAX; ++n) {
        const auto *e = &z->event[n];
        printf("KEBAB GPUSERVE: recovery %u; at_ms=%llu verdict=%u by=%u guilty=%u lost=%u done=%u total_us=%llu\n",
            n + 1, (unsigned long long)(e->at_us / 1000), e->verdict, e->by, e->guilty, e->lost, e->done,
            (unsigned long long)e->total_us);
    }
}

#ifndef KGF_HOST
/* ---- console GPUUSER ---- */
static IOReturn
KSVCall(IOUserClient *client, uint32_t method, const void *in, uint32_t in_size, void *out, uint32_t out_size)
{
    IOExternalMethodArguments a;
    memset(&a, 0, sizeof(a));
    a.version = kIOExternalMethodArgumentsCurrentVersion;
    a.selector = method;
    a.structureInput = in;
    a.structureInputSize = in_size;
    a.structureOutput = out;
    a.structureOutputSize = out_size;
    return client->externalMethod(method, &a, nullptr, nullptr, nullptr);
}

/* An object's memory through clientMemoryForType(): its kernel address, the descriptor kept in *m */
static volatile uint32_t *
KSVMemory(IOUserClient *client, uint64_t handle, uint64_t bytes, IOMemoryDescriptor **m, IOReturn *why)
{
    kga_cpu_map in = {};
    kga_cpu_map_reply out = {};
    in.handle = handle;
    *m = nullptr;
    *why = KSVCall(client, KGA_BO_CPU_MAP, &in, sizeof(in), &out, sizeof(out));
    if (*why) {
        return nullptr;
    }
    IOOptionBits options = 0;
    *why = client->clientMemoryForType(out.token, &options, m);
    auto *buffer = OSDynamicCast(IOBufferMemoryDescriptor, *m);
    if (*why || !buffer || options != kIOMapWriteCombineCache || out.bytes < bytes || buffer->getLength() < bytes) {
        *why = *why ? *why : kIOReturnBadMedia;
        return nullptr;
    }
    return (volatile uint32_t *)buffer->getBytesNoCopy();
}

extern "C" void kebab_gpu_user_test(void);
extern "C" void
kebab_gpu_user_test(void)
{
    uint32_t failed = 0, step = 0, word = 0, before = 0, after = 0, opened = 0, refused_at = 0;
    IOReturn why = kIOReturnSuccess, refusal = kIOReturnSuccess;
    uint64_t fence = 0, faults = ~0ull;
    const uint32_t value = 0xa69c0069u;
    IOUserClient *client[KEBAB_GPU_CLIENT_SPACES + 1] = {};
    IOMemoryDescriptor *mib = nullptr, *mdst = nullptr;
    IOService *service = nullptr;
#define KSV_CHECK(cond, ret) do { ++step; if (!failed && !(cond)) { failed = step; why = (ret); } } while (0)
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE)) {
        printf("KEBAB GPUUSER: end; result=%d; the core is not serving\n", ENODEV);
        return;
    }
    __atomic_add_fetch(&ksv_tests, 1, __ATOMIC_RELAXED);
    OSDictionary *match = IOService::serviceMatching("AGXAccelerator");
    if (match) {
        service = IOService::copyMatchingService(match);
        match->release();
    }
    /* 1: the class chain */
    KSV_CHECK(service && service->metaCast("IOGPU") && service->metaCast("IOAcceleratorES"), kIOReturnNotFound);
    before = KSVSpacesUsed();
    /* 2-4: type 1 and a marker refused; type 0x4147 made, beneath the service */
    IOUserClient *other = nullptr;
    IOReturn rt = service ? service->newUserClient(kernel_task, kernel_task, 1, nullptr, &other) : kIOReturnNotFound;
    KSV_CHECK(rt == kIOReturnUnsupported && !other, rt);
    rt = service ? service->newUserClient(kernel_task, kernel_task, 0x41470069u, nullptr, &other) : kIOReturnNotFound;
    KSV_CHECK(rt == kIOReturnUnsupported && !other, rt);
    rt = service ? service->newUserClient(kernel_task, kernel_task, KGA_OPEN_TYPE, nullptr, &client[0]) :
        kIOReturnNotFound;
    KSV_CHECK(!rt && client[0] && client[0]->metaCast("AGXDeviceUserClient") && client[0]->getProvider() == service,
        rt ? rt : kIOReturnNotAttached);
    IOUserClient *c = failed ? nullptr : client[0];
    /* 5-6: Query, DeviceInfo */
    kga_params params = {};
    kga_device_info info = {};
    if (c) {
        rt = KSVCall(c, KGA_QUERY, nullptr, 0, &params, sizeof(params));
        KSV_CHECK(!rt && params.abi_version == KGA_VERSION, rt);
        rt = KSVCall(c, KGA_GET_DEVICE_INFO, nullptr, 0, &info, sizeof(info));
        KSV_CHECK(!rt && info.chip_id == KGD_CHIP_ID && info.va_size >= 0x200000, rt);
    }
    /* 7-10: a command buffer's object and a destination, mapped where the client chooses */
    kga_handle ib = {}, dst = {};
    const uint64_t ib_va = info.va_start + 0x100000, dst_va = ib_va + 0x10000;
    if (c && !failed) {
        kga_bo_alloc alloc = {};
        alloc.bytes = 16384;
        alloc.align_log2 = 12;
        rt = KSVCall(c, KGA_BO_ALLOC, &alloc, sizeof(alloc), &ib, sizeof(ib));
        KSV_CHECK(!rt && ib.handle, rt);
        alloc.bytes = 4096;
        rt = KSVCall(c, KGA_BO_ALLOC, &alloc, sizeof(alloc), &dst, sizeof(dst));
        KSV_CHECK(!rt && dst.handle, rt);
        kga_bo_map map = {};
        kga_bo_map_reply placed = {};
        map.handle = ib.handle;
        map.iova = ib_va;
        map.permissions = 1;
        map.shareability = 3;           /* inner, as GPURESET's script maps */
        rt = KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
        KSV_CHECK(!rt && placed.iova == ib_va, rt);
        map.handle = dst.handle;
        map.iova = dst_va;
        map.permissions = 3;
        rt = KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
        KSV_CHECK(!rt && placed.iova == dst_va, rt);
    }
    /* 11-12: their memory through clientMemoryForType() */
    volatile uint32_t *ib_cpu = nullptr, *dst_cpu = nullptr;
    if (c && !failed) {
        ib_cpu = KSVMemory(c, ib.handle, 16384, &mib, &rt);
        KSV_CHECK(ib_cpu, rt);
        dst_cpu = failed ? nullptr : KSVMemory(c, dst.handle, 4096, &mdst, &rt);
        KSV_CHECK(dst_cpu, rt);
    }
    /* 13-16: CP_MEM_WRITE of the word into the destination; Submit, WaitFence, the word, GetStatus */
    if (c && !failed) {
        uint32_t words[4];
        const uint32_t count = KUCWrite(words, (uint32_t)dst_va, value);
        for (uint32_t n = 0; n < count; ++n) {
            ib_cpu[n] = words[n];
        }
        KGMClean((uintptr_t)ib_cpu, count * 4);
        kga_submit submit = {};
        kga_fence done = {};
        submit.buffer_count = 1;
        submit.buffers[0].handle = ib.handle;
        submit.buffers[0].iova = ib_va;
        submit.buffers[0].bytes = count * 4;
        rt = KSVCall(c, KGA_SUBMIT, &submit, sizeof(submit), &done, sizeof(done));
        fence = done.fence;
        KSV_CHECK(!rt && fence, rt);
        kga_wait wait = {};
        wait.fence = fence;
        wait.timeout_ns = 1000ull * NSEC_PER_MSEC;
        rt = failed ? kIOReturnError : KSVCall(c, KGA_WAIT_FENCE, &wait, sizeof(wait), nullptr, 0);
        KSV_CHECK(!rt, rt);
        KGMClean((uintptr_t)dst_cpu, KUC_PAGE);
        word = dst_cpu[0];
        KSV_CHECK(word == value, kIOReturnIOError);
        kga_status status = {};
        rt = KSVCall(c, KGA_GET_STATUS, nullptr, 0, &status, sizeof(status));
        faults = status.faults;
        KSV_CHECK(!rt && !faults, rt ? rt : kIOReturnIOError);
    }
    if (mib) {
        mib->release();
    }
    if (mdst) {
        mdst->release();
    }
    /* 17: spaces opened until the core refuses: as many as were free (no process opens or closes meanwhile) */
    opened = client[0] ? 1 : 0;
    for (uint32_t n = 1; c && n <= KEBAB_GPU_CLIENT_SPACES; ++n) {
        rt = service->newUserClient(kernel_task, kernel_task, KGA_OPEN_TYPE, nullptr, &client[n]);
        if (rt) {
            client[n] = nullptr;
            refused_at = n;
            refusal = rt;
            break;
        }
        ++opened;
    }
    if (c) {
        KSV_CHECK(refusal == kIOReturnNoResources && opened + before == KEBAB_GPU_CLIENT_SPACES, refusal);
    }
    /* 18: all closed, the first through clientDied() with its objects still held; the spaces back */
    for (uint32_t n = 0; n <= KEBAB_GPU_CLIENT_SPACES; ++n) {
        if (client[n]) {
            if (n) {
                client[n]->clientClose();
            } else {
                client[n]->clientDied();
            }
            client[n]->release();
            client[n] = nullptr;
        }
    }
    after = KSVSpacesUsed();
    KSV_CHECK(after == before, kIOReturnStillOpen);
    if (service) {
        service->release();
    }
#undef KSV_CHECK
    printf("KEBAB GPUUSER: end; result=%d; failed_step=%u why=%#x fence=%llu word=%#x faults=%llu spaces=%u,%u "
        "opened=%u refused_at=%u,%#x\n", failed ? EIO : 0, failed, (unsigned)why, (unsigned long long)fence, word,
        (unsigned long long)faults, before, after, opened, refused_at, (unsigned)refusal);
}
#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_SERVE_H */
''',
}

EDITS = {
    'bsd/dev/KebabA650CpOwner.inc': [
        (r'''{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_reset_locked);
}

/* Read-only, bounded normal-context inventory. This does not open the
 * existing PAS13 namespace mutation gate and cannot issue a secure call. */
''',
         r'''{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_reset_locked);
}
/* kebab 0069: GPUSERVE, the same lock and CP checks as GPURESET; on success the lock stays held for
 * the rest of the boot (owner, 2026-12-11: "Hold it for good"): the serving core's every GPU access
 * passes the cheap gate, and every RPMh vote after it is refused. On a failure it is let go as
 * kebab_rpmh_gpu_cp_run() lets it go, quarantined only once the GPU was touched. */
extern int kebab_a650_gpu_serve_locked(uint32_t *);
int kebab_rpmh_gpu_cp_serve(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_serve(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    if (!touched || *touched || !KARSourceBound() || kebab_a650_zap_render_gate()) {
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
        error = kebab_a650_gpu_serve_locked(touched);
    }
    if (!error) {
        return 0;                       /* held for good */
    }
    if (*touched) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)error);
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* Read-only, bounded normal-context inventory. This does not open the
 * existing PAS13 namespace mutation gate and cannot issue a secure call. */
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        (r'''extern void kebab_battery_report(void);   /* kebab 0022 */
#define UD_GPU_ACCEL_REPORT 124u   /* kebab 0068 */
extern void kebab_gpu_accel_report(void);   /* kebab 0068 */
extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */
extern void kebab_framebuffer_records(void);   /* kebab 0025 */
extern void kebab_battery_empty_test(void);   /* kebab 0027 */
''',
         r'''extern void kebab_battery_report(void);   /* kebab 0022 */
#define UD_GPU_ACCEL_REPORT 124u   /* kebab 0068 */
extern void kebab_gpu_accel_report(void);   /* kebab 0068 */
#define UD_GPU_USER 125u           /* kebab 0069 */
extern void kebab_gpu_user_test(void);   /* kebab 0069 */
extern void kebab_framebuffer_check(int repaint);   /* kebab 0023 */
extern void kebab_framebuffer_records(void);   /* kebab 0025 */
extern void kebab_battery_empty_test(void);   /* kebab 0027 */
'''),
        (r'''		if (ud_command_seen(buf, received, "ACCEL?\n", sizeof("ACCEL?\n") - 1)) {
			return UD_GPU_ACCEL_REPORT;   /* kebab 0068 */
		}
		if (ud_command_seen(buf, received, "FBCHECK\n", sizeof("FBCHECK\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
''',
         r'''		if (ud_command_seen(buf, received, "ACCEL?\n", sizeof("ACCEL?\n") - 1)) {
			return UD_GPU_ACCEL_REPORT;   /* kebab 0068 */
		}
		if (ud_command_seen(buf, received, "GPUUSER\n", sizeof("GPUUSER\n") - 1)) {
			return UD_GPU_USER;           /* kebab 0069 */
		}
		if (ud_command_seen(buf, received, "FBCHECK\n", sizeof("FBCHECK\n") - 1)) {
			return UD_FB_CHECK;           /* kebab 0023 */
		}
'''),
        (r'''	case UD_GPU_GXOFF:                                       /* kebab 0062 */
	case UD_GPU_CYCLE:                                       /* kebab 0063 */
	case UD_GPU_RESET:                                       /* kebab 0064 */
		return TRUE;
	default:
		return FALSE;
''',
         r'''	case UD_GPU_GXOFF:                                       /* kebab 0062 */
	case UD_GPU_CYCLE:                                       /* kebab 0063 */
	case UD_GPU_RESET:                                       /* kebab 0064 */
	case UD_GPU_USER:                                        /* kebab 0069: the serving core's test */
		return TRUE;
	default:
		return FALSE;
'''),
        (r'''	switch (command) {
	case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE: case UD_GPU_FAULT:
	case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_GPU_BOOT: case UD_GPU_RECOVER: case UD_GPU_GXOFF: case UD_GPU_CYCLE:
	case UD_GPU_RESET:
		return TRUE;
	default:
		return FALSE;
''',
         r'''	switch (command) {
	case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE: case UD_GPU_FAULT:
	case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_GPU_BOOT: case UD_GPU_RECOVER: case UD_GPU_GXOFF: case UD_GPU_CYCLE:
	case UD_GPU_RESET: case UD_GPU_USER:                     /* kebab 0069 */
		return TRUE;
	default:
		return FALSE;
'''),
        (r'''		kebab_a650_gpu_cycle_hold_prepare();
	} else if (command == UD_GPU_RESET) {        /* kebab 0064 */
		kebab_a650_gpu_reset_hold_prepare();
	} else if (command == UD_ZAP_EXIT) {
		int result=kebab_secure_exit_prepare();
		printf("KEBAB ZAPEXIT: end; worker=%d; separate hardware completion receipt\n",result);
''',
         r'''		kebab_a650_gpu_cycle_hold_prepare();
	} else if (command == UD_GPU_RESET) {        /* kebab 0064 */
		kebab_a650_gpu_reset_hold_prepare();
	} else if (command == UD_GPU_USER) {         /* kebab 0069 */
		kebab_gpu_user_test();
	} else if (command == UD_ZAP_EXIT) {
		int result=kebab_secure_exit_prepare();
		printf("KEBAB ZAPEXIT: end; worker=%d; separate hardware completion receipt\n",result);
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        (r''' * the client whose table was installed, as all work since a switch is that client's, and nothing
 * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside
 * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.
 *
 * kebab 0064 (stage 2 step 8): with recovery on (kuc_recover, GPURESET only), the call that takes the
 * verdict in recovers (KebabNativeA650Reset.h: the GPU power-cycled, the engine restarted) instead,
''',
         r''' * the client whose table was installed, as all work since a switch is that client's, and nothing
 * is freed afterwards (bank 1 may still point at a client's table). The core only runs inside
 * GPUCLIENT, under the GPU owner's lock; anything else that calls it is told there is no device.
 * kebab 0069: or for the rest of the boot after GPUSERVE (KebabNativeA650Serve.h), the lock held.
 *
 * kebab 0064 (stage 2 step 8): with recovery on (kuc_recover, GPURESET only), the call that takes the
 * verdict in recovers (KebabNativeA650Reset.h: the GPU power-cycled, the engine restarted) instead,
'''),
        (r'''static int kuc_result = EAGAIN;
static IOLock *kuc_lock;                /* the core's state; taken under a connection's lock, never the other way */
static uint32_t kuc_live, kuc_lost, kuc_blamed;
static KUCSpace kuc_space[KEBAB_GPU_CLIENT_SPACES];
static KUCSpace *kuc_installed;         /* bank 1's table: a client's, or none (the kernel's) */
static KUCBo *kuc_grave;                /* released, waiting for their fence */
''',
         r'''static int kuc_result = EAGAIN;
static IOLock *kuc_lock;                /* the core's state; taken under a connection's lock, never the other way */
static uint32_t kuc_live, kuc_lost, kuc_blamed;
static uint32_t kuc_serving;           /* kebab 0069: GPUSERVE's core, for the rest of the boot */
static KUCSpace kuc_space[KEBAB_GPU_CLIENT_SPACES];
static KUCSpace *kuc_installed;         /* bank 1's table: a client's, or none (the kernel's) */
static KUCBo *kuc_grave;                /* released, waiting for their fence */
'''),
        (r'''}

/* Until `seq` retires, the GPU is lost, or the time is up. Retired first: a fence that completed
 * before the GPU was lost still completed. */
static int
KUCWaitSeq(uint32_t seq, uint64_t timeout_ns)
{
    const uint64_t begin = mach_absolute_time();
    for (;;) {
''',
         r'''}

/* Until `seq` retires, the GPU is lost, or the time is up. Retired first: a fence that completed
 * before the GPU was lost still completed. kebab 0069: `abortable`, a process's wait while the core
 * serves: EINTR once its thread is aborted (its process killed). THREAD_INTERRUPTIBLE, not
 * THREAD_ABORTSAFE: a signal (thread_abort_safely()) does not end the wait. */
static int
KUCWaitSeq(uint32_t seq, uint64_t timeout_ns, bool abortable = false)
{
    const uint64_t begin = mach_absolute_time();
    for (;;) {
'''),
        (r'''        if (ms > KGF_IDLE_MS) {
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
''',
         r'''        if (ms > KGF_IDLE_MS) {
            ms = KGF_IDLE_MS;
        }
        const wait_result_t asserted = assert_wait_timeout((event_t)&kgf_retired,
            abortable ? THREAD_INTERRUPTIBLE : THREAD_UNINT, (uint32_t)ms, NSEC_PER_MSEC);
        if (asserted == THREAD_INTERRUPTED) {
            return EINTR;
        }
        if ((int32_t)(__atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) - seq) >= 0 ||
            __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE)) {
            clear_wait(current_thread(), THREAD_AWAKENED);
        } else if (thread_block(THREAD_CONTINUE_NULL) == THREAD_INTERRUPTED) {
            return EINTR;
        }
    }
}
'''),
        (r'''    auto *d = KUCD();
    IOLockLock(kuc_lock);
    int error = KUCCheck();
    KUCSpace *s = nullptr;
    for (uint32_t slot = 0; !error && !s && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        if (!kuc_space[slot].used) {
''',
         r'''    auto *d = KUCD();
    IOLockLock(kuc_lock);
    int error = KUCCheck();
    if (!error) {
        KUCReap();                      /* kebab 0069: a space closed before its last fence retired */
        error = KUCCheck();
    }
    KUCSpace *s = nullptr;
    for (uint32_t slot = 0; !error && !s && slot < KEBAB_GPU_CLIENT_SPACES; ++slot) {
        if (!kuc_space[slot].used) {
'''),
        (r'''    const uint64_t total = timeout_ns < limit ? timeout_ns : limit, begin = mach_absolute_time();
    for (;;) {
        const uint64_t spent = KGFNs(begin, mach_absolute_time());
        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0);
        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
        } else if (error != ETIMEDOUT) {
            KGFTrace("wait; fence=%llu error=%d\n", (unsigned long long)fence, error);
        }
        if (error == ETIMEDOUT || (!error && !kuc_recover)) {
            return error;
        }
        /* The verdict taken in (kebab 0064: recovered from, with recovery on); a fence a recovery lost
''',
         r'''    const uint64_t total = timeout_ns < limit ? timeout_ns : limit, begin = mach_absolute_time();
    for (;;) {
        const uint64_t spent = KGFNs(begin, mach_absolute_time());
        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0,
            __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE) != 0);     /* kebab 0069 */
        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
        } else if (error != ETIMEDOUT && error != EINTR) {
            KGFTrace("wait; fence=%llu error=%d\n", (unsigned long long)fence, error);
        }
        if (error == ETIMEDOUT || error == EINTR || (!error && !kuc_recover)) {
            return error;
        }
        /* The verdict taken in (kebab 0064: recovered from, with recovery on); a fence a recovery lost
'''),
    ],
    'iokit/Kernel/arm/KebabGpuAbiDecoder.h': [
        (r'''    case EPERM: return kIOReturnNotPermitted;
    case ENODEV: return kIOReturnNotReady;
    case ENXIO: return kIOReturnIOError;        /* the GPU is lost */
    default: return kIOReturnError;
    }
}
''',
         r'''    case EPERM: return kIOReturnNotPermitted;
    case ENODEV: return kIOReturnNotReady;
    case ENXIO: return kIOReturnIOError;        /* the GPU is lost */
    case EINTR: return kIOReturnAborted;        /* kebab 0069: a wait the caller's abort ended */
    default: return kIOReturnError;
    }
}
'''),
    ],
    'iokit/Kernel/arm/KebabGpuUserClient.h': [
        (r''' * (KebabNativeA650Client.h); a CPU map's token comes back through clientMemoryForType(),
 * write-combined.
 *
 * Registered (its metaclass exists from boot), but nothing creates one until stage 3: no service
 * names it as its IOUserClientClass and none of ours makes one in newUserClient(). Until the core
 * runs for good, opening one fails (the core answers ENODEV outside GPUCLIENT). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h.
 */
#include <IOKit/IOUserClient.h>
''',
         r''' * (KebabNativeA650Client.h); a CPU map's token comes back through clientMemoryForType(),
 * write-combined.
 *
 * Registered (its metaclass exists from boot). kebab 0069: AGXAccelerator's newUserClient() makes one
 * through kebab_gpu_user_client_new() (KebabNativeA650Serve.h) once GPUSERVE's core serves; before
 * that, opening one fails (the core answers ENODEV outside GPUCLIENT and GPUSERVE). Included in
 * KebabGpuFirstAttachNative.cpp after KebabNativeA650Client.h.
 */
#include <IOKit/IOUserClient.h>
'''),
        (r'''	KGDConnection *fConnection;
	task_t fTask;
	bool fOpened;

public:
	bool initWithTask(task_t owningTask, void *securityID, UInt32 type) APPLE_KEXT_OVERRIDE;
	bool start(IOService *provider) APPLE_KEXT_OVERRIDE;
	void free() APPLE_KEXT_OVERRIDE;
''',
         r'''	KGDConnection *fConnection;
	task_t fTask;
	bool fOpened;
	IOReturn fOpenError;                /* kebab 0069: why start() failed, for newUserClient() */

public:
	IOReturn openError(void) const { return fOpenError; }
	bool initWithTask(task_t owningTask, void *securityID, UInt32 type) APPLE_KEXT_OVERRIDE;
	bool start(IOService *provider) APPLE_KEXT_OVERRIDE;
	void free() APPLE_KEXT_OVERRIDE;
'''),
        (r'''	fConnection = NULL;
	fTask = NULL;
	fOpened = false;
	if (type != KGA_OPEN_TYPE || !owningTask || !IOUserClient::initWithTask(owningTask, securityID, type)) {
		return false;
	}
''',
         r'''	fConnection = NULL;
	fTask = NULL;
	fOpened = false;
	fOpenError = kIOReturnSuccess;
	if (type != KGA_OPEN_TYPE || !owningTask || !IOUserClient::initWithTask(owningTask, securityID, type)) {
		return false;
	}
'''),
        (r'''AGXDeviceUserClient::start(IOService *provider)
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
''',
         r'''AGXDeviceUserClient::start(IOService *provider)
{
	if (!IOUserClient::start(provider)) {
		fOpenError = kIOReturnError;
		return false;
	}
	fConnection = (KGDConnection *)IOMalloc(sizeof(KGDConnection));
	if (!fConnection) {
		fOpenError = kIOReturnNoMemory;
		return false;
	}
	fOpenError = KGDOpen(fConnection, &kuc_core, fTask);
	if (fOpenError != kIOReturnSuccess) {
		KGDDestroy(fConnection);
		IOFree(fConnection, sizeof(KGDConnection));
		fConnection = NULL;
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        (r'''#include "KebabNativeA650GxOff.h"        /* kebab 0062 */
#include "KebabNativeA650Cycle.h"        /* kebab 0063 */
#include "KebabNativeA650Reset.h"        /* kebab 0064 */

/* kebab 0066: the report of a GPU register access that never ends (KebabNativeA650Where.h), from the
 * console thread every millisecond. Memory only, and four GCC registers the driver already reads
''',
         r'''#include "KebabNativeA650GxOff.h"        /* kebab 0062 */
#include "KebabNativeA650Cycle.h"        /* kebab 0063 */
#include "KebabNativeA650Reset.h"        /* kebab 0064 */
#include "KebabNativeA650Serve.h"        /* kebab 0069 */

/* kebab 0066: the report of a GPU register access that never ends (KebabNativeA650Where.h), from the
 * console thread every millisecond. Memory only, and four GCC registers the driver already reads
'''),
    ],
    'iokit/Kernel/arm/KebabGpuBoot.h': [
        (r'''    {"GPUIRQ", KGBIrq},
};

static void
KGBEndLine(const kebab_gpu_boot_record *r)
{
''',
         r'''    {"GPUIRQ", KGBIrq},
};

/*
 * kebab 0069 (stage 3 step 4b): GPUSERVE at boot. After a chain that passed, when /chosen/hios-gpu-metal
 * is 1 or 2 and AGXAccelerator was published (0068 falls back to 0048's service if it did not start):
 * GPUMAP, GPUFENCE and GPUFAST as the console runs them
 * (chain.sh), each printing the console's end lines, then GPUSERVE: the core serves user clients for the
 * rest of the boot, and the RPMh lock stays held (KebabNativeA650Serve.h). The first failure stops
 * there. The console's GPU and RPMh commands stay refused until this ends too.
 */
enum { KGBV_OFF = 0, KGBV_RUNNING = 1, KGBV_SERVING = 2, KGBV_STOPPED = 3, KGBV_SKIPPED = 4 };
static struct {
    uint32_t metal, phase, passed, failed_step, wifi, agx;
    int32_t result;
    uint64_t start_us, elapsed_us;
} kgb_serve;

static uint32_t KGBChosen(const char *property);
extern "C" uint32_t kebab_gpu_accel_agx(void);
extern "C" int kebab_a650_gpu_serve_prepare(const kebab_gpu_cycle_gmu *gmu);
static int KGBServeResult(void) { return kebab_a650_gpu_serve_prepare(&kebab_a650_gpu_cycle_gmu); }
static void
KGBServeHold(void)
{
    printf("KEBAB GPUSERVE: end; result=%d\n", KGBServeResult());
}

struct KGBServeStep {
    const char *name;
    void (*hold)(void);                 /* the console's wrapper: runs once, prints the end lines */
    int (*result)(void);                /* once run, the stored result */
};
static const KGBServeStep kgb_serve_steps[] = {
    {"GPUMAP", kebab_a650_gpu_map_hold_prepare, kebab_a650_gpu_map_prepare},
    {"GPUFENCE", kebab_a650_gpu_fence_hold_prepare, kebab_a650_gpu_fence_prepare},
    {"GPUFAST", kebab_a650_gpu_fast_hold_prepare, kebab_a650_gpu_fast_prepare},
    {"GPUSERVE", KGBServeHold, KGBServeResult},
};
#define KGB_SERVE_STEPS (sizeof(kgb_serve_steps) / sizeof(kgb_serve_steps[0]))

static void
KGBServe(int chain)
{
    const uint32_t metal = KGBChosen("hios-gpu-metal");
    kgb_serve.metal = metal;
    if (metal != 1 && metal != 2) {
        return;                         /* KGBV_OFF: 0048's service, nothing to serve */
    }
    kgb_serve.wifi = KGBWifiVotes();
    kgb_serve.agx = kebab_gpu_accel_agx();
    if (chain || kgb_serve.wifi == KGB_WIFI_VOTING || !kgb_serve.agx) {
        kgb_serve.phase = KGBV_SKIPPED;        /* no client could be made: the lock is not taken */
        kgb_serve.result = chain ? chain : !kgb_serve.agx ? ENODEV : EBUSY;
        return;
    }
    kgb_serve.phase = KGBV_RUNNING;
    kgb_serve.start_us = KGBNowUs();
    for (uint32_t i = 0; i < KGB_SERVE_STEPS; ++i) {
        const uint64_t start = KGBNowUs();
        kgb_serve_steps[i].hold();
        const int result = kgb_serve_steps[i].result();
        printf("KEBAB GPUBOOT: serve step %u %s; result=%d us=%llu\n", i + 1, kgb_serve_steps[i].name, result,
            (unsigned long long)(KGBNowUs() - start));
        if (result) {
            kgb_serve.failed_step = i + 1;
            kgb_serve.result = result;
            break;
        }
        ++kgb_serve.passed;
    }
    kgb_serve.elapsed_us = KGBNowUs() - kgb_serve.start_us;
    kgb_serve.phase = kgb_serve.failed_step ? KGBV_STOPPED : KGBV_SERVING;
}

static void
KGBServeLine(void)
{
    printf("KEBAB GPUSERVE: boot; metal=%u agx=%u phase=%u passed=%u failed_step=%u result=%d wifi=%u ms=%llu\n",
        kgb_serve.metal, kgb_serve.agx, kgb_serve.phase, kgb_serve.passed, kgb_serve.failed_step, kgb_serve.result,
        kgb_serve.wifi, (unsigned long long)(kgb_serve.elapsed_us / 1000));
}

static void
KGBEndLine(const kebab_gpu_boot_record *r)
{
'''),
        (r'''KGBThread(void *, wait_result_t)
{
    kebab_gpu_boot_record *r = &kgb_record;
    KGBRun(r, kgb_steps, KEBAB_GPU_BOOT_STEPS);
    r->elapsed_us = KGBNowUs() - r->thread_start_us;
    __atomic_store_n(&kgb_running, 0, __ATOMIC_RELEASE);
    KGBEndLine(r);
    kebab_usb_log_flush();
    thread_terminate(current_thread());
}
''',
         r'''KGBThread(void *, wait_result_t)
{
    kebab_gpu_boot_record *r = &kgb_record;
    const int chain = KGBRun(r, kgb_steps, KEBAB_GPU_BOOT_STEPS);
    r->elapsed_us = KGBNowUs() - r->thread_start_us;
    KGBServe(chain);                    /* kebab 0069 */
    __atomic_store_n(&kgb_running, 0, __ATOMIC_RELEASE);
    KGBEndLine(r);
    KGBServeLine();
    kebab_usb_log_flush();
    thread_terminate(current_thread());
}
'''),
        (r'''        r->backboardd_found, found, found ? pid : 0, (unsigned long long)(start / 1000), after_ms,
        kebab_gpu_boot_running());
    KGBEndLine(r);
    IOFree(r, sizeof(*r));
}
#endif /* !KGB_HOST */
''',
         r'''        r->backboardd_found, found, found ? pid : 0, (unsigned long long)(start / 1000), after_ms,
        kebab_gpu_boot_running());
    KGBEndLine(r);
    KGBServeLine();                     /* kebab 0069 */
    IOFree(r, sizeof(*r));
}
#endif /* !KGB_HOST */
'''),
    ],
    'iokit/Kernel/arm/KebabNoAccelerator.cpp': [
        (r''' * chain (stage 3 step 0; owner: "Yes, use IOGPU"). No other class of that name exists in the
 * kernel, and no prelinked personality matches IOGPU, AGXAccelerator or IOAcceleratorES.
 *
 * Opens: type 0x4147 is the user client's (KebabGpuUserClient.h); until the core serves user
 * clients (step 4b) it is refused with kIOReturnNotReady. Every other type is refused with
 * kIOReturnUnsupported: type 1 from QuartzCore and RunningBoard (Apple's IOGPU interface), and
 * houji's 0x4147xxxx markers. Every open of either service is counted (KebabGpuAccelOpens.h)
 * under a spin lock, without allocating; AGXAccelerator prints only its first 16 opens and the
''',
         r''' * chain (stage 3 step 0; owner: "Yes, use IOGPU"). No other class of that name exists in the
 * kernel, and no prelinked personality matches IOGPU, AGXAccelerator or IOAcceleratorES.
 *
 * Opens: type 0x4147 is the user client's (KebabGpuUserClient.h). kebab 0069 (step 4b): once
 * GPUSERVE's core serves (KebabNativeA650Serve.h, from the boot chain when the switch is 1 or 2), it
 * is made and attached beneath this service; before that it is refused with kIOReturnNotReady, and
 * with the core's answer (kIOReturnNoResources: no space free) after. Every other type is refused with
 * kIOReturnUnsupported: type 1 from QuartzCore and RunningBoard (Apple's IOGPU interface), and
 * houji's 0x4147xxxx markers. Every open of either service is counted (KebabGpuAccelOpens.h)
 * under a spin lock, without allocating; AGXAccelerator prints only its first 16 opens and the
'''),
        (r'''static struct kga_opens kga_record;
static uint32_t kga_switch, kga_names;
static const char *kga_service = "none";
static SInt32 kga_printed;

static uint64_t
''',
         r'''static struct kga_opens kga_record;
static uint32_t kga_switch, kga_names;
static const char *kga_service = "none";
static uint32_t kga_agx;                /* kebab 0069: AGXAccelerator is published */
static SInt32 kga_printed;

static uint64_t
'''),
        (r'''};
OSDefineMetaClassAndStructors(AGXAccelerator, IOGPU);

IOReturn
AGXAccelerator::newUserClient(task_t, void *, UInt32 type, OSDictionary *, IOUserClient **handler)
{
    if (handler) *handler = NULL;
    if (KGAOpen(type, "AGXAccelerator", true) != KGA_OPEN_CLIENT) {
        return kIOReturnUnsupported;
    }
    KGAClient(ENODEV);                  /* step 4b: the core does not serve user clients yet */
    return kIOReturnNotReady;
}

IOReturn
''',
         r'''};
OSDefineMetaClassAndStructors(AGXAccelerator, IOGPU);

/* kebab 0069: whether AGXAccelerator was published, for GPUSERVE at boot (KebabGpuBoot.h) */
extern "C" uint32_t kebab_gpu_accel_agx(void);
extern "C" uint32_t
kebab_gpu_accel_agx(void)
{
    return __atomic_load_n(&kga_agx, __ATOMIC_ACQUIRE);
}

/* kebab 0069: the serving core's user client (KebabNativeA650Serve.h), attached beneath this service */
extern "C" IOReturn kebab_gpu_user_client_new(IOService *provider, task_t task, void *security, UInt32 type,
    IOUserClient **handler);
extern "C" void kebab_gpu_serve_report(void);

IOReturn
AGXAccelerator::newUserClient(task_t task, void *security, UInt32 type, OSDictionary *, IOUserClient **handler)
{
    if (handler) *handler = NULL;
    if (KGAOpen(type, "AGXAccelerator", true) != KGA_OPEN_CLIENT) {
        return kIOReturnUnsupported;
    }
    const IOReturn result = kebab_gpu_user_client_new(this, task, security, type, handler);
    KGAClient((int32_t)result);
    return result;
}

IOReturn
'''),
        (r'''    if (!KGAPublish(service, provider)) return 0;
    kga_service = "AGXAccelerator";
    kga_names = names ? 1 : 0;
    printf("KEBAB ACCEL: AGXAccelerator (IOGPU, IOAcceleratorES) published; switch=%u names=%u\n", kga_switch,
        kga_names);
    return 1;
''',
         r'''    if (!KGAPublish(service, provider)) return 0;
    kga_service = "AGXAccelerator";
    kga_names = names ? 1 : 0;
    __atomic_store_n(&kga_agx, 1, __ATOMIC_RELEASE);
    printf("KEBAB ACCEL: AGXAccelerator (IOGPU, IOAcceleratorES) published; switch=%u names=%u\n", kga_switch,
        kga_names);
    return 1;
'''),
        (r'''        IOSimpleLockUnlock(kga_lock);
    }
    printf("KEBAB ACCEL: report; switch=%u service=%s names=%u opens=%llu client=%llu created=%llu refused=%llu "
        "last_error=%d markers=%llu others=%llu types=%u,%llu codes=%u,%llu\n", kga_switch, kga_service, kga_names,
        o->opens, o->clients, o->client_created, o->client_refused, o->client_last_error, o->markers, o->others,
        o->kinds, o->kinds_full, o->codes, o->codes_full);
    for (uint32_t i = 0; i < o->kinds; ++i) {
        const struct kga_kind *k = &o->kind[i];
''',
         r'''        IOSimpleLockUnlock(kga_lock);
    }
    printf("KEBAB ACCEL: report; switch=%u service=%s names=%u opens=%llu client=%llu created=%llu refused=%llu "
        "last_error=%#x markers=%llu others=%llu types=%u,%llu codes=%u,%llu\n", kga_switch, kga_service, kga_names,
        o->opens, o->clients, o->client_created, o->client_refused, (unsigned)o->client_last_error, o->markers, o->others,
        o->kinds, o->kinds_full, o->codes, o->codes_full);
    for (uint32_t i = 0; i < o->kinds; ++i) {
        const struct kga_kind *k = &o->kind[i];
'''),
        (r'''            printf("KEBAB ACCEL: markers %s;%s\n", pass ? "last" : "first", line);
        }
    }
    printf("KEBAB ACCEL: end\n");
    IOFree(o, sizeof(*o));
}
''',
         r'''            printf("KEBAB ACCEL: markers %s;%s\n", pass ? "last" : "first", line);
        }
    }
    kebab_gpu_serve_report();           /* kebab 0069 */
    printf("KEBAB ACCEL: end\n");
    IOFree(o, sizeof(*o));
}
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
        if 'kebab 0069' in text or 'KebabNativeA650Serve.h' in text:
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
