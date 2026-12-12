/* Host test of kebab 0090 (tools/kebab_xts_ce.h and tools/kebab_xts_ce.s), on an arm64 Mac: see build.sh. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <CommonCrypto/CommonCryptor.h>
#include <CommonCrypto/CommonDigest.h>

#include "kebab_xts_ce.h"

static int failures, checks;

#define CHECK(cond) do { checks++; if (!(cond)) { failures++; fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); } } while (0)

static void
hex(const char *text, uint8_t *out, size_t bytes)
{
	for (size_t i = 0; i < bytes; i++) {
		unsigned v;
		if (sscanf(text + 2 * i, "%2x", &v) != 1) {
			fprintf(stderr, "bad hex\n");
			exit(2);
		}
		out[i] = (uint8_t)v;
	}
}

static void
aes_ecb(bool encrypt, const uint8_t key[16], const uint8_t in[16], uint8_t out[16])
{
	size_t moved = 0;
	CCCryptorStatus s = CCCrypt(encrypt ? kCCEncrypt : kCCDecrypt, kCCAlgorithmAES, kCCOptionECBMode, key, 16, NULL,
	    in, 16, out, 16, &moved);
	if (s != kCCSuccess || moved != 16) {
		fprintf(stderr, "CCCrypt failed\n");
		exit(2);
	}
}

/* The reference: kebab_xts128_crypt()'s software loop as the kernel has it, with CommonCrypto's AES. */
static int
ref_xts(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
	const uint8_t *in = input;
	uint8_t *out = output;
	if (bytes % 4096) {
		return -1;
	}
	for (size_t offset = 0; offset < bytes; offset += 4096, ++unit) {
		uint8_t iv[16] = { 0 }, tweak[16], block[16];
		for (unsigned i = 0; i < 8; ++i) {
			iv[i] = (uint8_t)(unit >> (8 * i));
		}
		aes_ecb(true, key + 16, iv, tweak);
		for (unsigned at = 0; at < 4096; at += 16) {
			for (unsigned i = 0; i < 16; ++i) {
				block[i] = in[offset + at + i] ^ tweak[i];
			}
			aes_ecb(encrypt, key, block, block);
			for (unsigned i = 0; i < 16; ++i) {
				out[offset + at + i] = block[i] ^ tweak[i];
			}
			unsigned carry = 0;
			for (unsigned i = 0; i < 16; ++i) {
				unsigned next = tweak[i] >> 7;
				tweak[i] = (uint8_t)((tweak[i] << 1) | carry);
				carry = next;
			}
			tweak[0] ^= (uint8_t)(0x87u & (0u - carry));
		}
	}
	return 0;
}

static void
fill(uint8_t *at, size_t bytes)
{
	for (size_t i = 0; i < bytes; i++) {
		at[i] = (uint8_t)arc4random();
	}
}

static void
test_fips197(void)
{
	static const uint8_t zero[16];
	uint8_t key[16], ek[KXC_ROUND_KEYS], dk[KXC_ROUND_KEYS], want[16], pt[16], out[16], back[16];

	/* FIPS-197 A.1: the expansion of 2b7e1516 28aed2a6 abf71588 09cf4f3c. */
	hex("2b7e151628aed2a6abf7158809cf4f3c", key, 16);
	kxc_expand(key, ek);
	CHECK(memcmp(ek, key, 16) == 0);
	hex("a0fafe1788542cb123a339392a6c7605", want, 16);
	CHECK(memcmp(ek + 16, want, 16) == 0);
	hex("d014f9a8c9ee2589e13f0cc8b6630ca6", want, 16);
	CHECK(memcmp(ek + 160, want, 16) == 0);

	/* FIPS-197 C.1: AES-128 of 00112233...ff under 00010203...0f, and back. */
	hex("000102030405060708090a0b0c0d0e0f", key, 16);
	hex("00112233445566778899aabbccddeeff", pt, 16);
	hex("69c4e0d86a7b0430d8cdb78070b4c55a", want, 16);
	kxc_expand(key, ek);
	kebab_xts128_ce_blocks(ek, zero, pt, out, 1, 0);
	CHECK(memcmp(out, want, 16) == 0);
	kxc_invert(ek, dk);
	kebab_xts128_ce_blocks(dk, zero, out, back, 1, 1);
	CHECK(memcmp(back, pt, 16) == 0);

	/* SubWord and InvMixColumns alone: S(0x00) = 0x63, S(0x53) = 0xed (FIPS-197 figure 7); InvMixColumns of
	 * MixColumns' example column d4 bf 5d 30 -> 04 66 81 e5 (FIPS-197 appendix B, round 1) is the column back. */
	CHECK(kebab_aes_ce_subword(0x00000000u) == 0x63636363u);
	CHECK(kebab_aes_ce_subword(0x53005300u) == 0xed63ed63u);
	uint8_t col[16] = { 0x04, 0x66, 0x81, 0xe5 }, inv[16];
	memcpy(col + 4, col, 4);
	memcpy(col + 8, col, 8);
	kebab_aes_ce_invmix(col, inv);
	CHECK(inv[0] == 0xd4 && inv[1] == 0xbf && inv[2] == 0x5d && inv[3] == 0x30 && memcmp(inv, inv + 4, 4) == 0);

	/* Every key: the same block cipher as CommonCrypto's, both ways. */
	for (unsigned n = 0; n < 2000; n++) {
		uint8_t ref[16];
		fill(key, 16);
		fill(pt, 16);
		kxc_expand(key, ek);
		kxc_invert(ek, dk);
		kebab_xts128_ce_blocks(ek, zero, pt, out, 1, 0);
		aes_ecb(true, key, pt, ref);
		CHECK(memcmp(out, ref, 16) == 0);
		kebab_xts128_ce_blocks(dk, zero, pt, out, 1, 1);
		aes_ecb(false, key, pt, ref);
		CHECK(memcmp(out, ref, 16) == 0);
	}
}

