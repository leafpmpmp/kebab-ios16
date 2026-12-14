/* SPDX-License-Identifier: MIT */
/*
 * kebab 0097: LLCC? (console 132). Read only: nothing is written anywhere.
 *
 * 1. The system cache (LLCC). SM8250's (the Android tree's cache-controller@9200000: banks from
 *    0x09200000, broadcast block 0x09600000) uses Linux llcc-qcom.c's version 1 layout. For each of the
 *    16 slices in Linux's sm8250_data it reads, through the broadcast block as Linux's activation does:
 *      TRP_STATUSn    4 + n * 4 KiB      bit 0 active, bit 1 deactivated
 *      TRP_ATTR0_CFGn 0x21000 + 8n       reserved ways 15:0, bonus ways 31:16
 *      TRP_ATTR1_CFGn 0x21004 + 8n       cache mode 1:0, probe-target ways 2, fixed size 3, priority 6:4,
 *                                        max capacity 31:16 in 64-byte lines per bank
 *    and COMMON_HW_INFO (broadcast 0x30000) and COMMON_STATUS0 (bank 0 + 0x3000c, banks in 31:28).
 *    Under Linux the GPU's slices are 12 (1 MiB, write cache) and 11 (its page-table walks, 1 MiB); the
 *    CPUs' is 1 (3 MiB, switched on at start). Nothing in our kernel programs or switches on any slice:
 *    this shows whether the boot firmware did.
 * 2. The GPU's speed bin: QFPROM's corrected block (0x00784000, the Android tree's qfprom node), byte
 *    0x19b, bits 7:5 (its gpu_speed_bin cell). Only those 3 bits are printed, never the word around
 *    them. Android's tables: bin 0 up to 587 MHz, bins 1 and 2 up to 670, bin 3 up to 525.
 *
 * Every read is one scalar 32-bit LDR (run 50: merged SIMD loads of device memory aborted), of an
 * aligned offset inside the mapped size; anything else is refused and counted.
 */
#ifndef KEBAB_LLCC_HOST
#include <kern/misc_protos.h>
#include <machine/machine_routines.h>
#include <string.h>
#endif

enum { KLR_BANK0 = 0, KLR_BCAST = 1, KLR_QFPROM = 2, KLR_REGIONS = 3 };

#define KL_BANK0_PA     0x09230000ULL   /* bank 0's 16 KiB page holding COMMON_STATUS0 (0x3000c) */
#define KL_BCAST_PA     0x09600000ULL
#define KL_QFPROM_PA    0x00784000ULL
static const uint32_t kl_size[KLR_REGIONS] = { 0x4000u, 0x34000u, 0x4000u };

#define KL_STATUS0      0x000cu         /* in the page at KL_BANK0_PA */
#define KL_HW_INFO      0x30000u
#define KL_STATUSn(n)   (4u + (n) * 0x1000u)
#define KL_ATTR0n(n)    (0x21000u + 8u * (n))
#define KL_ATTR1n(n)    (0x21004u + 8u * (n))
#define KL_BIN_WORD     0x198u          /* byte 0x19b is this word's byte 3 */

struct kl_slice {
	uint32_t id;
	const char *name;
	uint32_t linux_kib;
};
static const struct kl_slice kl_slices[] = {
	{ 1, "CPUSS", 3072 }, { 2, "VIDSC0", 512 }, { 6, "AUDIO", 1024 }, { 10, "CMPT", 1024 },
	{ 11, "GPUHTW", 1024 }, { 12, "GPU", 1024 }, { 13, "MMUHWT", 1024 }, { 15, "CMPTDMA", 1024 },
	{ 16, "DISP", 3072 }, { 17, "VIDFW", 512 }, { 22, "AUDHW", 1024 }, { 23, "NPU", 3072 },
	{ 24, "WLHW", 1024 }, { 28, "CVP", 256 }, { 30, "APTCM", 128 }, { 31, "WRCACHE", 256 },
};
#define KL_SLICES (sizeof(kl_slices) / sizeof(kl_slices[0]))

typedef uint32_t (*kl_read_fn)(int region, uint32_t offset);

/* A read is allowed only at an aligned offset whose 4 bytes lie inside its region's mapping */
static inline int
kl_offset_ok(int region, uint32_t offset)
{
	return region >= 0 && region < KLR_REGIONS && (offset & 3u) == 0 && offset <= kl_size[region] - 4u;
}

