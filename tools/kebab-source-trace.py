#!/usr/bin/env python3
"""kebab hj-0029: reads the source trace's lines from a pulled pipeline journal (graphics/metal/AdrenoMetal/
NativeSourceTrace.h and the frontend's source_hook in houji state them) and says where the 846 x 1827 pictures come from.

For each ASTC texture the trace saw (its Q line, with the A new and A check lines of the same texture): how its bytes
reached backboardd (the memory's region: its allocator's tag by name, the share mode, the references to its object, a file
behind it, whose path the QF line gives for the purple and watched ones) and the call stack that made it, each frame named against the images in --dsc (the Mac's extracted shared cache)
and --image (more binaries, the plug-in's own); stacks in common across textures. For each texture of the watched size or
found purple: the GPU work of the 5 s before (its G dump: renders into the watched size first, then blits touching it, then
the rest counted) and the textures of the watched size made then (S lines). Then the frame trace's windows, as
tools/kebab-frame-trace.py reads them.

Usage: python3 -I kebab-source-trace.py JOURNAL [--dsc DIR] [--image PATH ...] [--frame-trace TOOL] [--frames N]
Reads only `Q #`, `QF #`, `S #`, `G `, `A new `, `A check ` and `T ` lines (the journal's own `S t=` lines are not the trace's); prints no other journal content. The images are read as
data (their load commands and symbol tables), never run.
"""
import argparse
import collections
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys

WATCHED = (846, 1827)
SHARE = {1: 'copy-on-write', 2: 'private', 3: 'empty', 4: 'shared', 5: 'true-shared', 6: 'private-aliased', 7: 'shared-aliased'}
# Apple's VM_MEMORY_* tags (mach/vm_statistics.h), those an image or a picture's bytes may carry.
TAGS = {1: 'malloc', 2: 'malloc-small', 3: 'malloc-large', 4: 'malloc-huge', 7: 'malloc-tiny', 8: 'malloc-large-reusable',
        9: 'malloc-large-reused', 11: 'malloc-nano', 12: 'malloc-medium', 20: 'mach-msg', 21: 'IOKit', 30: 'stack',
        33: 'dylib', 41: 'Foundation', 42: 'CoreGraphics', 51: 'CoreAnimation (LayerKit)', 52: 'CGImage',
        54: 'CoreGraphics-data', 55: 'CoreGraphics-shared', 56: 'CoreGraphics-framebuffers', 57: 'CoreGraphics-backingstores',
        60: 'dyld', 61: 'dyld-malloc', 68: 'CoreImage', 70: 'ImageIO', 73: 'os-alloc-once', 74: 'libdispatch', 75: 'Accelerate',
        76: 'CoreUI', 77: 'CoreUI-file', 88: 'IOSurface', 100: 'IOAccelerator', 103: 'CoreUI-cached-image-data'}
SHARED = (4, 5, 6, 7)


# ---- the lines ----

def fields(words):
    """`key=value` words as a dict, the rest as a list."""
    kv, rest = {}, []
    for w in words:
        k, eq, v = w.partition('=')
        if eq and re.fullmatch(r'[a-z]+', k):
            kv[k] = v
        else:
            rest.append(w)
    return kv, rest


