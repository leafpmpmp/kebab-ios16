/* kebab 0100 host test: KebabFramebufferColour.h on synthetic panels, read as the kernel reads them (row by row
 * through a row pitch wider than the panel). Exit status 0 only if every check passes. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "KebabFramebufferColour.h"

static int failures, checks;

#define CHECK(cond, ...) do { checks++; if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
	printf(__VA_ARGS__); printf("\n"); } } while (0)

enum { W = 60, H = 120, PITCH_WORDS = 64 };   /* 4 words of padding a row */
static uint32_t panel[H * PITCH_WORDS];

static uint32_t rgb(uint32_t r, uint32_t g, uint32_t b) { return 0xff000000u | r << 16 | g << 8 | b; }

/* every panel pixel `v`, every padding word `pad` */
static void fill(uint32_t v, uint32_t pad)
{
	for (int y = 0; y < H; y++)
		for (int x = 0; x < PITCH_WORDS; x++)
			panel[y * PITCH_WORDS + x] = x < W ? v : pad;
}

/* the kernel's loop: every panel row, through the pitch */
static void measure(struct kfc_stats *st)
{
	memset(st, 0, sizeof(*st));
	for (uint32_t y = 0; y < H; y++)
		kfc_row(st, (const volatile uint32_t *)((const uint8_t *)panel + (uint64_t)y * PITCH_WORDS * 4), y, W, H);
}

static void text_is(const char *got, const char *want, const char *what)
{
	CHECK(strcmp(got, want) == 0, "%s: got \"%s\", want \"%s\"", what, got, want);
}

