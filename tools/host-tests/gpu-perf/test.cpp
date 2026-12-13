// Host test of kebab 0094 and 0095 (tools/patch-kebab-gpu-perf.py, then tools/patch-kebab-gpu-perf-split.py, whose
// countables these are): GPUPERF's words, run on a model of the CP, and its
// reading and lines. The patched KebabNativeA650Perf.h is included as the kernel has it (KGF_HOST leaves out the
// kernel's part), with the CP's packet headers lifted from KebabA650CpCore.h (cp.inc) and Mesa's countables by name
// (mesa_countables.inc, generated from a6xx_perfcntrs.xml). Everything this test expects of a register or a
// countable is written here apart from the header, from Mesa's a6xx.xml and a6xx_perfcntrs.xml.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <vector>

#define KGF_HOST 1
#include "cp.inc"
#include "KebabNativeA650Perf.h"
#include "mesa_countables.inc"

static int failures;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); ++failures; } } while (0)

// Mesa's a6xx.xml: each block's select array, counter array (64-bit pairs) and length; the selects not to touch
struct Block { const char *name; uint32_t sel, ctr, len, reserved_first; unsigned countables; };
static const Block blocks[] = {
    {"rbbm", 0x0507, 0x041c, 4, 0, 14},
    {"cp", 0x08d0, 0x0400, 14, 1, 50},     // SEL_0 is the init list's cycle counter
    {"sp", 0xae10, 0x04a6, 24, 1, 85},     // Mesa reserves SEL_0
    {"tp", 0xb610, 0x048e, 12, 0, 57},
    {"rb", 0x8e10, 0x04d6, 8, 0, 48},
    {"ccu", 0x8e18, 0x045c, 5, 0, 29},
    {"uche", 0x0e1c, 0x0476, 12, 0, 40},
};
// The countables meant, by Mesa's names, in the header's order
static const char *const meant[KPF_N] = {
    "PERF_RBBM_STATUS_MASKED", "PERF_RBBM_PC_DCALL_BUSY", "PERF_RBBM_UCHE_BUSY", "PERF_RBBM_VBIF_BUSY",
    "PERF_CP_BUSY_GFX_CORE_IDLE", "PERF_CP_BUSY_CYCLES", "PERF_CP_CACHE_FLUSH", "PERF_CP_SQE_PM4_WFI_STALL",
    "PERF_CP_SQE_SYS_WFI_STALL",
    "PERF_SP_BUSY_CYCLES", "PERF_SP_ALU_WORKING_CYCLES", "PERF_SP_EFU_WORKING_CYCLES", "PERF_SP_STALL_CYCLES_VPC",
    "PERF_SP_STALL_CYCLES_TP", "PERF_SP_STALL_CYCLES_UCHE", "PERF_SP_STALL_CYCLES_RB", "PERF_SP_NON_EXECUTION_CYCLES",
    "PERF_SP_WAVE_CONTEXTS", "PERF_SP_WAVE_CONTEXT_CYCLES", "PERF_SP_FS_STAGE_DURATION_CYCLES",
    "PERF_SP_VS_STAGE_DURATION_CYCLES", "PERF_SP_VS_INSTRUCTIONS", "PERF_SP_FS_INSTRUCTIONS",
    "PERF_SP_FS_STAGE_FULL_ALU_INSTRUCTIONS", "PERF_SP_FS_STAGE_HALF_ALU_INSTRUCTIONS",
    "PERF_SP_FS_STAGE_EFU_INSTRUCTIONS", "PERF_SP_FS_STAGE_TEX_INSTRUCTIONS", "PERF_SP_FS_STAGE_BARY_INSTRUCTIONS",
    "PERF_SP_ICL1_MISSES", "PERF_SP_ANY_EU_WORKING", "PERF_SP_WORKING_EU", "PERF_SP_STARVE_CYCLES_HLSQ",
    "PERF_TP_BUSY_CYCLES", "PERF_TP_STALL_CYCLES_UCHE", "PERF_TP_2D_OUTPUT_PIXELS", "PERF_TP_2D_OUTPUT_PIXELS_POINT",
    "PERF_TP_L1_CACHELINE_REQUESTS", "PERF_TP_L1_CACHELINE_MISSES", "PERF_TP_OUTPUT_PIXELS",
    "PERF_TP_FILTER_WORKLOAD_16BIT", "PERF_TP_FILTER_WORKLOAD_32BIT", "PERF_TP_QUADS_RECEIVED",
    "PERF_TP_2D_OUTPUT_PIXELS_BILINEAR", "PERF_TP_STARVE_CYCLES_UCHE",
    "PERF_RB_BUSY_CYCLES", "PERF_RB_STALL_CYCLES_CCU", "PERF_RB_2D_STARVE_CYCLES_SRC", "PERF_RB_C_READ",
    "PERF_RB_C_WRITE", "PERF_RB_3D_PIXELS", "PERF_RB_2D_ALIVE_CYCLES", "PERF_RB_2D_VALID_PIXELS",
    "PERF_CCU_BUSY_CYCLES", "PERF_CCU_2D_RD_REQ", "PERF_CCU_COLOR_BLOCKS",
    "PERF_CCU_COLOR_BLOCK_HIT", "PERF_CCU_2D_WR_REQ",
    "PERF_UCHE_BUSY_CYCLES", "PERF_UCHE_STALL_CYCLES_ARBITER", "PERF_UCHE_VBIF_LATENCY_CYCLES",
    "PERF_UCHE_VBIF_LATENCY_SAMPLES", "PERF_UCHE_VBIF_READ_BEATS_TP", "PERF_UCHE_VBIF_READ_BEATS_CH0",
    "PERF_UCHE_VBIF_READ_BEATS_CH1", "PERF_UCHE_READ_REQUESTS_TP", "PERF_UCHE_EVICTS",
    "PERF_UCHE_VBIF_STALL_WRITE_DATA", "PERF_UCHE_RAM_READ_REQ", "PERF_UCHE_RAM_WRITE_REQ",
};
static const char *const meant_block[KPF_N] = {
    "rbbm", "rbbm", "rbbm", "rbbm", "cp", "cp", "cp", "cp", "cp",
    "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp", "sp",
    "sp", "sp", "sp", "sp", "sp",
    "tp", "tp", "tp", "tp", "tp", "tp", "tp", "tp", "tp", "tp", "tp", "tp",
    "rb", "rb", "rb", "rb", "rb", "rb", "rb", "rb", "ccu", "ccu", "ccu", "ccu", "ccu",
    "uche", "uche", "uche", "uche", "uche", "uche", "uche", "uche", "uche", "uche", "uche", "uche",
};

