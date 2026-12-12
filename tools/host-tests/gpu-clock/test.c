/* kebab 0088 host test: the GMU's GPU levels (KHIPERF), the start votes (KHIDcvs) and /chosen's hios-gpu-level. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "KebabGmuHfiInitCore.h"

/* /chosen as the stand-in device tree has it: hios-gpu-level present or not, its bytes and size */
static int test_chosen = 1, test_has_level;
static uint8_t test_level[8];
static unsigned int test_level_size;
static int passes, fails;
#define CHECK(c, ...) do { if (c) passes++; else { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
    printf(__VA_ARGS__); printf("\n"); } } while (0)

int SecureDTLookupEntry(DTEntry from, const char *path, DTEntry *found)
{
	if (from || strcmp(path, "/chosen") || !test_chosen) return kError;
	*found = &test_chosen;
	return kSuccess;
}

int SecureDTGetProperty(DTEntry entry, const char *name, void const **value, unsigned int *size)
{
	if (entry != &test_chosen || strcmp(name, "hios-gpu-level") || !test_has_level) return kError;
	*value = test_level;
	*size = test_level_size;
	return kSuccess;
}

static void set_level(int has, uint32_t value, unsigned int size)
{
	test_has_level = has;
	memset(test_level, 0, sizeof test_level);
	memcpy(test_level, &value, sizeof value);
	test_level_size = size;
}

/* The command DB's ARC levels as KebabGmuHfiInitMetadataCheck() holds them: two 16-bit levels a word, low
 * half first (cmd_db_read_aux_data()'s bytes) */
static void lists(uint16_t out[3][16], unsigned count[3])
{
#include "metadata.inc"
	(void)address;
	for (unsigned r = 0; r < 3; r++) {
		count[r] = 0;
		for (unsigned w = 0; w < 8; w++) {
			out[r][2 * w] = (uint16_t)(aux[r][w] & 0xffff);
			out[r][2 * w + 1] = (uint16_t)(aux[r][w] >> 16);
		}
		count[r] = 16;
	}
}

/* Linux's a6xx_gmu_rpmh_arc_votes_init() for one RPMh level */
static uint32_t linux_vote(const uint16_t *pri, unsigned pri_count, const uint16_t *sec, unsigned sec_count,
    unsigned level)
{
	unsigned pindex = 0, sindex = 0, j;
	for (j = 0; j < pri_count; j++) {
		if (pri[j] >= level) {
			pindex = j;
			break;
		}
	}
	if (j == pri_count) pindex = pri_count - 1;
	for (j = 0; j < sec_count; j++) {
		if (sec[j] >= level) {
			sindex = j;
			break;
		} else if (sec[j]) {
			sindex = j;
		}
	}
	return ((uint32_t)(pri[pindex] & 0xffff) << 16) | (sindex << 8) | pindex;
}

