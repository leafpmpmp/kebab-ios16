#!/usr/bin/env python3
"""Read the plug-in's CPU sampler file (hj-0019's cpu-profile.log, pulled by LOGGET).

The file has `A` lines (address, offset, image, symbol; at most 4096 of them)
and `S` lines (seq, when, pause us, phase, run state, suspend, registers,
resume, then pc, lr and 6 frame-pointer frames). Frames are placed in the
plug-in or Turnip by their image's base (from the `A` lines) and __TEXT size.

Three steps:

  1. On this PC, list the plug-in's and Turnip's offsets:
       analyze-kebab-cpu-profile.py offsets PROFILE DIR
  2. On the Mac, name them (plug-in 18's dSYM, Turnip's unstripped build):
       atos -i -o .../NativeAdrenoMetal.dSYM/Contents/Resources/DWARF/NativeAdrenoMetal \
            -arch arm64 -l 0x0 -f DIR/plugin-offsets.txt > DIR/plugin.sym
       nm -n .../libvulkan_freedreno.dylib | grep -E ' [tT] ' > DIR/turnip.nm
  3. Back here:
       analyze-kebab-cpu-profile.py timeline PROFILE
       analyze-kebab-cpu-profile.py report PROFILE DIR --from SEQ --to SEQ

Rust names are demangled with binutils' c++filt (2.36 or later).
"""
import argparse, bisect, collections, re, subprocess, sys

PHASES = ['gap', 'encoding', 'pass', 'draw', 'end', 'bind', 'commit', 'wait']
RUNNING = 1  # TH_STATE_RUNNING
PLUGIN_IMAGE, TURNIP_IMAGE = 'NativeAdrenoMetal', 'libvulkan_freedreno.dylib'


def load(path):
    addresses, samples, bases = {}, [], {}
    with open(path, 'rb') as f:
        header = f.readline().decode('latin-1').rstrip('\n')
        if not header.startswith('HOUJI_CPU_PROFILE_V1'):
            sys.exit(f'{path}: not a sampler file')
        for line in f:
            p = line.rstrip(b'\n').split(b'\t')
            if p[0] == b'A' and len(p) >= 5:
                a, off = int(p[1], 16), int(p[2], 16)
                image = p[3].decode('latin-1')
                addresses[a] = (image, off, p[4].decode('latin-1'))
                if off:
                    bases[image] = a - off
            elif p[0] == b'S' and len(p) == 17:
                samples.append((int(p[1]), int(p[2]), int(p[3]), int(p[4]),
                                int(p[5]), [int(x, 16) for x in p[9:17] if int(x, 16)]))
    return header, addresses, samples, bases


class Places:
    def __init__(self, addresses, bases, plugin_size, turnip_size):
        self.addresses = addresses
        self.ours = []
        for image, size, name in ((PLUGIN_IMAGE, plugin_size, 'plugin'),
                                  (TURNIP_IMAGE, turnip_size, 'turnip')):
            if image in bases:
                self.ours.append((bases[image], size, name))
        others = sorted((b, i) for i, b in bases.items()
                        if i not in (PLUGIN_IMAGE, TURNIP_IMAGE))
        self.starts = [b for b, _ in others]
        self.others = others

    def place(self, a):
        for base, size, name in self.ours:
            if base <= a < base + size:
                return name, a - base
        if a in self.addresses:
            image, off, _ = self.addresses[a]
            return image, off
        i = bisect.bisect_right(self.starts, a) - 1
        return (self.others[i][1] + '~', a - self.others[i][0]) if i >= 0 else ('?', a)


def demangle(names):
    names = sorted(set(names))
    out = subprocess.run(['c++filt'], input='\n'.join(names) + '\n',
                         capture_output=True, text=True, check=True).stdout.split('\n')
    tidy = lambda s: re.sub(r'\[[0-9a-f]{16}\]', '', s)
    return {n: tidy(d) for n, d in zip(names, out)}


