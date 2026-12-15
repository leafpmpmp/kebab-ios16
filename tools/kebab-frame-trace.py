#!/usr/bin/env python3
"""kebab hj-0026: reads the frame trace's `T` lines from a pulled pipeline journal (graphics/metal/AdrenoMetal/bridge/
NativeFrameTrace.rs in houji states them) and finds where the purple comes from.

In each window, every colour attachment's copy after a pass is set against what the attachment held as the pass began: its
copy before the pass (a Load), else its last copy in the window (an earlier pass's after, or a sampled copy), else its clear
colour (a Clear). A pass whose attachment comes out with at least --min-texels more texels of the purple's signature (red
and blue within 2, green at least 8 below both) adds the signature; the window's first such pass is shown with its draws:
their pipelines (label and functions, from the R lines), the textures they sampled as measured, and the bytes they bound.
Also shown: whether that pass's sampled textures were clean, naming those the trace skipped (a compressed format, a
framebuffer-only texture: not measured, so not known clean); textures whose first sight in the window (a copy before a
pass, or a sampled copy) already has the signature or pure magenta, with their kind (their content came from outside the
window: another frame, a blit, another process); textures that change between two traced passes (a blit, a compute pass,
another command buffer); clears to a signature colour; and windows cut by the copies' cap.

Usage: python3 -I kebab-frame-trace.py JOURNAL [--window N] [--min-texels N]
Reads only `T ` lines; prints no other journal content.
"""
import argparse
import collections
import re
import sys

KINDS = [(1, 'IOSurface'), (2, 'over-buffer'), (4, 'no-copy'), (8, 'heap'), (16, 'view'), (32, 'fb-only'), (64, 'drawable')]
LOADS = {0: 'DontCare', 1: 'Load', 2: 'Clear'}


def is_signature(c):
    r, g, b = c[0], c[1], c[2]
    return abs(r - b) <= 2 and g + 8 <= min(r, b)


def kind_text(k):
    words = [name for bit, name in KINDS if k & bit]
    return '+'.join(words) or 'plain'


def stats(text):
    """A copy's measure (`n=.. grey=.. sig=.. mag=.. box=.. a=..-.. grid=CxR:..`), or None."""
    m = re.fullmatch(r'n=(\d+) grey=(\d+) sig=(\d+|-) mag=(\d+|-) box=([\d,]+|-) a=(\d+)-(\d+) grid=(\d+)x(\d+):([0-9a-f.]*)', text)
    if not m:
        return None
    n, grey, sig, mag, box, a0, a1, cols, rows, grid = m.groups()
    cells = [tuple(int(c[i:i + 2], 16) for i in (0, 2, 4, 6)) for c in grid.split('.') if c]
    if len(cells) != int(cols) * int(rows) or any(len(c) != 8 for c in grid.split('.')):
        return None
    return dict(n=int(n), grey=int(grey), sig=None if sig == '-' else int(sig), mag=None if mag == '-' else int(mag),
                box=None if box == '-' else tuple(int(x) for x in box.split(',')), alpha=(int(a0), int(a1)),
                cols=int(cols), rows=int(rows), grid=cells)


def short(s):
    if s is None:
        return 'unmeasured'
    sig = '-' if s['sig'] is None else s['sig']
    mag = '-' if s['mag'] is None else s['mag']
    box = '' if not s['box'] else ' box=%d,%d,%d,%d' % s['box']
    mean = [round(sum(c[k] for c in s['grid']) / max(len(s['grid']), 1)) for k in range(4)]
    return 'n=%d sig=%s mag=%s%s a=%d-%d mean=%02x%02x%02x%02x' % (s['n'], sig, mag, box, s['alpha'][0], s['alpha'][1], *mean)


def new_pass():
    return dict(cb=0, size='', colors=[], draws=[], copies=[], skips=[], errors=[], bindings=collections.defaultdict(list))


