#!/usr/bin/env python3
"""Read-only file/image capture from the kebab kernel over the USB console.

The kernel's capture protocol 1 (bsd/dev/kebab_capture_core.h,
osfmk/kern/kebab_capture.h) answers one-line commands
    @F1 <request> <op> <a> <b> <c> <crc32 of everything before it, 8 hex>\\n
with binary packets in the console stream: a 48-byte header
    'KFB1' 00 1a '\\r' '\\n', kind @8, header length @10, request @12,
    session @16, offset @20, length @24, total @28, payload crc @32,
    flags @36, header crc @40 (computed with that field zero)
and the payload. Ops: 1 OPEN source argument -> META (14 u32: version,
source, argument, width, height, stride, format, total, content crc, stable,
frame id, flags, surface id, generation); 2 GET session ack -> DATA;
3 COMMIT session offset crc -> ACK; 4 CLOSE session; 5 REPORT -> INFO and a
"KEBAB CAPTURE: ... log-drop-bytes=N" text line. Its CRC is standard CRC-32.
A repeated request number returns the cached reply, so a lost reply is
simply asked for again.

kebab-console.py stays the only program on the port: this tool drops command
files into its --send-dir and reads the replies from its raw log. Capture
reads only; no command here writes the panel or the filesystem.

Source 6 (KebabFramebuffer.cpp) is the fixed file table in
bsd/kern/kebab_bootdiag.c: 0 MobileGestalt cache, 8 com.apple.purplebuddy,
11 com.apple.springboard, 13 Lockdown data_ark, 14 the System DataArk
(only once mobileactivationd has opened it this boot), 15
mobileactivationd.log.0, 16 the DataArk ACL record. Reading 0 or 8..15 also
makes the kernel print KEBAB OFFLINE PREF/TIMES/OWNER metadata lines.

usage: kebab-capture.py --log LOG --send-dir DIR --out-dir OUT [--source 6] --arg N [--arg N ...]
       kebab-capture.py --log LOG --send-dir DIR --report
"""
import argparse
import hashlib
import json
import struct
import time
import zlib
from pathlib import Path

MAGIC = b'KFB1\x00\x1a\r\n'
HEADER = 48
KIND = {1: 'META', 2: 'DATA', 3: 'ACK', 4: 'CLOSED', 5: 'ERROR', 6: 'INFO'}
OP_OPEN, OP_GET, OP_COMMIT, OP_CLOSE, OP_REPORT = 1, 2, 3, 4, 5


class CaptureError(Exception):
    pass


