#!/usr/bin/env python3
"""Put a file sent by the console's LOGGET (kebab 0042) back together.

The kernel prints, for each request:
  KEBAB LOG: <path>: file N bytes, ...; sending from O ...
  KEBAB LOG <offset> <base64>                       (96 bytes a line; offsets count what is sent)
  KEBAB LOG: end <path>: stream S bytes, sent A..B, L lines, crc32 C; ...

Every request for the same path in the log is used: a range lost in one (the console drops lines
only when it gives up waiting) can be asked for again with "LOGGET <offset> <length> <path>", and
the pieces are merged. The file is written only when the whole stream is there; otherwise the
missing ranges are printed with the request to send for each.

The file goes to OUT/<its path under /private/var/db/diagnostics/ or /private/var/db/uuidtext/>, the
layout of a .logarchive. The plug-in's CPU sampler file (kebab 0099: a path under /private/var/ ending in
/m2v/cpu-profile.log or /m2v-houji-backboardd/cpu-profile.log) goes to OUT/cpu-profile.log, and its pipeline
journal (kebab 0101: the same folders, pipelines.log) to OUT/pipelines.log, and hj-0025's self-test output (kebab 0102:
the same folders, selftest.bin) to OUT/selftest.bin. Nothing of their contents is printed.

--from OFFSET writes only the file from that offset on (the journal is appended on every boot and never cut, so
a run pulls only its own boot's part); OUT/<name> then starts at that offset, and the missing ranges counted
are those after it. A size alone is asked for with "LOGGET 0 1 PATH" (a length of 0 means to the end).

usage: kebab-log-pull.py LOG --path PATH --out DIR [--from OFFSET]
"""
import argparse
import base64
import re
import sys
import zlib
from pathlib import Path

ROOTS = ('/private/var/db/diagnostics/', '/private/var/db/uuidtext/')
PROFILE_UNDER = '/private/var/'                         # kebab 0099
PROFILE_ENDS = ('/m2v/cpu-profile.log', '/m2v-houji-backboardd/cpu-profile.log',
                '/m2v/pipelines.log', '/m2v-houji-backboardd/pipelines.log',     # kebab 0101
                '/m2v/selftest.bin', '/m2v-houji-backboardd/selftest.bin')       # kebab 0102
START = re.compile(r'KEBAB LOG: (/\S+): file (\d+) bytes, ')
END = re.compile(r'KEBAB LOG: end (/\S+): stream (\d+) bytes, sent (\d+)\.\.(\d+), (\d+) lines, crc32 ([0-9a-f]{8});(.*)$')
DATA = re.compile(r'KEBAB LOG (\d+) ([A-Za-z0-9+/=]+)\s*$')
REFUSED = re.compile(r'KEBAB LOG: (refused: .*|/\S+: not (there|read).*)$')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('log', type=Path)
    parser.add_argument('--path', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--from', dest='start', type=int, default=0)
    args = parser.parse_args()
    relative = next((args.path[len(r):] for r in ROOTS if args.path.startswith(r)), None)
    if relative is None and args.path.startswith(PROFILE_UNDER) and args.path.endswith(PROFILE_ENDS):
        relative = args.path.rsplit('/', 1)[1]
    if not relative or '..' in args.path.split('/'):
        sys.exit(f'{args.path}: not under {" or ".join(ROOTS)}, nor the plug-in\'s cpu-profile.log, pipelines.log or selftest.bin')
    if args.start < 0:
        sys.exit('--from: a negative offset')

    pieces = {}             # stream offset -> bytes, from every request
    refusal = None          # the kernel's last refusal, shown if no request finished
    total = None
    section = None          # the pieces of the request now being read
    for raw in args.log.read_bytes().split(b'\n'):
        line = raw.decode('latin-1').rstrip('\r')
        m = REFUSED.search(line)
        if m and section is None:
            refusal = m.group(1)
        m = START.search(line)
        if m:
            section = {} if m.group(1) == args.path else None
            continue
        if section is None:
            continue
        m = END.search(line)
        if m:
            if m.group(1) != args.path:
                section = None
                continue
            stream, first, last, lines, crc, rest = int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), \
                m.group(6), m.group(7)
            total = stream
            # The kernel (kebab 0042) labels a request's last, partial line with where its count of the file stopped,
            # the file's end when the request stops before it (run 169: "LOGGET 0 1" sent byte 0 labelled 28548653).
            # That line is the last thing sent, so it ends at `last`.
            if section:
                tail = max(section)
                moved = last - len(section[tail])
                if tail + len(section[tail]) > last and moved >= first and moved not in section:
                    section[moved] = section.pop(tail)
            parts = []
            at = first
            complete = True
            for offset in sorted(section):
                if offset != at:
                    complete = False
                    break
                parts.append(section[offset])
                at += len(section[offset])
            complete = complete and at == last
            got = b''.join(parts)
            if complete:
                ours = format(zlib.crc32(got) & 0xffffffff, '08x')
                state = 'crc32 matches' if ours == crc else f'crc32 {ours}, the kernel says {crc}: NOT USED'
                if ours != crc:
                    section = None
                    print(f'request {first}..{last}: {len(got)} bytes, {state}{rest}')
                    continue
            else:
                state = f'{len(section)} of {lines} lines arrived'
            print(f'request {first}..{last} of {stream}: {state}{rest}')
            pieces.update(section)
            section = None
            continue
        m = DATA.search(line)
        if m:
            try:
                section[int(m.group(1))] = base64.b64decode(m.group(2), validate=True)
            except ValueError:
                pass

    if total is None:
        sys.exit(f'{args.path}: no finished request in the log' + (f' (the kernel last said: {refusal})' if refusal else ''))
    if args.start > total:
        sys.exit(f'{args.path}: --from {args.start} is past the end ({total} bytes)')
    missing = []
    at = args.start
    for offset in sorted(pieces):
        if offset + len(pieces[offset]) <= args.start:
            continue
        if offset > at:
            missing.append((at, offset))
        at = max(at, offset + len(pieces[offset]))
    if at < total:
        missing.append((at, total))
    if missing:
        print(f'{args.path}: {len(missing)} ranges missing; ask again with:')
        for low, high in missing:
            print(f'  LOGGET {low} {high - low} {args.path}')
        sys.exit(1)
    data = bytearray(total - args.start)
    for offset, piece in pieces.items():
        if offset + len(piece) <= args.start:
            continue
        cut = max(0, args.start - offset)
        data[offset + cut - args.start:offset + len(piece) - args.start] = piece[cut:]
    target = args.out / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes(data))
    print(f'{args.path}: {total - args.start} bytes ({args.start}..{total}) -> {target}')


if __name__ == '__main__':
    main()
