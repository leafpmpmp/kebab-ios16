#!/usr/bin/env python3
"""Lifts kebab 0091's code out of the patched KebabNativeA650Client.h and Serve.h for the host test:
OUT_DIR/part1.inc (the import's struct, 0091's counts, KUCRetired() to 0091's helpers), part2.inc (the
submission's flushes as a test function, KUCWaitFlush()), part3.inc (the report's 0091 lines as a test function).
usage: extract.py CLIENT_H SERVE_H OUT_DIR"""
import sys
from pathlib import Path
c = open(sys.argv[1]).read(); s = open(sys.argv[2]).read(); out = Path(sys.argv[3])
def cut(text, a, b, incl_b=False):
    assert text.count(a) == 1, a
    i = text.index(a); j = text.index(b, i)
    return text[i:j + (len(b) if incl_b else 0)]
bo = cut(c, 'struct KUCSpace;\nstruct KUCBo {', '\n};\n', True)
counts = cut(c, "/* kebab 0091: the flushes' costs, under kuc_lock", 'static uint32_t kuc_flush_skip = 1;', True)
helpers = cut(c, 'static bool\nKUCRetired(uint64_t fence, uint32_t retired)', "/* kebab 0091: /chosen's hios-gpu-flush-skip")
submit = cut(c, '    const uint32_t flush_retired = __atomic_load_n(&kgf_retired',
             '    KUCFlushPass(&kuc_fl_submit, asked, got, flush_from, mach_absolute_time());\n', True)
wait = cut(c, '/* kebab 0065: once a wait returns, the space', '\nstatic int\nKUCWaitOp(')
rep = cut(s, "    /* kebab 0091: the flushes' and the waits' costs, counts only */", '    /* kebab 0078: why imports failed */')
(out / 'part1.inc').write_text('/* extracted */\n' + bo + '\n' + counts + '\n' + helpers)
(out / 'part2.inc').write_text('/* extracted */\nstatic void KUCTestSubmitFlush(KUCSpace *s, int error, uint64_t asked, '
    'uint64_t got)\n{\n' + submit + '}\n' + wait)
(out / 'part3.inc').write_text('/* extracted */\nstatic void KUCTestReport(void)\n{\n' + rep + '}\n')