class Link:
    def __init__(self, log, send_dir, timeout=8.0, retries=4):
        self.log, self.send_dir, self.timeout, self.retries = Path(log), Path(send_dir), timeout, retries
        # Request numbers are uint32 on the wire; start somewhere new each run so
        # the kernel's one cached reply is never mistaken for a fresh one.
        self.request = int(time.time()) % 100000000 * 10 + 1
        self.sent = 0

    def offset(self):
        return self.log.stat().st_size

    def _send(self, line):
        self.sent += 1
        tmp = self.send_dir / f'cap-{time.time_ns()}-{self.sent}.tmp'
        tmp.write_bytes(line)
        tmp.rename(tmp.with_suffix('.cmd'))

    def _scan(self, start, request):
        data = self.log.read_bytes()[start:]
        at = 0
        while True:
            at = data.find(MAGIC, at)
            if at < 0 or len(data) - at < HEADER:
                return None
            head = bytearray(data[at:at + HEADER])
            kind, hlen = head[8], head[10]
            fields = struct.unpack_from('<8I', head, 12)
            req, session, off, n, total, pcrc, flags, hcrc = fields
            check = bytearray(head)
            check[40:44] = b'\0\0\0\0'
            if hlen != HEADER or zlib.crc32(bytes(check)) != hcrc or n > 2048 + 64:
                at += 1
                continue
            if len(data) - at - HEADER < n:
                return None
            payload = data[at + HEADER:at + HEADER + n]
            if zlib.crc32(payload) != pcrc:
                at += 1
                continue
            # A line the kernel cannot decode is answered with request 0.
            if req == request or (req == 0 and kind == 5):
                return dict(kind=KIND.get(kind, kind), session=session, offset=off, length=n,
                            total=total, flags=flags, payload=payload)
            at += HEADER + n

    def command(self, op, a=0, b=0, c=0):
        self.request += 1
        prefix = f'@F1 {self.request} {op} {a} {b} {c} '.encode()
        line = prefix + f'{zlib.crc32(prefix):08x}\n'.encode()
        assert len(line) <= 112
        for attempt in range(self.retries):
            start = self.offset()
            self._send(line)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                time.sleep(0.05)
                reply = self._scan(start, self.request)
                if reply:
                    if reply['kind'] == 'ERROR':
                        raise CaptureError(f'op {op} a={a} b={b} c={c}: error {struct.unpack("<I", reply["payload"][:4])[0]}')
                    return reply
        raise CaptureError(f'no reply to op {op} a={a} b={b} c={c} after {self.retries} tries')

    def report(self):
        start = self.offset()
        self.command(OP_REPORT)
        time.sleep(0.5)
        text = self.log.read_bytes()[start:].decode('latin-1')
        drops = [int(line.split('log-drop-bytes=')[1].split(';')[0])
                 for line in text.splitlines() if 'KEBAB CAPTURE: protocol=1' in line and 'log-drop-bytes=' in line]
        if not drops:
            raise CaptureError('REPORT line not found in the log')
        return drops[-1]

    def fetch(self, source, argument):
        meta = self.command(OP_OPEN, source, argument, 0)
        if meta['kind'] != 'META':
            raise CaptureError(f'OPEN answered {meta["kind"]}')
        values = struct.unpack('<14I', meta['payload'][:56])
        names = ('version', 'source', 'argument', 'width', 'height', 'stride', 'format', 'total',
                 'content_crc', 'stable', 'frame_id', 'flags', 'surface_id', 'generation')
        info = dict(zip(names, values))
        session, total, ack, body = meta['session'], info['total'], 0, bytearray()
        try:
            while ack < total:
                chunk = self.command(OP_GET, session, ack, 0)
                if chunk['kind'] != 'DATA' or chunk['offset'] != ack:
                    raise CaptureError(f'GET at {ack} answered {chunk["kind"]} at {chunk["offset"]}')
                crc = zlib.crc32(chunk['payload'])
                done = self.command(OP_COMMIT, session, ack, crc)
                if done['kind'] != 'ACK' or done['offset'] != ack + chunk['length']:
                    raise CaptureError(f'COMMIT at {ack} answered {done["kind"]} {done["offset"]}')
                body += chunk['payload']
                ack = done['offset']
        finally:
            try:
                self.command(OP_CLOSE, session, 0, 0)
            except CaptureError:
                pass
        if zlib.crc32(bytes(body)) != info['content_crc'] or len(body) != total:
            raise CaptureError('content CRC or length mismatch')
        return info, bytes(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--send-dir', type=Path, required=True)
    parser.add_argument('--out-dir', type=Path)
    parser.add_argument('--source', type=int, default=6)
    parser.add_argument('--arg', type=int, action='append', default=[])
    parser.add_argument('--report', action='store_true')
    a = parser.parse_args()
    link = Link(a.log, a.send_dir)
    drops_before = link.report()
    if a.report:
        print(json.dumps({'log_drop_bytes': drops_before}))
        return
    a.out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for argument in a.arg:
        start = link.offset()
        try:
            info, body = link.fetch(a.source, argument)
        except CaptureError as error:
            results[str(argument)] = {'error': str(error)}
            print(f'source {a.source} argument {argument}: {error}')
            continue
        name = a.out_dir / f's{a.source}-a{argument}.bin'
        name.write_bytes(body)
        info.update(file=str(name), bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                    log_start=start, log_end=link.offset())
        results[str(argument)] = info
        print(f'source {a.source} argument {argument}: {len(body)} bytes, sha256 {info["sha256"][:16]}')
    drops_after = link.report()
    summary = {'source': a.source, 'log': str(a.log), 'log_drop_before': drops_before,
               'log_drop_after': drops_after, 'log_drop_delta': drops_after - drops_before, 'results': results}
    out = a.out_dir / f'capture-{time.strftime("%Y%m%d-%H%M%S")}.json'
    out.write_text(json.dumps(summary, indent=2) + '\n')
    print(f'log_drop_delta {drops_after - drops_before}; summary {out}')


if __name__ == '__main__':
    main()
