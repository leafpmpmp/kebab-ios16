/* Host test of kebab 0089's counters (tools/kebab_ufs_stats.h): see build.sh. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

#include "kebab_ufs_stats.h"

KebabUfsStats kebab_ufs_counters;

static int failures, checks;

#define CHECK(cond) do { checks++; if (!(cond)) { failures++; fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); } } while (0)

static void
check_line(const KebabUfsStats *s, unsigned which, uint64_t now, uint64_t (*ns)(uint64_t), const char *want)
{
	char line[256];
	checks++;
	if (!kus_line(s, which, now, ns, line, sizeof(line)) || strcmp(line, want) != 0) {
		failures++;
		fprintf(stderr, "FAIL line %u:\n  got  \"%s\"\n  want \"%s\"\n", which, line, want);
	}
}

/* One tick is one microsecond here, so the lines' figures are easy to read. */
static uint64_t
ns_us(uint64_t ticks)
{
	return ticks * 1000;
}

/* The phone's timebase: 19.2 MHz, so 625/12 ns a tick (what xnu's absolutetime_to_nanoseconds does there). */
static uint64_t
ns_phone(uint64_t ticks)
{
	return (uint64_t)((unsigned __int128)ticks * 625 / 12);
}

static void
test_commands(void)
{
	KebabUfsStats s;
	memset(&s, 0, sizeof(s));
	/* Read sizes at each bucket's edges. */
	static const uint32_t sizes[] = { 4096, 4100, 16384, 16388, 65536, 65540, 262144, 262148, 1u << 20 };
	for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++) {
		kus_note_command(&s, 0x28, sizes[i], 0, true, 100 + i, 200 + i, 5000 + i);
	}
	CHECK(s.first == 5000);
	CHECK(s.read_sizes[0] == 1 && s.read_sizes[1] == 2 && s.read_sizes[2] == 2 && s.read_sizes[3] == 2 && s.read_sizes[4] == 2);
	CHECK(s.device[KUS_READ].count == 9 && s.whole[KUS_READ].count == 9);
	CHECK(s.device[KUS_READ].ticks == 9 * 100 + 36 && s.device[KUS_READ].longest == 108);
	CHECK(s.whole[KUS_READ].ticks == 9 * 200 + 36 && s.whole[KUS_READ].longest == 208);
	uint64_t bytes = 0;
	for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++) {
		bytes += sizes[i];
	}
	CHECK(s.device[KUS_READ].bytes == bytes && s.whole[KUS_READ].bytes == bytes);

	/* The other kinds; a command that never completed has no device time; errors are counted. */
	kus_note_command(&s, 0x2a, 8192, 0, true, 300, 350, 1);
	kus_note_command(&s, 0x35, 0, 0, true, 40000, 40010, 1);
	kus_note_command(&s, 0x00, 0, 35 /* EAGAIN on Darwin */, true, 20, 25, 1);
	kus_note_command(&s, 0x25, 8, 0, true, 30, 35, 1);
	kus_note_command(&s, 0x1b, 0, 0, true, 10, 12, 1);
	kus_note_command(&s, 0x28, 4096, 5, false, 0, 7, 1);       /* failed before completion */
	CHECK(s.first == 5000);
	CHECK(s.device[KUS_WRITE].count == 1 && s.device[KUS_WRITE].bytes == 8192 && s.device[KUS_WRITE].ticks == 300);
	CHECK(s.device[KUS_SYNC].count == 1 && s.device[KUS_SYNC].longest == 40000 && s.whole[KUS_SYNC].ticks == 40010);
	CHECK(s.device[KUS_OTHER].count == 3 && s.device[KUS_OTHER].bytes == 8 && s.device[KUS_OTHER].ticks == 60);
	CHECK(s.whole[KUS_OTHER].count == 3 && s.whole[KUS_OTHER].longest == 35);
	CHECK(s.device[KUS_READ].count == 9 && s.whole[KUS_READ].count == 10 && s.whole[KUS_READ].bytes == bytes + 4096);
	CHECK(s.read_sizes[0] == 2);
	CHECK(s.failed == 2);

	/* The first command's tick, never 0 even when the clock read 0. */
	KebabUfsStats z;
	memset(&z, 0, sizeof(z));
	kus_note_command(&z, 0x00, 0, 0, true, 1, 1, 0);
	CHECK(z.first == 1);
	kus_note_command(&z, 0x00, 0, 0, true, 1, 1, 77);
	CHECK(z.first == 1);
}

