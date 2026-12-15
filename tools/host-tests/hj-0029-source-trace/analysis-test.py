#!/usr/bin/env python3
"""kebab hj-0029: tools/kebab-source-trace.py on a made journal and made images, then mutants of it, each of which must
fail a check.

Usage: python3 -I analysis-test.py TOOL FRAME_TRACE_TOOL WORKDIR
The journal's lines are written as the plug-in writes them, among lines that are not the source trace's; the images are
small Mach-O files with a __TEXT segment and a symbol table (an exported symbol, a local one, a debugging entry and an
undefined one), laid out as the Mac's extracted shared cache is.
"""
import os
import struct
import subprocess
import sys


def macho(path, symbols, text=0x180000000):
    """A thin arm64 Mach-O at `path`: __TEXT at `text`, the symbols [(name, type, value)]."""
    strings = b'\0'
    entries = b''
    for name, ntype, value in symbols:
        entries += struct.pack('<IBBHQ', len(strings), ntype, 1 if ntype & 0x0e == 0x0e else 0, 0, value)
        strings += name.encode() + b'\0'
    seg = struct.pack('<II16sQQQQiiII', 0x19, 72, b'__TEXT', text, 0x10000, 0, 0x4000, 5, 5, 0, 0)
    head_size = 32 + len(seg) + 24
    symoff = head_size
    stroff = symoff + len(entries)
    symtab = struct.pack('<IIIIII', 0x2, 24, symoff, len(symbols), stroff, len(strings))
    head = struct.pack('<IiiIIIII', 0xfeedfacf, 0x0100000c, 0, 6, 2, len(seg) + 24, 0, 0)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(head + seg + symtab + entries + strings)


def st(n, sig, box='-', grid='2d2d2dff'):
    return 'n=%d grey=0 sig=%s mag=0 box=%s a=255-255 grid=1x1:%s' % (n, sig, box, grid)


JOURNAL = '\n'.join([
    'F family waiver line',
    'S t=6130 us=174 ok=1 name=fixed_frag_lph_cph k=fc_attachment_count:49:02',
    'R t=5 tid=7 main=0 us=10 ok=1 samples=1 topo=0 ds=0/0 label=N3Oc3mtc4abcd | v vsh | f fsh | QuartzCore',
    'G start watched 846x1827 ring 4096 span 5000ms dumps 32 lines 40000 q 64 s 64 windows 16',
    'S #1 surface o40 f80 846x1827 u5 op0 k1 surf77 fcc42475241 pl0/0 row3392 alloc6201344 846x1827 t40 st=QuartzCore+0x1010',
    'S #2 new o60 f80 846x1827 u5 op32 k0 t45 st=-',
    'T W 1 t=40 n=1 forced',
    'T K 1 t1 f80 846x1827x1 l1 a1 s1 ty2 sm0 u5 fo0 k1',
    'T P 1.1 cb1 846x1827 s1 c0=t1:l0:sl0:L1S1:0.000,0.000,0.000,0.000',
    'T C 1.1 before t1 f80 846x1827 ' + st(1545642, 0),
    'T C 1.1 after t1 f80 846x1827 ' + st(1545642, 5000, box='0,0,846,1827', grid='f9c6f9ff'),
    'A new #5 f186 846x1827 lrow3392 lb1547248 len1547248 m0x10b000000 zero=0/96678 made t90',
    'Q #1 a5 f186 846x1827 m0x10b000000 len1547248 t90 region=0x10b000000+0x17c000 off0x40 tag0 sm2 rc1 pr1/3 ext1 sh0 dp0 '
    'pages=1/1/0/0 file=+ st=QuartzCore+0x1801;QuartzCore+0x1000',
    'QF #1 file=/var/mobile/Library/Caches/com.apple.springboard/UUID.ktx',
    'A new #7 f186 846x1827 lrow3392 lb1547248 len1547248 m0x10a000000 zero=0/96678 made t100',
    'A check #7 f186 846x1827 sw2345 u1 ve96678 veh0 vex0 rsv0 inv0 hdr0 ok0 cp0@-1--1 svf9c6f9ff/96678 dv- t101',
    'Q #2 a7 f186 846x1827 m0x10a000000 len1547248 purple t101 region=0x10a000000+0x17c000 off0x0 tag70 sm4 rc2 pr1/3 ext0 sh0 dp0 '
    'pages=378/0/0/0 file=- st=NativeAdrenoMetal+0x2010;QuartzCore+0x1010;QuartzCore+0x2004;Unknown.dylib+0x10;?0x1234',
    'G dump 1 why=purple from t0 to t101 entries 4 written-before 0 cut 0 ring-from t5',
    'G 1 #10 R t50 cb7 traced c0=o40:846x1827:f80:k1:s77:L2S1 ft=o41:1125x2436:f80:k1:s12',
    'G 1 #11 B t60 cb7 cp=o40:846x1827:f80:k1:s77>b9',
    'G 1 #12 R t70 cb8 c0=o50:1170x2532:f80:k41:L1S1 ft=o40:846x1827:f80:k1:s77,+',
    'G 1 #13 C t80 cb9',
    'G 9 #1 R t1 cb1',
    'Q #3 a9 f186 217x215 m0x10c000000 len46656 t300 region=none st=NativeAdrenoMetal+0x2010;QuartzCore+0x1010;QuartzCore+0x2004;Unknown.dylib+0x10;?0x1234',
    'Q #4 a11 f186 1125x2436 m0x10d000000 len171264 t310 region=0x10d000000+0x2a000 off0x0 tag0 sm1 rc1 pr1/1 ext1 sh0 dp0 pages=4/0/0/0 file=+ st=-',
    'QF #2 file=/must/not/attach',
    'QF #9 file=/no/such/q',
    'Q #5 a12 f186 217x215 m0x10e000000 len46656 t320 region=0x10e000000+0xc000 off0x0 tag0 sm2 rc1 pr3/7 ext0 sh0 dp0 pages=1/1/0/0 file=+ st=-',
    'Q #x broken',
    'QQ not a trace line',
]) + '\n'