/* The kernel's own known answer (kebab_file_keys_selftest()): key 0..31, data 0..255 repeated, unit 0x123456789abcdef. */
static void
test_kernel_kat(void)
{
	static const uint8_t xts_digest[32] = { 0xe4, 0x41, 0x9c, 0x20, 0x34, 0x78, 0x44, 0xa0, 0x13, 0xee, 0x15, 0x9b, 0xbd, 0x42,
	    0x7a, 0x12, 0x3c, 0x33, 0x0c, 0x21, 0xbf, 0xe0, 0x32, 0x76, 0x9d, 0x0c, 0x51, 0x7f, 0x5d, 0xed, 0xaa, 0x05 };
	uint8_t key[32], plain[4096], cipher[4096], ref[4096], back[4096], digest[32];
	for (unsigned i = 0; i < 32; ++i) {
		key[i] = (uint8_t)i;
	}
	for (unsigned i = 0; i < 4096; ++i) {
		plain[i] = (uint8_t)i;
	}
	kxc_crypt(key, 0x123456789abcdefull, plain, cipher, 4096, true);
	CC_SHA256(cipher, 4096, digest);
	CHECK(memcmp(digest, xts_digest, 32) == 0);
	CHECK(ref_xts(key, 0x123456789abcdefull, plain, ref, 4096, true) == 0 && memcmp(ref, cipher, 4096) == 0);
	kxc_crypt(key, 0x123456789abcdefull, cipher, back, 4096, false);
	CHECK(memcmp(back, plain, 4096) == 0);
}

static void
test_random(void)
{
	static const uint64_t edges[] = { 0, 1, 0xffffffffull, 0x100000000ull, 1ull << 63, UINT64_MAX - 3, UINT64_MAX };
	enum { MOST = 4 * 4096 };
	uint8_t *plain = malloc(MOST), *a = malloc(MOST), *b = malloc(MOST), *c = malloc(MOST);
	uint8_t key[32];
	CHECK(plain && a && b && c);
	for (unsigned n = 0; n < 3000; n++) {
		size_t units = 1 + arc4random_uniform(4), bytes = units * 4096;
		uint64_t unit;
		if (n < sizeof(edges) / sizeof(edges[0])) {
			unit = edges[n];
		} else {
			arc4random_buf(&unit, sizeof(unit));
		}
		if (unit > UINT64_MAX - (units - 1)) {
			unit = UINT64_MAX - (units - 1);
		}
		fill(key, 32);
		fill(plain, bytes);
		CHECK(ref_xts(key, unit, plain, a, bytes, true) == 0);
		kxc_crypt(key, unit, plain, b, bytes, true);
		CHECK(memcmp(a, b, bytes) == 0);
		kxc_crypt(key, unit, b, c, bytes, false);
		CHECK(memcmp(c, plain, bytes) == 0);
		CHECK(ref_xts(key, unit, b, a, bytes, false) == 0 && memcmp(a, plain, bytes) == 0);
		/* In place, both ways. */
		memcpy(c, plain, bytes);
		kxc_crypt(key, unit, c, c, bytes, true);
		CHECK(memcmp(c, b, bytes) == 0);
		kxc_crypt(key, unit, c, c, bytes, false);
		CHECK(memcmp(c, plain, bytes) == 0);
	}
	free(plain);
	free(a);
	free(b);
	free(c);
}

