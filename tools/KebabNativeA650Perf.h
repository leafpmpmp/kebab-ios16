/*
 * kebab 0094 (stage 3 step 5b, speed): console GPUPERF (131; a GPU command), the GPU's performance counters.
 *
 * Runs 144 and 145: a full-screen pass of about 9 draws takes the GPU 7 to 9 ms at 587 MHz, many times what an
 * A650 should need. Where it goes needs the GPU's own counters. 69 are chosen here in 7 blocks, their registers
 * and countables from Mesa's a6xx.xml and a6xx_perfcntrs.xml (MIT; the tree Turnip is built from):
 *  - RBBM: the GPU busy, and the draw-call, UCHE and bus interfaces busy;
 *  - CP: busy while the rest of the GPU idles, busy, cache flushes, the two wait-for-idle stalls;
 *  - SP (the shader processors): busy and ALU/EFU working cycles, stalls on VPC, TP, UCHE and RB, the
 *    instructions by stage and kind (their sum per busy cycle is the IPC), waves, instruction-cache misses;
 *  - TP (texture): busy, UCHE stalls, latency, L1 lines and misses, pixels, filter work, quads, starves;
 *  - RB (render backend): busy, CCU stalls, starved by SP, colour reads and writes, 3D pixels, 2D (blit) cycles
 *    and pixels;
 *  - CCU (colour cache): busy, colour-return stalls, blocks, hits, partial-block reads;
 *  - UCHE (the L2): busy, arbiter stalls, memory latency, read beats (texture, both channels), requests,
 *    evictions, write-data stalls, RAM reads and writes.
 *
 * The first GPUPERF of a boot arms them: one command buffer, through AGXDeviceUserClient with the kernel as the
 * task as GPUSPEED, waits for the GPU to idle (CP_WAIT_FOR_IDLE) and writes the 69 select registers, one
 * CP_TYPE4 packet a block, then waits for idle again. Turnip's performance queries and Mesa's fdperf write them
 * so (fdperf: by MMIO while the GPU works "will end in tears"). CP_PROTECT covers none of them. Not written:
 * CP_PERFCTR_CP_SEL_0 (the init list's cycle counter, which GPUSPEED reads) and SP_PERFCTR_SP_SEL_0 (Mesa
 * reserves it). Turnip sets SP_PERFCTR_SHADER_MASK to every stage in each command buffer, and the init list sets
 * RBBM_PERFCTR_CNTL to 1. Nothing else is written.
 *
 * Every GPUPERF reads, by CP_REG_TO_MEM in one command buffer, CP_ALWAYS_ON_COUNTER (19.2 MHz),
 * RBBM_PERFCTR_CP_0 (every GPU cycle) and the 69 counters as 64-bit pairs, then RBBM_PERFCTR_CNTL,
 * CP_PERFCTR_CP_SEL_0 and the 69 select registers back. The arming's reading is the base; a later one prints
 * each count's growth since. A reading whose selects, CNTL or SEL_0 differ from the arming's (a recovery's reset,
 * another writer) is marked stale, and the next GPUPERF arms again.
 * The words (KPFArm, KPFReadWords), the reading (KPFRead) and the lines (KPFFormat) are host-tested
 * (tools/host-tests/gpu-perf) on a CP model.
 */
#ifndef KEBAB_NATIVE_A650_PERF_H
#define KEBAB_NATIVE_A650_PERF_H

