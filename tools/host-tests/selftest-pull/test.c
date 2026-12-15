/*
 * kebab 0102 host test (0101's, with the self-test output's name). Built by build.sh with two pieces taken from the patched kernel tree:
 *   pull.inc: kebab_log_pull.c's roots, profile_path() and the request statics, and its request parser
 *             (number(), kebab_log_pull_arm()), as they are;
 *   KebabGpuAccelOpens.h, as it is (it needs only stdint.h).
 */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "pull.inc"
#include "KebabGpuAccelOpens.h"

static int failures, requests;

static void
expect(const char *line, int accepted)
{
	requests++;
	kebab_log_pull_arm(line, (uint32_t)strlen(line));
	const char *nl = strchr(line, '\n');
	int ok;
	if (accepted) {
		const char *path = strchr(strchr(line, ' ') + 1, ' ') + 1;
		ok = asked_wrong == NULL && nl != NULL && strlen(asked_path) == (size_t)(nl - path) &&
		    memcmp(asked_path, path, (size_t)(nl - path)) == 0;
	} else {
		ok = asked_wrong != NULL && asked_path[0] == 0;
	}
	if (!ok) {
		printf("FAIL %s: %.*s (%s)\n", accepted ? "should send" : "should refuse",
		    (int)(nl ? nl - line : (long)strlen(line)), line, asked_wrong ? asked_wrong : "accepted");
		failures++;
	}
}

static struct kga_opens o;

static void
send_table(uint32_t rows, int32_t pid)
{
	for (uint32_t r = 0; r < rows; r++) {
		char text[KGA_TABLE_CHARS + 1];
		memset(text, 'a' + (int)(r % 26), KGA_TABLE_CHARS);
		snprintf(text, 5, "R%03u", r);   /* "R000" and its NUL at [4], which the space replaces */
		text[4] = ' ';
		text[KGA_TABLE_CHARS] = 0;
		if (!KGATable(&o, KGA_TABLE_ROW | r, pid, r)) {
			printf("row %u refused\n", r);
		}
		for (uint32_t i = 0; i < KGA_TABLE_CHARS; i += 2) {
			uint32_t a = (uint32_t)text[i] & 0x7f, b = (uint32_t)text[i + 1] & 0x7f;
			KGATable(&o, KGA_TABLE_PAIR | (a << 7) | b, pid, r);
		}
	}
}

