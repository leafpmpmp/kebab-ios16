#!/usr/bin/env python3
"""The GPU's clock above 305 MHz, chosen by a device-tree property (kebab 0088, stage 3 step 5b).

The GMU has had one GPU level since stage 1: its performance table (HFI PERF_TABLE, KHIPERF) lists the off
level and 305 MHz, and the start vote (HFI GX_BW_PERF_VOTE, KHIDCVS) asks level 1. Runs 113 to 130 spent most
of each command buffer's time on the GPU itself (run 130b: 30 ms of a command buffer's 110 ms on average), so
the clock is the larger lever for the speed.

Now:
- KHIPERF lists 7 GPU levels, as the phone's own device tree (gpu-opp-table_v2) has them up to 587 MHz, the top
  of KGSL's speed bin 0 (670 MHz is bin 1's alone; the bin's fuse is not read): 0 off, 1 = 305 MHz (the only
  level before), 2 = 400, 3 = 441.6, 4 = 490, 5 = 525, 6 = 587. Each vote as Linux's
  a6xx_gmu_rpmh_arc_votes_init() makes it from the RPMh level (64, 128, 144, 192, 224, 256) and the command
  DB's gfx.lvl and mx.lvl, which KebabGmuHfiInitMetadataCheck() holds fixed: (gfx.lvl[p] << 16) | (s << 8) | p,
  p the first gfx.lvl at or above the level, s the first mx.lvl at or above it. Level 1's vote is the word sent
  before (0x00400202). No ACD on any level (0xffffffff), as before. The GMU's own two levels are unchanged.
- The start vote asks the level the device tree's /chosen property hios-gpu-level names (a 32-bit word, 1 to
  6; kebab-adt-chosen.py --prop, as hios-gpu-metal is set); absent, short or out of range, level 1 (305 MHz),
  as before. Not a boot argument: the normal image's arguments take 604 of the 607 bytes xnu-8796 keeps
  (BOOT_LINE_LENGTH 608). Both senders: stage 1's init (KebabGmuHfiInitialize(), its context's new gpu_level,
  set by the init owner) and 0063's power cycle (KGYSend()). Bandwidth stays at level 3, the BW table's top.
- KEBAB GMUINIT's end line adds `; gpu_level=N; gpu_khz=K`.

Nothing else writes the clock: the GMU votes the GPU's rail through RPMh (the path it uses for 305 MHz now) and
sets the GPU's clock itself.

usage: patch-kebab-gpu-clock.py XNU_TREE
"""
import sys
from pathlib import Path

TABLES = 'osfmk/kern/KebabGmuHfiInitTables.h'
CORE = 'osfmk/kern/KebabGmuHfiInitCore.h'
OWNER = 'bsd/dev/KebabGmuHfiInitOwner.inc'
CYCLE = 'iokit/Kernel/arm/KebabNativeA650Cycle.h'
HOLD = 'iokit/Kernel/arm/KebabNativeGmuHfiInitHold.h'

# The phone's levels (MHz, kHz as the table wants them) and their RPMh levels; the command DB's ARC tables.
LEVELS = [(305000, 64), (400000, 128), (441600, 144), (490000, 192), (525000, 224), (587000, 256)]
GFX_LVL = [0, 48, 64, 128, 144, 192, 224, 256, 320, 384, 416]
MX_LVL = [0, 16, 128, 192, 224, 256, 320, 384, 416]


def vote(level):
    """Linux's a6xx_gmu_rpmh_arc_votes_init() for one RPMh level."""
    p = next(i for i, v in enumerate(GFX_LVL) if v >= level)
    s = next(i for i, v in enumerate(MX_LVL) if v >= level)
    return (GFX_LVL[p] << 16) | (s << 8) | p


def words(values, per_line=8):
    out = []
    for i in range(0, len(values), per_line):
        out.append(' ' + ''.join(f'0x{v:08x}u,' for v in values[i:i + per_line]))
    return '\n'.join(out)


