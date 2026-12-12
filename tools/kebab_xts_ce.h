/*
 * kebab 0090: AES-128-XTS on the ARMv8 AES instructions, for kebab_xts128_crypt() (bsd/kern/kebab_file_keys.c).
 *
 * The instructions are osfmk/arm64/kebab_xts_ce.s's. This is the C around them:
 * - the FIPS-197 key expansion (5.2), with SubWord through AESE, so no table is indexed by a key byte;
 * - the Equivalent Inverse Cipher's decryption keys (5.3.5), through AESIMC;
 * - XTS over whole 4 KiB data units, as kebab_xts128_crypt()'s software loop does it. The first 16 bytes of
 *   the key encrypt the data and the last 16 the tweak; a unit's tweak is AES(key2, the unit number as 8
 *   little-endian bytes, then 8 zero bytes), doubled in GF(2^128) after each block; the next unit has the
 *   next number.
 * Round keys, tweaks and the check's buffers are wiped after use. kxc_check() compares kxc_crypt() with the
 * software path before the kernel uses it. tools/host-tests/xts-ce/ runs this file and the assembly on an
 * arm64 Mac.
 */
#ifndef _KEBAB_XTS_CE_H_
#define _KEBAB_XTS_CE_H_

uint32_t kebab_aes_ce_subword(uint32_t word);
void kebab_aes_ce_invmix(const uint8_t in[16], uint8_t out[16]);
void kebab_xts128_ce_blocks(const uint8_t rk[176], const uint8_t tweak[16], const uint8_t *in, uint8_t *out,
    uint64_t blocks, uint64_t decrypt);

enum { KXC_UNIT = 4096, KXC_ROUND_KEYS = 176 };

static void
kxc_wipe(void *at, size_t bytes)
{
	volatile uint8_t *b = (volatile uint8_t *)at;
	for (size_t i = 0; i < bytes; i++) {
		b[i] = 0;
	}
}

/* The 11 round keys of an AES-128 key, in the byte order AESE takes them. */
static void
kxc_expand(const uint8_t key[16], uint8_t ek[KXC_ROUND_KEYS])
{
	static const uint8_t rcon[10] = { 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36 };
	uint32_t w[44];

	for (unsigned i = 0; i < 4; i++) {
		w[i] = (uint32_t)key[4 * i] | (uint32_t)key[4 * i + 1] << 8 | (uint32_t)key[4 * i + 2] << 16 |
		    (uint32_t)key[4 * i + 3] << 24;
	}
	for (unsigned i = 4; i < 44; i++) {
		uint32_t t = w[i - 1];
		if (i % 4 == 0) {
			/* RotWord, on a word whose first byte is its lowest: a right rotation by 8. */
			t = kebab_aes_ce_subword(t);
			t = (t >> 8 | t << 24) ^ rcon[i / 4 - 1];
		}
		w[i] = w[i - 4] ^ t;
	}
	for (unsigned i = 0; i < 44; i++) {
		ek[4 * i] = (uint8_t)w[i];
		ek[4 * i + 1] = (uint8_t)(w[i] >> 8);
		ek[4 * i + 2] = (uint8_t)(w[i] >> 16);
		ek[4 * i + 3] = (uint8_t)(w[i] >> 24);
	}
	kxc_wipe(w, sizeof(w));
}

/* The Equivalent Inverse Cipher's round keys: the encryption keys reversed, InvMixColumns on the middle nine. */
static void
kxc_invert(const uint8_t ek[KXC_ROUND_KEYS], uint8_t dk[KXC_ROUND_KEYS])
{
	memcpy(dk, ek + 160, 16);
	for (unsigned i = 1; i < 10; i++) {
		kebab_aes_ce_invmix(ek + 16 * (10 - i), dk + 16 * i);
	}
	memcpy(dk + 160, ek, 16);
}

/* XTS of `bytes` (a multiple of KXC_UNIT) from in to out (which may be in), from data unit `unit` on.
 * The caller has checked the sizes and that the last unit's number does not wrap. */
