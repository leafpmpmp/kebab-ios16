#!/usr/bin/env python3
"""Where a command buffer's time goes, kernel side (kebab 0093). Counts only: no GPU command or register changes.

Run 143 in use (kernel 124, 0092's coherent imports): no import was flushed and the host's submit span fell from
4.9 to 0.9 ms, yet commit-to-complete stayed at 38 ms, 16 ms beyond the GPU's own 22 ms. Two parts are likely:
waiting behind earlier command buffers still on the GPU, and Turnip's CPU wait before each submission (in 1 ms
slices, 109,301 time-outs in 305 s). The console's counts can't tell them apart; these can.

iokit/Kernel/arm/KebabNativeA650Fence.h:
  - Each fence's time put on the ring (KGFSubmitWords(), under kgf_lock, just before the CP's write pointer
    moves) and its retirement (KGFService(): the interrupt handler's time of the delivery that retired it, kept
    before kgf_retired moves, so a waiter that sees it retired finds its time), by sequence, the last 256.
  - At each retirement: the first fence a delivery retires either queued behind the one before it (submitted
    before that one retired: queue, from its submission to that retirement) or found the GPU waiting for it
    (bubble: from that retirement to its submission; longer than 50 ms, idle); then ran until its own retirement
    (run). Other fences of the same delivery retired together: their own ends are not known; the time the
    driver saw them is kept. And how long the driver thread took from the handler to the retirement (deliver).

iokit/Kernel/arm/KebabNativeA650Client.h:
  - A wait that returned with its fence retired: called before the retirement, it was woken (wake: from the
    retirement to its return); called after, it found it done (late: from the retirement to the call; longer than
    50 ms, stale). Each space keeps its last four threads' last such wait.
  - A submission, against its thread's last such wait since its last submission: host, from that wait's return
    to this call; if that wait was woken by its fence's retirement, the submission was gated by it (detect: from
    the retirement to the wait's return), and on_prev when that fence was the one just before.

iokit/Kernel/arm/KebabNativeA650Serve.h: ACCEL?'s report prints four KEBAB GPUTIME lines (ring, run, waits,
submits).

usage: patch-kebab-gpu-times.py XNU_TREE
"""
import sys
from pathlib import Path