def parse(lines):
    windows = collections.OrderedDict()
    pipelines = {}
    bad = 0

    def window(w):
        return windows.setdefault(w, dict(t=None, textures={}, passes=collections.OrderedDict()))

    def at(wp):
        w, p = (int(x) for x in wp.split('.')[:2])
        return window(w)['passes'].setdefault(p, new_pass())

    for line in lines:
        if not line.startswith('T '):
            continue
        f = line.rstrip('\n').split(' ')
        try:
            if f[1] == 'W':
                window(int(f[2]))['t'] = int(f[3][2:])
            elif f[1] == 'K':
                w, tid = int(f[2]), int(f[3][1:])
                dims = f[5].split('x')
                window(w)['textures'][tid] = dict(format=int(f[4][1:]), width=int(dims[0]), height=int(dims[1]),
                                                  samples=int(f[8][1:]), type=int(f[9][2:]), storage=int(f[10][2:]),
                                                  kind=int(f[13][1:], 16))
            elif f[1] == 'R':
                pipelines[int(f[2])] = ' '.join(f[3:])
            elif f[1] == 'P':
                p = at(f[2])
                p['cb'], p['size'] = int(f[3][2:]), f[4] + ' ' + f[5]
                for c in f[6:]:
                    slot, rest = c.split('=', 1)
                    tex, level, sl, actions, clear = rest.split(':')
                    m = re.fullmatch(r'L(\d+)S(\d+)', actions)
                    p['colors'].append(dict(slot=int(slot[1:]), texture=int(tex[1:]), level=int(level[1:]), slice=int(sl[2:]),
                                            load=int(m.group(1)), store=int(m.group(2)),
                                            clear=tuple(float(x) for x in clear.split(','))))
            elif f[1] == 'D':
                p = at(f[2])
                d = dict(index=int(f[2].split('.')[2]), pipeline=int(f[3][1:]), text=' '.join(f[4:]), sampled=[])
                for word in f[4:]:
                    if word.startswith(('ft=', 'vt=')) and len(word) > 3:
                        d['sampled'] += [int(x.split(':t')[1]) for x in word[3:].split(',')]
                p['draws'].append(d)
            elif f[1] == 'B':
                at(f[2])['bindings'][int(f[2].split('.')[2])].append(' '.join(f[3:]))
            elif f[1] == 'C':
                s = stats(' '.join(f[7:]))
                if s is None:
                    bad += 1
                at(f[2])['copies'].append(dict(when=f[3], texture=int(f[4][1:]), stats=s))
            elif f[1] == 'S':
                at(f[2])['skips'].append(dict(when=f[3], texture=int(f[4][1:]), why=' '.join(f[5:])))
            elif f[1] in ('E', 'X'):
                at(f[2])['errors'].append(f[1] + ' ' + ' '.join(f[3:]))
            else:
                bad += 1
        except (IndexError, ValueError, AttributeError):
            bad += 1
    return windows, pipelines, bad


def clear_stats(colour, texels):
    c = [max(0, min(255, round(x * 255))) for x in colour]
    return dict(n=texels, sig=texels if is_signature(c) else 0, clear=c)


def analyse(wid, window, min_texels):
    """Per pass, each attachment's signature before and after, and the window's events."""
    known, seen = {}, set()
    rows, events, first = [], [], None
    for index, p in window['passes'].items():
        copy = {(c['when'], c['texture']): c['stats'] for c in p['copies']}
        for c in p['copies']:
            t, s = c['texture'], c['stats']
            if c['when'] != 'after' and t not in seen and s is not None and ((s['sig'] or 0) or (s['mag'] or 0)):
                k = window['textures'].get(t)
                what = ' and '.join(x for x, n in (('the signature', s['sig']), ('magenta', s['mag'])) if n)
                events.append('pass %d.%d t%d first seen with %s: %s (%s)' % (wid, index, t, what, short(s), kind_text(k['kind']) if k else '?'))
            seen.add(t)
        for a in p['colors']:
            t = a['texture']
            before = copy.get(('before', t))
            if before is not None and t in known and (known[t]['sig'] or 0) < (before['sig'] or 0):
                events.append('pass %d.%d t%d changed between traced passes: sig %s -> %s' % (wid, index, t, known[t]['sig'], before['sig']))
            if a['load'] == 1:
                prior, whence = (before, 'before') if before is not None else (known.get(t), 'earlier copy')
            elif a['load'] == 2:
                prior, whence = clear_stats(a['clear'], (copy.get(('after', t)) or {}).get('n', 0)), 'clear'
                if prior['sig']:
                    events.append('pass %d.%d t%d cleared to a signature colour %02x%02x%02x%02x' % (wid, index, t, *prior['clear']))
            else:
                prior, whence = None, 'DontCare'
            after = copy.get(('after', t))
            if after is None or after['sig'] is None:
                continue
            base = (prior or {}).get('sig') or 0
            delta = after['sig'] - base
            rows.append((index, t, whence, prior, after, delta))
            if delta >= min_texels and first is None:
                inputs = [u for d in p['draws'] for u in d['sampled']]
                dirty = sorted({u for u in inputs if ((known.get(u) or copy.get(('in', u)) or {}).get('sig') or 0)})
                # kebab hj-0027: an input the trace skipped (run 171's ASTC snapshots) was not measured, so is not known clean.
                skipped = {s['texture']: s['why'] for s in p['skips'] if s['when'] == 'in'}
                unmeasured = sorted({u for u in inputs if u in skipped and (known.get(u) or copy.get(('in', u))) is None})
                note = ('no draws' if not p['draws'] else 'input %s has it' % ','.join('t%d' % u for u in dirty) if dirty else
                        'measured inputs clean' if unmeasured else 'inputs clean')
                if p['draws'] and unmeasured:
                    note += '; not measured: %s' % ', '.join('t%d (%s)' % (u, skipped[u]) for u in unmeasured)
                first = (index, t, whence, prior, after, delta, note)
            known[t] = after
        for c in p['copies']:
            if c['when'] == 'in' and c['stats'] is not None:
                known[c['texture']] = c['stats']
    return rows, events, first, known