static void
test_lock_media_files(void)
{
	KebabUfsStats s;
	memset(&s, 0, sizeof(s));
	kus_note_lock(&s, false, 0);
	kus_note_lock(&s, false, 999);
	kus_note_lock(&s, true, 40);
	kus_note_lock(&s, true, 60);
	CHECK(s.lock_taken == 4 && s.lock_wait.count == 2 && s.lock_wait.ticks == 100 && s.lock_wait.longest == 60);

	kus_note_media(&s, false, 65536, 10, 500, true, 200, 250);
	kus_note_media(&s, false, 4096, 0, 100, false, 0, 90);
	kus_note_media(&s, true, 8192, 30, 700, true, 120, 400);
	CHECK(s.media[0].count == 2 && s.media[0].bytes == 69632 && s.media[0].ticks == 600 && s.media[0].longest == 500);
	CHECK(s.media[1].count == 1 && s.media[1].bytes == 8192 && s.media[1].ticks == 700);
	CHECK(s.media_lock.count == 3 && s.media_lock.ticks == 40 && s.media_lock.longest == 30 && s.media_lock.bytes == 0);
	CHECK(s.media_xts.count == 2 && s.media_xts.bytes == 73728 && s.media_xts.ticks == 320 && s.media_xts.longest == 200);
	CHECK(s.media_ufs.count == 3 && s.media_ufs.bytes == 77824 && s.media_ufs.ticks == 740 && s.media_ufs.longest == 400);

	kus_note_file(&s, 0, 65536, 5, 50);
	kus_note_file(&s, 0, 65536, 15, 40);
	kus_note_file(&s, 1, 4096, 1, 2);
	KebabUfsStats before = s;
	kus_note_file(&s, 2, 4096, 1, 2);                         /* no such slot: nothing changes */
	kus_note_file(&s, 0xffffffffu, 4096, 1, 2);
	CHECK(memcmp(&before, &s, sizeof(s)) == 0);
	CHECK(s.file_wait[0].count == 2 && s.file_wait[0].ticks == 20 && s.file_wait[0].longest == 15 && s.file_wait[0].bytes == 0);
	CHECK(s.file_serve[0].count == 2 && s.file_serve[0].bytes == 131072 && s.file_serve[0].ticks == 90 && s.file_serve[0].longest == 50);
	CHECK(s.file_wait[1].count == 1 && s.file_serve[1].bytes == 4096 && s.file_serve[1].ticks == 2);

	KebabUfsStats copy;
	memset(&copy, 0xa5, sizeof(copy));
	kus_snapshot(&s, &copy);
	CHECK(memcmp(&copy, &s, sizeof(s)) == 0);
}

