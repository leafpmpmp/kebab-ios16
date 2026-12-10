#!/usr/bin/env python3
"""GPURESET's progress lines (kebab 0065b), after run 93's GPURESET printed nothing for 3.5 hours.

Run 93 (0065) booted and passed GPUMAP, GPUFENCE and GPUFAST; GPURESET, sent while iOS was still
starting, never ended, and since the console thread runs it, no later command was read. GPURESET
prints its record only at the end, so where it stopped is unknown.

With this patch, GPURESET's run prints "KEBAB GPURESET: trace; ..." lines as it goes: every logged
core call (after it returns), each part of the script, each recovery's phases (engine stopped,
power-off, power-on, done), the watchdog's decisions (each look at the CP's position before and
after the reads, the verdict check, a late delivery, the engine thread's end), a core step's error,
a drain that goes on, a failed switch, a wait that took a verdict, and B3's submission and releases.
Only while GPURESET runs (kgf_trace); nothing on the host. No other change.

usage: patch-kebab-gpu-trace.py XNU_TREE (after patch-kebab-gpu-review.py)
"""
import sys
from pathlib import Path

EDITS = {
    'iokit/Kernel/arm/KebabNativeA650Fence.h': [
        (r'''static uint64_t kgf_cp_extra_ns;        /* how far the CP's moves have stretched this window */
static uint32_t kgf_cp_have, kgf_cp_retries;
static uint32_t kgf_late_ok, kgf_late;  /* a fence on the page without its delivery: allowed; seen once */
static uint32_t kgf_cp_moves, kgf_late_deliveries;     /* the run's counts, for the records */

''',
         r'''static uint64_t kgf_cp_extra_ns;        /* how far the CP's moves have stretched this window */
static uint32_t kgf_cp_have, kgf_cp_retries;
static uint32_t kgf_late_ok, kgf_late;
/* kebab 0065b: GPURESET's progress lines, for its run only (kgf_trace); none on the host */
static uint32_t kgf_trace;
#ifndef KGF_HOST
#define KGFTrace(...) do { if (__atomic_load_n(&kgf_trace, __ATOMIC_ACQUIRE)) { printf("KEBAB GPURESET: trace; " __VA_ARGS__); } } while (0)
#else
#define KGFTrace(...) do { } while (0)
#endif  /* a fence on the page without its delivery: allowed; seen once */
static uint32_t kgf_cp_moves, kgf_late_deliveries;     /* the run's counts, for the records */

'''),
        (r'''            }
            ++kgf_late_deliveries;
            return KGFService(r, now, now);
        }
''',
         r'''            }
            ++kgf_late_deliveries;
            KGFTrace("late delivery; retired=%u\n", retired);
            return KGFService(r, now, now);
        }
'''),
        (r'''    }
    KGFCp cp = {};
    IOLockLock(kgf_lock);
    const int gate = KCPFastGate();
''',
         r'''    }
    KGFCp cp = {};
    KGFTrace("cp read; stalled_ms=%llu have=%u moves=%u\n", (unsigned long long)(stalled / NSEC_PER_MSEC), kgf_cp_have,
        kgf_cp_retries);
    IOLockLock(kgf_lock);
    const int gate = KCPFastGate();
'''),
        (r'''    }
    IOLockUnlock(kgf_lock);
    if (!gate && !kgf_cp_have) {
        kgf_cp = cp;                    /* the first look in this window */
''',
         r'''    }
    IOLockUnlock(kgf_lock);
    KGFTrace("cp read done; gate=%d ib1=%#x,%#x,%u ib2=%#x,%#x,%u rptr=%u\n", gate, cp.ib1_hi, cp.ib1_lo, cp.ib1_rem,
        cp.ib2_hi, cp.ib2_lo, cp.ib2_rem, cp.rptr);
    if (!gate && !kgf_cp_have) {
        kgf_cp = cp;                    /* the first look in this window */
'''),
        (r'''    const uint32_t fence = KGFFence();
    r->last_fence = fence;
    if (fence != retired) {
        return kgf_late_ok ? 0 : KGFFail(r, KGFR_LOST, EIO);
''',
         r'''    const uint32_t fence = KGFFence();
    r->last_fence = fence;
    KGFTrace("watchdog; stalled_ms=%llu fence=%u retired=%u\n", (unsigned long long)(stalled / NSEC_PER_MSEC), fence,
        retired);
    if (fence != retired) {
        return kgf_late_ok ? 0 : KGFFail(r, KGFR_LOST, EIO);
'''),
        (r'''    }
    if (error) {
        __atomic_store_n(&r->thread_error, (uint32_t)error, __ATOMIC_RELEASE);
        __atomic_store_n(&kgf_error, (uint32_t)error, __ATOMIC_RELEASE);
''',
         r'''    }
    if (error) {
        KGFTrace("engine thread ends; error=%d\n", error);
        __atomic_store_n(&r->thread_error, (uint32_t)error, __ATOMIC_RELEASE);
        __atomic_store_n(&kgf_error, (uint32_t)error, __ATOMIC_RELEASE);
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Client.h': [
        (r'''KUCFail(int error)
{
    if (kuc_recover && !kuc_lost) {
        uint32_t none = 0;
''',
         r'''KUCFail(int error)
{
    KGFTrace("core error=%d lost=%u verdict=%u\n", error, kuc_lost, __atomic_load_n(&kgf_error, __ATOMIC_ACQUIRE));
    if (kuc_recover && !kuc_lost) {
        uint32_t none = 0;
'''),
        (r'''        if (error != ETIMEDOUT || __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) == before) {
            return error;
        }
    }
}

''',
         r'''        if (error != ETIMEDOUT || __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE) == before) {
            return error;
        }
        KGFTrace("drain goes on; seq=%u retired=%u\n", seq, __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE));
    }
}