int main(void)
{
	struct kfc_stats st;
	char t[128];
	const uint64_t taken = (W / KFC_STEP) * (H / KFC_STEP);   /* 30 x 60 */

	/* 1. all white; the padding words are red and must count nowhere */
	fill(rgb(255, 255, 255), rgb(255, 0, 0));
	measure(&st);
	CHECK(st.pixels == taken, "white: pixels %llu", (unsigned long long)st.pixels);
	CHECK(st.white == taken && st.black == 0, "white: white %llu black %llu", (unsigned long long)st.white,
	    (unsigned long long)st.black);
	CHECK(st.grey[7] == taken && st.exact[7] == taken && st.rg[7] == 0 && st.bg[7] == 0, "white: bin 7");
	kfc_bin_text(t, sizeof t, &st, 7);
	text_is(t, "grey 224-255: 1800 pixels, 1800 exactly grey, r-g +0.00, b-g +0.00", "white bin 7");
	kfc_bin_text(t, sizeof t, &st, 0);
	text_is(t, "grey 0-31: 0 pixels, 0 exactly grey, r-g +0.00, b-g +0.00", "white bin 0");
	for (uint32_t r = 0; r < KFC_ROWS; r++) {
		kfc_row_text(t, sizeof t, &st, r);
		char want[64];
		snprintf(want, sizeof want, "row %02u: ffffff ffffff ffffff ffffff ffffff ffffff", r);
		text_is(t, want, "white row");
	}

	/* 2. a magenta-tinted grey: r = g + 4, b = g + 6 (bin 3: (104 + 100 + 106) / 3 = 103) */
	fill(rgb(104, 100, 106), 0);
	measure(&st);
	kfc_bin_text(t, sizeof t, &st, 3);
	text_is(t, "grey 96-127: 1800 pixels, 0 exactly grey, r-g +4.00, b-g +6.00", "magenta grey");
	CHECK(st.white == 0 && st.black == 0, "magenta: no white or black");
	kfc_row_text(t, sizeof t, &st, 5);
	text_is(t, "row 05: 68646a 68646a 68646a 68646a 68646a 68646a", "magenta row");

	/* 3. a green-tinted grey gives negative means: r = g - 3, b = g - 1 */
	fill(rgb(77, 80, 79), 0);
	measure(&st);
	kfc_bin_text(t, sizeof t, &st, 2);
	text_is(t, "grey 64-95: 1800 pixels, 0 exactly grey, r-g -3.00, b-g -1.00", "green grey");

	/* 4. the spread: 48 apart is grey-ish, 49 is not; pure black; a colour counts only in the cells */
	fill(rgb(148, 100, 100), 0);
	measure(&st);
	CHECK(st.grey[3] == taken || st.grey[4] == taken, "spread 48 is grey-ish");
	fill(rgb(149, 100, 100), 0);
	measure(&st);
	uint64_t any = 0;
	for (uint32_t b = 0; b < KFC_BINS; b++) any += st.grey[b];
	CHECK(any == 0, "spread 49 is not grey-ish (%llu)", (unsigned long long)any);
	CHECK(st.cell[0][0][3] == 5 * 5, "cell count %llu", (unsigned long long)st.cell[0][0][3]);   /* 10x10 px, step 2 */
	fill(rgb(0xf0, 0x0f, 0), 0);   /* its channels OR to 255: not white */
	measure(&st);
	CHECK(st.white == 0, "0xf00f00 is not white (%llu)", (unsigned long long)st.white);
	fill(rgb(0, 0, 0), 0);
	measure(&st);
	CHECK(st.black == taken && st.grey[0] == taken && st.exact[0] == taken, "black");

	/* 5. the step: odd rows and odd columns hold another colour, which must count nowhere */
	for (int y = 0; y < H; y++)
		for (int x = 0; x < PITCH_WORDS; x++)
			panel[y * PITCH_WORDS + x] = (y & 1) || (x & 1) ? rgb(0, 255, 0) : rgb(128, 128, 128);
	{
		struct kfc_stats s2;
		memset(&s2, 0, sizeof s2);
		for (uint32_t y = 0; y < H; y++)
			kfc_row(&s2, (const volatile uint32_t *)((const uint8_t *)panel + (uint64_t)y * PITCH_WORDS * 4), y, W, H);
		kfc_bin_text(t, sizeof t, &s2, 4);
		text_is(t, "grey 128-159: 1800 pixels, 1800 exactly grey, r-g +0.00, b-g +0.00", "step");
		kfc_row_text(t, sizeof t, &s2, 11);
		text_is(t, "row 11: 808080 808080 808080 808080 808080 808080", "step row");
	}

	/* 6. the cells: the right column (x 50-59) and the bottom row (y 110-119) take their own colour */
	fill(rgb(255, 255, 255), 0);
	for (int y = 0; y < H; y++)
		for (int x = 50; x < W; x++) panel[y * PITCH_WORDS + x] = rgb(0x11, 0x22, 0x33);
	for (int x = 0; x < W; x++) panel[110 * PITCH_WORDS + x] = panel[112 * PITCH_WORDS + x] =
	    panel[114 * PITCH_WORDS + x] = panel[116 * PITCH_WORDS + x] = panel[118 * PITCH_WORDS + x] = rgb(1, 2, 3);
	measure(&st);
	CHECK(st.black == 0, "cells: no pure black (%llu)", (unsigned long long)st.black);
	kfc_row_text(t, sizeof t, &st, 0);
	text_is(t, "row 00: ffffff ffffff ffffff ffffff ffffff 112233", "cells, top");
	kfc_row_text(t, sizeof t, &st, 11);
	text_is(t, "row 11: 010203 010203 010203 010203 010203 010203", "cells, bottom");

	/* 7. half exact grey 128, half (130, 128, 129): means +1.00 and +0.50, rounded halves */
	for (int y = 0; y < H; y++)
		for (int x = 0; x < W; x++) panel[y * PITCH_WORDS + x] = (x / 2) & 1 ? rgb(130, 128, 129) : rgb(128, 128, 128);
	measure(&st);
	kfc_bin_text(t, sizeof t, &st, 4);
	text_is(t, "grey 128-159: 1800 pixels, 900 exactly grey, r-g +1.00, b-g +0.50", "half and half");
	kfc_row_text(t, sizeof t, &st, 0);
	/* cell 0 takes x 0,2,4,6,8: three grey and two tinted, blue 128.4; cell 1 two and three, blue 128.6 */
	text_is(t, "row 00: 818080 818081 818080 818081 818080 818081", "half and half, cell means rounded");

	/* 8. the rounding on its own */
	CHECK(kfc_mean100(2, 3) == 67, "2/3 -> %lld", (long long)kfc_mean100(2, 3));
	CHECK(kfc_mean100(-2, 3) == -67, "-2/3 -> %lld", (long long)kfc_mean100(-2, 3));
	CHECK(kfc_mean100(-1, 200) == -1, "-1/200 -> %lld", (long long)kfc_mean100(-1, 200));
	CHECK(kfc_mean100(1, 300) == 0, "1/300 -> %lld", (long long)kfc_mean100(1, 300));
	CHECK(kfc_mean100(5, 0) == 0, "n 0");
	{
		struct kfc_stats s3;
		memset(&s3, 0, sizeof s3);
		s3.grey[1] = 3; s3.rg[1] = -2; s3.bg[1] = 1;
		kfc_bin_text(t, sizeof t, &s3, 1);
		text_is(t, "grey 32-63: 3 pixels, 0 exactly grey, r-g -0.67, b-g +0.33", "signs and rounding");
		uint64_t c[4] = { 3, 5, 7, 2 };
		CHECK(kfc_cell_mean(c, 0) == 2 && kfc_cell_mean(c, 1) == 3 && kfc_cell_mean(c, 2) == 4, "cell mean rounding");
	}

	/* 9. a narrow buffer truncates, and stays inside it */
	{
		char small[12];
		memset(&st, 0, sizeof st);
		kfc_row_text(small, sizeof small, &st, 3);
		CHECK(strlen(small) == sizeof small - 1, "row text truncated: \"%s\"", small);
	}

	printf("fb colour: %d checks, %d failed\n", checks, failures);
	return failures != 0;
}
