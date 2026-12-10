#!/usr/bin/env python3
"""A full power cycle of a hung GPU: stage 2 step 7, second attempt, both halves (kebab 0063).

Console GPUCYCLE (122), once per boot, after GPUFAST, before GPUGXOFF, GPURECOVER, GPUSPACE, GPUFAULT,
GPUHANG and GPUCLIENT (GPUGXOFF and GPUCYCLE exclude each other). It runs 0062's power-off (0061's round
1 hangs the CP, then Linux's power-off for a hung A650 down to GX_GDSCR SW_COLLAPSE and the clamp; the
RBBM_SW_RESET_CMD read-back check is dropped, the register reads 0xdeafbead), then powers the GPU up
again from the CM3 held in reset, in Linux's order with stage 1's values:
  1. the state after the power-off and the HFI queues (queue 2's read index caught up, KGSL's rule);
  2. the GMU's TCMs written again from the GMU backing's image and read back, the CM3 held;
  3. GENERAL_7 1 if not; the GMU interrupt re-armed by its owner (a new KebabGmuIrqRearm(): from
     MASKED back to stage 1's armed masks and SPI 336/337 on, with the CM3 held and nothing pending);
  4. the RSC woken; 5. stage 1's init table, the CM3 released, CM3_FW_INIT_RESULT 0x100,
     HFI_CTRL_INIT; 6. stage 1's five HFI messages, each answered;
  7. OOB GPU_SET: the GMU powers GX up (the CPU never writes GX_GDSCR or the clamp on the way up);
     no GX access unless GX_GDSCR, SPTPRAC, CFG_GDSCR and the clamp show GX up;
  8. the GX side as at GPUCP (GBIF halts cleared if set, as Linux); the SQE image unchanged;
  9. GPUCP's register table (143 stores, each the table's next), CP_SQE_CNTL 1;
 10. CP_ME_INIT and a fence at ring word 0, then CP_SET_SECURE_MODE 0 and a fence to slot 0x500;
 11. GPUFENCE's 10,000 fences, then 0061's check that the abandoned wait stays dead.
Every store is allow-listed. A failure once the GPU was touched quarantines; a GPU that came back is
left running.

While the boot chain runs, GPUCYCLE is refused like the other GPU commands. The record is capture
source 57 (0062's KGF1, KGR1, KGX1, then KGF1 for the final run and KGY1); the capture protocol's
last source becomes 57.

usage: patch-kebab-gpu-cycle.py XNU_TREE
"""
import sys
from pathlib import Path