FENCE_EDITS = [
    ('static uint64_t kgf_progress;           /* when kgf_retired last moved, or work went into an idle ring */\n',
     '''static uint64_t kgf_progress;           /* when kgf_retired last moved, or work went into an idle ring */
/* kebab 0093: where a command buffer's time goes, kernel side. Each fence's time put on the ring (KGFSubmitWords(),
 * just before the CP's write pointer moves) and its retirement (the interrupt handler's time of the delivery that
 * retired it), by sequence; both under kgf_lock. A fence's end is read without the lock (KGTEnd()): its sequence
 * is read before and after. */
enum : uint32_t { KGT_FENCES = 256 };
static const uint64_t KGT_NEAR_NS = 50ull * NSEC_PER_MSEC;     /* longer: the GPU or the thread was idle */
struct KGTFence {
    uint32_t seq, pad;
    uint64_t sub, end;                  /* end: 0 until it retires */
};
struct KGTRingCounts {
    uint64_t fences, queued, queue_ns, queue_max_ns, bubbles, bubble_ns, bubble_max_ns, idle, run_ns, run_max_ns;
    uint64_t together, unknown, deliveries, deliver_ns, deliver_max_ns;
};
static KGTFence kgt_fence[KGT_FENCES];
static uint32_t kgt_last_seq;           /* the last fence retired, and its end (0: not known) */
static uint64_t kgt_last_end;
static KGTRingCounts kgt_ring;
'''),
    ('''        absolutetime_to_nanoseconds(to - from, &ns);
    }
    return ns;
}
''', '''        absolutetime_to_nanoseconds(to - from, &ns);
    }
    return ns;
}

/* kebab 0093: a sum and its largest */
static void
KGTAdd(uint64_t *sum, uint64_t *max, uint64_t ns)
{
    *sum += ns;
    if (ns > *max) {
        *max = ns;
    }
}
/* kebab 0093: a run's start (KGFStart()), `last` the sequence before its first: no fence known, the counts zero */
static void
KGTReset(uint32_t last)
{
    memset(kgt_fence, 0, sizeof(kgt_fence));
    memset(&kgt_ring, 0, sizeof(kgt_ring));
    kgt_last_seq = last;
    kgt_last_end = 0;
}
/* kebab 0093: under kgf_lock. The fences after `before` to `last` go on the ring at `at` (the newest KGT_FENCES) */
static void
KGTSubmitted(uint32_t before, uint32_t last, uint64_t at)
{
    uint32_t seq = last - before > KGT_FENCES ? last - KGT_FENCES : before;
    while (seq != last) {
        ++seq;
        KGTFence *e = &kgt_fence[seq % KGT_FENCES];
        __atomic_store_n(&e->seq, 0, __ATOMIC_RELAXED);
        __atomic_thread_fence(__ATOMIC_RELEASE);
        __atomic_store_n(&e->sub, at, __ATOMIC_RELAXED);
        __atomic_store_n(&e->end, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&e->seq, seq, __ATOMIC_RELEASE);
    }
}
/* kebab 0093: under kgf_lock, on the driver thread, before kgf_retired moves: the fences after `retired` to
 * `fence` retired by the delivery whose interrupt the handler took at `handler`. The first ran from its
 * submission or the retirement before it, whichever came later: it had queued behind that one, or the GPU had
 * waited for it (a bubble; longer than KGT_NEAR_NS, idle). The others retired with it (together): their own ends
 * are not known, so the time the driver saw them is kept as their end. Each fence is counted once: first
 * (queued, bubble or idle), together, or unknown (its slot holds another fence). */
static void
KGTRetired(uint32_t retired, uint32_t fence, uint64_t handler)
{
    const uint64_t seen = mach_absolute_time();
    const uint64_t prev = kgt_last_seq == retired ? kgt_last_end : 0;
    uint32_t seq = fence - retired > KGT_FENCES ? fence - KGT_FENCES : retired;
    uint64_t last_end = 0;
    kgt_ring.fences += fence - retired;
    kgt_ring.unknown += seq - retired;  /* older than the last KGT_FENCES */
    while (seq != fence) {
        ++seq;
        KGTFence *e = &kgt_fence[seq % KGT_FENCES];
        if (e->seq != seq || !e->sub) {
            ++kgt_ring.unknown;
            last_end = 0;
            continue;
        }
        const bool first = seq == retired + 1;
        last_end = first ? handler : seen;
        __atomic_store_n(&e->end, last_end, __ATOMIC_RELEASE);
        if (!first) {
            ++kgt_ring.together;
            continue;
        }
        uint64_t start = e->sub;
        if (prev && e->sub < prev) {
            ++kgt_ring.queued;
            KGTAdd(&kgt_ring.queue_ns, &kgt_ring.queue_max_ns, KGFNs(e->sub, prev));
            start = prev;
        } else if (prev && KGFNs(prev, e->sub) <= KGT_NEAR_NS) {
            ++kgt_ring.bubbles;
            KGTAdd(&kgt_ring.bubble_ns, &kgt_ring.bubble_max_ns, KGFNs(prev, e->sub));
        } else {
            ++kgt_ring.idle;
        }
        KGTAdd(&kgt_ring.run_ns, &kgt_ring.run_max_ns, KGFNs(start, handler));
    }
    kgt_last_seq = fence;
    kgt_last_end = last_end;
    ++kgt_ring.deliveries;
    KGTAdd(&kgt_ring.deliver_ns, &kgt_ring.deliver_max_ns, KGFNs(handler, seen));
}
/* kebab 0093: a fence's end, or 0 if not known (not retired, or its slot holds another fence); without kgf_lock */
static uint64_t
KGTEnd(uint64_t fence)
{
    const uint32_t seq = (uint32_t)fence;
    const KGTFence *e = &kgt_fence[seq % KGT_FENCES];
    const uint32_t before = __atomic_load_n(&e->seq, __ATOMIC_ACQUIRE);
    const uint64_t end = __atomic_load_n(&e->end, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    return before == seq && __atomic_load_n(&e->seq, __ATOMIC_RELAXED) == seq ? end : 0;   /* a cleared slot: end 0 */
}
'''),
    ('''        *submitted = mach_absolute_time();
''', '''        *submitted = mach_absolute_time();
        KGTSubmitted(__atomic_load_n(&kgf_submitted, __ATOMIC_ACQUIRE), last, *submitted);    /* kebab 0093 */
'''),
    ('''        } else if (fence != retired) {
            kgf_retire_handler = handler;
''', '''        } else if (fence != retired) {
            KGTRetired(retired, fence, handler);    /* kebab 0093: before a waiter can see it retired */
            kgf_retire_handler = handler;
'''),
    ('''    kgf_submitted = kgf_retired = kgf_first - 1;
''', '''    kgf_submitted = kgf_retired = kgf_first - 1;
    KGTReset(kgf_first - 1);            /* kebab 0093 */
'''),
]