enum : uint32_t {
    KPF_GROUPS = 7,
    KPF_N = 69,
    KPF_REG_ALWAYS_ON = 0x980,          /* CP_ALWAYS_ON_COUNTER, 64 bits, 19.2 MHz */
    KPF_REG_CYCLES = 0x400,             /* RBBM_PERFCTR_CP_0, 64 bits: every GPU cycle */
    KPF_REG_CNTL = 0x500,               /* RBBM_PERFCTR_CNTL */
    KPF_REG_CP_SEL0 = 0x8d0,            /* CP_PERFCTR_CP_SEL_0 */
    KPF_AON_KHZ = 19200,
    KPF_OP_WAIT_FOR_IDLE = 0x26, KPF_OP_REG_TO_MEM = 0x3e,
    /* a reading, in 32-bit words: ticks, cycles, the counters, CNTL, SEL_0, the selects */
    KPF_R_TICKS = 0, KPF_R_CYCLES = 2, KPF_R_CTR = 4, KPF_R_CNTL = KPF_R_CTR + 2 * KPF_N,
    KPF_R_SEL0 = KPF_R_CNTL + 1, KPF_R_SEL = KPF_R_SEL0 + 1, KPF_R_WORDS = KPF_R_SEL + KPF_N,
    KPF_ARM_WORDS = 2 + KPF_GROUPS + KPF_N,                     /* two waits, a header a block, the values */
    KPF_READ_WORDS = 4 * (2 + KPF_N + 2 + KPF_GROUPS),          /* a CP_REG_TO_MEM each */
    KPF_MAX_WORDS = KPF_ARM_WORDS + KPF_READ_WORDS,
    KPF_LINE = 256,                     /* the kernel's printf line, 255 bytes and the NUL */
};
/* A block: its select and counter arrays (dword offsets), the first select used and how many */
struct KPFGroup {
    const char *name;
    uint32_t sel, ctr, first, n;
};
static const KPFGroup kpf_groups[KPF_GROUPS] = {
    {"rbbm", 0x0507, 0x041c, 0, 4},     /* RBBM_PERFCTR_RBBM_SEL_0..3, RBBM_PERFCTR_RBBM_0..3 */
    {"cp", 0x08d0, 0x0400, 1, 5},       /* CP_PERFCTR_CP_SEL_1..5, RBBM_PERFCTR_CP_1..5 */
    {"sp", 0xae10, 0x04a6, 1, 23},      /* SP_PERFCTR_SP_SEL_1..23, RBBM_PERFCTR_SP_1..23 */
    {"tp", 0xb610, 0x048e, 0, 12},      /* TPL1_PERFCTR_TP_SEL_0..11, RBBM_PERFCTR_TP_0..11 */
    {"rb", 0x8e10, 0x04d6, 0, 8},       /* RB_PERFCTR_RB_SEL_0..7, RBBM_PERFCTR_RB_0..7 */
    {"ccu", 0x8e18, 0x045c, 0, 5},      /* RB_PERFCTR_CCU_SEL_0..4, RBBM_PERFCTR_CCU_0..4 */
    {"uche", 0x0e1c, 0x0476, 0, 12},    /* UCHE_PERFCTR_UCHE_SEL_0..11, RBBM_PERFCTR_UCHE_0..11 */
};
/* A counter: its block, its countable (Mesa's a6xx_<block>_perfcounter_select), its key in the lines */
struct KPFCounter {
    uint8_t group, countable;
    const char *key;
};
static const KPFCounter kpf_counters[KPF_N] = {
    {0, 6, "busy"}, {0, 4, "dcall"}, {0, 12, "uche"}, {0, 9, "vbif"},   /* STATUS_MASKED PC_DCALL UCHE VBIF _BUSY */
    {1, 1, "core_idle"}, {1, 2, "busy"}, {1, 12, "flush"}, {1, 24, "wfi"}, {1, 25, "sys_wfi"},
    /* CP: BUSY_GFX_CORE_IDLE BUSY_CYCLES CACHE_FLUSH SQE_PM4_WFI_STALL SQE_SYS_WFI_STALL */
    {2, 0, "busy"}, {2, 1, "alu"}, {2, 2, "efu"}, {2, 3, "st_vpc"}, {2, 4, "st_tp"}, {2, 5, "st_uche"},
    {2, 6, "st_rb"}, {2, 7, "nonexec"},
    /* SP: BUSY_CYCLES ALU_WORKING_CYCLES EFU_WORKING_CYCLES STALL_CYCLES_VPC _TP _UCHE _RB NON_EXECUTION_CYCLES */
    {2, 8, "waves"}, {2, 9, "wave_cyc"}, {2, 14, "fs_dur"}, {2, 15, "vs_dur"}, {2, 43, "vs_ins"},
    {2, 44, "fs_ins"}, {2, 40, "fs_full"}, {2, 41, "fs_half"},
    /* WAVE_CONTEXTS WAVE_CONTEXT_CYCLES FS_/VS_STAGE_DURATION_CYCLES VS_/FS_INSTRUCTIONS
     * FS_STAGE_FULL_/HALF_ALU_INSTRUCTIONS */
    {2, 39, "fs_efu"}, {2, 37, "fs_tex"}, {2, 42, "fs_bary"}, {2, 52, "icl1_miss"}, {2, 72, "any_eu"},
    {2, 71, "eu"}, {2, 69, "starve_hlsq"},
    /* FS_STAGE_EFU_/TEX_/BARY_INSTRUCTIONS ICL1_MISSES ANY_EU_WORKING WORKING_EU STARVE_CYCLES_HLSQ */
    {3, 0, "busy"}, {3, 1, "st_uche"}, {3, 2, "lat"}, {3, 3, "lat_n"}, {3, 6, "l1"}, {3, 7, "l1_miss"},
    /* TP: BUSY_CYCLES STALL_CYCLES_UCHE LATENCY_CYCLES LATENCY_TRANS L1_CACHELINE_REQUESTS _MISSES */
    {3, 10, "px"}, {3, 11, "f16"}, {3, 12, "f32"}, {3, 13, "quads"}, {3, 55, "starve_sp"}, {3, 56, "starve_uche"},
    /* OUTPUT_PIXELS FILTER_WORKLOAD_16BIT _32BIT QUADS_RECEIVED STARVE_CYCLES_SP _UCHE */
    {4, 0, "busy"}, {4, 44, "st_ccu"}, {4, 5, "starve_sp"}, {4, 14, "c_rd"}, {4, 15, "c_wr"}, {4, 29, "px3d"},
    {4, 23, "alive2d"}, {4, 28, "px2d"},
    /* RB: BUSY_CYCLES STALL_CYCLES_CCU STARVE_CYCLES_SP C_READ C_WRITE 3D_PIXELS 2D_ALIVE_CYCLES 2D_VALID_PIXELS */
    {5, 0, "busy"}, {5, 2, "st_color"}, {5, 5, "blocks"}, {5, 7, "hits"}, {5, 8, "partial"},
    /* CCU: BUSY_CYCLES STALL_CYCLES_RB_COLOR_RETURN COLOR_BLOCKS COLOR_BLOCK_HIT PARTIAL_BLOCK_READ */
    {6, 0, "busy"}, {6, 1, "st_arb"}, {6, 2, "lat"}, {6, 3, "lat_n"}, {6, 4, "rd_tp"}, {6, 27, "rd_ch0"},
    /* UCHE: BUSY_CYCLES STALL_CYCLES_ARBITER VBIF_LATENCY_CYCLES _SAMPLES VBIF_READ_BEATS_TP _CH0 */
    {6, 28, "rd_ch1"}, {6, 9, "req_tp"}, {6, 18, "evicts"}, {6, 33, "st_wr"}, {6, 38, "ram_rd"},
    {6, 39, "ram_wr"},
    /* VBIF_READ_BEATS_CH1 READ_REQUESTS_TP EVICTS VBIF_STALL_WRITE_DATA RAM_READ_REQ RAM_WRITE_REQ */
};
/* The lines: a label, the first counter, how many */
struct KPFLine {
    const char *label;
    uint32_t first, n;
};
static const KPFLine kpf_lines[] = {
    {"rbbm", 0, 4}, {"cp", 4, 5}, {"sp1", 9, 8}, {"sp2", 17, 8}, {"sp3", 25, 7}, {"tp1", 32, 6}, {"tp2", 38, 6},
    {"rb", 44, 8}, {"ccu", 52, 5}, {"uche1", 57, 6}, {"uche2", 63, 6},
};
enum : uint32_t { KPF_LINES = sizeof(kpf_lines) / sizeof(kpf_lines[0]) };

