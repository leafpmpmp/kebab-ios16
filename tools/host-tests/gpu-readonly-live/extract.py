#!/usr/bin/env python3
"""Lifts kebab 0083's functions out of the patched KebabNativeA650Client.h and Serve.h for the host test.
usage: extract.py CLIENT_H SERVE_H OUT_INC"""
import sys
c = open(sys.argv[1]).read(); s = open(sys.argv[2]).read()
def cut(text, a, b, incl_b=False):
    i = text.index(a); j = text.index(b, i)
    assert text.count(a) == 1, a
    return text[i:j + (len(b) if incl_b else 0)]
bo = cut(c, 'struct KUCSpace;\nstruct KUCBo {', '\n};\n', True)
stat = cut(c, 'struct KUCRoKind {', 'static uint32_t kuc_dirty;')
fns = cut(c, '/* kebab 0081: the longest of a phase */', 'static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);')
imp = cut(c, '    if (b->ro_pinned) {\n        ++kuc_ro_pinned;', '    return 0;\n}')
rep = cut(s, '    /* kebab 0083: the pinned imports\' pages as the CPUs see them', '    for (uint32_t n = 0; n < z->resets')
open(sys.argv[3], 'w').write('/* extracted from the patched headers */\n' + bo + '\n' + stat + '\n' + fns +
    '\nstatic void KUCTestPinnedTail(KUCBo *b, KUCRoKind kind, uint32_t spans, uint64_t address)\n{\n' + imp + '}\n' +
    '\nstatic void KUCTestReport(void)\n{\n' + rep + '}\n')