NEW_FILES = {
    'osfmk/kern/kebab_gpu_cycle.h': r'''/* SPDX-License-Identifier: MIT */
/*
 * kebab 0063: GPUCYCLE's record (capture source 57). Stage 2 step 7, second attempt, both halves: a
 * full power cycle of a hung A650. The power-off is 0062's (0061's round 1 hangs the CP, then what
 * Linux does for a hung GPU: SQE halted, the GMU interrupt masked, RSCC TCS idle, AHB fence open, the
 * CM3 held in reset, GBIF halted, the GPU's core reset asserted, GX_GDSCR SW_COLLAPSE, the clamp). The
 * power-on is stage 1's again, from the CM3 held in reset, in Linux's order (a6xx_gmu_resume(),
 * a6xx_hw_init()):
 *   - the GMU's TCMs loaded and checked again (stage 1's 8,192 words), the GMU interrupt re-armed by
 *     its owner (as stage 1 armed it, with the CM3 held);
 *   - the RSC put to sleep at the end of the power-off, as Linux's a6xx_rpmh_stop() (RSCC_CONTROL_REQ 1,
 *     RSC_STATUS0 bit 16, REQ 0): Linux's hung path skips it but then drops the GMU's CX domain, which
 *     resets the RSC; ours keeps CX on (run 90: without it the wake was never acknowledged);
 *   - the RSC woken (RSCC_CONTROL_REQ 2, its acknowledge, SEQ_BUSY 0, REQ 0), stage 1's init table,
 *     the CM3 released, CM3_FW_INIT_RESULT 0x100, HFI_CTRL_INIT 1 and its status;
 *   - stage 1's five HFI messages (FW_VERSION, PERF_TABLE, BW_TABLE, CORE_FW_START, GX_BW_PERF_VOTE),
 *     each acknowledged;
 *   - OOB GPU_SET: the GMU powers GX up (the CPU never writes GX_GDSCR or the clamp on the way up, as
 *     Linux's gdsc_gx_do_nothing_enable()); no GX access until GX_GDSCR, SPTPRAC, CFG_GDSCR and the
 *     clamp all show GX up;
 *   - GPUCP's register table (prefix, HWCG with the SP clock off, RBBM_CLOCK_CNTL, the rest), the SQE
 *     and ring registers, CP_SQE_CNTL 1, CP_ME_INIT and a fence at ring word 0;
 *   - CP_SET_SECURE_MODE 0 and a fence (the zap shader TrustZone loaded at boot runs again; no SCM
 *     call, as Linux after the first load);
 *   - GPUFENCE's whole work (10,000 fences), then 0061's check that the abandoned wait stays dead.
 * Every store is allow-listed. Quarantined only on failure: a CP that came back is left running.
 *
 * The record: 0062's whole record for the power-off (KGF1 for the hang round, KGR1 with round 1,
 * KGX1), the engine's record of the final run (KGF1), then this one (KGY1).
 */
#ifndef KEBAB_GPU_CYCLE_H
#define KEBAB_GPU_CYCLE_H
#include <stdint.h>
#include <kern/kebab_gpu_irq.h>
#include <kern/kebab_gpu_fence.h>
#include <kern/kebab_gpu_fault.h>
#include <kern/kebab_gpu_recover.h>
#include <kern/kebab_gpu_gxoff.h>

#define KEBAB_GPU_CYCLE_MAGIC     0x3159474bu   /* "KGY1" */
#define KEBAB_GPU_CYCLE_SCHEMA    2u            /* 2: the RSC's sleep (kebab 0063b, run 91) */
#define KEBAB_GPU_CYCLE_TCM_US    500000u       /* the TCM load and its check (stage 1's) */
#define KEBAB_GPU_CYCLE_GMU_US    10000u        /* each GMU wait: RSC, FW init, HFI init (stage 1's, Linux's) */
#define KEBAB_GPU_CYCLE_HFI_US    5000u         /* each HFI acknowledge (stage 1's) */
#define KEBAB_GPU_CYCLE_OOB_US    10000u        /* the OOB acknowledge (stage 1's) */
#define KEBAB_GPU_CYCLE_CP_US     100000u       /* CP_ME_INIT's and the secure exit's fences (stage 1's) */
#define KEBAB_GPU_CYCLE_CX        6u
#define KEBAB_GPU_CYCLE_MESSAGES  5u
#define KEBAB_GPU_CYCLE_HW        143u          /* GPUCP's register table: 11 + 49 + 1 + 74 + 8 */
#define KEBAB_GPU_CYCLE_ZAP_WORDS 9u
#define KEBAB_GPU_CYCLE_ZAP_SLOT  0x500u        /* the secure exit's fence, apart from GPUFENCE's */
#define KEBAB_GPU_CYCLE_HFI_FIRST 6u            /* the HFI sequence: stage 1 sent five */

/* the record's phase: how far it got */
enum {
	KGY_EMPTY = 0, KGY_CHECKED = 1,     /* the CP as GPUFAST left it, GX on, the CM3 running */
	KGY_DOWN = 2,                       /* 0062's power-off done: GX off, clamped, the CM3 held */
	KGY_OFF = 3,                        /* the state after it checked (GX off, nothing pending, the queues), the RSC asleep */
	KGY_TCM = 4,                        /* the TCMs loaded and checked */
	KGY_IRQ = 5,                        /* the GMU interrupt re-armed by its owner */
	KGY_RSC = 6,                        /* the RSC woken */
	KGY_FW = 7,                         /* the init table, the CM3 released, CM3_FW_INIT_RESULT 0x100 */
	KGY_HFI_INIT = 8,                   /* HFI_CTRL_INIT 1 and its status */
	KGY_HFI = 9,                        /* the five messages acknowledged */
	KGY_GX_ON = 10,                     /* OOB GPU_SET acknowledged, GX up, the clamp off */
	KGY_HW = 11,                        /* GPUCP's register table */
	KGY_SQE = 12,                       /* the SQE started, CP_ME_INIT published */
	KGY_INIT = 13,                      /* CP_ME_INIT's fence */
	KGY_SECURE = 14,                    /* CP_SET_SECURE_MODE 0's fence */
	KGY_FINAL = 15,                     /* GPUFENCE's 10,000 fences */
	KGY_DEAD = 16,                      /* the abandoned wait stayed dead */
	KGY_DONE = 17
};
/* reason: the check that stopped it */
enum {
	KGYR_NONE = 0, KGYR_STATE = 1, KGYR_MAP = 2, KGYR_DOWN = 3, KGYR_OFF = 4, KGYR_QUEUES = 5,
	KGYR_TCM = 6, KGYR_IRQ = 7, KGYR_OWNER = 8, KGYR_RSC = 9, KGYR_TABLE = 10, KGYR_FW_INIT = 11,
	KGYR_HFI_INIT = 12, KGYR_HFI = 13, KGYR_OOB = 14, KGYR_GX_UP = 15, KGYR_CLAMP = 16, KGYR_CP_STATE = 17,
	KGYR_HW = 18, KGYR_SQE_IMAGE = 19, KGYR_PROGRAM = 20, KGYR_SQE = 21, KGYR_INIT = 22, KGYR_SECURE = 23,
	KGYR_FINAL = 24, KGYR_DEAD = 25, KGYR_GATE = 26, KGYR_RSC_SLEEP = 27
};
/* the CX side snapshots */
enum { KGY_CX_OFF = 0, KGY_CX_FW = 1, KGY_CX_HFI = 2, KGY_CX_UP = 3, KGY_CX_CP = 4, KGY_CX_END = 5 };
/* the GX side (CP) samples */
enum { KGY_S_PROGRAMMED = 0, KGY_S_STARTED = 1, KGY_S_INIT = 2, KGY_S_SECURE = 3, KGY_S_END = 4 };

/* one HFI message: what went out, what came back */
struct kebab_gpu_cycle_message {
	uint32_t header, size, response_header, response_request;
	uint32_t response_error, response_word3, cmd_before, cmd_after;
	uint32_t response_before, response_after, polls, acked;
	uint64_t ack_us, reserved;
};

struct kebab_gpu_cycle_detail {
	uint32_t magic, schema, bytes, result;
	uint32_t phase, reason, error, touched;
	uint32_t quarantined, gx_refused, gx_reads, gx_writes;
	uint32_t cx_reads, cx_writes, shared_reads, shared_writes;
	/* the HFI queues before the GMU starts: read and write indices of queues 0..2 */
	uint32_t q_read[3], q_write[3], debug_read_written, table_checked;
	/* the TCMs */
	uint32_t tcm_written, tcm_checked, tcm_mismatches, tcm_first_bad;
	uint32_t tcm_crc, tcm_bad_value, general7_before, general7_after;
	/* the GMU interrupt, the RSC */
	uint32_t irq_result, owner_error, rscc_ack_before, rscc_ack;
	uint32_t rscc_polls, seq_busy, seq_polls, rscc_req_after;
	/* the init table, the CM3, the HFI control */
	uint32_t fw_init_zero, pwr_cfg_before, pwr_cfg_after, hfi_status_held;
	uint32_t fw_init_result, fw_init_polls, hfi_status_fw, hfi_status;
	uint32_t hfi_polls, sequence_next, returned_version, cm3_after;
	/* OOB GPU_SET and GX up */
	uint32_t oob_info_before, oob_info_ack, oob_polls, oob_info_after;
	uint32_t up_gdscr, up_cfg, up_misc, up_sptprac;
	/* GPUCP's register table */
	uint32_t gbif_before, rbbm_gbif_before, gbif_cleared, hw_writes;
	uint32_t spt_before, spt_after, clock_cntl_after, sqe_image_ok;
	uint32_t raw_before[22];
	/* the RSC put to sleep at the end of the power-off (schema 2; 1 had 22 unused words here), and
	 * RSC_STATUS0 after its wake */
	uint32_t rsc_status_before, sleep_req_before, rsc_status_asleep, sleep_polls;
	uint32_t sleep_ack, sleep_req_after, rsc_status_after, rsc_status_awake;
	uint32_t sleep_reserved[14];
	/* the ring */
	uint32_t rb_cntl, sqe_base, rptr_programmed, rptr_again;
	uint32_t wptr_programmed, sqe_started, init_sequence, init_end;
	uint32_t init_polls, zap_at, zap_end, zap_value;
	uint32_t zap_slot_before, zap_slot, zap_polls, final_error;
	uint32_t init[KEBAB_GPU_RECOVER_INIT_WORDS];
	uint32_t zap[KEBAB_GPU_CYCLE_ZAP_WORDS], dead_polls, dead_after, dead_wait_word;
	uint32_t stray, end_fence, end_wptr, reserved;
	uint64_t epoch, elapsed_us, down_us, off_us;
	uint64_t tcm_us, rscc_us, fw_init_us, hfi_init_us;
	uint64_t oob_us, hw_us, init_us, zap_us;
	uint64_t up_us, final_us, gic_delivered, sleep_us;
	struct kebab_gpu_cycle_message message[KEBAB_GPU_CYCLE_MESSAGES];
	struct kebab_gpu_gxoff_cx cx[KEBAB_GPU_CYCLE_CX];       /* off, fw, hfi, up, cp, end */
	struct kebab_gpu_irq_sample sample[5];                  /* programmed, started, init, secure, end */
};

struct kebab_gpu_cycle_observation {
	struct kebab_gpu_gxoff_observation down;    /* the power-off: KGF1 (hang round), KGR1, KGX1 */
	struct kebab_gpu_fence_observation final;   /* GPUFENCE's whole work after the power-on (KGF1) */
	struct kebab_gpu_cycle_detail detail;       /* KGY1 */
};

/* The GMU side this command borrows from its owners in KebabFramebuffer.cpp: the GMU interrupt's
 * owner (mask, re-arm) and the GMU backing's (the TCM image's words, the HFI shared memory) */
struct kebab_gpu_cycle_gmu {
	int (*irq_mask)(void);
	int (*irq_rearm)(void);
	int (*tcm_word)(uint32_t ordinal, uint32_t *offset, uint32_t *value);
	int (*hfi_read)(uint32_t offset, uint32_t *value);
	int (*hfi_write)(uint32_t offset, uint32_t value);
	int (*hfi_barrier)(void);
};

#ifdef __cplusplus
static_assert(sizeof(struct kebab_gpu_cycle_message) == 64, "CAP57 message");
static_assert(sizeof(struct kebab_gpu_cycle_detail) == 2176, "CAP57 detail");
static_assert(sizeof(struct kebab_gpu_cycle_observation) == 8896, "CAP57 schema1 bytes");
extern "C" {
#endif
int kebab_a650_gpu_cycle_prepare(const struct kebab_gpu_cycle_gmu *gmu);
int kebab_a650_gpu_cycle_snapshot(struct kebab_gpu_cycle_observation *out);
#ifdef __cplusplus
}
#endif
#endif /* KEBAB_GPU_CYCLE_H */
''',
    'iokit/Kernel/arm/KebabNativeA650Cycle.h': r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_NATIVE_A650_CYCLE_H
#define KEBAB_NATIVE_A650_CYCLE_H
/*
 * kebab 0063: stage 2 step 7, second attempt: a full power cycle of a hung GPU (console GPUCYCLE, once
 * per boot, after GPUFAST; GPUGXOFF, GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG and GPUCLIENT must not
 * have run). Included in KebabGpuFirstAttachNative.cpp after KebabNativeA650GxOff.h, whose power-off
 * it runs first, with one change: RBBM_SW_RESET_CMD is not read back (run 89: it reads 0xdeafbead).
 *
 * Then the power-on, from the CM3 held in reset and GX off, in Linux's order (a6xx_gmu_resume(),
 * a6xx_gmu_fw_start(), a6xx_hfi_start(), a6xx_hw_init()) with stage 1's values:
 *   1. the state after the power-off: GX off and clamped, the CX side on, the CM3 held, nothing pending
 *      at the GMU, the RSC's acknowledge clear; the HFI queue table as stage 1 wrote it, queues 0 and 1
 *      empty (their read and write indices equal), queue 2's read index set to its write index if not
 *      (KGSL's rule; the CPU owns that index); then the RSC put to sleep as Linux's a6xx_rpmh_stop()
 *      (RSCC_CONTROL_REQ 1, RSC_STATUS0 bit 16 within 10 ms, REQ 0 whatever the wait gave). 0062 follows
 *      a6xx_gmu_force_off(), which leaves the RSC awake, but Linux's a6xx_gmu_stop() then drops the
 *      GMU's CX domain; ours stays on, and run 90's wake was never acknowledged without this sleep;
 *   2. the GMU's TCMs written again from the image the GMU backing holds (stage 1's 8,192 words, a
 *      barrier every 64), then read back and compared; the CM3 held throughout;
 *   3. GENERAL_7 1 (register retention) if it is not; the GMU interrupt re-armed by its owner, as stage
 *      1 armed it with the CM3 held (SPI 336/337 on, the fault bits unmasked at the GMU);
 *   4. the RSC woken: RSCC_CONTROL_REQ 2, its acknowledge, RSCC SEQ_BUSY 0, REQ 0;
 *   5. stage 1's init table (14 stores), RPMH_CTRL's vote bits, PWR_COL_CP_RESP 0, CM3_SYSRESET 0,
 *      CM3_FW_INIT_RESULT 0x100, HFI_CTRL_INIT 1 and HFI_CTRL_STATUS bit 0 (stale since stage 1, so
 *      only the messages prove the queues);
 *   6. stage 1's five HFI messages (sequence 6 to 10), each answered for its own header with no error
 *      (FW_VERSION's answer must be 0x20010008);
 *   7. OOB GPU_SET (stage 1's: HOST2GMU bit 30, its acknowledge, cleared; the request is kept), and the
 *      GMU powers GX up: SPTPRAC on, CFG_GDSCR POWER_UP_COMPLETE, GX_GDSCR's power-on status (its
 *      SW_COLLAPSE bit recorded only: Linux leaves it set from the power-off, and stage 1's OOB never
 *      checked it). The CPU never writes GX_GDSCR or the clamp on the way up (Linux's
 *      gdsc_gx_do_nothing_enable()): if the clamp is still on when GX is up, this stops before any GX
 *      access;
 *   8. the GX side as at stage 1's GPUCP: RBBM idle, the interrupt mask 0, the SQE stopped, the ring
 *      pointers 0, no fault, TSB 0; GBIF_HALT and RBBM_GBIF_HALT cleared if not 0 (Linux, "in case GX
 *      was not collapsed"); the SQE image in GPU memory still stage 1's copy;
 *   9. GPUCP's register table: the prefix, the SP clock off, HWCG, the SP clock on, RBBM_CLOCK_CNTL,
 *      the rest, the SQE and ring registers (143 stores, each the table's next); CP_SQE_CNTL 1;
 *  10. the ring all CP_NOPs, CP_ME_INIT (GPUCP's words) and a fence at word 0, CP_RB_WPTR 16, the fence
 *      awaited; then CP_SET_SECURE_MODE 0 and a fence to its own slot (0x500), CP_RB_WPTR 25 (the
 *      zap shader TrustZone loaded at boot runs again, as Linux after its first load);
 *  11. GPUFENCE's whole work (10,000 fences) from there with GPUFAST's gates, then 0061's check that the
 *      hang round's abandoned wait stays dead once its word is written.
 *
 * Every GMU, GPU CC and GPU store is allow-listed (register and value); GX is read or written only
 * once the GMU shows it up and through a gate on every access (GX_GDSCR, CFG_GDSCR, the clamp,
 * SPTPRAC, CX, nothing pending at the GMU). Until the CP runs again the owners are checked in memory
 * before each store; from CP_SQE_CNTL 1 on, the CP owner's full gate. Polling only for the GMU's
 * answers (as stage 1). A failure once the GPU was touched quarantines (the owner,
 * kebab_rpmh_gpu_cp_cycle()); a GPU that came back is left running, not quarantined.
 */
#include <kern/kebab_gpu_cycle.h>
#include <kern/KebabGmuHfiInitTables.h>

enum : uint32_t {
    /* GMU, bytes from 0x3d6a000 */
    KGY_SPT_CLOCK = 0x200u, KGY_ITCM = 0x3000u, KGY_DTCM = 0x7000u, KGY_TCM_END = 0xb000u,
    KGY_FW_INIT = 0x14070u, KGY_PWR_CFG = 0x143a0u, KGY_CP_RESP = 0x14404u, KGY_HFI_CTRL = 0x14618u,
    KGY_G2H_CLR = 0x14644u, KGY_H2G_SET = 0x14650u, KGY_GENERAL_7 = 0x14730u,
    /* bits, values */
    KGY_UP_COMPLETE = 1u << 16, KGY_OOB_SET = 1u << 30, KGY_OOB_ACK = 1u << 31, KGY_RPMH_VOTES = 0xf11u,
    KGY_RSC_ASLEEP = 1u << 16,      /* RSC_STATUS0: the sleep done (Linux's a6xx_rpmh_stop()) */
    KGY_HFI_VERSION = 0x20010008u, KGY_TCM_WORDS = 8192u, KGY_STEP_US = 100u,
    KGY_INIT_AT = 0, KGY_INIT_END = KEBAB_GPU_RECOVER_INIT_WORDS,
    KGY_ZAP_AT = KGY_INIT_END, KGY_ZAP_END = KGY_INIT_END + KEBAB_GPU_CYCLE_ZAP_WORDS,
};
static_assert(KGY_ZAP_END < KEBAB_GPU_FENCE_RING, "the ring");

/* Stage 1's init table (KebabGmuBootStartFirmwareWithBandwidth()), in its order */
static const uint32_t kgy_init_table[14][2] = {
    {0x143c4u, 1}, {0x143c0u, 1}, {KGY_FW_INIT, 0}, {0x14004u, 2}, {0x14614u, 0x60001000u}, {0x14610u, 1},
    {0x24c44u, 0x802800a0u}, {0x140b4u, 0x4052u}, {0x14608u, 0x06050200u}, {0x14400u, 0x60006000u},
    {0x1303cu, 1}, {0x13000u, 1}, {0x13004u, 1}, {0x14300u, 0x09c40400u},
};
/* Stage 1's five HFI messages: FW_VERSION (the bring-up probe), then KebabGmuHfiInitialize()'s four */
static const uint32_t kgy_version[2] = {(2u << 8) | 1u, 0x20000000u};
static const struct {
    const uint32_t *words;
    uint32_t size;
} kgy_messages[KEBAB_GPU_CYCLE_MESSAGES] = {
    {kgy_version, 2}, {KHIPERF, 59}, {KHIBW, 160}, {KHICOREFWSTART, 2}, {KHIDCVS, 4},
};

extern "C" int kebab_rpmh_gpu_cp_cycle(KebabA650CpOwnerToken *, uint32_t *);

static kebab_gpu_cycle_observation *kgy_observation;
static uint32_t kgy_once;
static int kgy_result = EAGAIN;
static const kebab_gpu_cycle_gmu *kgy_gmu;
static KCPReg kgy_hw[KEBAB_GPU_CYCLE_HW];   /* GPUCP's stores in order: each store must be the next */
static uint32_t kgy_hw_next, kgy_window;    /* kgy_window: the table runs (the SP clock may read off) */

/* GPUCP's register table as stage 1's KebabA650CpFirstExecution() stores it */
static void
KGYHwBuild(void)
{
    uint32_t n = 0;
    for (const auto &r : KCPHwPrefix) {
        kgy_hw[n++] = r;
    }
    for (const auto &r : KCPHwcg) {
        kgy_hw[n++] = r;
    }
    kgy_hw[n++] = {KCP_RBBM_CLOCK_CNTL, 0x8aa8aa82u};
    for (const auto &r : KCPHwPostClock) {
        kgy_hw[n++] = r;
    }
    const KCPReg tail[] = {{KCP_CP_SQE_INSTR_BASE, KCP_SQE_IOVA}, {KCP_CP_SQE_INSTR_BASE + 1, 0},
        {KCP_CP_RB_BASE, KCP_RING_IOVA}, {KCP_CP_RB_BASE + 1, 0}, {KCP_CP_RB_CNTL, 0x209},
        {KCP_CP_RB_RPTR_ADDR, KCP_FENCE_IOVA}, {KCP_CP_RB_RPTR_ADDR + 1, 0}, {KCP_CP_SCRATCH2, 0}};
    for (const auto &r : tail) {
        kgy_hw[n++] = r;
    }
    kgy_hw_next = 0;
}
static_assert(sizeof(KCPHwPrefix) / sizeof(KCPReg) + sizeof(KCPHwcg) / sizeof(KCPReg) + 1 +
    sizeof(KCPHwPostClock) / sizeof(KCPReg) + 8 == KEBAB_GPU_CYCLE_HW, "GPUCP's table");

/* GMU and GPU CC stores (the TCM apart): register and value. before: the value read just before, for
 * the two read-modify-writes (RPMH_CTRL's vote bits; the SP clock's bit 0 only, under the GX gate). */
static bool
KGYGmuStoreAllowed(uint32_t off, uint32_t value, uint32_t before)
{
    for (const auto &e : kgy_init_table) {
        if (off == e[0] && value == e[1]) {
            return true;
        }
    }
    return (off == KGY_GENERAL_7 && value == 1) || (off == KGX_RSCC_REQ && value <= 2) ||
        (off == KGY_PWR_CFG && value == (before | KGY_RPMH_VOTES)) || (off == KGY_CP_RESP && !value) ||
        (off == KGX_CM3_SYSRESET && !value) || (off == KGY_HFI_CTRL && value == 1) ||
        (off == KGY_H2G_SET && (value == 1 || value == KGY_OOB_SET)) ||
        (off == KGY_G2H_CLR && (value == 1 || value == KGY_OOB_ACK)) ||
        (off == KGY_SPT_CLOCK && !((value ^ before) & ~1u));
}

/* CX reads: 0062's, the init registers, the TCMs (the check) */
static bool
KGYCxReadAllowed(unsigned space, uint32_t off)
{
    return KGXCxReadAllowed(space, off) || (space == KGX_GMU && (off == KGY_FW_INIT || off == KGY_PWR_CFG ||
        off == KGY_GENERAL_7 || (off >= KGY_ITCM && off < KGY_TCM_END && !(off & 3u))));
}

/* GX reads: stage 1's snapshot, TSB base, RBBM_CLOCK_CNTL, the GBIF acknowledges */
static bool
KGYGxReadAllowed(uint32_t word)
{
    static const uint32_t words[] = {KCP_RBBM_STATUS, KCP_RBBM_STATUS3, KCP_RBBM_INT_0_STATUS, KCP_RBBM_INT_0_MASK,
        KCP_CP_SQE_CNTL, KCP_CP_RB_RPTR, KCP_CP_RB_WPTR, KCP_CP_HW_FAULT, KCP_CP_INTERRUPT_STATUS,
        KCP_CP_PROTECT_STATUS, KCP_CP_SQE_INSTR_BASE, KCP_CP_SQE_INSTR_BASE + 1, KCP_CP_APRIV_CNTL, KCP_CP_RB_CNTL,
        KCP_CP_RB_BASE, KCP_CP_RB_BASE + 1, KCP_CP_RB_RPTR_ADDR, KCP_CP_RB_RPTR_ADDR + 1, KCP_GBIF_HALT,
        KCP_RBBM_GBIF_HALT, KCP_RBBM_SECVID_TSB_CNTL, KCP_RBBM_SECVID_TSB_TRUSTED_SIZE,
        KCP_RBBM_SECVID_TSB_TRUSTED_BASE, KCP_RBBM_SECVID_TSB_TRUSTED_BASE + 1, KCP_RBBM_CLOCK_CNTL,
        KGX_RBBM_GBIF_HALT_ACK, KGX_GBIF_HALT_ACK};
    for (const auto w : words) {
        if (w == word) {
            return true;
        }
    }
    return false;
}

#ifndef KGY_HOST
/* The owners, in memory, while the CP is down: the thread, the OOB owner's pins, the VM, the BO */
static int
KGYOwnerRaw(void)
{
    const int error = KFNativeWorker(NULL);
    return error ? error : kebab_a650_gpu_cp_context_ready_locked(&kho_native.owner);
}

/* A TCM word: no barrier of its own (one every 64, as stage 1) */
static void
KGYRawTcm(uint32_t off, uint32_t value)
{
    *(volatile uint32_t *)(kho_native.base + off) = value;
}

static void
KGYBarrier(void)
{
    KCPNativeBarrier(&kcp_native);
}

static uint64_t
KGYNow(void)
{
    return mach_absolute_time();
}

/* The CP's own registers once the SQE runs: 0061's allow-list, the CP owner's full gate */
static int
KGYRawCpWrite(uint32_t word, uint32_t value)
{
    const int error = KCPNativeGate(&kcp_native);
    if (error) {
        return error;
    }
    *(volatile uint32_t *)(kcp_native.base + word * 4) = value;
    KCPNativeBarrier(&kcp_native);
    return 0;
}

/* Stage 1's SQE copy (KCPNativePrepareCpu()), still in GPU memory */
static int
KGYSqeImage(void)
{
    const auto *b = &kvg_engine.backing;
    if (!kcp_native.firmware || kcp_native.firmware_verified != 1 || !b->region[2].cpu || !b->region[3].cpu) {
        return 95;
    }
    return memcmp((const void *)b->region[2].cpu, kcp_native.firmware + 4, 16384) ||
           memcmp((const void *)b->region[3].cpu, kcp_native.firmware + 4 + 16384, 31960 - 16384) ? EIO : 0;
}
#endif

static int
KGYFail(kebab_gpu_cycle_detail *d, uint32_t reason, int error)
{
    if (!d->reason) {
        d->reason = reason;
        d->error = (uint32_t)error;
    }
    return error;
}

/* Stage 1's CRC of the TCM words (KebabGmuBootCrcWord()) */
static uint32_t
KGYCrcWord(uint32_t crc, uint32_t word)
{
    for (unsigned b = 0; b < 4; ++b) {
        crc ^= (word >> (8 * b)) & 255u;
        for (unsigned k = 0; k < 8; ++k) {
            crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xedb88320u);
        }
    }
    return crc;
}