/* CP_REG_TO_MEM: `count` registers from `reg` to va; a 64-bit pair as one read (Turnip's CNT 2 and 64B) */
static uint32_t
KPFRegToMem(uint32_t *w, uint32_t reg, uint32_t count, bool wide, uint64_t va)
{
    w[0] = KCPType7(KPF_OP_REG_TO_MEM, 3);
    w[1] = reg | (count << 18) | (wide ? 1u << 30 : 0);
    w[2] = (uint32_t)va;
    w[3] = (uint32_t)(va >> 32);
    return 4;
}
/* The arming's KPF_ARM_WORDS words: wait for idle, each block's selects in one CP_TYPE4, wait for idle */
static uint32_t
KPFArm(uint32_t *w)
{
    uint32_t n = 0, i = 0;
    w[n++] = KCPType7(KPF_OP_WAIT_FOR_IDLE, 0);
    for (uint32_t g = 0; g < KPF_GROUPS; ++g) {
        w[n++] = KCPType4(kpf_groups[g].sel + kpf_groups[g].first, kpf_groups[g].n);
        for (uint32_t k = 0; k < kpf_groups[g].n; ++k) {
            w[n++] = kpf_counters[i++].countable;
        }
    }
    w[n++] = KCPType7(KPF_OP_WAIT_FOR_IDLE, 0);
    return n;
}
/* A reading's KPF_READ_WORDS words, into the KPF_R_WORDS words at va */
static uint32_t
KPFReadWords(uint32_t *w, uint64_t va)
{
    uint32_t n = 0, i = 0;
    n += KPFRegToMem(w + n, KPF_REG_ALWAYS_ON, 2, true, va + 4 * KPF_R_TICKS);
    n += KPFRegToMem(w + n, KPF_REG_CYCLES, 2, true, va + 4 * KPF_R_CYCLES);
    for (uint32_t g = 0; g < KPF_GROUPS; ++g) {
        for (uint32_t k = 0; k < kpf_groups[g].n; ++k, ++i) {
            n += KPFRegToMem(w + n, kpf_groups[g].ctr + 2 * (kpf_groups[g].first + k), 2, true,
                va + 4 * (KPF_R_CTR + 2 * i));
        }
    }
    n += KPFRegToMem(w + n, KPF_REG_CNTL, 1, false, va + 4 * KPF_R_CNTL);
    n += KPFRegToMem(w + n, KPF_REG_CP_SEL0, 1, false, va + 4 * KPF_R_SEL0);
    i = 0;
    for (uint32_t g = 0; g < KPF_GROUPS; ++g) {
        n += KPFRegToMem(w + n, kpf_groups[g].sel + kpf_groups[g].first, kpf_groups[g].n, false,
            va + 4 * (KPF_R_SEL + i));
        i += kpf_groups[g].n;
    }
    return n;
}
struct KPFSample {
    uint64_t ticks, cycles, ctr[KPF_N];
    uint32_t cntl, sel0, sel[KPF_N];
    uint32_t sel_ok, first_bad;         /* selects that read back as written; the first that did not (KPF_N) */
};
static void
KPFRead(const volatile uint32_t *r, KPFSample *s)
{
    s->ticks = (uint64_t)r[KPF_R_TICKS] | (uint64_t)r[KPF_R_TICKS + 1] << 32;
    s->cycles = (uint64_t)r[KPF_R_CYCLES] | (uint64_t)r[KPF_R_CYCLES + 1] << 32;
    s->sel_ok = 0;
    s->first_bad = KPF_N;
    for (uint32_t i = 0; i < KPF_N; ++i) {
        s->ctr[i] = (uint64_t)r[KPF_R_CTR + 2 * i] | (uint64_t)r[KPF_R_CTR + 2 * i + 1] << 32;
        s->sel[i] = r[KPF_R_SEL + i];
        if (s->sel[i] == kpf_counters[i].countable) {
            ++s->sel_ok;
        } else if (s->first_bad == KPF_N) {
            s->first_bad = i;
        }
    }
    s->cntl = r[KPF_R_CNTL];
    s->sel0 = r[KPF_R_SEL0];
}
/* Whether a reading still counts what the arming's did: the same selects, CNTL and SEL_0 */
static bool
KPFSame(const KPFSample *base, const KPFSample *now)
{
    if (base->cntl != now->cntl || base->sel0 != now->sel0) {
        return false;
    }
    for (uint32_t i = 0; i < KPF_N; ++i) {
        if (base->sel[i] != now->sel[i]) {
            return false;
        }
    }
    return true;
}
/* The GPU's clock in kHz over a span */
static uint64_t KPFKhz(uint64_t cycles, uint64_t ticks) { return ticks ? cycles * KPF_AON_KHZ / ticks : 0; }
/* A line "KEBAB GPUPERF: <label>; key=growth ..." into buf (KPF_LINE bytes); its length, or 0 if it would not
 * fit */