CLIENT_EDITS = [
    ('''struct KUCSpace {
    uint32_t used, slot, asid, closing, chunks, pages_used, bos, lost;''',
     '''/* kebab 0093: a thread's last wait that returned (KGTWaited()), for its next submission (KGTSubmitTimed()) */
enum : uint32_t { KGT_THREADS = 4 };
struct KGTThread {
    const void *thread;
    uint64_t fence, call, ret, end;     /* ret: 0 once a submission used it; end: 0 if not known */
};
struct KUCSpace {
    uint32_t used, slot, asid, closing, chunks, pages_used, bos, lost;'''),
    ('''    KUCBo *imports;                     /* kebab 0065: not yet released */
};
''', '''    KUCBo *imports;                     /* kebab 0065: not yet released */
    KGTThread kgt_thread[KGT_THREADS];  /* kebab 0093: under kuc_lock */
};
'''),
    ('''static KUCCoherentRecord kuc_co_record;
''', '''static KUCCoherentRecord kuc_co_record;
/* kebab 0093: under kuc_lock. The waits that returned, against their fence's end; the submissions, against their
 * thread's last such wait */
struct KGTWaitCounts {
    uint64_t ok, blocked, wake_ns, wake_max_ns, done, late_ns, late_max_ns, stale, unknown;
};
struct KGTSubmitCounts {
    uint64_t n, after_wait, gated, on_prev, detect_ns, detect_max_ns, host_ns, host_max_ns, none;
};
static KGTWaitCounts kgt_waits;
static KGTSubmitCounts kgt_subs;
'''),
    ('''    return kuc_coherent == 2 || (kuc_coherent == 1 && space && space == kuc_coherent_probe);
}
''', '''    return kuc_coherent == 2 || (kuc_coherent == 1 && space && space == kuc_coherent_probe);
}
/* kebab 0093: under kuc_lock. A wait of space s's on `thread` that returned with `fence` retired, called at `call`
 * and back at `ret`. Called before the fence's end, it was woken (wake: from the end to its return); after, it
 * found it done (late: from the end to the call; longer than KGT_NEAR_NS, stale). Kept for the thread's next
 * submission, in its own slot, else an empty one, else the one with the oldest return. */
static void
KGTWaited(KUCSpace *s, uint64_t fence, uint64_t call, uint64_t ret, const void *thread)
{
    const uint64_t end = KGTEnd(fence);
    ++kgt_waits.ok;
    if (!end) {
        ++kgt_waits.unknown;
    } else if (call < end) {
        ++kgt_waits.blocked;
        KGTAdd(&kgt_waits.wake_ns, &kgt_waits.wake_max_ns, KGFNs(end, ret));
    } else if (KGFNs(end, call) <= KGT_NEAR_NS) {
        ++kgt_waits.done;
        KGTAdd(&kgt_waits.late_ns, &kgt_waits.late_max_ns, KGFNs(end, call));
    } else {
        ++kgt_waits.stale;
    }
    KGTThread *t = nullptr;
    for (uint32_t i = 0; i < KGT_THREADS && !t; ++i) {
        t = s->kgt_thread[i].thread == thread ? &s->kgt_thread[i] : nullptr;
    }
    for (uint32_t i = 0; i < KGT_THREADS && !t; ++i) {
        t = !s->kgt_thread[i].thread ? &s->kgt_thread[i] : nullptr;
    }
    if (!t) {
        t = &s->kgt_thread[0];
        for (uint32_t i = 1; i < KGT_THREADS; ++i) {
            t = s->kgt_thread[i].ret < t->ret ? &s->kgt_thread[i] : t;
        }
    }
    t->thread = thread;
    t->fence = fence;
    t->call = call;
    t->ret = ret;
    t->end = end;
}
/* kebab 0093: under kuc_lock. Space s's submission `fence`, asked for at `asked` on `thread`, against that
 * thread's last wait that returned since its last submission: host, from the wait's return to this call. A
 * wait woken by its fence's end gated the submission: detect, from that end to the wait's return; on_prev, that
 * fence the one just before */
static void
KGTSubmitTimed(KUCSpace *s, uint64_t fence, uint64_t asked, const void *thread)
{
    ++kgt_subs.n;
    KGTThread *t = nullptr;
    for (uint32_t i = 0; i < KGT_THREADS && !t; ++i) {
        t = s->kgt_thread[i].thread == thread && s->kgt_thread[i].ret ? &s->kgt_thread[i] : nullptr;
    }
    if (!t) {
        ++kgt_subs.none;
        return;
    }
    ++kgt_subs.after_wait;
    KGTAdd(&kgt_subs.host_ns, &kgt_subs.host_max_ns, KGFNs(t->ret, asked));
    if (t->end && t->call < t->end) {
        ++kgt_subs.gated;
        kgt_subs.on_prev += t->fence + 1 == fence ? 1 : 0;
        KGTAdd(&kgt_subs.detect_ns, &kgt_subs.detect_max_ns, KGFNs(t->end, t->ret));
    }
    t->ret = 0;
}
'''),
    ('''    kuc_co_record.result = EAGAIN;
''', '''    kuc_co_record.result = EAGAIN;
    memset(&kgt_waits, 0, sizeof(kgt_waits));   /* kebab 0093 */
    memset(&kgt_subs, 0, sizeof(kgt_subs));
'''),
    ('''            s->last_fence = *fence;
''', '''            s->last_fence = *fence;
            KGTSubmitTimed(s, *fence, asked, current_thread());     /* kebab 0093 */
'''),
    ('''        if (!error) {
            KUCWaitFlush(s);            /* kebab 0065 */
''', '''        if (!error) {
            const uint64_t ret = mach_absolute_time();          /* kebab 0093 */
            IOLockLock(kuc_lock);
            KGTWaited(s, fence, seq_from, ret, current_thread());
            IOLockUnlock(kuc_lock);
            KUCWaitFlush(s);            /* kebab 0065 */
'''),
]

