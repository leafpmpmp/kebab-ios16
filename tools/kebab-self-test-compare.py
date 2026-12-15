#!/usr/bin/env python3
"""Compare two sets of hj-0025 self-test outputs for the same pack (tools/kebab-self-test-pack.py), case by case.

Each side is either a selftest.bin (the plug-in's, from the phone through LOGGET, or the host's self_test_host) or
pipe_ab's pair TXT,BIN (pipe_ab.swift on the Mac: "case NAME OFFSET LENGTH" lines and the bytes they point into).

For every colour attachment: the largest difference in each channel (8-bit codes; RGBA16Float targets scaled to 255),
the mean signed difference (first side minus second), and the pixels off by more than 2 codes. "LANE" marks channels
that differ unevenly (one channel's mean more than 1 code from the others'); "RB>G" marks red and blue both raised over
green by more than 1 code (the purple's signature: red equal to blue, green lower). Only attachments with a pixel off
by more than 2 are printed, unless --all.

usage: kebab-self-test-compare.py PACK FIRST SECOND [--all]
"""
import argparse
import struct
import zlib
from pathlib import Path


def read_pack(path):
    pack = Path(path).read_bytes()
    nl = pack.index(b'\n')
    magic, version, text, data = pack[:nl].decode().split()
    assert magic == 'kebab-self-test-pack' and version == '1', 'not a self-test pack'
    text = pack[nl + 1:nl + 1 + int(text)].decode()
    spec, name = {}, None
    for line in text.splitlines():
        w = line.split()
        if w[0] == 'case':
            name = w[1]
            spec[name] = {'label': w[2] if len(w) > 2 else '', 'colors': [], 'side': None}
        elif w[0] == 'color':
            spec[name]['colors'].append((int(w[1]), int(w[2])))
        elif w[0] == 'target':
            spec[name]['side'] = (int(w[1]), int(w[2]))
    return pack, spec


def read_selftest(path):
    """A selftest.bin: its header lines, {case: bytes or None (failed)}, and its last line."""
    blob = Path(path).read_bytes()
    at, head, out, last = 0, [], {}, None
    while at < len(blob):
        nl = blob.index(b'\n', at)
        line = blob[at:nl].decode(errors='replace')
        at = nl + 1
        w = line.split(' ')
        if w[0] == 'case' and len(w) == 3 and w[2].isdigit():
            n = int(w[2])
            out[w[1]] = blob[at:at + n]
            if len(out[w[1]]) != n:
                last = f'cut inside case {w[1]}'
                out[w[1]] = None
            at += n
        elif w[0] == 'case':
            out[w[1]] = None
            print(f'  {Path(path).name}: {line}')
        elif w[0] in ('end', 'stopped:'):
            last = line
        else:
            head.append(line)
    return head, out, last


def read_side(arg):
    if ',' in arg:
        txt, binary = arg.split(',', 1)
        data = Path(binary).read_bytes()
        out = {}
        for line in Path(txt).read_text().splitlines():
            w = line.split()
            if len(w) == 4 and w[0] == 'case':
                out[w[1]] = data[int(w[2]):int(w[2]) + int(w[3])]
            elif len(w) > 2 and w[0] == 'case':
                out[w[1]] = None
        return [f'pipe_ab {Path(txt).name}'], out, None
    return read_selftest(arg)


def pixels(blob, fmt, n):
    if fmt == 115:                                   # RGBA16Float: r g b a halves
        v = struct.unpack(f'<{n * 4}e', blob)
        return [tuple(v[i * 4 + k] * 255 for k in range(4)) for i in range(n)]
    if fmt == 80 or fmt == 81:                       # BGRA8 -> rgba
        return [(blob[i * 4 + 2], blob[i * 4 + 1], blob[i * 4], blob[i * 4 + 3]) for i in range(n)]
    if fmt == 70 or fmt == 71:                       # RGBA8
        return [tuple(blob[i * 4:i * 4 + 4]) for i in range(n)]
    raise SystemExit(f'pixel format {fmt} is not read here')


def size_of(fmt, n):
    return n * (8 if fmt == 115 else 4)


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('pack')
    p.add_argument('first')
    p.add_argument('second')
    p.add_argument('--all', action='store_true')
    a = p.parse_args()
    pack, spec = read_pack(a.pack)
    crc = f'{zlib.crc32(pack):08x} {len(pack)}'
    sides = [read_side(a.first), read_side(a.second)]
    for arg, (head, out, last) in zip((a.first, a.second), sides):
        packs = [h for h in head if h.startswith('pack ')]
        print(f'{Path(arg.split(",")[0]).name}: {" | ".join(h for h in head if not h.startswith("kebab-self-test"))}; '
              f'{len(out)} cases, {sum(1 for v in out.values() if v is None)} failed; last: {last}')
        if packs and packs[0] != 'pack ' + crc:
            raise SystemExit(f'{arg} was drawn from another pack ({packs[0]}, this one {crc})')
    first, second = sides[0][1], sides[1][1]
    worst, compared, differing, flagged = 0.0, 0, [], []
    for name, c in spec.items():
        if first.get(name) is None or second.get(name) is None:
            print(f'{name}: not drawn on both sides')
            continue
        compared += 1
        w, h = c['side']
        at1 = at2 = 0
        case_off = 0
        for i, fmt in c['colors']:
            n = w * h
            size = size_of(fmt, n)
            p1 = pixels(first[name][at1:at1 + size], fmt, n)
            p2 = pixels(second[name][at2:at2 + size], fmt, n)
            at1 += size
            at2 += size
            d = [[p1[q][k] - p2[q][k] for q in range(n)] for k in range(4)]
            big = [max(abs(x) for x in ch) for ch in d]
            mean = [sum(ch) / n for ch in d]
            off = sum(1 for q in range(n) if max(abs(d[k][q]) for k in range(4)) > 2)
            lane = max(mean[:3]) - min(mean[:3]) > 1
            purple = mean[0] - mean[1] > 1 and mean[2] - mean[1] > 1
            worst = max(worst, max(big))
            case_off += off
            if purple:
                flagged.append(name)
            if off or a.all:
                print(f'{name} ({c["label"]}) c{i} fmt {fmt}: max |d| r {big[0]:.1f} g {big[1]:.1f} b {big[2]:.1f} '
                      f'a {big[3]:.1f}; mean r {mean[0]:+.2f} g {mean[1]:+.2f} b {mean[2]:+.2f} a {mean[3]:+.2f}; '
                      f'{off} of {n} off by >2{"  LANE" if lane else ""}{"  RB>G" if purple else ""}')
        if case_off:
            differing.append(name)
    print(f'compared {compared} of {len(spec)} cases: {compared - len(differing)} match (no pixel off by more than 2), '
          f'{len(differing)} differ; largest difference {worst:.1f} codes; RB>G in {len(flagged)}'
          + (f': {" ".join(flagged)}' if flagged else ''))


if __name__ == '__main__':
    main()
