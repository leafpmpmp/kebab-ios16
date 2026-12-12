#!/usr/bin/env python3
"""The imports' cache flushes, timed and fewer (kebab 0091).

Run 139 in use: 2,075 submissions made 3,986,972 import flushes (KEBAB GPUSERVE: report's flushes=), about
1,900 a submission. Every submission cleans and invalidates each of its space's imports mapped writable or
pinned (0065, 0082), and every wait that returns does it again for those mapped writable (0065's
KUCWaitFlush), all under kuc_lock. A frame waits on its fences several times (Turnip before each submission,
the runtime's completion waiter, its polls), and each wait walked every writable import's pages anew, though
nothing had retired since the last walk.

iokit/Kernel/arm/KebabNativeA650Client.h:
  - An import remembers kgf_retired as read before its last whole flush began (submission side or wait
    side; both clean and invalidate to the point of coherency), and kuc_next_fence then.
  - A wait's flush of an import is skipped when kgf_retired still reads that value and fewer than 2^31
    fences were issued since: no fence has retired since that flush began, so everything the GPU wrote that
    has completed was already complete then, and that flush brought it into the CPU's view. KUCSeen() still
    runs for it, with the same meaning (0070: seen is set when a flush began after `written` had retired).
    The submission side is unchanged: CPU writes are not tracked, so each submission still cleans.
  - /chosen's hios-gpu-flush-skip, a 32-bit word, read at each run's start (KUCFresh()): 0 turns the skip
    off (every wait flushes as before 0091); absent or anything else, on.
  - Counted: each side's passes, imports flushed, bytes, time in the flushes and the longest pass, time to
    get kuc_lock and the longest; the submission's time holding the lock and waiting for the ring's room;
    the imports whose wait-side flush was skipped; the waits' calls, polls (no time), returns, time-outs,
    other errors and time blocked.

iokit/Kernel/arm/KebabNativeA650Serve.h: console ACCEL?'s report prints them in three lines,
KEBAB GPUSERVE: flush submit;, flush wait; and waits;.

usage: patch-kebab-gpu-flush-skip.py XNU_TREE
"""
import sys
from pathlib import Path

