#!/usr/bin/env python3
"""Make hj-0025's self-test pack: Quartz Core's render pipelines as a boot's pipeline journal recorded them (houji's
pipelines.log, pulled with tools/kebab-log-pull.py), each a case drawn once over fixed inputs, for the plug-in to draw on
the phone (NativeSelfTest.rs, built in through build-metal.py --gpu-self-test) and the host to draw through Apple's Metal.

Four sets, in this order, with one pseudo-random stream (seed 169 by default):
  blur      the blur functions' pipelines (downsample_*, single_pass_blur_3, narrow_blur_*), two cases each, their source a
            random BGRA8 texture;
  uber      every pipeline of Quartz Core's uber shader (fixed_frag_lph_cph), function constants as journalled (framebuffer
            fetch included); an attachment the pipeline reads (fc_dest_count, fc_memoryless_index0/1) starts as a gradient,
            the others are cleared; every texture a BGRA8 gradient;
  a8.uber   the same pipelines with every texture A8Unorm (the masks' format);
  seeded.uber  the same pipelines with every attachment starting as a gradient. Quartz Core makes every uber pipeline with
            framebuffer fetch on, and some read the destination through it without fc_dest_count (a masked draw blends in
            the shader): a cleared attachment shows whether a fetch sees the pass's clear, a seeded one whether the
            pipeline's arithmetic is right when it reads memory.

Every target is SIDE x SIDE (32). The pack: "kebab-self-test-pack 1 TEXT DATA\\n", TEXT bytes of directives (one a line,
NativeSelfTest.rs reads them), then DATA bytes; identical blobs are stored once. --split DIR also writes DIR/cases.txt and
DIR/data.bin, the two files the host's pipe_ab and pipe_ab.swift read.

usage: kebab-self-test-pack.py JOURNAL OUT.pack [--split DIR] [--seed N] [--side N]
"""
import argparse
import hashlib
import random
import struct
from pathlib import Path

BLUR_FRAGMENTS = ('downsample_4_frag_lph', 'downsample_8_frag_lph', 'single_pass_blur_3_lph') + tuple(
    f'narrow_blur_{n}_frag_lph' for n in (7, 11, 15, 19, 23, 27))
UBER = 'fixed_frag_lph_cph'


def parse(line):
    """An R line: label, colour attachments, vertex attributes, and (name, constants) for each stage."""
    head, _, rest = line.partition(' | v ')
    vpart, _, rest = rest.partition(' | f ')
    fpart, _, _ = rest.partition(' | ')
    fields = dict(f.split('=', 1) for f in head.split()[1:] if '=' in f)
    colors = {int(k[1:]): [int(x) for x in v.split(':')] for k, v in fields.items() if k[0] == 'c' and k[1:].isdigit()}
    attrs = {int(k[1:]): [int(x) for x in v.split(':')] for k, v in fields.items() if k[0] == 'a' and k[1:].isdigit()}

    def stage(part):
        words = part.split()
        return words[0], [w.split(':') for w in words[1:]]
    return fields.get('label', '?'), colors, attrs, stage(vpart), stage(fpart)


class Out:
    def __init__(self):
        self.lines, self.data, self.seen = [], bytearray(), {}

    def blob(self, b):
        if b in self.seen:                             # the same bytes are stored once
            return self.seen[b], len(b)
        at = len(self.data)
        self.seen[b] = at
        self.data += b
        while len(self.data) % 16:
            self.data += b'\0'
        return at, len(b)

    def put(self, *words):
        self.lines.append(' '.join(str(w) for w in words))


def h(x):
    return struct.pack('<e', x)


def f(x):
    return struct.pack('<f', x)


def quad():
    """Six vertices of 48 bytes: float4 position, float2 texcoord0, float2 texcoord1, half4 colour, 8 bytes pad."""
    vb = b''
    for x, y in [(-1, -1), (1, -1), (-1, 1), (-1, 1), (1, -1), (1, 1)]:
        u, v = (x + 1) / 2, (1 - y) / 2
        vb += b''.join(f(c) for c in (x, y, 0, 1, u, v, u, v)) + b''.join(h(c) for c in (1, 1, 1, 1)) + bytes(8)
    return vb


