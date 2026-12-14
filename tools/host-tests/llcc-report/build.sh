#!/bin/bash
# Host test of kebab 0097 (tools/kebab_llcc.c): the read-only system-cache and speed-bin report.
# kebab_llcc.c is built with -DKEBAB_LLCC_HOST (its kernel half left out) and kl_report() runs on a fake register
# file. Checked: every read is one the kernel's guard allows (kl_offset_ok) and in the expected set (each of the 16
# slices' status and two table words, the version, bank 0's status0, one QFPROM word, nothing else); the decoding of
# status, ways, mode, priority and capacity (KiB = lines x 64 x banks / 1024); the speed bin from byte 3 bits 7:5 and
# Android's table (0: 587, 1 and 2: 670, 3: 525 MHz); the QFPROM word itself never printed; the guard's edges. Then
# mutants of kebab_llcc.c, each of which must fail. Built with AddressSanitizer and UBSan.
# Usage, in an empty directory: bash build.sh <kebab_llcc.c>
set -u
[ $# -eq 1 ] || { echo "usage: build.sh KEBAB_LLCC_C" >&2; exit 2; }
[ -z "$(ls -A .)" ] || { echo "run in an empty directory" >&2; exit 2; }
cp "$1" llcc.c || exit 2
exec python3 -I - <<'PY'
import subprocess, sys

TEST = r'''#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <utility>
static std::string out;
static int test_printf(const char *fmt, ...)
{
    char b[512]; va_list a; va_start(a, fmt); int n = vsnprintf(b, sizeof b, fmt, a); va_end(a); out += b; return n;
}
#define printf test_printf
#define KEBAB_LLCC_HOST 1
#include "llcc.c"
#undef printf
static std::map<std::pair<int, uint32_t>, uint32_t> regs;
static std::set<std::pair<int, uint32_t>> seen;
static int bad = 0, qreads = 0;
static uint32_t fake(int region, uint32_t offset)
{
    if (!kl_offset_ok(region, offset)) ++bad;
    seen.insert({region, offset});
    if (region == KLR_QFPROM) ++qreads;
    auto i = regs.find({region, offset});
    return i == regs.end() ? 0 : i->second;
}
static int fails = 0, checks = 0;
#define CHECK(c) do { ++checks; if (!(c)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
static bool has(const std::string &s) { return out.find(s) != std::string::npos; }
static void run(uint32_t qword)
{
    regs.clear(); seen.clear(); out.clear(); bad = 0; qreads = 0;
    regs[{KLR_BCAST, 0x30000}] = 0x01020000;
    regs[{KLR_BANK0, 0x000c}] = 0x40000000;                   /* 4 banks */
    regs[{KLR_BCAST, 4 + 12 * 0x1000}] = 0x1;                  /* GPU active */
    regs[{KLR_BCAST, 0x21000 + 8 * 12}] = 0xfff0000;           /* bonus ways 0x0fff */
    regs[{KLR_BCAST, 0x21004 + 8 * 12}] = (4096u << 16) | (1u << 4) | 1u;   /* 4096 lines a bank, prio 1, mode 1 */
    regs[{KLR_BCAST, 4 + 11 * 0x1000}] = 0x2;                  /* GPUHTW deactivated */
    regs[{KLR_BCAST, 4 + 1 * 0x1000}] = 0x1;                   /* CPUSS active */
    regs[{KLR_BCAST, 0x21004 + 8 * 1}] = (12288u << 16) | (1u << 3) | (1u << 2);   /* fixed, probe */
    regs[{KLR_QFPROM, 0x198}] = qword;
    kl_report(fake);
}
int main()
{
    run(0x6abcdef1u);                                          /* byte 3 0x6a: bits 7:5 = 3 */
    CHECK(bad == 0);
    std::set<std::pair<int, uint32_t>> want = {{KLR_BCAST, 0x30000}, {KLR_BANK0, 0x000c}, {KLR_QFPROM, 0x198}};
    for (uint32_t id : {1u, 2u, 6u, 10u, 11u, 12u, 13u, 15u, 16u, 17u, 22u, 23u, 24u, 28u, 30u, 31u}) {
        want.insert({KLR_BCAST, 4 + id * 0x1000}); want.insert({KLR_BCAST, 0x21000 + 8 * id}); want.insert({KLR_BCAST, 0x21004 + 8 * id});
    }
    CHECK(seen == want);
    CHECK(qreads == 1);
    CHECK(has("KEBAB LLCC: hw_info 0x01020000; status0 0x40000000: 4 banks\n"));
    CHECK(has("slice 12 GPU     status 0x00000001 (active 1, deactivated 0); ways res 0x0000 bonus 0x0fff; mode 1 probe 0 fixed 0 prio 1; cap 4096 lines a bank, 1024 KiB (Linux 1024)\n"));
    CHECK(has("slice 11 GPUHTW  status 0x00000002 (active 0, deactivated 1);"));
    CHECK(has("slice  1 CPUSS   status 0x00000001 (active 1, deactivated 0); ways res 0x0000 bonus 0x0000; mode 0 probe 1 fixed 1 prio 0; cap 12288 lines a bank, 3072 KiB (Linux 3072)\n"));
    CHECK(has("slice 31 WRCACHE status 0x00000000 (active 0, deactivated 0);"));
    CHECK(has("KEBAB LLCC: 2 of 16 slices active, 2 with a table entry; GPU 1, GPUHTW 0, CPUSS 1\n"));
    CHECK(has("KEBAB GPU BIN: speed bin 3 (QFPROM 0x19b bits 7:5); Android's table for it tops at 525 MHz"));
    CHECK(!has("6abcdef1") && !has("6ABCDEF1") && !has("abcdef") && !has("1790045937"));
    for (auto [q, bin, mhz] : {std::tuple{0x1fffffffu, 0u, 587u}, {0x3fffffffu, 1u, 670u}, {0x5fffffffu, 2u, 670u},
                                {0x7fffffffu, 3u, 525u}, {0x9fffffffu, 4u, 0u}, {0xe0000000u, 7u, 0u}}) {
        run(q);
        CHECK(has("speed bin " + std::to_string(bin) + " (QFPROM") && has("tops at " + std::to_string(mhz) + " MHz"));
    }
    CHECK(kl_offset_ok(KLR_BCAST, 0x33ffc) && !kl_offset_ok(KLR_BCAST, 0x34000) && !kl_offset_ok(KLR_BCAST, 0x33ffe));
    CHECK(kl_offset_ok(KLR_BANK0, 0x3ffc) && !kl_offset_ok(KLR_BANK0, 0x4000) && !kl_offset_ok(KLR_QFPROM, 0x4000));
    CHECK(!kl_offset_ok(-1, 0) && !kl_offset_ok(3, 0) && !kl_offset_ok(KLR_QFPROM, 0x199));
    std::fprintf(stderr, "%d checks, %d failed\n", checks, fails);
    return fails != 0;
}
'''

def run(src, quiet):
    open('llcc.c', 'w').write(src)
    open('test.cpp', 'w').write(TEST)
    c = subprocess.run(['c++', '-std=c++17', '-g', '-O1', '-Wall', '-Werror', '-Wno-unused-function',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-o', 'test', 'test.cpp'],
                       capture_output=True, text=True)
    if c.returncode:
        if not quiet:
            print(c.stderr[:3000])
        return False
    r = subprocess.run(['./test'], capture_output=True, text=True)
    if not quiet:
        print(r.stderr.strip()[-2000:] if r.stderr.strip() else 'no output')
    return r.returncode == 0

src = open('llcc.c').read()
print('0097 host test, unmutated:')
if not run(src, False):
    print('the unmutated test fails: no mutant run')
    sys.exit(1)
MUTANTS = [
    ('speed bin from bits 6:4', [('return (word >> 29) & 7u;', 'return (word >> 28) & 7u;')]),
    ('bin 3 allowed 670 MHz', [('(bin == 1 || bin == 2) ? 670u : bin == 3 ? 525u', '(bin == 1 || bin == 2 || bin == 3) ? 670u : 0')]),
    ('active read from bit 1', [('active += st & 1u;', 'active += (st >> 1) & 1u;')]),
    ('capacity without the banks', [('lines * 64u * banks / 1024u', 'lines * 64u / 1024u')]),
    ('the two table words swapped', [('#define KL_ATTR0n(n)    (0x21000u + 8u * (n))', '#define KL_ATTR0n(n)    (0x21004u + 8u * (n))'),
                                     ('#define KL_ATTR1n(n)    (0x21004u + 8u * (n))', '#define KL_ATTR1n(n)    (0x21000u + 8u * (n))')]),
    ('status without its +4', [('#define KL_STATUSn(n)   (4u + (n) * 0x1000u)', '#define KL_STATUSn(n)   ((n) * 0x1000u)')]),
    ('the fuse word printed', [('bin, kl_bin_max_mhz(bin));', 'bin, kl_bin_max_mhz(bin));\n\tprintf("KEBAB GPU BIN: word 0x%08x\\n", rd(KLR_QFPROM, KL_BIN_WORD));')]),
    ('the guard one word long', [('offset <= kl_size[region] - 4u', 'offset <= kl_size[region]')]),
    ('the guard ignores alignment', [('(offset & 3u) == 0 && ', '')]),
    ('slice 11 left out', [('{ 11, "GPUHTW", 1024 }, ', '')]),
    ('bank count from the wrong bits', [('(status0 >> 28) & 0xfu', '(status0 >> 24) & 0xfu')]),
    ('a stray read past the map', [('const uint32_t version = rd(KLR_BCAST, KL_HW_INFO);', 'const uint32_t version = rd(KLR_BCAST, KL_HW_INFO) | (rd(KLR_BCAST, 0x34000) & 0);')]),
]
fails = 0
for name, pairs in MUTANTS:
    text = src
    for a, b in pairs:
        if text.count(a) != 1:
            print(f"mutant '{name}' NOT APPLIED"); fails = 1; break
        text = text.replace(a, b)
    else:
        if run(text, True):
            print(f"mutant '{name}' NOT caught"); fails = 1
        else:
            print(f"mutant '{name}' caught")
open('llcc.c', 'w').write(src)
if not fails:
    print('all mutants caught')
sys.exit(fails)
PY
