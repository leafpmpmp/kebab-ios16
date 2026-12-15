#!/usr/bin/env python3
"""kebab 0103 host test checks.

check.py OUT.txt EXPECT.json   the listing against what make-tree.py says it must be
check.py --wiring TREE         SNAPLS's wiring in the patched kebab_usb.c and kebab_log_pull.c, then its mutants
"""
import json
import re
import sys

UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
RUN = re.compile(r'[0-9A-Fa-f][0-9A-Fa-f-]*')
ENTRY = re.compile(r'^KEBAB SNAPLS ([fdo] |a path of \d+ characters, not listed$|.*: gone, error \d+$)')


def listing(out_path, expect_path):
    raw = open(out_path, 'rb').read()
    e = json.load(open(expect_path))
    errors = []
    if any(b < 0x20 and b != 0x0a or b >= 0x7f for b in raw):
        errors.append('a byte outside printable ASCII')
    text = raw.decode('ascii', 'replace')
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    for line in lines:
        if not line.startswith('KEBAB SNAPLS'):
            errors.append('not a SNAPLS line: %r' % line[:80])
        if len(line) >= 319:
            errors.append('a line long enough to have been cut: %r' % line[:80])
        if UUID.search(line):
            errors.append('a UUID printed: %r' % line[:120])
        for run in RUN.findall(line):
            if sum(c != '-' for c in run) >= 16:
                errors.append('a hex run printed: %r' % line[:120])
    if not lines or lines[0] != e['first']:
        errors.append('first line %r' % (lines[0] if lines else None))
    if not lines or lines[-1] != e['last']:
        errors.append('last line %r' % (lines[-1] if lines else None))
    for want in e['lines']:
        n = lines.count(want)
        if n != 1:
            errors.append('%d copies of %r' % (n, want))
    for p in e['patterns']:
        if not any(re.search(p, line) for line in lines):
            errors.append('nothing matches %r' % p)
    for p in e['forbidden']:
        hits = [line for line in lines if re.search(p, line)]
        if hits:
            errors.append('%r matches %r' % (p, hits[0][:120]))
    entries = sum(1 for line in lines if ENTRY.match(line))
    if entries != e['entries']:
        errors.append('%d entry lines, not %d' % (entries, e['entries']))
    for x in errors[:12]:
        print('  ' + x)
    if errors:
        print('FAIL (%d)' % len(errors))
        return 1
    print('listing passed: %d lines, %d entries, %d exact lines, %d patterns, %d forbidden' % (
        len(lines), entries, len(e['lines']), len(e['patterns']), len(e['forbidden'])))
    return 0


def wiring(usb, pull):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_SNAP_LIST', '134') not in defines:
        errors.append('UD_SNAP_LIST is not 134')
    elif numbers['134'] != ['UD_SNAP_LIST']:
        errors.append('134 is shared: %s' % numbers['134'])
    seen = re.findall(r'ud_command_seen\(buf, received, "([^"]*)", sizeof\("([^"]*)"\) - 1\)\) \{\n\t+return (UD_\w+);', usb)
    if any(a != b for a, b, _ in seen):
        errors.append('a command whose length is of another string')
    ours = [a for a, _, r in seen if r == 'UD_SNAP_LIST']
    if ours != ['SNAPLS\\n']:
        errors.append('the command returning UD_SNAP_LIST: %s' % ours)
    if usb.count('return UD_SNAP_LIST;') != 1:
        errors.append('UD_SNAP_LIST returned %d times' % usb.count('return UD_SNAP_LIST;'))
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    if commands.count('SNAPLS\n') != 1:
        errors.append('SNAPLS appears %d times' % commands.count('SNAPLS\n'))
    for c in commands:
        if c != 'SNAPLS\n' and (c in 'SNAPLS\n' or 'SNAPLS\n' in c):
            errors.append('%r and SNAPLS overlap' % c)
    if usb.count('command == UD_SNAP_LIST') != 1 or not re.search(
            r'\} else if \(command == UD_SNAP_LIST\) \{[^\n]*\n\t\tkebab_snap_list\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if', usb):
        errors.append('the dispatch is not kebab_snap_list() and a flush')
    if usb.count('extern void kebab_snap_list(void);') != 1:
        errors.append('no extern')
    if not re.search(r'^void\nkebab_snap_list\(void\)\n\{', pull, re.M) or pull.count('\nkebab_snap_list(void)\n') != 1:
        errors.append('kebab_snap_list is not defined once, not static')
    if pull.count('/* ---- kebab 0103: the snapshot listing ---- */') != 1 or pull.count('void kebab_snap_list(void);') != 1:
        errors.append('the section or the prototype')
    return errors


USB_MUTANTS = [
    ('no flush', '\t\tkebab_snap_list();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_list();\n'),
    ('number shared', '#define UD_SNAP_LIST 134u', '#define UD_SNAP_LIST 133u'),
    ('wrong return', 'return UD_SNAP_LIST;          /* kebab 0103 */', 'return UD_LOG_LIST;           /* kebab 0103 */'),
    ('overlapping command', '"SNAPLS\\n", sizeof("SNAPLS\\n")', '"OGLS\\n", sizeof("OGLS\\n")'),
    ('wrong call', '\t\tkebab_snap_list();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_log_list();\n\t\tkebab_usb_log_flush();\n'),
    ('no extern', 'extern void kebab_snap_list(void);', 'extern void kebab_snap_lists(void);'),
]
PULL_MUTANTS = [
    ('static definition', '\nvoid\nkebab_snap_list(void)\n{', '\nstatic void\nkebab_snap_list(void)\n{'),
]


def wiring_all(tree):
    usb = open(tree + '/bsd/dev/kebab_usb.c').read()
    pull = open(tree + '/bsd/dev/kebab_log_pull.c').read()
    errors = wiring(usb, pull)
    if errors:
        print('wiring FAIL: ' + '; '.join(errors))
        return 1
    missed = 0
    for name, old, new in USB_MUTANTS + PULL_MUTANTS:
        on_usb = (name, old, new) in USB_MUTANTS
        text = usb if on_usb else pull
        if text.count(old) != 1:
            print('  wiring mutant %s: not applied' % name)
            missed += 1
            continue
        text = text.replace(old, new)
        if not (wiring(text, pull) if on_usb else wiring(usb, text)):
            print('  wiring mutant %s: NOT caught' % name)
            missed += 1
    if missed:
        print('wiring FAIL: %d mutants missed' % missed)
        return 1
    print('wiring passed; %d mutants, each caught' % len(USB_MUTANTS + PULL_MUTANTS))
    return 0


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--wiring':
        sys.exit(wiring_all(sys.argv[2]))
    if len(sys.argv) == 3:
        sys.exit(listing(sys.argv[1], sys.argv[2]))
    sys.exit(__doc__)
