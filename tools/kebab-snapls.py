#!/usr/bin/env python3
"""Read a console SNAPLS listing (kebab 0103; PaperBoardUI's roots and the system containers, "sys N", 0106;
PosterBoard's data store, "Library/Application Support/PRBPosterExtensionDataStore", 0107) from a log.

Prints the listing's reference date (an overlay generation's folder on Preboot, generation 24 by default: staged
in run 167a, the run that first booted hj-0023), then each root's files with their creation date, whether they
were made before or after the reference (and, with --boot, in this boot), size and modification date; then totals.
With --diff, the files that differ between the listing before it and this one.

usage: kebab-snapls.py LOG [--listing N] [--reference GEN | --at SECONDS] [--boot SECONDS] [--diff]
  --listing N     the Nth listing in the log (1 is the first; default: the last)
  --reference GEN the generation whose folder's creation time is the reference (default 24)
  --at SECONDS    the reference as seconds since 1970 instead (run 175: the phone's overlay folders carry times
                  from before its clock is set, 43 s after 1970, so a folder time before 2020 is not used)
  --boot SECONDS  this boot's start, seconds since 1970: a file made at or after it is marked "boot"
  --diff          also compare with the listing before it
"""
import argparse
import re
import sys
import time
from collections import Counter

ROOT = re.compile(r'^KEBAB SNAPLS root (system|app \d+|sys \d+) ([^:]+)$')        # 0107: a root's name may have a space
SUMMARY = re.compile(r'^KEBAB SNAPLS root (system|app \d+|sys \d+) ([^:]+): (.*)$')
FILE = re.compile(r'^KEBAB SNAPLS f (.*) size (\d+) made (-?\d+) modified (-?\d+)$')
OTHER = re.compile(r'^KEBAB SNAPLS ([do]) (.*) made (-?\d+) modified (-?\d+)( \(.*\))?$')
CLOCK_SET = 1577836800  # 2020-01-01: a folder time before this was written before the phone's clock was set
ANCHOR = re.compile(r'^KEBAB SNAPLS anchor \.hios-gpu-(\d+) folder made (-?\d+) modified (-?\d+)$')


def when(t):
    return '-' if t < 0 else time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))


def note(line):
    return line[len('KEBAB SNAPLS'):].lstrip(': ')


def listings(path):
    """each listing: (first line number, its lines); an unfinished one is kept, marked"""
    out, current = [], None
    with open(path, 'rb') as f:
        for number, raw in enumerate(f, 1):
            line = raw.decode('ascii', 'replace').replace('\r', '').rstrip('\n')
            i = line.find('KEBAB SNAPLS')
            if i < 0:
                continue
            line = line[i:]
            if line.startswith('KEBAB SNAPLS: now '):
                current = {'from': number, 'lines': [line], 'ended': False}
                out.append(current)
            elif current is not None and not current['ended']:
                current['lines'].append(line)
                if line.startswith('KEBAB SNAPLS: end'):
                    current['ended'] = True
                    current['to'] = number
    return out


def parse(listing):
    p = {'now': -1, 'anchors': {}, 'roots': [], 'files': [], 'notes': []}
    root = None
    for line in listing['lines']:
        m = ANCHOR.match(line)
        if line.startswith('KEBAB SNAPLS: now '):
            p['now'] = int(line.split()[-1])
        elif m:
            p['anchors'][int(m.group(1))] = (int(m.group(2)), int(m.group(3)))
        elif ROOT.match(line):
            root = ' '.join(ROOT.match(line).groups())
            p['roots'].append({'name': root, 'summary': None, 'files': []})
        elif SUMMARY.match(line) and re.match(r'\d+ entries', SUMMARY.match(line).group(3)):
            name = ' '.join(SUMMARY.match(line).groups()[:2])
            if p['roots'] and p['roots'][-1]['name'] == name and p['roots'][-1]['summary'] is None:
                p['roots'][-1]['summary'] = SUMMARY.match(line).group(3)
            else:
                p['notes'].append(note(line))
            root = None
        elif FILE.match(line) and root is not None:
            m = FILE.match(line)
            f = {'root': root, 'path': m.group(1), 'size': int(m.group(2)), 'made': int(m.group(3)),
                 'modified': int(m.group(4))}
            p['roots'][-1]['files'].append(f)
            p['files'].append(f)
        elif not OTHER.match(line):
            p['notes'].append(note(line))
    return p