static uint64_t
KGYUs(uint64_t begin)
{
    return KGFNs(begin, KGYNow()) / 1000;
}

static int
KGYOwner(kebab_gpu_cycle_detail *d)
{
    const int error = KGYOwnerRaw();
    if (error && !d->owner_error) {
        d->owner_error = (uint32_t)error;
    }
    return error;
}

static int
KGYCxRead(kebab_gpu_cycle_detail *d, unsigned space, uint32_t off, uint32_t *out)
{
    if (!KGYCxReadAllowed(space, off)) {
        return EINVAL;
    }
    const int error = KGXRawCx(space, off, out);
    if (!error) {
        ++d->cx_reads;
    }
    return error;
}

/* A GMU store: allow-listed, the owners checked first */
static int
KGYGmuStore(kebab_gpu_cycle_detail *d, uint32_t off, uint32_t value, uint32_t before = 0)
{
    if (off == KGY_SPT_CLOCK || !KGYGmuStoreAllowed(off, value, before)) {
        return EINVAL;
    }
    int error = KGYOwner(d);
    if (!error) {
        error = KGXRawCxStore(KGX_GMU, off, value);
    }
    if (!error) {
        ++d->cx_writes;
    }
    return error;
}

/* The CX side, as 0062's KGXCx() */
static void
KGYCx(kebab_gpu_cycle_detail *d, unsigned n, uint64_t begin)
{
    auto *c = &d->cx[n];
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
        const int error = KGYCxRead(d, r.space, r.off, r.out);
        if (error && !c->error) {
            c->error = (uint32_t)error;
        } else if (!error) {
            ++c->reads;
        }
    }
    c->valid = !c->error;
    c->at_us = KGYUs(begin);
}

/* The GMU's faults, at every poll (stage 1's KebabGmuBootPoll() and KHIGate()) */
static int
KGYGmuFaults(kebab_gpu_cycle_detail *d, uint32_t *info)
{
    uint32_t ao = 0;
    int error = KGYCxRead(d, KGX_GMU, KGX_AO_STATUS, &ao);
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_G2H_INFO, info);
    }
    return error ? error : ((ao & 0x29u) || (*info & 0x8000u)) ? EIO : 0;
}

/* Read until (value & mask) == want, the GMU's faults read at each step; 100 us steps */
static int
KGYPoll(kebab_gpu_cycle_detail *d, unsigned space, uint32_t off, uint32_t mask, uint32_t want, uint32_t limit_us,
    uint32_t *last, uint32_t *polls, uint64_t *us)
{
    const uint64_t begin = KGYNow();
    int error;
    for (*polls = 0;;) {
        uint32_t info = 0;
        error = KGYGmuFaults(d, &info);
        if (!error) {
            error = KGYCxRead(d, space, off, last);
        }
        ++*polls;
        if (error || (*last & mask) == want) {
            break;
        }
        if (KGFNs(begin, KGYNow()) >= (uint64_t)limit_us * NSEC_PER_USEC) {
            error = ETIMEDOUT;
            break;
        }
        IODelay(KGY_STEP_US);
    }
    *us = KGYUs(begin);
    return error;
}

/* GX up and nothing pending: before every GX access. While GPUCP's table runs the SP clock may read
 * off (stage 1's KCP_HW_INIT exception in kebab_a650_gpu_cp_power_ready_locked()). GX_GDSCR's
 * SW_COLLAPSE is not a power status (see 7. above). */
static int
KGYGxGate(kebab_gpu_cycle_detail *d)
{
    uint32_t gdscr = 0, cfg = 0, misc = 0, cx = 0, sp = 0, ao = 0, info = 0;
    int error = KGYOwner(d);
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_GDSCR, &gdscr);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_CFG, &cfg);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_MISC, &misc);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_CX_GDSCR, &cx);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_SPTPRAC, &sp);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_AO_STATUS, &ao);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_G2H_INFO, &info);
    }
    if (error) {
        return error;
    }
    if (!(gdscr & KGX_PWR_ON) || !(cfg & KGY_UP_COMPLETE) || (misc & 1u) ||
        !(cx & KGX_PWR_ON) || (sp & 0x40u) || ((sp & 0x80u) && !kgy_window) || (ao & 0x29u) || info) {
        ++d->gx_refused;
        return 95;
    }
    return 0;
}

static int
KGYGxRead(kebab_gpu_cycle_detail *d, uint32_t word, uint32_t *out)
{
    if (!KGYGxReadAllowed(word)) {
        return EINVAL;
    }
    int error = KGYGxGate(d);
    if (!error) {
        error = KGXRawGpu(word, out);
    }
    if (!error) {
        ++d->gx_reads;
    }
    return error;
}

/* GPUCP's table: each store must be the table's next */
static int
KGYHwStore(kebab_gpu_cycle_detail *d, uint32_t word, uint32_t value)
{
    if (kgy_hw_next >= KEBAB_GPU_CYCLE_HW || kgy_hw[kgy_hw_next].word != word || kgy_hw[kgy_hw_next].value != value) {
        return EINVAL;
    }
    int error = KGYGxGate(d);
    if (!error) {
        error = KGXRawGpuStore(word, value);
    }
    if (!error) {
        ++kgy_hw_next;
        ++d->hw_writes;
        ++d->gx_writes;
    }
    return error;
}

static int
KGYHwRun(kebab_gpu_cycle_detail *d, uint32_t count)
{
    for (uint32_t n = 0; n < count; ++n) {
        if (kgy_hw_next >= KEBAB_GPU_CYCLE_HW) {
            return EINVAL;
        }
        const int error = KGYHwStore(d, kgy_hw[kgy_hw_next].word, kgy_hw[kgy_hw_next].value);
        if (error) {
            return error;
        }
    }
    return 0;
}

/* GBIF_HALT or RBBM_GBIF_HALT to 0 (Linux's a6xx_hw_init(), only if not 0 already) */
static int
KGYGbifClear(kebab_gpu_cycle_detail *d, uint32_t word)
{
    if (word != KCP_GBIF_HALT && word != KCP_RBBM_GBIF_HALT) {
        return EINVAL;
    }
    int error = KGYGxGate(d);
    if (!error) {
        error = KGXRawGpuStore(word, 0);
    }
    if (!error) {
        ++d->gx_writes;
    }
    return error;
}

/* The SP clock control (GMU 0x200, in GX): bit 0 only, through the GX gate */
static int
KGYSptRead(kebab_gpu_cycle_detail *d, uint32_t *out)
{
    int error = KGYGxGate(d);
    if (!error) {
        error = KGXRawCx(KGX_GMU, KGY_SPT_CLOCK, out);
    }
    if (!error) {
        ++d->gx_reads;
    }
    return error;
}

static int
KGYSptStore(kebab_gpu_cycle_detail *d, uint32_t before, uint32_t value)
{
    if (!KGYGmuStoreAllowed(KGY_SPT_CLOCK, value, before)) {
        return EINVAL;
    }
    int error = KGYGxGate(d);
    if (!error) {
        error = KGXRawCxStore(KGX_GMU, KGY_SPT_CLOCK, value);
    }
    if (!error) {
        ++d->gx_writes;
    }
    return error;
}

/* The CP's registers once the SQE may run: 0061's allow-list (GPUCP's values) */
static int
KGYCpWrite(kebab_gpu_cycle_detail *d, uint32_t word, uint32_t value)
{
    if (!KGRWriteAllowed(word, value)) {
        return EINVAL;
    }
    const int error = KGYRawCpWrite(word, value);
    if (!error) {
        ++d->gx_writes;
    }
    return error;
}

/* HFI shared memory through the GMU backing's owner */
static int
KGYShared(kebab_gpu_cycle_detail *d, uint32_t off, uint32_t *out)
{
    const int error = kgy_gmu->hfi_read(off, out);
    if (!error) {
        ++d->shared_reads;
    }
    return error;
}

static int
KGYSharedStore(kebab_gpu_cycle_detail *d, uint32_t off, uint32_t value)
{
    const int error = kgy_gmu->hfi_write(off, value);
    if (!error) {
        ++d->shared_writes;
    }
    return error;
}

/* Stage 1's queue table (KHITable()) */
static int
KGYTable(kebab_gpu_cycle_detail *d)
{
    static const uint32_t head[6] = {0, 54, 6, 12, 4, 4}, types[4] = {0xa00, 0xa01, 0x2802, 0x1403};
    uint32_t v = 0;
    for (unsigned n = 0; n < 6; ++n) {
        const int error = KGYShared(d, n * 4, &v);
        if (error) {
            return error;
        }
        if (v != head[n]) {
            return EIO;
        }
    }
    for (unsigned q = 0; q < 4; ++q) {
        const uint32_t want[5] = {q < 3 ? 1u : 0u, 0x60001000u + 224 + 4096 * q, types[q], 1024, 0};
        for (unsigned n = 0; n < 5; ++n) {
            const int error = KGYShared(d, 24 + 48 * q + 4 * n, &v);
            if (error) {
                return error;
            }
            if (v != want[n]) {
                return EIO;
            }
        }
    }
    ++d->table_checked;
    return 0;
}

/* Queues 0..2's read and write indices (offsets 64 + 48q and 68 + 48q); 0 and 1 aligned (stage 1's
 * KHIIndices()) */