'''),
        (r'''    }
    if (error) {
        return error;
    }
''',
         r'''    }
    if (error) {
        KGFTrace("switch before TTBR0; error=%d\n", error);
        return error;
    }
'''),
        (r'''        kuc_unsure = 0;
        ++d->switches;
    }
    return error;
''',
         r'''        kuc_unsure = 0;
        ++d->switches;
    } else {
        KGFTrace("switch; error=%d wrote=%u\n", error, wrote);
    }
    return error;
'''),
        (r'''        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
        }
        if (error == ETIMEDOUT || (!error && !kuc_recover)) {
''',
         r'''        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
        } else if (error != ETIMEDOUT) {
            KGFTrace("wait; fence=%llu error=%d\n", (unsigned long long)fence, error);
        }
        if (error == ETIMEDOUT || (!error && !kuc_recover)) {
'''),
        (r'''{
    auto *d = &x->o->detail;
    if (d->log_count < KEBAB_GPU_CLIENT_LOG) {
        auto *e = &d->log[d->log_count++];
''',
         r'''{
    auto *d = &x->o->detail;
    KGFTrace("call %u; step=%u conn=%u method=%u result=%#x\n", d->log_count, x->step, conn + 1, method, result);
    if (d->log_count < KEBAB_GPU_CLIENT_LOG) {
        auto *e = &d->log[d->log_count++];
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Reset.h': [
        (r'''    e->guilty = guilty ? guilty->slot + 1 : 0;
    uint64_t live = 0;

    /* 1. the engine's thread joined; the interrupt off; bank 1's fault acknowledged; the mask 0 */
    int error = KGFStop(r);
    e->thread_error = r->thread_error;
    e->far = kgf_fault.far;
''',
         r'''    e->guilty = guilty ? guilty->slot + 1 : 0;
    uint64_t live = 0;
    KGFTrace("recovery %u begins; verdict=%d by=%u installed=%u\n", z->resets, verdict, e->by, e->guilty);

    /* 1. the engine's thread joined; the interrupt off; bank 1's fault acknowledged; the mask 0 */
    int error = KGFStop(r);
    KGFTrace("recovery: engine stopped; error=%d\n", error);
    e->thread_error = r->thread_error;
    e->far = kgf_fault.far;
'''),
        (r'''    x->phase = KGX_HUNG;
    x->touched = 1;
    error = KGXPowerOff(x, begin);
    KGXCx(x, &x->cx[KGX_CX_END], begin);
    KGXSleepMs(KEBAB_GPU_GXOFF_SETTLE_MS);
''',
         r'''    x->phase = KGX_HUNG;
    x->touched = 1;
    KGFTrace("recovery: power-off\n");
    error = KGXPowerOff(x, begin);
    KGFTrace("recovery: power-off done; error=%d\n", error);
    KGXCx(x, &x->cx[KGX_CX_END], begin);
    KGXSleepMs(KEBAB_GPU_GXOFF_SETTLE_MS);
'''),
        (r'''    /* 4. 0063b's power-on, to the secure exit */
    y->touched = 1;
    error = KGYUp(y, begin);
    KGYCx(y, KGY_CX_END, begin);
    e->up_us = y->up_us;
''',
         r'''    /* 4. 0063b's power-on, to the secure exit */
    y->touched = 1;
    KGFTrace("recovery: power-on\n");
    error = KGYUp(y, begin);
    KGFTrace("recovery: power-on done; error=%d reason=%u\n", error, y->reason);
    KGYCx(y, KGY_CX_END, begin);
    e->up_us = y->up_us;
'''),
        (r'''    e->done = 1;
    e->total_us = KGYUs(begin);
    thread_wakeup((event_t)&kgf_retired);  /* waiters see the restart now, not at their next idle tick */
    return 0;
''',
         r'''    e->done = 1;
    e->total_us = KGYUs(begin);
    KGFTrace("recovery %u done\n", z->resets);
    thread_wakeup((event_t)&kgf_retired);  /* waiters see the restart now, not at their next idle tick */
    return 0;
'''),
        (r'''        return EIO;
    }
    const uint64_t begin = mach_absolute_time();
    for (uint32_t k = 0; k < KEBAB_GPU_RESET_LONG_WAITS; ++k) {
''',
         r'''        return EIO;
    }
    KGFTrace("B3 submitted; fence=%llu dwords=%u\n", (unsigned long long)z->fence_long, n);
    const uint64_t begin = mach_absolute_time();
    for (uint32_t k = 0; k < KEBAB_GPU_RESET_LONG_WAITS; ++k) {
'''),
        (r'''        }
        KGZPutWord(bdata, KEBAB_GPU_RESET_LONG_WAIT(k), KEBAB_GPU_RESET_WAIT_REF);
    }
    z->long_wait = KGZWait(x, KUC_B, z->fence_long, kIOReturnSuccess);
''',
         r'''        }
        KGZPutWord(bdata, KEBAB_GPU_RESET_LONG_WAIT(k), KEBAB_GPU_RESET_WAIT_REF);
        KGFTrace("B3 released wait %u\n", k);
    }
    z->long_wait = KGZWait(x, KUC_B, z->fence_long, kIOReturnSuccess);
'''),
        (r'''    }
    int error = KGZFirst(x, z, h);
    if (!error) {
        error = KGZSecond(x, z, h);
    }
    if (!error) {
        error = KGZRounds(x, z, h);
    }
    if (!error) {
        error = KGZLong(x, z, h, kbuf);     /* kebab 0065 */
    }
    if (!error) {
''',
         r'''    }
    int error = KGZFirst(x, z, h);
    KGFTrace("first part ends; error=%d phase=%u\n", error, z->phase);
    if (!error) {
        error = KGZSecond(x, z, h);
        KGFTrace("second part ends; error=%d phase=%u\n", error, z->phase);
    }
    if (!error) {
        error = KGZRounds(x, z, h);
        KGFTrace("rounds end; error=%d phase=%u\n", error, z->phase);
    }
    if (!error) {
        error = KGZLong(x, z, h, kbuf);     /* kebab 0065 */
        KGFTrace("B3 ends; error=%d phase=%u\n", error, z->phase);
    }
    if (!error) {
'''),
        (r'''    KUCFresh();                         /* kebab 0065 */
    kgf_late_ok = 1;
    uint32_t *kbuf = nullptr;
    error = KGFStart(r);
''',
         r'''    KUCFresh();                         /* kebab 0065 */
    kgf_late_ok = 1;
    __atomic_store_n(&kgf_trace, 1u, __ATOMIC_RELEASE);
    KGFTrace("run begins\n");
    uint32_t *kbuf = nullptr;
    error = KGFStart(r);
'''),
        (r'''    }
    /* Whatever is still open closes; with the GPU there, what waits for a fence goes once it retires */
    x->step = 13;
    for (unsigned c = 0; c < 3; ++c) {
''',
         r'''    }
    /* Whatever is still open closes; with the GPU there, what waits for a fence goes once it retires */
    KGFTrace("script ends; error=%d step=%u\n", error, x->step);
    x->step = 13;
    for (unsigned c = 0; c < 3; ++c) {
'''),
        (r'''#endif
    }
    const int stop = KGFStop(r);
    kgf_late_ok = 0;
    z->cp_moves = kgf_cp_moves;         /* kebab 0065: the run's counts */
''',
         r'''#endif
    }
    KGFTrace("closed; stopping the engine\n");
    const int stop = KGFStop(r);
    KGFTrace("engine stopped; error=%d\n", stop);
    __atomic_store_n(&kgf_trace, 0u, __ATOMIC_RELEASE);
    kgf_late_ok = 0;
    z->cp_moves = kgf_cp_moves;         /* kebab 0065: the run's counts */
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0065b' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
