#!/usr/bin/env python3
"""Lifts kebab 0083's and 0084's functions out of the patched KebabNativeA650Client.h and Serve.h for the host test:
OUT_DIR/part1.inc (the import's struct, the counts, 0081-0083's functions), part2.inc (0084's functions),
part3.inc (the import's pinned tail and the report's 0083-0084 lines as test functions).
usage: extract.py CLIENT_H SERVE_H OUT_DIR"""
import sys
from pathlib import Path
c = open(sys.argv[1]).read(); s = open(sys.argv[2]).read(); out = Path(sys.argv[3])
def cut(text, a, b, incl_b=False):
    assert text.count(a) == 1, a
    i = text.index(a); j = text.index(b, i)
    return text[i:j + (len(b) if incl_b else 0)]
bo = cut(c, 'struct KUCSpace;\nstruct KUCBo {', '\n};\n', True)
stat = cut(c, 'struct KUCRoKind {', 'static uint32_t kuc_dirty;')
fns = cut(c, '/* kebab 0081: the longest of a phase */', 'static int KUCMemAlloc(KUCBo *, uint32_t contiguous, uint64_t align);')
im = cut(c, '/* kebab 0084: under kuc_lock, an import whose own pages', '/* The caller\'s whole 16 KiB pages pinned;')
tail = cut(c, '    if (b->ro_pinned) {\n        ++kuc_ro_pinned;', '    return 0;\n}')
rep = cut(s, '    /* kebab 0083: the pinned imports\' pages as the CPUs see them', '    for (uint32_t n = 0; n < z->resets')
(out / 'part1.inc').write_text('/* extracted */\n' + bo + '\n' + stat + '\n' + fns)
(out / 'part2.inc').write_text('/* extracted */\n' + im)
(out / 'part3.inc').write_text('/* extracted */\nstatic void KUCTestPinnedTail(KUCBo *b, void *task, KUCRoKind kind, uint32_t spans, '
    'uint64_t address)\n{\n' + tail + '}\nstatic void KUCTestReport(void)\n{\n' + rep + '}\n')