class Names:
    def __init__(self, directory, places):
        self.places = places
        offsets = [int(x, 16) for x in open(f'{directory}/plugin-offsets.txt').read().split()]
        groups = open(f'{directory}/plugin.sym').read().rstrip('\n').split('\n\n')
        if len(groups) != len(offsets):
            sys.exit(f'plugin.sym has {len(groups)} groups for {len(offsets)} offsets')
        raw = {}
        for off, group in zip(offsets, groups):
            lines = [l for l in group.split('\n') if l.strip()] or ['?']
            parse = lambda l: re.sub(r' \(in NativeAdrenoMetal\).*', '', l)
            # atos -i: innermost inlined frame first, the containing function last
            raw[off] = (parse(lines[0]), parse(lines[-1]), (re.findall(r'\(([^()]*:\d+)\)$', lines[0]) or [''])[0])
        d = demangle([n for v in raw.values() for n in v[:2]])
        self.plugin = {o: (d[i], d[c], fl) for o, (i, c, fl) in raw.items()}
        turnip = []
        for line in open(f'{directory}/turnip.nm'):
            p = line.split()
            if len(p) >= 3:
                turnip.append((int(p[0], 16), p[2][1:] if p[2].startswith('_') else p[2]))
        turnip.sort()
        td = demangle([n for _, n in turnip])
        self.turnip_at = [a for a, _ in turnip]
        self.turnip = [td[n] for _, n in turnip]

    def name(self, a):
        """(image, innermost name, containing function, file:line)"""
        image, off = self.places.place(a)
        if image == 'plugin':
            inner, outer, fl = self.plugin.get(off, ('?', '?', ''))
            return image, inner, outer, fl
        if image == 'turnip':
            i = bisect.bisect_right(self.turnip_at, off) - 1
            n = self.turnip[i] if i >= 0 else '?'
            return image, n, n, ''
        image = image.rstrip('~')
        sym = self.places.addresses[a][2] if a in self.places.addresses else '?'
        return image, f'{image}:{sym}', f'{image}:{sym}', ''


SHORTER = (('metal2vulkan_runtime::', 'm2v::'), ('native_metal_bridge::', 'nmb::'),
           ('alloc::collections::', ''), ('core::iter::', 'iter::'), ('core::', ''))


def short(name, width=120):
    for long, brief in SHORTER:
        name = name.replace(long, brief)
    return name if len(name) <= width else name[:width - 1] + '…'


def cmd_offsets(args):
    _, addresses, samples, bases = load(args.profile)
    places = Places(addresses, bases, args.plugin_size, args.turnip_size)
    found = {'plugin': set(), 'turnip': set()}
    for s in samples:
        for a in s[5]:
            image, off = places.place(a)
            if image in found:
                found[image].add(off)
    for image, offs in found.items():
        with open(f'{args.dir}/{image}-offsets.txt', 'w') as f:
            f.write(''.join(f'{o:#x}\n' for o in sorted(offs)))
        print(f'{image}: {len(offs)} offsets -> {args.dir}/{image}-offsets.txt')


def cmd_timeline(args):
    header, _, samples, _ = load(args.profile)
    print(header)
    t0 = samples[0][1]
    buckets = collections.OrderedDict()
    for s in samples:
        buckets.setdefault(int((s[1] - t0) / (args.bucket * 1e6)), []).append(s)
    print(f'{"from":>6} {"seq":>13} {"n":>5} {"draw%":>6} {"in-plug-in%":>12} {"running%":>9}')
    for b, ss in buckets.items():
        n = len(ss)
        print(f'{b * args.bucket:5}s {ss[0][0]:6}-{ss[-1][0]:<6} {n:5} '
              f'{100 * sum(s[3] == 3 for s in ss) / n:6.1f} {100 * sum(s[3] != 0 for s in ss) / n:12.1f} '
              f'{100 * sum(s[4] == RUNNING for s in ss) / n:9.1f}')


def pct(c, n):
    return f'{100 * c / n:5.1f}%'