static int
KGYIndices(kebab_gpu_cycle_detail *d, uint32_t *rd, uint32_t *wr)
{
    for (unsigned q = 0; q < 3; ++q) {
        int error = KGYShared(d, 64 + 48 * q, &rd[q]);
        if (!error) {
            error = KGYShared(d, 68 + 48 * q, &wr[q]);
        }
        if (error) {
            return error;
        }
        if ((q < 2 && ((rd[q] | wr[q]) & 3u)) || rd[q] >= 1024 || wr[q] >= 1024) {
            return EIO;
        }
    }
    return 0;
}

/* Stage 1's gate for each HFI step (KHIGate()): no fault, no side or debug interrupt pending */
static int
KGYHfiGate(kebab_gpu_cycle_detail *d, uint32_t *info)
{
    int error = KGYOwner(d);
    if (!error) {
        error = KGYGmuFaults(d, info);
    }
    return error ? error : (*info & 6u) ? EIO : 0;
}

/* One message, as stage 1's KHISend(): written behind the write index, the index, the doorbell; the
 * answer awaited (MSGQ, 5 ms), read, checked, consumed (MSGQ cleared, the response read index) */
static int
KGYSend(kebab_gpu_cycle_detail *d, unsigned which)
{
    auto *m = &d->message[which];
    const uint32_t *words = kgy_messages[which].words, size = kgy_messages[which].size;
    uint32_t rd[3] = {}, wr[3] = {}, info = 0, v = 0, packet[19] = {};
    int error = KGYTable(d);
    if (!error) {
        error = KGYIndices(d, rd, wr);
    }
    if (!error && (rd[0] != wr[0] || rd[1] != wr[1])) {
        error = EBUSY;
    }
    if (!error) {
        error = KGYHfiGate(d, &info);
    }
    if (!error && (info & 1u)) {
        error = EBUSY;
    }
    const uint32_t padded = (size + 3) & ~3u, space = (rd[0] - wr[0] - 1) & 1023u;
    if (!error && (size > 160 || padded > space || d->sequence_next >= 4095)) {
        error = EBUSY;
    }
    if (error) {
        return error;
    }
    m->size = size;
    m->cmd_before = wr[0];
    m->response_before = rd[1];
    m->header = (d->sequence_next++ << 20) | words[0];
    uint32_t idx = wr[0];
    for (uint32_t n = 0; n < padded && !error; ++n) {
        error = KGYSharedStore(d, 224 + 4 * idx, n == 0 ? m->header : n < size ? words[n] : 0xfafafafau);
        idx = (idx + 1) & 1023u;
    }
    if (!error) {
        error = kgy_gmu->hfi_barrier();
    }
    uint32_t again[3] = {}, again_w[3] = {};
    if (!error) {
        error = KGYIndices(d, again, again_w);
    }
    if (!error && (again[0] != wr[0] || again_w[0] != wr[0] || again[1] != rd[1] || again_w[1] != rd[1])) {
        error = EBUSY;
    }
    if (!error) {
        error = KGYHfiGate(d, &info);
    }
    if (!error && (info & 1u)) {
        error = EBUSY;
    }
    if (!error) {
        error = KGYSharedStore(d, 68, idx);
    }
    if (!error) {
        error = kgy_gmu->hfi_barrier();
    }
    if (!error) {
        error = KGYGmuStore(d, KGY_H2G_SET, 1);
    }
    if (error) {
        return error;
    }
    const uint64_t begin = KGYNow();
    for (m->polls = 0;;) {
        error = KGYHfiGate(d, &info);
        ++m->polls;
        if (error || (info & 1u)) {
            break;
        }
        if (KGFNs(begin, KGYNow()) >= (uint64_t)KEBAB_GPU_CYCLE_HFI_US * NSEC_PER_USEC) {
            error = ETIMEDOUT;
            break;
        }
        IODelay(KGY_STEP_US);
    }
    m->ack_us = KGYUs(begin);
    if (!error) {
        error = kgy_gmu->hfi_barrier();
    }
    if (!error) {
        error = KGYIndices(d, rd, wr);
    }
    if (error) {
        return error;
    }
    m->cmd_after = rd[0];
    if (rd[0] != idx || wr[0] != idx) {
        return EIO;
    }
    const uint32_t used = (wr[1] - rd[1]) & 1023u;
    error = KGYShared(d, 224 + 4096 + 4 * rd[1], &v);
    if (error) {
        return error;
    }
    m->response_header = v;
    const uint32_t len = (v >> 8) & 255u, rounded = (len + 3) & ~3u;
    if (len < (which ? 3u : 4u) || len > 19 || ((v >> 16) & 15u) != 1 || (which ? used != rounded : used < rounded)) {
        return EIO;
    }
    idx = rd[1];
    for (uint32_t n = 0; n < len; ++n) {
        error = KGYShared(d, 224 + 4096 + 4 * idx, &packet[n]);
        if (error) {
            return error;
        }
        idx = (idx + 1) & 1023u;
    }
    m->response_request = packet[1];
    m->response_error = packet[2];
    m->response_word3 = packet[3];
    if (!which) {
        d->returned_version = packet[3];
    }
    if (packet[1] != m->header || packet[2] || (!which && packet[3] != KGY_HFI_VERSION)) {
        return EIO;
    }
    idx = ((idx + 3) & ~3u) & 1023u;
    error = KGYGmuStore(d, KGY_G2H_CLR, 1);
    if (!error) {
        error = KGYSharedStore(d, 112, idx);
    }
    if (!error) {
        error = kgy_gmu->hfi_barrier();
    }
    if (!error) {
        error = KGYHfiGate(d, &info);
    }
    if (error) {
        return error;
    }
    m->response_after = idx;
    m->acked = 1;
    return 0;
}

/* The RSC put to sleep, as Linux's a6xx_rpmh_stop(): no request pending, RSCC_CONTROL_REQ 1,
 * RSC_STATUS0 bit 16, then REQ 0 whatever the wait gave (Linux's order) */
static int
KGYSleep(kebab_gpu_cycle_detail *d)
{
    const uint64_t begin = KGYNow();
    uint64_t us = 0;
    int error = KGYCxRead(d, KGX_RSCC, KGX_RSC_STATUS0, &d->rsc_status_before);
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_RSCC_REQ, &d->sleep_req_before);
    }
    if (!error && d->sleep_req_before) {
        error = EIO;
    }
    if (!error) {
        error = KGYGmuStore(d, KGX_RSCC_REQ, 1);
        if (!error) {
            error = KGYPoll(d, KGX_RSCC, KGX_RSC_STATUS0, KGY_RSC_ASLEEP, KGY_RSC_ASLEEP, KEBAB_GPU_CYCLE_GMU_US,
                &d->rsc_status_asleep, &d->sleep_polls, &us);
            if (!error) {
                error = KGYCxRead(d, KGX_GMU, KGX_RSCC_ACK, &d->sleep_ack);     /* recorded only */
            }
            const int stored = KGYGmuStore(d, KGX_RSCC_REQ, 0);
            error = error ? error : stored;
        }
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_RSCC_REQ, &d->sleep_req_after);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_RSCC, KGX_RSC_STATUS0, &d->rsc_status_after);
    }
    if (!error && d->sleep_req_after) {
        error = EIO;
    }
    d->sleep_us = KGYUs(begin);
    return error;
}

/* 1. After the power-off: GX off and clamped, CX on, the CM3 held, nothing pending, the RSC's
 * acknowledge clear; the queue table, queues 0 and 1 empty, queue 2 caught up; the RSC put to sleep */
static int
KGYOff(kebab_gpu_cycle_detail *d, uint64_t begin)
{
    KGYCx(d, KGY_CX_OFF, begin);
    const auto &c = d->cx[KGY_CX_OFF];
    if (!c.valid || !(c.cm3_reset & 1u) || (c.gx_gdscr & KGX_PWR_ON) || !(c.gx_gdscr & KGX_SW_COLLAPSE) ||
        !(c.gx_cfg & KGX_DOWN_COMPLETE) || (c.sptprac & KGX_GX_OFF_BITS) != KGX_GX_OFF_BITS || !(c.gx_misc & 1u) ||
        !(c.cx_gdscr & KGX_PWR_ON) || c.g2h_info || c.ao_status || (c.rscc_ack & 2u)) {
        return KGYFail(d, KGYR_OFF, EIO);
    }
    d->rscc_ack_before = c.rscc_ack;
    int error = KGYTable(d);
    if (!error) {
        error = KGYIndices(d, d->q_read, d->q_write);
    }
    if (!error && (d->q_read[0] != d->q_write[0] || d->q_read[1] != d->q_write[1])) {
        error = EBUSY;
    }
    if (!error && d->q_read[2] != d->q_write[2]) {
        error = (d->q_write[2] & 3u) ? EIO : KGYSharedStore(d, 160, d->q_write[2]);
        d->debug_read_written = !error;
    }
    if (!error) {
        error = kgy_gmu->hfi_barrier();
    }
    if (error) {
        return KGYFail(d, KGYR_QUEUES, error);
    }
    error = KGYSleep(d);
    if (error) {
        return KGYFail(d, KGYR_RSC_SLEEP, error);
    }
    d->phase = KGY_OFF;
    return 0;
}

/* 2. The TCMs: stage 1's words written with the CM3 held (a barrier every 64), then read back */
static int
KGYTcm(kebab_gpu_cycle_detail *d)
{
    const uint64_t begin = KGYNow();
    uint32_t v = 0;
    int error = KGYCxRead(d, KGX_GMU, KGX_CM3_SYSRESET, &v);
    if (!error && !(v & 1u)) {
        error = EIO;
    }
    for (uint32_t n = 0; !error && n < KGY_TCM_WORDS; ++n) {
        uint32_t off = 0, value = 0;
        if (!(n % 64)) {
            error = KGYOwner(d);
            if (!error && KGFNs(begin, KGYNow()) >= (uint64_t)KEBAB_GPU_CYCLE_TCM_US * NSEC_PER_USEC) {
                error = ETIMEDOUT;
            }
        }
        if (!error) {
            error = kgy_gmu->tcm_word(n, &off, &value);
        }
        if (!error && off != (n < 4096 ? KGY_ITCM + 4 * n : KGY_DTCM + 4 * (n - 4096))) {
            error = EINVAL;
        }
        if (error) {
            break;
        }
        KGYRawTcm(off, value);
        ++d->tcm_written;
        ++d->cx_writes;
        if (n % 64 == 63) {
            KGYBarrier();
        }
    }
    KGYBarrier();
    uint32_t crc = 0xffffffffu;
    for (uint32_t n = 0; !error && n < KGY_TCM_WORDS; ++n) {
        uint32_t off = 0, value = 0, back = 0;
        if (!(n % 64) && KGFNs(begin, KGYNow()) >= (uint64_t)KEBAB_GPU_CYCLE_TCM_US * NSEC_PER_USEC) {
            error = ETIMEDOUT;
        }
        if (!error) {
            error = kgy_gmu->tcm_word(n, &off, &value);
        }
        if (!error) {
            error = KGYCxRead(d, KGX_GMU, off, &back);
        }
        if (error) {
            break;
        }
        ++d->tcm_checked;
        crc = KGYCrcWord(crc, back);
        if (back != value && !d->tcm_mismatches++) {
            d->tcm_first_bad = n;
            d->tcm_bad_value = back;
        }
    }
    d->tcm_crc = ~crc;
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_CM3_SYSRESET, &v);
    }
    if (!error && (!(v & 1u) || d->tcm_mismatches)) {
        error = EIO;
    }
    d->tcm_us = KGYUs(begin);
    if (error) {
        return KGYFail(d, KGYR_TCM, error);
    }
    d->phase = KGY_TCM;
    return 0;
}

/* 3. Register retention, then the GMU interrupt re-armed by its owner (the CM3 still held) */
static int
KGYIrq(kebab_gpu_cycle_detail *d)
{
    int error = KGYCxRead(d, KGX_GMU, KGY_GENERAL_7, &d->general7_before);
    if (!error && d->general7_before != 1) {
        error = KGYGmuStore(d, KGY_GENERAL_7, 1);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGY_GENERAL_7, &d->general7_after);
    }
    if (!error && d->general7_after != 1) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_OWNER, error);
    }
    error = KGYOwner(d);
    if (!error) {
        error = kgy_gmu->irq_rearm();
        d->irq_result = (uint32_t)error;
    }
    if (error) {
        return KGYFail(d, KGYR_IRQ, error);
    }
    d->phase = KGY_IRQ;
    return 0;
}

