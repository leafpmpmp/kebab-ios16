#!/usr/bin/env python3
"""kebab hj-0026: tools/kebab-frame-trace.py on synthetic traces, then mutants of it, each of which must fail a check.

Usage: python3 -I analysis-test.py TOOL WORKDIR
The traces are written as NativeFrameTrace.rs writes its lines, among journal lines that are not the trace's.
"""
import os
import subprocess
import sys


def st(n, sig, mag=0, box='-', grid='2d2d2dff', cols=1, rows=1):
    return 'n=%d grey=0 sig=%s mag=%s box=%s a=255-255 grid=%dx%d:%s' % (n, sig, mag, box, cols, rows, grid)


GREY = st(2592000, 0)
TRACE = '\n'.join([
    'R t=5 tid=7 main=0 us=10 ok=1 samples=1 topo=0 ds=0/0 label=N3Oc3mtc4abcd | v vsh | f fsh | QuartzCore',
    'F family waiver line',
    # window 1: pass 1.2 adds the signature over pass 1.1's copy after
    'T W 1 t=90012 n=1',
    'T K 1 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k1',
    'T K 1 t2 f80 512x512x1 l1 a1 s1 ty2 sm0 u1 fo0 k3',
    'T R 1 R t=5 tid=7 main=0 us=10 ok=1 samples=1 topo=0 ds=0/0 label=N3Oc3mtc4abcd c0=80:15:1 | v vsh c | f fsh c | QuartzCore',
    'T R 2 R t=6 tid=7 main=0 us=10 ok=1 samples=1 topo=0 ds=0/0 label=N4blur | v vb | f fb | QuartzCore',
    'T P 1.1 cb1 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T D 1.1.1 r1 pr3 v0+4 i1+0 ft=0:t2 vt= fs=0:s1 vp=0,0,1080,2400,0,1',
    'T C 1.1 before t1 f80 1080x2400 ' + GREY,
    'T C 1.1 after t1 f80 1080x2400 ' + GREY,
    'T C 1.1 in t2 f80 512x512 ' + st(262144, 0, grid='808080ff'),
    'T P 1.2 cb1 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T D 1.2.1 r2 pr3 v0+4 i1+0 ft=0:t2 vt= fs=0:s1 vp=0,0,1080,2400,0,1',
    'T B 1.2.1 f0 bytes l16 00112233445566778899aabbccddeeff',
    'T C 1.2 after t1 f80 1080x2400 ' + st(2592000, 5000, box='10,20,110,70', grid='2d2d2dff.4a3c4aff', cols=2),
    # window 2: the attachment changed between two traced passes; no pass adds it
    'T W 2 t=100020 n=2',
    'T K 2 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k1',
    'T P 2.1 cb2 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 2.1 before t1 f80 1080x2400 ' + GREY,
    'T C 2.1 after t1 f80 1080x2400 ' + GREY,
    'T P 2.2 cb3 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 2.2 before t1 f80 1080x2400 ' + st(2592000, 3000),
    'T C 2.2 after t1 f80 1080x2400 ' + st(2592000, 3000),
    # window 3: a clear to the purple
    'T W 3 t=110001 n=3',
    'T K 3 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k1',
    'T P 3.1 cb4 1080x2400 s1 c0=t1:l0:sl0:L2S1:0.400,0.130,0.400,1.000',
    'T C 3.1 after t1 f80 1080x2400 ' + st(2592000, 2592000, grid='662166ff'),
    # window 4: a sampled IOSurface already carries it; a clear to zero comes out with it
    'T W 4 t=120001 n=4',
    'T K 4 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k0',
    'T K 4 t3 f80 300x300x1 l1 a1 s1 ty2 sm0 u1 fo0 k1',
    'T P 4.1 cb5 1080x2400 s1 c0=t1:l0:sl0:L2S1:0.000,0.000,0.000,0.000',
    'T D 4.1.1 r1 pr3 v0+4 i1+0 ft=0:t3 vt= fs=0:s1',
    'T C 4.1 after t1 f80 1080x2400 ' + st(2592000, 100),
    'T C 4.1 in t3 f80 300x300 ' + st(90000, 200),
    # window 5: exactly --min-texels added; two errors
    'T W 5 t=130001 n=5',
    'T K 5 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k0',
    'T P 5.1 cb6 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 5.1 before t1 f80 1080x2400 ' + st(2592000, 4),
    'T C 5.1 after t1 f80 1080x2400 ' + st(2592000, 20),
    'T E 5.1 blit encoder: refused',
    'T X 5.1 not ended',
    # window 6: one fewer than --min-texels; lines not understood
    'T W 6 t=140001 n=6',
    'T K 6 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k0',
    'T P 6.1 cb7 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 6.1 before t1 f80 1080x2400 ' + st(2592000, 4),
    'T C 6.1 after t1 f80 1080x2400 ' + st(2592000, 19),
    'T C 6.1 in t1 f80 2x2 n=4 grey=',
    'T C 6.1 in t1 f80 2x1 ' + st(2, 0, cols=2, rows=1),
    'T Q junk',
    # window 7: an attachment last copied as sampled, loaded without a copy before: no change
    'T W 7 t=150001 n=7',
    'T K 7 t4 f80 64x64x1 l1 a1 s1 ty2 sm0 u5 fo0 k0',
    'T K 7 t5 f80 64x64x1 l1 a1 s1 ty2 sm0 u5 fo0 k0',
    'T P 7.1 cb8 64x64 s1 c0=t5:l0:sl0:L2S1:0.000,0.000,0.000,0.000',
    'T D 7.1.1 r1 pr3 v0+4 i1+0 ft=0:t4 vt= fs=0:s1',
    'T C 7.1 after t5 f80 64x64 ' + st(4096, 0),
    'T C 7.1 in t4 f80 64x64 ' + st(4096, 50),
    'T P 7.2 cb8 64x64 s1 c0=t4:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 7.2 after t4 f80 64x64 ' + st(4096, 50),
    # window 8: a view first seen with pure magenta; the copy after cut by the cap
    'T W 8 t=160001 n=8',
    'T K 8 t6 f80 64x64x1 l1 a1 s1 ty2 sm0 u5 fo0 k10',
    'T P 8.1 cb9 64x64 s1 c0=t6:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 8.1 before t6 f80 64x64 ' + st(4096, 0, mag=12),
    'T S 8.1 after t6 cap',
    # window 9 (kebab hj-0027): the pass adding it samples an ASTC texture the trace skipped, as run 171's pass 3.1 did
    'T W 9 t=170001 n=9',
    'T K 9 t1 f80 1080x2400x1 l1 a1 s1 ty2 sm2 u5 fo0 k1',
    'T K 9 t5 f204 846x1827x1 l1 a1 s1 ty2 sm0 u1 fo0 k6',
    'T P 9.1 cb10 1080x2400 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T D 9.1.1 r1 pr3 v0+4 i1+0 ft=0:t5 vt= fs=0:s1 vp=0,0,1080,2400,0,1',
    'T C 9.1 before t1 f80 1080x2400 ' + GREY,
    'T S 9.1 in t5 format 204',
    'T C 9.1 after t1 f80 1080x2400 ' + st(2592000, 9000),
]) + '\n'