CLIENT_EDITS = [
    # The import's flush state
    ('''    uint64_t im_born;                   /* kebab 0084: when pinned (mach time) */
};
''', '''    uint64_t im_born;                   /* kebab 0084: when pinned (mach time) */
    uint32_t fl_retired, fl_valid;      /* kebab 0091: kgf_retired as read before its last whole flush began; 1 once
                                         * flushed */
    uint64_t fl_issued;                 /* kebab 0091: kuc_next_fence then */
};
'''),
    # The counts and the switch
    ('''static uint32_t kuc_dirty;              /* kebab 0070: imports with written != seen; changed under kuc_lock */
''', '''static uint32_t kuc_dirty;              /* kebab 0070: imports with written != seen; changed under kuc_lock */
/* kebab 0091: the flushes' costs, under kuc_lock: passes, imports flushed, imports skipped (wait side), bytes,
 * ns in the flushes and the longest pass, ns to get kuc_lock and the longest; the submission's ns holding the
 * lock and waiting for the ring's room. The waits' (atomics): calls, polls, returns, time-outs, other errors,
 * ns blocked */
struct KUCFlushCounts {
    uint64_t passes, bos, skipped, bytes, ns, ns_max, lock_ns, lock_ns_max, held_ns, room_ns;
};
static KUCFlushCounts kuc_fl_submit, kuc_fl_wait;
static uint64_t kuc_wt_calls, kuc_wt_polls, kuc_wt_ok, kuc_wt_timeouts, kuc_wt_other, kuc_wt_ns;
static uint32_t kuc_flush_skip = 1;     /* kebab 0091: /chosen's hios-gpu-flush-skip, read by KUCFresh() */
'''),
    # The helpers, after KUCSeen()
    ('''static void
KUCSeen(KUCBo *b, uint32_t retired)
{
    if (b->written != b->seen && (kuc_next_fence - b->written >= (1ull << 31) || KUCRetired(b->written, retired))) {
        b->seen = b->written;
        __atomic_sub_fetch(&kuc_dirty, 1, __ATOMIC_RELEASE);
    }
}
''', '''static void
KUCSeen(KUCBo *b, uint32_t retired)
{
    if (b->written != b->seen && (kuc_next_fence - b->written >= (1ull << 31) || KUCRetired(b->written, retired))) {
        b->seen = b->written;
        __atomic_sub_fetch(&kuc_dirty, 1, __ATOMIC_RELEASE);
    }
}

/* kebab 0091: under kuc_lock. An import's whole flush (KUCMemFlush(): cleaned and invalidated to the point of
 * coherency), begun once `retired` had been read: what the GPU wrote up to there is in the CPU's view after it,
 * whichever side flushed */
static void
KUCFlushImport(KUCBo *b, uint32_t retired, KUCFlushCounts *c)
{
    KUCMemFlush(b);
    b->fl_retired = retired;
    b->fl_issued = kuc_next_fence;
    b->fl_valid = 1;
    ++c->bos;
    c->bytes += (uint64_t)b->pages * KUC_PAGE;
}
/* kebab 0091: under kuc_lock. Whether the import's last whole flush began with kgf_retired at `retired` too: no
 * fence has retired since, so all the GPU wrote that has completed had completed then, and is in the CPU's view.
 * kgf_retired only moves forward, and with fewer than 2^31 fences issued since, it cannot have come round to the
 * same 32-bit value. */
static bool
KUCFlushedAt(const KUCBo *b, uint32_t retired)
{
    return b->fl_valid && b->fl_retired == retired && kuc_next_fence - b->fl_issued < (1ull << 31);
}
/* kebab 0091: under kuc_lock. A pass counted: the lock asked for at `asked`, got at `got`, the flushes from
 * `from` to `to` */
static void
KUCFlushPass(KUCFlushCounts *c, uint64_t asked, uint64_t got, uint64_t from, uint64_t to)
{
    const uint64_t lock = KGFNs(asked, got), ns = KGFNs(from, to);
    ++c->passes;
    c->lock_ns += lock;
    c->ns += ns;
    if (lock > c->lock_ns_max) {
        c->lock_ns_max = lock;
    }
    if (ns > c->ns_max) {
        c->ns_max = ns;
    }
}
/* kebab 0091: /chosen's hios-gpu-flush-skip: 0 turns the wait side's skip off; absent, short or anything else,
 * on */
#ifndef KGF_HOST
#include <pexpert/device_tree.h>
static uint32_t
KUCFlushSkipAsked(void)
{
    DTEntry entry;
    const void *data = nullptr;
    unsigned int size = 0;
    uint32_t value = 1;
    if (SecureDTLookupEntry(nullptr, "/chosen", &entry) == kSuccess &&
        SecureDTGetProperty(entry, "hios-gpu-flush-skip", &data, &size) == kSuccess && data && size >= sizeof(value)) {
        memcpy(&value, data, sizeof(value));
    }
    return value ? 1u : 0u;
}
#endif
'''),
    # A run's counts start at 0, and the switch is read
    ('''    __atomic_store_n(&kuc_dirty, 0, __ATOMIC_RELEASE);  /* kebab 0070: no imports yet */
''', '''    __atomic_store_n(&kuc_dirty, 0, __ATOMIC_RELEASE);  /* kebab 0070: no imports yet */
    memset(&kuc_fl_submit, 0, sizeof(kuc_fl_submit));   /* kebab 0091 */
    memset(&kuc_fl_wait, 0, sizeof(kuc_fl_wait));
    kuc_wt_calls = kuc_wt_polls = kuc_wt_ok = kuc_wt_timeouts = kuc_wt_other = kuc_wt_ns = 0;
#ifndef KGF_HOST
    kuc_flush_skip = KUCFlushSkipAsked();
#endif
'''),
    # The submission: the lock timed
    ('''    if (!count || count > KGA_MAX_BATCH_BUFFERS) {
        return EINVAL;
    }
    IOLockLock(kuc_lock);
''', '''    if (!count || count > KGA_MAX_BATCH_BUFFERS) {
        return EINVAL;
    }
    const uint64_t asked = mach_absolute_time();        /* kebab 0091 */
    IOLockLock(kuc_lock);
    const uint64_t got = mach_absolute_time();
'''),
    # The submission's flushes
    ('''    for (KUCBo *b = error ? nullptr : s->imports; b; b = b->inext) {
        if (b->mapped && (!b->read_only || b->ro_pinned)) {
            KUCMemFlush(b);             /* kebab 0065: what the CPU wrote, for the GPU to read. kebab 0080: not a
                                         * copy: cleaned when made, no CPU writes it. kebab 0082: a pinned one is
                                         * cleaned: another process writes it */
        }
    }
''', '''    const uint32_t flush_retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);    /* kebab 0091: before them */
    const uint64_t flush_from = mach_absolute_time();
    for (KUCBo *b = error ? nullptr : s->imports; b; b = b->inext) {
        if (b->mapped && (!b->read_only || b->ro_pinned)) {
            KUCFlushImport(b, flush_retired, &kuc_fl_submit);   /* kebab 0065: what the CPU wrote, for the GPU to
                                         * read. kebab 0080: not a copy: cleaned when made, no CPU writes it.
                                         * kebab 0082: a pinned one is cleaned: another process writes it */
        }
    }
    KUCFlushPass(&kuc_fl_submit, asked, got, flush_from, mach_absolute_time());
'''),
    # The ring's room, timed
    ('''        if (!error) {
            error = KUCRoom(n + KEBAB_GPU_FENCE_WORDS);
        }
''', '''        if (!error) {
            const uint64_t room_from = mach_absolute_time();    /* kebab 0091 */
            error = KUCRoom(n + KEBAB_GPU_FENCE_WORDS);
            kuc_fl_submit.room_ns += KGFNs(room_from, mach_absolute_time());
        }
'''),
    # The submission's hold, and the wait side
    ('''    IOLockUnlock(kuc_lock);
    return error;
}

/* kebab 0065: once a wait returns, the space's imports mapped writable cleaned and invalidated, so the
 * caller's cacheable mappings see what the GPU wrote */
static void
KUCWaitFlush(KUCSpace *s)
{
    IOLockLock(kuc_lock);
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);   /* kebab 0070: before the flushes */
    for (KUCBo *b = s->used && !s->closing ? s->imports : nullptr; b; b = b->inext) {
        if (b->mapped && b->writable) {
            KUCMemFlush(b);
            KUCSeen(b, retired);        /* kebab 0070 */
        }
    }
    IOLockUnlock(kuc_lock);
}
''', '''    kuc_fl_submit.held_ns += KGFNs(got, mach_absolute_time());  /* kebab 0091 */
    IOLockUnlock(kuc_lock);
    return error;
}

/* kebab 0065: once a wait returns, the space's imports mapped writable cleaned and invalidated, so the
 * caller's cacheable mappings see what the GPU wrote. kebab 0091: but not one whose last whole flush began
 * with kgf_retired where it is now (KUCFlushedAt()) */
static void
KUCWaitFlush(KUCSpace *s)
{
    const uint64_t asked = mach_absolute_time();        /* kebab 0091 */
    IOLockLock(kuc_lock);
    const uint64_t got = mach_absolute_time();
    const uint32_t retired = __atomic_load_n(&kgf_retired, __ATOMIC_ACQUIRE);   /* kebab 0070: before the flushes */
    for (KUCBo *b = s->used && !s->closing ? s->imports : nullptr; b; b = b->inext) {
        if (b->mapped && b->writable) {
            if (kuc_flush_skip && KUCFlushedAt(b, retired)) {
                ++kuc_fl_wait.skipped;  /* kebab 0091 */
            } else {
                KUCFlushImport(b, retired, &kuc_fl_wait);
            }
            KUCSeen(b, retired);        /* kebab 0070. kebab 0091: a skipped one's flush began at `retired` too */
        }
    }
    KUCFlushPass(&kuc_fl_wait, asked, got, got, mach_absolute_time());
    IOLockUnlock(kuc_lock);
}
'''),
    # The waits counted
    ('''    if (!s || !fence || fence > s->last_fence) {
        return EINVAL;
    }
    const uint64_t limit = 60ull * 1000 * NSEC_PER_MSEC;
''', '''    if (!s || !fence || fence > s->last_fence) {
        return EINVAL;
    }
    __atomic_add_fetch(&kuc_wt_calls, 1, __ATOMIC_RELAXED);    /* kebab 0091 */
    if (!timeout_ns) {
        __atomic_add_fetch(&kuc_wt_polls, 1, __ATOMIC_RELAXED);
    }
    const uint64_t limit = 60ull * 1000 * NSEC_PER_MSEC;
'''),
    ('''        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0,
            __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE) != 0);     /* kebab 0069 */
''', '''        const uint64_t seq_from = mach_absolute_time();  /* kebab 0091 */
        const int error = KUCWaitSeq((uint32_t)fence, spent < total ? total - spent : 0,
            __atomic_load_n(&kuc_serving, __ATOMIC_ACQUIRE) != 0);     /* kebab 0069 */
        __atomic_add_fetch(&kuc_wt_ns, KGFNs(seq_from, mach_absolute_time()), __ATOMIC_RELAXED);    /* kebab 0091 */
        __atomic_add_fetch(!error ? &kuc_wt_ok : error == ETIMEDOUT ? &kuc_wt_timeouts : &kuc_wt_other, 1,
            __ATOMIC_RELAXED);
'''),
]

