#!/bin/bash
# Host test of kebab 0098: the system cache for the GPU.
#  1. kebab_llcc_boot.c (built with -DKEBAB_LLCC_BOOT_HOST): kb_setup() on a model of the cache controller. Levels 1
#     and 2 write exactly Android's table words, the three global words (only their own bits changed) and 3 then 2
#     to each ACT_CTRL, every write allowed by kb_write_ok(); a cache not as run 159 read it, or a slice not as the
#     boot left it, gets no write at all; a word that does not stick and an activation that never finishes stop it;
#     levels 0, 3 touch nothing; the lines.
#  2. The CP start (KebabA650CpCore.h, patched) run on a model GPU whose every store must be the one the native
#     adapter expects next (KebabNativeA650Cp.h's KCPNativeExpectedWrite, lifted from the patched file): with the
#     slice IDs off, the 148 stores equal those of the unpatched adapter; on, 149, the one more being
#     GBIF_SCACHE_CNTL1 just after the hardware table, its other bits kept; a value that does not stick stops it.
# Then mutants, each of which must fail. Built with AddressSanitizer and UBSan.
# Usage, in an empty directory: bash build.sh <patched tree> <unpatched tree>
set -u
[ $# -eq 2 ] || { echo "usage: build.sh PATCHED_TREE UNPATCHED_TREE" >&2; exit 2; }
[ -z "$(ls -A .)" ] || { echo "run in an empty directory" >&2; exit 2; }
P=$1; U=$2
cp "$P/osfmk/kern/kebab_llcc_boot.c" boot.c && cp "$P/osfmk/kern/KebabA650CpCore.h" core.h &&
cp "$P/osfmk/kern/KebabA650CpRegisters.h" KebabA650CpRegisters.h && cp "$P/iokit/Kernel/arm/KebabNativeA650Cp.h" native.h &&
cp "$U/iokit/Kernel/arm/KebabNativeA650Cp.h" native-before.h || exit 2
exec python3 -I - <<'PY'
import re, subprocess, sys

def lift(text, start):
    i = text.index(start)
    j = text.index('\n}\n', i)
    return text[i:j + 3]

BOOT_TEST = r'''#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static char out[16384]; static size_t outn;
static int test_printf(const char *fmt, ...)
{ va_list a; va_start(a, fmt); int n = vsnprintf(out + outn, sizeof out - outn, fmt, a); va_end(a); outn += (size_t)n; return n; }
#define printf test_printf
#define KEBAB_LLCC_BOOT_HOST 1
#include "boot.c"
#undef printf
#define NREG 64
static struct { int region; uint32_t off, val; } reg[NREG]; static int nreg;
static struct { uint32_t off, val; } wlog[64]; static int nw, bad, reads, delays, stuck_off, never, zero_only;
static uint32_t level_now; static int act_pending[32], act_armed[32];
static uint32_t *slot(int region, uint32_t off)
{ for (int i = 0; i < nreg; i++) if (reg[i].region == region && reg[i].off == off) return &reg[i].val;
  reg[nreg].region = region; reg[nreg].off = off; reg[nreg].val = 0; return &reg[nreg++].val; }
static uint32_t rd(int region, uint32_t off)
{ ++reads; if (!kb_offset_ok(region, off)) ++bad;
  if (region == KB_BCAST && off >= 4 && off < 0x20000 && (off & 0xfff) == 4) { int id = (int)(off >> 12);
    if (act_pending[id] > 0) { if (--act_pending[id] == 0 && !never) *slot(region, off) = zero_only ? 0 : 1; } }
  return *slot(region, off); }
static void wr(int region, uint32_t off, uint32_t v)
{ if (!kb_write_ok(region, off, v, level_now)) ++bad; if (nw < 64) { wlog[nw].off = off; wlog[nw].val = v; } ++nw;
  if (region == KB_BCAST && off < 0x20000 && (off & 0xfff) == 0) { int id = (int)(off >> 12);
    if (v == 3) act_armed[id] = 1; else if (v == 2 && act_armed[id]) { act_pending[id] = 3; act_armed[id] = 0; } return; }
  if ((int)off == stuck_off) return; *slot(region, off) = v; }
static void dl(uint32_t us) { (void)us; ++delays; }
static const struct kb_ops ops = { rd, wr, dl };
static const uint32_t ids[] = {1,2,6,10,11,12,13,15,16,17,22,23,24,28,30,31};
static void fresh(void)
{ nreg = 0; nw = bad = reads = delays = 0; stuck_off = -1; never = zero_only = 0; outn = 0; out[0] = 0;
  memset(act_pending, 0, sizeof act_pending); memset(act_armed, 0, sizeof act_armed);
  *slot(KB_BCAST, KB_HW_INFO) = 0x02000000; *slot(KB_BANK0, KB_STATUS0) = 0x404004c1;
  for (unsigned i = 0; i < 16; i++) *slot(KB_BCAST, KB_STATUSn(ids[i])) = 2; }
static int fails, checks;
#define CHECK(c) do { ++checks; if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
static int wrote(uint32_t off, uint32_t val) { for (int i = 0; i < nw && i < 64; i++) if (wlog[i].off == off && wlog[i].val == val) return 1; return 0; }
static int run(uint32_t level, struct kb_state *st) { level_now = level; return kb_setup(&ops, level, st); }
int main(void)
{
  struct kb_state st;
  fresh(); int r = run(1, &st);
  CHECK(r == KB_OK && bad == 0);
  CHECK(nw == 4 + 3 + 4);
  CHECK(wrote(0x21004 + 8*11, 0x10000018) && wrote(0x21000 + 8*11, 0x0fff0000));
  CHECK(wrote(0x21004 + 8*12, 0x10000010) && wrote(0x21000 + 8*12, 0x0fff0000));
  CHECK(wrote(0x21f00, 0) && wrote(0x21f04, 0x1800) && wrote(0x21f20, 0x1000));
  CHECK(wlog[7].off == 11*0x1000 && wlog[7].val == 3 && wlog[8].off == 11*0x1000 && wlog[8].val == 2);
  CHECK(wlog[9].off == 12*0x1000 && wlog[9].val == 3 && wlog[10].off == 12*0x1000 && wlog[10].val == 2);
  CHECK(st.s[0].status_after == 1 && st.s[1].status_after == 1 && st.s[0].polls == 2 && delays == 4);
  CHECK(*slot(KB_BCAST, KB_STATUSn(1)) == 2 && *slot(KB_BCAST, KB_ATTR1n(1)) == 0);   /* level 1 leaves the CPUs' alone */
  kb_print(&st, r, 1, 0, 42);
  CHECK(strstr(out, "KEBAB LLCC BOOT: level 1; hw_info 0x02000000, 4 banks; before: dis_cap 0x00000000 pcb 0x00000000 wrsc 0x00000000\n") != 0);
  CHECK(strstr(out, "KEBAB LLCC BOOT: slice 12 GPU     status 0x00000002 -> 0x00000001 after 2 polls; attr1 0x10000010 attr0 0x0fff0000 (were 0x00000000 0x00000000)\n") != 0);
  CHECK(strstr(out, "after: dis_cap 0x00000000 pcb 0x00001800 wrsc 0x00001000; gpu level 1; touched 1; refused 0; us 42\n") != 0);
  CHECK(strstr(out, "CPUSS") == 0);

  fresh(); *slot(KB_BCAST, KB_DIS_CAP) = 0x1804; *slot(KB_BCAST, KB_PCB_ACT) = 0xc0000001; *slot(KB_BCAST, KB_WRSC_EN) = 0x80000006;
  r = run(2, &st);
  CHECK(r == KB_OK && bad == 0 && nw == 10 + 3 + 10);
  CHECK(wrote(0x21004 + 8*1, 0x30000018) && wrote(0x21004 + 8*13, 0x10000018) && wrote(0x21004 + 8*31, 0x04000018));
  /* bits 30, 2, 0: not this level's, kept; 31 and 1: its own, set as Android's rows say (31 retains nothing) */
  CHECK(st.dis1 == 0x4 && st.pcb1 == 0x40001803 && st.wrsc1 == 0x1004);
  for (unsigned i = 0; i < 5; i++) CHECK(st.s[i].status_after == 1);

  fresh(); *slot(KB_BCAST, KB_STATUSn(12)) = 1; r = run(1, &st);
  CHECK(r == KB_NOT_FRESH && nw == 0 && !st.touched);
  fresh(); *slot(KB_BCAST, KB_ATTR0n(11)) = 0x0fff0000; r = run(1, &st); CHECK(r == KB_NOT_FRESH && nw == 0);
  fresh(); *slot(KB_BCAST, KB_ATTR1n(31)) = 5; r = run(2, &st); CHECK(r == KB_NOT_FRESH && nw == 0);
  fresh(); *slot(KB_BCAST, KB_HW_INFO) = 0x02010000; r = run(1, &st); CHECK(r == KB_NOT_THIS && nw == 0);
  fresh(); *slot(KB_BANK0, KB_STATUS0) = 0x204004c1; r = run(1, &st); CHECK(r == KB_NOT_THIS && nw == 0);
  fresh(); r = run(0, &st); CHECK(r == KB_NO_LEVEL && nw == 0 && reads == 0);
  fresh(); r = run(3, &st); CHECK(r == KB_NO_LEVEL && nw == 0 && reads == 0);
  fresh(); stuck_off = 0x21004 + 8*12; r = run(1, &st); CHECK(r == KB_TABLE && bad == 0);
  CHECK(!wrote(11*0x1000, 3));                                  /* nothing activated */
  fresh(); stuck_off = 0x21f04; r = run(1, &st); CHECK(r == KB_GLOBAL && !wrote(11*0x1000, 3));
  /* Android waits only for "deactivated" (bit 1) to clear: a slice that never shows bit 0 still counts as done */
  fresh(); zero_only = 1; r = run(1, &st); CHECK(r == KB_OK && st.s[1].status_after == 0 && st.s[1].polls == 2);
  fresh(); never = 1; r = run(1, &st); CHECK(r == KB_UNFINISHED && st.s[0].polls == 100 && delays == 100 && !wrote(12*0x1000, 3));
  CHECK(!kb_write_ok(KB_BCAST, KB_ATTR1n(1), 0x30000018, 1) && kb_write_ok(KB_BCAST, KB_ATTR1n(1), 0x30000018, 2));
  CHECK(!kb_write_ok(KB_BCAST, KB_ATTR1n(12), 0x10000018, 1) && !kb_write_ok(KB_BCAST, KB_ACT_CTRLn(12), 5, 1));
  CHECK(!kb_write_ok(KB_BANK0, KB_STATUS0, 0, 1) && !kb_write_ok(KB_BCAST, KB_ACT_CTRLn(2), 3, 2) && !kb_write_ok(KB_BCAST, 0x21f08, 0, 2));
  CHECK(!kb_write_ok(KB_BCAST, KB_DIS_CAP, 0, 0) && !kb_offset_ok(KB_BCAST, 0x34000) && kb_offset_ok(KB_BCAST, 0x33ffc));
  fprintf(stderr, "boot: %d checks, %d failed\n", checks, fails);
  return fails != 0;
}
'''

CP_TEST = r'''#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "core.h"
typedef struct { KebabA650CpRecord receipt; } Obs;
typedef struct { uint32_t write_index, scache; Obs *observation; } KCPAccess;
@NATIVE@
static KCPAccess acc; static Obs obs;
static uint32_t gpu[0x10000], gmu[0x40000/4], nc[32], scache_reset, scache_ro;
static int bad, nwrites, scache_at = -1; static uint64_t now;
static uint32_t seq[160][3];
static int gate(void *c) { (void)c; return 0; }
static int r32(void *c, unsigned s, uint32_t off, uint32_t *v) { (void)c; *v = s ? gmu[off / 4] : gpu[off / 4]; return 0; }
static int w32(void *c, unsigned s, uint32_t off, uint32_t v)
{
  (void)c; unsigned es = 0; uint32_t eo = 0, ev = 0;
  if (KCPNativeExpectedWrite(&acc, &es, &eo, &ev) || es != s || eo != off || ev != v) ++bad;
  if (nwrites < 160) { seq[nwrites][0] = s; seq[nwrites][1] = off; seq[nwrites][2] = v; }
  ++acc.write_index; ++nwrites;
  if (s) { gmu[off / 4] = v; return 0; }
  if (off == KCP_GBIF_SCACHE_CNTL1 * 4) { scache_at = nwrites - 1; if (!scache_ro) gpu[off / 4] = v; return 0; }
  gpu[off / 4] = v;
  if (off == KCP_CP_RB_WPTR * 4 && v == KCP_INIT_WPTR) { nc[1] = 1; nc[0] = KCP_INIT_WPTR; }
  if (off == KCP_CP_RB_WPTR * 4 && v == KCP_FINAL_WPTR) { nc[1] = 2; nc[0] = KCP_FINAL_WPTR; nc[16] = KCP_MARKER; }
  return 0;
}
static void barrier(void *c) { (void)c; }
static void delay_us(void *c, unsigned us) { (void)c; now += us; }
static uint64_t now_us(void *c) { (void)c; return ++now; }
static int prepare(void *c, KebabA650CpRecord *r)
{ (void)c; r->firmware_bytes = 31964; r->payload_bytes = 31960; r->firmware_version = 0x112; r->firmware_verified = 1;
  r->split_copy_verified = 1; r->NC_verified = 1; nc[16] = KCP_SENTINEL; return 0; }
static int copy(void *c, unsigned region, uint32_t off, const uint32_t *w, uint32_t n) { (void)c; (void)region; (void)off; (void)w; (void)n; return 0; }
static int publish(void *c) { (void)c; return 0; }
static int readnc(void *c, uint32_t off, uint32_t *v) { (void)c; *v = nc[off / 4]; return 0; }
static const KebabA650CpIo io = { 0, gate, r32, w32, barrier, delay_us, now_us, prepare, copy, publish, readnc };
static int run(uint32_t scache)
{
  memset(gpu, 0, sizeof gpu); memset(gmu, 0, sizeof gmu); memset(nc, 0, sizeof nc); memset(&obs, 0, sizeof obs);
  gpu[KCP_GBIF_SCACHE_CNTL1] = scache_reset; bad = 0; nwrites = 0; scache_at = -1; now = 0;
  acc.write_index = 0; acc.scache = scache; acc.observation = &obs;
  KebabA650CpBook book = {0, 0, 0};
  KebabA650CpContext c; memset(&c, 0, sizeof c); c.io = &io; c.book = &book; c.r = &obs.receipt; c.scache = scache;
  return KebabA650CpFirstExecution(&c, 1, 1);
}
static int fails, checks;
#define CHECK(x) do { ++checks; if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); ++fails; } } while (0)
static uint32_t before[160][3]; static int nbefore;
int main(void)
{
  int e = run(0);
  CHECK(e == 0 && bad == 0 && nwrites == 148 && scache_at == -1);
  /* the unpatched adapter's 148 stores, for the same receipt */
  { KCPAccessBefore b = {0, &obs}; nbefore = 0; unsigned s; uint32_t o, v;
    while (!KCPNativeExpectedWriteBefore(&b, &s, &o, &v)) { before[nbefore][0] = s; before[nbefore][1] = o; before[nbefore][2] = v; ++nbefore; ++b.write_index; } }
  CHECK(nbefore == 148 && memcmp(before, seq, sizeof(before[0]) * 148) == 0);
  scache_reset = 0xfe000000u; e = run(1);
  CHECK(e == 0 && bad == 0 && nwrites == 149 && scache_at == 11 + 1 + 49 + 1 + 1 + 74);
  CHECK(obs.receipt.scache_before == 0xfe000000u && gpu[KCP_GBIF_SCACHE_CNTL1] == 0xfec6318cu);
  CHECK(seq[scache_at][1] == KCP_GBIF_SCACHE_CNTL1 * 4 && seq[scache_at][2] == 0xfec6318cu);
  CHECK(memcmp(seq, before, sizeof(before[0]) * (size_t)scache_at) == 0 &&
        memcmp(seq + scache_at + 1, before + scache_at, sizeof(before[0]) * (size_t)(148 - scache_at)) == 0);
  scache_reset = 0; e = run(1); CHECK(e == 0 && bad == 0 && gpu[KCP_GBIF_SCACHE_CNTL1] == 0x00c6318cu);
  scache_ro = 1; e = run(1); CHECK(e == 5 && obs.receipt.failed_offset == KCP_GBIF_SCACHE_CNTL1 * 4 && nwrites == 138);
  scache_ro = 0;
  CHECK(KCPScache(0) == 0x00c6318cu && KCPScache(0xffffffffu) == 0xfec6318cu && KCP_GPU_SCIDS == (12u * 0x108421u));
  fprintf(stderr, "cp: %d checks, %d failed\n", checks, fails);
  return fails != 0;
}
'''

def cp_test(native_text, before_text):
    fn = lift(native_text, 'static int KCPNativeExpectedWrite(')
    fb = lift(before_text, 'static int KCPNativeExpectedWrite(').replace('KCPNativeExpectedWrite(KCPAccess*', 'KCPNativeExpectedWriteBefore(KCPAccessBefore*')
    pre = 'typedef struct { uint32_t write_index; Obs *observation; } KCPAccessBefore;\n'
    return CP_TEST.replace('@NATIVE@', fn + pre + fb)

def build(name, src, extra=()):
    open(name + '.c', 'w').write(src)
    c = subprocess.run(['cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Werror', '-Wno-unused-function', '-Wno-misleading-indentation', '-I.',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-o', name, name + '.c', *extra],
                       capture_output=True, text=True)
    return c

def run(boot, core, native, quiet):
    open('boot.c', 'w').write(boot); open('core.h', 'w').write(core)
    ok = True
    for name, src in (('boot_test', BOOT_TEST), ('cp_test', cp_test(native, NATIVE_BEFORE))):
        c = build(name, src)
        if c.returncode:
            if not quiet:
                print(c.stderr[:3000])
            ok = False
            continue
        r = subprocess.run(['./' + name], capture_output=True, text=True)
        if not quiet:
            print(r.stderr.strip()[-2000:] or 'no output')
        ok = ok and r.returncode == 0
    return ok

BOOT = open('boot.c').read(); CORE = open('core.h').read(); NATIVE = open('native.h').read(); NATIVE_BEFORE = open('native-before.h').read()
print('0098 host test, unmutated:')
if not run(BOOT, CORE, NATIVE, False):
    print('the unmutated test fails: no mutant run'); sys.exit(1)
MUTANTS = [
    ('boot', 'capacity not split over the banks', 'return ((s->kib * 1024u / KB_BANKS / 64u) << 16)', 'return ((s->kib * 1024u / 64u) << 16)'),
    ('boot', 'slice 12 fixed size', '{ 12, "GPU", 1024, 1, 0, 1, 1, 1 }', '{ 12, "GPU", 1024, 1, 1, 1, 1, 1 }'),
    ('boot', 'write SCID on slice 11', '{ 11, "GPUHTW", 1024, 1, 1, 0, 1, 1 }', '{ 11, "GPUHTW", 1024, 1, 1, 1, 1, 1 }'),
    ('boot', 'retain bits for the whole level', "(what == 1 && s->retain)", "(what == 1)"),
    ('boot', 'others\' global bits dropped', 'kb_put(o, KB_PCB_ACT, (st->pcb0 & ~mine) | kb_mask(level, 1))', 'kb_put(o, KB_PCB_ACT, kb_mask(level, 1))'),
    ('boot', 'capacity allocation left as it was', 'kb_put(o, KB_DIS_CAP, st->dis0 & ~mine)', 'kb_put(o, KB_DIS_CAP, st->dis0)'),
    ('boot', 'poll on bit 0', 'while ((v & 2u) && x->polls < KB_POLLS)', 'while (!(v & 1u) && x->polls < KB_POLLS)'),
    ('boot', 'no freshness check', '\tif (!fresh) {\n\t\treturn KB_NOT_FRESH;\n\t}\n', ''),
    ('boot', 'trigger never cleared', 'o->wr(KB_BCAST, KB_ACT_CTRLn(s->id), KB_TRIGGER_OFF);', ''),
    ('boot', 'any table value allowed', '(offset == KB_ATTR1n(s->id) && value == kb_attr1(s))', '(offset == KB_ATTR1n(s->id))'),
    ('boot', 'level 2 slices at level 1', 'return s->level <= level;', 'return 1;'),
    ('boot', 'version not checked', 'st->hw_info != KB_VERSION || ', ''),
    ('boot', 'activation not awaited', '\t\tif (v & 2u) {\n\t\t\treturn KB_UNFINISHED;\n\t\t}\n', ''),
    ('core', 'slice IDs written always', ' if(c->scache){   /* kebab 0098', ' if(1){   /* kebab 0098'),
    ('core', 'other bits not kept', '{return (before&~KCP_SCACHE_MASK)|KCP_GPU_SCIDS;}', '{return KCP_GPU_SCIDS;}'),
    ('core', 'no readback', 'if((v&KCP_SCACHE_MASK)!=KCP_GPU_SCIDS){r->failed_offset=KCP_GBIF_SCACHE_CNTL1*4;e=5;goto failed;}', ''),
    ('native', 'adapter one store early', ' if(i<74){*off=KCPHwPostClock[i].word*4;*value=KCPHwPostClock[i].value;return 0;}i-=74;\n if(n->scache){if(!i)',
     ' if(i<73){*off=KCPHwPostClock[i].word*4;*value=KCPHwPostClock[i].value;return 0;}i-=73;\n if(n->scache){if(!i)'),
    ('native', 'adapter ignores the switch', ' if(n->scache){if(!i){', ' if(1){if(!i){'),
]
fails = 0
for where, name, a, b in MUTANTS:
    texts = {'boot': BOOT, 'core': CORE, 'native': NATIVE}
    if texts[where].count(a) != 1:
        print(f"mutant '{name}' NOT APPLIED"); fails = 1; continue
    texts[where] = texts[where].replace(a, b)
    if run(texts['boot'], texts['core'], texts['native'], True):
        print(f"mutant '{name}' NOT caught"); fails = 1
    else:
        print(f"mutant '{name}' caught")
open('boot.c', 'w').write(BOOT); open('core.h', 'w').write(CORE)
if not fails:
    print('all mutants caught')
sys.exit(fails)
PY