CHECKS = [
    # (arguments, text that must appear, text that must not)
    ([], 'window 1 t=90012ms: 2 passes, 2 draws, 4 copies, 0 skipped, 0 errors; first pass adding the signature: 1.2 t1 +5000 (from earlier copy; inputs clean)', None),
    ([], None, 'window 2 t=100020ms: 2 passes, 0 draws, 4 copies, 0 skipped, 0 errors; first'),
    ([], '  pass 2.2 t1 changed between traced passes: sig 0 -> 3000', None),
    ([], '  pass 3.1 t1 cleared to a signature colour 662166ff', None),
    ([], None, 'window 3 t=110001ms: 1 passes, 0 draws, 1 copies, 0 skipped, 0 errors; first'),
    ([], '  pass 4.1 t3 first seen with the signature: n=90000 sig=200 mag=0 a=255-255 mean=2d2d2dff (IOSurface)', None),
    ([], 'first pass adding the signature: 4.1 t1 +100 (from clear; input t3 has it)', None),
    ([], None, 'pass 1.1 t1 first seen'),
    ([], None, 'pass 3.1 t1 first seen'),
    ([], '  pass 8.1 t6 first seen with magenta: n=4096 sig=0 mag=12 a=255-255 mean=2d2d2dff (view)', None),
    ([], 'window 8 t=160001ms: 1 passes, 0 draws, 1 copies, 1 skipped, 0 errors; cut by the cap\n', None),
    ([], 'window 5 t=130001ms: 1 passes, 0 draws, 2 copies, 0 skipped, 2 errors; first pass adding the signature: 5.1 t1 +16 (from before; no draws)', None),
    ([], None, 'window 6 t=140001ms: 1 passes, 0 draws, 4 copies, 0 skipped, 0 errors; first'),
    ([], None, 'window 7 t=150001ms: 2 passes, 1 draws, 3 copies, 0 skipped, 0 errors; first'),
    ([], '9 windows, 4 with a pass adding the signature; 3 lines not understood', None),
    ([], 'first pass adding the signature: 9.1 t1 +9000 (from before; measured inputs clean; not measured: t5 (format 204))', None),
    ([], '\n     1 N4blur v=vb f=fb\n', None),
    ([], 'textures first seen with the signature or magenta, by kind: plain 3, IOSurface 1, view 1', None),
    ([], 'window 1 in full (the pass adding the signature: 1.2):', None),
    (['--window', '1'], '  1.2 t1 from earlier copy sig 0 -> 5000 (+5000)', None),
    (['--window', '1'], '    draw 1 r2 N4blur v=vb f=fb: pr3 v0+4 i1+0 ft=0:t2 vt= fs=0:s1 vp=0,0,1080,2400,0,1\n'
                        '      t2 f80 512x512 IOSurface+over-buffer: n=262144 sig=0 mag=0 a=255-255 mean=808080ff\n'
                        '      bound f0 bytes l16 00112233445566778899aabbccddeeff\n', None),
    (['--window', '1'], '    after  t1 n=2592000 sig=5000 mag=0 box=10,20,110,70 a=255-255 mean=3c343cff', None),
    (['--window', '5'], '    E blit encoder: refused\n    X not ended', None),
    (['--window', '2', '--min-texels', '20000'], 'window 2 in full:', None),
]