def region(kv, rest):
    """The region part of a Q line: a dict, or None for `region=none`."""
    if kv.get('region', 'none') == 'none':
        return None
    m = re.fullmatch(r'0x([0-9a-f]+)\+0x([0-9a-f]+)', kv['region'])
    if not m:
        raise ValueError('region')
    r = dict(start=int(m.group(1), 16), size=int(m.group(2), 16))
    for w in rest:
        for key, pattern in (('offset', r'off0x([0-9a-f]+)'), ('tag', r'tag(\d+)'), ('share', r'sm(\d+)'), ('refs', r'rc(\d+)'),
                             ('external', r'ext(\d+)'), ('shadow', r'sh(\d+)'), ('depth', r'dp(\d+)')):
            m = re.fullmatch(pattern, w)
            if m:
                r[key] = int(m.group(1), 16 if key == 'offset' else 10)
        m = re.fullmatch(r'pr(\d+)/(\d+)', w)
        if m:
            r['protection'] = (int(m.group(1)), int(m.group(2)))
    if 'pages' in kv:
        r['pages'] = tuple(int(x) for x in kv['pages'].split('/'))
    for key in ('offset', 'tag', 'share', 'refs', 'external'):
        if key not in r:
            raise ValueError('region ' + key)
    if kv.get('file') != ('+' if r['external'] else '-'):
        raise ValueError('region file')
    return r


def stack(kv):
    s = kv.get('st', '-')
    if s in ('', '-'):
        return []
    out = []
    for f in s.split(';'):
        m = re.fullmatch(r'(.+)\+0x([0-9a-f]+)', f)
        if m:
            out.append((m.group(1), int(m.group(2), 16)))
        elif re.fullmatch(r'\?0x[0-9a-f]+', f):
            out.append((None, int(f[3:], 16)))
        else:
            raise ValueError('frame')
    return out


def tex(word):
    """A G line's texture `oN:WxH:fF:kK[:sS]` or buffer `bN`."""
    m = re.fullmatch(r'o(\d+):(\d+)x(\d+):f(\d+):k([0-9a-f]+)(?::s(\d+))?', word)
    if m:
        return dict(object=int(m.group(1)), width=int(m.group(2)), height=int(m.group(3)), format=int(m.group(4)),
                    kind=int(m.group(5), 16), surface=int(m.group(6) or 0))
    m = re.fullmatch(r'b(\d+)', word)
    if m:
        return dict(buffer=int(m.group(1)))
    raise ValueError('texture')


def entry(words):
    """A G entry line's words after `G DUMP`."""
    m = re.fullmatch(r'#(\d+)', words[0])
    if not m or words[1] not in ('R', 'B', 'C') or not re.fullmatch(r't\d+', words[2]) or not re.fullmatch(r'cb\d+', words[3]):
        raise ValueError('entry')
    e = dict(seq=int(m.group(1)), type=words[1], t=int(words[2][1:]), cb=int(words[3][2:]), traced=False, colors=[], sampled=[],
             copies=[], more_sampled=False, more_copies=False)
    for w in words[4:]:
        if w == 'traced':
            e['traced'] = True
        elif re.match(r'c\d+=', w):
            slot, rest = w[1:].split('=', 1)
            t, actions = rest.rsplit(':', 1)
            a = re.fullmatch(r'L(\d+)S(\d+)', actions)
            if not a:
                raise ValueError('colour')
            e['colors'].append(dict(slot=int(slot), texture=tex(t), load=int(a.group(1)), store=int(a.group(2))))
        elif w.startswith('ft='):
            for x in w[3:].split(','):
                if x == '+':
                    e['more_sampled'] = True
                else:
                    e['sampled'].append(tex(x))
        elif w.startswith('cp='):
            for x in w[3:].split(','):
                if x == '+':
                    e['more_copies'] = True
                else:
                    a, b = x.split('>')
                    e['copies'].append((tex(a), tex(b)))
        else:
            raise ValueError('entry word')
    return e


