/*
 * kebab 0090: AES-128 on the ARMv8 AES instructions, for AES-XTS in kebab_xts128_crypt()
 * (bsd/kern/kebab_file_keys.c, through bsd/kern/kebab_xts_ce.h).
 *
 * Leaf functions: no stack, no call. They use v0, v1, v16-v26 and x6-x10, all caller-saved in
 * AAPCS64; v8-v15 are left alone. xnu saves every q register on each exception taken from EL1
 * (SPILL_REGISTERS, osfmk/arm64/exception_asm.h), so a thread interrupted here gets them back. The
 * round keys and the tweak are zeroed in the registers before each return.
 */
#if defined(__arm64__)

	.text

/* uint32_t kebab_aes_ce_subword(uint32_t word): SubWord (FIPS-197 5.2), each byte through the S-box.
 * AESE with a zero round key is SubBytes(ShiftRows(state)); with the word in all four columns,
 * ShiftRows moves nothing. */
	.globl	_kebab_aes_ce_subword
	.p2align	2
_kebab_aes_ce_subword:
	dup	v1.4s, w0
	movi	v0.16b, #0
	aese	v0.16b, v1.16b
	umov	w0, v0.s[0]
	movi	v0.16b, #0
	movi	v1.16b, #0
	ret

/* void kebab_aes_ce_invmix(const uint8_t in[16], uint8_t out[16]): InvMixColumns (FIPS-197 5.3.3),
 * for the Equivalent Inverse Cipher's round keys (5.3.5). */
	.globl	_kebab_aes_ce_invmix
	.p2align	2
_kebab_aes_ce_invmix:
	ld1	{v0.16b}, [x0]
	aesimc	v0.16b, v0.16b
	st1	{v0.16b}, [x1]
	movi	v0.16b, #0
	ret

/*
 * void kebab_xts128_ce_blocks(const uint8_t rk[176], const uint8_t tweak[16], const uint8_t *in,
 *     uint8_t *out, uint64_t blocks, uint64_t decrypt)
 *
 * XTS over `blocks` 16-byte blocks: out = AES(in ^ T) ^ T, T starting at `tweak` and multiplied by x
 * in GF(2^128) after each block (as a 128-bit little-endian number: shifted left by one, 0x87 into
 * the low byte when the top bit falls out). rk is 11 round keys: the encryption schedule, or with
 * decrypt the Equivalent Inverse Cipher's. in and out may be the same buffer: each block is read
 * before it is written. With a zero tweak this is plain AES of each block.
 */
	.globl	_kebab_xts128_ce_blocks
	.p2align	2
_kebab_xts128_ce_blocks:
	ld1	{v16.16b, v17.16b, v18.16b, v19.16b}, [x0], #64
	ld1	{v20.16b, v21.16b, v22.16b, v23.16b}, [x0], #64
	ld1	{v24.16b, v25.16b, v26.16b}, [x0]
	ldp	x6, x7, [x1]
	mov	x9, #0x87
	cbz	x4, Lkxc_done
	cbnz	x5, Lkxc_decrypt
Lkxc_encrypt:
	fmov	d1, x6
	mov	v1.d[1], x7
	ld1	{v0.16b}, [x2], #16
	eor	v0.16b, v0.16b, v1.16b
	aese	v0.16b, v16.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v17.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v18.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v19.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v20.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v21.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v22.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v23.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v24.16b
	aesmc	v0.16b, v0.16b
	aese	v0.16b, v25.16b
	eor	v0.16b, v0.16b, v26.16b
	eor	v0.16b, v0.16b, v1.16b
	st1	{v0.16b}, [x3], #16
	asr	x10, x7, #63
	extr	x7, x7, x6, #63
	and	x10, x10, x9
	eor	x6, x10, x6, lsl #1
	subs	x4, x4, #1
	b.ne	Lkxc_encrypt
	b	Lkxc_done
Lkxc_decrypt:
	fmov	d1, x6
	mov	v1.d[1], x7
	ld1	{v0.16b}, [x2], #16
	eor	v0.16b, v0.16b, v1.16b
	aesd	v0.16b, v16.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v17.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v18.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v19.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v20.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v21.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v22.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v23.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v24.16b
	aesimc	v0.16b, v0.16b
	aesd	v0.16b, v25.16b
	eor	v0.16b, v0.16b, v26.16b
	eor	v0.16b, v0.16b, v1.16b
	st1	{v0.16b}, [x3], #16
	asr	x10, x7, #63
	extr	x7, x7, x6, #63
	and	x10, x10, x9
	eor	x6, x10, x6, lsl #1
	subs	x4, x4, #1
	b.ne	Lkxc_decrypt
Lkxc_done:
	movi	v0.16b, #0
	movi	v1.16b, #0
	movi	v16.16b, #0
	movi	v17.16b, #0
	movi	v18.16b, #0
	movi	v19.16b, #0
	movi	v20.16b, #0
	movi	v21.16b, #0
	movi	v22.16b, #0
	movi	v23.16b, #0
	movi	v24.16b, #0
	movi	v25.16b, #0
	movi	v26.16b, #0
	mov	x6, #0
	mov	x7, #0
	ret

#endif /* __arm64__ */