def perf_table():
    t = [0x00003b04, len(LEVELS) + 1, 2]
    gx = [(0, 0xffffffff, 0)] + [(vote(level), 0xffffffff, khz) for khz, level in LEVELS]
    gx += [(0, 0, 0)] * (16 - len(gx))
    for g in gx:
        t += list(g)
    t += [0, 0, 0x00400202, 0x00030d40, 0, 0, 0, 0]
    assert len(t) == 59
    return t


OLD_PERF = [0x00003b04, 2, 2, 0, 0xffffffff, 0, 0x00400202, 0xffffffff, 0x0004a768] + [0] * 44 + \
    [0x00400202, 0x00030d40, 0, 0, 0, 0]
assert len(OLD_PERF) == 59


def tables_edits():
    new = perf_table()
    # The new table keeps the old one's words for level 0, level 1 and the GMU's levels.
    assert new[0] == OLD_PERF[0] and new[3:9] == OLD_PERF[3:9] and new[51:] == OLD_PERF[51:]
    assert vote(64) == 0x00400202 and [vote(level) for _, level in LEVELS[1:]] == \
        [0x00800203, 0x00900304, 0x00c00305, 0x00e00406, 0x01000507]
    dcvs = [[0x0000041e, 1, max(n, 1), 3] for n in range(len(LEVELS) + 1)]
    return [
        ('static const uint32_t KHIPERF[59]={\n' + words(OLD_PERF) + '\n};\n',
         '/* kebab 0088: the GPU levels 0 off, 1 = 305 MHz (the only one before), 2 = 400, 3 = 441.6, 4 = 490,\n'
         ' * 5 = 525, 6 = 587: the phone\'s own gpu-opp-table_v2 up to speed bin 0\'s top. Votes as Linux\'s\n'
         ' * a6xx_gmu_rpmh_arc_votes_init() makes them from RPMh levels 64, 128, 144, 192, 224, 256 and the\n'
         ' * command DB\'s gfx.lvl and mx.lvl (KebabGmuHfiInitMetadataCheck() holds them); no ACD. */\n'
         'enum {KHI_GPU_LEVELS=7};\n'
         'static const uint32_t KHIPERF[59]={\n' + words(new) + '\n};\n'),
        ('static const uint32_t KHIDCVS[4]={\n 0x0000041eu,0x00000001u,0x00000001u,0x00000003u,\n};\n',
         'static const uint32_t KHIDCVS[4]={\n 0x0000041eu,0x00000001u,0x00000001u,0x00000003u,\n};\n'
         '/* kebab 0088: the start vote of each GPU level (KHIDCVS with the level in word 2; row 0 is level 1\'s) */\n'
         'static const uint32_t KHIDCVS_AT[KHI_GPU_LEVELS][4]={\n'
         + '\n'.join(' {' + ','.join(f'0x{v:08x}u' for v in row) + '},' for row in dcvs) + '\n};\n'
         '/* kebab 0088: the start vote of GPU level `level`; level 1\'s (305 MHz) for 0 or one past the table */\n'
         'static inline const uint32_t *KHIDcvs(uint32_t level)\n'
         '{return KHIDCVS_AT[level>=1 && level<KHI_GPU_LEVELS?level:1];}\n'
         '/* kebab 0088: the clock of GPU level `level` in kHz, from KHIPERF (0 for none) */\n'
         'static inline uint32_t KHIGpuKhz(uint32_t level)\n'
         '{return level<KHI_GPU_LEVELS?KHIPERF[3+3*level+2]:0;}\n'
         '#ifdef KERNEL\n'
         '#include <pexpert/device_tree.h>\n'
         '/* kebab 0088: the GPU level the start vote asks: /chosen\'s hios-gpu-level, a 32-bit word, 1 to 6; absent,\n'
         ' * short or out of range, 1 (305 MHz), as before 0088. Read at each call, so the init and every power\n'
         ' * cycle (0063) ask the same. */\n'
         'static inline uint32_t KebabGpuLevel(void)\n'
         '{\n'
         ' DTEntry entry;const void *data=NULL;unsigned int size=0;uint32_t level=1;\n'
         ' if(SecureDTLookupEntry(NULL,"/chosen",&entry)==kSuccess &&\n'
         '    SecureDTGetProperty(entry,"hios-gpu-level",&data,&size)==kSuccess && data && size>=sizeof(level))\n'
         '  __builtin_memcpy(&level,data,sizeof(level));\n'
         ' if(level<1 || level>=KHI_GPU_LEVELS)level=1;\n'
         ' return level;\n'
         '}\n'
         '#endif\n'),
    ]