def parse(lines):
    """The trace's lines, in journal order: Q, S, dumps (each after the Q line before it), A new and A check by slot."""
    out = dict(q=[], s=[], dumps=[], new={}, check={}, start=None, bad=0, t=[])
    dump = None
    for line in lines:
        line = line.rstrip('\n')
        if line.startswith('T '):
            out['t'].append(line)
            continue
        if not line.startswith(('Q #', 'QF #', 'S #', 'G ', 'A new ', 'A check ')):
            continue
        w = line.split(' ')
        try:
            if w[0] == 'QF':
                m = re.fullmatch(r'QF #(\d+) file=(.+)', line)
                q = next(x for x in out['q'] if x['n'] == int(m.group(1)))
                if q['region'] is None or not q['region']['external'] or q['region'].get('path'):
                    raise ValueError('QF')
                q['region']['path'] = m.group(2)
            elif w[0] == 'Q':
                kv, rest = fields(w[1:])
                m = re.fullmatch(r'(\d+)x(\d+)', rest[3])
                q = dict(n=int(w[1][1:]), slot=int(rest[1][1:]), format=int(rest[2][1:]), width=int(m.group(1)), height=int(m.group(2)),
                         memory=rest[4][1:], length=int(rest[5][3:]), purple='purple' in rest, region=region(kv, rest),
                         stack=stack(kv), t=int(next(x for x in rest if re.fullmatch(r't\d+', x))[1:]), dumps=[])
                if not w[1].startswith('#') or not rest[1].startswith('a') or not rest[4].startswith('m') or not rest[5].startswith('len'):
                    raise ValueError('Q')
                out['q'].append(q)
            elif w[0] == 'S':
                kv, rest = fields(w[1:])
                m = re.fullmatch(r'(\d+)x(\d+)', rest[4])
                s = dict(n=int(w[1][1:]), how=rest[1], object=int(rest[2][1:]), format=int(rest[3][1:]), width=int(m.group(1)),
                         height=int(m.group(2)), stack=stack(kv), surface=None, t=int(next(x for x in rest if re.fullmatch(r't\d+', x))[1:]))
                for x in rest:
                    if re.fullmatch(r'surf\d+', x):
                        s['surface'] = int(x[4:])
                    elif re.fullmatch(r'fcc[0-9a-f]{8}', x):
                        s['fourcc'] = x[3:]
                out['s'].append(s)
            elif w[0] == 'G' and w[1] == 'start':
                out['start'] = line
            elif w[0] == 'G' and w[1] == 'dump':
                m = re.fullmatch(r'G dump (\d+) why=(\w+) from t(\d+) to t(\d+) entries (\d+) written-before (\d+) cut (\d+) ring-from (t\d+|-)', line)
                if not m:
                    raise ValueError('dump')
                dump = dict(n=int(m.group(1)), why=m.group(2), start=int(m.group(3)), end=int(m.group(4)), count=int(m.group(5)),
                            before=int(m.group(6)), cut=int(m.group(7)), oldest=m.group(8), entries=[],
                            q=out['q'][-1]['n'] if out['q'] else None)
                out['dumps'].append(dump)
                if out['q']:
                    out['q'][-1]['dumps'].append(dump)
            elif w[0] == 'G':
                n = int(w[1])
                if dump is None or dump['n'] != n:
                    raise ValueError('an entry outside its dump')
                dump['entries'].append(entry(w[2:]))
            elif line.startswith('A new '):
                out['new'][int(w[2][1:])] = line
            else:
                out['check'][int(w[2][1:])] = line
        except (IndexError, ValueError, StopIteration, AttributeError, KeyError):
            out['bad'] += 1
    return out


# ---- the images ----

