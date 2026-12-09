#!/usr/bin/env python3
"""Read files out of Android's "super" partition over the console's SUPERGET (kebab 0049).

The phone's GPU firmware (a650_sqe.fw, a650_gmu.bin, the signed ZAP image) is in Android's vendor
image, a logical partition inside super. This asks the running kernel for the bytes it needs, one
SUPERGET at a time, through kebab-console.py's --send-dir, and reads the answer from its --log:

  lp                      list super's logical partitions (Android's LP metadata)
  ls PARTITION PATH       list a folder of an ext4 or EROFS image (e.g. ls vendor_a /firmware)
  get PARTITION PATH OUT  copy one file to OUT

Every 4 KiB block read is checked by the kernel's CRC32 and kept in --cache, so nothing is asked
for twice. Nothing is ever written to the phone. Only names, sizes and hashes are printed.

usage: kebab-super-read.py --log LOG --send-dir DIR [--cache DIR] lp|ls|get ...
"""
import argparse
import base64
import hashlib
import re
import struct
import sys
import time
import zlib
from pathlib import Path

BLOCK = 4096
DATA = re.compile(rb'KEBAB SUPER (\d+) ([A-Za-z0-9+/=]+)\r?$')
HEAD = re.compile(rb'KEBAB SUPER: partition (\d+) bytes; sending (\d+)\.\.(\d+)')
END = re.compile(rb'KEBAB SUPER: end: sent (\d+)\.\.(\d+), (\d+) lines, crc32 ([0-9a-f]{8})(.*)$')
REFUSED = re.compile(rb'KEBAB SUPER: refused: (.*)$')