static uint32_t
KPFFormat(char *buf, const KPFLine *l, const uint64_t *growth)
{
    int n = snprintf(buf, KPF_LINE, "KEBAB GPUPERF: %s;", l->label);
    for (uint32_t k = 0; k < l->n && n > 0 && n < (int)KPF_LINE; ++k) {
        n += snprintf(buf + n, KPF_LINE - (uint32_t)n, " %s=%llu", kpf_counters[l->first + k].key,
            (unsigned long long)growth[l->first + k]);
    }
    return n > 0 && n < (int)KPF_LINE ? (uint32_t)n : 0;
}

#ifndef KGF_HOST
/* The console runs one GPU command at a time */
static uint32_t kpf_words[KPF_MAX_WORDS];
static KPFSample kpf_base, kpf_now;
static bool kpf_armed;
static uint32_t kpf_arms, kpf_readings;
static uint64_t kpf_armed_at;           /* mach_absolute_time() */
static char kpf_line[KPF_LINE];

extern "C" void kebab_gpu_perf(void);
extern "C" void
kebab_gpu_perf(void)
{
    uint32_t failed = 0, step = 0, before = 0, after = 0, words = 0, stale = 0, unprinted = 0;
    IOReturn why = kIOReturnSuccess, rt = kIOReturnSuccess;
    uint64_t faults = ~0ull, wall_us = 0;
    const bool arming = !kpf_armed;
    IOService *service = nullptr;
    IOUserClient *c = nullptr;
    IOMemoryDescriptor *mib = nullptr;
#define KPF_CHECK(cond, ret) do { ++step; if (!failed && !(cond)) { failed = step; why = (ret); } } while (0)
    if (!__atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE)) {
        printf("KEBAB GPUPERF: end; result=%d; the core is not serving\n", ENODEV);
        return;
    }
    __atomic_add_fetch(&ksv_tests, 1, __ATOMIC_RELAXED);
    OSDictionary *match = IOService::serviceMatching("AGXAccelerator");
    if (match) {
        service = IOService::copyMatchingService(match);
        match->release();
    }
    before = KSVSpacesUsed();
    /* 1-2: a client; its device */
    rt = service ? service->newUserClient(kernel_task, kernel_task, KGA_OPEN_TYPE, nullptr, &c) : kIOReturnNotFound;
    KPF_CHECK(!rt && c, rt ? rt : kIOReturnNotAttached);
    if (rt) {
        c = nullptr;
    }
    kga_device_info info = {};
    rt = c ? KSVCall(c, KGA_GET_DEVICE_INFO, nullptr, 0, &info, sizeof(info)) : kIOReturnNotOpen;
    KPF_CHECK(!rt && info.va_size >= 0x4000000, rt ? rt : kIOReturnNoSpace);
    /* 3: the command buffer's object, the GPU writing the reading into it too, mapped; 4: its memory */
    const uint64_t ib_bytes = 0x10000, ib_va = info.va_start + 0x100000;
    const uint32_t cmd_off = 0x1000, result_off = 0x8000;
    kga_handle h = {};
    rt = kIOReturnError;
    if (c && !failed) {
        kga_bo_alloc alloc = {};
        alloc.bytes = ib_bytes;
        alloc.align_log2 = 12;
        rt = KSVCall(c, KGA_BO_ALLOC, &alloc, sizeof(alloc), &h, sizeof(h));
        if (!rt) {
            kga_bo_map map = {};
            kga_bo_map_reply placed = {};
            map.handle = h.handle;
            map.iova = ib_va;
            map.permissions = 3;
            map.shareability = 3;
            rt = KSVCall(c, KGA_BO_MAP, &map, sizeof(map), &placed, sizeof(placed));
            rt = !rt && placed.iova != ib_va ? kIOReturnNoSpace : rt;
        }
    }
    KPF_CHECK(!rt && h.handle, rt ? rt : kIOReturnNoMemory);
    volatile uint32_t *ib_cpu = failed ? nullptr : KSVMemory(c, h.handle, ib_bytes, &mib, &rt);
    KPF_CHECK(ib_cpu, rt);
    if (ib_cpu) {
        for (uint32_t i = result_off / 4; i < result_off / 4 + KPF_R_WORDS; ++i) {
            ib_cpu[i] = 0;
        }
        KGMClean((uintptr_t)(ib_cpu + result_off / 4), 4 * KPF_R_WORDS);
    }
    /* 5: arming (the selects written) and a reading, or a reading alone, waited for */
    if (ib_cpu && !failed) {
        words = arming ? KPFArm(kpf_words) : 0;
        words += KPFReadWords(kpf_words + words, ib_va + result_off);
        rt = KSPRun(c, h.handle, ib_va, ib_cpu, cmd_off, kpf_words, words, &wall_us);
    }
    KPF_CHECK(ib_cpu && !rt, rt ? rt : kIOReturnIOError);
    if (ib_cpu && !failed) {
        KGMClean((uintptr_t)(ib_cpu + result_off / 4), 4 * KPF_R_WORDS);
        KPFRead(ib_cpu + result_off / 4, &kpf_now);
    }
    /* 6: no fault; 7: closed, the space back */
    if (c && !failed) {
        kga_status status = {};
        rt = KSVCall(c, KGA_GET_STATUS, nullptr, 0, &status, sizeof(status));
        faults = rt ? ~0ull : status.faults;
    }
    KPF_CHECK(c && !rt && !faults, rt ? rt : kIOReturnIOError);
    if (mib) {
        mib->release();
    }
    if (c) {
        c->clientClose();
        c->release();
    }
    after = KSVSpacesUsed();
    KPF_CHECK(after == before, kIOReturnStillOpen);
    if (service) {
        service->release();
    }