def macho_symbols(path):
    """An image's __TEXT address and its defined symbols [(address, name)] sorted, read from its Mach-O (arm64), or None."""
    with open(path, 'rb') as f:
        data = f.read()
    base = 0
    if data[:4] in (b'\xca\xfe\xba\xbe',):
        n = struct.unpack_from('>I', data, 4)[0]
        for i in range(min(n, 16)):
            cpu, _, off, size, _ = struct.unpack_from('>IIIII', data, 8 + 20 * i)
            if cpu == 0x0100000c:
                base = off
                break
        else:
            return None
    if data[base:base + 4] != b'\xcf\xfa\xed\xfe':
        return None
    ncmds, sizeofcmds = struct.unpack_from('<II', data, base + 16)
    at, end = base + 32, base + 32 + sizeofcmds
    text, symtab = None, None
    for _ in range(min(ncmds, 4096)):
        if at + 8 > end:
            break
        cmd, size = struct.unpack_from('<II', data, at)
        if size < 8:
            break
        if cmd == 0x19 and data[at + 8:at + 24].rstrip(b'\0') == b'__TEXT':
            text = struct.unpack_from('<Q', data, at + 24)[0]
        elif cmd == 0x2:
            symtab = struct.unpack_from('<IIII', data, at + 8)
        at += size
    if text is None or symtab is None:
        return None
    symoff, nsyms, stroff, strsize = symtab
    syms = []
    for i in range(nsyms):
        o = base + symoff + 16 * i
        if o + 16 > len(data):
            break
        strx, ntype, sect, _, value = struct.unpack_from('<IBBHQ', data, o)
        if ntype & 0xe0 or (ntype & 0x0e) != 0x0e or not value or strx >= strsize:
            continue
        s = base + stroff + strx
        e = data.find(b'\0', s, base + stroff + strsize)
        name = data[s:e if e >= 0 else s].decode('ascii', 'replace')
        if name:
            syms.append((value, name))
    syms.sort()
    return text, syms


class Names:
    """Frames named against images: those passed by path, then those found by name under the shared cache's folder."""

    def __init__(self, dsc, images):
        self.dsc, self.paths, self.loaded = dsc, {}, {}
        for p in images:
            self.paths[os.path.basename(p)] = p

    def find(self, names):
        wanted = {n for n in names if n and n not in self.paths}
        if not self.dsc or not wanted:
            return
        for root, dirs, files in os.walk(self.dsc):
            for f in files:
                if f in wanted and f not in self.paths:
                    self.paths[f] = os.path.join(root, f)

    def image(self, name):
        if name not in self.loaded:
            path = self.paths.get(name)
            try:
                self.loaded[name] = macho_symbols(path) if path else None
            except (OSError, struct.error):
                self.loaded[name] = None
        return self.loaded[name]

    def name(self, image, offset):
        """`symbol+0xD` for a return address (looked up one byte back), or '' if unknown."""
        got = self.image(image) if image else None
        if not got:
            return ''
        text, syms = got
        addr = text + offset - 1
        lo, hi = 0, len(syms)
        while lo < hi:
            mid = (lo + hi) // 2
            if syms[mid][0] <= addr:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return ''
        value, sym = syms[lo - 1]
        return '%s+0x%x' % (sym, text + offset - value)