def cmd_report(args):
    _, addresses, samples, bases = load(args.profile)
    places = Places(addresses, bases, args.plugin_size, args.turnip_size)
    names = Names(args.dir, places)
    X = [s for s in samples if args.lo <= s[0] <= args.hi]
    if not X:
        sys.exit('no samples in that range')
    span = (X[-1][1] - X[0][1]) / 1e6
    run = [s for s in X if s[4] == RUNNING]
    print(f'samples {X[0][0]}-{X[-1][0]}: {len(X)} over {span:.1f} s, {1e6 * span / len(X):.0f} us apart, '
          f'pause {sum(s[2] for s in X) / len(X):.0f} us; running {pct(len(run), len(X))} of the time')
    ours = sum(1 for s in run if any(places.place(a)[0] in ('plugin', 'turnip') for a in s[5]))
    print(f'running samples with a plug-in or Turnip frame: {pct(ours, len(run))}')

    print('\nphase      wall    running-in-phase  share-of-running')
    for p, label in enumerate(PHASES):
        n = sum(s[3] == p for s in X)
        r = sum(s[3] == p for s in run)
        print(f'{label:9} {pct(n, len(X))}  {pct(r, max(n, 1)):>15}  {pct(r, len(run)):>16}')

    def tables(S, label):
        n = len(S)
        leaf, anywhere, self_fn, incl = (collections.Counter() for _ in range(4))
        for s in S:
            frames = [names.name(a) for a in s[5]]
            leaf[frames[0][0]] += 1
            self_fn[(frames[0][0], frames[0][2])] += 1
            for i in {f[0] for f in frames}:
                anywhere[i] += 1
            for k in {(f[0], f[2]) for f in frames if f[0] in ('plugin', 'turnip')}:
                incl[k] += 1
        print(f'\n== {label}: {n} samples')
        print('  leaf image: ' + ', '.join(f'{k} {pct(v, n).strip()}' for k, v in leaf.most_common(8)))
        print('  image in any of the 8 frames: ' + ', '.join(f'{k} {pct(v, n).strip()}' for k, v in anywhere.most_common(8)))
        print('  own time, by containing function:')
        for (i, f), v in self_fn.most_common(args.top):
            print(f'    {pct(v, n)} {i:8} {short(f)}')
        print('  including callees (within the 8 frames; deep callers are undercounted):')
        for (i, f), v in incl.most_common(args.top):
            print(f'    {pct(v, n)} {i:8} {short(f)}')

    tables([s for s in X if s[3] == 3], 'draw phase')
    tables(run, 'all running samples')

    bursts, k = collections.Counter(), 0
    for s in X:
        if s[4] == RUNNING:
            k += 1
        elif k:
            bursts[min(k, 6)] += 1
            k = 0
    print('\nbusy stretches (consecutive running samples; 6 = 6 or more): '
          + ', '.join(f'{b}: {bursts[b]}' for b in sorted(bursts)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--plugin-size', type=lambda x: int(x, 0), default=0x1600000,
                    help="the plug-in's __TEXT vmsize (otool -l); default plug-in 18's")
    ap.add_argument('--turnip-size', type=lambda x: int(x, 0), default=0xeb4000,
                    help="Turnip's __TEXT vmsize; default the build in overlay 18/19")
    sub = ap.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('offsets'); o.add_argument('profile'); o.add_argument('dir')
    t = sub.add_parser('timeline'); t.add_argument('profile'); t.add_argument('--bucket', type=int, default=5)
    r = sub.add_parser('report'); r.add_argument('profile'); r.add_argument('dir')
    r.add_argument('--from', dest='lo', type=int, default=0)
    r.add_argument('--to', dest='hi', type=int, default=1 << 62)
    r.add_argument('--top', type=int, default=25)
    args = ap.parse_args()
    {'offsets': cmd_offsets, 'timeline': cmd_timeline, 'report': cmd_report}[args.cmd](args)


if __name__ == '__main__':
    main()