/* 4.-5. The RSC woken, the init table, the CM3 released, the firmware's and the HFI's answers */
static int
KGYFirmware(kebab_gpu_cycle_detail *d, uint64_t begin)
{
    uint32_t v = 0;
    uint64_t us = 0;
    int error = KGYCxRead(d, KGX_GMU, KGX_CM3_SYSRESET, &v);
    if (!error && !(v & 1u)) {
        error = EIO;
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_RSCC_ACK, &v);
    }
    if (!error && (v & 2u)) {
        error = EIO;
    }
    if (!error) {
        error = KGYGmuStore(d, KGX_RSCC_REQ, 2);
    }
    if (!error) {
        error = KGYPoll(d, KGX_GMU, KGX_RSCC_ACK, 2, 2, KEBAB_GPU_CYCLE_GMU_US, &d->rscc_ack, &d->rscc_polls, &us);
        d->rscc_us = us;
    }
    if (!error) {
        error = KGYPoll(d, KGX_RSCC, KGX_SEQ_BUSY, UINT32_MAX, 0, KEBAB_GPU_CYCLE_GMU_US, &d->seq_busy, &d->seq_polls,
            &us);
        d->rscc_us += us;
    }
    if (!error) {
        error = KGYGmuStore(d, KGX_RSCC_REQ, 0);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_RSCC_REQ, &d->rscc_req_after);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_RSCC, KGX_RSC_STATUS0, &d->rsc_status_awake);
    }
    if (error) {
        return KGYFail(d, KGYR_RSC, error);
    }
    d->phase = KGY_RSC;

    for (const auto &e : kgy_init_table) {
        error = KGYGmuStore(d, e[0], e[1]);
        if (error) {
            break;
        }
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGY_FW_INIT, &v);
    }
    if (!error && v) {
        error = EIO;
    }
    d->fw_init_zero = !error;
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGY_PWR_CFG, &d->pwr_cfg_before);
    }
    if (!error) {
        error = KGYGmuStore(d, KGY_PWR_CFG, d->pwr_cfg_before | KGY_RPMH_VOTES, d->pwr_cfg_before);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGY_PWR_CFG, &d->pwr_cfg_after);
    }
    if (!error) {
        error = KGYGmuStore(d, KGY_CP_RESP, 0);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_HFI_STATUS, &d->hfi_status_held);
    }
    if (error) {
        return KGYFail(d, KGYR_TABLE, error);
    }

    /* the CM3 released: from here the GMU runs */
    error = KGYGmuStore(d, KGX_CM3_SYSRESET, 0);
    if (!error) {
        error = KGYPoll(d, KGX_GMU, KGY_FW_INIT, 0x1ffu, 0x100u, KEBAB_GPU_CYCLE_GMU_US, &d->fw_init_result,
            &d->fw_init_polls, &d->fw_init_us);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_CM3_SYSRESET, &d->cm3_after);
    }
    if (!error && (d->cm3_after & 1u)) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_FW_INIT, error);
    }
    d->phase = KGY_FW;
    KGYCx(d, KGY_CX_FW, begin);
    error = KGYCxRead(d, KGX_GMU, KGX_HFI_STATUS, &d->hfi_status_fw);
    if (!error) {
        error = KGYGmuStore(d, KGY_HFI_CTRL, 1);
    }
    if (!error) {
        error = KGYPoll(d, KGX_GMU, KGX_HFI_STATUS, 1, 1, KEBAB_GPU_CYCLE_GMU_US, &d->hfi_status, &d->hfi_polls,
            &d->hfi_init_us);
    }
    if (error) {
        return KGYFail(d, KGYR_HFI_INIT, error);
    }
    d->phase = KGY_HFI_INIT;
    return 0;
}

/* 6. Stage 1's five messages */
static int
KGYHfi(kebab_gpu_cycle_detail *d, uint64_t begin)
{
    d->sequence_next = KEBAB_GPU_CYCLE_HFI_FIRST;
    for (unsigned n = 0; n < KEBAB_GPU_CYCLE_MESSAGES; ++n) {
        const int error = KGYSend(d, n);
        if (error) {
            return KGYFail(d, KGYR_HFI, error);
        }
    }
    d->phase = KGY_HFI;
    KGYCx(d, KGY_CX_HFI, begin);
    return 0;
}

/* 7. OOB GPU_SET (stage 1's KebabA650GpuOobHold()): the GMU powers GX up. Then GX must show up (stage 1's
 * checks and GX_GDSCR's power-on status), the G2H mask unchanged, the clamp off. */
static int
KGYOob(kebab_gpu_cycle_detail *d, uint64_t begin)
{
    uint32_t mask = 0, mask_after = 0, sp = 0, cfg = 0, cx = 0;
    int error = KGYCxRead(d, KGX_GMU, KGX_G2H_MASK, &mask);
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_SPTPRAC, &sp);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_CFG, &cfg);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_CX_GDSCR, &cx);
    }
    if (!error) {
        error = KGYGmuFaults(d, &d->oob_info_before);
    }
    if (!error && (!(mask & KGY_OOB_ACK) || (sp & KGX_GX_OFF_BITS) != KGX_GX_OFF_BITS || !(cfg & KGX_DOWN_COMPLETE) ||
        !(cx & KGX_PWR_ON) || d->oob_info_before)) {
        error = EIO;
    }
    if (!error) {
        error = KGYGmuStore(d, KGY_H2G_SET, KGY_OOB_SET);
    }
    if (!error) {
        error = KGYPoll(d, KGX_GMU, KGX_G2H_INFO, KGY_OOB_ACK, KGY_OOB_ACK, KEBAB_GPU_CYCLE_OOB_US, &d->oob_info_ack,
            &d->oob_polls, &d->oob_us);
    }
    if (!error) {
        error = KGYGmuStore(d, KGY_G2H_CLR, KGY_OOB_ACK);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_G2H_INFO, &d->oob_info_after);
    }
    if (!error && d->oob_info_after) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_OOB, error);
    }
    error = KGYCxRead(d, KGX_CC, KGX_GX_GDSCR, &d->up_gdscr);
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_CFG, &d->up_cfg);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_G2H_MASK, &mask_after);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_CX_GDSCR, &cx);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_CC, KGX_GX_MISC, &d->up_misc);
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_SPTPRAC, &d->up_sptprac);
    }
    KGYCx(d, KGY_CX_UP, begin);
    if (!error && ((d->up_sptprac & KGX_GX_OFF_BITS) || !(d->up_cfg & KGY_UP_COMPLETE) ||
        !(d->up_gdscr & KGX_PWR_ON) || mask_after != mask || !(cx & KGX_PWR_ON))) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_GX_UP, error);
    }
    if (d->up_misc & 1u) {
        return KGYFail(d, KGYR_CLAMP, EIO);     /* GX up behind the clamp: not touched */
    }
    d->phase = KGY_GX_ON;
    return 0;
}

/* 8. The GX side as at stage 1's GPUCP (KebabA650CpFirstExecution()'s checks); the GBIF released as
 * Linux does; the SQE image */
static int
KGYCpState(kebab_gpu_cycle_detail *d, uint32_t *raw)
{
    static const uint32_t words[22] = {KCP_RBBM_STATUS, KCP_RBBM_STATUS3, KCP_RBBM_INT_0_STATUS, KCP_RBBM_INT_0_MASK,
        KCP_CP_SQE_CNTL, KCP_CP_RB_RPTR, KCP_CP_RB_WPTR, KCP_CP_HW_FAULT, KCP_CP_INTERRUPT_STATUS,
        KCP_CP_PROTECT_STATUS, KCP_CP_SQE_INSTR_BASE, KCP_CP_SQE_INSTR_BASE + 1, KCP_CP_APRIV_CNTL, KCP_CP_RB_CNTL,
        KCP_CP_RB_BASE, KCP_CP_RB_BASE + 1, KCP_CP_RB_RPTR_ADDR, KCP_CP_RB_RPTR_ADDR + 1, KCP_GBIF_HALT,
        KCP_RBBM_GBIF_HALT, KCP_RBBM_SECVID_TSB_CNTL, KCP_RBBM_SECVID_TSB_TRUSTED_SIZE};
    for (unsigned n = 0; n < 22; ++n) {
        const int error = KGYGxRead(d, words[n], &raw[n]);
        if (error) {
            return error;
        }
    }
    return 0;
}

static int
KGYGxCheck(kebab_gpu_cycle_detail *d)
{
    uint32_t *r = d->raw_before, v = 0, high = 0;
    int error = KGYCpState(d, r);
    if (!error) {
        d->gbif_before = r[18];
        d->rbbm_gbif_before = r[19];
        if (r[18]) {
            error = KGYGbifClear(d, KCP_GBIF_HALT);
            d->gbif_cleared |= !error;
        }
    }
    if (!error && r[19]) {
        error = KGYGbifClear(d, KCP_RBBM_GBIF_HALT);
        d->gbif_cleared |= (!error) << 1;
    }
    if (!error && (r[18] || r[19])) {
        error = KGYGxRead(d, KCP_GBIF_HALT, &r[18]);
        if (!error) {
            error = KGYGxRead(d, KCP_RBBM_GBIF_HALT, &r[19]);
        }
    }
    if (!error) {
        error = KGYGxRead(d, KCP_RBBM_SECVID_TSB_TRUSTED_BASE, &v);
    }
    if (!error) {
        error = KGYGxRead(d, KCP_RBBM_SECVID_TSB_TRUSTED_BASE + 1, &high);
    }
    if (error) {
        return KGYFail(d, KGYR_CP_STATE, error);
    }
    if ((r[0] & ~1u) || r[3] || (r[4] != 0 && r[4] != 3) || r[5] || r[6] || r[7] || (r[8] & 0xf7u) || r[18] ||
        r[19] || r[20] || r[21] || v || high) {
        return KGYFail(d, KGYR_CP_STATE, EIO);
    }
    error = KGYCxRead(d, KGX_GMU, KGX_FENCE_RANGE1, &v);
    if (!error && (v & 1u)) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_CP_STATE, error);
    }
    error = KGYSqeImage();
    d->sqe_image_ok = !error;
    return error ? KGYFail(d, KGYR_SQE_IMAGE, error) : 0;
}

/* 9. GPUCP's register table, as stage 1 stored it, then the SQE started */
static int
KGYHw(kebab_gpu_cycle_detail *d)
{
    const uint64_t begin = KGYNow();
    uint32_t v = 0, high = 0;
    KGYHwBuild();
    kgy_window = 1;
    int error = KGYHwRun(d, sizeof(KCPHwPrefix) / sizeof(KCPReg));
    if (!error) {
        error = KGYSptRead(d, &d->spt_before);
    }
    if (!error) {
        error = KGYSptStore(d, d->spt_before, d->spt_before & ~1u);
    }
    if (!error) {
        error = KGYHwRun(d, sizeof(KCPHwcg) / sizeof(KCPReg));
    }
    if (!error) {
        error = KGYSptStore(d, d->spt_before & ~1u, d->spt_before | 1u);
    }
    if (!error) {
        error = KGYHwRun(d, 1);         /* RBBM_CLOCK_CNTL */
    }
    if (!error) {
        error = KGYGxRead(d, KCP_RBBM_CLOCK_CNTL, &d->clock_cntl_after);
    }
    if (!error) {
        error = KGYSptRead(d, &d->spt_after);
    }
    if (!error && (d->clock_cntl_after != 0x8aa8aa82u || ((d->spt_after ^ d->spt_before) & ~1u))) {
        error = EIO;
    }
    if (!error) {
        error = KGYCxRead(d, KGX_GMU, KGX_SPTPRAC, &v);
    }
    if (!error && (v & KGX_GX_OFF_BITS)) {
        error = EIO;
    }
    if (!error) {
        error = KGYHwRun(d, sizeof(KCPHwPostClock) / sizeof(KCPReg) + 2);   /* the rest, CP_SQE_INSTR_BASE */
    }
    if (!error) {
        error = KGYGxRead(d, KCP_CP_SQE_INSTR_BASE, &v);
    }
    if (!error) {
        error = KGYGxRead(d, KCP_CP_SQE_INSTR_BASE + 1, &high);
    }
    if (!error && (v != KCP_SQE_IOVA || high)) {
        error = EIO;
    }
    if (!error) {
        error = KGYHwRun(d, 6);         /* CP_RB_BASE, CP_RB_CNTL, CP_RB_RPTR_ADDR, CP_SCRATCH2 */
    }
    if (!error) {
        error = KGYGxRead(d, KCP_CP_RB_CNTL, &d->rb_cntl);
    }
    if (!error) {
        error = KGYGxRead(d, KCP_CP_SQE_INSTR_BASE, &d->sqe_base);
    }
    if (!error && (d->rb_cntl != 0x209 || d->sqe_base != KCP_SQE_IOVA || kgy_hw_next != KEBAB_GPU_CYCLE_HW)) {
        error = EIO;
    }
    kgy_window = 0;
    d->hw_us = KGYUs(begin);
    if (error) {
        return KGYFail(d, KGYR_HW, error);
    }
    d->phase = KGY_HW;
    return 0;
}

/* 10. The ring all CP_NOPs, CP_ME_INIT and a fence at word 0; the SQE started; CP_RB_WPTR past them */
static int
KGYStart(kebab_gpu_cycle_detail *d)
{
    auto *ring = (volatile uint32_t *)kvg_engine.backing.region[0].cpu;
    const uint32_t nop = KCPType7(0x10, 0);
    for (uint32_t w = 0; w < KEBAB_GPU_FENCE_RING; ++w) {
        ring[w] = nop;
    }
    d->init_sequence = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE) + 1;
    d->init_end = KGY_INIT_END;
    d->init[0] = KCPType7(0x48, 8);
    d->init[1] = 0x2f;
    d->init[2] = 3;
    d->init[3] = 0x20000000u;
    for (unsigned i = 4; i < 9; ++i) {
        d->init[i] = 0;
    }
    KCPFenceWords(d->init + 9, d->init_sequence);
    for (uint32_t i = 0; i < KEBAB_GPU_RECOVER_INIT_WORDS; ++i) {
        ring[KGY_INIT_AT + i] = d->init[i];
    }
    KGFClean(kvg_engine.backing.region[0].cpu, KGR_RING_BYTES);

    int error = KGRRead(KCP_CP_RB_RPTR, &d->rptr_programmed);
    if (!error) {
        IODelay(KGR_POLL_US);
        error = KGRRead(KCP_CP_RB_RPTR, &d->rptr_again);
    }
    if (!error) {
        error = KGRRead(KCP_CP_RB_WPTR, &d->wptr_programmed);
    }
    if (!error) {
        error = KGQSample(&d->sample[KGY_S_PROGRAMMED]);
    }
    if (!error && (d->rptr_programmed || d->rptr_again || d->wptr_programmed)) {
        error = EIO;
    }
    if (error) {
        return KGYFail(d, KGYR_PROGRAM, error);
    }
    error = KGYCpWrite(d, KCP_CP_SQE_CNTL, 1);
    if (!error) {
        error = KGRRead(KCP_CP_SQE_CNTL, &d->sqe_started);
    }
    if (!error && (d->sqe_started & 3u) != 1) {
        error = EIO;
    }
    if (!error) {
        IODelay(KGR_POLL_US);
        error = KGQSample(&d->sample[KGY_S_STARTED]);
    }
    if (!error) {
        error = KGYCpWrite(d, KCP_CP_RB_WPTR, d->init_end);
    }
    uint32_t ahb = 0;
    if (!error) {
        error = KGRAhbFence(&ahb);
    }
    if (!error && (ahb & 1u)) {
        error = 5;
    }
    if (error) {
        return KGYFail(d, KGYR_SQE, error);
    }
    d->phase = KGY_SQE;
    return 0;
}

