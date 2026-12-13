#!/usr/bin/env python3
"""Lifts kebab 0093's code out of the patched KebabNativeA650Fence.h, Client.h and Serve.h for the host test, and
checks its calls are where 0093 puts them.
OUT_DIR/part1.inc: the fence times' state and functions (Fence.h); part2.inc: the thread slot; part3.inc: the
counts and KGTWaited()/KGTSubmitTimed() (Client.h); part4.inc: the report's four lines as a test function (Serve.h).
usage: extract.py FENCE_H CLIENT_H SERVE_H OUT_DIR"""
import sys
from pathlib import Path
f = open(sys.argv[1]).read(); c = open(sys.argv[2]).read(); s = open(sys.argv[3]).read(); out = Path(sys.argv[4])


def cut(text, a, b, incl_b=False):
    assert text.count(a) == 1, a
    i = text.index(a)
    j = text.index(b, i)
    return text[i:j + (len(b) if incl_b else 0)]


def order(text, *parts):
    """Each part once, in this order"""
    at = -1
    for p in parts:
        assert text.count(p) == 1, p
        assert text.index(p) > at, p
        at = text.index(p)


fence_state = cut(f, "/* kebab 0093: where a command buffer's time goes, kernel side. Each fence's",
                  'static KGTRingCounts kgt_ring;\n', True)
fence_fns = cut(f, '/* kebab 0093: a sum and its largest */', 'static void\nKGFStat(')
thread = cut(c, "/* kebab 0093: a thread's last wait that returned", 'struct KUCSpace {')
counts = cut(c, '/* kebab 0093: under kuc_lock. The waits that returned', 'static KGTSubmitCounts kgt_subs;\n', True)
client_fns = cut(c, '/* kebab 0093: under kuc_lock. A wait of space', "/* kebab 0091: /chosen's hios-gpu-flush-skip")
rep = cut(s, "    /* kebab 0093: where a command buffer's time goes, kernel side */", '    /* kebab 0078: why imports failed */')

# The calls: the submission's time under kgf_lock before the write pointer moves; the retirement before
# kgf_retired moves; the reset with the run; the space's slots; the submission's and the wait's
sub = cut(f, 'KGFSubmitWords(kebab_gpu_fence_observation *r', '    KGFUnlock();\n')
order(sub, '    KGFLock();\n', '        *submitted = mach_absolute_time();\n',
      '        KGTSubmitted(__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE), last, *submitted);',
      '        *(volatile uint32_t *)(kcp_native.base + KCP_CP_RB_WPTR * 4) = kgf_wptr;',
      '        __atomic_store_n(&kgf_submitted, last, __ATOMIC_RELEASE);')
svc = cut(f, 'KGFService(kebab_gpu_fence_observation *r, uint64_t handler', '    KGFUnlock();\n')
order(svc, '    KGFLock();\n', '            KGTRetired(retired, fence, handler);',
      '            __atomic_store_n(&kgf_retired, fence, __ATOMIC_RELEASE);')
start = cut(f, 'KGFStart(kebab_gpu_fence_observation *r)', 'kernel_thread_start(KGFThread')
order(start, '    kgf_submitted = kgf_retired = kgf_first - 1;\n', '    KGTReset(kgf_first - 1);')
order(c, '    KUCBo *imports;                     /* kebab 0065: not yet released */\n    KGTThread kgt_thread[KGT_THREADS];')
op = cut(c, 'KUCSubmitOp(void *, void *space', '\n}\n')
order(op, '    const uint64_t asked = mach_absolute_time();', '    IOLockLock(kuc_lock);',
      '            *fence = kuc_next_fence++;\n            s->last_fence = *fence;\n'
      '            KGTSubmitTimed(s, *fence, asked, current_thread());', '    IOLockUnlock(kuc_lock);')
wt = cut(c, 'KUCWaitOp(void *, void *space, uint64_t fence', '\n}\n')
order(wt, '        const uint64_t seq_from = mach_absolute_time();', '        if (!error) {\n'
      '            const uint64_t ret = mach_absolute_time();          /* kebab 0093 */\n'
      '            IOLockLock(kuc_lock);\n            KGTWaited(s, fence, seq_from, ret, current_thread());\n'
      '            IOLockUnlock(kuc_lock);\n            KUCWaitFlush(s);')
fresh = cut(c, 'KUCFresh(void)', '\n}\n')
order(fresh, '    memset(&kgt_waits, 0, sizeof(kgt_waits));', '    memset(&kgt_subs, 0, sizeof(kgt_subs));')

(out / 'part1.inc').write_text('/* extracted */\n' + fence_state + '\n' + fence_fns)
(out / 'part2.inc').write_text('/* extracted */\n' + thread)
(out / 'part3.inc').write_text('/* extracted */\n' + counts + '\n' + client_fns)
(out / 'part4.inc').write_text('/* extracted */\nstatic void KGTTestReport(void)\n{\n' + rep + '}\n')
print('extracted; the calls are in place')