/* Vectors from another implementation (vectors.py: Python's cryptography, OpenSSL's XTS), one unit per call there. */
static void
test_vectors(const char *path)
{
	FILE *f = fopen(path, "r");
	size_t cap = 1 << 20, cases = 0;
	char *line = malloc(cap);
	CHECK(f != NULL && line != NULL);
	if (!f || !line) {
		return;
	}
	while (fgets(line, (int)cap, f)) {
		char *keyhex = strtok(line, " "), *unittext = strtok(NULL, " "), *pthex = strtok(NULL, " "), *cthex = strtok(NULL, " \n");
		if (!keyhex || !unittext || !pthex || !cthex) {
			continue;
		}
		size_t bytes = strlen(pthex) / 2;
		uint8_t key[32], *pt = malloc(bytes), *ct = malloc(bytes), *out = malloc(bytes);
		uint64_t unit = strtoull(unittext, NULL, 10);
		hex(keyhex, key, 32);
		hex(pthex, pt, bytes);
		hex(cthex, ct, bytes);
		kxc_crypt(key, unit, pt, out, bytes, true);
		CHECK(memcmp(out, ct, bytes) == 0);
		kxc_crypt(key, unit, ct, out, bytes, false);
		CHECK(memcmp(out, pt, bytes) == 0);
		free(pt);
		free(ct);
		free(out);
		cases++;
	}
	fclose(f);
	free(line);
	printf("vectors: %zu cases\n", cases);
	CHECK(cases >= 100);
}

/* kxc_check() against the reference, and against software paths that go wrong. */
static unsigned broken_calls, broken_at;

static int
soft_flips(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
	int e = ref_xts(key, unit, input, output, bytes, encrypt);
	if (++broken_calls == broken_at) {
		((uint8_t *)output)[bytes - 1] ^= 0x40;
	}
	return e;
}

static int
soft_refuses(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
	(void)key; (void)unit; (void)input; (void)output; (void)bytes; (void)encrypt;
	return 5;
}

/* The halves the other way round: a software path that disagrees from the first case. */
static int
soft_swapped(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
	uint8_t k[32];
	memcpy(k, key + 16, 16);
	memcpy(k + 16, key, 16);
	return ref_xts(k, unit, input, output, bytes, encrypt);
}

static void
test_check(void)
{
	uint8_t *scratch = malloc(KXC_CHECK_SCRATCH);
	CHECK(scratch != NULL);
	memset(scratch, 0x5a, KXC_CHECK_SCRATCH);
	CHECK(kxc_check(ref_xts, scratch) == 0);
	bool wiped = true;
	for (size_t i = 0; i < KXC_CHECK_SCRATCH; i++) {
		wiped = wiped && scratch[i] == 0;
	}
	CHECK(wiped);
	CHECK(kxc_check(soft_refuses, scratch) == 1);
	CHECK(kxc_check(soft_swapped, scratch) == 1);
	/* A flip in the software path's encryption of case 10 (call 19), then in its decryption of case 17 (call 34). */
	broken_calls = 0;
	broken_at = 19;
	CHECK(kxc_check(soft_flips, scratch) == 10);
	broken_calls = 0;
	broken_at = 34;
	CHECK(kxc_check(soft_flips, scratch) == 17);
	free(scratch);
}

static void
test_speed(void)
{
	enum { BYTES = 16 << 20 };
	uint8_t *buf = malloc(BYTES), key[32];
	fill(key, 32);
	memset(buf, 0x11, BYTES);
	uint64_t t0 = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
	kxc_crypt(key, 7, buf, buf, BYTES, true);
	uint64_t t1 = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
	size_t same = 0;
	for (size_t i = 0; i < BYTES; i++) {
		same += buf[i] == 0x11;
	}
	CHECK(same < BYTES / 128);
	uint64_t t2 = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
	kxc_crypt(key, 7, buf, buf, BYTES, false);
	uint64_t t3 = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
	bool back = true;
	for (size_t i = 0; i < BYTES; i++) {
		back = back && buf[i] == 0x11;
	}
	CHECK(back);
	printf("speed on this Mac (sanitizers on): encrypt %.0f MiB/s, decrypt %.0f MiB/s\n",
	    16.0e9 / (double)(t1 - t0), 16.0e9 / (double)(t3 - t2));
	free(buf);
}

int
main(int argc, char **argv)
{
	test_fips197();
	test_kernel_kat();
	test_random();
	if (argc > 1) {
		test_vectors(argv[1]);
	}
	test_check();
	if (getenv("KXC_SPEED")) {
		test_speed();
	}
	printf("%d checks, %d failed\n", checks, failures);
	return failures ? 1 : 0;
}
