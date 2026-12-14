#!/usr/bin/env python3
"""kebab 0100: FBCOLOR?'s wiring in the patched kernel tree, and mutants of it.

Usage: python3 -I check.py PATCHED_XNU_TREE

Checks that FBCOLOR? reaches kebab_framebuffer_colour() and is flushed as LLCC? is, that no other command's text
lies inside "FBCOLOR?\\n" nor it inside another's, that its number is its own, that the function reads only (no
store to the framebuffer's fields or the panel), checks for a panic on every row, frees what it allocates and
releases the iterator on every way out, and that the tree's header is tools/KebabFramebufferColour.h. Exit status 0
only if the real files pass and every mutant is caught.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS_HEADER = HERE.parent.parent / 'KebabFramebufferColour.h'
USB, FB, HDR = 'bsd/dev/kebab_usb.c', 'iokit/Kernel/arm/KebabFramebuffer.cpp', 'iokit/Kernel/arm/KebabFramebufferColour.h'


def body_of(text, name):
    m = re.search(r'\n' + name + r'\(void\)\n\{\n(.*?)\n\}\n', text, re.S)
    return m.group(1) if m else None


def check(t):
    p = []
    u, f = t[USB], t[FB]
    if t[HDR] != t['tools']:
        p.append("the tree's header is not tools/KebabFramebufferColour.h")
    if u.count('#define UD_FB_COLOUR 133u') != 1:
        p.append('UD_FB_COLOUR is not defined once as 133')
    if len(re.findall(r'#define UD_\w+\s+133u', u)) != 1:
        p.append('133 is not its own')
    if 'extern void kebab_framebuffer_colour(void);' not in u:
        p.append('no declaration in kebab_usb.c')
    if ('if (ud_command_seen(buf, received, "FBCOLOR?\\n", sizeof("FBCOLOR?\\n") - 1)) {\n'
            '\t\t\treturn UD_FB_COLOUR;') not in u:
        p.append('FBCOLOR? does not return UD_FB_COLOUR')
    if ('} else if (command == UD_FB_COLOUR) {      /* kebab 0100: read-only */\n'
            '\t\tkebab_framebuffer_colour();\n\t\tkebab_usb_log_flush();\n') not in u:
        p.append('UD_FB_COLOUR does not run the report and flush')
    commands = re.findall(r'ud_command_seen\(buf, received, "((?:[^"\\]|\\.)*)"', u)
    commands += ['LOGGET ', 'SUPERGET ']
    ours = 'FBCOLOR?\\n'
    for c in commands:
        if c != ours and (c in ours or ours in c):
            p.append('the command text overlaps another: ' + c)
    if commands.count(ours) != 1:
        p.append('FBCOLOR? is not matched once')
    if f.count('#include "KebabFramebufferColour.h"') != 1:
        p.append('the header is not included once')
    if len(re.findall(r'\nkebab_framebuffer_colour\(void\)\n', f)) != 1:
        p.append('the function is not defined once')
    b = body_of(f, 'kebab_framebuffer_colour')
    if b is None:
        return p + ['no function body']
    if re.search(r'fb->f\w+(\[[^\]]*\])?\s*(=[^=]|\+=|-=|\|=|&=|\+\+|--)', b) or re.search(r'fPixels[^;]*\]\s*=[^=]', b):
        p.append('the function stores to the framebuffer')
    if '(const volatile uint32_t *)(fb->fPixels + (uint64_t)y * fb->fRowBytes)' not in b:
        p.append('the panel is not read through the row pitch as volatile loads')
    loop = re.search(r'for \(uint32_t y = 0; y < fb->fHeight; y\+\+\) \{\n(.*?)\n\t\}\n', b, re.S)
    if not loop or not loop.group(1).lstrip().startswith('if (panic_active()) {'):
        p.append('no panic check at the top of each row')
    returns = b.count('return;')
    releases = b.count('OSSafeReleaseNULL(iterator);')
    if returns + 1 != releases:
        p.append('a way out keeps the iterator (%d returns, %d releases)' % (returns, releases))
    if b.count('IOMallocZero(sizeof(struct kfc_stats))') != 1 or b.count('IOFree(st, sizeof(struct kfc_stats));') != 2:
        p.append('the statistics are not freed on both ways out after allocation')
    if 'fb->fHeight == 0 || fb->fHeight > 16384 || fb->fRowBytes < fb->fWidth * 4' not in b:
        p.append('the panel geometry is not checked')
    if b.count('IOLockLock(fb->fLock);') != b.count('IOLockUnlock(fb->fLock);'):
        p.append('the lock is not released')
    return p


MUTANTS = [
    ('number shared', USB, '#define UD_FB_COLOUR 133u', '#define UD_FB_COLOUR 132u'),
    ('another report run', USB, '\t\tkebab_framebuffer_colour();\n\t\tkebab_usb_log_flush();\n',
     '\t\tkebab_framebuffer_check(0);\n\t\tkebab_usb_log_flush();\n'),
    ('no flush', USB, '\t\tkebab_framebuffer_colour();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_framebuffer_colour();\n'),
    ('the text without ?', USB, '"FBCOLOR?\\n", sizeof("FBCOLOR?\\n") - 1', '"FBCOLOR\\n", sizeof("FBCOLOR\\n") - 1'),
    ('an overlapping command', USB, '		if (ud_command_seen(buf, received, "FBCOLOR?\\n"',
     '		if (ud_command_seen(buf, received, "OR?\\n", 4)) {\n\t\t\treturn UD_FB_CHECK;\n\t\t}\n'
     '		if (ud_command_seen(buf, received, "FBCOLOR?\\n"'),
    ('a store', FB, '\tIOLockUnlock(fb->fLock);\n\tabsolutetime_to_nanoseconds(mach_absolute_time() - presented_at, &ns);',
     '\tfb->fRepaintWanted = true;\n\tIOLockUnlock(fb->fLock);\n\tabsolutetime_to_nanoseconds(mach_absolute_time() - presented_at, &ns);'),
    ('no panic check', FB, '\t\tif (panic_active()) {\n\t\t\tIOFree(st, sizeof(struct kfc_stats));\n\t\t\tOSSafeReleaseNULL(iterator);\n\t\t\treturn;\n\t\t}\n', ''),
    ('a leak on panic', FB, '\t\tif (panic_active()) {\n\t\t\tIOFree(st, sizeof(struct kfc_stats));\n',
     '\t\tif (panic_active()) {\n'),
    ('the iterator kept', FB, '\t\tIOLog("KEBAB FB COLOR: no memory\\n");\n\t\tOSSafeReleaseNULL(iterator);\n',
     '\t\tIOLog("KEBAB FB COLOR: no memory\\n");\n'),
    ('rows without the pitch', FB, 'kfc_row(st, (const volatile uint32_t *)(fb->fPixels + (uint64_t)y * fb->fRowBytes)',
     'kfc_row(st, (const volatile uint32_t *)(fb->fPixels + (uint64_t)y * fb->fWidth * 4)'),
    ('the header changed', HDR, '#define KFC_SPREAD 48u', '#define KFC_SPREAD 64u'),
    ('no geometry check', FB, ' ||\n\t    fb->fHeight == 0 || fb->fHeight > 16384 || fb->fRowBytes < fb->fWidth * 4) {', ') {'),
]


def main():
    tree = Path(sys.argv[1])
    t = {k: (tree / k).read_text() for k in (USB, FB, HDR)}
    t['tools'] = TOOLS_HEADER.read_text()
    p = check(t)
    if p:
        print('FAIL on the patched tree:')
        for x in p:
            print('  ' + x)
        return 1
    print('PASS: the patched tree')
    missed = 0
    for name, key, old, new in MUTANTS:
        u = dict(t)
        assert u[key].count(old) == 1, name
        u[key] = u[key].replace(old, new)
        got = check(u)
        print('  mutant %-26s %s' % (name, 'caught: ' + got[0][:80] if got else 'MISSED'))
        missed += not got
    print('%d of %d wiring mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