def stages(o, vstage, fstage, attrs):
    o.put('vertex', vstage[0])
    o.put('fragment', fstage[0])
    for stage, (_, consts) in (('vconst', vstage), ('fconst', fstage)):
        for n, t, v in consts:
            o.put(stage, n, t, v)
    for i, (fmt, off, buf, stride, step, rate) in sorted(attrs.items()):
        o.put('attr', i, fmt, off, buf)
        o.put('layout', buf, stride, step, rate)


def blur_case(o, side, name, label, colors, attrs, vstage, fstage, r):
    o.put('case', name, label)
    stages(o, vstage, fstage, attrs)
    for i, c in sorted(colors.items()):
        o.put('color', i, *c)
        # A destination for the blended ones: a different grey in each channel, so a swapped lane shows.
        o.put('clear', i, 0.25, 0.375, 0.53, 0.625)
    o.put('target', side, side)
    o.put('vbuf', 1, *o.blob(quad()))
    o.put('vbuf', 2, *o.blob(b''.join(f(v) for v in (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))))
    o.put('vbuf', 3, *o.blob(b''.join(f(v) for v in (1, 1, 0, 0))))
    # NarrowBlurUniforms / DownsampleBlurUniforms: float2 offset[8], half4 weight[2], half divide (+pad to 88).
    offsets = b''.join(f(r.uniform(-3, 3) / side) for _ in range(16))
    weights = b''.join(h(round(r.uniform(0.02, 0.25) * 1024) / 1024) for _ in range(8))
    divide = h(round(r.uniform(0.5, 1.0) * 1024) / 1024)
    o.put('fbuf', 1, *o.blob(offsets + weights + divide + bytes(6)))
    o.put('fbuf', 6, *o.blob(h(1.0)))
    # The source: every pixel and channel its own value, alpha too.
    o.put('ftex', 0, 80, side, side, *o.blob(bytes(r.randrange(256) for _ in range(side * side * 4))))
    o.put('sampler', 0, 1, 0, 0)          # linear min/mag, not mipmapped, clamp to edge
    o.put('draw', 6)


def gradient(side, k):
    """BGRA8 bytes: red along x, green along y, blue along the diagonal, alpha high; each slot k turned another way."""
    out = bytearray()
    for y in range(side):
        for x in range(side):
            u, v = ((x, y), (y, x), (side - 1 - x, y), (x, side - 1 - y))[k % 4]
            r = 32 + 191 * u // (side - 1)
            g = 48 + 160 * v // (side - 1)
            b = 24 + 200 * (u + v) // (2 * side - 2)
            a = 160 + 95 * (u + 2 * v) // (3 * side - 3)
            out += bytes((b, g, r, a))
    return bytes(out)


def reads_attachment(fk):
    return any(fk.get(n, ('', '00'))[1] != '00' for n in ('fc_dest_count', 'fc_memoryless_index0', 'fc_memoryless_index1'))


def texture(side, k, fmt):
    """The gradient in a texture format: A8Unorm (1) its alpha, BGRA8Unorm (80) as it is."""
    g = gradient(side, k)
    if fmt == 1:
        return bytes(g[i + 3] for i in range(0, len(g), 4))
    assert fmt == 80, fmt
    return g