static void
test_lines(void)
{
	KebabUfsStats s;
	memset(&s, 0, sizeof(s));
	s.first = 1000;
	s.failed = 2;
	s.device[KUS_READ] = (KebabUfsTally){ 30, 300u << 20, 9000000, 12345 };
	s.whole[KUS_READ] = (KebabUfsTally){ 31, 301u << 20, 9500000, 13000 };
	s.device[KUS_WRITE] = (KebabUfsTally){ 4, 8u << 20, 2000000, 600000 };
	s.whole[KUS_WRITE] = (KebabUfsTally){ 4, 8u << 20, 2100000, 610000 };
	s.device[KUS_SYNC] = (KebabUfsTally){ 2, 0, 300000, 200000 };
	s.whole[KUS_SYNC] = (KebabUfsTally){ 2, 0, 300100, 200050 };
	s.whole[KUS_OTHER] = (KebabUfsTally){ 3, 8, 90, 50 };
	s.read_sizes[0] = 20;
	s.read_sizes[4] = 11;
	s.lock_taken = 50;
	s.lock_wait = (KebabUfsTally){ 7, 0, 3500, 2000 };
	s.media[0] = (KebabUfsTally){ 25, 200u << 20, 12000000, 900000 };
	s.media[1] = (KebabUfsTally){ 4, 8u << 20, 2500000, 650000 };
	s.media_lock = (KebabUfsTally){ 29, 0, 4000000, 800000 };
	s.media_xts = (KebabUfsTally){ 10, 40u << 20, 1500000, 300000 };
	s.media_ufs = (KebabUfsTally){ 29, 208u << 20, 9800000, 600000 };
	s.file_wait[0] = (KebabUfsTally){ 6, 0, 700000, 400000 };
	s.file_serve[0] = (KebabUfsTally){ 6, 3u << 20, 1600000, 500000 };
	s.file_serve[1] = (KebabUfsTally){ 1, 65536, 3000, 3000 };
	s.file_wait[1] = (KebabUfsTally){ 1, 0, 5, 5 };
	uint64_t now = 1000 + 100000000;                          /* 100 s after the first command */
	check_line(&s, 0, now, ns_us, "since the first command 100 s; device busy 11300 ms (11.3%); commands 40, failed 2");
	check_line(&s, 1, now, ns_us, "read: 31 commands, 301 MiB; device 9000 ms (longest 12345 us); whole 9500 ms (longest 13000 us)");
	check_line(&s, 2, now, ns_us, "write: 4 commands, 8 MiB; device 2000 ms (longest 600000 us); whole 2100 ms (longest 610000 us)");
	check_line(&s, 3, now, ns_us, "sync: 2 commands, 0 MiB; device 300 ms (longest 200000 us); whole 300 ms (longest 200050 us)");
	check_line(&s, 4, now, ns_us, "other: 3 commands, 0 MiB; device 0 ms (longest 0 us); whole 0 ms (longest 50 us)");
	check_line(&s, 5, now, ns_us, "read sizes: 4K 20, 16K 0, 64K 0, 256K 0, more 11");
	check_line(&s, 6, now, ns_us, "lock: taken 50, waited 7, 3 ms in all (longest 2000 us)");
	check_line(&s, 7, now, ns_us, "APFS read: 25 requests, 200 MiB, 12000 ms in the call (longest 900000 us)");
	check_line(&s, 8, now, ns_us, "APFS write: 4 requests, 8 MiB, 2500 ms in the call (longest 650000 us)");
	check_line(&s, 9, now, ns_us, "APFS bridge lock wait 4000 ms (longest 800000 us); XTS 10 requests, 40 MiB, 1500 ms; UFS calls 9800 ms");
	check_line(&s, 10, now, ns_us, "SystemOS file: 6 requests, 3 MiB; queued 700 ms (longest 400000 us); read 1600 ms (longest 500000 us)");
	check_line(&s, 11, now, ns_us, "AppOS file: 1 requests, 0 MiB; queued 0 ms (longest 5 us); read 3 ms (longest 3000 us)");
	char line[256] = "x";
	CHECK(kus_line(&s, 12, now, ns_us, line, sizeof(line)) == 0 && line[0] == 0);
	CHECK(kus_line(&s, 1000, now, ns_us, line, sizeof(line)) == 0);

	/* The phone's clock: 19.2 MHz. 1,920,000,000 ticks are 100 s; a busy third. */
	KebabUfsStats p;
	memset(&p, 0, sizeof(p));
	p.first = 19200;
	p.device[KUS_READ].ticks = 640000000;
	p.whole[KUS_READ].count = 1;
	check_line(&p, 0, 19200 + 1920000000ull, ns_phone, "since the first command 100 s; device busy 33333 ms (33.3%); commands 1, failed 0");

	/* Figures past 2^64 / 1000 ticks (about 30 years at 19.2 MHz): the share is still right. */
	memset(&p, 0, sizeof(p));
	p.first = 1;
	p.device[KUS_SYNC].ticks = 100000000000000000ull;
	check_line(&p, 0, 1 + 200000000000000000ull, ns_phone, "since the first command 10416666666 s; device busy 5208333333333 ms (50.0%); commands 0, failed 0");

	/* No command yet, and a clock behind the first command: no span, no share. */
	memset(&p, 0, sizeof(p));
	check_line(&p, 0, 123456, ns_us, "since the first command 0 s; device busy 0 ms (0.0%); commands 0, failed 0");
	p.first = 500;
	p.device[KUS_WRITE].ticks = 100;
	check_line(&p, 0, 400, ns_us, "since the first command 0 s; device busy 0 ms (0.0%); commands 0, failed 0");

	/* Every field at its largest: no overflow (UBSan), every line ends inside the buffer. */
	memset(&p, 0xff, sizeof(p));
	p.first = 1;
	for (unsigned i = 0; i < 12; i++) {
		char big[256];
		memset(big, 'z', sizeof(big));
		CHECK(kus_line(&p, i, UINT64_MAX, ns_phone, big, sizeof(big)) == 1);
		CHECK(memchr(big, 0, sizeof(big)) != NULL);
	}
	/* Short buffers are cut, never overrun (ASan). */
	for (size_t len = 0; len < 12; len++) {
		char *small = malloc(len ? len : 1);
		CHECK(small != NULL);
		int more = kus_line(&s, 9, now, ns_us, small, len);
		CHECK(more == (len ? 1 : 0));
		if (len) {
			CHECK(strlen(small) == len - 1);
		}
		free(small);
	}
	/* The phone's longest real line fits the 256-byte buffer with room for the prefix. */
	size_t longest = 0;
	memset(&p, 0, sizeof(p));
	p.first = 1;
	p.failed = 99999;
	for (unsigned k = 0; k < KUS_KINDS; k++) {
		p.device[k] = (KebabUfsTally){ 99999999, 999999ull << 20, 1920000000ull * 86400, 1920000000ull * 60 };
		p.whole[k] = p.device[k];
	}
	for (unsigned k = 0; k < KUS_SIZES; k++) {
		p.read_sizes[k] = 99999999;
	}
	p.lock_taken = 999999999;
	p.lock_wait = p.device[0];
	p.media[0] = p.media[1] = p.media_lock = p.media_xts = p.media_ufs = p.device[0];
	p.file_wait[0] = p.file_wait[1] = p.file_serve[0] = p.file_serve[1] = p.device[0];
	for (unsigned i = 0; i < 12; i++) {
		char big[256];
		CHECK(kus_line(&p, i, 1 + 1920000000ull * 86400, ns_phone, big, sizeof(big)) == 1);
		if (strlen(big) > longest) {
			longest = strlen(big);
		}
	}
	printf("longest line at a day's worst figures: %zu characters (+ \"KEBAB UFSSTAT: \")\n", longest);
	CHECK(longest + strlen("KEBAB UFSSTAT: ") < 200);
}

