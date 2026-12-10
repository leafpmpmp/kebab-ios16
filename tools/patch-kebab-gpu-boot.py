#!/usr/bin/env python3
"""The GPU chain at boot: stage 2 step 6 (kebab 0060).

If the ADT's /chosen/hios-gpu-boot is not 0, bsdinit_task starts the "gpu-boot" kernel thread right
after Wi-Fi's boot hook, before launchd. The thread runs the console's stage 1 chain, GPUPOWER to
GPUIRQ (21 steps), through the console's own functions, in the console's order, each once (ZAPAUTH
still once per boot), printing the console's own end lines. A step passes only with what a healthy
boot shows (result 0; LOWDMA's fixed receipt, result 17; LOWDMANC's 260 pages; LOWDMARW's phase 8;
ZAP*'s worker 0). The first other answer stops the chain.

The chain shares the RPMh vote channel with Wi-Fi's boot votes, and a vote that finds the channel
taken fails rather than waits. So the thread first waits, 30 s at most, until Wi-Fi's "wifi-boot"
thread says its supply votes are over (kebab_wifi_boot_votes, new), and gives up without touching
anything if they never are, or if any chain step already ran. While the thread runs, the console
refuses the GPU and RPMh commands, and captures 17 and 33.

Without the property nothing runs. Console GPUBOOT (119) prints the record and when backboardd was
spawned against the chain's end, both on the mach clock (kebab_backboardd_start(), new in
kebab_bootdiag.c). The record is capture source 54 (KGB1 schema 2, 688 B; the capture protocol's last
source becomes 54).

usage: patch-kebab-gpu-boot.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_boot.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0060: the GPU chain at boot (capture source 54). Stage 2 step 6.
 *
 * If the ADT's /chosen/hios-gpu-boot is not 0, bsdinit_task starts the "gpu-boot" kernel thread just
 * after Wi-Fi's boot hook, before launchd. The thread runs the console's stage 1 chain, GPUPOWER to
 * GPUIRQ, through the same functions the console calls, in the same order, each once (ZAPAUTH still
 * once per boot), and judges each step by what its console end line shows on a healthy boot. It
 * stops at the first step that fails; the GPU is then left as that step left it, as on the console.
 *
 * The chain shares the RPMh vote channel with Wi-Fi's and touch's boot votes, and a vote that finds
 * the channel taken fails instead of waiting. Touch votes before bsdinit_task; Wi-Fi votes on its
 * own "wifi-boot" thread, beside the start. So the thread first waits (30 s at most) until Wi-Fi's
 * thread says its votes are over, and gives up without touching anything if they never are. While
 * the thread runs, the console refuses GPU and RPMh commands, and captures 17 and 33.
 *
 * Without the property, nothing runs and nothing changes. The console's GPUBOOT prints this record and
 * when backboardd started compared with the end of the chain.
 */
#ifndef KEBAB_GPU_BOOT_H
#define KEBAB_GPU_BOOT_H
#include <stdint.h>

#define KEBAB_GPU_BOOT_MAGIC        0x3142474bu     /* "KGB1" */
#define KEBAB_GPU_BOOT_SCHEMA       2u              /* 2: backboardd on the mach clock (1: calendar, run 86) */
#define KEBAB_GPU_BOOT_STEPS        21u             /* GPUPOWER .. GPUIRQ */
#define KEBAB_GPU_BOOT_STEP_SLOTS   24u
#define KEBAB_GPU_BOOT_WIFI_MS      30000u          /* the longest wait for Wi-Fi's votes */

enum {
	KGB_OFF = 0,            /* no property: nothing ran */
	KGB_STARTED = 1,        /* the thread is running */
	KGB_WAITING = 2,        /* for Wi-Fi's votes */
	KGB_RUNNING = 3,        /* the chain */
	KGB_DONE = 4,           /* every step as on a healthy boot */
	KGB_STOPPED = 5,        /* stopped before or at a step: see reason */
};
enum {
	KGBR_NONE = 0,
	KGBR_THREAD = 1,        /* the thread could not start */
	KGBR_WIFI = 2,          /* Wi-Fi's votes never ended: nothing touched */
	KGBR_CONSOLE = 3,       /* a chain step had already run (the console): nothing touched */
	KGBR_STEP = 4,          /* a step's result was not a healthy boot's */
	KGBR_MEMORY = 5,
};
enum { KGBS_NOT_RUN = 0, KGBS_RUNNING = 1, KGBS_PASSED = 2, KGBS_FAILED = 3 };
enum { KGB_WIFI_NONE = 0, KGB_WIFI_VOTING = 1, KGB_WIFI_VOTED = 2 };     /* kebab_wifi_boot_votes */

struct kebab_gpu_boot_step {
	uint32_t index, state;
	int32_t result;                 /* what the step's console end line shows as result (or worker) */
	uint32_t elapsed_us;
	uint64_t start_us;              /* from the thread's start */
};

struct kebab_gpu_boot_record {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, failed_step, steps_passed;
	uint32_t property, wifi_at_start, wifi_at_end, wifi_waited_ms;
	uint32_t backboardd_found, backboardd_pid, console_refused, started_state;     /* started: which hold state was set */
	uint64_t thread_start_us;       /* since boot (mach absolute time) */
	uint64_t chain_start_us, chain_end_us, elapsed_us;     /* since boot */
	uint64_t ready_wall_us;         /* calendar time when the chain ended (set later in boot: not comparable) */
	uint64_t backboardd_start_us;   /* since boot: backboardd's spawn, if it had been spawned by the end */
	struct kebab_gpu_boot_step step[KEBAB_GPU_BOOT_STEP_SLOTS];
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_boot_step) == 24, "CAP54 step");
static_assert(sizeof(struct kebab_gpu_boot_record) == 688, "CAP54 schema2 bytes");
extern "C" {
#else
_Static_assert(sizeof(struct kebab_gpu_boot_record) == 688, "CAP54 schema2 bytes");
#endif
void kebab_gpu_boot(void);                              /* bsdinit_task */
uint32_t kebab_gpu_boot_running(void);
uint32_t kebab_gpu_boot_refuse(void);                   /* the console's check: running, and counted if so */
void kebab_gpu_boot_report(void);                       /* console GPUBOOT */
int kebab_gpu_boot_snapshot(struct kebab_gpu_boot_record *out);
extern uint32_t kebab_wifi_boot_votes;                  /* kebab_wifi_net.c */
int kebab_backboardd_start(int *pid, uint64_t *start_us);       /* kebab_bootdiag.c: us since boot */
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_BOOT_H */
''',
    'iokit/Kernel/arm/KebabGpuBoot.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_BOOT_NATIVE_H
#define KEBAB_GPU_BOOT_NATIVE_H
/*
 * kebab 0060: the GPU chain at boot (osfmk/kern/kebab_gpu_boot.h). Stage 2 step 6.
 *
 * Included last in KebabFramebuffer.cpp: the console's hold wrappers keep each step's once-only state
 * and result in statics of that file, and the thread reads them where the console's end line prints
 * them. Every step is the console's own call, in the console's order, printing the console's own end
 * line; GPUBUS, LOWDMA*, GPURENDER and GPUIRQ, whose console wrappers keep no result, call what those
 * wrappers call and print the same line. A step passes only with what a healthy boot shows (runs
 * 75-84): result 0 everywhere, LOWDMA's fixed receipt (result 17, flags 0x419), LOWDMANC's 260 pages
 * and LOWDMARW's phase 8, ZAP*'s worker 0. The first other answer stops the chain there.
 */
#include <kern/kebab_gpu_boot.h>
#include <kern/kebab_low_dma.h>

/* What a healthy boot's console end lines show (runs 75-84) */
static inline int
KGBLowDmaHealthy(int worker, int snapshot, const kebab_low_dma_observation &o)
{
    return !worker && !snapshot && KEBAB_LOW_DMA_FIXED_RECEIPT(o);
}
static inline int
KGBLowDmaNcHealthy(int worker, int snapshot, const kebab_low_dma_nc_observation &o)
{
    return !worker && !snapshot && o.state == 2 && !o.result && o.flags == 0xf && o.checked_pages == 260;
}
static inline int
KGBLowDmaRwHealthy(int worker, int snapshot, const kebab_low_dma_ram_observation &o)
{
    return !worker && !snapshot && o.state == 2 && !o.result && o.phase == 8 && o.flags == 0x7f && !o.guard;
}

typedef int (*KGBRunFn)(uint32_t *ok);
struct KGBStep {
    const char *name;
    KGBRunFn run;
};

static uint64_t KGBNowUs(void);
static uint64_t KGBWallUs(void);
static void KGBSleepMs(uint32_t ms);
static uint32_t KGBWifiVotes(void);
static int KGBAnyStepStarted(void);
static void KGBBackboardd(kebab_gpu_boot_record *r);

static void
KGBRecordInit(kebab_gpu_boot_record *r, uint32_t property)
{
    memset(r, 0, sizeof(*r));
    r->magic = KEBAB_GPU_BOOT_MAGIC;
    r->schema = KEBAB_GPU_BOOT_SCHEMA;
    r->bytes = sizeof(*r);
    r->property = property;
}

static int
KGBStop(kebab_gpu_boot_record *r, uint32_t reason, int error)
{
    r->reason = reason;
    r->result = (uint32_t)error;
    r->phase = KGB_STOPPED;
    return error;
}

/* Wi-Fi's votes first, then nothing of the chain may have run, then the steps in order */
static int
KGBRun(kebab_gpu_boot_record *r, const KGBStep *steps, uint32_t count)
{
    const uint64_t t0 = r->thread_start_us;
    r->phase = KGB_WAITING;
    r->wifi_at_start = KGBWifiVotes();
    uint32_t waited = 0;
    while (KGBWifiVotes() == KGB_WIFI_VOTING && waited < KEBAB_GPU_BOOT_WIFI_MS) {
        KGBSleepMs(10);
        waited += 10;
    }
    r->wifi_waited_ms = waited;
    r->wifi_at_end = KGBWifiVotes();
    if (r->wifi_at_end == KGB_WIFI_VOTING) {
        return KGBStop(r, KGBR_WIFI, ETIMEDOUT);
    }
    const int started = KGBAnyStepStarted();
    if (started) {
        r->started_state = (uint32_t)started;
        return KGBStop(r, KGBR_CONSOLE, EBUSY);
    }
    r->phase = KGB_RUNNING;
    r->chain_start_us = KGBNowUs();
    for (uint32_t i = 0; i < count && i < KEBAB_GPU_BOOT_STEP_SLOTS; ++i) {
        kebab_gpu_boot_step *s = &r->step[i];
        s->index = i + 1;
        s->state = KGBS_RUNNING;
        const uint64_t start = KGBNowUs();
        s->start_us = start - t0;
        uint32_t ok = 0;
        s->result = steps[i].run(&ok);
        const uint64_t end = KGBNowUs();
        s->elapsed_us = (uint32_t)(end - start);
        printf("KEBAB GPUBOOT: step %u %s; result=%d ok=%u us=%u\n", i + 1, steps[i].name, s->result, ok,
            s->elapsed_us);
        if (!ok) {
            s->state = KGBS_FAILED;
            r->failed_step = i + 1;
            r->chain_end_us = end;
            return KGBStop(r, KGBR_STEP, s->result ? s->result : EIO);
        }
        s->state = KGBS_PASSED;
        ++r->steps_passed;
    }
    r->chain_end_us = KGBNowUs();
    r->ready_wall_us = KGBWallUs();
    r->phase = KGB_DONE;
    r->result = 0;
    KGBBackboardd(r);
    return 0;
}

#ifndef KGB_HOST
/* ---- the kernel's side ------------------------------------------------------------------------- */
#include <kern/thread.h>
#include <kern/clock.h>

static kebab_gpu_boot_record kgb_record;
static uint32_t kgb_running;

static uint64_t
KGBNowUs(void)
{
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    return ns / 1000;
}

static uint64_t
KGBWallUs(void)
{
    clock_sec_t secs = 0;
    clock_usec_t usecs = 0;
    clock_get_calendar_microtime(&secs, &usecs);
    return (uint64_t)secs * 1000000ull + usecs;
}

static void
KGBSleepMs(uint32_t ms)
{
    IOSleep(ms);
}

static uint32_t
KGBWifiVotes(void)
{
    return __atomic_load_n(&kebab_wifi_boot_votes, __ATOMIC_ACQUIRE);
}

static void
KGBBackboardd(kebab_gpu_boot_record *r)
{
    int pid = 0;
    uint64_t start = 0;
    r->backboardd_found = kebab_backboardd_start(&pid, &start) == 0;
    r->backboardd_pid = r->backboardd_found ? (uint32_t)pid : 0;
    r->backboardd_start_us = r->backboardd_found ? start : 0;
}

/* The hold wrappers' once-only states: the first not 0 (1-based) means a step ran before the thread */
static int
KGBAnyStepStarted(void)
{
    const uint32_t states[] = {
        __atomic_load_n(&kebab_gpu_power_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_cc_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_root_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_native_gpu_bus_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_smmu_observe_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_stage_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_first_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_cold_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_irq_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_fw_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_hfi_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gmu_init_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_vm_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_oob_hold_state, __ATOMIC_ACQUIRE),
        __atomic_load_n(&kebab_gpu_cp_hold_state, __ATOMIC_ACQUIRE),
    };
    for (uint32_t i = 0; i < sizeof(states) / sizeof(states[0]); ++i) {
        if (states[i]) {
            return (int)i + 1;
        }
    }
    /* Not LOWDMA's snapshot: before LOWDMA it already shows the boot's fixed receipt as done (run 85).
     * LOWDMA*, ZAP* and PASQUERY keep their own once-only latches, and ZAP* need GMUINIT's. */
    return 0;
}

/* A hold wrapper's step: its state done and its result 0 */
#define KGB_HOLD_STEP(fn, call, state, result)                                          \
    static int fn(uint32_t *ok)                                                         \
    {                                                                                   \
        call();                                                                         \
        const int r = __atomic_load_n(&state, __ATOMIC_ACQUIRE) == 2 ? result : EIO;   \
        *ok = __atomic_load_n(&state, __ATOMIC_ACQUIRE) == 2 && !result;                \
        return r;                                                                       \
    }
KGB_HOLD_STEP(KGBPower, kebab_gpu_power_prepare, kebab_gpu_power_hold_state, kebab_gpu_power_hold_result)
KGB_HOLD_STEP(KGBCc, kebab_gpu_cc_prepare, kebab_gpu_cc_hold_state, kebab_gpu_cc_hold_result)
KGB_HOLD_STEP(KGBRoot, kebab_gmu_root_prepare, kebab_gmu_root_hold_state, kebab_gmu_root_hold_result)
KGB_HOLD_STEP(KGBSmmu, kebab_gpu_smmu_observe, kebab_gpu_smmu_observe_state, kebab_gpu_smmu_observe_result)
KGB_HOLD_STEP(KGBStage, kebab_gmu_stage, kebab_gmu_stage_state, kebab_gmu_stage_result)
KGB_HOLD_STEP(KGBMap, kebab_gpu_first_prepare, kebab_gpu_first_hold_state, kebab_gpu_first_hold_result)
KGB_HOLD_STEP(KGBCold, kebab_gmu_cold_prepare, kebab_gmu_cold_hold_state, kebab_gmu_cold_hold_result)
KGB_HOLD_STEP(KGBGmuIrq, kebab_gmu_irq_prepare, kebab_gmu_irq_hold_state, kebab_gmu_irq_hold_result)
KGB_HOLD_STEP(KGBFw, kebab_gmu_firmware_prepare, kebab_gmu_fw_hold_state, kebab_gmu_fw_hold_result)
KGB_HOLD_STEP(KGBHfi, kebab_gmu_hfi_prepare, kebab_gmu_hfi_hold_state, kebab_gmu_hfi_hold_result)
KGB_HOLD_STEP(KGBInit, kebab_gmu_initialize_prepare, kebab_gmu_init_hold_state, kebab_gmu_init_hold_result)
#undef KGB_HOLD_STEP

/* GPUBUS: as kebab_gpu_bus_prepare() */
static int
KGBBus(uint32_t *ok)
{
    const uint32_t before = __atomic_load_n(&kebab_native_gpu_bus_state, __ATOMIC_ACQUIRE);
    const int result = kebab_native_gpu_bus_prepare(NULL, kebab_gpu_bus_worker_check);
    const uint32_t state = __atomic_load_n(&kebab_native_gpu_bus_state, __ATOMIC_ACQUIRE);
    printf("KEBAB GPUBUS: end; result=%d; state=%u; cached=%u; RO bus only\n", result, state, before != 0);
    *ok = !result && state == 2 && !before;
    return result;
}

/* LOWDMA, LOWDMANC and LOWDMARW: as the console's three wrappers */
static int
KGBLowDma(uint32_t *ok)
{
    const int worker = kebab_low_dma_prepare();
    struct kebab_low_dma_observation o = {};
    const int snapshot = kebab_low_dma_snapshot(&o, sizeof(o));
    printf("KEBAB LOWDMA: end; worker=%d snapshot=%d state=%u result=%u flags=0x%x\n", worker, snapshot, o.state,
        o.result, o.flags);
    *ok = KGBLowDmaHealthy(worker, snapshot, o);
    return worker ? worker : snapshot ? snapshot : (int)o.result;
}

static int
KGBLowDmaNc(uint32_t *ok)
{
    const int worker = kebab_low_dma_nc_prepare();
    struct kebab_low_dma_nc_observation o = {};
    const int snapshot = kebab_low_dma_nc_snapshot(&o, sizeof(o));
    printf("KEBAB LOWDMANC: end; worker=%d snapshot=%d state=%u result=%u flags=0x%x pages=%u\n", worker, snapshot,
        o.state, o.result, o.flags, o.checked_pages);
    *ok = KGBLowDmaNcHealthy(worker, snapshot, o);
    return worker ? worker : snapshot ? snapshot : (int)o.result;
}

static int
KGBLowDmaRw(uint32_t *ok)
{
    const int worker = kebab_low_dma_ram_prepare();
    struct kebab_low_dma_ram_observation o = {};
    const int snapshot = kebab_low_dma_ram_snapshot(&o, sizeof(o));
    printf("KEBAB LOWDMARW: end; worker=%d snapshot=%d state=%u result=%u phase=%u flags=0x%x guard=%u\n", worker,
        snapshot, o.state, o.result, o.phase, o.flags, o.guard);
    *ok = KGBLowDmaRwHealthy(worker, snapshot, o);
    return worker ? worker : snapshot ? snapshot : (int)o.result;
}

/* ZAPSTAGE, PASQUERY, ZAPAUTH (once: this is the boot's only one), ZAPEXIT: as the console */
static int
KGBZapStage(uint32_t *ok)
{
    const int result = kebab_zap_stage_prepare();
    printf("KEBAB ZAPSTAGE: end; worker=%d; CPU-only exact staging, no PAS call\n", result);
    *ok = !result;
    return result;
}

static int
KGBPasQuery(uint32_t *ok)
{
    const int result = kebab_gpu_pas_query();
    printf("KEBAB PASQUERY: end; result=%d; INFO-only, no PIL call\n", result);
    *ok = !result;
    return result;
}

static int
KGBZapAuth(uint32_t *ok)
{
    const int result = kebab_zap_auth_prepare();
    printf("KEBAB ZAPAUTH: end; worker=%d; once-only lifecycle, no secure-exit or render\n", result);
    *ok = !result;
    return result;
}

static int
KGBZapExit(uint32_t *ok)
{
    const int result = kebab_secure_exit_prepare();
    printf("KEBAB ZAPEXIT: end; worker=%d; separate hardware completion receipt\n", result);
    *ok = !result;
    return result;
}

/* GPURENDER and GPUIRQ: as their console wrappers */
static int
KGBRender(uint32_t *ok)
{
    const int result = kebab_a650_gpu_render_prepare();
    printf("KEBAB GPURENDER: end; result=%d\n", result);
    *ok = !result;
    return result;
}

static int
KGBIrq(uint32_t *ok)
{
    const int result = kebab_a650_gpu_irq_prepare();
    auto *r = (kebab_gpu_irq_observation *)IOMalloc(sizeof(kebab_gpu_irq_observation));
    uint32_t phase = 0;
    if (r && !kebab_a650_gpu_irq_snapshot(r)) {
        phase = r->phase;
        printf("KEBAB GPUIRQ: end; result=%d; phase=%u reason=%#x rounds=%u latency_ns=%llu,%llu "
            "wake_ns=%llu,%llu stray=%u restored=%u gic=edge%u,en%u,pend%u,act%u probe=%u\n", result,
            r->phase, r->reason, r->rounds, r->round[0].latency_ns, r->round[1].latency_ns,
            r->round[0].wake_ns, r->round[1].wake_ns, r->stray, r->mask_restored && r->spi_disabled,
            r->before.edge, r->before.enabled, r->before.pending, r->before.active, r->probe.enabled);
    } else {
        printf("KEBAB GPUIRQ: end; result=%d;\n", result);
    }
    if (r) {
        IOFree(r, sizeof(*r));
    }
    *ok = !result && phase == KGQ_DONE;
    return result;
}

static const KGBStep kgb_steps[KEBAB_GPU_BOOT_STEPS] = {
    {"GPUPOWER", KGBPower}, {"GPUCCPWR", KGBCc}, {"GMUROOT", KGBRoot}, {"GPUBUS", KGBBus},
    {"GPUSMMU", KGBSmmu}, {"GMUSTAGE", KGBStage}, {"GMUMAP", KGBMap}, {"GMUCOLD", KGBCold},
    {"GMUIRQ", KGBGmuIrq}, {"GMUFW", KGBFw}, {"GMUHFI", KGBHfi}, {"GMUINIT", KGBInit},
    {"LOWDMA", KGBLowDma}, {"LOWDMANC", KGBLowDmaNc}, {"LOWDMARW", KGBLowDmaRw}, {"ZAPSTAGE", KGBZapStage},
    {"PASQUERY", KGBPasQuery}, {"ZAPAUTH", KGBZapAuth}, {"ZAPEXIT", KGBZapExit}, {"GPURENDER", KGBRender},
    {"GPUIRQ", KGBIrq},
};

static void
KGBEndLine(const kebab_gpu_boot_record *r)
{
    printf("KEBAB GPUBOOT: end; result=%d; phase=%u reason=%u failed_step=%u passed=%u wifi=%u,%u waited_ms=%u "
        "start_ms=%llu chain_ms=%llu backboardd=%u\n", (int)r->result, r->phase, r->reason, r->failed_step,
        r->steps_passed, r->wifi_at_start, r->wifi_at_end, r->wifi_waited_ms,
        (unsigned long long)(r->chain_start_us / 1000),
        (unsigned long long)(r->chain_end_us > r->chain_start_us ? (r->chain_end_us - r->chain_start_us) / 1000 : 0),
        r->backboardd_found);
}

extern "C" void kebab_usb_log_flush(void);

static void
KGBThread(void *, wait_result_t)
{
    kebab_gpu_boot_record *r = &kgb_record;
    KGBRun(r, kgb_steps, KEBAB_GPU_BOOT_STEPS);
    r->elapsed_us = KGBNowUs() - r->thread_start_us;
    __atomic_store_n(&kgb_running, 0, __ATOMIC_RELEASE);
    KGBEndLine(r);
    kebab_usb_log_flush();
    thread_terminate(current_thread());
}

static uint32_t
KGBChosen(const char *property)
{
    DTEntry entry;
    const void *data = NULL;
    unsigned int size = 0;
    uint32_t value = 0;
    if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
        SecureDTGetProperty(entry, property, &data, &size) == kSuccess && data && size >= sizeof(value)) {
        memcpy(&value, data, sizeof(value));
    }
    return value;
}

/* bsdinit_task, after Wi-Fi's hook: start the thread and return */
extern "C" void
kebab_gpu_boot(void)
{
    kebab_gpu_boot_record *r = &kgb_record;
    KGBRecordInit(r, KGBChosen("hios-gpu-boot"));
    if (!r->property) {
        return;
    }
    __atomic_store_n(&kgb_running, 1, __ATOMIC_RELEASE);
    r->phase = KGB_STARTED;
    r->thread_start_us = KGBNowUs();
    printf("KEBAB GPUBOOT: start; property=%u wifi=%u; the chain runs on gpu-boot beside the start, "
        "the console's GPU and RPMh commands refused until it ends\n", r->property, KGBWifiVotes());
    thread_t thread;
    if (kernel_thread_start(KGBThread, NULL, &thread) != KERN_SUCCESS) {
        KGBStop(r, KGBR_THREAD, ENOMEM);
        __atomic_store_n(&kgb_running, 0, __ATOMIC_RELEASE);
        KGBEndLine(r);
        return;
    }
    thread_set_thread_name(thread, "gpu-boot");
    thread_deallocate(thread);
}

extern "C" uint32_t
kebab_gpu_boot_running(void)
{
    return __atomic_load_n(&kgb_running, __ATOMIC_ACQUIRE);
}

extern "C" uint32_t
kebab_gpu_boot_refuse(void)
{
    if (!__atomic_load_n(&kgb_running, __ATOMIC_ACQUIRE)) {
        return 0;
    }
    __atomic_add_fetch(&kgb_record.console_refused, 1, __ATOMIC_RELAXED);
    return 1;
}

extern "C" int
kebab_gpu_boot_snapshot(kebab_gpu_boot_record *out)
{
    if (!out) {
        return EINVAL;
    }
    memcpy(out, &kgb_record, sizeof(*out));
    if (out->magic != KEBAB_GPU_BOOT_MAGIC) {
        KGBRecordInit(out, 0);          /* bsdinit has not reached the hook */
    }
    return 0;
}

/* Console GPUBOOT: the record's lines, then backboardd's start against the chain's end, read now */
extern "C" void
kebab_gpu_boot_report(void)
{
    auto *r = (kebab_gpu_boot_record *)IOMalloc(sizeof(kebab_gpu_boot_record));
    if (!r) {
        printf("KEBAB GPUBOOT: report; no memory\n");
        return;
    }
    kebab_gpu_boot_snapshot(r);
    for (uint32_t i = 0; i < KEBAB_GPU_BOOT_STEPS; ++i) {
        const kebab_gpu_boot_step *s = &r->step[i];
        if (s->state != KGBS_NOT_RUN) {
            printf("KEBAB GPUBOOT: step %u %s; state=%u result=%d start_ms=%llu us=%u\n", s->index, kgb_steps[i].name,
                s->state, s->result, (unsigned long long)(s->start_us / 1000), s->elapsed_us);
        }
    }
    int pid = 0;
    uint64_t start = 0;
    const uint32_t found = kebab_backboardd_start(&pid, &start) == 0 ? 1u : 0u;
    long long after_ms = 0;
    if (found && r->chain_end_us) {
        after_ms = ((long long)start - (long long)r->chain_end_us) / 1000;
    }
    printf("KEBAB GPUBOOT: backboardd; at_end=%u now=%u pid=%d spawned_ms=%llu after_chain_end_ms=%lld running=%u\n",
        r->backboardd_found, found, found ? pid : 0, (unsigned long long)(start / 1000), after_ms,
        kebab_gpu_boot_running());
    KGBEndLine(r);
    IOFree(r, sizeof(*r));
}
#endif /* !KGB_HOST */
#endif /* KEBAB_GPU_BOOT_NATIVE_H */
''',
}

EDITS = {
    'bsd/kern/bsd_init.c': [
        ('''		extern void kebab_wifi_boot(void);
		kebab_wifi_boot();
	}
''', '''		extern void kebab_wifi_boot(void);
		kebab_wifi_boot();
	}
	{
		extern void kebab_gpu_boot(void);       /* kebab 0060: the GPU chain, if /chosen/hios-gpu-boot asks */
		kebab_gpu_boot();
	}
'''),
    ],
    'bsd/dev/kebab_wifi_net.c': [
        ('''static void
boot_runs(__unused void *parameter, __unused wait_result_t result)
{
	kebab_wifi_pcie_up();
''', '''/*
 * kebab 0060: whether Wi-Fi's boot votes are over, for the GPU chain at boot (KebabGpuBoot.h), which
 * shares the RPMh channel with them: 0 no Wi-Fi at boot, 1 wifi-boot may still vote, 2 its votes are
 * over (kebab_wifi_pcie_up() has returned; nothing after it votes).
 */
extern uint32_t kebab_wifi_boot_votes;
uint32_t kebab_wifi_boot_votes;

static void
boot_runs(__unused void *parameter, __unused wait_result_t result)
{
	kebab_wifi_pcie_up();
	__atomic_store_n(&kebab_wifi_boot_votes, 2, __ATOMIC_RELEASE);     /* kebab 0060 */
'''),
        ('''	bzero(address, sizeof(address));
	if (kernel_thread_start(boot_runs, NULL, &thread) != KERN_SUCCESS) {
		say("no thread: the radio is not brought up\\n");
		return;
	}
''', '''	bzero(address, sizeof(address));
	__atomic_store_n(&kebab_wifi_boot_votes, 1, __ATOMIC_RELEASE);     /* kebab 0060 */
	if (kernel_thread_start(boot_runs, NULL, &thread) != KERN_SUCCESS) {
		__atomic_store_n(&kebab_wifi_boot_votes, 0, __ATOMIC_RELEASE);
		say("no thread: the radio is not brought up\\n");
		return;
	}
'''),
    ],
    'bsd/kern/kebab_bootdiag.c': [
        ('''    printf("KEBAB BBOARD: observer end; no suspension or modification; user frames are best-effort reads\\n");
}
''', '''    printf("KEBAB BBOARD: observer end; no suspension or modification; user frames are best-effort reads\\n");
}

/* kebab 0060: backboardd's pid and when it was spawned (us since boot, the mach clock: the calendar is
 * set later in boot than the GPU chain ends, run 86), for the GPU chain at boot; read-only, the same
 * parent-1 exact-name filter as above */
#include <sys/resourcevar.h>
#include <kern/clock.h>
struct kebab_backboardd_start_snapshot {
    uint32_t scanned;
    int found, pid;
    uint64_t start_abs;
};
static int
kebab_backboardd_start_select(proc_t process, void *argument)
{
    struct kebab_backboardd_start_snapshot *s = argument;
    char name[sizeof(proc_name_t)] = {};
    ++s->scanned;
    proc_lock(process);
    strlcpy(name, proc_best_name(process), sizeof(name));
    proc_unlock(process);
    if (!strcmp(name, "backboardd") && proc_ppid(process) == 1) {
        s->found = 1;
        s->pid = proc_pid(process);
        s->start_abs = process->p_stats ? process->p_stats->ps_start : 0;
        return PROC_RETURNED_DONE;
    }
    return s->scanned >= 512 ? PROC_RETURNED_DONE : PROC_RETURNED;
}
int kebab_backboardd_start(int *pid, uint64_t *start_us);
int
kebab_backboardd_start(int *pid, uint64_t *start_us)
{
    if (!pid || !start_us || ml_at_interrupt_context() || get_preemption_level() != 0 ||
        !ml_get_interrupts_enabled()) {
        return EINVAL;
    }
    struct kebab_backboardd_start_snapshot s = {};
    proc_iterate(PROC_ALLPROCLIST | PROC_NOWAITTRANS, kebab_backboardd_start_select, &s, NULL, NULL);
    if (!s.found || !s.start_abs) {
        return ENOENT;
    }
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(s.start_abs, &ns);
    *pid = s.pid;
    *start_us = ns / 1000;
    return 0;
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_CLIENT 118u        /* kebab 0059 */\n'
         'extern void kebab_a650_gpu_client_hold_prepare(void);\n',
         '#define UD_GPU_CLIENT 118u        /* kebab 0059 */\n'
         'extern void kebab_a650_gpu_client_hold_prepare(void);\n'
         '#define UD_GPU_BOOT 119u          /* kebab 0060 */\n'
         '#include <kern/kebab_gpu_boot.h>\n'),
        ('    if(received==10 && !memcmp(buf,"GPUCLIENT\\n",10))return UD_GPU_CLIENT;    /* kebab 0059 */\n',
         '    if(received==10 && !memcmp(buf,"GPUCLIENT\\n",10))return UD_GPU_CLIENT;    /* kebab 0059 */\n'
         '    if(received==8 && !memcmp(buf,"GPUBOOT\\n",8))return UD_GPU_BOOT;          /* kebab 0060 */\n'),
        ('\t} else if (command == UD_GPU_CLIENT) {       /* kebab 0059 */\n'
         '\t\tkebab_a650_gpu_client_hold_prepare();\n',
         '\t} else if (command == UD_GPU_CLIENT) {       /* kebab 0059 */\n'
         '\t\tkebab_a650_gpu_client_hold_prepare();\n'
         '\t} else if (command == UD_GPU_BOOT) {         /* kebab 0060: read-only */\n'
         '\t\tkebab_gpu_boot_report();\n'),
        ('''/*
 * Console command dispatcher.
''', '''/*
 * kebab 0060: the commands that take the GPU's owners or send an RPMh vote. While the GPU chain runs at
 * boot (KebabGpuBoot.h) they are refused: a second taker of the RPMh channel fails instead of waiting,
 * and the step it hits keeps that failure for the boot.
 */
static boolean_t
ud_gpu_boot_refused(uint32_t command)
{
	switch (command) {
	case UD_GPU_POWER_PREPARE: case UD_GPU_CC_PREPARE: case UD_GMU_ROOT_PREPARE: case UD_GPU_BUS_PREPARE:
	case UD_GPU_SMMU_OBSERVE: case UD_GMU_STAGE: case UD_GPU_FIRST_ATTACH: case UD_GMU_COLD: case UD_GMU_IRQ:
	case UD_GMU_FW: case UD_GMU_HFI: case UD_GMU_INIT: case UD_GPU_VM: case UD_GPU_OOB: case UD_GPU_CP:
	case UD_GPU_RENDER: case UD_GPU_IRQ: case UD_GPU_MAP: case UD_GPU_FENCE: case UD_GPU_FAST: case UD_GPU_SPACE:
	case UD_GPU_FAULT: case UD_GPU_HANG: case UD_GPU_CLIENT: case UD_ZAP_EXIT: case UD_ZAP_AUTH: case UD_ZAP_STAGE:
	case UD_PAS13_RESOURCES: case UD_PAS13_SUPPORTED: case UD_LOW_DMA: case UD_LOW_DMA_NC: case UD_LOW_DMA_RAM:
	case UD_GPU_PAS_QUERY: case UD_DMA_POOL_PREPARE: case UD_WIFI_PCIE_SMPF2: case UD_WIFI_PCIE_UP:
	case UD_MC0_MAX: case UD_MC0_BASE: case UD_REBOOT_VRMON_LDOA13: case UD_REBOOT_VRMON_LDOC1:
	case UD_REBOOT_VRMON_OTHER:
		return kebab_gpu_boot_refuse() != 0;
	default:
		return FALSE;
	}
}

/*
 * Console command dispatcher.
'''),
        ('''	if (command == UD_REBOOT_FASTBOOT || command == UD_REBOOT_FASTBOOT2 ||
	    command == UD_REBOOT_PLAIN) {
		const char *why''', '''	if (ud_gpu_boot_refused(command)) {     /* kebab 0060 */
		printf("KEBAB GPUBOOT: console command %u refused: the boot chain is running\\n", command);
		return;
	}
	if (command == UD_REBOOT_FASTBOOT || command == UD_REBOOT_FASTBOOT2 ||
	    command == UD_REBOOT_PLAIN) {
		const char *why'''),
    ],
    'bsd/dev/kebab_capture_core.h': [
        ('        if(cmd.c || cmd.a<1 || cmd.a>53)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE; kebab 0058: 52 is GPUFAULT/GPUHANG; kebab 0059: 53 is GPUCLIENT */\n',
         '        if(cmd.c || cmd.a<1 || cmd.a>54)err=22;    /* kebab 0053: 47 is GPUIRQ; kebab 0054: 48 is GPUMAP; kebab 0055: 49 is GPUFENCE; kebab 0056: 50 is GPUFAST; kebab 0057: 51 is GPUSPACE; kebab 0058: 52 is GPUFAULT/GPUHANG; kebab 0059: 53 is GPUCLIENT; kebab 0060: 54 is GPUBOOT */\n'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_client.h \\\n', '\tkebab_gpu_client.h \\\n\tkebab_gpu_boot.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('#include <kern/kebab_gpu_client.h>\n', '#include <kern/kebab_gpu_client.h>\n#include <kern/kebab_gpu_boot.h>        /* kebab 0060 */\n'),
        ('''kebab_capture_open(uint32_t source,uint32_t argument,struct kc_image *image)
{
''', '''kebab_capture_open(uint32_t source,uint32_t argument,struct kc_image *image)
{
    if((source==17 || source==33) && kebab_gpu_boot_refuse())return 16;    /* kebab 0060: they take the RPMh channel */
'''),
        ('''    if(source==53) {        /* kebab 0059: GPUCLIENT */
''', '''    if(source==54) {        /* kebab 0060: the GPU chain at boot */
        if(argument)return 22;
        auto *data=(kebab_gpu_boot_record *)IOMalloc(sizeof(kebab_gpu_boot_record));
        if(!data)return 12;
        int error=kebab_gpu_boot_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=54;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==53) {        /* kebab 0059: GPUCLIENT */
'''),
        (''' kebab_a650_gpu_cp_hold_prepare();
 return __atomic_load_n(&kebab_gpu_cp_hold_state,__ATOMIC_ACQUIRE)==2?kebab_gpu_cp_hold_result:95;
}
''', ''' kebab_a650_gpu_cp_hold_prepare();
 return __atomic_load_n(&kebab_gpu_cp_hold_state,__ATOMIC_ACQUIRE)==2?kebab_gpu_cp_hold_result:95;
}
#include "KebabGpuBoot.h"        /* kebab 0060: last, it reads the hold wrappers' statics */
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
        if 'kebab 0060' in text or 'kebab_gpu_boot.h' in text:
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
