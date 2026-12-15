#!/usr/bin/env python3
"""What an ASTC KTX file holds (kebab 0105: SplashBoard's launch images, sent by SNAPGET).

SplashBoard's launch images turned out (run 177) not to be KTX but Apple's chunked container: 'AAPL\r\n\x1a\n', then
chunks of [uint32 length][4-character tag][length bytes]: HEAD (84 bytes: a KTX 1.1-like run of uint32s, the GL
internal format at 16, width and height at 24 and 28, then fields not known, printed as they are), FILL (padding),
LZFS ([uint32 stream length][an LZFSE stream from 'bvx2' to 'bvx$']), END. Those are read too: every LZFS chunk's
stream decoded in order. A chunk of another tag is named, and its blocks not guessed at.

For each file: the KTX header (KTX 1.1 or 2.0: format, size, levels), the key-value entries (each key with its
value's length; a value is shown only when it is short printable text), then level 0's data. ImageIO writes "KTX
with LZFSE compressed ASTC data": a stream from 'bvx2' (or another 'bvx' block) to 'bvx$', decoded here with the
Mac's own compression_tool. Then every ASTC block is read: void-extent (one colour; LDR or HDR) or not, the
void-extent colours (8-bit), how many carry the purple's signature (red and blue at least 10 over green, within
10 of each other, as hj-0028's check counts them), and the most common colours. The blocks' order (ImageIO can
store them in the GPU's tiled order) does not change any count.

usage: kebab-ktx.py FILE... [--json OUT]
"""
import argparse
import collections
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

KTX1 = b'\xabKTX 11\xbb\r\n\x1a\n'
KTX2 = b'\xabKTX 20\xbb\r\n\x1a\n'
AAPL = b'AAPL\r\n\x1a\n'
ASTC_GL = {}
for base, srgb in ((0x93B0, False), (0x93D0, True)):
    for i, dims in enumerate(((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6),
                              (10, 8), (10, 10), (12, 10), (12, 12))):
        ASTC_GL[base + i] = (dims, srgb)
ASTC_VK = {}
for i, dims in enumerate(((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6),
                          (10, 8), (10, 10), (12, 10), (12, 12))):
    ASTC_VK[157 + 2 * i] = (dims, False)
    ASTC_VK[158 + 2 * i] = (dims, True)


class Bad(Exception):
    pass


def shown(value):
    try:
        text = value.rstrip(b'\0').decode('ascii')
    except UnicodeDecodeError:
        return None
    return text if len(text) <= 80 and all(0x20 <= ord(c) < 0x7f for c in text) else None


def key_values(blob):
    out, at = [], 0
    while at + 4 <= len(blob):
        size = struct.unpack_from('<I', blob, at)[0]
        entry = blob[at + 4:at + 4 + size]
        if size == 0 or len(entry) != size:
            break
        key, _, value = entry.partition(b'\0')
        out.append({'key': key.decode('ascii', 'replace'), 'value_bytes': len(value), 'value': shown(value)})
        at += 4 + size + (-size % 4)
    return out


def header(data):
    if data.startswith(KTX1):
        if len(data) < 64:
            raise Bad('a KTX 1.1 header of %d bytes' % len(data))
        (endian, gl_type, type_size, gl_format, internal, base_internal, width, height, depth, layers, faces, levels,
         kv_bytes) = struct.unpack_from('<13I', data, 12)
        if endian != 0x04030201:
            raise Bad('big-endian KTX')
        kv = key_values(data[64:64 + kv_bytes])
        at = 64 + kv_bytes
        if at + 4 > len(data):
            raise Bad('no level 0 after the key-value data')
        size = struct.unpack_from('<I', data, at)[0]
        return {'kind': 'KTX 1.1', 'gl_internal_format': '0x%04x' % internal, 'gl_type': gl_type, 'gl_format': gl_format,
                'base_internal_format': '0x%04x' % base_internal, 'width': width, 'height': height, 'depth': depth,
                'array_elements': layers, 'faces': faces, 'levels': levels, 'key_values': kv,
                'astc': ASTC_GL.get(internal), 'level0_offset': at + 4, 'level0_bytes': size}
    if data.startswith(KTX2):
        if len(data) < 80 + 24:
            raise Bad('a KTX 2.0 header of %d bytes' % len(data))
        vk, type_size, width, height, depth, layers, faces, levels, scheme = struct.unpack_from('<9I', data, 12)
        dfd_off, dfd_len, kvd_off, kvd_len = struct.unpack_from('<4I', data, 48)
        offset, length, plain = struct.unpack_from('<3Q', data, 80)
        return {'kind': 'KTX 2.0', 'vk_format': vk, 'width': width, 'height': height, 'depth': depth,
                'array_elements': layers, 'faces': faces, 'levels': levels, 'supercompression': scheme,
                'key_values': key_values(data[kvd_off:kvd_off + kvd_len]), 'astc': ASTC_VK.get(vk),
                'level0_offset': offset, 'level0_bytes': length, 'level0_uncompressed_bytes': plain}
    if data.startswith(AAPL):
        return aapl(data)
    raise Bad('not a KTX file (its first bytes are not a KTX identifier)')


