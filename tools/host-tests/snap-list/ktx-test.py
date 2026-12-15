#!/usr/bin/env python3
"""kebab 0105 host test: kebab-ktx.py over made KTX files.

usage: ktx-test.py KEBAB_KTX WORKDIR   (WORKDIR must not exist)

Raw ASTC in KTX 1.1 and 2.0 (4x4, sRGB, 8x8), void-extent blocks of known colours (with and without the purple's
signature, one HDR), other blocks, key-value entries, a file that is no KTX and a cut one; Apple's chunked container
(run 177's launch images) without an LZFS chunk, with an unknown chunk, and cut. Where compression_tool is (the Mac),
the same blocks as an LZFSE stream at a KTX level 0, and in the container's LZFS chunks (one, and two in a row);
elsewhere those cases are skipped and said so.
"""
import json
import os
import shutil
import struct
import subprocess
import sys

TOOL, WORK = sys.argv[1], sys.argv[2]
KTX1 = b'\xabKTX 11\xbb\r\n\x1a\n'
KTX2 = b'\xabKTX 20\xbb\r\n\x1a\n'


def void(r, g, b, a=255, hdr=False):
    low = 0x1fc | (0 if not hdr else 0x200) | 0xc00 | 0xf000
    return struct.pack('<H', low) + b'\xff' * 6 + struct.pack('<4H', r * 257, g * 257, b * 257, a * 257)


def other(seed):
    return bytes([0x42, 0x01 + seed]) + bytes((seed * 7 + i) & 0xff for i in range(14))


def kv(entries):
    out = b''
    for key, value in entries:
        e = key.encode() + b'\0' + value
        out += struct.pack('<I', len(e)) + e + b'\0' * (-len(e) % 4)
    return out


def ktx1(internal, width, height, blocks, kvs=(), level_bytes=None):
    k = kv(kvs)
    head = KTX1 + struct.pack('<13I', 0x04030201, 0, 1, 0, internal, 0x1908, width, height, 0, 0, 1, 1, len(k))
    return head + k + struct.pack('<I', len(blocks) if level_bytes is None else level_bytes) + blocks


def ktx2(vk, width, height, blocks):
    level_at = 80 + 24
    head = KTX2 + struct.pack('<9I', vk, 1, width, height, 0, 0, 1, 1, 0) + struct.pack('<4I', 0, 0, 0, 0) + \
        struct.pack('<2Q', 0, 0)
    return head + struct.pack('<3Q', level_at, len(blocks), len(blocks)) + blocks


def aapl(width, height, chunks, internal=0x93B0):
    """Apple's container as run 177's files have it: HEAD (21 uint32s), FILL, the given chunks, END"""
    head = struct.pack('<21I', 1, 0, 0, 0, internal, 0x1908, width, height, 1, 0, 1, 1, 0, 1, 1,
                       0x55555555, 0x55555555, 0x55555555, 0x55555555, 1, 5)
    out = b'AAPL\r\n\x1a\n' + struct.pack('<I', len(head)) + b'HEAD' + head + struct.pack('<I', 136) + b'FILL' + bytes(136)
    for tag, body in chunks:
        out += struct.pack('<I', len(body)) + tag + body
    return out + struct.pack('<I', 0) + b'END '


def lzfs(stream):
    return (b'LZFS', struct.pack('<I', len(stream)) + stream)


PURPLE, PURPLE2, GREY, WHITE = (0xf9, 0xc6, 0xf9), (0xb3, 0x4d, 0xb3), (0x80, 0x80, 0x80), (0xff, 0xff, 0xff)
BLOCKS = void(*PURPLE) * 3 + void(*PURPLE2) + void(*GREY) + void(*WHITE) * 2 + other(1) + void(1, 2, 3, hdr=True)
# 9 blocks: a 12x12 image in 4x4 blocks
CASES = [
    ('raw.ktx', ktx1(0x93B0, 12, 12, BLOCKS, [('KTXorientation', b'S=r,T=d\0'), ('blob', bytes(range(200)))]),
     {'kind': 'KTX 1.1', 'stored': 'raw', 'blocks': 9, 'void_ldr': 7, 'void_hdr': 1, 'other': 1, 'sig': 4,
      'top': 'f9c6f9ff', 'keys': [('KTXorientation', 8, 'S=r,T=d'), ('blob', 200, None)], 'srgb': False}),
    ('srgb.ktx', ktx1(0x93D0, 12, 12, BLOCKS), {'kind': 'KTX 1.1', 'stored': 'raw', 'blocks': 9, 'sig': 4, 'srgb': True}),
    ('8x8.ktx', ktx1(0x93B7, 24, 17, BLOCKS), {'kind': 'KTX 1.1', 'stored': 'raw', 'blocks': 9, 'sig': 4,
                                               'dims': [8, 8]}),
    ('short.ktx', ktx1(0x93B0, 16, 12, BLOCKS), {'note': True, 'blocks': 9}),
    ('two.ktx', ktx2(157, 12, 12, BLOCKS), {'kind': 'KTX 2.0', 'stored': 'raw', 'blocks': 9, 'sig': 4}),
    ('two-srgb.ktx', ktx2(158, 12, 12, BLOCKS), {'kind': 'KTX 2.0', 'srgb': True, 'sig': 4}),
    ('notktx.ktx', b'PNG not a ktx file at all' * 4, {'error': 'not a KTX file'}),
    ('cut.ktx', ktx1(0x93B0, 12, 12, BLOCKS)[:100], {'error': 'level 0 says'}),
    ('rgba.ktx', ktx1(0x8058, 12, 12, BLOCKS), {'error': 'not an ASTC format'}),
    ('aapl-none.ktx', aapl(12, 12, []), {'error': 'no LZFS chunk'}),
    ('aapl-other.ktx', aapl(12, 12, [(b'RAW ', BLOCKS)]), {'error': "a chunk 'RAW ' at 244, not known"}),
    ('aapl-cut.ktx', aapl(12, 12, [lzfs(b'bvx2' + bytes(20) + b'bvx$')])[:250], {'error': 'run past'}),
    ('aapl-short.ktx', aapl(12, 12, [lzfs(b'bvx2' + bytes(20) + b'bvx$')])[:270], {'error': 'says'}),
    ('aapl-not-a-stream.ktx', aapl(12, 12, [lzfs(bytes(28))]), {'error': 'not [length][bvx... bvx$]'}),
]