class Super:
    """super's bytes, by 4 KiB block, from the phone or the cache."""

    def __init__(self, log, send_dir, cache, batch):
        self.log, self.send_dir, self.cache, self.batch = log, send_dir, cache, batch
        self.cache.mkdir(parents=True, exist_ok=True)
        self.size = None
        self.asked = 0
        size_file = self.cache / 'size'
        if size_file.exists():
            self.size = int(size_file.read_text())

    def _ask(self, offset, length):
        """One SUPERGET; returns {offset: bytes} for the whole range, or raises."""
        start = self.log.stat().st_size
        name = self.send_dir / f'super-{time.time_ns()}'
        name.with_suffix('.tmp').write_bytes(f'SUPERGET {offset} {length}\n'.encode())
        name.with_suffix('.tmp').rename(name.with_suffix('.cmd'))
        self.asked += 1
        deadline = time.time() + 60 + length / 2000
        pieces, end = {}, None
        position, rest = start, b''
        while time.time() < deadline:
            with self.log.open('rb') as f:
                f.seek(position)
                new = f.read()
            position += len(new)
            lines = (rest + new).split(b'\n')
            rest = lines.pop()
            for line in lines:
                line = line.rstrip(b'\r')
                m = DATA.search(line)
                if m:
                    try:
                        pieces[int(m.group(1))] = base64.b64decode(m.group(2), validate=True)
                    except ValueError:
                        pass
                    continue
                m = HEAD.search(line)
                if m:
                    self.size = int(m.group(1))
                    (self.cache / 'size').write_text(str(self.size))
                    continue
                m = REFUSED.search(line)
                if m:
                    raise SystemExit(f'SUPERGET {offset} {length}: refused: {m.group(1).decode(errors="replace")}')
                m = END.search(line)
                if m:
                    end = m
            if end:
                break
            time.sleep(0.3)
        if not end:
            raise TimeoutError(f'SUPERGET {offset} {length}: no end line')
        first, last, crc = int(end.group(1)), int(end.group(2)), int(end.group(4), 16)
        data = bytearray()
        at = first
        while at < last:
            piece = pieces.get(at)
            if piece is None:
                raise IOError(f'SUPERGET {offset} {length}: line at {at} missing')
            data += piece
            at += len(piece)
        if at != last or zlib.crc32(data) != crc:
            raise IOError(f'SUPERGET {offset} {length}: crc or length mismatch')
        if 'stopped' in end.group(5).decode(errors='replace'):
            raise IOError(f'SUPERGET {offset} {length}: {end.group(5).decode(errors="replace").strip()}')
        return first, bytes(data)

    def block(self, n):
        path = self.cache / f'{n:08x}'
        if path.exists():
            return path.read_bytes()
        # read ahead up to `batch` blocks that are not cached yet
        count = 1
        while count < self.batch and not (self.cache / f'{n + count:08x}').exists():
            count += 1
        if self.size is not None:
            count = max(1, min(count, self.size // BLOCK - n))
        for attempt in range(3):
            try:
                first, data = self._ask(n * BLOCK, count * BLOCK)
                break
            except (IOError, TimeoutError) as e:
                print(f'  retry: {e}', file=sys.stderr)
        else:
            raise SystemExit('three tries failed')
        for i in range(len(data) // BLOCK):
            (self.cache / f'{(first // BLOCK) + i:08x}').write_bytes(data[i * BLOCK:(i + 1) * BLOCK])
        return path.read_bytes()

    def read(self, offset, length):
        out = bytearray()
        while length > 0:
            n, skip = divmod(offset, BLOCK)
            take = min(length, BLOCK - skip)
            out += self.block(n)[skip:skip + take]
            offset += take
            length -= take
        return bytes(out)


class Region:
    """A logical partition: its linear extents inside super."""

    def __init__(self, sup, extents):
        self.sup, self.extents = sup, extents      # [(logical byte, super byte, bytes)]

    def read(self, offset, length):
        out = bytearray()
        while length > 0:
            for logical, physical, size in self.extents:
                if logical <= offset < logical + size:
                    take = min(length, logical + size - offset)
                    out += self.sup.read(physical + offset - logical, take)
                    offset += take
                    length -= take
                    break
            else:
                raise SystemExit(f'offset {offset} is outside the partition')
        return bytes(out)


def lp_partitions(sup):
    geometry = sup.read(4096, 4096)
    magic, struct_size = struct.unpack_from('<II', geometry)
    if magic != 0x616c4467:
        raise SystemExit('super has no LP geometry')
    checksum = geometry[8:40]
    check = bytearray(geometry[:struct_size])
    check[8:40] = bytes(32)
    if hashlib.sha256(check).digest() != checksum:
        raise SystemExit('LP geometry checksum wrong')
    metadata_max, slots, logical_block = struct.unpack_from('<III', geometry, 40)
    header = sup.read(4096 + 2 * 4096, 256)
    magic, major, minor, header_size = struct.unpack_from('<IHHI', header)
    if magic != 0x414c5030:
        raise SystemExit('super has no LP metadata header')
    header = sup.read(4096 + 2 * 4096, header_size)
    check = bytearray(header)
    check[12:44] = bytes(32)
    if hashlib.sha256(check).digest() != header[12:44]:
        raise SystemExit('LP header checksum wrong')
    tables_size = struct.unpack_from('<I', header, 44)[0]
    tables = sup.read(4096 + 2 * 4096 + header_size, tables_size)
    if hashlib.sha256(tables).digest() != header[48:80]:
        raise SystemExit('LP tables checksum wrong')
    (p_off, p_num, p_size, e_off, e_num, e_size, g_off, g_num, g_size,
     b_off, b_num, b_size) = struct.unpack_from('<12I', header, 80)
    extents = [struct.unpack_from('<QIQI', tables, e_off + i * e_size) for i in range(e_num)]
    groups = [tables[g_off + i * g_size:g_off + i * g_size + 36].split(b'\0')[0].decode() for i in range(g_num)]
    parts = {}
    for i in range(p_num):
        e = tables[p_off + i * p_size:p_off + (i + 1) * p_size]
        name = e[:36].split(b'\0')[0].decode()
        attributes, first, count, group = struct.unpack_from('<IIII', e, 36)
        mapped, at, linear = [], 0, True
        for sectors, kind, data, source in extents[first:first + count]:
            if kind != 0 or source != 0:
                linear = False
            else:
                mapped.append((at, data * 512, sectors * 512))
            at += sectors * 512
        parts[name] = dict(size=at, extents=mapped, count=count, linear=linear, group=groups[group],
                           attributes=attributes)
    return dict(major=major, minor=minor, slots=slots, block=logical_block, metadata_max=metadata_max), parts


# ---- ext4 ----

class Ext4:
    def __init__(self, region):
        self.r = region
        sb = region.read(1024, 1024)
        if struct.unpack_from('<H', sb, 56)[0] != 0xef53:
            raise ValueError('not ext4')
        self.block = 1024 << struct.unpack_from('<I', sb, 24)[0]
        self.first_data = struct.unpack_from('<I', sb, 20)[0]
        self.ipg = struct.unpack_from('<I', sb, 40)[0]
        self.inode_size = struct.unpack_from('<H', sb, 88)[0] if struct.unpack_from('<I', sb, 76)[0] else 128
        incompat = struct.unpack_from('<I', sb, 96)[0]
        self.desc = struct.unpack_from('<H', sb, 254)[0] if incompat & 0x80 else 32
        self.desc = self.desc or 32
        self.gdt = (self.first_data + 1) * self.block

    def inode(self, n):
        group, index = divmod(n - 1, self.ipg)
        d = self.r.read(self.gdt + group * self.desc, self.desc)
        table = struct.unpack_from('<I', d, 8)[0] | (struct.unpack_from('<I', d, 0x28)[0] << 32 if self.desc >= 64 else 0)
        return self.r.read(table * self.block + index * self.inode_size, self.inode_size)

    def _extents(self, node):
        magic, entries, _, depth = struct.unpack_from('<HHHH', node)
        if magic != 0xf30a:
            raise SystemExit('bad extent header')
        for i in range(entries):
            e = node[12 + i * 12:24 + i * 12]
            if depth == 0:
                lblock, length, hi, lo = struct.unpack('<IHHI', e)
                if length > 32768:
                    length -= 32768
                yield lblock, (hi << 32) | lo, length
            else:
                _, lo, hi, _ = struct.unpack('<IIHH', e)
                yield from self._extents(self.r.read(((hi << 32) | lo) * self.block, self.block))

    def data(self, ino):
        size = struct.unpack_from('<I', ino, 4)[0] | (struct.unpack_from('<I', ino, 0x6c)[0] << 32)
        flags = struct.unpack_from('<I', ino, 0x20)[0]
        iblock = ino[0x28:0x28 + 60]
        mode = struct.unpack_from('<H', ino, 0)[0]
        if flags & 0x10000000:
            raise SystemExit('inline data is not handled')
        if mode & 0xf000 == 0xa000 and size < 60 and not flags & 0x80000:
            return iblock[:size], mode, size
        out = bytearray(size)
        if flags & 0x80000:
            runs = list(self._extents(iblock))
        else:
            ptrs = list(struct.unpack('<15I', iblock))
            runs = [(i, p, 1) for i, p in enumerate(ptrs[:12]) if p]
            per = self.block // 4
            if ptrs[12]:
                ind = struct.unpack(f'<{per}I', self.r.read(ptrs[12] * self.block, self.block))
                runs += [(12 + i, p, 1) for i, p in enumerate(ind) if p]
            if ptrs[13] or ptrs[14]:
                raise SystemExit('double indirect blocks are not handled')
        for lblock, pblock, length in runs:
            start = lblock * self.block
            if start >= size:
                continue
            take = min(length * self.block, size - start)
            out[start:start + take] = self.r.read(pblock * self.block, take)
        return bytes(out), mode, size

    def lookup(self, path):
        n = 2
        for part in [p for p in path.split('/') if p]:
            entries = dict((name, (child, kind)) for name, child, kind in self.listdir(n))
            if part not in entries:
                raise SystemExit(f'{path}: no "{part}"')
            n = entries[part][0]
        return n

    def listdir(self, n):
        data, mode, _ = self.data(self.inode(n))
        if mode & 0xf000 != 0x4000:
            raise SystemExit('not a folder')
        at = 0
        while at + 8 <= len(data):
            child, rec, name_len, kind = struct.unpack_from('<IHBB', data, at)
            if rec < 8:
                break
            if child:
                name = data[at + 8:at + 8 + name_len].decode(errors='replace')
                if name not in ('.', '..'):
                    yield name, child, kind
            at += rec

    def stat(self, n):
        ino = self.inode(n)
        mode = struct.unpack_from('<H', ino, 0)[0]
        size = struct.unpack_from('<I', ino, 4)[0] | (struct.unpack_from('<I', ino, 0x6c)[0] << 32)
        return mode, size

    def read_file(self, n):
        data, mode, size = self.data(self.inode(n))
        return data, mode


# ---- EROFS (uncompressed only) ----

class Erofs:
    def __init__(self, region):
        self.r = region
        sb = region.read(1024, 128)
        if struct.unpack_from('<I', sb, 0)[0] != 0xe0f5e1e2:
            raise ValueError('not erofs')
        self.block = 1 << sb[12]
        self.root = struct.unpack_from('<H', sb, 14)[0]
        self.meta = struct.unpack_from('<I', sb, 40)[0] * self.block
        self.zero_padding = struct.unpack_from('<I', sb, 80)[0] & 1

    def inode(self, nid):
        at = self.meta + nid * 32
        head = self.r.read(at, 64)
        fmt = struct.unpack_from('<H', head, 0)[0]
        extended = fmt & 1
        layout = (fmt >> 1) & 7
        xattr = struct.unpack_from('<H', head, 2)[0]
        mode = struct.unpack_from('<H', head, 4)[0]
        size = struct.unpack_from('<Q', head, 8)[0] if extended else struct.unpack_from('<I', head, 8)[0]
        raw = struct.unpack_from('<I', head, 16)[0]
        isize = 64 if extended else 32
        xsize = 12 + (xattr - 1) * 4 if xattr else 0
        return dict(at=at, layout=layout, mode=mode, size=size, raw=raw, inline=at + isize + xsize)

    def data(self, i):
        size, layout = i['size'], i['layout']
        if layout == 0:
            return self.r.read(i['raw'] * self.block, size)
        if layout == 2:
            full = size // self.block * self.block
            tail = size - full
            return (self.r.read(i['raw'] * self.block, full) if full else b'') + self.r.read(i['inline'], tail)
        if layout == 3:
            return self._compressed(i)
        raise SystemExit(f'EROFS layout {layout} (full-index compression or chunks) is not handled')

    # Compact-index LZ4 files, following Linux fs/erofs/zmap.c (z_erofs_load_compact_lcluster,
    # unpack_compacted_index) and decompressor.c. Only what this image uses: 4 KiB logical
    # clusters, one block per physical cluster, LZ4 with zero padding, no inline or fragment tails.
    def _compressed(self, i):
        size = i['size']
        header = (i['inline'] + 7) // 8 * 8
        _, advise, algorithms, clusterbits = struct.unpack('<IHBB', self.r.read(header, 8))
        lcbits = self.block.bit_length() - 1 + (clusterbits & 7)
        if advise & ~1 or algorithms & 0xf or lcbits != 12:
            raise SystemExit(f'EROFS compression options {advise:#x}/{algorithms:#x}/{lcbits} are not handled')
        lcs = 1 << lcbits
        total = (size + lcs - 1) // lcs
        ebase = header + 8
        c4 = (32 - ebase % 32) // 4
        if c4 == 8:
            c4 = 0
        c2 = (total - c4) // 16 * 16 if advise & 1 and c4 < total else 0
        heads = []
        for lcn in range(total):
            pos, n = ebase, lcn
            if n < c4:
                shift = 2
            else:
                pos += c4 * 4
                n -= c4
                if n < c2:
                    shift = 1
                else:
                    pos += c2 * 2
                    n -= c2
                    shift = 2
            pos += n << shift
            vcnt = 2 if shift == 2 else 16
            pack_size = vcnt << shift
            bits = (pack_size - 4) * 8 // vcnt
            lobits = max(lcbits, 12)
            base = pos - pos % pack_size
            pack = self.r.read(base, pack_size)
            k = (pos - base) >> shift

            def decode(index):
                at = bits * index
                v = int.from_bytes(pack[at // 8:at // 8 + 4].ljust(4, b'\0'), 'little') >> (at & 7)
                return v & ((1 << lobits) - 1), (v >> lobits) & 3

            lo, kind = decode(k)
            if kind == 2:                       # NONHEAD: inside the previous extent
                continue
            count, j = 1, k
            while j > 0:
                j -= 1
                jlo, jkind = decode(j)
                if jkind == 2:
                    j -= jlo
                if j >= 0:
                    count += 1
            pblk = struct.unpack_from('<I', pack, pack_size - 4)[0] + count
            heads.append((lcn * lcs + lo, kind, pblk))
        out = bytearray()
        for n, (start, kind, pblk) in enumerate(heads):
            end = heads[n + 1][0] if n + 1 < len(heads) else size
            if start != len(out):
                raise SystemExit(f'EROFS extent at {start} does not follow {len(out)}')
            raw = self.r.read(pblk * self.block, self.block)
            if kind == 0:                       # PLAIN, shifted: the data starts the block
                piece = raw[:end - start]
            elif kind == 1:                     # HEAD1: LZ4
                skip = 0
                if self.zero_padding:
                    while skip < len(raw) and raw[skip] == 0:
                        skip += 1
                piece = lz4_block(raw[skip:], end - start)
            else:
                raise SystemExit('EROFS HEAD2 extents are not handled')
            if len(piece) != end - start:
                raise SystemExit(f'EROFS extent at {start}: {len(piece)} bytes, not {end - start}')
            out += piece
        if len(out) != size:
            raise SystemExit(f'EROFS file: {len(out)} bytes, not {size}')
        return bytes(out)

    def listdir(self, nid):
        i = self.inode(nid)
        if i['mode'] & 0xf000 != 0x4000:
            raise SystemExit('not a folder')
        data = self.data(i)
        for base in range(0, len(data), self.block):
            blk = data[base:base + self.block]
            first_name = struct.unpack_from('<H', blk, 8)[0]
            count = first_name // 12
            for k in range(count):
                child, name_off, kind = struct.unpack_from('<QHB', blk, k * 12)
                end = struct.unpack_from('<H', blk, (k + 1) * 12 + 8)[0] if k + 1 < count else len(blk)
                name = blk[name_off:end].split(b'\0')[0].decode(errors='replace')
                if name not in ('.', '..'):
                    yield name, child, kind

    def lookup(self, path):
        nid = self.root
        for part in [p for p in path.split('/') if p]:
            entries = {name: child for name, child, _ in self.listdir(nid)}
            if part not in entries:
                raise SystemExit(f'{path}: no "{part}"')
            nid = entries[part]
        return nid

    def stat(self, nid):
        i = self.inode(nid)
        return i['mode'], i['size']

    def read_file(self, nid):
        i = self.inode(nid)
        return self.data(i), i['mode']


def lz4_block(src, most):
    """An LZ4 block (no frame), stopped once `most` bytes are out."""
    out, i = bytearray(), 0
    while i < len(src) and len(out) < most:
        token = src[i]
        i += 1
        length = token >> 4
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        out += src[i:i + length]
        i += length
        if i >= len(src) or len(out) >= most:
            break
        offset = src[i] | src[i + 1] << 8
        i += 2
        length = token & 15
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        length += 4
        if offset == 0 or offset > len(out):
            raise SystemExit('LZ4: bad match offset')
        start = len(out) - offset
        for k in range(length):
            out.append(out[start + k])
    return bytes(out[:most])


def open_fs(sup, name):
    _, parts = lp_partitions(sup)
    if name not in parts:
        raise SystemExit(f'no logical partition "{name}"')
    p = parts[name]
    if not p['linear'] or not p['extents']:
        raise SystemExit(f'{name}: {p["count"]} extents, not all linear (a snapshot?)')
    region = Region(sup, p['extents'])
    for kind in (Ext4, Erofs):
        try:
            return kind(region)
        except ValueError:
            pass
    raise SystemExit(f'{name}: neither ext4 nor EROFS')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--log', type=Path, required=True)
    ap.add_argument('--send-dir', type=Path, required=True)
    ap.add_argument('--cache', type=Path, default=Path('work/super-cache'))
    ap.add_argument('--batch', type=int, default=4, help='blocks read ahead per request')
    ap.add_argument('what', choices=('lp', 'ls', 'get'))
    ap.add_argument('args', nargs='*')
    a = ap.parse_args()
    sup = Super(a.log, a.send_dir, a.cache, a.batch)
    if a.what == 'lp':
        info, parts = lp_partitions(sup)
        print(f'LP metadata {info["major"]}.{info["minor"]}, {info["slots"]} slots; super {sup.size} bytes')
        for name, p in parts.items():
            print(f'  {name:24} {p["size"]:>12} bytes  {p["count"]} extents{"" if p["linear"] else " (not linear)"}  '
                  f'group {p["group"]}  attributes {p["attributes"]:#x}')
    elif a.what == 'ls':
        fs = open_fs(sup, a.args[0])
        for name, child, _ in sorted(fs.listdir(fs.lookup(a.args[1]))):
            mode, size = fs.stat(child)
            kind = {0x4000: 'dir', 0x8000: 'file', 0xa000: 'link'}.get(mode & 0xf000, '?')
            print(f'  {kind:4} {size:>10}  {name}')
    else:
        fs = open_fs(sup, a.args[0])
        data, mode = fs.read_file(fs.lookup(a.args[1]))
        if mode & 0xf000 == 0xa000:
            print(f'{a.args[1]}: a link to {data.decode(errors="replace")}')
            return
        out = Path(a.args[2])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        print(f'{a.args[1]}: {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()[:16]}…  -> {out}')
    print(f'({sup.asked} SUPERGET requests)', file=sys.stderr)


if __name__ == '__main__':
    main()