def aapl(data):
    """Apple's chunked container (see the top): HEAD's fields and the LZFS streams' places"""
    at, chunks, head, streams = len(AAPL), [], None, []
    while True:
        if at + 8 > len(data):
            raise Bad('the chunks run past the file\'s end at %d (no END chunk)' % at)
        n, tag = struct.unpack_from('<I4s', data, at)
        name = tag.decode('ascii', 'replace')
        if at + 8 + n > len(data):
            raise Bad('chunk %r at %d says %d bytes; the file has %d' % (name, at, n, len(data)))
        body = data[at + 8:at + 8 + n]
        chunks.append({'tag': name, 'offset': at, 'bytes': n})
        if tag == b'HEAD':
            if n < 32:
                raise Bad('a HEAD chunk of %d bytes' % n)
            head = struct.unpack_from('<%dI' % (n // 4), body)
        elif tag == b'LZFS':
            if n < 8 or struct.unpack_from('<I', body)[0] != n - 4 or body[4:7] != b'bvx' or body[-4:] != b'bvx$':
                raise Bad('an LZFS chunk at %d that is not [length][bvx... bvx$]' % at)
            streams.append((at + 12, n - 4))
        elif tag == b'END ':
            if at + 8 + n != len(data):
                chunks[-1]['bytes_after'] = len(data) - (at + 8 + n)
            break
        elif tag != b'FILL':
            raise Bad('a chunk %r at %d, not known' % (name, at))
        at += 8 + n
    if head is None:
        raise Bad('no HEAD chunk')
    if not streams:
        raise Bad('no LZFS chunk')
    return {'kind': 'AAPL', 'gl_internal_format': '0x%04x' % head[4], 'base_internal_format': '0x%04x' % head[5],
            'width': head[6], 'height': head[7], 'depth': head[8], 'faces': head[10], 'levels': head[11],
            'head': list(head), 'chunks': chunks, 'key_values': [], 'astc': ASTC_GL.get(head[4]), 'lzfs': streams}


def lzfse(stream):
    tool = shutil.which('compression_tool')
    if tool is None:
        raise Bad('LZFSE data, and no compression_tool here (run this on the Mac)')
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, 'in.lzfse'), os.path.join(d, 'out.bin')
        with open(src, 'wb') as f:
            f.write(stream)
        r = subprocess.run([tool, '-decode', '-a', 'lzfse', '-i', src, '-o', dst], capture_output=True)
        if r.returncode != 0 or not os.path.exists(dst):
            raise Bad('compression_tool could not decode the LZFSE stream (exit %d)' % r.returncode)
        with open(dst, 'rb') as f:
            return f.read()


def level0(data, h, expected):
    """level 0's ASTC blocks, and how they were stored: LZFSE if a 'bvx' block starts level 0 (or follows the
    header when level 0's size does not fit), else exactly level 0's bytes"""
    if h['kind'] == 'AAPL':
        blocks = b''.join(lzfse(data[o:o + n]) for o, n in h['lzfs'])
        return blocks, {'stored': 'LZFSE', 'streams': len(h['lzfs']), 'stream_bytes': sum(n for _, n in h['lzfs']),
                        'unpacked_bytes': len(blocks), 'stream_first': 'bvx2'}
    at, n = h['level0_offset'], h['level0_bytes']
    start = at if data[at:at + 3] == b'bvx' else -1
    if start < 0 and not (n == expected and at + n <= len(data)):
        start = data.find(b'bvx', at - 4 if h['kind'] == 'KTX 1.1' else at)
    if start >= 0:
        end = data.rfind(b'bvx$')
        if end < start:
            raise Bad("an LZFSE stream from %d with no 'bvx$' end" % start)
        blocks = lzfse(data[start:end + 4])
        return blocks, {'stored': 'LZFSE', 'stream_offset': start, 'stream_bytes': end + 4 - start,
                        'bytes_after_stream': len(data) - (end + 4), 'unpacked_bytes': len(blocks),
                        'level0_bytes_field': n, 'stream_first': data[start:start + 4].decode('ascii', 'replace')}
    if at + n > len(data):
        raise Bad('level 0 says %d bytes from %d; the file has %d' % (n, at, len(data)))
    return data[at:at + n], {'stored': 'raw', 'bytes': n}


def unorm8(v):
    return (v * 255 + 32767) // 65535


def blocks_of(blocks):
    counts = collections.Counter()
    colours = collections.Counter()
    signature = 0
    total = [0, 0, 0]
    for i in range(0, len(blocks) - 15, 16):
        b = blocks[i:i + 16]
        mode = (b[0] | b[1] << 8) & 0x1ff
        if mode != 0x1fc:
            counts['other'] += 1
            continue
        if b[1] & 0x02:
            counts['void_hdr'] += 1
            continue
        counts['void_ldr'] += 1
        r, g, bl, a = (unorm8(x) for x in struct.unpack_from('<4H', b, 8))
        colours['%02x%02x%02x%02x' % (r, g, bl, a)] += 1
        total[0] += r
        total[1] += g
        total[2] += bl
        if r - g >= 10 and bl - g >= 10 and abs(r - bl) <= 10:
            signature += 1
    n = counts['void_ldr']
    return {'blocks': len(blocks) // 16, 'void_ldr': n, 'void_hdr': counts['void_hdr'], 'other': counts['other'],
            'void_mean': '%02x%02x%02x' % tuple(round(t / n) for t in total) if n else None,
            'void_with_signature': signature, 'void_colours': colours.most_common(4),
            'trailing_bytes': len(blocks) % 16}


def one(path):
    data = open(path, 'rb').read()
    out = {'file': os.path.basename(path), 'bytes': len(data)}
    try:
        h = header(data)
        out['header'] = {k: v for k, v in h.items() if k not in ('level0_offset',)}
        if h['astc'] is None:
            raise Bad('not an ASTC format')
        (bw, bh), _ = h['astc']
        expected = -(-h['width'] // bw) * -(-h['height'] // bh) * 16
        blocks, how = level0(data, h, expected)
        out['level0'] = how
        out['level0']['expected_bytes'] = expected
        if len(blocks) != expected:
            out['level0']['note'] = 'not the %dx%d blocks of a %dx%d image' % (bw, bh, h['width'], h['height'])
        out['blocks'] = blocks_of(blocks)
    except Bad as e:
        out['error'] = str(e)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='+')
    parser.add_argument('--json')
    args = parser.parse_args()
    results = [one(p) for p in args.files]
    for r in results:
        if 'error' in r:
            print('%s: %d bytes: %s' % (r['file'], r['bytes'], r['error']))
            continue
        h, lv, b = r['header'], r['level0'], r['blocks']
        fmt = h.get('gl_internal_format', h.get('vk_format'))
        (bw, bh), srgb = h['astc']
        print('%s: %d bytes, %s, %dx%d, ASTC %dx%d%s (%s), %d levels; level 0 %s%s' % (
            r['file'], r['bytes'], h['kind'], h['width'], h['height'], bw, bh, ' sRGB' if srgb else '', fmt, h['levels'],
            lv['stored'], ' (%s, %d bytes to %d)' % (lv['stream_first'], lv['stream_bytes'], lv['unpacked_bytes'])
            if lv['stored'] == 'LZFSE' else ''))
        if h['kind'] == 'AAPL':
            print('  chunks %s; HEAD %s' % (' '.join('%s:%d' % (c['tag'], c['bytes']) for c in h['chunks']),
                                            ' '.join(str(x) for x in h['head'])))
        for kv in h['key_values']:
            print('  key %r: %d bytes%s' % (kv['key'], kv['value_bytes'], ' = %r' % kv['value'] if kv['value'] else ''))
        if 'note' in lv:
            print('  ' + lv['note'])
        print('  blocks %d: void-extent LDR %d, HDR %d; other %d; LDR void mean %s, %d with the signature; colours %s' % (
            b['blocks'], b['void_ldr'], b['void_hdr'], b['other'], b['void_mean'], b['void_with_signature'],
            ', '.join('%s x%d' % c for c in b['void_colours'])))
    if args.json:
        with open(args.json, 'w') as f:
            json.dump(results, f, indent=1)
    return 1 if any('error' in r for r in results) else 0


if __name__ == '__main__':
    sys.exit(main())