CHECKS = [
    ('the counts', 'source trace: 4 ASTC textures (Q), 2 of the watched size, 1 purple; 2 textures of the watched size made (S); '
                   '1 dumps, 4 entries; 5 lines not understood'),
    ('the start line', 'G start watched 846x1827 ring 4096 span 5000ms dumps 32 lines 40000 q 64 s 64 windows 16'),
    ('a file-backed texture', 'Q #1 (A new #5) f186 846x1827 len 1547248 t90: stack 1'),
    ('its region', '  region 0x10b000000+0x17c000, at +0x40; tag 0 (untagged); private (sm2), 1 reference to its object; pages resident 1, '
                   'dirtied 1, shared-now-private 0, swapped 0; file: /var/mobile/Library/Caches/com.apple.springboard/UUID.ktx'),
    ('a file without its path', 'tag 0 (untagged); copy-on-write (sm1), 1 reference to its object; pages resident 4, dirtied 0, shared-now-private 0, '
                                'swapped 0; file: a file (path not read)'),
    ('its verdict', "  so: its bytes are a file's (/var/mobile/Library/Caches/com.apple.springboard/UUID.ktx); no dump for it (past the caps)"),
    ('the purple one', 'Q #2 (A new #7) f186 846x1827 len 1547248 PURPLE t101: stack 2'),
    ('its check', '  check: f186 846x1827 sw2345 u1 ve96678 veh0 vex0 rsv0 inv0 hdr0 ok0 cp0@-1--1 svf9c6f9ff/96678 dv- t101'),
    ('its region by name', '  region 0x10a000000+0x17c000, at +0x0; tag 70 (ImageIO); shared (sm4), 2 references to its object;'),
    ('its verdict', "  so: its bytes are shared memory, mapped elsewhere too (2 references): another process's, or a surface's; "
                    'backboardd rendered into the watched size 1 time in the 5 s before'),
    ('no region', 'Q #3 (A new #9) f186 217x215 len 46656 t300: stack 2'),
    ('no region', '  no region holds it'),
    ('stacks in common', '  stack 2 (Q #2, #3):'),
    ('the plug-in by --image', '     0 NativeAdrenoMetal+0x2010  _nb_new_texture+0x10'),
    ('a shared cache image', '     1 QuartzCore+0x1010  _CA_render_make+0x10'),
    ('a local symbol', '     2 QuartzCore+0x2004  _local_helper+0x4'),
    ('an image not found', '     3 Unknown.dylib+0x10\n'),
    ('no image', '     4 ?0x1234\n'),
    ('a debugging entry not a symbol', '     0 QuartzCore+0x1801  _CA_render_make+0x801'),
    ('a return address at a symbol: the one before', '     1 QuartzCore+0x1000\n'),
    ('S lines', '  S #1 surface o40 f80 846x1827 surface 77 fcc 42475241 t40'),
    ('S lines', '  S #2 new o60 f80 846x1827 t45'),
    ('the dump', 'the GPU work before Q #2 (dump 1, purple, t0 to t101: 4 entries, 0 written before, 0 cut; the ring from t5):'),
    ('renders into the size', '  renders into the watched size: 1\n    #10 render t50 cb7 traced into c0=o40 846x1827 f80 k1 surface 77 L2S1 '
                              'sampling o41 1125x2436 f80 k1 surface 12\n'),
    ('blits touching it', '  blits touching it: 1\n    #11 blit t60 cb7 copying o40 846x1827 f80 k1 surface 77 > buffer 9\n'),
    ('sampling it', '  other encoders sampling it: 1\n    #12 render t70 cb8 into c0=o50 1170x2532 f80 k41 L1S1 sampling o40 846x1827 f80 k1 surface 77 and more\n'),
    ('all counted', '  all: 2 render, 1 blit, 1 compute; the last before it:'),
    ('the surfaces', 'surfaces of the watched size rendered into in a dump: 77'),
    ('the frame trace', 'frame trace windows (tools/kebab-frame-trace.py):'),
    ('the frame trace', '  1 windows, 1 with a pass adding the signature; 0 lines not understood'),
]
ABSENT = [('other journal lines', 'family waiver'), ('other journal lines', 'label=N3Oc3mtc4abcd'), ('other journal lines', 'QQ'), ('the journal\'s own S lines', 'fixed_frag_lph_cph'),
          ('a QF line for memory with no file', '/must/not/attach'), ('a QF line for no Q line', '/no/such/q'),
          ('a Q line whose file mark disagrees', 'Q #5 ')]