int
main(void)
{
	/* the two folders, as before */
	expect("0 0 /private/var/db/diagnostics/Persist/0000000000000127.tracev3\n", 1);
	expect("0 4096 /private/var/db/uuidtext/AB/0123456789ABCDEF0123456789ABCD\n", 1);
	expect("0 0 /private/var/db/diagnosticsX/a\n", 0);
	expect("0 0 /private/var/db/diagnostics/\n", 0);
	/* the sampler's file */
	expect("0 0 /private/var/mobile/Library/Caches/m2v-houji-backboardd/cpu-profile.log\n", 1);
	expect("12 34 /private/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/C/m2v/cpu-profile.log\n", 1);
	expect("0 0 /private/var/m2v/cpu-profile.log\n", 1);
	expect("0 0 /private/var/m2v-houji-backboardd/cpu-profile.log\n", 1);
	expect("0 0 /private/var/cpu-profile.log\n", 0);
	expect("0 0 /private/var/xm2v/cpu-profile.log\n", 0);
	expect("0 0 /private/var/m2vx/cpu-profile.log\n", 0);
	expect("0 0 /private/var/a/m2v-houji-backboardd2/cpu-profile.log\n", 0);
	expect("0 0 /private/var/m2v/cpu-profile.logx\n", 0);
	expect("0 0 /private/var/m2v/cpu-profile.log.bak\n", 0);
	expect("0 0 /private/var/m2v/xcpu-profile.log\n", 0);
	expect("0 0 /private/var/m2v/initialization.log\n", 0);
	expect("0 0 /private/vax/m2v/cpu-profile.log\n", 0);
	expect("0 0 /private/varm2v/cpu-profile.log\n", 0);
	expect("0 0 /tmp/m2v/cpu-profile.log\n", 0);
	expect("0 0 private/var/m2v/cpu-profile.log\n", 0);
	expect("0 0 /var/mobile/m2v/cpu-profile.log\n", 0);
	expect("0 0 /private/var/a/../m2v/cpu-profile.log\n", 0);
	expect("0 0 /private/var//m2v/cpu-profile.log\n", 0);
	expect("0 0 /private/var/a b/m2v/cpu-profile.log\n", 0);
	expect("0 0 /private/var/mobile/m2v-houji-backboardd/cpu-profile.log", 0);   /* no end of line */
	expect("0 /private/var/m2v/cpu-profile.log\n", 0);
	expect("x 0 /private/var/m2v/cpu-profile.log\n", 0);
	/* kebab 0101: the pipeline journal, from the same folders */
	expect("0 0 /private/var/mobile/Library/Caches/com.apple.backboardd/m2v/pipelines.log\n", 1);
	expect("12 34 /private/var/mobile/Library/Caches/m2v-houji-backboardd/pipelines.log\n", 1);
	expect("0 0 /private/var/m2v/pipelines.log\n", 1);
	expect("0 0 /private/var/m2v-houji-backboardd/pipelines.log\n", 1);
	expect("0 0 /private/var/pipelines.log\n", 0);
	expect("0 0 /private/var/xm2v/pipelines.log\n", 0);
	expect("0 0 /private/var/m2vx/pipelines.log\n", 0);
	expect("0 0 /private/var/a/m2v-houji-backboardd2/pipelines.log\n", 0);
	expect("0 0 /private/var/m2v/pipelines.logx\n", 0);
	expect("0 0 /private/var/m2v/pipelines.log.bak\n", 0);
	expect("0 0 /private/var/m2v/xpipelines.log\n", 0);
	expect("0 0 /private/var/m2v/pipeline.log\n", 0);
	expect("0 0 /private/var/m2v/pipelines.lo\n", 0);
	expect("0 0 /private/var/m2v/pipelines.log/\n", 0);
	expect("0 0 /tmp/m2v/pipelines.log\n", 0);
	expect("0 0 /var/mobile/Library/Caches/com.apple.backboardd/m2v/pipelines.log\n", 0);
	expect("0 0 /private/var/a/../m2v/pipelines.log\n", 0);
	expect("0 0 /private/var//m2v/pipelines.log\n", 0);
	expect("0 0 /private/vax/m2v/pipelines.log\n", 0);
	/* kebab 0102: hj-0025's self-test output, from the same folders */
	expect("0 0 /private/var/mobile/Library/Caches/com.apple.backboardd/m2v/selftest.bin\n", 1);
	expect("4096 0 /private/var/mobile/Library/Caches/m2v-houji-backboardd/selftest.bin\n", 1);
	expect("0 0 /private/var/m2v/selftest.bin\n", 1);
	expect("0 0 /private/var/m2v-houji-backboardd/selftest.bin\n", 1);
	expect("0 0 /private/var/selftest.bin\n", 0);
	expect("0 0 /private/var/xm2v/selftest.bin\n", 0);
	expect("0 0 /private/var/m2vx/selftest.bin\n", 0);
	expect("0 0 /private/var/a/m2v-houji-backboardd2/selftest.bin\n", 0);
	expect("0 0 /private/var/m2v/selftest.binx\n", 0);
	expect("0 0 /private/var/m2v/selftest.bin.bak\n", 0);
	expect("0 0 /private/var/m2v/xselftest.bin\n", 0);
	expect("0 0 /private/var/m2v/selftest.bi\n", 0);
	expect("0 0 /private/var/m2v/self-test.bin\n", 0);
	expect("0 0 /private/var/m2v/selftest.bin/\n", 0);
	expect("0 0 /private/var/m2v/selftest.pack\n", 0);
	expect("0 0 /tmp/m2v/selftest.bin\n", 0);
	expect("0 0 /var/mobile/Library/Caches/com.apple.backboardd/m2v/selftest.bin\n", 0);
	expect("0 0 /private/var/a/../m2v/selftest.bin\n", 0);
	expect("0 0 /private/var//m2v/selftest.bin\n", 0);
	expect("0 0 /private/vax/m2v/selftest.bin\n", 0);
	expect("0 0 /private/var/mobile/m2v/selftest.bin", 0);   /* no end of line */
	/* the length limit: 159 characters are taken, 160 not */
	{
		char line[256], mid[200];
		const char *head = "/private/var/", *tail = "/m2v/cpu-profile.log";
		size_t fill = 159 - strlen(head) - strlen(tail);
		memset(mid, 'q', fill);
		mid[fill] = 0;
		snprintf(line, sizeof line, "0 0 %s%s%s\n", head, mid, tail);
		expect(line, 1);
		snprintf(line, sizeof line, "0 0 %sq%s%s\n", head, mid, tail);
		expect(line, 0);
	}
	{
		char line[256], mid[200];
		const char *head = "/private/var/", *tail = "/m2v-houji-backboardd/pipelines.log";
		size_t fill = 159 - strlen(head) - strlen(tail);
		memset(mid, 'q', fill);
		mid[fill] = 0;
		snprintf(line, sizeof line, "0 0 %s%s%s\n", head, mid, tail);
		expect(line, 1);
		snprintf(line, sizeof line, "0 0 %sq%s%s\n", head, mid, tail);
		expect(line, 0);
	}

	{
		char line[256], mid[200];
		const char *head = "/private/var/", *tail = "/m2v-houji-backboardd/selftest.bin";
		size_t fill = 159 - strlen(head) - strlen(tail);
		memset(mid, 'q', fill);
		mid[fill] = 0;
		snprintf(line, sizeof line, "0 0 %s%s%s\n", head, mid, tail);
		expect(line, 1);
		snprintf(line, sizeof line, "0 0 %sq%s%s\n", head, mid, tail);
		expect(line, 0);
	}

	/* the telemetry table: 64 rows of 90 characters, kept whole; a 65th row is a stray */
	assert(KGA_TABLE_ROWS == 64);
	send_table(64, 57);
	if (KGATable(&o, KGA_TABLE_ROW | 64, 57, 99) != 0 || o.table_stray != 1) {
		printf("FAIL row 64 was not a stray\n");
		failures++;
	}
	KGATable(&o, KGA_TABLE_ROW | 0, 57, 100);   /* the next table: the last one is finished */
	if (o.tables != 1 || o.table_done.rows != 64 || o.table_cut != 0) {
		printf("FAIL table: finished %llu, rows %u, cut %llu\n", (unsigned long long)o.tables, o.table_done.rows,
		    (unsigned long long)o.table_cut);
		failures++;
	}
	for (uint32_t r = 0; r < 64 && o.table_done.rows == 64; r++) {
		char head[8];
		snprintf(head, sizeof head, "R%03u ", r);
		if (o.table_done.chars[r] != KGA_TABLE_CHARS || memcmp(o.table_done.text[r], head, 5) != 0 ||
		    o.table_done.text[r][KGA_TABLE_CHARS - 1] != 'a' + (int)(r % 26)) {
			printf("FAIL row %u: %u chars, %.12s\n", r, o.table_done.chars[r], o.table_done.text[r]);
			failures++;
		}
	}
	if (failures) {
		printf("%d failed\n", failures);
		return 1;
	}
	printf("selftest pull: %d requests and a 64-row table passed\n", requests);
	return 0;
}
