#!/usr/bin/env python3
"""Put the files sent by the console's SNAPGET (kebab 0105) back together.

The kernel prints, for each request:
  KEBAB SNAPGET <bundle>: one of N containers has its launch group
  KEBAB SNAPGET file K: <root> <masked path> size S made T modified M
  KEBAB LOG <offset> <base64>                       (96 bytes a line, offsets from 0 in each file)
  KEBAB SNAPGET file K: end: S bytes, L lines, crc32 C; overwritten: ...
  (or, instead of the data and end, a line saying why the file was not read)
  KEBAB SNAPGET <bundle>: F files sent, R not sent, O other entries
  KEBAB SNAPGET: end

Each file whose bytes are all there (every offset once, the size and line count as said, the crc32 matching) is
written to OUT/<K>.ktx, and OUT/files.json lists every file with its root, masked path, size, times and what
became of it. Nothing of the files' contents is printed. A file that came incomplete is asked for again by
running SNAPGET again; --which picks the request (1 is the first in the log; default: the last).

usage: kebab-snapget.py LOG --out DIR [--which N]
"""
import argparse
import base64
import json
import re
import sys
import zlib
from pathlib import Path

LINE_BYTES = 96
BEGIN = re.compile(r'^KEBAB SNAPGET (\S+): ')
START = re.compile(r'^KEBAB SNAPGET file (\d+): (\S+) (.*) size (\d+) made (-?\d+) modified (-?\d+)$')
END = re.compile(r'^KEBAB SNAPGET file (\d+): end: (\d+) bytes, (\d+) lines, crc32 ([0-9a-f]{8}); overwritten: '
                 r"the network's name (\d+) times, its passphrase (\d+) times, the phone's addresses (\d+) times$")
OTHER = re.compile(r'^KEBAB SNAPGET file (\d+): (.*)$')
DATA = re.compile(r'^KEBAB LOG (\d+) ([A-Za-z0-9+/=]+)\s*$')
DONE = 'KEBAB SNAPGET: end'


def requests(lines):
    """the log's SNAPGET requests: each the lines from its first SNAPGET line to its end line"""
    out, current = [], None
    for line in lines:
        if current is None and (BEGIN.match(line) or line.startswith('KEBAB SNAPGET: ')) and line != DONE:
            current = []
        if current is not None:
            current.append(line)
            if line == DONE:
                out.append(current)
                current = None
    if current is not None:
        out.append(current)
    return out


def files_of(request):
    files, open_file = {}, None
    for line in request:
        m = START.match(line)
        if m:
            k = int(m.group(1))
            files[k] = {'file': k, 'root': m.group(2), 'path': m.group(3),
                        'size': int(m.group(4)), 'made': int(m.group(5)), 'modified': int(m.group(6)),
                        'pieces': {}, 'lines_seen': 0, 'status': 'no end line'}
            open_file = files[k]
            continue
        m = END.match(line)
        if m:
            k = int(m.group(1))
            f = files.setdefault(k, {'file': k, 'pieces': {}, 'lines_seen': 0, 'status': 'no start line'})
            f['end'] = {'bytes': int(m.group(2)), 'lines': int(m.group(3)), 'crc32': m.group(4),
                        'overwritten': [int(m.group(i)) for i in (5, 6, 7)]}
            open_file = None
            continue
        m = OTHER.match(line)
        if m:
            k = int(m.group(1))
            f = files.setdefault(k, {'file': k, 'pieces': {}, 'lines_seen': 0})
            f['status'] = 'not sent: ' + m.group(2)
            open_file = None
            continue
        m = DATA.match(line)
        if m and open_file is not None:
            try:
                piece = base64.b64decode(m.group(2), validate=True)
            except ValueError:
                open_file['bad_lines'] = open_file.get('bad_lines', 0) + 1
                continue
            open_file['lines_seen'] += 1
            offset = int(m.group(1))
            if offset in open_file['pieces'] and open_file['pieces'][offset] != piece:
                open_file['bad_lines'] = open_file.get('bad_lines', 0) + 1
            open_file['pieces'][offset] = piece
    return files


def put_together(f):
    """the file's bytes, or None, with f['status'] saying why"""
    if 'end' not in f:
        return None
    end, data, at = f['end'], bytearray(), 0
    for offset in sorted(f['pieces']):
        if offset != at:
            f['status'] = 'incomplete: bytes %d..%d missing' % (at, offset)
            return None
        piece = f['pieces'][offset]
        if len(piece) != LINE_BYTES and offset + len(piece) != end['bytes']:
            f['status'] = 'incomplete: a short line at %d' % offset
            return None
        data += piece
        at += len(piece)
    if f.get('bad_lines'):
        f['status'] = '%d lines not readable' % f['bad_lines']
        return None
    if len(data) != end['bytes'] or len(data) != f.get('size', -1):
        f['status'] = 'incomplete: %d bytes of %d (start line: %s)' % (len(data), end['bytes'], f.get('size'))
        return None
    if f['lines_seen'] != end['lines']:
        f['status'] = '%d lines, not %d' % (f['lines_seen'], end['lines'])
        return None
    if '%08x' % zlib.crc32(bytes(data)) != end['crc32']:
        f['status'] = 'crc32 does not match'
        return None
    f['status'] = 'complete'
    return bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('log', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--which', type=int, default=0)
    args = parser.parse_args()
    lines = args.log.read_text(errors='replace').splitlines()
    found = requests(lines)
    if not found:
        sys.exit('no SNAPGET request in the log')
    if args.which < 0 or args.which > len(found):
        sys.exit('--which: the log has %d requests' % len(found))
    request = found[args.which - 1] if args.which else found[-1]
    for line in request:
        if line.startswith('KEBAB SNAPGET') and not START.match(line) and not END.match(line):
            print(line[len('KEBAB '):])
    files = files_of(request)
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for k in sorted(files):
        f = files[k]
        data = put_together(f)
        if data is not None:
            (args.out / ('%d.ktx' % k)).write_bytes(data)
        print('file %d: %s %s: %s bytes, made %s, %s%s' % (
            k, f.get('root'), f.get('path'), f.get('size'), f.get('made'), f['status'],
            ' -> %s' % (args.out / ('%d.ktx' % k)) if data is not None else ''))
        manifest.append({x: f[x] for x in ('file', 'root', 'path', 'size', 'made', 'modified', 'status', 'end') if x in f})
    (args.out / 'files.json').write_text(json.dumps(manifest, indent=1) + '\n')
    bad = [f for f in files.values() if f['status'] != 'complete' and not f['status'].startswith('not sent')]
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