def demangle(names):
    tool = shutil.which('c++filt') or shutil.which('llvm-cxxfilt')
    plain = sorted({n.rsplit('+0x', 1)[0] for n in names if n})
    if not tool or not plain:
        return {}
    try:
        r = subprocess.run([tool], input='\n'.join(plain) + '\n', capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return {}
    got = r.stdout.split('\n')
    return {a: b for a, b in zip(plain, got) if b and b != a} if r.returncode == 0 else {}


# ---- the report ----

def watched(t):
    return (t.get('width'), t.get('height')) == WATCHED


def tex_text(t):
    if 'buffer' in t:
        return 'buffer %d' % t['buffer']
    s = 'o%d %dx%d f%d k%x' % (t['object'], t['width'], t['height'], t['format'], t['kind'])
    return s + (' surface %d' % t['surface'] if t['surface'] else '')


def entry_text(e):
    s = '#%d %s t%d cb%d%s' % (e['seq'], {'R': 'render', 'B': 'blit', 'C': 'compute'}[e['type']], e['t'], e['cb'], ' traced' if e['traced'] else '')
    if e['colors']:
        s += ' into ' + ', '.join('c%d=%s L%dS%d' % (c['slot'], tex_text(c['texture']), c['load'], c['store']) for c in e['colors'])
    if e['sampled']:
        s += ' sampling ' + ', '.join(tex_text(t) for t in e['sampled']) + (' and more' if e['more_sampled'] else '')
    if e['copies']:
        s += ' copying ' + ', '.join('%s > %s' % (tex_text(a), tex_text(b)) for a, b in e['copies']) + (' and more' if e['more_copies'] else '')
    return s


def region_text(r):
    if r is None:
        return 'no region holds it'
    s = 'region 0x%x+0x%x, at +0x%x; tag %d (%s); %s (sm%d), %d reference%s to its object' % (
        r['start'], r['size'], r['offset'], r['tag'], TAGS.get(r['tag'], 'untagged' if r['tag'] == 0 else 'other'),
        SHARE.get(r['share'], 'unknown'), r['share'], r['refs'], '' if r['refs'] == 1 else 's')
    if 'pages' in r:
        s += '; pages resident %d, dirtied %d, shared-now-private %d, swapped %d' % r['pages']
    if not r['external']:
        return s + '; file: none'
    path = r.get('path')
    if path is None:
        return s + '; file: a file (path not read)'
    return s + '; file: ' + ('unread, error %s' % path[1:] if path.startswith('?') else path)


def verdict(q):
    r = q['region']
    words = []
    if r and r['external']:
        path = r.get('path') or '?'
        words.append('its bytes are a file\'s (%s)' % (path if not path.startswith('?') else 'its path unread'))
    elif r and r['share'] in SHARED and r['refs'] >= 2:
        words.append('its bytes are shared memory, mapped elsewhere too (%d references): another process\'s, or a surface\'s' % r['refs'])
    elif r:
        words.append('its bytes are backboardd\'s own memory (%s)' % SHARE.get(r['share'], '?'))
    if q['dumps']:
        renders = [e for d in q['dumps'] for e in d['entries'] if e['type'] == 'R' and any(watched(c['texture']) for c in e['colors'])]
        words.append('backboardd rendered into the watched size %d time%s in the 5 s before' % (len(renders), '' if len(renders) == 1 else 's')
                     if renders else 'backboardd rendered nothing of the watched size in the 5 s before')
    else:
        words.append('no dump for it (past the caps)')
    return '; '.join(words)


def report(t, names, frames, windows_text):
    out = []
    images = {img for q in t['q'] for img, _ in q['stack'][:frames]} | {img for s in t['s'] for img, _ in s['stack'][:frames]}
    names.find(images)
    named = {}
    for q in t['q'] + t['s']:
        for img, off in q['stack'][:frames]:
            named[(img, off)] = names.name(img, off)
    nice = demangle(named.values())

    def frame_line(i, img, off):
        n = named.get((img, off), '')
        if n:
            sym, _, delta = n.rpartition('+0x')
            n = '  ' + nice.get(sym, sym) + '+0x' + delta
        return '    %2d %s%s' % (i, ('%s+0x%x' % (img, off)) if img else '?0x%x' % off, n)

    purple = [q for q in t['q'] if q['purple']]
    big = [q for q in t['q'] if (q['width'], q['height']) == WATCHED]
    out.append('source trace: %d ASTC textures (Q), %d of the watched size, %d purple; %d textures of the watched size made (S); '
               '%d dumps, %d entries; %d lines not understood' % (len(t['q']), len(big), len(purple), len(t['s']), len(t['dumps']),
                                                                   sum(len(d['entries']) for d in t['dumps']), t['bad']))
    if t['start']:
        out.append(t['start'])
    out.append('')
    stacks = collections.OrderedDict()
    for q in t['q']:
        stacks.setdefault(tuple(q['stack'][:frames]), []).append(q['n'])
    order = {k: i + 1 for i, k in enumerate(stacks)}
    for q in t['q']:
        head = 'Q #%d (A new #%d) f%d %dx%d len %d%s t%d: stack %d' % (q['n'], q['slot'], q['format'], q['width'], q['height'], q['length'],
                                                                       ' PURPLE' if q['purple'] else '', q['t'], order[tuple(q['stack'][:frames])])
        out.append(head)
        check = t['check'].get(q['slot'])
        if check:
            out.append('  check: ' + ' '.join(check.split(' ')[3:]))
        out.append('  ' + region_text(q['region']))
        if q['purple'] or (q['width'], q['height']) == WATCHED:
            out.append('  so: ' + verdict(q))
    out.append('')
    out.append('stacks:')
    for k, users in stacks.items():
        out.append('  stack %d (Q %s):' % (order[k], ', '.join('#%d' % n for n in users)))
        out += [frame_line(i, img, off) for i, (img, off) in enumerate(k)]
    if t['s']:
        out.append('')
        out.append('textures of the watched size made:')
        for s in t['s']:
            out.append('  S #%d %s o%d f%d %dx%d%s t%d' % (s['n'], s['how'], s['object'], s['format'], s['width'], s['height'],
                                                        ' surface %d fcc %s' % (s['surface'], s.get('fourcc', '?')) if s['surface'] else '', s['t']))
            out += ['  ' + frame_line(i, img, off) for i, (img, off) in enumerate(s['stack'][:min(frames, 8)])]
    for q in t['q']:
        for d in q['dumps']:
            out.append('')
            out.append('the GPU work before Q #%d (dump %d, %s, t%d to t%d: %d entries, %d written before, %d cut; the ring from %s):' % (
                q['n'], d['n'], d['why'], d['start'], d['end'], d['count'], d['before'], d['cut'], d['oldest']))
            into = [e for e in d['entries'] if e['type'] == 'R' and any(watched(c['texture']) for c in e['colors'])]
            touching = [e for e in d['entries'] if e['type'] == 'B' and any(watched(a) or watched(b) for a, b in e['copies'])]
            sampling = [e for e in d['entries'] if e not in into and any(watched(x) for x in e['sampled'])]
            out.append('  renders into the watched size: %d' % len(into))
            out += ['    ' + entry_text(e) for e in into]
            out.append('  blits touching it: %d' % len(touching))
            out += ['    ' + entry_text(e) for e in touching]
            out.append('  other encoders sampling it: %d' % len(sampling))
            out += ['    ' + entry_text(e) for e in sampling[:16]]
            kinds = collections.Counter(e['type'] for e in d['entries'])
            out.append('  all: %d render, %d blit, %d compute; the last before it:' % (kinds['R'], kinds['B'], kinds['C']))
            out += ['    ' + entry_text(e) for e in d['entries'][-8:]]
    surfaces = {s['surface'] for s in t['s'] if s['surface']}
    if surfaces:
        hit = sorted({c['texture']['surface'] for d in t['dumps'] for e in d['entries'] for c in e['colors']} & surfaces)
        out.append('')
        out.append('surfaces of the watched size rendered into in a dump: ' + (', '.join(str(x) for x in hit) if hit else 'none'))
    if windows_text:
        out.append('')
        out.append('frame trace windows (tools/kebab-frame-trace.py):')
        out += ['  ' + x if x else '' for x in windows_text]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('journal')
    ap.add_argument('--dsc', help="the folder of the Mac's extracted shared cache, to name frames")
    ap.add_argument('--image', action='append', default=[], help='another binary to name frames by (its file name is the image name)')
    ap.add_argument('--frame-trace', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kebab-frame-trace.py'))
    ap.add_argument('--frames', type=int, default=32)
    args = ap.parse_args()
    with open(args.journal, errors='replace') as f:
        t = parse(f)
    windows_text = None
    if t['t'] and os.path.isfile(args.frame_trace):
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location('kebab_frame_trace', args.frame_trace)
        ft = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ft)
        windows, pipelines, bad = ft.parse(t['t'])
        windows_text = ft.report(windows, pipelines, bad)
    print('\n'.join(report(t, Names(args.dsc, args.image), args.frames, windows_text)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