def lzfse_case(d):
    tool = shutil.which('compression_tool')
    if tool is None:
        return None
    src, dst = os.path.join(d, 'blocks.bin'), os.path.join(d, 'blocks.lzfse')
    with open(src, 'wb') as f:
        f.write(BLOCKS * 50)            # 450 blocks: a 120x60 image
    subprocess.run([tool, '-encode', '-a', 'lzfse', '-i', src, '-o', dst], check=True)
    stream = open(dst, 'rb').read()
    if not stream.startswith(b'bvx') or not stream.endswith(b'bvx$'):
        raise SystemExit('compression_tool did not write a bvx stream')
    return [('lzfse.ktx', ktx1(0x93B0, 120, 60, stream, level_bytes=len(BLOCKS) * 50),
             {'kind': 'KTX 1.1', 'stored': 'LZFSE', 'blocks': 450, 'void_ldr': 350, 'void_hdr': 50, 'other': 50,
              'sig': 200}),
            ('lzfse-size.ktx', ktx1(0x93B0, 120, 60, stream), {'stored': 'LZFSE', 'blocks': 450, 'sig': 200}),
            ('aapl.ktx', aapl(120, 60, [lzfs(stream)]),
             {'kind': 'AAPL', 'stored': 'LZFSE', 'blocks': 450, 'void_ldr': 350, 'void_hdr': 50, 'other': 50, 'sig': 200,
              'top': 'f9c6f9ff'}),
            ('aapl-two.ktx', aapl(120, 120, [lzfs(stream), lzfs(stream)]),
             {'kind': 'AAPL', 'stored': 'LZFSE', 'blocks': 900, 'sig': 400})]


def main():
    os.makedirs(WORK)
    cases = list(CASES)
    more = lzfse_case(WORK)
    if more is None:
        print('LZFSE cases skipped: no compression_tool here')
    else:
        cases += more
    paths = []
    for name, data, _ in cases:
        p = os.path.join(WORK, name)
        with open(p, 'wb') as f:
            f.write(data)
        paths.append(p)
    out = os.path.join(WORK, 'out.json')
    r = subprocess.run([sys.executable, '-I', TOOL] + paths + ['--json', out], capture_output=True)
    text = r.stdout.decode()
    errors = []
    if r.returncode != 1:               # the bad files make it 1
        errors.append('exit %d' % r.returncode)
    results = {x['file']: x for x in json.load(open(out))}
    for name, _, want in cases:
        got = results[name]
        if 'error' in want:
            if want['error'] not in got.get('error', ''):
                errors.append('%s: %r' % (name, got.get('error')))
            continue
        if 'error' in got:
            errors.append('%s: %s' % (name, got['error']))
            continue
        h, lv, b = got['header'], got['level0'], got['blocks']
        checks = [('kind', h['kind']), ('stored', lv['stored']), ('blocks', b['blocks']), ('void_ldr', b['void_ldr']),
                  ('void_hdr', b['void_hdr']), ('other', b['other']), ('sig', b['void_with_signature']),
                  ('srgb', h['astc'][1]), ('dims', list(h['astc'][0])), ('note', 'note' in lv),
                  ('top', b['void_colours'][0][0] if b['void_colours'] else None),
                  ('keys', [(k['key'], k['value_bytes'], k['value']) for k in h['key_values']])]
        for key, value in checks:
            if key in want and want[key] != value:
                errors.append('%s: %s %r, not %r' % (name, key, value, want[key]))
        if 'note' not in want and 'note' in lv:
            errors.append('%s: %s' % (name, lv['note']))
    if '(0, 1, 2, 3' in text or 'blob' in text and '200 bytes =' in text:
        errors.append('a value not text printed')
    for e in errors:
        print('FAIL ' + e)
    if errors:
        print('ktx FAIL: %d' % len(errors))
        return 1
    print('ktx passed: %d files' % len(cases))
    return 0


if __name__ == '__main__':
    sys.exit(main())