def label(line):
    if line is None:
        return '(no R line)'
    lab = re.search(r' label=(\S+)', line)
    v = re.search(r' \| v (\S+)', line)
    f = re.search(r' \| f (\S+)', line)
    return '%s v=%s f=%s' % (lab.group(1) if lab else '-', v.group(1) if v else '-', f.group(1) if f else '-')


def show_pass(out, wid, index, p, window, pipelines, known):
    out.append('  pass %d.%d cb%d %s: %s' % (wid, index, p['cb'], p['size'], ' '.join(
        'c%d=t%d:%s%s' % (a['slot'], a['texture'], LOADS.get(a['load'], a['load']),
                           '(%s)' % ','.join('%g' % x for x in a['clear']) if a['load'] == 2 else '') for a in p['colors'])))
    for c in p['copies']:
        out.append('    %-6s t%d %s' % (c['when'], c['texture'], short(c['stats'])))
    for s in p['skips']:
        out.append('    skip   t%d %s %s' % (s['texture'], s['when'], s['why']))
    for e in p['errors']:
        out.append('    ' + e)
    for d in p['draws']:
        out.append('    draw %d r%d %s: %s' % (d['index'], d['pipeline'], label(pipelines.get(d['pipeline'])), d['text']))
        for t in dict.fromkeys(d['sampled']):
            k = window['textures'].get(t)
            what = 'f%d %dx%d %s' % (k['format'], k['width'], k['height'], kind_text(k['kind'])) if k else '?'
            out.append('      t%d %s: %s' % (t, what, short(known.get(t)) if t in known else 'not copied'))
        for b in p['bindings'].get(d['index'], []):
            out.append('      bound ' + (b if len(b) <= 140 else b[:140] + '...'))


def report(windows, pipelines, bad, only=None, min_texels=16):
    out = []
    adding = collections.Counter()
    outside = collections.Counter()
    found, detail = 0, None
    for wid, w in windows.items():
        rows, events, first, known = analyse(wid, w, min_texels)
        p = w['passes']
        draws = sum(len(x['draws']) for x in p.values())
        copies = sum(len(x['copies']) for x in p.values())
        skips = sum(len(x['skips']) for x in p.values())
        errors = sum(len(x['errors']) for x in p.values())
        head = 'window %d t=%sms: %d passes, %d draws, %d copies, %d skipped, %d errors' % (wid, w['t'], len(p), draws, copies, skips, errors)
        if any(s['why'] == 'cap' for x in p.values() for s in x['skips']):
            head += '; cut by the cap'
        if first:
            found += 1
            index, t, whence, prior, after, delta, note = first
            head += '; first pass adding the signature: %d.%d t%d +%d (from %s; %s)' % (wid, index, t, delta, whence, note)
            for d in p[index]['draws']:
                adding[label(pipelines.get(d['pipeline']))] += 1
            if detail is None:
                detail = wid
        out.append(head)
        for e in events:
            out.append('  ' + e)
            if ' first seen with ' in e:
                outside[e[e.rindex('(') + 1:-1]] += 1
    show = only if only is not None else detail
    if show is not None and show in windows:
        w = windows[show]
        rows, events, first, known = analyse(show, w, min_texels)
        out.append('')
        out.append('window %d in full%s:' % (show, '' if first is None else ' (the pass adding the signature: %d.%d)' % (show, first[0])))
        for index, t, whence, prior, after, delta in rows:
            out.append('  %d.%d t%d from %s sig %s -> %s (%+d)' % (show, index, t, whence, (prior or {}).get('sig', '?'), after['sig'], delta))
        running = {}
        for index, p in w['passes'].items():
            for c in p['copies']:
                if c['when'] in ('before', 'in') and c['stats'] is not None:
                    running[c['texture']] = c['stats']
            show_pass(out, show, index, p, w, pipelines, running)
            for c in p['copies']:
                if c['stats'] is not None:
                    running[c['texture']] = c['stats']
    out.append('')
    out.append('%d windows, %d with a pass adding the signature; %d lines not understood' % (len(windows), found, bad))
    if adding:
        out.append('pipelines drawn in the passes adding it (draws):')
        out += ['  %4d %s' % (n, name) for name, n in adding.most_common(12)]
    if outside:
        out.append('textures first seen with the signature or magenta, by kind: ' + ', '.join('%s %d' % kv for kv in outside.most_common()))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('journal')
    ap.add_argument('--window', type=int)
    ap.add_argument('--min-texels', type=int, default=16)
    args = ap.parse_args()
    with open(args.journal, errors='replace') as f:
        windows, pipelines, bad = parse(f)
    if not windows:
        print('no frame-trace lines')
        return 1
    print('\n'.join(report(windows, pipelines, bad, args.window, args.min_texels)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
