#!/bin/bash
# Host test of kebab 0096 (tools/patch-kebab-ddr-boot.py): the DDR vote at boot in the gpu-boot thread.
# KGBDdrWhich(), KGBDdrBoot(), KGBServe() and KGBServeLine() are lifted from the patched KebabGpuBoot.h as they are and run
# against stubbed serve steps, /chosen properties and a stubbed kebab_rpmh_ddr_command(). Checked: hios-ddr-boot 1 sends
# MC0MAX and 2 MC0BASE, once, after KGBServe()'s checks and before GPUMAP; any other value sends nothing; nothing is sent
# where the serve steps are skipped (a chain that failed, Wi-Fi still voting, no AGXAccelerator, hios-gpu-metal not 1 or
# 2); a failed vote never stops the serve steps; a failed step still stops them; the vote's line and the boot line's
# ddr=PROPERTY/RESULT. Then mutants of the header, each of which must fail. Built with AddressSanitizer and UBSan.
# Usage, in an empty directory: bash build.sh <KebabGpuBoot.h as 0096 left it>
set -u
[ $# -eq 1 ] || { echo "usage: build.sh KEBAB_GPU_BOOT_H" >&2; exit 2; }
[ -z "$(ls -A .)" ] || { echo "run in an empty directory" >&2; exit 2; }
cp "$1" header.h || exit 2
exec python3 -I - <<'PY'
import re, subprocess, sys

STUBS = r'''#include <cerrno>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>
enum { KGB_WIFI_NONE = 0, KGB_WIFI_VOTING = 1, KGB_WIFI_VOTED = 2 };
static std::string out;
static int test_printf(const char *fmt, ...)
{
    char b[512];
    va_list a;
    va_start(a, fmt);
    const int n = vsnprintf(b, sizeof b, fmt, a);
    va_end(a);
    out += b;
    return n;
}
#define printf test_printf
static std::vector<std::string> calls;
static std::map<std::string, uint32_t> chosen;
static uint32_t wifi = KGB_WIFI_VOTED, agx = 1;
static int vote_result = 0, step_fail = 0;
static uint64_t now_us = 0;
static uint64_t KGBNowUs(void) { return now_us += 7; }
static uint32_t KGBChosen(const char *p) { auto i = chosen.find(p); return i == chosen.end() ? 0 : i->second; }
static uint32_t KGBWifiVotes(void) { return wifi; }
extern "C" uint32_t kebab_gpu_accel_agx(void) { return agx; }
extern "C" int kebab_rpmh_ddr_command(uint32_t which) { calls.push_back(which == 0 ? "MC0MAX" : which == 1 ? "MC0BASE" : "BAD"); return vote_result; }
struct KGBServeStep { const char *name; void (*hold)(void); int (*result)(void); };
template <int I> static void hold() { calls.push_back(std::string("step") + char('0' + I)); }
template <int I> static int result() { return step_fail == I + 1 ? 5 : 0; }
static const KGBServeStep kgb_serve_steps[] = {
    {"GPUMAP", hold<0>, result<0>}, {"GPUFENCE", hold<1>, result<1>}, {"GPUFAST", hold<2>, result<2>}, {"GPUSERVE", hold<3>, result<3>}};
#define KGB_SERVE_STEPS (sizeof(kgb_serve_steps) / sizeof(kgb_serve_steps[0]))
'''

TESTS = r'''
static int fails = 0, checks = 0;
#define CHECK(c) do { ++checks; if (!(c)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
static const auto npos = std::string::npos;
static std::string joined() { std::string s; for (auto &c : calls) { s += c; s += ' '; } return s; }
static void reset()
{
    std::memset(&kgb_serve, 0, sizeof kgb_serve);
    calls.clear(); out.clear(); chosen.clear();
    wifi = KGB_WIFI_VOTED; agx = 1; vote_result = 0; step_fail = 0;
    chosen["hios-gpu-metal"] = 2;
}
int main()
{
    const std::string all = "step0 step1 step2 step3 ";
    reset(); chosen["hios-ddr-boot"] = 1; KGBServe(0); KGBServeLine();
    CHECK(joined() == "MC0MAX " + all);
    CHECK(kgb_serve.phase == KGBV_SERVING && kgb_serve.passed == 4 && kgb_serve.ddr == 1 && kgb_serve.ddr_result == 0);
    CHECK(out.find("KEBAB GPUBOOT: ddr vote MC0MAX; property=1 result=0 us=") != npos);
    CHECK(out.find(" ddr=1/0\n") != npos);
    reset(); chosen["hios-ddr-boot"] = 2; KGBServe(0); KGBServeLine();
    CHECK(joined() == "MC0BASE " + all);
    CHECK(out.find("KEBAB GPUBOOT: ddr vote MC0BASE; property=2 result=0 us=") != npos && out.find(" ddr=2/0\n") != npos);
    for (uint32_t p : {0u, 3u, 0xffffffffu}) {
        reset(); chosen["hios-ddr-boot"] = p; KGBServe(0); KGBServeLine();
        CHECK(joined() == all);
        CHECK(out.find("ddr vote") == npos && out.find(" ddr=" + std::to_string(p) + "/0\n") != npos);
    }
    reset(); KGBServe(0); CHECK(joined() == all);
    reset(); chosen["hios-ddr-boot"] = 1; KGBServe(5); CHECK(calls.empty() && kgb_serve.phase == KGBV_SKIPPED);
    reset(); chosen["hios-ddr-boot"] = 1; wifi = KGB_WIFI_VOTING; KGBServe(0); CHECK(calls.empty() && kgb_serve.phase == KGBV_SKIPPED);
    reset(); chosen["hios-ddr-boot"] = 1; agx = 0; KGBServe(0); CHECK(calls.empty() && kgb_serve.phase == KGBV_SKIPPED);
    for (uint32_t m : {0u, 3u}) {
        reset(); chosen["hios-ddr-boot"] = 1; chosen["hios-gpu-metal"] = m; KGBServe(0); CHECK(calls.empty());
    }
    reset(); chosen["hios-gpu-metal"] = 1; chosen["hios-ddr-boot"] = 1; KGBServe(0); CHECK(joined() == "MC0MAX " + all);
    reset(); chosen["hios-ddr-boot"] = 1; vote_result = -1; KGBServe(0); KGBServeLine();
    CHECK(joined() == "MC0MAX " + all);
    CHECK(kgb_serve.phase == KGBV_SERVING && kgb_serve.result == 0 && kgb_serve.passed == 4 && kgb_serve.ddr_result == -1);
    CHECK(out.find("ddr vote MC0MAX; property=1 result=-1") != npos && out.find(" ddr=1/-1\n") != npos);
    reset(); chosen["hios-ddr-boot"] = 1; step_fail = 2; KGBServe(0);
    CHECK(joined() == "MC0MAX step0 step1 " && kgb_serve.phase == KGBV_STOPPED && kgb_serve.failed_step == 2);
    std::fprintf(stderr, "%d checks, %d failed\n", checks, fails);
    return fails != 0;
}
'''

def lift(text):
    pieces = []
    for pat in (r'\nenum \{ KGBV_OFF = 0,[^\n]*\n', r'\nstatic struct \{\n.*?\n\} kgb_serve;\n',
                r'\nstatic inline int\nKGBDdrWhich\(uint32_t property\)\n\{\n.*?\n\}\n',
                r'\nstatic void\nKGBDdrBoot\(void\)\n\{\n.*?\n\}\n', r'\nstatic void\nKGBServe\(int chain\)\n\{\n.*?\n\}\n',
                r'\nstatic void\nKGBServeLine\(void\)\n\{\n.*?\n\}\n'):
        m = re.search(pat, text, re.S)
        if not m:
            raise SystemExit('not found: ' + pat)
        pieces.append(m.group(0))
    return STUBS + ''.join(pieces) + TESTS

def run(text, quiet):
    open('test.cpp', 'w').write(lift(text))
    c = subprocess.run(['c++', '-std=c++17', '-g', '-O1', '-Wall', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-o', 'test', 'test.cpp'], capture_output=True, text=True)
    if c.returncode:
        if not quiet:
            print(c.stderr[:3000])
        return False
    r = subprocess.run(['./test'], capture_output=True, text=True)
    if not quiet:
        print(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'no output')
    return r.returncode == 0

header = open('header.h').read()
print('0096 host test, unmutated:')
if not run(header, False):
    print('the unmutated test fails: no mutant run')
    sys.exit(1)
CALL = '    KGBDdrBoot();                       /* kebab 0096: before GPUMAP, never a stop */\n'
END = '    kgb_serve.elapsed_us = KGBNowUs() - kgb_serve.start_us;\n'
AGX = '    kgb_serve.agx = kebab_gpu_accel_agx();\n'
MUTANTS = [
    ('MAX and BASE swapped', [('return property == 1 ? 0 : property == 2 ? 1 : -1;', 'return property == 1 ? 1 : property == 2 ? 0 : -1;')]),
    ('a vote for any value', [('return property == 1 ? 0 : property == 2 ? 1 : -1;', 'return property == 2 ? 1 : 0;')]),
    ('the vote dropped', [(CALL, '')]),
    ('the vote after the steps', [(CALL, ''), (END, '    KGBDdrBoot();\n' + END)]),
    ('the vote before the checks', [(CALL, ''), (AGX, AGX + '    KGBDdrBoot();\n')]),
    ('a failed vote stops serving', [(CALL, CALL + '    if (kgb_serve.ddr_result) { kgb_serve.phase = KGBV_STOPPED; kgb_serve.result = kgb_serve.ddr_result; return; }\n')]),
    ('the result not kept', [('kgb_serve.ddr_result = kebab_rpmh_ddr_command((uint32_t)which);', '(void)kebab_rpmh_ddr_command((uint32_t)which);')]),
    ('the boot line swaps its ddr fields', [('kgb_serve.ddr,\n        kgb_serve.ddr_result);', 'kgb_serve.ddr_result,\n        kgb_serve.ddr);')]),
    ("the vote's line dropped", [('    printf("KEBAB GPUBOOT: ddr vote %s;', '    if (0) printf("KEBAB GPUBOOT: ddr vote %s;')]),
]
fails = 0
for name, pairs in MUTANTS:
    text = header
    for a, b in pairs:
        if text.count(a) != 1:
            print(f"mutant '{name}' NOT APPLIED"); fails = 1; break
        text = text.replace(a, b)
    else:
        if run(text, True):
            print(f"mutant '{name}' NOT caught"); fails = 1
        else:
            print(f"mutant '{name}' caught")
if not fails:
    print('all mutants caught')
sys.exit(fails)
PY