SERVE_EDITS = [
    ('''    /* kebab 0078: why imports failed */
''', '''    /* kebab 0093: where a command buffer's time goes, kernel side */
    printf("KEBAB GPUTIME: ring; fences=%llu queued=%llu queue_us=%llu queue_max_us=%llu bubbles=%llu bubble_us=%llu "
        "bubble_max_us=%llu\\n", (unsigned long long)kgt_ring.fences, (unsigned long long)kgt_ring.queued,
        (unsigned long long)(kgt_ring.queue_ns / 1000), (unsigned long long)(kgt_ring.queue_max_ns / 1000),
        (unsigned long long)kgt_ring.bubbles, (unsigned long long)(kgt_ring.bubble_ns / 1000),
        (unsigned long long)(kgt_ring.bubble_max_ns / 1000));
    printf("KEBAB GPUTIME: run; idle=%llu run_us=%llu run_max_us=%llu together=%llu unknown=%llu deliveries=%llu "
        "deliver_us=%llu deliver_max_us=%llu\\n", (unsigned long long)kgt_ring.idle,
        (unsigned long long)(kgt_ring.run_ns / 1000), (unsigned long long)(kgt_ring.run_max_ns / 1000),
        (unsigned long long)kgt_ring.together, (unsigned long long)kgt_ring.unknown,
        (unsigned long long)kgt_ring.deliveries, (unsigned long long)(kgt_ring.deliver_ns / 1000),
        (unsigned long long)(kgt_ring.deliver_max_ns / 1000));
    printf("KEBAB GPUTIME: waits; ok=%llu blocked=%llu wake_us=%llu wake_max_us=%llu done=%llu late_us=%llu "
        "late_max_us=%llu stale=%llu unknown=%llu\\n", (unsigned long long)kgt_waits.ok,
        (unsigned long long)kgt_waits.blocked, (unsigned long long)(kgt_waits.wake_ns / 1000),
        (unsigned long long)(kgt_waits.wake_max_ns / 1000), (unsigned long long)kgt_waits.done,
        (unsigned long long)(kgt_waits.late_ns / 1000), (unsigned long long)(kgt_waits.late_max_ns / 1000),
        (unsigned long long)kgt_waits.stale, (unsigned long long)kgt_waits.unknown);
    printf("KEBAB GPUTIME: submits; n=%llu after_wait=%llu gated=%llu on_prev=%llu detect_us=%llu detect_max_us=%llu "
        "host_us=%llu host_max_us=%llu none=%llu\\n", (unsigned long long)kgt_subs.n,
        (unsigned long long)kgt_subs.after_wait, (unsigned long long)kgt_subs.gated,
        (unsigned long long)kgt_subs.on_prev, (unsigned long long)(kgt_subs.detect_ns / 1000),
        (unsigned long long)(kgt_subs.detect_max_ns / 1000), (unsigned long long)(kgt_subs.host_ns / 1000),
        (unsigned long long)(kgt_subs.host_max_ns / 1000), (unsigned long long)kgt_subs.none);
    /* kebab 0078: why imports failed */
'''),
]


def patch(path, edits):
    raw = path.read_bytes()
    if b'\r\n' in raw:
        raise SystemExit(f'{path}: CRLF line endings; this script writes LF only')
    text = raw.decode()
    if 'kebab 0093' in text:
        raise SystemExit(f'{path}: already patched')
    if path.name == 'KebabNativeA650Client.h' and 'kebab 0092' not in text:
        raise SystemExit(f'{path}: needs kebab 0092 (tools/patch-kebab-gpu-coherent.py) first')
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    return text


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    arm = Path(sys.argv[1]) / 'iokit/Kernel/arm'
    plan = [
        (arm / 'KebabNativeA650Fence.h', FENCE_EDITS),
        (arm / 'KebabNativeA650Client.h', CLIENT_EDITS),
        (arm / 'KebabNativeA650Serve.h', SERVE_EDITS),
    ]
    texts = [(path, patch(path, edits)) for path, edits in plan]
    for path, text in texts:
        path.write_bytes(text.encode())
        print('patched', path)


if __name__ == '__main__':
    main()