static int mesa_value(const char *name)
{
    for (const auto &c : mesa_countables) {
        if (!std::strcmp(c.name, name)) {
            return (int)c.value;
        }
    }
    return -1;
}
static const Block *block_named(const char *name)
{
    for (const auto &b : blocks) {
        if (!std::strcmp(b.name, name)) {
            return &b;
        }
    }
    return nullptr;
}
// Odd parity, as Linux's PM4_PARITY, apart from the CP code's KCPOdd
static uint32_t parity(uint32_t v)
{
    return (0x9669u >> (0xfu & (v ^ (v >> 4) ^ (v >> 8) ^ (v >> 12) ^ (v >> 16) ^ (v >> 20) ^ (v >> 24) ^ (v >> 28)))) & 1u;
}

// The CP model: a register file, the registers written, memory by address, the waits for idle
struct Model {
    std::map<uint32_t, uint32_t> regs;
    std::vector<std::pair<uint32_t, uint32_t>> writes;      // in order
    std::map<uint64_t, uint32_t> mem;
    std::vector<uint32_t> waits;                            // the word index of each wait for idle
    bool bad = false;
    void run(const uint32_t *w, uint32_t n)
    {
        for (uint32_t i = 0; i < n && !bad;) {
            const uint32_t h = w[i];
            if ((h >> 28) == 4) {
                const uint32_t cnt = h & 0x7f, reg = (h >> 8) & 0x3ffff;
                if (((h >> 7) & 1) != parity(cnt) || ((h >> 27) & 1) != parity(reg) || !cnt || i + 1 + cnt > n) {
                    bad = true;
                    break;
                }
                for (uint32_t k = 0; k < cnt; ++k) {
                    regs[reg + k] = w[i + 1 + k];
                    writes.push_back({reg + k, w[i + 1 + k]});
                }
                i += 1 + cnt;
            } else if ((h >> 28) == 7) {
                const uint32_t cnt = h & 0x3fff, op = (h >> 16) & 0x7f;
                if (((h >> 15) & 1) != parity(cnt) || ((h >> 23) & 1) != parity(op) || i + 1 + cnt > n) {
                    bad = true;
                    break;
                }
                if (op == 0x26 && cnt == 0) {
                    waits.push_back(i);
                } else if (op == 0x3e && cnt == 3) {
                    const uint32_t d = w[i + 1], reg = d & 0x3ffff, count = (d >> 18) & 0xfff, wide = (d >> 30) & 1;
                    const uint64_t va = (uint64_t)w[i + 2] | (uint64_t)w[i + 3] << 32;
                    if (!count || (wide && count != 2) || (d & 0x80000000u)) {
                        bad = true;
                        break;
                    }
                    for (uint32_t k = 0; k < count; ++k) {
                        mem[va + 4 * k] = regs.count(reg + k) ? regs[reg + k] : 0;
                    }
                } else {
                    bad = true;
                    break;
                }
                i += 1 + cnt;
            } else {
                bad = true;
            }
        }
    }
};