MUTANTS = [
    ('signature threshold', 'return abs(r - b) <= 2 and g + 8 <= min(r, b)', 'return abs(r - b) <= 2 and g + 80 <= min(r, b)'),
    ('strictly more than --min-texels', "if delta >= min_texels and first is None:", "if delta > min_texels and first is None:"),
    ('the copy before ignored', "prior, whence = (before, 'before') if before is not None else (known.get(t), 'earlier copy')",
     "prior, whence = (known.get(t), 'earlier copy')"),
    ('sampled copies not kept', "                known[c['texture']] = c['stats']\n", '                pass\n'),
    ('a kind bit wrong', "(2, 'over-buffer')", "(4, 'over-buffer')"),
    ('a grid of the wrong size taken', "if len(cells) != int(cols) * int(rows) or", 'if False or'),
    ('bindings under the pass number', "at(f[2])['bindings'][int(f[2].split('.')[2])]", "at(f[2])['bindings'][int(f[2].split('.')[1])]"),
    ('the clear colour unscaled', 'c = [max(0, min(255, round(x * 255))) for x in colour]', 'c = [max(0, min(255, round(x))) for x in colour]'),
    ('an output taken as a first sight', "if c['when'] != 'after' and t not in seen", 'if t not in seen'),
    ('magenta not looked at', "((s['sig'] or 0) or (s['mag'] or 0))", "(s['sig'] or 0)"),
    ('inputs not looked at', "dirty = sorted({u for u in inputs if", 'dirty = sorted({u for u in [] if'),
    ('skipped inputs called clean', "unmeasured = sorted({u for u in inputs if u in skipped", "unmeasured = sorted({u for u in [] if u in skipped"),
    ('the cap not noted', "if any(s['why'] == 'cap' for", "if any(s['why'] == 'caps' for"),
    ('errors not counted', "                at(f[2])['errors'].append(f[1] + ' ' + ' '.join(f[3:]))\n", '                pass\n'),
]


def run(tool, journal, args):
    r = subprocess.run([sys.executable, '-I', tool, journal, *args], capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr


def failures(tool, journal):
    got = {}
    bad = []
    for args, want, unwanted in CHECKS:
        key = tuple(args)
        if key not in got:
            got[key] = run(tool, journal, args)
        out = got[key]
        if want is not None and want not in out:
            bad.append('missing %r' % want[:90])
        if unwanted is not None and unwanted in out:
            bad.append('unwanted %r' % unwanted[:90])
    return bad, got


def main():
    tool, work = sys.argv[1], sys.argv[2]
    os.makedirs(work, exist_ok=True)
    if os.listdir(work):
        print('work dir not empty')
        return 1
    journal = os.path.join(work, 'pipelines.log')
    with open(journal, 'w') as f:
        f.write(TRACE)
    bad, got = failures(tool, journal)
    if bad:
        print('FAIL on the real tool:')
        for b in bad:
            print('  ' + b)
        print(got[()])
        return 1
    print('PASS: the real tool, %d checks' % len(CHECKS))
    source = open(tool).read()
    missed = 0
    for name, old, new in MUTANTS:
        if source.count(old) != 1:
            print('  mutant %-34s not applied' % name)
            missed += 1
            continue
        path = os.path.join(work, 'mutant.py')
        with open(path, 'w') as f:
            f.write(source.replace(old, new))
        bad, _ = failures(path, journal)
        print('  mutant %-34s %s' % (name, 'caught: ' + bad[0] if bad else 'MISSED'))
        missed += not bad
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