#undef KPF_CHECK
    if (!failed && arming) {
        kpf_base = kpf_now;
        kpf_armed = true;
        kpf_armed_at = mach_absolute_time();
        ++kpf_arms;
        printf("KEBAB GPUPERF: armed; arms=%u sel_ok=%u/%u first_bad=%u cntl=%#x sel0=%#x cycles=%llu ticks=%llu "
            "wall_us=%llu\n", kpf_arms, kpf_now.sel_ok, (unsigned)KPF_N, kpf_now.first_bad, kpf_now.cntl,
            kpf_now.sel0, (unsigned long long)kpf_now.cycles, (unsigned long long)kpf_now.ticks,
            (unsigned long long)wall_us);
    } else if (!failed) {
        uint64_t growth[KPF_N];
        stale = KPFSame(&kpf_base, &kpf_now) ? 0 : 1;
        if (stale) {
            kpf_armed = false;          /* the next GPUPERF arms again */
        }
        ++kpf_readings;
        const uint64_t ticks = kpf_now.ticks - kpf_base.ticks, cycles = kpf_now.cycles - kpf_base.cycles;
        printf("KEBAB GPUPERF: time; readings=%u since_ms=%llu ticks=%llu cycles=%llu khz=%llu sel_ok=%u/%u "
            "first_bad=%u cntl=%#x sel0=%#x stale=%u wall_us=%llu\n", kpf_readings,
            (unsigned long long)(KGFNs(kpf_armed_at, mach_absolute_time()) / 1000000),
            (unsigned long long)ticks, (unsigned long long)cycles, (unsigned long long)KPFKhz(cycles, ticks),
            kpf_now.sel_ok, (unsigned)KPF_N, kpf_now.first_bad, kpf_now.cntl, kpf_now.sel0, stale,
            (unsigned long long)wall_us);
        for (uint32_t i = 0; i < KPF_N; ++i) {
            growth[i] = kpf_now.ctr[i] - kpf_base.ctr[i];
        }
        for (uint32_t l = 0; l < KPF_LINES; ++l) {
            if (KPFFormat(kpf_line, &kpf_lines[l], growth)) {
                printf("%s\n", kpf_line);
            } else {
                ++unprinted;
            }
        }
    }
    printf("KEBAB GPUPERF: end; result=%d failed_step=%u why=%#x mode=%s words=%u faults=%llu spaces=%u,%u "
        "unprinted=%u\n", failed ? EIO : 0, failed, (unsigned)why, arming ? "arm" : "read", words,
        (unsigned long long)faults, before, after, unprinted);
}
#endif /* !KGF_HOST */
#endif /* KEBAB_NATIVE_A650_PERF_H */