/* Many threads at once: the relaxed atomics lose nothing, and the longest is the largest. */
enum { THREADS = 8, EACH = 200000 };

static void *
hammer(void *arg)
{
	uint64_t id = (uint64_t)(uintptr_t)arg;
	for (uint64_t i = 0; i < EACH; i++) {
		uint64_t ticks = (i * 7919 + id * 104729) % 1000003;
		kus_note_command(&kebab_ufs_counters, (uint8_t)(i % 3 == 0 ? 0x28 : 0x2a), 4096, 0, true, ticks, ticks + 1, 10 + id);
		kus_note_lock(&kebab_ufs_counters, i % 2 == 0, ticks);
		kus_note_media(&kebab_ufs_counters, i % 2 == 1, 4096, ticks, ticks, i % 4 == 0, ticks, ticks);
		kus_note_file(&kebab_ufs_counters, (unsigned)(i % 3), 4096, ticks, ticks);
	}
	return NULL;
}

static void
test_threads(void)
{
	pthread_t t[THREADS];
	uint64_t largest = 0, sum = 0, read = 0, one = 0;
	memset(&kebab_ufs_counters, 0, sizeof(kebab_ufs_counters));
	for (uint64_t id = 0; id < THREADS; id++) {
		for (uint64_t i = 0; i < EACH; i++) {
			uint64_t ticks = (i * 7919 + id * 104729) % 1000003;
			largest = ticks > largest ? ticks : largest;
			sum += ticks;
			read += i % 3 == 0;
			one += i % 3 == 1;
		}
	}
	for (uintptr_t id = 0; id < THREADS; id++) {
		CHECK(pthread_create(&t[id], NULL, hammer, (void *)id) == 0);
	}
	for (unsigned id = 0; id < THREADS; id++) {
		CHECK(pthread_join(t[id], NULL) == 0);
	}
	KebabUfsStats s;
	kus_snapshot(&kebab_ufs_counters, &s);
	uint64_t all = (uint64_t)THREADS * EACH;
	CHECK(s.device[KUS_READ].count == read && s.device[KUS_WRITE].count == all - read);
	CHECK(s.device[KUS_READ].ticks + s.device[KUS_WRITE].ticks == sum);
	CHECK(s.whole[KUS_READ].ticks + s.whole[KUS_WRITE].ticks == sum + all);
	CHECK((s.device[KUS_READ].longest > s.device[KUS_WRITE].longest ? s.device[KUS_READ].longest : s.device[KUS_WRITE].longest) == largest);
	CHECK(s.read_sizes[0] == read);
	CHECK(s.first >= 10 && s.first < 10 + THREADS);
	CHECK(s.lock_taken == all && s.lock_wait.count == all / 2);
	CHECK(s.media[0].count + s.media[1].count == all && s.media_lock.ticks == sum && s.media_lock.longest == largest);
	CHECK(s.media_xts.count == all / 4 && s.media_ufs.bytes == all * 4096);
	CHECK(s.file_serve[0].count == read && s.file_serve[1].count == one && s.file_wait[1].count == one);
	CHECK(s.file_wait[0].longest <= largest && s.file_serve[1].bytes == s.file_serve[1].count * 4096);
}

int
main(void)
{
	test_commands();
	test_lock_media_files();
	test_lines();
	test_threads();
	printf("%d checks, %d failed\n", checks, failures);
	return failures ? 1 : 0;
}
