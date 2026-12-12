#!/usr/bin/env python3
"""kebab hj-0007 host check: the three telemetry rows hj-0007 writes (VT, VP, VS), formatted from the patched frontend's own format
strings, against the table's cut at 90 characters (native_bridge_metal_telemetry's row()). Values like run 135's (a warm boot, 450 s)
must fit whole; for a long session's values it prints what the cut drops.
usage: check_rows.py NativeBridgeMetalFrontend.mm
"""
import re
import sys

text = open(sys.argv[1]).read()
formats = {}
for name in ('VT drv', 'VP L', 'VS '):
    m = re.search(r'row\("(' + re.escape(name) + r'[^"]*)"', text)
    if not m:
        raise SystemExit(f'no {name!r} row')
    formats[name] = m.group(1).replace('%llu', '%d')
assert text.count('row("PR ') == 0 and text.count('row("ASYNC') == 0, 'the replaced rows are still there'
CUT = 90
cases = {
    'run 135-like': {
        'VT drv': (1700, 0, 240, 3, 2, 158, 158, 207, 0),
        'VP L': (300, 1100, 400, 0, 0, 0, 120, 60, 320, 40, 158, 300, 40, 0, 0, 0, 30, 90),
        'VS ': (417, ' t2 pr+380 fs~12 k20'),
    },
    'a day': {
        'VT drv': (99999, 999, 9999, 999, 999, 9999, 9999, 9999, 999),
        'VP L': (9999, 99999, 9999, 999, 9999, 9999, 9999, 9999, 9999, 999, 9999, 9999, 999, 99, 999, 99, 9999, 9999),
        'VS ': (9999, ' rc1 t120 vi2 pr-6812 fs-5120 fo1 k400 kp3 c2'),
    },
    'worst digits': {
        'VT drv': (10**7,) * 9,
        'VP L': (10**7,) * 18,
        'VS ': (10**7, ' rc999 t9999 vi~999 pr-99999 fs-99999 fo~999 k9999 kp999 c999 ?999 ?999'),
    },
}
failed = 0
for case, rows in cases.items():
    for name, values in rows.items():
        row = formats[name] % values
        kept, lost = row[:CUT], row[CUT:]
        print(f'{case:13} {name:7} {len(row):3} chars{"" if not lost else f"; cut: {lost!r}"}')
        if case == 'run 135-like' and lost:
            print('  FAIL: typical values do not fit')
            failed += 1
print('FAILED' if failed else 'OK')
sys.exit(1 if failed else 0)