static void
kxc_crypt(const uint8_t key[32], uint64_t unit, const uint8_t *in, uint8_t *out, size_t bytes, bool encrypt)
{
	static const uint8_t zero[16] = { 0 };
	uint8_t data_rk[KXC_ROUND_KEYS], tweak_rk[KXC_ROUND_KEYS], iv[16], tweak[16];

	kxc_expand(key, data_rk);
	if (!encrypt) {
		uint8_t ek[KXC_ROUND_KEYS];
		memcpy(ek, data_rk, sizeof(ek));
		kxc_invert(ek, data_rk);
		kxc_wipe(ek, sizeof(ek));
	}
	kxc_expand(key + 16, tweak_rk);
	for (size_t offset = 0; offset < bytes; offset += KXC_UNIT, unit++) {
		for (unsigned i = 0; i < 16; i++) {
			iv[i] = i < 8 ? (uint8_t)(unit >> (8 * i)) : 0;
		}
		kebab_xts128_ce_blocks(tweak_rk, zero, iv, tweak, 1, 0);
		kebab_xts128_ce_blocks(data_rk, tweak, in + offset, out + offset, KXC_UNIT / 16, encrypt ? 0 : 1);
	}
	kxc_wipe(data_rk, sizeof(data_rk));
	kxc_wipe(tweak_rk, sizeof(tweak_rk));
	kxc_wipe(iv, sizeof(iv));
	kxc_wipe(tweak, sizeof(tweak));
}

/* The software path's shape: kebab_xts128_crypt(). */
typedef int (*kxc_soft_fn)(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes,
    bool encrypt);

/* xorshift64*: the check's keys, unit numbers and data, the same on every boot. */
static uint64_t
kxc_next(uint64_t *state)
{
	uint64_t x = *state;
	x ^= x >> 12;
	x ^= x << 25;
	x ^= x >> 27;
	*state = x;
	return x * 0x2545f4914f6cdd1dull;
}

enum { KXC_CHECK_CASES = 24, KXC_CHECK_BYTES = 2 * KXC_UNIT, KXC_CHECK_SCRATCH = 4 * KXC_CHECK_BYTES };

/*
 * Compare kxc_crypt() with soft, the software path, on KXC_CHECK_CASES cases: deterministic keys, data and unit
 * numbers (the first four at the numbers' edges: 0, 2^32 - 1, 2^63, 2^64 - 2, where the second unit is the
 * last there is), one or two units each. Each case is encrypted by both, and the result decrypted by both;
 * every other case decrypts in place. scratch holds KXC_CHECK_SCRATCH bytes, wiped after.
 * 0 when everything agrees; else the number (from 1) of the first case that did not.
 */
static int
kxc_check(kxc_soft_fn soft, uint8_t *scratch)
{
	static const uint64_t edges[4] = { 0, 0xffffffffull, 1ull << 63, UINT64_MAX - 1 };
	uint8_t *plain = scratch, *a = scratch + KXC_CHECK_BYTES, *b = a + KXC_CHECK_BYTES, *c = b + KXC_CHECK_BYTES;
	uint8_t key[32];
	uint64_t state = 0x6b65626162303930ull;         /* "kebab090" */
	int failed = 0;

	for (unsigned n = 0; n < KXC_CHECK_CASES && !failed; n++) {
		size_t bytes = (n % 2 + 1) * (size_t)KXC_UNIT;
		uint64_t unit = n < 4 ? edges[n] : kxc_next(&state);
		if (bytes > KXC_UNIT && unit == UINT64_MAX) {
			unit--;
		}
		for (unsigned i = 0; i < 32; i++) {
			key[i] = (uint8_t)kxc_next(&state);
		}
		for (size_t i = 0; i < bytes; i += 8) {
			uint64_t r = kxc_next(&state);
			memcpy(plain + i, &r, 8);
		}
		if (soft(key, unit, plain, a, bytes, true) != 0) {
			failed = (int)n + 1;
			break;
		}
		kxc_crypt(key, unit, plain, b, bytes, true);
		if (memcmp(a, b, bytes) != 0) {
			failed = (int)n + 1;
			break;
		}
		if (soft(key, unit, b, a, bytes, false) != 0 || memcmp(a, plain, bytes) != 0) {
			failed = (int)n + 1;
			break;
		}
		if (n % 2) {
			memcpy(c, b, bytes);
			kxc_crypt(key, unit, c, c, bytes, false);
		} else {
			kxc_crypt(key, unit, b, c, bytes, false);
		}
		if (memcmp(c, plain, bytes) != 0) {
			failed = (int)n + 1;
		}
	}
	kxc_wipe(key, sizeof(key));
	kxc_wipe(scratch, KXC_CHECK_SCRATCH);
	return failed;
}

#endif /* _KEBAB_XTS_CE_H_ */