def run(tool, frame_trace, journal, dsc, image):
    r = subprocess.run([sys.executable, '-I', '-B', tool, journal, '--dsc', dsc, '--image', image, '--frame-trace', frame_trace],
                       capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def failures(tool, frame_trace, journal, dsc, image):
    code, out = run(tool, frame_trace, journal, dsc, image)
    bad = [] if code == 0 else ['exit %d' % code]
    bad += ['%s: lacks %r' % (name, want[:60]) for name, want in CHECKS if want not in out]
    bad += ['%s: has %r' % (name, x[:40]) for name, x in ABSENT if x in out]
    # Q #3 is neither purple nor of the watched size: no verdict.
    q3 = out[out.find('Q #3 '):out.find('\nstacks:')]
    if ' so: ' in q3:
        bad.append('a verdict for a texture neither purple nor of the watched size')
    return bad, out


MUTANTS = [
    ('a tag misnamed', "70: 'ImageIO'", "70: 'IOKit'"),
    ('a share mode misnamed', "4: 'shared'", "4: 'private'"),
    ('shared memory not seen', 'SHARED = (4, 5, 6, 7)', 'SHARED = (5, 6, 7)'),
    ('a file not seen', "    if r and r['external']:", '    if False:'),
    ('another watched size', 'WATCHED = (846, 1827)', 'WATCHED = (846, 1828)'),
    ('a return address not stepped back', '        addr = text + offset - 1', '        addr = text + offset'),
    ('debugging entries as symbols', "if ntype & 0xe0 or (ntype & 0x0e) != 0x0e", "if (ntype & 0x0e) != 0x0e"),
    ('local symbols dropped', "if ntype & 0xe0 or (ntype & 0x0e) != 0x0e", "if ntype & 0xe0 or (ntype & 0x0f) != 0x0f"),
    ('the text segment ignored', '    return text, syms', '    return 0, syms'),
    ('--image ignored', '            self.paths[os.path.basename(p)] = p', '            pass'),
    ('stacks not grouped', "stacks.setdefault(tuple(q['stack'][:frames]), []).append(q['n'])", "stacks.setdefault((q['n'],) + tuple(q['stack'][:frames]), []).append(q['n'])"),
    ('every line read', "        if not line.startswith(('Q #', 'QF #', 'S #', 'G ', 'A new ', 'A check ')):\n            continue", '        if False:\n            continue'),
    ('the journal\'s own S lines read', "line.startswith(('Q #', 'QF #', 'S #',", "line.startswith(('Q #', 'QF #', 'S ',"),
    ('a dump given to the first texture', "out['q'][-1]['dumps'].append(dump)", "out['q'][0]['dumps'].append(dump)"),
    ('blits as renders', "into = [e for e in d['entries'] if e['type'] == 'R' and", "into = [e for e in d['entries'] if e['type'] == 'B' and"),
    ('an entry outside its dump kept', "if dump is None or dump['n'] != n:", 'if dump is None:'),
    ('the frame trace not read', "    if t['t'] and os.path.isfile(args.frame_trace):", '    if False:'),
    ('QF lines not read', "        if not line.startswith(('Q #', 'QF #', 'S #',", "        if not line.startswith(('Q #', 'S #',"),
    ('a QF line for memory with no file', "if q['region'] is None or not q['region']['external'] or q['region'].get('path'):", "if q['region'] is None:"),
    ('the file mark not checked', "    if kv.get('file') != ('+' if r['external'] else '-'):", "    if False:"),
    ('a file without its path as none', "        return s + '; file: a file (path not read)'", "        return s + '; file: none'"),
    ('the surfaces not matched', "for c in e['colors']} & surfaces)", "for c in e['colors']} & set())"),
    ('the check by the Q number', "check = t['check'].get(q['slot'])", "check = t['check'].get(q['n'])"),
    ('a verdict for every texture', "        if q['purple'] or (q['width'], q['height']) == WATCHED:\n            out.append('  so: '", "        if True:\n            out.append('  so: '"),
]


def main():
    tool, frame_trace, work = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(work, exist_ok=True)
    if os.listdir(work):
        print('work dir not empty')
        return 1
    dsc = os.path.join(work, 'dsc')
    macho(os.path.join(dsc, 'System/Library/Frameworks/QuartzCore.framework/QuartzCore'),
          [('_CA_render_make', 0x0f, 0x180001000), ('_local_helper', 0x0e, 0x180002000), ('_a_stab', 0x2e, 0x180001800),
           ('_undefined', 0x01, 0)])
    image = os.path.join(work, 'plugin', 'NativeAdrenoMetal')
    macho(image, [('_nb_new_texture', 0x0f, 0x2000), ('_nb_other', 0x0f, 0x3000)], text=0)
    journal = os.path.join(work, 'pipelines.log')
    with open(journal, 'w') as f:
        f.write(JOURNAL)
    bad, out = failures(tool, frame_trace, journal, dsc, image)
    if bad:
        print('FAIL on the real tool:')
        for b in bad:
            print('  ' + b)
        print(out)
        return 1
    print('PASS: the real tool, %d checks' % (len(CHECKS) + len(ABSENT) + 1))
    source = open(tool).read()
    missed = 0
    for name, old, new in MUTANTS:
        if source.count(old) != 1:
            print('  mutant %-40s not applied' % name)
            missed += 1
            continue
        path = os.path.join(work, 'mutant.py')
        with open(path, 'w') as f:
            f.write(source.replace(old, new))
        bad, _ = failures(path, frame_trace, journal, dsc, image)
        print('  mutant %-40s %s' % (name, 'caught: ' + bad[0][:80] if bad else 'MISSED'))
        missed += not bad
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