int main(void)
{
	uint16_t db[3][16];
	unsigned count[3];
	lists(db, count);
	static const uint16_t gfx[11] = {0, 48, 64, 128, 144, 192, 224, 256, 320, 384, 416};
	static const uint16_t cx[9] = {0, 16, 64, 128, 192, 256, 320, 384, 416};
	static const uint16_t mx[9] = {0, 16, 128, 192, 224, 256, 320, 384, 416};
	CHECK(!memcmp(db[0], gfx, sizeof gfx) && !db[0][11], "resource 0 (0x30050) is gfx.lvl");
	CHECK(!memcmp(db[1], cx, sizeof cx) && !db[1][9], "resource 1 (0x30000) is cx.lvl");
	CHECK(!memcmp(db[2], mx, sizeof mx) && !db[2][9], "resource 2 (0x30010) is mx.lvl");

	/* The table: header, counts, the off level, six GPU levels, nothing past them, the GMU's two */
	static const uint32_t khz[7] = {0, 305000, 400000, 441600, 490000, 525000, 587000};
	static const unsigned rpmh[7] = {0, 64, 128, 144, 192, 224, 256};
	CHECK(KHIPERF[0] == 0x00003b04u && (KHIPERF[0] >> 8) == 59 && (KHIPERF[0] & 0xff) == 4, "header %08x", KHIPERF[0]);
	CHECK(KHIPERF[1] == KHI_GPU_LEVELS && KHI_GPU_LEVELS == 7 && KHIPERF[2] == 2, "counts %u %u", KHIPERF[1], KHIPERF[2]);
	for (unsigned l = 0; l < 16; l++) {
		const uint32_t *g = &KHIPERF[3 + 3 * l];
		if (l < KHI_GPU_LEVELS) {
			uint32_t want = linux_vote(db[0], count[0], db[2], count[2], rpmh[l]);
			CHECK(g[0] == want, "level %u vote %08x, Linux's %08x", l, g[0], want);
			CHECK(g[1] == 0xffffffffu, "level %u: no ACD", l);
			CHECK(g[2] == khz[l] && KHIGpuKhz(l) == khz[l], "level %u: %u kHz", l, g[2]);
		} else {
			CHECK(!g[0] && !g[1] && !g[2], "level %u empty", l);
		}
	}
	CHECK(KHIPERF[3 + 3 * 1] == 0x00400202u, "level 1 is the word sent before 0088");
	CHECK(KHIPERF[3 + 3 * 6] == 0x01000507u, "587 MHz's vote");
	CHECK(KHIGpuKhz(7) == 0 && KHIGpuKhz(0xffffffffu) == 0, "no clock past the table");
	/* The GMU's own levels: 200 MHz's vote, Linux's from cx.lvl and mx.lvl at level 64 */
	CHECK(!KHIPERF[51] && !KHIPERF[52] && KHIPERF[53] == linux_vote(db[1], count[1], db[2], count[2], 64) &&
	    KHIPERF[54] == 200000 && !KHIPERF[55] && !KHIPERF[56] && !KHIPERF[57] && !KHIPERF[58], "the GMU's levels");

	/* The start votes */
	for (uint32_t l = 0; l < 12; l++) {
		const uint32_t *d = KHIDcvs(l);
		uint32_t want = l >= 1 && l < KHI_GPU_LEVELS ? l : 1;
		CHECK(d[0] == KHIDCVS[0] && d[1] == KHIDCVS[1] && d[3] == KHIDCVS[3] && d[2] == want,
		    "KHIDcvs(%u) asks %u", l, d[2]);
	}
	CHECK(KHIDcvs(0xffffffffu)[2] == 1, "a huge level asks 305 MHz");
	CHECK(!memcmp(KHIDcvs(1), KHIDCVS, sizeof KHIDCVS), "level 1's vote is the one sent before 0088");
	KebabGmuHfiInitContext c;
	memset(&c, 0, sizeof c);
	CHECK(!memcmp(KHIDcvs(c.gpu_level), KHIDCVS, sizeof KHIDCVS), "a zeroed context asks 305 MHz");

	/* /chosen's hios-gpu-level */
	static const struct { int chosen, has; uint32_t value; unsigned int size; uint32_t level; } cases[] = {
		{1, 0, 0, 0, 1}, {0, 1, 6, 4, 1}, {1, 1, 6, 4, 6}, {1, 1, 3, 4, 3}, {1, 1, 2, 8, 2}, {1, 1, 6, 3, 1},
		{1, 1, 6, 0, 1}, {1, 1, 0, 4, 1}, {1, 1, 7, 4, 1}, {1, 1, 0xffffffffu, 4, 1}, {1, 1, 0x00000106u, 4, 1},
	};
	for (unsigned n = 0; n < sizeof cases / sizeof cases[0]; n++) {
		test_chosen = cases[n].chosen;
		set_level(cases[n].has, cases[n].value, cases[n].size);
		uint32_t l = KebabGpuLevel();
		CHECK(l == cases[n].level, "case %u (chosen %d, property %d, value %u, %u bytes): level %u", n,
		    cases[n].chosen, cases[n].has, cases[n].value, cases[n].size, l);
	}
	test_chosen = 1;
	set_level(1, 6, 4);
	CHECK(KHIDcvs(KebabGpuLevel())[2] == 6 && KHIGpuKhz(KebabGpuLevel()) == 587000, "the run's property: 587 MHz");

	printf("total: %d passed, %d failed\n", passes, fails);
	return fails != 0;
}