def key(f):
    return (f['root'], f['path'], f['size'], f['made'], f['modified'])


def main():
    a = argparse.ArgumentParser(usage=__doc__)
    a.add_argument('log')
    a.add_argument('--listing', type=int)
    a.add_argument('--reference', type=int, default=24)
    a.add_argument('--at', type=int)
    a.add_argument('--boot', type=int)
    a.add_argument('--diff', action='store_true')
    args = a.parse_args()
    found = listings(args.log)
    if not found:
        sys.exit('no SNAPLS listing in %s' % args.log)
    n = args.listing if args.listing is not None else len(found)
    if not 1 <= n <= len(found):
        sys.exit('there are %d listings' % len(found))
    listing = found[n - 1]
    p = parse(listing)
    print('listing %d of %d (log lines %d-%s)%s; the phone\'s time %s' % (
        n, len(found), listing['from'], listing.get('to', '?'), '' if listing['ended'] else ', NOT FINISHED',
        when(p['now'])))
    print('anchors: ' + (', '.join('generation %d made %s' % (g, when(t[0])) for g, t in sorted(p['anchors'].items()))
                         or 'none'))
    if args.at is not None:
        reference = args.at
        print('reference: %s (given)' % when(reference))
    else:
        reference = p['anchors'].get(args.reference, (-1, -1))[0]
        if reference < 0:
            print('no reference: generation %d\'s folder is not listed' % args.reference)
        elif reference < CLOCK_SET:
            print('no reference: generation %d\'s folder time, %d, was written before the clock was set (use --at)'
                  % (args.reference, reference))
            reference = -1
        else:
            print('reference: generation %d made %s' % (args.reference, when(reference)))
    if args.boot is not None:
        print('this boot: from %s (given)' % when(args.boot))
    before = after = unknown = booted = 0
    for r in p['roots']:
        files = sorted(r['files'], key=lambda f: (f['made'], f['path']))
        print('%s: %s' % (r['name'], r['summary'] or 'NO SUMMARY'))
        for f in files:
            if f['made'] < 0 or reference < 0:
                side = '?'
                unknown += 1
            elif f['made'] < reference:
                side = 'before'
                before += 1
            else:
                side = 'after'
                after += 1
            if args.boot is not None and f['made'] >= args.boot:
                side = 'boot'
                booted += 1
            print('  %-6s %s  size %8d  modified %s  %s' % (side, when(f['made']), f['size'], when(f['modified']),
                                                           f['path']))
    for note in p['notes']:
        print('note: ' + note)
    print('totals: %d files in %d roots; %d made before the reference, %d after, %d unknown' % (
        len(p['files']), len(p['roots']), before, after, unknown) +
          ('' if args.boot is None else '; %d of them made in this boot' % booted))
    if args.diff:
        if n < 2:
            print('diff: no listing before this one')
        else:
            old = Counter(key(f) for f in parse(found[n - 2])['files'])
            new = Counter(key(f) for f in p['files'])
            gone, added = old - new, new - old
            print('diff with listing %d: %d files gone, %d new or changed' % (n - 1, sum(gone.values()),
                                                                             sum(added.values())))
            for sign, c in (('-', gone), ('+', added)):
                for k in sorted(c.elements(), key=lambda k: (k[0], k[3], k[1])):
                    print('  %s %s %s  size %d  made %s  modified %s' % (sign, k[0], k[1], k[2], when(k[3]),
                                                                        when(k[4])))


if __name__ == '__main__':
    main()