SERVE_EDITS = [
    ('''    /* kebab 0078: why imports failed */
''', '''    /* kebab 0091: the flushes' and the waits' costs, counts only */
    printf("KEBAB GPUSERVE: flush submit; passes=%llu bos=%llu kib=%llu us=%llu max_us=%llu lock_us=%llu "
        "lock_max_us=%llu held_us=%llu room_us=%llu\\n", (unsigned long long)kuc_fl_submit.passes,
        (unsigned long long)kuc_fl_submit.bos, (unsigned long long)(kuc_fl_submit.bytes / 1024),
        (unsigned long long)(kuc_fl_submit.ns / 1000), (unsigned long long)(kuc_fl_submit.ns_max / 1000),
        (unsigned long long)(kuc_fl_submit.lock_ns / 1000), (unsigned long long)(kuc_fl_submit.lock_ns_max / 1000),
        (unsigned long long)(kuc_fl_submit.held_ns / 1000), (unsigned long long)(kuc_fl_submit.room_ns / 1000));
    printf("KEBAB GPUSERVE: flush wait; skip=%u passes=%llu bos=%llu skipped=%llu kib=%llu us=%llu max_us=%llu "
        "lock_us=%llu lock_max_us=%llu\\n", kuc_flush_skip, (unsigned long long)kuc_fl_wait.passes,
        (unsigned long long)kuc_fl_wait.bos, (unsigned long long)kuc_fl_wait.skipped,
        (unsigned long long)(kuc_fl_wait.bytes / 1024), (unsigned long long)(kuc_fl_wait.ns / 1000),
        (unsigned long long)(kuc_fl_wait.ns_max / 1000), (unsigned long long)(kuc_fl_wait.lock_ns / 1000),
        (unsigned long long)(kuc_fl_wait.lock_ns_max / 1000));
    printf("KEBAB GPUSERVE: waits; calls=%llu polls=%llu ok=%llu timeouts=%llu other=%llu blocked_us=%llu\\n",
        (unsigned long long)__atomic_load_n(&kuc_wt_calls, __ATOMIC_RELAXED),
        (unsigned long long)__atomic_load_n(&kuc_wt_polls, __ATOMIC_RELAXED),
        (unsigned long long)__atomic_load_n(&kuc_wt_ok, __ATOMIC_RELAXED),
        (unsigned long long)__atomic_load_n(&kuc_wt_timeouts, __ATOMIC_RELAXED),
        (unsigned long long)__atomic_load_n(&kuc_wt_other, __ATOMIC_RELAXED),
        (unsigned long long)(__atomic_load_n(&kuc_wt_ns, __ATOMIC_RELAXED) / 1000));
    /* kebab 0078: why imports failed */
'''),
]


def patch(path, edits):
    raw = path.read_bytes()
    if b'\r\n' in raw:
        raise SystemExit(f'{path}: CRLF line endings; this script writes LF only')
    text = raw.decode()
    if 'kebab 0091' in text:
        raise SystemExit(f'{path}: already patched')
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    return text


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    arm = Path(sys.argv[1]) / 'iokit/Kernel/arm'
    client, serve = arm / 'KebabNativeA650Client.h', arm / 'KebabNativeA650Serve.h'
    texts = [(client, patch(client, CLIENT_EDITS)), (serve, patch(serve, SERVE_EDITS))]
    for path, text in texts:
        path.write_bytes(text.encode())
        print('patched', path)


if __name__ == '__main__':
    main()