/* A fence (GPUFENCE's word, or the secure exit's slot) and the read pointer, then the CP idle with
 * nothing latched or faulted */
static int
KGYAwait(kebab_gpu_cycle_detail *d, uint32_t slot, uint32_t value, uint32_t end, kebab_gpu_irq_sample *s,
    uint32_t *polls, uint64_t *us, uint32_t *last)
{
    const uint64_t begin = KGYNow();
    const auto *page = (const volatile uint32_t *)kvg_engine.backing.region[5].cpu;
    int error = ETIMEDOUT;
    for (*polls = 0;; ++*polls) {
        KARAcquireNC();
        *last = page[slot / 4];
        const uint32_t shadow = page[0];
        if (*last == value && shadow == end) {
            error = KGRSample(s);
            if (error || !(s->status & ~1u)) {
                break;
            }
            error = ETIMEDOUT;
        }
        if (KGFNs(begin, KGYNow()) >= (uint64_t)KEBAB_GPU_CYCLE_CP_US * NSEC_PER_USEC) {
            break;
        }
        IODelay(KGR_POLL_US);
    }
    *us = KGYUs(begin);
    if (error == ETIMEDOUT) {
        KGRSample(s);       /* where it stood */
    }
    if (!error && (KGQFaulted(s, 0) || s->fence != d->init_sequence || s->shadow != end || s->rptr != end ||
        s->wptr != end || (s->status & ~1u) || s->rbbm_irq)) {
        error = EIO;
    }
    return error;
}

static int
KGYInit(kebab_gpu_cycle_detail *d)
{
    uint32_t last = 0;
    const int error = KGYAwait(d, 4, d->init_sequence, d->init_end, &d->sample[KGY_S_INIT], &d->init_polls,
        &d->init_us, &last);
    if (error) {
        return KGYFail(d, KGYR_INIT, error);
    }
    d->phase = KGY_INIT;
    return 0;
}

/* CP_SET_SECURE_MODE 0 and a fence to its own slot (stage 1's KZEWords(), the value this run's) */
static int
KGYSecure(kebab_gpu_cycle_detail *d)
{
    auto *ring = (volatile uint32_t *)kvg_engine.backing.region[0].cpu;
    const auto *page = (const volatile uint32_t *)kvg_engine.backing.region[5].cpu;
    d->zap_at = KGY_ZAP_AT;
    d->zap_end = KGY_ZAP_END;
    d->zap_value = d->init_sequence;
    KARAcquireNC();
    d->zap_slot_before = page[KEBAB_GPU_CYCLE_ZAP_SLOT / 4];
    if (d->zap_slot_before == d->zap_value) {
        return KGYFail(d, KGYR_SECURE, EEXIST);
    }
    d->zap[0] = KCPType7(0x66, 1);
    d->zap[1] = 0;
    KCPFenceWords(d->zap + 2, d->zap_value);
    d->zap[6] = KCP_FENCE_IOVA + KEBAB_GPU_CYCLE_ZAP_SLOT;
    for (uint32_t i = 0; i < KEBAB_GPU_CYCLE_ZAP_WORDS; ++i) {
        ring[KGY_ZAP_AT + i] = d->zap[i];
    }
    KGFClean(kvg_engine.backing.region[0].cpu, KGR_RING_BYTES);
    IOLockLock(kgf_lock);
    int error = KGYCpWrite(d, KCP_CP_RB_WPTR, d->zap_end);
    uint32_t ahb = 0;
    if (!error) {
        error = KGRAhbFence(&ahb);
    }
    IOLockUnlock(kgf_lock);
    if (!error && (ahb & 1u)) {
        error = 5;
    }
    if (!error) {
        error = KGYAwait(d, KEBAB_GPU_CYCLE_ZAP_SLOT, d->zap_value, d->zap_end, &d->sample[KGY_S_SECURE],
            &d->zap_polls, &d->zap_us, &d->zap_slot);
    }
    if (error) {
        return KGYFail(d, KGYR_SECURE, error);
    }
    d->phase = KGY_SECURE;
    return 0;
}

/* 11. GPUFENCE's whole work from where the secure exit left the CP, GPUFAST's gates and limits, and
 * the stop GPUFAST makes (0061's KGRFinal()) */
static int
KGYFinal(kebab_gpu_cycle_observation *o)
{
    auto *d = &o->detail;
    auto *r = &o->final;
    kgf_start = d->zap_end;
    kgf_first = d->init_sequence + 1;
    r->first_sequence = kgf_first;
    kgf_hang_ms = KGF_HANG_MS;
    kgf_wait_ms = KGF_WAIT_MS;
    kgf_mask_set = kgf_wrap_kept = 0;
    r->epoch = kcp_native.observation->receipt.epoch;
    const uint64_t begin = KGYNow();
    int error = KGRSample(&r->initial);
    if (!error) {
        error = KGQGic(&r->before);
    }
    if (error) {
        return KGYFail(d, KGYR_FINAL, error);
    }
    const auto &i = r->initial;
    if (KGQFaulted(&i, 0) || i.wptr != kgf_start || i.rptr != kgf_start || i.shadow != kgf_start ||
        i.fence != kgf_first - 1 || (i.status & ~1u) || i.rbbm_irq || r->before.enabled || r->before.pending ||
        r->before.active || __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE)) {
        return KGYFail(d, KGYR_FINAL, EIO);
    }
    r->phase = KGF_CHECKED;
    r->touched = 1;
    error = KGFRun(r);
    const int stop = KGFStop(r);
    if (!error && !stop) {
        r->phase = KGF_STOPPED;
    }
    const int restore = KGFRestore(r);
    if (!error && !stop && !restore) {
        r->phase = KGF_RESTORED;
    }
    r->submitted = __atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE);
    r->retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    r->end_wptr = kgf_wptr;
    r->elapsed_us = d->final_us = KGYUs(begin);
    if (!error) {
        error = stop;
    }
    if (!error) {
        error = restore;
    }
    d->final_error = (uint32_t)error;
    if (error) {
        return KGYFail(d, KGYR_FINAL, error);
    }
    const auto &f = r->final;
    if (f.wptr != KGFEnd() || f.rptr != KGFEnd() || f.shadow != KGFEnd() || f.fence != KGFLast() ||
        r->submitted != KGFLast() || r->retired != KGFLast() || r->end_wptr != KGFEnd() ||
        r->wraps != KGFWraps() || !r->deliveries || r->thread_error || !r->thread_stopped ||
        r->stats[KGF_STAT_CLIENT].count != KEBAB_GPU_FENCE_LATENCY ||
        r->stats[KGF_STAT_SUBMIT].count != KEBAB_GPU_FENCE_TOTAL) {
        return KGYFail(d, KGYR_FINAL, EIO);
    }
    r->phase = KGF_DONE;
    d->phase = KGY_FINAL;
    return 0;
}

/* The hang round's wait word gets the value it waited for: the abandoned wait must not come back (its
 * after word stays the sentinel), the CP idle where the final run ended (0061's KGRDead()) */
static int
KGYDead(kebab_gpu_cycle_detail *d)
{
    auto *page = KGRPage(0);
    page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4] = KEBAB_GPU_FAULT_WAIT_REF;
    KGFClean(kvg_engine.backing.region[4].cpu, KEBAB_GPU_FAULT_PAGE_BYTES);
    const uint64_t begin = KGYNow();
    do {
        ++d->dead_polls;
        KARAcquireNC();
        d->dead_after = page[KEBAB_GPU_FAULT_AFTER_OFFSET / 4];
        if (d->dead_after != KEBAB_GPU_FAULT_SENTINEL) {
            break;
        }
        IODelay(KGR_POLL_US);
    } while (KGFNs(begin, KGYNow()) < (uint64_t)KEBAB_GPU_RECOVER_DEAD_US * NSEC_PER_USEC);
    d->dead_wait_word = page[KEBAB_GPU_FAULT_WAIT_OFFSET / 4];
    auto *s = &d->sample[KGY_S_END];
    const int error = KGRSample(s);
    if (error) {
        return KGYFail(d, KGYR_DEAD, error);
    }
    if (d->dead_after != KEBAB_GPU_FAULT_SENTINEL || d->dead_wait_word != KEBAB_GPU_FAULT_WAIT_REF ||
        KGQFaulted(s, 0) || s->fence != KGFLast() || s->wptr != KGFEnd() || s->rptr != KGFEnd() ||
        s->shadow != KGFEnd() || (s->status & ~1u) || s->rbbm_irq || s->irq_mask) {
        return KGYFail(d, KGYR_DEAD, EIO);
    }
    d->phase = KGY_DEAD;
    return 0;
}

/* The power-on, from where 0062's power-off left GX */
static int
KGYPowerOn(kebab_gpu_cycle_observation *o, uint64_t begin)
{
    auto *d = &o->detail;
    const uint64_t up = KGYNow();
    int error = KGYOff(d, begin);
    d->off_us = KGYUs(begin);
    if (!error) {
        error = KGYTcm(d);
    }
    if (!error) {
        error = KGYIrq(d);
    }
    if (!error) {
        error = KGYFirmware(d, begin);
    }
    if (!error) {
        error = KGYHfi(d, begin);
    }
    if (!error) {
        error = KGYOob(d, begin);
    }
    if (!error) {
        error = KGYGxCheck(d);
    }
    if (!error) {
        error = KGYHw(d);
    }
    if (!error) {
        IOLockLock(kgf_lock);
        error = KGYStart(d);
        IOLockUnlock(kgf_lock);
    }
    if (!error) {
        error = KGYInit(d);
    }
    if (!error) {
        error = KGYSecure(d);
    }
    d->up_us = KGYUs(up);
    if (!error) {
        KGYCx(d, KGY_CX_CP, begin);
        error = KGYFinal(o);
    }
    if (!error) {
        error = KGYDead(d);
    }
    return error;
}