CORE_EDITS = [
    (' uint64_t begin,ack_begin;uint32_t ack_active;\n} KebabGmuHfiInitContext;\n',
     ' uint64_t begin,ack_begin;uint32_t ack_active;\n'
     ' uint32_t gpu_level; /* kebab 0088: the start vote\'s GPU level (KHIDcvs(); 0 is level 1) */\n'
     '} KebabGmuHfiInitContext;\n'),
    (' if((e=KHISend(c,3,KHIDCVS,4)))goto done;',
     ' if((e=KHISend(c,3,KHIDcvs(c->gpu_level),4)))goto done;'),
]

OWNER_EDITS = [
    (' memset(&c,0,sizeof c);c.io=io;c.session=&kebab_gmu_hfi_session;c.book=&kebab_gmu_hfi_init_book;c.r=out;\n',
     ' memset(&c,0,sizeof c);c.io=io;c.session=&kebab_gmu_hfi_session;c.book=&kebab_gmu_hfi_init_book;c.r=out;\n'
     ' c.gpu_level=KebabGpuLevel(); /* kebab 0088 */\n'),
]

CYCLE_EDITS = [
    ('    const uint32_t *words = kgy_messages[which].words, size = kgy_messages[which].size;\n',
     '    const uint32_t *words = kgy_messages[which].words, size = kgy_messages[which].size;\n'
     '    if (words == KHIDCVS) {\n'
     '        words = KHIDcvs(KebabGpuLevel());   /* kebab 0088: the boot\'s GPU level, as stage 1 asked it */\n'
     '    }\n'),
]

HOLD_EDITS = [
    (' printf("KEBAB GMUINIT: end; result=%d; phase=%u; cached=0\\n",e,r?r->phase:0);\n',
     ' /* kebab 0088: the level the start vote asked (/chosen\'s hios-gpu-level, as KebabGpuLevel() reads it) */\n'
     ' printf("KEBAB GMUINIT: end; result=%d; phase=%u; cached=0; gpu_level=%u; gpu_khz=%u\\n",e,r?r->phase:0,\n'
     '  KebabGpuLevel(),KHIGpuKhz(KebabGpuLevel()));\n'),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    if not (tree / 'iokit/Kernel/arm/KebabGpuCensus.h').exists():
        raise SystemExit('0087 first')
    texts = {}
    for name, edits in ((TABLES, tables_edits()), (CORE, CORE_EDITS), (OWNER, OWNER_EDITS), (CYCLE, CYCLE_EDITS),
                        (HOLD, HOLD_EDITS)):
        # Each file keeps its own line endings: three of these are CRLF.
        with open(tree / name, newline='') as f:
            text = f.read()
        eol = '\r\n' if '\r\n' in text else '\n'
        if eol == '\r\n' and text.count('\n') != text.count('\r\n'):
            raise SystemExit(f'{name}: mixed line endings')
        if 'kebab 0088' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            old, repl = old.replace('\n', eol), repl.replace('\n', eol)
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        with open(tree / name, 'w', newline='') as f:
            f.write(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
