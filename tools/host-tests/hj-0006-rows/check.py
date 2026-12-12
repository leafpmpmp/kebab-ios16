#!/usr/bin/env python3
"""kebab hj-0006 host check: the two telemetry rows hj-0006 writes, formatted from the patched frontend's own format strings,
against the table's cut at 90 characters (native_bridge_metal_telemetry's row()). Typical values (run 130b, 10 minutes) must fit
whole; for a long session's values it prints which fields the cut drops (the warnings come last on purpose).
usage: check.py NativeBridgeMetalFrontend.mm
"""
import re
import sys

text = open(sys.argv[1]).read()
formats = {name: re.search(r'row\("(' + re.escape(name) + r'[^"]*)"', text).group(1) for name in ('VD ld', 'V cache hit%llu miss%llu wr%llu f')}
vd, vc = formats['VD ld'], formats['V cache hit%llu miss%llu wr%llu f']
c = lambda f: f.replace('%llu', '%d').replace('%s', '%s')
CUT = 90
cases = {
    'run 130b-like': (
        (12, 30, 150, 31, 12, 140, 0, 0, '6757a1b2', 2048),
        (142, 177, 3, 142, 3, 0, 0, 0, 174, 120, 0, 0, 0, 0, 0, 0, 1054)),
    'a day': (
        (400, 9000, 9000, 2000, 400, 8600, 0, 0, '6757a1b2', 99999),
        (9999, 9999, 999, 9999, 999, 99, 9, 99, 9999, 999, 9, 0, 0, 0, 0, 99, 99999)),
    'worst digits': (
        (10**6, 10**6, 10**6, 10**6, 10**6, 10**6, 10**6, 10**6, 'ffffffff', 10**7),
        (10**6,) * 16 + (10**7,)),
}
failed = 0
for name, (dv, cv) in cases.items():
    for label, fmt, values in (('VD', vd, dv), ('V cache', vc, cv)):
        row = c(fmt) % values
        kept = row[:CUT]
        print(f'{name:14} {label:8} {len(row):3} chars  {"whole" if len(row) <= CUT else "cut at: " + row[CUT:]}')
        print(f'               {kept}')
        if name == 'run 130b-like' and len(row) > CUT:
            failed += 1
print('typical rows fit whole' if not failed else f'FAIL: {failed} typical rows cut')
sys.exit(1 if failed else 0)