/* Under the GPU owner's lock (kebab_rpmh_gpu_cp_cycle()), on the console thread */
extern "C" int kebab_a650_gpu_cycle_locked(uint32_t *touched);
extern "C" int
kebab_a650_gpu_cycle_locked(uint32_t *touched)
{
    auto *o = kgy_observation;
    if (!touched || *touched || !o || !kgf_lock || !kgy_gmu) {
        return ENOTSUP;
    }
    auto *d = &o->detail;
    auto *x = &o->down.detail;
    auto *h = &o->down.hang;
    if (__atomic_load_n(&kgy_once, __ATOMIC_ACQUIRE) != 1 || __atomic_load_n(&kgx_once, __ATOMIC_ACQUIRE) != 1 ||
        __atomic_load_n(&kgr_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgs_once, __ATOMIC_ACQUIRE) != 2 || kgs_result || !kgs_observation ||
        kgs_observation->run.phase != KGF_DONE || kgs_observation->profile.phase != KGS_DONE ||
        kgf_thread_running || __atomic_load_n(&ksp_once, __ATOMIC_ACQUIRE) || kvg_space_ttbr0 ||
        __atomic_load_n(&kge_once, __ATOMIC_ACQUIRE) || __atomic_load_n(&kuc_once, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&kgq_once, __ATOMIC_ACQUIRE) != 2 || kgq_result ||
        __atomic_load_n(&kcp_native_once, __ATOMIC_ACQUIRE) != 2 || kcp_native_result ||
        !kcp_native.observation || !kcp_native.observation->receipt.NC_verified) {
        return KGYFail(d, KGYR_STATE, ENOTSUP);
    }
    /* GPUFENCE's engine from where GPUFAST ended, with its cheap gate (as GPUGXOFF) */
    kgf_start = KGR_START;
    kgf_first = KGR_FIRST;
    kgf_fast = 1;
    kgf_fast_since_deep = kgf_fast_passes = kgf_deep_passes = kgf_fast_longest = 0;
    kgf_deep_abs = 0;
    kgf_fast_stat = kgf_deep_stat = NULL;
    h->start = KGR_START;
    h->first = KGR_FIRST;
    h->epoch = x->epoch = d->epoch = kcp_native.observation->receipt.epoch;
    const uint64_t begin = KGYNow();
    const uint32_t stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE);
    const uint64_t delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID);
    /* Before any store: the CP as GPUFAST left it, GX on and the CM3 running (0062's checks) */
    KGXCx(x, &x->cx[KGX_CX_BEFORE], begin);
    int error = KGRSample(&h->initial);
    if (error) {
        return KGYFail(d, KGYR_STATE, error);
    }
    const auto &i = h->initial;
    const auto &c = x->cx[KGX_CX_BEFORE];
    if (KGQFaulted(&i, 0) || i.wptr != KGR_START || i.rptr != KGR_START || i.shadow != KGR_START ||
        i.fence != KGR_FIRST - 1 || (i.status & ~1u) || i.rbbm_irq ||
        __atomic_load_n(&kgq_waiting, __ATOMIC_ACQUIRE) || !c.valid || (c.cm3_reset & 1u) ||
        !(c.gx_gdscr & KGX_PWR_ON) || (c.gx_gdscr & KGX_SW_COLLAPSE) || (c.sptprac & KGX_GX_OFF_BITS) ||
        KGXGxGate(x)) {
        return KGYFail(d, KGYR_STATE, EIO);
    }
    x->phase = KGX_CHECKED;
    h->phase = KGR_CHECKED;
    d->phase = KGY_CHECKED;
    *touched = d->touched = x->touched = h->touched = o->down.run.touched = 1;

    /* The power-off: 0062's, whole */
    error = KGXHang(&o->down);
    x->hang_us = KGXUs(begin);
    if (error) {
        KGXFail(x, KGXR_ROUND, error);
    } else {
        x->phase = KGX_HUNG;
        error = KGXPowerOff(x, begin);
    }
    KGXCx(x, &x->cx[KGX_CX_END], begin);
    KGXSleepMs(KEBAB_GPU_GXOFF_SETTLE_MS);
    KGXCx(x, &x->cx[KGX_CX_SETTLED], begin);
    x->elapsed_us = d->down_us = KGYUs(begin);
    if (error) {
        KGYFail(d, KGYR_DOWN, error);
    } else {
        x->phase = KGX_DONE;
        d->phase = KGY_DOWN;
        /* The power-on */
        error = KGYPowerOn(o, begin);
    }
    KGYCx(d, KGY_CX_END, begin);
    if (!error) {
        error = KCPNativeGate(&kcp_native);     /* the CP owner's full gate, once more */
        if (error) {
            KGYFail(d, KGYR_GATE, error);
        }
    }
    d->end_wptr = kgf_wptr;
    d->end_fence = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);
    d->stray = __atomic_load_n(&kgq_stray, __ATOMIC_ACQUIRE) - stray;
    d->gic_delivered = kebab_spi_delivered(KEBAB_GPU_IRQ_INTID) - delivered;
    d->elapsed_us = KGYUs(begin);
    if (!error && d->stray) {
        error = KGYFail(d, KGYR_FINAL, EIO);
    }
    if (!error) {
        d->phase = KGY_DONE;
    }
    return error;
}

extern "C" int
kebab_a650_gpu_cycle_prepare(const kebab_gpu_cycle_gmu *gmu)
{
    int error = KFNativeWorker(NULL);
    if (error) {
        return error;
    }
    uint32_t expected = 0;
    if (!__atomic_compare_exchange_n(&kgy_once, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return expected == 2 ? kgy_result : EBUSY;
    }
    /* GPUGXOFF and GPUCYCLE exclude each other: this one takes 0062's once as well */
    expected = 0;
    const bool claimed = __atomic_compare_exchange_n(&kgx_once, &expected, 1, 0, __ATOMIC_ACQ_REL,
        __ATOMIC_ACQUIRE);
    auto *o = (kebab_gpu_cycle_observation *)IOMalloc(sizeof(kebab_gpu_cycle_observation));
    if (o) {
        memset(o, 0, sizeof(*o));
        KGFRecordInit(&o->down.run, 0);
        KGFRecordInit(&o->final, 0);
        auto *h = &o->down.hang;
        h->magic = KEBAB_GPU_RECOVER_MAGIC;
        h->schema = KEBAB_GPU_RECOVER_SCHEMA;
        h->bytes = sizeof(*h);
        h->round[0].kind = KGR_KIND_HANG;
        auto *x = &o->down.detail;
        x->magic = KEBAB_GPU_GXOFF_MAGIC;
        x->schema = KEBAB_GPU_GXOFF_SCHEMA;
        x->bytes = sizeof(*x);
        auto *d = &o->detail;
        d->magic = KEBAB_GPU_CYCLE_MAGIC;
        d->schema = KEBAB_GPU_CYCLE_SCHEMA;
        d->bytes = sizeof(*d);
        kgy_observation = o;
    }
    if (!o || !kgf_lock) {
        error = ENOMEM;
    } else if (!claimed) {
        error = KGYFail(&o->detail, KGYR_STATE, EBUSY);
    } else if (!gmu || !gmu->irq_mask || !gmu->irq_rearm || !gmu->tcm_word || !gmu->hfi_read || !gmu->hfi_write ||
        !gmu->hfi_barrier) {
        error = EINVAL;
    } else {
        kgy_gmu = gmu;
        kgx_irq_mask = gmu->irq_mask;
        error = KGXMap();
        if (error) {
            KGYFail(&o->detail, KGYR_MAP, error);
        } else {
            uint32_t touched = 0;
            error = kebab_rpmh_gpu_cp_cycle(&kcp_native.owner, &touched);
            o->detail.quarantined = o->down.detail.quarantined = o->down.hang.quarantined = o->down.run.quarantined =
                o->final.quarantined = touched && error;
        }
        KGXUnmap();
        kgx_irq_mask = NULL;
        kgy_gmu = NULL;
    }
    if (o) {
        o->detail.result = o->down.detail.result = o->down.hang.result = o->down.run.result = o->final.result =
            (uint32_t)error;
    }
    if (claimed) {
        kgx_result = EALREADY;      /* GPUGXOFF: GPUCYCLE ran */
        __atomic_store_n(&kgx_once, 2, __ATOMIC_RELEASE);
    }
    kgy_result = error;
    __atomic_store_n(&kgy_once, 2, __ATOMIC_RELEASE);
    return error;
}

extern "C" int
kebab_a650_gpu_cycle_snapshot(kebab_gpu_cycle_observation *out)
{
    if (!out) {
        return EINVAL;
    }
    if (__atomic_load_n(&kgy_once, __ATOMIC_ACQUIRE) != 2) {
        return EAGAIN;
    }
    if (!kgy_observation) {
        return kgy_result;
    }
    memcpy(out, kgy_observation, sizeof(*out));
    return 0;
}
#endif /* KEBAB_NATIVE_A650_CYCLE_H */
''',
}

EDITS = {
    'bsd/dev/kebab_capture_core.h': [
        ('kebab 0061: 55 is GPURECOVER; kebab 0062: 56 is GPUGXOFF */\n',
         'kebab 0061: 55 is GPURECOVER; kebab 0062: 56 is GPUGXOFF; kebab 0063: 57 is GPUCYCLE */\n'),
        ('        if(cmd.c || cmd.a<1 || cmd.a>56)err=22;', '        if(cmd.c || cmd.a<1 || cmd.a>57)err=22;'),
    ],
    'osfmk/kern/Makefile': [
        ('\tkebab_gpu_gxoff.h \\\n', '\tkebab_gpu_gxoff.h \\\n\tkebab_gpu_cycle.h \\\n'),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        ('#include "KebabNativeA650GxOff.h"        /* kebab 0062 */\n',
         '#include "KebabNativeA650GxOff.h"        /* kebab 0062 */\n'
         '#include "KebabNativeA650Cycle.h"        /* kebab 0063 */\n'),
    ],
    'iokit/Kernel/arm/KebabNativeA650GxOff.h': [
        ('''    /* 7. the GPU's core blocks in reset, at least 100 us */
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
''', '''    /* 7. the GPU's core blocks in reset, at least 100 us. The read is Linux's ordering read only: the
     * register does not read back (kebab 0063: run 89 read 0xdeafbead), so its value is recorded, not
     * checked. */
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
    if (error) {
'''),
    ],
    'osfmk/kern/KebabGmuIrqCore.h': [
        ('''#undef KGI_TRY
#endif''', '''/* kebab 0063: after a GX power cycle (KebabNativeA650Cycle.h), with the CM3 held in reset again:
 * from MASKED back to what KebabGmuIrqArm() left, the GMU's fault bits unmasked and SPI 336/337 on.
 * Only with the containment acknowledged, the GIC's routes and priorities still this owner's, nothing
 * pending or active, the masks as KGIMaskBody() left them; the same stores as the arm's last steps. */
static int KebabGmuIrqRearm(const KebabGmuIrqIo *i,KebabGmuIrqState *s)
{
 if(!i || !s)return KGI_BAD;
 if(!__atomic_load_n(&s->owned,__ATOMIC_ACQUIRE) || __atomic_load_n(&s->phase,__ATOMIC_ACQUIRE)!=KGI_MASKED ||
  __atomic_load_n(&s->containment_ack,__ATOMIC_ACQUIRE)!=7 || __atomic_load_n(&s->irq_busy,__ATOMIC_ACQUIRE))return KGI_CLOSED;
 if(i->fast(i->cookie))return KGI_CLOSED;
 uint32_t en,pend,act,cf,pri,lo,hi,h,a;
 KGI_TRY(KGIR(i,s,0,0x128,&en));KGI_TRY(KGIR(i,s,0,0x228,&pend));KGI_TRY(KGIR(i,s,0,0x328,&act));
 KGI_TRY(KGIR(i,s,0,0xc54,&cf));KGI_TRY(KGIR(i,s,0,0x550,&pri));
 if((en|pend|act)&0x30000u || (cf&0xau) || (pri&0xffff)!=0xa0a0)return KGI_FOREIGN;
 for(unsigned n=0;n<2;n++){KGI_TRY(KGIR(i,s,0,0x6a80+8*n,&lo));KGI_TRY(KGIR(i,s,0,0x6a84+8*n,&hi));
  if(lo!=(uint32_t)s->route || hi!=(uint32_t)(s->route>>32))return KGI_FOREIGN;}
 KGI_TRY(KGIPrepareObserve(i,s));    /* the CM3 held, nothing pending at the GMU */
 KGI_TRY(KGIR(i,s,1,0x1464c,&h));KGI_TRY(KGIR(i,s,1,0x24c18,&a));
 if(h!=(s->hfi_mask_other|KGI_HFI_OWNED) || a!=(s->ao_mask_other|KGI_AO_OWNED))return KGI_FOREIGN;
 int e=KGIMasks(i,s,KGI_HFI_FATAL);if(!e)e=KGIPrepareObserve(i,s);
 if(e){KGIQuarantine(i,s,(uint32_t)e,i->fast(i->cookie)==0);return e;}
 __atomic_store_n(&s->containment_ack,0,__ATOMIC_RELEASE);
 __atomic_store_n(&s->phase,KGI_ARMED,__ATOMIC_RELEASE);
 e=KGIW(i,s,0,0x128,0x30000);i->barrier(i->cookie);if(!e)e=KGIPollRwp(i,s);
 if(!e)e=KGIR(i,s,0,0x128,&en);if(!e && (en&0x30000)!=0x30000)e=KGI_IO;
 if(!e && __atomic_load_n(&s->phase,__ATOMIC_ACQUIRE)!=KGI_ARMED)e=KGI_FAULT;
 if(e)KGIQuarantine(i,s,(uint32_t)e,i->fast(i->cookie)==0);return e;
}
#undef KGI_TRY
#endif'''),
    ],
    'pexpert/arm/KebabGmuIrqNative.inc': [
        ('''int kebab_gpu_gmu_irq_take(const KebabGmuIrqToken *token,KebabGmuIrqEvent *out)
''', '''/* kebab 0063: re-armed after a GX power cycle, by the same token and worker rules as the mask */
int kebab_gpu_gmu_irq_rearm(const KebabGmuIrqToken *token)
{
 int e=kebab_gmu_irq_worker();if(e)return e;if(!token || token!=__atomic_load_n(&kebab_gmu_irq_identity,__ATOMIC_ACQUIRE))return 13;
 if(__atomic_exchange_n(&kebab_gmu_irq_worker_busy,1,__ATOMIC_ACQ_REL))return 16;
 e=KebabGmuIrqRearm(&kebab_gmu_irq_io,&kebab_gmu_irq_state);__atomic_store_n(&kebab_gmu_irq_worker_busy,0,__ATOMIC_RELEASE);return e;
}
int kebab_gpu_gmu_irq_take(const KebabGmuIrqToken *token,KebabGmuIrqEvent *out)
'''),
    ],
    'osfmk/kern/KebabGmuIrqOwner.h': [
        ('int kebab_gpu_gmu_irq_mask(const KebabGmuIrqToken *);\n',
         'int kebab_gpu_gmu_irq_mask(const KebabGmuIrqToken *);\n'
         'int kebab_gpu_gmu_irq_rearm(const KebabGmuIrqToken *);     /* kebab 0063 */\n'),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 89));    /* ECANCELED: GX off by design */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}
''', '''        kebab_gmu_boot_quarantine((unsigned)(error ? error : 89));    /* ECANCELED: GX off by design */
    }
    __atomic_store_n(&kebab_rpmh_global_lock.busy, 0, __ATOMIC_RELEASE);
    return error;
}