static void fill(Model &m)
{
    // every counter pair a value of its own, the high words too; the cycle and always-on counters; CNTL 1, SEL_0 0
    for (uint32_t r = 0x400; r < 0x4fa; r += 2) {
        m.regs[r] = 0x10000000u + r * 7919u;
        m.regs[r + 1] = 0x100u + r;
    }
    m.regs[0x980] = 0xabcd0123u;
    m.regs[0x981] = 0x42u;
    m.regs[0x500] = 1;
    m.regs[0x8d0] = 0;
}
static uint64_t pair(Model &m, uint32_t r) { return (uint64_t)m.regs[r] | (uint64_t)m.regs[r + 1] << 32; }

int main()
{
    // 1. The tables: every counter's countable is Mesa's for the name meant, in the block meant; each block's
    //    counters together, within its select array and not on a select left alone; the lines cover each once
    {
        uint32_t i = 0;
        CHECK(sizeof(kpf_counters) / sizeof(kpf_counters[0]) == KPF_N);
        for (uint32_t g = 0; g < KPF_GROUPS; ++g) {
            const Block *b = block_named(kpf_groups[g].name);
            CHECK(b);
            if (!b) {
                continue;
            }
            CHECK(kpf_groups[g].sel == b->sel && kpf_groups[g].ctr == b->ctr);
            CHECK(kpf_groups[g].first >= b->reserved_first);
            CHECK(kpf_groups[g].first + kpf_groups[g].n <= b->len);
            for (uint32_t k = 0; k < kpf_groups[g].n; ++k, ++i) {
                CHECK(i < KPF_N && kpf_counters[i].group == g);
                CHECK(!std::strcmp(meant_block[i], b->name));
                CHECK(kpf_counters[i].countable < b->countables);
                const int v = mesa_value(meant[i]);
                CHECK(v >= 0 && (uint32_t)v == kpf_counters[i].countable);
                if (v < 0 || (uint32_t)v != kpf_counters[i].countable) {
                    std::printf("  counter %u (%s): %u, Mesa %s = %d\n", i, kpf_counters[i].key,
                        kpf_counters[i].countable, meant[i], v);
                }
                for (uint32_t j = i - k; j < i; ++j) {
                    CHECK(std::strcmp(kpf_counters[j].key, kpf_counters[i].key));
                    CHECK(kpf_counters[j].countable != kpf_counters[i].countable);
                }
            }
        }
        CHECK(i == KPF_N);
        uint32_t next = 0;
        for (uint32_t l = 0; l < KPF_LINES; ++l) {
            CHECK(kpf_lines[l].first == next && kpf_lines[l].n);
            next += kpf_lines[l].n;
        }
        CHECK(next == KPF_N);
    }
    // 2. The arming and a reading on the model: the arming writes exactly the 69 selects meant, each its countable,
    //    between two waits for idle (the first word and the last); the reading lands every count where KPFRead
    //    takes it; the selects read back
    {
        std::vector<uint32_t> w(KPF_MAX_WORDS + 8, 0xdeadbeefu);
        const uint32_t armed = KPFArm(w.data());
        CHECK(armed == KPF_ARM_WORDS);
        const uint64_t va = 0x123400008000ull;
        const uint32_t read = KPFReadWords(w.data() + armed, va);
        CHECK(read == KPF_READ_WORDS);
        CHECK(armed + read <= KPF_MAX_WORDS && w[KPF_MAX_WORDS] == 0xdeadbeefu);
        Model m;
        fill(m);
        m.run(w.data(), armed);
        CHECK(!m.bad);
        CHECK(m.waits.size() == 2 && m.waits[0] == 0 && m.waits[1] == armed - 1);
        std::map<uint32_t, uint32_t> want;
        for (uint32_t i = 0; i < KPF_N; ++i) {
            const Block *b = block_named(meant_block[i]);
            uint32_t k = 0;
            for (uint32_t j = 0; j < i; ++j) {
                k += !std::strcmp(meant_block[j], meant_block[i]);
            }
            want[b->sel + b->reserved_first + k] = (uint32_t)mesa_value(meant[i]);
        }
        CHECK(want.size() == KPF_N && m.writes.size() == KPF_N);
        for (const auto &wr : m.writes) {
            CHECK(want.count(wr.first) && want[wr.first] == wr.second);
            CHECK(wr.first != 0x8d0 && wr.first != 0xae10 && wr.first != 0x500);
        }
        const auto writes_before = m.writes.size();
        m.run(w.data() + armed, read);
        CHECK(!m.bad && m.writes.size() == writes_before && m.waits.size() == 2);   // a reading writes nothing
        std::vector<uint32_t> r(KPF_R_WORDS, 0);
        for (uint32_t i = 0; i < KPF_R_WORDS; ++i) {
            CHECK(m.mem.count(va + 4 * i));
            r[i] = m.mem.count(va + 4 * i) ? m.mem[va + 4 * i] : 0;
        }
        CHECK(m.mem.size() == KPF_R_WORDS);       // nothing outside the reading
        KPFSample s;
        KPFRead(r.data(), &s);
        CHECK(s.ticks == pair(m, 0x980) && s.cycles == pair(m, 0x400));
        for (uint32_t i = 0; i < KPF_N; ++i) {
            const Block *b = block_named(meant_block[i]);
            uint32_t k = 0;
            for (uint32_t j = 0; j < i; ++j) {
                k += !std::strcmp(meant_block[j], meant_block[i]);
            }
            CHECK(s.ctr[i] == pair(m, b->ctr + 2 * (b->reserved_first + k)));
        }
        CHECK(s.sel_ok == KPF_N && s.first_bad == KPF_N && s.cntl == 1 && s.sel0 == 0);
        // KPFSame: the same selects; one select, CNTL or SEL_0 changed is not
        KPFSample t = s;
        CHECK(KPFSame(&s, &t));
        t.sel[40] ^= 1;
        CHECK(!KPFSame(&s, &t));
        t = s;
        t.cntl = 0;
        CHECK(!KPFSame(&s, &t));
        t = s;
        t.sel0 = 2;
        CHECK(!KPFSame(&s, &t));
        // A reading of a GPU whose selects were reset (a recovery): sel_ok 0, the first bad the first counter
        Model z;
        fill(z);
        z.run(w.data() + armed, read);
        std::vector<uint32_t> rz(KPF_R_WORDS, 0);
        for (uint32_t i = 0; i < KPF_R_WORDS; ++i) {
            rz[i] = z.mem[va + 4 * i];
        }
        KPFSample sz;
        KPFRead(rz.data(), &sz);
        uint32_t zero_countables = 0;
        for (uint32_t i = 0; i < KPF_N; ++i) {
            zero_countables += kpf_counters[i].countable == 0;
        }
        CHECK(sz.sel_ok == zero_countables && sz.first_bad == 0 && !KPFSame(&s, &sz));
    }
    // 3. The buffer: the words at 0x1000 stay below the reading at 0x8000, which fits the 64 KiB object
    CHECK(0x1000 + 4 * KPF_MAX_WORDS <= 0x8000);
    CHECK(0x8000 + 4 * KPF_R_WORDS <= 0x10000);
    // 4. The lines: with 16-digit growths every line fits the kernel's 255 bytes; a line too long is refused, not
    //    cut; one line's text exactly; the clock
    {
        uint64_t g[KPF_N];
        char buf[KPF_LINE + 16];
        std::memset(buf, 'x', sizeof buf);
        size_t longest = 0;
        for (uint32_t i = 0; i < KPF_N; ++i) {
            g[i] = 9999999999999999ull;
        }
        for (uint32_t l = 0; l < KPF_LINES; ++l) {
            const uint32_t n = KPFFormat(buf, &kpf_lines[l], g);
            CHECK(n && n <= 255 && std::strlen(buf) == n);
            longest = n > longest ? n : longest;
        }
        CHECK(buf[KPF_LINE] == 'x');
        for (uint32_t i = 0; i < KPF_N; ++i) {
            g[i] = UINT64_MAX;
        }
        uint32_t refused = 0;
        for (uint32_t l = 0; l < KPF_LINES; ++l) {
            const uint32_t n = KPFFormat(buf, &kpf_lines[l], g);
            refused += n == 0;
            CHECK(n == 0 || (n <= 255 && std::strlen(buf) == n));
        }
        CHECK(buf[KPF_LINE] == 'x');
        for (uint32_t i = 0; i < KPF_N; ++i) {
            g[i] = i;
        }
        CHECK(KPFFormat(buf, &kpf_lines[1], g) && !std::strcmp(buf,
            "KEBAB GPUPERF: cp; core_idle=4 busy=5 flush=6 wfi=7 sys_wfi=8"));
        CHECK(KPFKhz(587000000ull, 19200000ull) == 587000 && KPFKhz(305000000ull * 3, 19200000ull * 3) == 305000 && KPFKhz(5, 0) == 0);
        std::printf("longest line %zu bytes at 16 digits; %u of %u lines refused at 20\n", longest, refused,
            (unsigned)KPF_LINES);
    }
    if (failures) {
        std::printf("%d failures\n", failures);
        return 1;
    }
    std::printf("gpu-perf: all passed (%u counters, %u + %u words)\n", (unsigned)KPF_N, (unsigned)KPF_ARM_WORDS,
        (unsigned)KPF_READ_WORDS);
    return 0;
}