static uint32_t
kl_bin_max_mhz(uint32_t bin)
{
	return bin == 0 ? 587u : (bin == 1 || bin == 2) ? 670u : bin == 3 ? 525u : 0u;
}

static inline uint32_t
kl_speed_bin(uint32_t word)
{
	return (word >> 29) & 7u;               /* byte 3 of the word, bits 7:5 */
}

static void
kl_report(kl_read_fn rd)
{
	const uint32_t version = rd(KLR_BCAST, KL_HW_INFO);
	const uint32_t status0 = rd(KLR_BANK0, KL_STATUS0);
	const uint32_t banks = (status0 >> 28) & 0xfu;
	uint32_t active = 0, table = 0;

	printf("KEBAB LLCC: hw_info 0x%08x; status0 0x%08x: %u banks\n", version, status0, banks);
	for (uint32_t i = 0; i < KL_SLICES; i++) {
		const struct kl_slice *s = &kl_slices[i];
		const uint32_t st = rd(KLR_BCAST, KL_STATUSn(s->id));
		const uint32_t a0 = rd(KLR_BCAST, KL_ATTR0n(s->id));
		const uint32_t a1 = rd(KLR_BCAST, KL_ATTR1n(s->id));
		const uint32_t lines = a1 >> 16;
		const unsigned long long kib = (unsigned long long)lines * 64u * banks / 1024u;

		active += st & 1u;
		table += (a0 || a1) ? 1u : 0u;
		printf("KEBAB LLCC: slice %2u %-7s status 0x%08x (active %u, deactivated %u); ways res 0x%04x bonus 0x%04x; "
		    "mode %u probe %u fixed %u prio %u; cap %u lines a bank, %llu KiB (Linux %u)\n",
		    s->id, s->name, st, st & 1u, (st >> 1) & 1u, a0 & 0xffffu, a0 >> 16, a1 & 3u, (a1 >> 2) & 1u,
		    (a1 >> 3) & 1u, (a1 >> 4) & 7u, lines, kib, s->linux_kib);
	}
	printf("KEBAB LLCC: %u of %u slices active, %u with a table entry; GPU %u, GPUHTW %u, CPUSS %u\n",
	    active, (unsigned)KL_SLICES, table, rd(KLR_BCAST, KL_STATUSn(12)) & 1u, rd(KLR_BCAST, KL_STATUSn(11)) & 1u,
	    rd(KLR_BCAST, KL_STATUSn(1)) & 1u);

	const uint32_t bin = kl_speed_bin(rd(KLR_QFPROM, KL_BIN_WORD));
	printf("KEBAB GPU BIN: speed bin %u (QFPROM 0x19b bits 7:5); Android's table for it tops at %u MHz (0: no table)\n",
	    bin, kl_bin_max_mhz(bin));
}

#ifndef KEBAB_LLCC_HOST
static const unsigned long long kl_pa[KLR_REGIONS] = { KL_BANK0_PA, KL_BCAST_PA, KL_QFPROM_PA };
static vm_offset_t kl_base[KLR_REGIONS];
static uint32_t kl_refused;

static inline uint32_t
kl_rd32(vm_offset_t address)
{
	uint32_t value;

	__asm__ volatile ("ldr %w0, [%1]" : "=r"(value) : "r"(address) : "memory");
	return value;
}

static uint32_t
kl_read(int region, uint32_t offset)
{
	if (!kl_offset_ok(region, offset) || kl_base[region] == 0) {
		++kl_refused;
		return 0;
	}
	return kl_rd32(kl_base[region] + offset);
}

void kebab_llcc_report(void);
void
kebab_llcc_report(void)
{
	for (int r = 0; r < KLR_REGIONS; r++) {
		if (kl_base[r] == 0) {
			kl_base[r] = ml_io_map(kl_pa[r], kl_size[r]);
		}
	}
	if (!kl_base[KLR_BANK0] || !kl_base[KLR_BCAST] || !kl_base[KLR_QFPROM]) {
		printf("KEBAB LLCC: no mapping (%d %d %d); nothing read\n", kl_base[KLR_BANK0] != 0,
		    kl_base[KLR_BCAST] != 0, kl_base[KLR_QFPROM] != 0);
		return;
	}
	kl_refused = 0;
	kl_report(kl_read);
	printf("KEBAB LLCC: end; refused reads %u\n", kl_refused);
}
#endif
