#!/usr/bin/env python3
"""Decode what the console's WIFIKNOWN printed (kebab 0039): wifid's saved records of the networks.

The kernel has already overwritten the joined network's name ('NNN..'), its passphrase ('PPP..') and
the phone's Wi-Fi addresses ('MMM..'). This decoder hides the rest of what must not be shown before it
prints anything: any other address (an access point's), other networks' names, and places
(latitude, longitude). Dates are printed as they are, so is everything else.

usage: kebab-wifi-known.py CONSOLE_LOG [--raw-out DIR] [--file N] [--match REGEX]
  --raw-out DIR   also write each file's bytes (as the kernel printed them) to DIR, for a closer look
  --file N        only file N (0 known networks, 1 com.apple.wifi.plist, ..., 4 the XPC activity record)
  --match REGEX   only the parts whose key matches (case ignored), each with the keys that lead to it
"""
import argparse
import datetime
import plistlib
import re
import sys
from pathlib import Path

HEADER = re.compile(r'KEBAB WIFIKNOWN: file (\d+) (\S+): (\d+) bytes; overwritten: (.*)$')
LINE = re.compile(r'KEBAB WIFIKNOWN (\d+) (\d+) ([0-9a-f]+)\s*$')
ADDRESS = re.compile(r'\b([0-9A-Fa-f]{1,2}[:-]){5}[0-9A-Fa-f]{1,2}\b')
BARE_ADDRESS = re.compile(r'\b[0-9A-Fa-f]{12}\b')
BLANKED = re.compile(r'^N+$')
PLACE_KEYS = re.compile(r'(^|[^a-z])(lat|lon|lng|latitude|longitude|location|accuracy|altitude|coordinate)', re.I)
NAME_KEYS = re.compile(r'(?<!b)ssid|networkname|^name$|_name$|displayname', re.I)
SSID_KEY = re.compile(r'^(wifi\.network\.ssid\.)(.*)$', re.S)


def read_files(log):
    """the last WIFIKNOWN dump of each file in the log: {n: (path, header, bytes)}"""
    files, parts = {}, {}
    for raw in log.read_bytes().decode('utf-8', 'replace').splitlines():
        m = HEADER.search(raw)
        if m:
            n = int(m.group(1))
            files[n] = (m.group(2), int(m.group(3)), m.group(4))
            parts[n] = {}
            continue
        m = LINE.search(raw)
        if m and int(m.group(1)) in parts:
            parts[int(m.group(1))][int(m.group(2))] = bytes.fromhex(m.group(3))
    out = {}
    for n, (path, length, header) in files.items():
        data = b''.join(parts[n][o] for o in sorted(parts[n]))
        if len(data) != length or sorted(parts[n]) != list(range(0, length, 48)):
            print(f'file {n} {path}: {len(data)} of {length} bytes came through: not decoded', file=sys.stderr)
            continue
        out[n] = (path, header, data)
    return out


UUID = re.compile(r'\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b')


def clean_text(text):
    text = UUID.sub('(a UUID)', text)
    text = ADDRESS.sub('XX:XX', text)
    return BARE_ADDRESS.sub('XXXX', text)


def clean_key(key):
    if not isinstance(key, str):
        return repr(key)
    m = SSID_KEY.match(key)
    if m:
        return m.group(1) + ('(the network that is wanted)' if BLANKED.match(m.group(2)) else '(another network)')
    run = _blank_run(key)
    return clean_text(key.replace(run, '(the network that is wanted)') if run else key)


def _blank_run(text):
    m = re.search(r'N{3,}', text)
    return m.group(0) if m else ''


def show(value, key='', depth=0, out=None):
    pad = '  ' * depth
    label = f'{clean_key(key)}: ' if key != '' else ''
    if isinstance(key, str) and PLACE_KEYS.search(key) and not isinstance(value, (dict, list)):
        out.append(f'{pad}{label}(a place: not shown)')
        return
    if isinstance(value, dict):
        out.append(f'{pad}{label}{{{len(value)} keys}}')
        for k in sorted(value, key=str):
            show(value[k], k, depth + 1, out)
    elif isinstance(value, list):
        out.append(f'{pad}{label}[{len(value)}]')
        for i, item in enumerate(value):
            show(item, f'#{i}', depth + 1, out)
    elif isinstance(value, (bytes, bytearray)):
        value = bytes(value)
        if value.startswith(b'bplist00'):
            try:
                inner = plistlib.loads(value)
            except Exception as e:
                out.append(f'{pad}{label}(a plist of {len(value)} bytes that does not decode: {type(e).__name__})')
            else:
                out.append(f'{pad}{label}(a plist inside, {len(value)} bytes):')
                show(inner, '', depth + 1, out)
        elif value and set(value) == {ord('N')}:
            out.append(f'{pad}{label}(the network that is wanted, as bytes)')
        elif value and set(value) == {ord('M')}:
            out.append(f'{pad}{label}(the phone\'s address, overwritten)')
        elif len(value) == 6:
            out.append(f'{pad}{label}(6 bytes: an address, not shown)')
        elif isinstance(key, str) and NAME_KEYS.search(key):
            out.append(f'{pad}{label}(a name of {len(value)} bytes: another network, not shown)')
        else:
            out.append(f'{pad}{label}({len(value)} bytes)')
    elif isinstance(value, str):
        if BLANKED.match(value):
            out.append(f'{pad}{label}(the network that is wanted)')
        elif value and set(value) == {'M'}:
            out.append(f'{pad}{label}(the phone\'s address, overwritten)')
        elif isinstance(key, str) and NAME_KEYS.search(key):
            out.append(f'{pad}{label}(a name of {len(value)} characters: another network, not shown)')
        else:
            out.append(f'{pad}{label}{clean_text(value)!r}')
    elif isinstance(value, datetime.datetime):
        out.append(f'{pad}{label}{value.isoformat()}')
    else:
        out.append(f'{pad}{label}{value!r}')


def find(value, pattern, trail, found):
    """the parts of value whose key matches: (trail of keys, key, value)"""
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = ((f'#{i}', v) for i, v in enumerate(value))
    else:
        return
    for k, v in items:
        if isinstance(k, str) and pattern.search(k):
            found.append((trail, k, v))
        else:
            find(v, pattern, trail + [clean_key(k)], found)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    parser.add_argument('--raw-out', type=Path)
    parser.add_argument('--file', type=int)
    parser.add_argument('--match')
    args = parser.parse_args()
    files = read_files(args.log)
    if not files:
        raise SystemExit('no complete WIFIKNOWN dump in that log')
    for n in sorted(files):
        if args.file is not None and n != args.file:
            continue
        path, header, data = files[n]
        print(f'== file {n}: {path}, {len(data)} bytes; overwritten: {header}')
        if args.raw_out:
            args.raw_out.mkdir(parents=True, exist_ok=True)
            (args.raw_out / f'wifi-known-{n}.bplist').write_bytes(data)
        try:
            value = plistlib.loads(data)
        except Exception as e:
            print(f'   does not decode: {type(e).__name__}: {e}')
            continue
        out = []
        if args.match:
            found = []
            find(value, re.compile(args.match, re.I), [], found)
            for trail, k, v in found:
                out.append('  ' + ' / '.join(trail + [clean_key(k)]))
                show(v, '', 2, out)
            out.append(f'  ({len(found)} parts match)')
        else:
            show(value, '', 1, out)
        print('\n'.join(out))


if __name__ == '__main__':
    main()