/* kebab 0063: GPUCYCLE, on the CP GPUFAST left: the same lock and CP checks as GPURECOVER. It powers
 * the GPU off as GPUGXOFF does and up again (KebabNativeA650Cycle.h); quarantined only on a failure
 * once the GPU was touched. */
extern int kebab_a650_gpu_cycle_locked(uint32_t *);
int kebab_rpmh_gpu_cp_cycle(KebabA650CpOwnerToken *token, uint32_t *touched);
int
kebab_rpmh_gpu_cp_cycle(KebabA650CpOwnerToken *token, uint32_t *touched)
{
    return kebab_rpmh_gpu_cp_run(token, touched, kebab_a650_gpu_cycle_locked);
}
'''),
    ],
    'bsd/dev/kebab_usb.c': [
        ('#define UD_GPU_GXOFF 121u         /* kebab 0062 */\nextern void kebab_a650_gpu_gxoff_hold_prepare(void);\n',
         '#define UD_GPU_GXOFF 121u         /* kebab 0062 */\nextern void kebab_a650_gpu_gxoff_hold_prepare(void);\n'
         '#define UD_GPU_CYCLE 122u         /* kebab 0063 */\n'
         'extern void kebab_a650_gpu_cycle_hold_prepare(void);\n'),
        ('    if(received==9 && !memcmp(buf,"GPUGXOFF\\n",9))return UD_GPU_GXOFF;          /* kebab 0062 */\n',
         '    if(received==9 && !memcmp(buf,"GPUGXOFF\\n",9))return UD_GPU_GXOFF;          /* kebab 0062 */\n'
         '    if(received==9 && !memcmp(buf,"GPUCYCLE\\n",9))return UD_GPU_CYCLE;          /* kebab 0063 */\n'),
        ('\tcase UD_GPU_GXOFF:                                       /* kebab 0062 */\n',
         '\tcase UD_GPU_GXOFF:                                       /* kebab 0062 */\n'
         '\tcase UD_GPU_CYCLE:                                       /* kebab 0063 */\n'),
        ('\t} else if (command == UD_GPU_GXOFF) {        /* kebab 0062 */\n\t\tkebab_a650_gpu_gxoff_hold_prepare();\n',
         '\t} else if (command == UD_GPU_GXOFF) {        /* kebab 0062 */\n\t\tkebab_a650_gpu_gxoff_hold_prepare();\n'
         '\t} else if (command == UD_GPU_CYCLE) {        /* kebab 0063 */\n'
         '\t\tkebab_a650_gpu_cycle_hold_prepare();\n'),
    ],
    'iokit/Kernel/arm/KebabFramebuffer.cpp': [
        ('''        printf("KEBAB GPUGXOFF: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
''', '''        printf("KEBAB GPUGXOFF: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* kebab 0063: GPUCYCLE. The GMU side it needs is owned here: the GMU interrupt (this file's token,
 * KebabNativeGmuIrqHold.h) and the GMU backing (the TCM image's words and the HFI shared memory, through
 * stage 1's boot token, KebabNativeGmuBoot.h), so they go in as calls. Then the steps, the HFI
 * messages, the CX side six times, the final run, the end line last; the whole record is capture
 * source 57. */
#include <kern/kebab_gpu_cycle.h>
#include "KebabA650GmuShared.h"
static int
kebab_a650_gpu_cycle_irq_rearm(void)
{
    return kebab_gpu_gmu_irq_rearm(&kebab_gmu_irq_hold_token);
}
static int
kebab_a650_gpu_cycle_tcm_word(uint32_t ordinal, uint32_t *offset, uint32_t *value)
{
    return kebab_a650_gmu_tcm_word(&kebab_native_gmu_boot_access.source, ordinal, offset, value);
}
static int
kebab_a650_gpu_cycle_hfi_read(uint32_t offset, uint32_t *value)
{
    return kebab_a650_gmu_hfi_read(&kebab_native_gmu_boot_access.source, offset, value);
}
static int
kebab_a650_gpu_cycle_hfi_write(uint32_t offset, uint32_t value)
{
    return kebab_a650_gmu_hfi_write(&kebab_native_gmu_boot_access.source, offset, value);
}
static int
kebab_a650_gpu_cycle_hfi_barrier(void)
{
    return kebab_a650_gmu_hfi_barrier(&kebab_native_gmu_boot_access.source);
}
static const kebab_gpu_cycle_gmu kebab_a650_gpu_cycle_gmu = {
    kebab_a650_gpu_gxoff_irq_mask, kebab_a650_gpu_cycle_irq_rearm, kebab_a650_gpu_cycle_tcm_word,
    kebab_a650_gpu_cycle_hfi_read, kebab_a650_gpu_cycle_hfi_write, kebab_a650_gpu_cycle_hfi_barrier,
};
extern "C" void kebab_a650_gpu_cycle_hold_prepare(void);
extern "C" void
kebab_a650_gpu_cycle_hold_prepare(void)
{
    const int result = kebab_a650_gpu_cycle_prepare(&kebab_a650_gpu_cycle_gmu);
    auto *o = (kebab_gpu_cycle_observation *)IOMalloc(sizeof(kebab_gpu_cycle_observation));
    if (o && !kebab_a650_gpu_cycle_snapshot(o) && o->detail.magic == KEBAB_GPU_CYCLE_MAGIC) {
        const auto *d = &o->detail;
        const auto *x = &o->down.detail;
        const auto *k = &o->down.hang.round[0];
        printf("KEBAB GPUCYCLE: down; phase=%u reason=%u error=%u hang=%u,%u,%u detect_us=%llu gdscr=%#x,%#x cfg=%#x "
            "gdsc_us=%llu misc=%#x,%#x reset=%#x ack=%#x,%#x,%#x tcs_timeouts=%u us=%llu\\n", x->phase, x->reason,
            x->error, k->phase, k->reason, k->verdict, (unsigned long long)k->detect_us, x->gdscr_before,
            x->gdscr_written, x->gdsc_cfg, (unsigned long long)x->gdsc_us, x->misc_before, x->misc_readback,
            x->reset_readback, x->ack_last[0], x->ack_last[1], x->ack_last[2], x->tcs_timeouts,
            (unsigned long long)d->down_us);
        printf("KEBAB GPUCYCLE: sleep; status=%#x,%#x,%#x req=%#x,%#x ack=%#x polls=%u us=%llu awake=%#x\\n",
            d->rsc_status_before, d->rsc_status_asleep, d->rsc_status_after, d->sleep_req_before, d->sleep_req_after,
            d->sleep_ack, d->sleep_polls, (unsigned long long)d->sleep_us, d->rsc_status_awake);
        printf("KEBAB GPUCYCLE: off; q=%u,%u %u,%u %u,%u debug_written=%u tables=%u tcm=%u,%u bad=%u first=%u,%#x "
            "crc=%#x tcm_us=%llu general7=%#x,%#x irq=%u owner=%u\\n", d->q_read[0], d->q_write[0], d->q_read[1],
            d->q_write[1], d->q_read[2], d->q_write[2], d->debug_read_written, d->table_checked, d->tcm_written,
            d->tcm_checked, d->tcm_mismatches, d->tcm_first_bad, d->tcm_bad_value, d->tcm_crc,
            (unsigned long long)d->tcm_us, d->general7_before, d->general7_after, d->irq_result, d->owner_error);
        printf("KEBAB GPUCYCLE: fw; rscc=%#x,%#x polls=%u busy=%#x polls=%u req=%#x us=%llu fw_zero=%u rpmh=%#x,%#x "
            "hfi_held=%#x fw=%#x polls=%u us=%llu cm3=%#x hfi_fw=%#x hfi=%#x polls=%u us=%llu\\n", d->rscc_ack_before,
            d->rscc_ack, d->rscc_polls, d->seq_busy, d->seq_polls, d->rscc_req_after,
            (unsigned long long)d->rscc_us, d->fw_init_zero, d->pwr_cfg_before, d->pwr_cfg_after, d->hfi_status_held,
            d->fw_init_result, d->fw_init_polls, (unsigned long long)d->fw_init_us, d->cm3_after, d->hfi_status_fw,
            d->hfi_status, d->hfi_polls, (unsigned long long)d->hfi_init_us);
        for (unsigned n = 0; n < KEBAB_GPU_CYCLE_MESSAGES; ++n) {
            const auto *m = &d->message[n];
            if (!m->header) {
                continue;
            }
            printf("KEBAB GPUCYCLE: hfi %u; header=%#x size=%u answer=%#x,%#x,%#x,%#x cmd=%u,%u response=%u,%u "
                "polls=%u ack_us=%llu acked=%u\\n", n, m->header, m->size, m->response_header, m->response_request,
                m->response_error, m->response_word3, m->cmd_before, m->cmd_after, m->response_before,
                m->response_after, m->polls, (unsigned long long)m->ack_us, m->acked);
        }
        printf("KEBAB GPUCYCLE: up; version=%#x oob_info=%#x,%#x,%#x polls=%u us=%llu gdscr=%#x cfg=%#x misc=%#x "
            "sptprac=%#x gbif=%#x,%#x,%u sqe_image=%u\\n", d->returned_version, d->oob_info_before, d->oob_info_ack,
            d->oob_info_after, d->oob_polls, (unsigned long long)d->oob_us, d->up_gdscr, d->up_cfg, d->up_misc,
            d->up_sptprac, d->gbif_before, d->rbbm_gbif_before, d->gbif_cleared, d->sqe_image_ok);
        printf("KEBAB GPUCYCLE: cp; hw=%u spt=%#x,%#x clock=%#x hw_us=%llu rb_cntl=%#x sqe=%#x,%#x rptr=%u,%u wptr=%u "
            "init=%u,%u polls=%u us=%llu zap=%u..%u value=%u slot=%#x,%#x polls=%u us=%llu\\n", d->hw_writes,
            d->spt_before, d->spt_after, d->clock_cntl_after, (unsigned long long)d->hw_us, d->rb_cntl, d->sqe_base,
            d->sqe_started, d->rptr_programmed, d->rptr_again, d->wptr_programmed, d->init_sequence, d->init_end,
            d->init_polls, (unsigned long long)d->init_us, d->zap_at, d->zap_end, d->zap_value, d->zap_slot_before,
            d->zap_slot, d->zap_polls, (unsigned long long)d->zap_us);
        for (unsigned n = 0; n < KEBAB_GPU_CYCLE_CX; ++n) {
            const auto *c = &d->cx[n];
            if (!c->reads && !c->error) {
                continue;
            }
            printf("KEBAB GPUCYCLE: cx %u; at_us=%llu gx=%#x,%#x,%#x cx=%#x sptprac=%#x rpmh=%#x cm3=%#x hfi=%#x "
                "g2h=%#x,%#x ao=%#x,%#x fence=%#x rscc=%#x,%#x,%#x,%#x error=%u\\n", n, (unsigned long long)c->at_us,
                c->gx_gdscr, c->gx_cfg, c->gx_misc, c->cx_gdscr, c->sptprac, c->rpmh_state, c->cm3_reset,
                c->hfi_status, c->g2h_info, c->g2h_mask, c->ao_status, c->ao_mask, c->fence_ctrl, c->rscc_req,
                c->rscc_ack, c->rsc_status0, c->seq_busy, c->error);
        }
        const auto *r = &o->final;
        printf("KEBAB GPUCYCLE: final; phase=%u reason=%u seq=%u..%u retired=%u deliveries=%u wraps=%u latency_us=%llu "
            "throughput_us=%llu thread=%u,%u dead=%#x,%#x polls=%u stray=%u\\n", r->phase, r->reason, r->first_sequence,
            r->submitted, r->retired, r->deliveries, r->wraps, (unsigned long long)r->latency_us,
            (unsigned long long)r->throughput_us, r->thread_stopped, r->thread_error, d->dead_after,
            d->dead_wait_word, d->dead_polls, d->stray);
        printf("KEBAB GPUCYCLE: end; result=%d; phase=%u reason=%u error=%u touched=%u quarantined=%u gx=%u,%u "
            "refused=%u cx=%u,%u shared=%u,%u up_us=%llu final_us=%llu elapsed_us=%llu\\n", result, d->phase,
            d->reason, d->error, d->touched, d->quarantined, d->gx_reads, d->gx_writes, d->gx_refused, d->cx_reads,
            d->cx_writes, d->shared_reads, d->shared_writes, (unsigned long long)d->up_us,
            (unsigned long long)d->final_us, (unsigned long long)d->elapsed_us);
    } else {
        printf("KEBAB GPUCYCLE: end; result=%d;\\n", result);
    }
    if (o) {
        IOFree(o, sizeof(*o));
    }
}
/* END FUTURE_GMU_HOLD_INCLUDE */
'''),
        ('''    if(source==56) {        /* kebab 0062: GPUGXOFF */
''', '''    if(source==57) {        /* kebab 0063: GPUCYCLE */
        if(argument)return 22;
        auto *data=(kebab_gpu_cycle_observation *)IOMalloc(sizeof(kebab_gpu_cycle_observation));
        if(!data)return 12;
        int error=kebab_a650_gpu_cycle_snapshot(data);
        if(error){IOFree(data,sizeof(*data));return error;}
        *image=kc_image{};image->handle=data;image->source=57;image->argument=0;
        image->total=sizeof(*data);image->stable=1;image->flags=2;return 0;
    }
    if(source==56) {        /* kebab 0062: GPUGXOFF */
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
        if 'kebab 0063' in text or 'kebab_gpu_cycle.h' in text:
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
