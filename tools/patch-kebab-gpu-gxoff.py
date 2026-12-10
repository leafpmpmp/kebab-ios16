#!/usr/bin/env python3
"""GX off on a hung GPU: stage 2 step 7, second attempt, first half (kebab 0062).

Console GPUGXOFF (121), once per boot, after GPUFAST, before GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG
and GPUCLIENT. On GPUFENCE's engine with GPUFAST's cheap gate it runs 0061's round 1: 8 fences, then a
call stuck in CP_WAIT_REG_MEM, found by the 500 ms watchdog; the driver thread stopped, the interrupt
closed. Then the power-off Linux runs for a hung A650 (a6xx_recover(), a6xx_gmu_force_off(), the GX
GDSC's disable):
  1. CP_SQE_CNTL 3;
  2. GMU_PWR_COL_KEEPALIVE 0 if set; the GMU interrupt masked by its owner (SPI 336/337 off, its bits
     masked at the GMU);
  3. the RSCC's four TCS awaited idle (waited, never refused);
  4. AHB_FENCE_STATUS_CLR 7, AO_AHB_FENCE_CTRL 0;
  5. CM3_SYSRESET 1;
  6. RBBM_GBIF_HALT 1, GBIF_HALT 1 then 2, each acknowledged, then GBIF_HALT 0;
  7. RBBM_SW_RESET_CMD 1 for 100 us;
  8. GX_GDSCR SW_COLLAPSE, CFG_GDSCR POWER_DOWN_COMPLETE, GX_DOMAIN_MISC clamp.
CX stays on. A missing acknowledge or a GDSC that does not collapse stops it (Linux carries on). Every
GX access is gated on GX_GDSCR and SPTPRAC_PWR_CLK_STATUS, every store is allow-listed. Nothing powers
GX up again in this boot: a run that touched the GPU ends quarantined.

While the boot chain runs, GPUGXOFF is refused like the other GPU commands. The record is capture
source 56 (KGF1, KGR1 with round 1, KGX1; 5,376 B); the capture protocol's last source becomes 56.

usage: patch-kebab-gpu-gxoff.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_gxoff.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0062: GPUGXOFF's record (capture source 56). Stage 2 step 7, second attempt, first half: the
 * GX power-off Linux uses for a hung A650, on a CP hung as in 0061's round 1. a6xx_recover() halts the
 * SQE and sets gmu->hung, so a6xx_gmu_stop() takes a6xx_gmu_force_off() (keepalive off, interrupts
 * masked, RSCC TCS idle, AHB fence open, CM3 held in reset, GBIF halted, the GPU's core reset asserted)
 * and then turns the GX headswitch off through the GX GDSC (SW_COLLAPSE, POWER_DOWN_COMPLETE, clamp).
 * CX stays on (Linux collapses it next; here it carries the GMU and its owners). Nothing powers GX up
 * again in this boot: a run that touched the GPU always ends quarantined.
 *
 * The record: the engine's record of the hang round (KGF1), 0061's record holding that round (KGR1,
 * round 1 only), then this one (KGX1): what each step wrote and read back, how long each wait took,
 * the CX side (GPU CC, the GMU's CSRs and AO block, the RSCC) five times and the GX side five times.
 */
#ifndef KEBAB_GPU_GXOFF_H
#define KEBAB_GPU_GXOFF_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>
#include <kern/kebab_gpu_fence.h>
#include <kern/kebab_gpu_fault.h>
#include <kern/kebab_gpu_recover.h>

#define KEBAB_GPU_GXOFF_MAGIC     0x3158474bu   /* "KGX1" */
#define KEBAB_GPU_GXOFF_SCHEMA    1u
#define KEBAB_GPU_GXOFF_TCS_US    10000u        /* RSCC TCS0..2 idle (as Linux) */
#define KEBAB_GPU_GXOFF_TCS3_US   1000u         /* RSCC TCS3 idle (as Linux) */
#define KEBAB_GPU_GXOFF_ACK_US    10000u        /* each GBIF halt acknowledge */
#define KEBAB_GPU_GXOFF_RESET_US  100u          /* RBBM_SW_RESET_CMD held at least this long */
#define KEBAB_GPU_GXOFF_GDSC_US   1500u         /* CFG_GDSCR POWER_DOWN_COMPLETE (Linux's poll limit) */
#define KEBAB_GPU_GXOFF_SETTLE_MS 100u          /* then the CX side again: does anything change */
#define KEBAB_GPU_GXOFF_CX        5u
#define KEBAB_GPU_GXOFF_GX        5u

/* the record's phase: how far it got */
enum {
	KGX_EMPTY = 0, KGX_CHECKED = 1,     /* the CP as GPUFAST left it, GX on, the CM3 running */
	KGX_HUNG = 2,                       /* 0061's round 1: hung, found, the thread stopped, the interrupt closed */
	KGX_SQE_HALTED = 3,                 /* CP_SQE_CNTL 3 */
	KGX_IRQ_MASKED = 4,                 /* keepalive 0 (if it was set), the GMU interrupt masked by its owner */
	KGX_TCS_WAITED = 5,                 /* the RSCC's four TCS awaited idle (never refused, as Linux) */
	KGX_FENCE_OPEN = 6,                 /* AHB_FENCE_STATUS_CLR 7, AO_AHB_FENCE_CTRL 0 */
	KGX_CM3_HELD = 7,                   /* CM3_SYSRESET 1 */
	KGX_BUS_HALTED = 8,                 /* GBIF: GX side, client and arbiter halted and acknowledged, released */
	KGX_RESET_HELD = 9,                 /* RBBM_SW_RESET_CMD 1, 100 us */
	KGX_GX_OFF = 10,                    /* GX_GDSCR SW_COLLAPSE, CFG_GDSCR POWER_DOWN_COMPLETE */
	KGX_CLAMPED = 11,                   /* GX_DOMAIN_MISC's clamp */
	KGX_DONE = 12                       /* the CX side read again 100 ms later */
};
/* reason: the check that stopped it */
enum {
	KGXR_NONE = 0, KGXR_STATE = 1, KGXR_MAP = 2, KGXR_ROUND = 3, KGXR_GX = 4, KGXR_SQE = 5,
	KGXR_KEEPALIVE = 6, KGXR_IRQ = 7, KGXR_TCS = 8, KGXR_FENCE = 9, KGXR_CM3 = 10, KGXR_RBBM_HALT = 11,
	KGXR_GBIF_CLIENT = 12, KGXR_GBIF_ARB = 13, KGXR_GBIF_RELEASE = 14, KGXR_RESET = 15,
	KGXR_GDSC_STATE = 16, KGXR_GDSC = 17, KGXR_CLAMP = 18
};
/* the CX side snapshots */
enum { KGX_CX_BEFORE = 0, KGX_CX_MASKED = 1, KGX_CX_HELD = 2, KGX_CX_END = 3, KGX_CX_SETTLED = 4 };
/* the GX side snapshots */
enum { KGX_GXS_HUNG = 0, KGX_GXS_HALTED = 1, KGX_GXS_HELD = 2, KGX_GXS_BUS = 3, KGX_GXS_RESET = 4 };

/* CX side, safe to read with GX off */
struct kebab_gpu_gxoff_cx {
	uint32_t gx_gdscr, gx_cfg, gx_misc, cx_gdscr;            /* GPU CC 0x100c, 0x1010, 0x1508, 0x106c */
	uint32_t cx_hw_ctrl, sptprac, rpmh_state, cm3_reset;     /* GPU CC 0x1540; GMU 0x14340, 0x143b0, 0x14000 */
	uint32_t keepalive, hfi_status, g2h_info, g2h_mask;      /* GMU 0x1430c, 0x14600, 0x14648, 0x1464c */
	uint32_t ao_status, ao_mask, cx_busy, cx_busy2;          /* GMU 0x24c14, 0x24c18, 0x24c30, 0x24c34 */
	uint32_t fence_ctrl, fence_range1, fence_status, rscc_req;   /* GMU 0x24c40, 0x24c48, 0x24c4c, 0x24c1c */
	uint32_t rscc_ack, rsc_status0, seq_busy, valid;         /* GMU 0x24c20; RSCC 0x10, 0x404 */
	uint32_t tcs[4];                                         /* RSCC 0xd18, 0xfb8, 0x1258, 0x14f8 */
	uint32_t error, reads;
	uint64_t at_us;                                          /* from the start of the command */
};

/* GX side, read only through the GX gate */
struct kebab_gpu_gxoff_gx {
	uint32_t rbbm_status, sqe_cntl, rptr, wptr;              /* 0x210, 0x808, CP_RB_RPTR, CP_RB_WPTR (words) */
	uint32_t rbbm_gbif_halt, rbbm_gbif_ack, gbif_halt, gbif_ack;   /* 0x16, 0x17, 0x3c45, 0x3c46 */
	uint32_t sw_reset, valid, error, reads;                  /* 0x43 */
};

struct kebab_gpu_gxoff_detail {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, error, touched;
	uint32_t quarantined, irq_result, keepalive_before, keepalive_written;
	uint32_t tcs_polls[4];
	uint32_t ack_polls[3], gdsc_polls;
	uint32_t tcs_last[4];
	uint32_t ack_last[3], gdsc_cfg;
	uint32_t tcs_timeouts, sqe_readback, cm3_readback, reset_readback;
	uint32_t gdscr_before, gdscr_written, misc_before, misc_written;
	uint32_t misc_readback, fence_ctrl_before, gx_reads, gx_writes;
	uint32_t cx_reads, cx_writes, gx_refused, reserved;
	uint64_t epoch, elapsed_us, hang_us, gdsc_us;
	uint64_t tcs_us[4];
	uint64_t ack_us[3], reset_us;
	struct kebab_gpu_gxoff_cx cx[KEBAB_GPU_GXOFF_CX];       /* before, masked, held, end, settled */
	struct kebab_gpu_gxoff_gx gx[KEBAB_GPU_GXOFF_GX];       /* hung, halted, held, bus, reset */
};

struct kebab_gpu_gxoff_observation {
	struct kebab_gpu_fence_observation run;     /* the hang round's engine record (KGF1) */
	struct kebab_gpu_recover_detail hang;       /* 0061's record, round 1 only (KGR1) */
	struct kebab_gpu_gxoff_detail detail;       /* KGX1 */
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_gxoff_cx) == 128, "CAP56 cx");
static_assert(sizeof(struct kebab_gpu_gxoff_gx) == 48, "CAP56 gx");
static_assert(sizeof(struct kebab_gpu_gxoff_detail) == 1152, "CAP56 detail");
static_assert(sizeof(struct kebab_gpu_gxoff_observation) == 5376, "CAP56 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_gxoff_prepare(int (*irq_mask)(void));
int kebab_a650_gpu_gxoff_snapshot(struct kebab_gpu_gxoff_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_GXOFF_H */
''',
    'iokit/Kernel/arm/KebabNativeA650GxOff.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_GXOFF_H
#define KEBAB_NATIVE_A650_GXOFF_H
/*
 * kebab 0062: stage 2 step 7, second attempt, first half: GX off on a hung GPU (console GPUGXOFF, once
 * per boot, after GPUFAST; GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG and GPUCLIENT must not have run).
 * Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650Recover.h, whose round 1 hangs the CP:
 * GPUFENCE's engine with GPUFAST's gate, 8 fences, then a call stuck in CP_WAIT_REG_MEM, found by the
 * 500 ms watchdog; the driver thread stopped and the interrupt closed.
 *
 * Then the power-off Linux runs for a hung A650. a6xx_recover() halts the SQE and sets gmu->hung, so
 * a6xx_gmu_stop() takes a6xx_gmu_force_off() and then turns the GX headswitch off (the GX GDSC's genpd):
 *   1. CP_SQE_CNTL 3;
 *   2. GMU_PWR_COL_KEEPALIVE 0 if it is set; the GMU interrupt masked by its owner (GIC SPI 336 and 337
 *      off, its bits masked at the GMU);
 *   3. the RSCC's four TCS awaited idle (no RPMh vote in flight; waited and recorded, never refused);
 *   4. AHB_FENCE_STATUS_CLR 7, AO_AHB_FENCE_CTRL 0;
 *   5. CM3_SYSRESET 1: the GMU's core held in reset;
 *   6. RBBM_GBIF_HALT 1 and its acknowledge, GBIF_HALT 1 (client) and 2 (arbiter) and theirs, GBIF_HALT 0;
 *   7. RBBM_SW_RESET_CMD 1, held 100 us and left asserted (the collapse clears it);
 *   8. GX_GDSCR SW_COLLAPSE, CFG_GDSCR's POWER_DOWN_COMPLETE (1.5 ms), then GX_DOMAIN_MISC's clamp.
 * The HFI queues stay as they are (no message goes out; the power-on half sets them up again). CX stays
 * on, so the RSCC is not put to sleep (Linux collapses CX instead). Where Linux carries on past a
 * missing GBIF acknowledge or a GDSC that does not collapse, this stops and writes nothing more.
 *
 * Every GX register access first reads GX_GDSCR (powered, SW_COLLAPSE clear) and the GMU's
 * SPTPRAC_PWR_CLK_STATUS (GX headswitch and clock not off): nothing touches GX once its collapse is
 * asked for. Every store is allow-listed (register and value; a GDSC store sets bit 0 and only that).
 * Nothing powers GX up again in this boot, so a run that touched the GPU always ends quarantined
 * (kebab_rpmh_gpu_cp_gxoff()).
 */
#include <kern/kebab_gpu_gxoff.h>

enum : uint32_t {
    /* GPU, words from 0x3d00000 */
    KGX_RBBM_GBIF_HALT = 0x0016u, KGX_RBBM_GBIF_HALT_ACK = 0x0017u, KGX_RBBM_SW_RESET_CMD = 0x0043u,
    KGX_RBBM_STATUS = 0x0210u, KGX_GBIF_HALT = 0x3c45u, KGX_GBIF_HALT_ACK = 0x3c46u,
    /* GMU, bytes from 0x3d6a000 */
    KGX_CM3_SYSRESET = 0x14000u, KGX_KEEPALIVE = 0x1430cu, KGX_SPTPRAC = 0x14340u, KGX_RPMH_STATE = 0x143b0u,
    KGX_HFI_STATUS = 0x14600u, KGX_G2H_INFO = 0x14648u, KGX_G2H_MASK = 0x1464cu, KGX_AO_STATUS = 0x24c14u,
    KGX_AO_MASK = 0x24c18u, KGX_RSCC_REQ = 0x24c1cu, KGX_RSCC_ACK = 0x24c20u, KGX_CX_BUSY = 0x24c30u,
    KGX_CX_BUSY2 = 0x24c34u, KGX_FENCE_CTRL = 0x24c40u, KGX_FENCE_RANGE1 = 0x24c48u, KGX_FENCE_STATUS = 0x24c4cu,
    KGX_FENCE_CLR = 0x24c50u,
    /* GPU CC, bytes from 0x3d90000 */
    KGX_GX_GDSCR = 0x100cu, KGX_GX_CFG = 0x1010u, KGX_CX_GDSCR = 0x106cu, KGX_GX_MISC = 0x1508u,
    KGX_CX_HW_CTRL = 0x1540u,
    /* RSCC, bytes from 0x3de0000 */
    KGX_RSC_STATUS0 = 0x10u, KGX_SEQ_BUSY = 0x404u, KGX_TCS0 = 0xd18u, KGX_TCS1 = 0xfb8u, KGX_TCS2 = 0x1258u,
    KGX_TCS3 = 0x14f8u,
    /* bits */
    KGX_PWR_ON = 0x80000000u, KGX_SW_COLLAPSE = 1u, KGX_DOWN_COMPLETE = 1u << 15, KGX_GX_OFF_BITS = 0xc0u,
    KGX_MAP_BYTES = 0x2000u, KGX_POLL_US = 10u,
};
enum { KGX_GMU = 0, KGX_CC = 1, KGX_RSCC = 2 };
static const uint32_t kgx_tcs[4] = {KGX_TCS0, KGX_TCS1, KGX_TCS2, KGX_TCS3};

extern "C" int kebab_rpmh_gpu_cp_gxoff(KebabA650CpOwnerToken *, uint32_t *);

static kebab_gpu_gxoff_observation *kgx_observation;
static uint32_t kgx_once;
static int kgx_result = EAGAIN;
static int (*kgx_irq_mask)(void);

/* The stores, register and value */
static bool
KGXGpuStoreAllowed(uint32_t word, uint32_t value)
{
    return (word == KCP_CP_SQE_CNTL && value == 3) || (word == KGX_RBBM_GBIF_HALT && value == 1) ||
        (word == KGX_GBIF_HALT && value <= 2) || (word == KGX_RBBM_SW_RESET_CMD && value == 1);
}

static bool
KGXGmuStoreAllowed(uint32_t off, uint32_t value)
{
    return (off == KGX_KEEPALIVE && !value) || (off == KGX_FENCE_CLR && value == 7) ||
        (off == KGX_FENCE_CTRL && !value) || (off == KGX_CM3_SYSRESET && value == 1);
}

/* A GDSC register: bit 0 set, and nothing else changed */
static bool
KGXCcStoreAllowed(uint32_t off, uint32_t before, uint32_t value)
{
    return (off == KGX_GX_GDSCR || off == KGX_GX_MISC) && !(before & 1u) && value == (before | 1u);
}

static bool
KGXGpuReadAllowed(uint32_t word)
{
    return word == KGX_RBBM_STATUS || word == KCP_CP_SQE_CNTL || word == KCP_CP_RB_RPTR || word == KCP_CP_RB_WPTR ||
        word == KGX_RBBM_GBIF_HALT || word == KGX_RBBM_GBIF_HALT_ACK || word == KGX_GBIF_HALT ||
        word == KGX_GBIF_HALT_ACK || word == KGX_RBBM_SW_RESET_CMD;
}

static bool
KGXCxReadAllowed(unsigned space, uint32_t off)
{
    static const uint32_t gmu[] = {KGX_CM3_SYSRESET, KGX_KEEPALIVE, KGX_SPTPRAC, KGX_RPMH_STATE, KGX_HFI_STATUS,
        KGX_G2H_INFO, KGX_G2H_MASK, KGX_AO_STATUS, KGX_AO_MASK, KGX_RSCC_REQ, KGX_RSCC_ACK, KGX_CX_BUSY,
        KGX_CX_BUSY2, KGX_FENCE_CTRL, KGX_FENCE_RANGE1, KGX_FENCE_STATUS};
    static const uint32_t cc[] = {KGX_GX_GDSCR, KGX_GX_CFG, KGX_CX_GDSCR, KGX_GX_MISC, KGX_CX_HW_CTRL};
    static const uint32_t rscc[] = {KGX_RSC_STATUS0, KGX_SEQ_BUSY, KGX_TCS0, KGX_TCS1, KGX_TCS2, KGX_TCS3};
    const uint32_t *list = space == KGX_GMU ? gmu : space == KGX_CC ? cc : space == KGX_RSCC ? rscc : NULL;
    const unsigned n = space == KGX_GMU ? sizeof(gmu) / 4 : space == KGX_CC ? sizeof(cc) / 4 : sizeof(rscc) / 4;
    for (unsigned i = 0; list && i < n; ++i) {
        if (list[i] == off) {
            return true;
        }
    }
    return false;
}

#ifndef KGX_HOST
/* GPU CC and the RSCC: this command's own mappings. The GPU's and the GMU's: GPUCP's and GPUOOB's. */
static IOMemoryDescriptor *kgx_memory[2];
static IOMemoryMap *kgx_mapping[2];
static uintptr_t kgx_cc, kgx_rscc;

static void
KGXUnmap(void)
{
    kgx_cc = kgx_rscc = 0;
    for (unsigned n = 0; n < 2; ++n) {
        if (kgx_mapping[n]) {
            kgx_mapping[n]->release();
            kgx_mapping[n] = NULL;
        }
        if (kgx_memory[n]) {
            kgx_memory[n]->release();
            kgx_memory[n] = NULL;
        }
    }
}

static int
KGXMap(void)
{
    const uint64_t pa[2] = {0x03d90000u, 0x03de0000u};
    uintptr_t address[2] = {};
    for (unsigned n = 0; n < 2; ++n) {
        kgx_memory[n] = IOMemoryDescriptor::withPhysicalAddress(pa[n], KGX_MAP_BYTES, n ? kIODirectionIn :
            kIODirectionInOut);
        if (!kgx_memory[n]) {
            return ENOMEM;
        }
        kgx_mapping[n] = kgx_memory[n]->map(kIOMapAnywhere | kIOMapInhibitCache | (n ? kIOMapReadOnly : 0));
        if (!kgx_mapping[n] || kgx_mapping[n]->getLength() != KGX_MAP_BYTES ||
            !(address[n] = kgx_mapping[n]->getVirtualAddress())) {
            return ENOMEM;
        }
    }
    kgx_cc = address[0];
    kgx_rscc = address[1];
    return 0;
}

static int
KGXRawGpu(uint32_t word, uint32_t *out)
{
    if (!kcp_native.base || word >= 0x10000u) {
        return 95;
    }
    *out = *(volatile const uint32_t *)(kcp_native.base + word * 4);
    return 0;
}

static int
KGXRawGpuStore(uint32_t word, uint32_t value)
{
    if (!kcp_native.base || word >= 0x10000u) {
        return 95;
    }
    *(volatile uint32_t *)(kcp_native.base + word * 4) = value;
    KCPNativeBarrier(&kcp_native);
    return 0;
}

static int
KGXRawCx(unsigned space, uint32_t off, uint32_t *out)
{
    const uintptr_t base = space == KGX_GMU ? kho_native.base : space == KGX_CC ? kgx_cc : space == KGX_RSCC ?
        kgx_rscc : 0;
    const uint32_t limit = space == KGX_GMU ? 0x26000u : KGX_MAP_BYTES;
    if (!base || off >= limit || (off & 3u)) {
        return 95;
    }
    *out = *(volatile const uint32_t *)(base + off);
    return 0;
}

static int
KGXRawCxStore(unsigned space, uint32_t off, uint32_t value)
{
    const uintptr_t base = space == KGX_GMU ? kho_native.base : space == KGX_CC ? kgx_cc : 0;
    const uint32_t limit = space == KGX_GMU ? 0x26000u : KGX_MAP_BYTES;
    if (!base || off >= limit || (off & 3u)) {
        return 95;
    }
    *(volatile uint32_t *)(base + off) = value;
    KCPNativeBarrier(&kcp_native);
    return 0;
}

static int
KGXIrqMask(void)
{
    return kgx_irq_mask ? kgx_irq_mask() : 95;
}

static void
KGXSleepMs(uint32_t ms)
{
    IOSleep(ms);
}
#endif

static int
KGXFail(kebab_gpu_gxoff_detail *d, uint32_t reason, int error)
{
    if (!d->reason) {
        d->reason = reason;
        d->error = (uint32_t)error;
    }
    return error;
}

static uint64_t
KGXUs(uint64_t begin)
{
    return KGFNs(begin, mach_absolute_time()) / 1000;
}

static int
KGXCxRead(kebab_gpu_gxoff_detail *d, unsigned space, uint32_t off, uint32_t *out)
{
    if (!KGXCxReadAllowed(space, off)) {
        return EINVAL;
    }
    const int error = KGXRawCx(space, off, out);
    if (!error) {
        ++d->cx_reads;
    }
    return error;
}

static int
KGXGmuStore(kebab_gpu_gxoff_detail *d, uint32_t off, uint32_t value)
{
    if (!KGXGmuStoreAllowed(off, value)) {
        return EINVAL;
    }
    const int error = KGXRawCxStore(KGX_GMU, off, value);
    if (!error) {
        ++d->cx_writes;
    }
    return error;
}

/* A GDSC register's bit 0, read-modify-write; already set, nothing is written (as regmap_update_bits) */
static int
KGXCcSet(kebab_gpu_gxoff_detail *d, uint32_t off, uint32_t *before, uint32_t *written)
{
    int error = KGXCxRead(d, KGX_CC, off, before);
    if (error || (*before & 1u)) {
        return error;
    }
    const uint32_t value = *before | 1u;
    if (!KGXCcStoreAllowed(off, *before, value)) {
        return EINVAL;
    }
    error = KGXRawCxStore(KGX_CC, off, value);
    if (!error) {
        *written = value;
        ++d->cx_writes;
    }
    return error;
}

/* GX is on and not being switched off: GX_GDSCR powered with SW_COLLAPSE clear, and the GMU's
 * SPTPRAC_PWR_CLK_STATUS shows neither the headswitch nor the clock off. Before every GX access. */
static int
KGXGxGate(kebab_gpu_gxoff_detail *d)
{
    uint32_t gdscr = 0, status = 0;
    int error = KGXCxRead(d, KGX_CC, KGX_GX_GDSCR, &gdscr);
    if (!error) {
        error = KGXCxRead(d, KGX_GMU, KGX_SPTPRAC, &status);
    }
    if (error) {
        return error;
    }
    if (!(gdscr & KGX_PWR_ON) || (gdscr & KGX_SW_COLLAPSE) || (status & KGX_GX_OFF_BITS)) {
        ++d->gx_refused;
        return 95;
    }
    return 0;
}

static int
KGXGxRead(kebab_gpu_gxoff_detail *d, uint32_t word, uint32_t *out)
{
    if (!KGXGpuReadAllowed(word)) {
        return EINVAL;
    }
    int error = KGXGxGate(d);
    if (!error) {
        error = KGXRawGpu(word, out);
    }
    if (!error) {
        ++d->gx_reads;
    }
    return error;
}

static int
KGXGxStore(kebab_gpu_gxoff_detail *d, uint32_t word, uint32_t value)
{
    if (!KGXGpuStoreAllowed(word, value)) {
        return EINVAL;
    }
    int error = KGXGxGate(d);
    if (!error) {
        error = KGXRawGpuStore(word, value);
    }
    if (!error) {
        ++d->gx_writes;
    }
    return error;
}

/* The CX side: every register read, the first error kept */
static void
KGXCx(kebab_gpu_gxoff_detail *d, kebab_gpu_gxoff_cx *c, uint64_t begin)
{
    const struct {
        unsigned space;
        uint32_t off;
        uint32_t *out;
    } list[] = {
        {KGX_CC, KGX_GX_GDSCR, &c->gx_gdscr}, {KGX_CC, KGX_GX_CFG, &c->gx_cfg}, {KGX_CC, KGX_GX_MISC, &c->gx_misc},
        {KGX_CC, KGX_CX_GDSCR, &c->cx_gdscr}, {KGX_CC, KGX_CX_HW_CTRL, &c->cx_hw_ctrl},
        {KGX_GMU, KGX_SPTPRAC, &c->sptprac}, {KGX_GMU, KGX_RPMH_STATE, &c->rpmh_state},
        {KGX_GMU, KGX_CM3_SYSRESET, &c->cm3_reset}, {KGX_GMU, KGX_KEEPALIVE, &c->keepalive},
        {KGX_GMU, KGX_HFI_STATUS, &c->hfi_status}, {KGX_GMU, KGX_G2H_INFO, &c->g2h_info},
        {KGX_GMU, KGX_G2H_MASK, &c->g2h_mask}, {KGX_GMU, KGX_AO_STATUS, &c->ao_status},
        {KGX_GMU, KGX_AO_MASK, &c->ao_mask}, {KGX_GMU, KGX_CX_BUSY, &c->cx_busy},
        {KGX_GMU, KGX_CX_BUSY2, &c->cx_busy2}, {KGX_GMU, KGX_FENCE_CTRL, &c->fence_ctrl},
        {KGX_GMU, KGX_FENCE_RANGE1, &c->fence_range1}, {KGX_GMU, KGX_FENCE_STATUS, &c->fence_status},
        {KGX_GMU, KGX_RSCC_REQ, &c->rscc_req}, {KGX_GMU, KGX_RSCC_ACK, &c->rscc_ack},
        {KGX_RSCC, KGX_RSC_STATUS0, &c->rsc_status0}, {KGX_RSCC, KGX_SEQ_BUSY, &c->seq_busy},
        {KGX_RSCC, KGX_TCS0, &c->tcs[0]}, {KGX_RSCC, KGX_TCS1, &c->tcs[1]}, {KGX_RSCC, KGX_TCS2, &c->tcs[2]},
        {KGX_RSCC, KGX_TCS3, &c->tcs[3]},
    };
    c->error = c->reads = 0;
    for (const auto &r : list) {
        const int error = KGXCxRead(d, r.space, r.off, r.out);
        if (error && !c->error) {
            c->error = (uint32_t)error;
        } else if (!error) {
            ++c->reads;
        }
    }
    c->valid = !c->error;
    c->at_us = KGXUs(begin);
}

/* The GX side, through the gate: stops at the first refusal */
static int
KGXGx(kebab_gpu_gxoff_detail *d, kebab_gpu_gxoff_gx *g)
{
    const struct {
        uint32_t word;
        uint32_t *out;
    } list[] = {
        {KGX_RBBM_STATUS, &g->rbbm_status}, {KCP_CP_SQE_CNTL, &g->sqe_cntl}, {KCP_CP_RB_RPTR, &g->rptr},
        {KCP_CP_RB_WPTR, &g->wptr}, {KGX_RBBM_GBIF_HALT, &g->rbbm_gbif_halt},
        {KGX_RBBM_GBIF_HALT_ACK, &g->rbbm_gbif_ack}, {KGX_GBIF_HALT, &g->gbif_halt},
        {KGX_GBIF_HALT_ACK, &g->gbif_ack}, {KGX_RBBM_SW_RESET_CMD, &g->sw_reset},
    };
    g->error = g->reads = 0;
    for (const auto &r : list) {
        const int error = KGXGxRead(d, r.word, r.out);
        if (error) {
            g->error = (uint32_t)error;
            break;
        }
        ++g->reads;
    }
    g->valid = !g->error;
    return (int)g->error;
}

/* Read until (value & mask) == want or the limit; the last value, the reads and the time kept */
static int
KGXPoll(kebab_gpu_gxoff_detail *d, int gx, unsigned space, uint32_t off, uint32_t mask, uint32_t want,
    uint32_t limit_us, uint32_t *last, uint32_t *polls, uint64_t *us)
{
    const uint64_t begin = mach_absolute_time();
    int error;
    for (*polls = 0;;) {
        error = gx ? KGXGxRead(d, off, last) : KGXCxRead(d, space, off, last);
        ++*polls;
        if (error || (*last & mask) == want) {
            break;
        }
        if (KGFNs(begin, mach_absolute_time()) >= limit_us * NSEC_PER_USEC) {
            error = ETIMEDOUT;
            break;
        }
        IODelay(KGX_POLL_US);
    }
    *us = KGXUs(begin);
    return error;
}

/* Round 1 of 0061, to its acknowledge: the CP hung in CP_WAIT_REG_MEM, found by the watchdog, the driver
 * thread stopped, the interrupt closed, 1 ms settled */
static int
KGXHang(kebab_gpu_gxoff_observation *o)
{
    auto *d = &o->hang;
    auto *x = &d->round[0];
    auto *r = &o->run;
    r->first_sequence = x->first = kgf_first;
    x->start = kgf_start;
    kgf_hang_ms = KEBAB_GPU_FAULT_WATCHDOG_MS;
    kgf_wait_ms = KEBAB_GPU_FAULT_WAIT_MS;
    kgf_mask_set = kgf_wrap_kept = 0;
    r->epoch = kcp_native.observation->receipt.epoch;
    int error = KGRIdle(d, x, r);
    if (error) {
        return error;
    }
    KGRBuild(x, 0);
    error = KGFStart(r);
    if (error) {
        return KGRFail(d, x, KGRR_ACCESS, error);
    }
    x->phase = KGRP_RUNNING;
    uint64_t submitted = 0;
    error = KGRGood(d, x, r, 0);
    if (!error) {
        error = KGRBad(d, x, r, 0, &submitted);
    }
    if (!error) {
        error = KGRVerdict(d, x, r, submitted);
    }
    const int close = KGRClose(d, x, r, 0);
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    r->end_wptr = kgf_wptr;
    if (!error) {
        error = close;
    }
    if (!error) {
        error = KGRAck(d, x, r);
    }
    return error;
}

/* Linux's a6xx_recover() / a6xx_gmu_force_off() / the GX GDSC's disable, in that order */
static int
KGXPowerOff(kebab_gpu_gxoff_detail *d, uint64_t begin)
{
    int error = KGXGx(d, &d->gx[KGX_GXS_HUNG]);
    if (error) {
        return KGXFail(d, KGXR_GX, error);
    }

    /* 1. halt the SQE */
    error = KGXGxStore(d, KCP_CP_SQE_CNTL, 3);
    if (!error) {
        error = KGXGxRead(d, KCP_CP_SQE_CNTL, &d->sqe_readback);
    }
    if (!error) {
        IODelay(KGX_POLL_US);
        error = KGXGx(d, &d->gx[KGX_GXS_HALTED]);
    }
    if (error) {
        return KGXFail(d, KGXR_SQE, error);
    }
    d->phase = KGX_SQE_HALTED;

    /* 2. keepalive off, if set; the GMU interrupt masked by its owner */
    error = KGXCxRead(d, KGX_GMU, KGX_KEEPALIVE, &d->keepalive_before);
    if (!error && d->keepalive_before) {
        error = KGXGmuStore(d, KGX_KEEPALIVE, 0);
        d->keepalive_written = !error;
    }
    if (error) {
        return KGXFail(d, KGXR_KEEPALIVE, error);
    }
    error = KGXIrqMask();
    d->irq_result = (uint32_t)error;
    if (error) {
        return KGXFail(d, KGXR_IRQ, error);
    }
    d->phase = KGX_IRQ_MASKED;

    /* 3. no RPMh vote in flight: waited, never refused */
    for (unsigned n = 0; n < 4; ++n) {
        error = KGXPoll(d, 0, KGX_RSCC, kgx_tcs[n], 1, 1, n == 3 ? KEBAB_GPU_GXOFF_TCS3_US : KEBAB_GPU_GXOFF_TCS_US,
            &d->tcs_last[n], &d->tcs_polls[n], &d->tcs_us[n]);
        if (error == ETIMEDOUT) {
            ++d->tcs_timeouts;
            error = 0;
        }
        if (error) {
            return KGXFail(d, KGXR_TCS, error);
        }
    }
    KGXCx(d, &d->cx[KGX_CX_MASKED], begin);
    d->phase = KGX_TCS_WAITED;

    /* 4. the AHB fence: its write-dropped status cleared, allow mode */
    error = KGXCxRead(d, KGX_GMU, KGX_FENCE_CTRL, &d->fence_ctrl_before);
    if (!error) {
        error = KGXGmuStore(d, KGX_FENCE_CLR, 7);
    }
    if (!error) {
        error = KGXGmuStore(d, KGX_FENCE_CTRL, 0);
    }
    if (error) {
        return KGXFail(d, KGXR_FENCE, error);
    }
    d->phase = KGX_FENCE_OPEN;

    /* 5. the GMU's core held in reset */
    error = KGXGmuStore(d, KGX_CM3_SYSRESET, 1);
    if (!error) {
        error = KGXCxRead(d, KGX_GMU, KGX_CM3_SYSRESET, &d->cm3_readback);
    }
    if (!error && !(d->cm3_readback & 1u)) {
        error = EIO;
    }
    if (error) {
        return KGXFail(d, KGXR_CM3, error);
    }
    d->phase = KGX_CM3_HELD;
    KGXCx(d, &d->cx[KGX_CX_HELD], begin);
    error = KGXGx(d, &d->gx[KGX_GXS_HELD]);
    if (error) {
        return KGXFail(d, KGXR_GX, error);
    }

    /* 6. the bus: the GX side halted, then new client requests, then all AXI requests; released */
    error = KGXGxStore(d, KGX_RBBM_GBIF_HALT, 1);
    if (!error) {
        error = KGXPoll(d, 1, 0, KGX_RBBM_GBIF_HALT_ACK, 1, 1, KEBAB_GPU_GXOFF_ACK_US, &d->ack_last[0],
            &d->ack_polls[0], &d->ack_us[0]);
    }
    if (error) {
        return KGXFail(d, KGXR_RBBM_HALT, error);
    }
    error = KGXGxStore(d, KGX_GBIF_HALT, 1);
    if (!error) {
        error = KGXPoll(d, 1, 0, KGX_GBIF_HALT_ACK, 1, 1, KEBAB_GPU_GXOFF_ACK_US, &d->ack_last[1], &d->ack_polls[1],
            &d->ack_us[1]);
    }
    if (error) {
        return KGXFail(d, KGXR_GBIF_CLIENT, error);
    }
    error = KGXGxStore(d, KGX_GBIF_HALT, 2);
    if (!error) {
        error = KGXPoll(d, 1, 0, KGX_GBIF_HALT_ACK, 2, 2, KEBAB_GPU_GXOFF_ACK_US, &d->ack_last[2], &d->ack_polls[2],
            &d->ack_us[2]);
    }
    if (error) {
        return KGXFail(d, KGXR_GBIF_ARB, error);
    }
    error = KGXGxStore(d, KGX_GBIF_HALT, 0);
    if (!error) {
        error = KGXGx(d, &d->gx[KGX_GXS_BUS]);
    }
    if (error) {
        return KGXFail(d, KGXR_GBIF_RELEASE, error);
    }
    d->phase = KGX_BUS_HALTED;

    /* 7. the GPU's core blocks in reset, at least 100 us */
    const uint64_t held = mach_absolute_time();
    error = KGXGxStore(d, KGX_RBBM_SW_RESET_CMD, 1);
    if (!error) {
        error = KGXGxRead(d, KGX_RBBM_SW_RESET_CMD, &d->reset_readback);
    }
    if (!error) {
        IODelay(1);
        IODelay(KEBAB_GPU_GXOFF_RESET_US);
        error = KGXGx(d, &d->gx[KGX_GXS_RESET]);
    }
    d->reset_us = KGXUs(held);
    if (!error && !(d->reset_readback & 1u)) {
        error = EIO;
    }
    if (error) {
        return KGXFail(d, KGXR_RESET, error);
    }
    d->phase = KGX_RESET_HELD;

    /* 8. the GX headswitch off, then the clamp. No GX access from here on: the gate refuses. */
    error = KGXCxRead(d, KGX_CC, KGX_GX_GDSCR, &d->gdscr_before);
    if (!error && (!(d->gdscr_before & KGX_PWR_ON) || (d->gdscr_before & KGX_SW_COLLAPSE))) {
        error = EIO;
    }
    if (error) {
        return KGXFail(d, KGXR_GDSC_STATE, error);
    }
    uint32_t again = 0;
    error = KGXCcSet(d, KGX_GX_GDSCR, &again, &d->gdscr_written);
    if (!error && (again != d->gdscr_before || !d->gdscr_written)) {
        error = EIO;
    }
    if (!error) {
        error = KGXPoll(d, 0, KGX_CC, KGX_GX_CFG, KGX_DOWN_COMPLETE, KGX_DOWN_COMPLETE, KEBAB_GPU_GXOFF_GDSC_US,
            &d->gdsc_cfg, &d->gdsc_polls, &d->gdsc_us);
    }
    if (error) {
        return KGXFail(d, KGXR_GDSC, error);
    }
    d->phase = KGX_GX_OFF;
    error = KGXCcSet(d, KGX_GX_MISC, &d->misc_before, &d->misc_written);
    if (!error) {
        error = KGXCxRead(d, KGX_CC, KGX_GX_MISC, &d->misc_readback);
    }
    if (!error && !(d->misc_readback & 1u)) {
        error = EIO;
    }
    if (error) {
        return KGXFail(d, KGXR_CLAMP, error);
    }
    d->phase = KGX_CLAMPED;
    return 0;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_gxoff()), on the console thread */
extern "C" int kebab_a650_gpu_gxoff_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_gxoff_locked(uint32_t *touched)
{
    auto *o = kgx_observation;
    if (!touched || *touched || !o || !kgf_lock) {
        return ENOTSUP;
    }
    auto *d = &o->detail;
    auto *h = &o->hang;
    if (__atomic_load_n(&kgx_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) || kvg_space_ttbr0 ||
        __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) || __atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGXFail(d, KGXR_STATE, ENOTSUP);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate (as GPURECOVER) */
    kgf_start = KGR_START;
    kgf_first = KGR_FIRST;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    h->start = KGR_START;
    h->first = KGR_FIRST;
    h->epoch = d->epoch = kcp_native.observation->receipt.epoch;
    const uint64_t begin = mach_absolute_time();
    /* Before any store: the CP as GPUFAST left it, GX on and the CM3 running (CX reads only, then the gate) */
    KGXCx(d, &d->cx[KGX_CX_BEFORE], begin);
    int error = KGRSample(&h->initial);
    if (error) {
        return KGXFail(d, KGXR_STATE, error);
    }
    const auto &i = h->initial;
    const auto &c = d->cx[KGX_CX_BEFORE];
    if (KGQFaulted(&i, 0) || i.wptr != KGR_START || i.rptr != KGR_START || i.shadow != KGR_START ||
        i.fence != KGR_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq ||
        __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE) || !c.valid || (c.cm3_reset & 1u) ||
        !(c.gx_gdscr & KGX_PWR_ON) || (c.gx_gdscr & KGX_SW_COLLAPSE) || (c.sptprac & KGX_GX_OFF_BITS) ||
        KGXGxGate(d)) {
        return KGXFail(d, KGXR_STATE, EIO);
    }
    d->phase = KGX_CHECKED;
    h->phase = KGR_CHECKED;
    *touched = d->touched = h->touched = o->run.touched = 1;

    error = KGXHang(o);
    d->hang_us = KGXUs(begin);
    if (error) {
        KGXFail(d, KGXR_ROUND, error);
    } else {
        d->phase = KGX_HUNG;
        error = KGXPowerOff(d, begin);
    }
    /* The CX side where it stopped, and again 100 ms later: safe whatever GX is */
    KGXCx(d, &d->cx[KGX_CX_END], begin);
    KGXSleepMs(KEBAB_GPU_GXOFF_SETTLE_MS);
    KGXCx(d, &d->cx[KGX_CX_SETTLED], begin);
    if (!error) {
        d->phase = KGX_DONE;
    }
    d->elapsed_us = KGXUs(begin);
    return error;
}

extern "C" int
kebab_a650_gpu_gxoff_prepare(int (*irq_mask)(void))
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgx_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgx_result : EBUSY;
    }
    auto *o = (kebab_gpu_gxoff_observation *)IOMalloc(sizeof(kebab_gpu_gxoff_observation));
    if (o) {
        KGFRecordInit(&o->run, 0);
        auto *h = &o->hang;
        memset(h, 0, sizeof(*h));
        h->magic = KEBAB_GPU_RECOVER_MAGIC;
        h->schema = KEBAB_GPU_RECOVER_SCHEMA;
        h->bytes = sizeof(*h);
        h->round[0].kind = KGR_KIND_HANG;
        auto *d = &o->detail;
        memset(d, 0, sizeof(*d));
        d->magic = KEBAB_GPU_GXOFF_MAGIC;
        d->schema = KEBAB_GPU_GXOFF_SCHEMA;
        d->bytes = sizeof(*d);
        kgx_observation = o;
    }
    if (!o || !kgf_lock) {
        error = ENOMEM;
    } else if (!irq_mask) {
        error = EINVAL;
    } else {
        kgx_irq_mask = irq_mask;
        error = KGXMap();
        if (error) {
            KGXFail(&o->detail, KGXR_MAP, error);
        } else {
            uint32_t touched = 0;
            error = kebab_rpmh_gpu_cp_gxoff(&kcp_native.owner, &touched);
            /* GX is not powered up again in this boot: touched means quarantined */
            o->detail.quarantined = o->hang.quarantined = o->run.quarantined = touched;
        }
        KGXUnmap();
        kgx_irq_mask = NULL;
    }
    if (o) {
        o->detail.result = o->hang.result = o->run.result = (uint32_t)error;
    }
    kgx_result = error;
    __atomic_store_n(&kgx_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_gxoff_snapshot(kebab_gpu_gxoff_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgx_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgx_observation) {
        return kgx_result;
    }
    memcpy(out, kgx_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_GXOFF_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('kebab 0060: 54 is GPUBOOT; kebab 0061: 55 is GPURECOVER */\n',
         'kebab 0060: 54 is GPUBOOT; kebab 0061: 55 is GPURECOVER; kebab 0062: 56 is GPUGXOFF */\n'),
        ('        if(cmd.c || cmd.a<1 || cmd.a>55)err=22;', '        if(cmd.c || cmd.a<1 || cmd.a>56)err=22;'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_recover.h \\\n', '\tkebab_gpu_recover.h \\\n\tkebab_gpu_gxoff.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650Recover.h"      /* kebab 0061 */\n',
         '#include "KebabNativeA650Recover.h"      /* kebab 0061 */\n'
         '#include "KebabNativeA650GxOff.h"        /* kebab 0062 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''    if (!error) {
        error = kebab_a650_gpu_recover_locked(touched);
    }
    if (error && *touched) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)error);
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
''', '''    if (!error) {
        error = kebab_a650_gpu_recover_locked(touched);
    }
    if (error && *touched) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)error);
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0062: GPUGXOFF, on the CP GPUFAST left: the same lock and CP checks as GPURECOVER. It hangs the
 * CP (0061's round 1) and switches GX off as Linux does for a hung GPU (KebabNativeA650GxOff.h). Nothing
 * powers GX up again in this boot, so once the GPU was touched it is quarantined whatever the result
 * (ECANCELED when it all went to plan): no owner may reach a GX register again. */
extern int kebab_a650_gpu_gxoff_locked(uint32_t *);
int kebab_rpmh_gpu_cp_gxoff(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_gxoff(KebabA650CpOwnerToken *token, uint32_t *touched)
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
        error = kebab_a650_gpu_gxoff_locked(touched);
    }
    if (*touched) {
        token->quarantined = 1;
        kebab_gpu_cp_book.quarantined = 1;
        kebab_a650_gpu_cp_quarantine_locked(token->oob);
        kebab_gmu_boot_quarantine((unsigned)(error ? error : 89));    /* ECANCELED: GX off by design */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_RECOVER 120u       /* kebab 0061 */\nextern void kebab_a650_gpu_recover_hold_prepare(void);\n',
         '#define UD_GPU_RECOVER 120u       /* kebab 0061 */\nextern void kebab_a650_gpu_recover_hold_prepare(void);\n'
         '#define UD_GPU_GXOFF 121u         /* kebab 0062 */\n'
         'extern void kebab_a650_gpu_gxoff_hold_prepare(void);\n'),
        ('    if(received==11 && !memcmp(buf,"GPURECOVER\\n",11))return UD_GPU_RECOVER;  /* kebab 0061 */\n',
         '    if(received==11 && !memcmp(buf,"GPURECOVER\\n",11))return UD_GPU_RECOVER;  /* kebab 0061 */\n'
         '    if(received==9 && !memcmp(buf,"GPUGXOFF\\n",9))return UD_GPU_GXOFF;          /* kebab 0062 */\n'),
        ('\tcase UD_REBOOT_VRMON_OTHER: case UD_GPU_RECOVER:        /* kebab 0061 */\n',
         '\tcase UD_REBOOT_VRMON_OTHER: case UD_GPU_RECOVER:        /* kebab 0061 */\n'
         '\tcase UD_GPU_GXOFF:                                       /* kebab 0062 */\n'),
        ('\t} else if (command == UD_GPU_RECOVER) {      /* kebab 0061 */\n\t\tkebab_a650_gpu_recover_hold_prepare();\n',
         '\t} else if (command == UD_GPU_RECOVER) {      /* kebab 0061 */\n\t\tkebab_a650_gpu_recover_hold_prepare();\n'
         '\t} else if (command == UD_GPU_GXOFF) {        /* kebab 0062 */\n'
         '\t\tkebab_a650_gpu_gxoff_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('''        printf("KEBAB GPURECOVER: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
''', '''        printf("KEBAB GPURECOVER: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0062: GPUGXOFF. The hang round, the GX side and the CX side as each step left them, the steps,
 * the end line last. The whole record is capture source 56. The GMU interrupt owner's token is this
 * file's (KebabNativeGmuIrqHold.h), so the mask goes in as a call. */
#include <kern/kebab_gpu_gxoff.h>
static int
kebab_a650_gpu_gxoff_irq_mask(void)
{
    return kebab_gpu_gmu_irq_mask(&kebab_gmu_irq_hold_token);
}
extern "C" void kebab_a650_gpu_gxoff_hold_prepare(void);
extern "C" void
kebab_a650_gpu_gxoff_hold_prepare(void)
{
    const int result = kebab_a650_gpu_gxoff_prepare(kebab_a650_gpu_gxoff_irq_mask);
    auto *o = (kebab_gpu_gxoff_observation *)IOMalloc(sizeof(kebab_gpu_gxoff_observation));
    if (o && !kebab_a650_gpu_gxoff_snapshot(o) && o->detail.magic == KEBAB_GPU_GXOFF_MAGIC) {
        const auto *d = &o->detail;
        const auto *x = &o->hang.round[0];
        const auto *r = &o->run;
        if (x->phase) {
            printf("KEBAB GPUGXOFF: hang; phase=%u reason=%u error=%u verdict=%u by=%u run_reason=%u detect_us=%llu "
                "seq=%u..%u good=%u proof=%#x fence_at_verdict=%u shadow_at_verdict=%u after=%#x thread=%u,%u "
                "spi_disabled=%u status=%#x,%#x rptr=%u wptr=%u\\n", x->phase, x->reason, x->error, x->verdict,
                x->detected_by, r->reason, (unsigned long long)x->detect_us, x->first, x->last_sequence,
                x->good_retired, x->proof_word, x->fence_at_verdict, x->shadow_at_verdict, x->after,
                x->thread_stopped, x->thread_error, x->spi_disabled, x->acked.status, x->settled.status,
                x->settled.rptr, x->settled.wptr);
        }
        for (unsigned n = 0; n < KEBAB_GPU_GXOFF_GX; ++n) {
            const auto *g = &d->gx[n];
            if (!g->reads && !g->error) {
                continue;
            }
            printf("KEBAB GPUGXOFF: gx %u; status=%#x sqe=%#x rptr=%u wptr=%u rbbm_gbif=%#x,%#x gbif=%#x,%#x "
                "sw_reset=%#x reads=%u error=%u\\n", n, g->rbbm_status, g->sqe_cntl, g->rptr, g->wptr,
                g->rbbm_gbif_halt, g->rbbm_gbif_ack, g->gbif_halt, g->gbif_ack, g->sw_reset, g->reads, g->error);
        }
        for (unsigned n = 0; n < KEBAB_GPU_GXOFF_CX; ++n) {
            const auto *c = &d->cx[n];
            if (!c->reads && !c->error) {
                continue;
            }
            printf("KEBAB GPUGXOFF: cx %u; at_us=%llu gx=%#x,%#x,%#x cx=%#x,%#x sptprac=%#x rpmh=%#x cm3=%#x "
                "keepalive=%#x hfi=%#x g2h=%#x,%#x ao=%#x,%#x busy=%#x,%#x fence=%#x,%#x,%#x\\n", n,
                (unsigned long long)c->at_us, c->gx_gdscr, c->gx_cfg, c->gx_misc, c->cx_gdscr, c->cx_hw_ctrl,
                c->sptprac, c->rpmh_state, c->cm3_reset, c->keepalive, c->hfi_status, c->g2h_info, c->g2h_mask,
                c->ao_status, c->ao_mask, c->cx_busy, c->cx_busy2, c->fence_ctrl, c->fence_range1, c->fence_status);
            printf("KEBAB GPUGXOFF: rscc %u; req=%#x ack=%#x status0=%#x seq_busy=%#x tcs=%#x,%#x,%#x,%#x reads=%u "
                "error=%u\\n", n, c->rscc_req, c->rscc_ack, c->rsc_status0, c->seq_busy, c->tcs[0], c->tcs[1],
                c->tcs[2], c->tcs[3], c->reads, c->error);
        }
        printf("KEBAB GPUGXOFF: steps; sqe=%#x keepalive=%#x,%u irq=%u tcs_polls=%u,%u,%u,%u tcs_us=%llu,%llu,%llu,%llu "
            "tcs_last=%#x,%#x,%#x,%#x timeouts=%u fence_before=%#x cm3=%#x\\n", d->sqe_readback, d->keepalive_before,
            d->keepalive_written, d->irq_result, d->tcs_polls[0], d->tcs_polls[1], d->tcs_polls[2], d->tcs_polls[3],
            (unsigned long long)d->tcs_us[0], (unsigned long long)d->tcs_us[1], (unsigned long long)d->tcs_us[2],
            (unsigned long long)d->tcs_us[3], d->tcs_last[0], d->tcs_last[1], d->tcs_last[2], d->tcs_last[3],
            d->tcs_timeouts, d->fence_ctrl_before, d->cm3_readback);
        printf("KEBAB GPUGXOFF: power; ack_polls=%u,%u,%u ack_us=%llu,%llu,%llu ack=%#x,%#x,%#x reset=%#x "
            "reset_us=%llu gdscr=%#x,%#x cfg=%#x gdsc_polls=%u gdsc_us=%llu misc=%#x,%#x,%#x gx=%u,%u cx=%u,%u "
            "refused=%u\\n", d->ack_polls[0], d->ack_polls[1], d->ack_polls[2], (unsigned long long)d->ack_us[0],
            (unsigned long long)d->ack_us[1], (unsigned long long)d->ack_us[2], d->ack_last[0], d->ack_last[1],
            d->ack_last[2], d->reset_readback, (unsigned long long)d->reset_us, d->gdscr_before, d->gdscr_written,
            d->gdsc_cfg, d->gdsc_polls, (unsigned long long)d->gdsc_us, d->misc_before, d->misc_written,
            d->misc_readback, d->gx_reads, d->gx_writes, d->cx_reads, d->cx_writes, d->gx_refused);
        printf("KEBAB GPUGXOFF: end; result=%d; phase=%u reason=%u error=%u touched=%u quarantined=%u hang_us=%llu "
            "elapsed_us=%llu\\n", result, d->phase, d->reason, d->error, d->touched, d->quarantined,
            (unsigned long long)d->hang_us, (unsigned long long)d->elapsed_us);
    } else {
        printf("KEBAB GPUGXOFF: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
'''),
        ('''    if(source==55) {        /* kebab 0061: GPURECOVER */
''', '''    if(source==56) {        /* kebab 0062: GPUGXOFF */
        if(argument)return 22;
        auto *data=(kebab_gpu_gxoff_observation *)IOMalloc(sizeof(kebab_gpu_gxoff_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_gxoff_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=56;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==55) {        /* kebab 0061: GPURECOVER */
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
        if 'kebab 0062' in text or 'kebab_gpu_gxoff.h' in text:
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
