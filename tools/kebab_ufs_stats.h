/*
 * kebab 0089: storage counters, a read-only diagnostic (console UFS?).
 *
 * bsd/dev/kebab_ufs.c counts each UFS command: its kind, its bytes, the
 * device's time from the doorbell to completion, and the whole call's time
 * (set-up, cache maintenance, polling and checks). It also counts each
 * acquisition of kebab_ufs_lock and the waits among them.
 * iokit/Kernel/arm/KebabBlockStorageDevice.cpp counts each APFS request on
 * userdata (its wait for the bridge lock, its XTS time and its UFS time) and
 * each cryptex file request (its wait in the queue and the worker's read).
 *
 * Times are mach_absolute_time() ticks; the report converts them. Every update
 * is a relaxed atomic, so the report takes no lock and never waits behind I/O.
 * A report made while requests run may mix a tally's fields from two moments.
 * Nothing here touches a register, a lock or the disk.
 */
#ifndef _KEBAB_UFS_STATS_H_
#define _KEBAB_UFS_STATS_H_

typedef struct {
	uint64_t count, bytes, ticks, longest;
} KebabUfsTally;

enum { KUS_READ = 0, KUS_WRITE = 1, KUS_SYNC = 2, KUS_OTHER = 3, KUS_KINDS = 4 };
enum { KUS_SIZES = 5 };         /* read commands of at most 4, 16, 64 and 256 KiB, and larger */
enum { KUS_FILES = 2 };         /* cryptex file media: 0 SystemOS, 1 AppOS (kebab 0020) */

typedef struct {
	uint64_t first;                         /* tick of the first command; 0 before it */
	uint64_t failed;                        /* commands that returned an error, EAGAIN included */
	KebabUfsTally device[KUS_KINDS];        /* doorbell to completion, for commands that completed */
	KebabUfsTally whole[KUS_KINDS];         /* the whole call, for every command */
	uint64_t read_sizes[KUS_SIZES];
	uint64_t lock_taken;
	KebabUfsTally lock_wait;                /* count: acquisitions that had to wait */
	KebabUfsTally media[2];                 /* APFS on userdata, read and write: lock wait included */
	KebabUfsTally media_lock;               /* the bridge lock: every request, its wait */
	KebabUfsTally media_xts;                /* requests with XTS: their bytes and XTS time */
	KebabUfsTally media_ufs;                /* every request: its time in kebab_ufs_raw_read/_write */
	KebabUfsTally file_wait[KUS_FILES];     /* cryptex file requests: enqueue to the worker taking them */
	KebabUfsTally file_serve[KUS_FILES];    /* the worker's read of them */
} KebabUfsStats;

/* kus_snapshot() copies it word by word: 64-bit words only (an array of size -1 does not compile). */
typedef char kus_words_only[sizeof(KebabUfsStats) % sizeof(uint64_t) == 0 ? 1 : -1];

extern KebabUfsStats kebab_ufs_counters;