def uber_case(o, side, name, label, colors, attrs, vstage, fstage, r, texture_format, seed_all=False):
    """One of Quartz Core's uber pipelines as the phone made it, every input given a value. An attachment it reads starts
    as a gradient (its own orientation) for the read to see, and every attachment with seed_all; the others are cleared."""
    fk = dict((n, (t, v)) for n, t, v in fstage[1])
    reads = reads_attachment(fk) or seed_all
    o.put('case', name, label)
    stages(o, vstage, fstage, attrs)
    for i, c in sorted(colors.items()):
        o.put('color', i, *c)
        o.put('clear', i, 0.25, 0.375, 0.53, 0.625)
        if reads:
            o.put('seed', i, o.blob(gradient(side, 2 + i))[0])
    o.put('target', side, side)
    vb = b''
    for x, y in [(-1, -1), (1, -1), (-1, 1), (-1, 1), (1, -1), (1, 1)]:
        u, v = (x + 1) / 2, (1 - y) / 2
        vb += b''.join(f(c) for c in (x, y, 0, 1, u, v, 1 - u, v)) + b''.join(h(c) for c in (0.875, 0.625, 0.375, 0.75)) + bytes(8)
    o.put('vbuf', 1, *o.blob(vb))
    o.put('vbuf', 2, *o.blob(b''.join(f(v) for v in (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))))
    o.put('vbuf', 3, *o.blob(b''.join(f(v) for v in (1, 1, 0, 0))))
    o.put('vbuf', 4, *o.blob(b''.join(f(v) for v in (1, 1, 0, 0))))
    q = lambda lo, hi: round(r.uniform(lo, hi) * 256) / 256
    uni = bytearray(176)
    for k in range(12):
        uni[k * 4:k * 4 + 4] = f(q(0.1, 0.9))          # image_arg
    for k in range(8):
        uni[48 + k * 2:50 + k * 2] = h(q(0.1, 0.9))    # blend_colors
    for k in range(4):
        uni[64 + k * 2:66 + k * 2] = h(1.0)            # edr_factors, hdr_scale
    uni[76:78], uni[78:80] = h(0.0), h(1.0)            # clamp_range
    for k in range(12):
        uni[80 + k * 4:84 + k * 4] = f(q(0.1, 0.9))    # filter_arg, coord_arg
    for k in range(24):
        uni[128 + k * 2:130 + k * 2] = h(q(-0.5, 1.0))  # matrices, curves, vibrant parameters
    o.put('fbuf', 0, *o.blob(bytes(52)))
    o.put('fbuf', 1, *o.blob(bytes(uni)))
    o.put('fbuf', 2, *o.blob(bytes(1024)))
    o.put('fbuf', 3, *o.blob(b''.join(h(q(-0.5, 1.0)) for _ in range(1024))))
    o.put('fbuf', 4, *o.blob(b''.join(h(q(-0.5, 1.0)) for _ in range(1024))))
    o.put('fbuf', 5, *o.blob(bytes(2048)))
    luts = b''
    for i in range(65536):
        bits = (i << 1) & 0xffff
        luts += struct.pack('<H', 0x3c00 if bits & 0x7c00 == 0x7c00 else bits)
    o.put('fbuf', 7, *o.blob(luts))
    o.put('fbuf', 8, *o.blob(b''.join(h(1 / 16) for _ in range(1024))))
    for k in range(12):
        o.put('ftex', k, texture_format, 16, 16, *o.blob(texture(16, k, texture_format)))
    o.put('sampler', 0, 1, 0, 0)
    o.put('sampler', 1, 1, 0, 0)
    o.put('draw', 6)


def build(journal_text, seed=169, side=32):
    r = random.Random(seed)
    o = Out()
    lines = [l for l in journal_text.splitlines() if l.startswith('R ') and ' | f ' in l]
    seen = set()
    for line in lines:
        label, colors, attrs, vstage, fstage = parse(line)
        if fstage[0] in BLUR_FRAGMENTS:
            key = (label, tuple(sorted((k, tuple(v)) for k, v in colors.items())))
            if key in seen:
                continue
            seen.add(key)
            for k in range(2):
                blur_case(o, side, f'{fstage[0]}.{len(seen)}.{k}', label.rsplit('.', 1)[-1], colors, attrs, vstage, fstage, r)
    for prefix, fmt, seed_all in (('uber', 80, False), ('a8.uber', 1, False), ('seeded.uber', 80, True)):
        n = 0
        for line in lines:
            label, colors, attrs, vstage, fstage = parse(line)
            if fstage[0] == UBER:
                uber_case(o, side, f'{prefix}.{n}', label.rsplit('.', 1)[-1], colors, attrs, vstage, fstage, r, fmt, seed_all)
                n += 1
    text = ('\n'.join(o.lines) + '\n').encode()
    return text, bytes(o.data)


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('journal', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--split', type=Path)
    p.add_argument('--seed', type=int, default=169)
    p.add_argument('--side', type=int, default=32)
    a = p.parse_args()
    text, data = build(a.journal.read_text(errors='replace'), a.seed, a.side)
    pack = f'kebab-self-test-pack 1 {len(text)} {len(data)}\n'.encode() + text + data
    a.out.write_bytes(pack)
    if a.split:
        a.split.mkdir(parents=True, exist_ok=True)
        (a.split / 'cases.txt').write_bytes(text)
        (a.split / 'data.bin').write_bytes(data)
    cases = sum(1 for l in text.split(b'\n') if l.startswith(b'case '))
    print(f'{cases} cases, directives {len(text)} B, data {len(data)} B, pack {len(pack)} B, '
          f'sha256 {hashlib.sha256(pack).hexdigest()}')


if __name__ == '__main__':
    main()
