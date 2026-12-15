#!/usr/bin/env python3
"""Test tools/kebab-log-pull.py on console logs written the way the kernel writes them (kebab 0042, 0099, 0101, 0102).

The kernel counts through the whole file for every request: 96-byte lines are labelled with their start, but the last,
partial line is labelled with where the count stopped (the file's end, for a request that stops before it).

usage: python3 -I tools/host-tests/log-pull/test.py
"""
import base64
import random
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / 'kebab-log-pull.py'
JOURNAL = '/private/var/mobile/Library/Caches/com.apple.backboardd/m2v/pipelines.log'
PROFILE = '/private/var/mobile/Library/Caches/com.apple.backboardd/m2v/cpu-profile.log'
SELFTEST = '/private/var/mobile/Library/Caches/com.apple.backboardd/m2v/selftest.bin'


def request(path, data, offset, length, drop=()):
    """The kernel's reply to "LOGGET offset length path" for a file holding data; lines in drop are lost."""
    to = len(data) if length == 0 else min(offset + length, 1 << 64)
    out = [f'KEBAB LOG: {path}: file {len(data)} bytes, sent as it is; sending from {offset} '
           f'{"to the end" if length == 0 else "for"} {length}']
    sent, line, at, lines = b'', b'', 0, []
    for byte in data:                       # send_bytes: every byte is counted, only the asked ones sent
        if offset <= at < to:
            sent += bytes([byte])
            line += bytes([byte])
            at += 1
            if len(line) == 96:
                lines.append((at - len(line), line))
                line = b''
        else:
            at += 1
    if line:                                # the flush after the loop: labelled at - used
        lines.append((at - len(line), line))
    for n, (label, piece) in enumerate(lines):
        if n not in drop:
            out.append(f'KEBAB LOG {label} {base64.b64encode(piece).decode()}')
    first, last = min(offset, at), min(to, at)
    out.append(f'KEBAB LOG: end {path}: stream {at} bytes, sent {first}..{last}, {len(lines)} lines, '
               f'crc32 {zlib.crc32(sent) & 0xffffffff:08x}; chunks 0, 0 unpacked to 0 bytes; overwritten: '
               f'the network\'s name 0 times, its passphrase 0 times, the phone\'s addresses 0 times')
    return out


def run(log_lines, path, start=None):
    with tempfile.TemporaryDirectory() as scratch:
        log = Path(scratch) / 'console.log'
        log.write_text('\r\n'.join(['noise', *log_lines, 'KEBAB CPUFREQ: noise']) + '\r\n')
        cmd = [sys.executable, '-I', str(TOOL), str(log), '--path', path, '--out', str(Path(scratch) / 'out')]
        if start is not None:
            cmd += ['--from', str(start)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        target = Path(scratch) / 'out' / path.rsplit('/', 1)[1]
        return r.returncode, r.stdout + r.stderr, target.read_bytes() if target.exists() else None


def main():
    rng = random.Random(169)
    data = bytes(rng.randrange(256) for _ in range(5000))
    failures = 0

    def check(name, ok, detail=''):
        nonlocal failures
        print(f'{"PASS" if ok else "FAIL"}: {name}' + (f' ({detail})' if not ok and detail else ''))
        failures += not ok

    # 1. A whole file, then its tail with --from.
    code, text, got = run(request(JOURNAL, data, 0, 0), JOURNAL)
    check('whole file', code == 0 and got == data, text)
    code, text, got = run(request(JOURNAL, data, 1234, 0), JOURNAL, 1234)
    check('tail from 1234', code == 0 and got == data[1234:], text)
    # 2. A piece straddling --from is cut at it.
    code, text, got = run(request(JOURNAL, data, 1200, 0), JOURNAL, 1250)
    check('a piece straddling the start', code == 0 and got == data[1250:], text)
    # 3. The size probe "LOGGET 0 1" (its one byte labelled 4999), then a tail: the probe's byte goes back to 0.
    code, text, got = run(request(JOURNAL, data, 0, 1) + request(JOURNAL, data, 2000, 0), JOURNAL, 2000)
    check('size probe, then a tail', code == 0 and got == data[2000:], text)
    probe = request(JOURNAL, data, 0, 1)
    check('the probe is labelled as the kernel does', f'KEBAB LOG {len(data) - 1} ' in '\n'.join(probe))
    code, text, got = run(probe + request(JOURNAL, data, 1, 0), JOURNAL)
    check('size probe holds byte 0', code == 0 and got == data, text)
    # 4. A mid-file request ending in a partial line (100..250), with the rest asked separately.
    code, text, got = run(request(JOURNAL, data, 0, 100) + request(JOURNAL, data, 100, 150)
                          + request(JOURNAL, data, 250, 0), JOURNAL)
    check('mid-file requests with partial lines', code == 0 and got == data, text)
    # 5. A lost line: the missing range is named, then asked again and merged.
    lossy = request(JOURNAL, data, 0, 0, drop={7})
    code, text, got = run(lossy, JOURNAL)
    check('a lost line is reported', code == 1 and got is None and f'LOGGET {7 * 96} 96 {JOURNAL}' in text, text)
    code, text, got = run(lossy + request(JOURNAL, data, 7 * 96, 96), JOURNAL)
    check('the lost line asked again', code == 0 and got == data, text)
    # 6. The file grew between requests: the later size wins, the earlier bytes stay.
    grown = data + bytes(rng.randrange(256) for _ in range(777))
    code, text, got = run(request(JOURNAL, data, 0, 0) + request(JOURNAL, grown, len(data), 0), JOURNAL, 4000)
    check('the file grew between requests', code == 0 and got == grown[4000:], text)
    # 7. The sampler's name, a refused path, and a start past the end.
    code, text, got = run(request(PROFILE, data, 0, 0), PROFILE)
    check('the sampler\'s file', code == 0 and got == data, text)
    binary = bytes(random.Random(25).randrange(256) for _ in range(5000)) + b'\n\r\x00'
    code, text, got = run(request(SELFTEST, binary, 0, 0), SELFTEST)
    check('the self-test\'s binary file', code == 0 and got == binary, text)
    code, text, got = run(request(JOURNAL, data, 0, 0), '/private/var/tmp/pipelines.log')
    check('a path outside the folders is refused', code != 0 and got is None, text)
    code, text, got = run(request(JOURNAL, data, 0, 0), JOURNAL, len(data) + 1)
    check('a start past the end', code != 0 and got is None, text)
    # 8. A corrupt line fails the crc and its request is not used.
    bad = request(JOURNAL, data, 0, 0)
    bad[3] = bad[3][:-4] + ('AAAA' if not bad[3].endswith('AAAA') else 'BBBB')
    code, text, got = run(bad, JOURNAL)
    check('a corrupt request is not used', code == 1 and got is None and 'NOT USED' in text, text)

    print(f'log pull: {failures} failed' if failures else 'log pull: all passed')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
