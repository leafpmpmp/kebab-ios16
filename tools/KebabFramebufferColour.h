/*
 * kebab 0100: FBCOLOR?'s measure of the panel's pixels, the colours the panel is sent.
 *
 * Each 32-bit panel word holds blue in bits 0-7, green in 8-15 and red in 16-23: present() copies a BGRA
 * surface's bytes as they are, and kpf_gop_pixel() makes the same layout from w40a. Every KFC_STEP-th pixel
 * of every KFC_STEP-th row is taken.
 *
 * A pixel is grey-ish when its largest and smallest channels are at most KFC_SPREAD apart. Those are sorted
 * by brightness, (r + g + b) / 3 in eighths of the range, with how many are exactly grey (r == g == b) and the
 * sums of r - g and of b - g: a neutral grey gives sums near zero, a magenta one gives both above zero.
 *
 * The panel is also split into KFC_COLS x KFC_ROWS cells, each with the sum of each channel and its count.
 *
 * Plain C on 64-bit integers: no locks, no allocation, no floating point. The kernel and the host test
 * (tools/host-tests/fb-colour) compile this same file.
 */
#ifndef _KEBAB_FRAMEBUFFER_COLOUR_H
#define _KEBAB_FRAMEBUFFER_COLOUR_H

#define KFC_BINS   8u
#define KFC_COLS   6u
#define KFC_ROWS   12u
#define KFC_SPREAD 48u
#define KFC_STEP   2u

struct kfc_stats {
	uint64_t pixels;                       /* taken */
	uint64_t white;                        /* exactly 255, 255, 255 */
	uint64_t black;                        /* exactly 0, 0, 0 */
	uint64_t grey[KFC_BINS];               /* grey-ish, by brightness */
	uint64_t exact[KFC_BINS];              /* of them, r == g == b */
	int64_t rg[KFC_BINS];                  /* of them, the sum of r - g */
	int64_t bg[KFC_BINS];                  /* and the sum of b - g */
	uint64_t cell[KFC_ROWS][KFC_COLS][4];  /* the sums of r, g and b, and the count */
};

/* Panel row y, `width` words at `row`, of a panel `height` rows high. A row off the step adds nothing. */
static inline void
kfc_row(struct kfc_stats *st, const volatile uint32_t *row, uint32_t y, uint32_t width, uint32_t height)
{
	if (y % KFC_STEP != 0 || width == 0 || y >= height) {
		return;
	}
	uint32_t cy = (uint32_t)((uint64_t)y * KFC_ROWS / height);
	for (uint32_t x = 0; x < width; x += KFC_STEP) {
		uint32_t w = row[x];
		uint32_t b = w & 0xffu, g = (w >> 8) & 0xffu, r = (w >> 16) & 0xffu;
		uint32_t hi = r > g ? r : g, lo = r < g ? r : g;
		uint64_t *c = st->cell[cy][(uint32_t)((uint64_t)x * KFC_COLS / width)];

		hi = b > hi ? b : hi;
		lo = b < lo ? b : lo;
		st->pixels++;
		st->white += (r & g & b) == 0xffu;
		st->black += (r | g | b) == 0;
		c[0] += r;
		c[1] += g;
		c[2] += b;
		c[3]++;
		if (hi - lo <= KFC_SPREAD) {
			uint32_t bin = (r + g + b) / 3u >> 5;

			st->grey[bin]++;
			st->exact[bin] += hi == lo;
			st->rg[bin] += (int64_t)r - (int64_t)g;
			st->bg[bin] += (int64_t)b - (int64_t)g;
		}
	}
}

/* sum / n in hundredths, rounded half away from zero; 0 where n is 0 */
static inline int64_t
kfc_mean100(int64_t sum, uint64_t n)
{
	if (n == 0) {
		return 0;
	}
	int64_t s = sum * 100, d = (int64_t)n;
	return s >= 0 ? (s + d / 2) / d : -((-s + d / 2) / d);
}

/* a cell's mean of one channel (0 red, 1 green, 2 blue), rounded; 0 where it took no pixel */
static inline uint32_t
kfc_cell_mean(const uint64_t *c, uint32_t channel)
{
	return c[3] == 0 ? 0 : (uint32_t)((c[channel] + c[3] / 2) / c[3]);
}

/* "grey 96-127: <n> pixels, <n> exactly grey, r-g +0.00, b-g +0.00" for bin `bin` */
static inline void
kfc_bin_text(char *out, unsigned long size, const struct kfc_stats *st, uint32_t bin)
{
	int64_t rg = kfc_mean100(st->rg[bin], st->grey[bin]), bg = kfc_mean100(st->bg[bin], st->grey[bin]);
	unsigned long long arg = (unsigned long long)(rg < 0 ? -rg : rg), abg = (unsigned long long)(bg < 0 ? -bg : bg);

	snprintf(out, size, "grey %u-%u: %llu pixels, %llu exactly grey, r-g %c%llu.%02llu, b-g %c%llu.%02llu",
	    bin * 32u, bin * 32u + 31u, (unsigned long long)st->grey[bin], (unsigned long long)st->exact[bin],
	    rg < 0 ? '-' : '+', arg / 100, arg % 100, bg < 0 ? '-' : '+', abg / 100, abg % 100);
}

/* "row 03: rrggbb rrggbb ..." for cell row `r`, each cell's mean colour */
static inline void
kfc_row_text(char *out, unsigned long size, const struct kfc_stats *st, uint32_t r)
{
	unsigned long used = (unsigned long)snprintf(out, size, "row %02u:", r);

	for (uint32_t c = 0; c < KFC_COLS && used < size; c++) {
		const uint64_t *cell = st->cell[r][c];

		used += (unsigned long)snprintf(out + used, size - used, " %02x%02x%02x", kfc_cell_mean(cell, 0),
		    kfc_cell_mean(cell, 1), kfc_cell_mean(cell, 2));
	}
}

#endif /* _KEBAB_FRAMEBUFFER_COLOUR_H */