static inline void
kus_max(uint64_t *at, uint64_t value)
{
	uint64_t seen = __atomic_load_n(at, __ATOMIC_RELAXED);
	while (value > seen &&
	    !__atomic_compare_exchange_n(at, &seen, value, true, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
	}
}

static inline void
kus_add(KebabUfsTally *t, uint64_t bytes, uint64_t ticks)
{
	__atomic_fetch_add(&t->count, 1, __ATOMIC_RELAXED);
	__atomic_fetch_add(&t->bytes, bytes, __ATOMIC_RELAXED);
	__atomic_fetch_add(&t->ticks, ticks, __ATOMIC_RELAXED);
	kus_max(&t->longest, ticks);
}

/* The SCSI operation codes this driver sends: READ(10), WRITE(10), SYNCHRONIZE CACHE(10); the rest are rare. */
static inline unsigned
kus_kind(uint8_t op)
{
	return op == 0x28 ? KUS_READ : op == 0x2a ? KUS_WRITE : op == 0x35 ? KUS_SYNC : KUS_OTHER;
}

static inline unsigned
kus_size(uint32_t bytes)
{
	return bytes <= (4u << 10) ? 0 : bytes <= (16u << 10) ? 1 : bytes <= (64u << 10) ? 2 :
	       bytes <= (256u << 10) ? 3 : 4;
}

static inline void
kus_note_command(KebabUfsStats *s, uint8_t op, uint32_t bytes, int error, bool completed,
    uint64_t device, uint64_t whole, uint64_t begin)
{
	uint64_t none = 0;
	unsigned kind = kus_kind(op);
	(void)__atomic_compare_exchange_n(&s->first, &none, begin ? begin : 1, false,
	    __ATOMIC_RELAXED, __ATOMIC_RELAXED);
	if (error) {
		__atomic_fetch_add(&s->failed, 1, __ATOMIC_RELAXED);
	}
	if (completed) {
		kus_add(&s->device[kind], bytes, device);
	}
	kus_add(&s->whole[kind], bytes, whole);
	if (kind == KUS_READ) {
		__atomic_fetch_add(&s->read_sizes[kus_size(bytes)], 1, __ATOMIC_RELAXED);
	}
}

static inline void
kus_note_lock(KebabUfsStats *s, bool waited, uint64_t ticks)
{
	__atomic_fetch_add(&s->lock_taken, 1, __ATOMIC_RELAXED);
	if (waited) {
		kus_add(&s->lock_wait, 0, ticks);
	}
}

static inline void
kus_note_media(KebabUfsStats *s, bool write, uint64_t bytes, uint64_t lock_ticks, uint64_t call_ticks,
    bool xts, uint64_t xts_ticks, uint64_t ufs_ticks)
{
	kus_add(&s->media[write ? 1 : 0], bytes, call_ticks);
	kus_add(&s->media_lock, 0, lock_ticks);
	if (xts) {
		kus_add(&s->media_xts, bytes, xts_ticks);
	}
	kus_add(&s->media_ufs, bytes, ufs_ticks);
}

static inline void
kus_note_file(KebabUfsStats *s, unsigned slot, uint64_t bytes, uint64_t wait_ticks, uint64_t serve_ticks)
{
	if (slot >= KUS_FILES) {
		return;
	}
	kus_add(&s->file_wait[slot], 0, wait_ticks);
	kus_add(&s->file_serve[slot], bytes, serve_ticks);
}

#ifndef __cplusplus   /* the report is kebab_ufs.c's; the bridge only counts */

/* Every word read once, relaxed: the report's copy. */
static inline void
kus_snapshot(const KebabUfsStats *s, KebabUfsStats *out)
{
	const uint64_t *from = (const uint64_t *)(const void *)s;
	uint64_t *to = (uint64_t *)(void *)out;
	for (size_t i = 0; i < sizeof(*s) / sizeof(uint64_t); i++) {
		to[i] = __atomic_load_n(&from[i], __ATOMIC_RELAXED);
	}
}

/*
 * Line `which` of the report into out (at most len bytes, NUL-terminated); 0 past the last line.
 * ns converts ticks to nanoseconds; now is the report's tick. Figures: ms and us of time, MiB of bytes.
 */
static inline int
kus_line(const KebabUfsStats *s, unsigned which, uint64_t now, uint64_t (*ns)(uint64_t), char *out, size_t len)
{
	static const char *const kinds[KUS_KINDS] = { "read", "write", "sync", "other" };
	static const char *const files[KUS_FILES] = { "SystemOS", "AppOS" };
	typedef unsigned long long u;

	if (len == 0) {
		return 0;
	}
	out[0] = 0;
	if (which == 0) {
		uint64_t span = s->first && now > s->first ? now - s->first : 0, busy = 0, commands = 0, permille;
		for (unsigned k = 0; k < KUS_KINDS; k++) {
			busy += s->device[k].ticks;
			commands += s->whole[k].count;
		}
		permille = span ? (uint64_t)((unsigned __int128)busy * 1000 / span) : 0;
		(void)snprintf(out, len, "since the first command %llu s; device busy %llu ms (%llu.%llu%%); commands %llu, failed %llu",
		    (u)(ns(span) / 1000000000), (u)(ns(busy) / 1000000), (u)(permille / 10), (u)(permille % 10),
		    (u)commands, (u)s->failed);
		return 1;
	}
	if (which <= KUS_KINDS) {
		unsigned k = which - 1;
		const KebabUfsTally *d = &s->device[k], *w = &s->whole[k];
		(void)snprintf(out, len, "%s: %llu commands, %llu MiB; device %llu ms (longest %llu us); whole %llu ms (longest %llu us)",
		    kinds[k], (u)w->count, (u)(w->bytes >> 20), (u)(ns(d->ticks) / 1000000), (u)(ns(d->longest) / 1000),
		    (u)(ns(w->ticks) / 1000000), (u)(ns(w->longest) / 1000));
		return 1;
	}
	switch (which - KUS_KINDS) {
	case 1:
		(void)snprintf(out, len, "read sizes: 4K %llu, 16K %llu, 64K %llu, 256K %llu, more %llu",
		    (u)s->read_sizes[0], (u)s->read_sizes[1], (u)s->read_sizes[2], (u)s->read_sizes[3], (u)s->read_sizes[4]);
		return 1;
	case 2:
		(void)snprintf(out, len, "lock: taken %llu, waited %llu, %llu ms in all (longest %llu us)",
		    (u)s->lock_taken, (u)s->lock_wait.count, (u)(ns(s->lock_wait.ticks) / 1000000),
		    (u)(ns(s->lock_wait.longest) / 1000));
		return 1;
	case 3:
	case 4: {
		const KebabUfsTally *m = &s->media[which - KUS_KINDS - 3];
		(void)snprintf(out, len, "APFS %s: %llu requests, %llu MiB, %llu ms in the call (longest %llu us)",
		    which - KUS_KINDS == 3 ? "read" : "write", (u)m->count, (u)(m->bytes >> 20),
		    (u)(ns(m->ticks) / 1000000), (u)(ns(m->longest) / 1000));
		return 1;
	}
	case 5:
		(void)snprintf(out, len, "APFS bridge lock wait %llu ms (longest %llu us); XTS %llu requests, %llu MiB, %llu ms; UFS calls %llu ms",
		    (u)(ns(s->media_lock.ticks) / 1000000), (u)(ns(s->media_lock.longest) / 1000), (u)s->media_xts.count,
		    (u)(s->media_xts.bytes >> 20), (u)(ns(s->media_xts.ticks) / 1000000), (u)(ns(s->media_ufs.ticks) / 1000000));
		return 1;
	case 6:
	case 7: {
		unsigned f = which - KUS_KINDS - 6;
		const KebabUfsTally *q = &s->file_wait[f], *r = &s->file_serve[f];
		(void)snprintf(out, len, "%s file: %llu requests, %llu MiB; queued %llu ms (longest %llu us); read %llu ms (longest %llu us)",
		    files[f], (u)r->count, (u)(r->bytes >> 20), (u)(ns(q->ticks) / 1000000), (u)(ns(q->longest) / 1000),
		    (u)(ns(r->ticks) / 1000000), (u)(ns(r->longest) / 1000));
		return 1;
	}
	default:
		return 0;
	}
}

#endif /* !__cplusplus */

#endif /* _KEBAB_UFS_STATS_H_ */
