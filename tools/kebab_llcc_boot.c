/* SPDX-License-Identifier: MIT */
/*
 * kebab 0098: the system cache (LLCC) for the GPU, at boot, behind /chosen/hios-llcc.
 *
 * Run 159 found all 16 of SM8250's system-cache slices deactivated with empty slice-table entries: nothing on
 * the phone uses the cache. Android's kernel for this phone (LineageOS android_kernel_oneplus_sm8250,
 * llcc-slice.c, llcc-kona.c; the same values as upstream Linux's sm8250_data) programs a slice's table entry,
 * the cache's global per-slice bits, then activates it. This does the same, once, on the gpu-boot thread before
 * the GPU chain (so before GPUVM's page tables and GPUCP's start), for:
 *   level 1: the GPU's slices, 11 (its page-table walks, 1 MiB, fixed size) and 12 (its data, 1 MiB, write SCID);
 *   level 2: those, plus the three Android switches on at boot: 1 (the CPUs, 3 MiB), 13 (MMU walks), 31 (write
 *            cache).
 * 0 or absent writes nothing; any other value is refused, nothing written.
 *
 * Each slice's entry (Android's row: reserved ways 0, bonus ways 0xfff, cache mode 0, probe 0, capacity
 * allocation not disabled): ATTR1 = the capacity in 64-byte lines a bank (KiB x 1024 / 4 banks / 64) << 16 |
 * priority << 4 | fixed size << 3; ATTR0 = 0xfff << 16. The global words are read-modify-written for these
 * slices' bits only: SCID_DIS_CAP_ALLOC cleared, PCB_ACT (retain on power collapse) and WRSC_EN (slice 12 only)
 * as Android's rows say. Then each slice: ACT_CTRL 3 (activate, trigger), 2 (trigger off), STATUS polled until
 * bit 1 (deactivated) clears, at most 100 polls 1 us apart (Linux: 100 us).
 *
 * Before any write it checks that this is the cache run 159 read (version 0x02000000, 4 banks) and that each
 * slice is as the boot left it (status 0x2, both table words 0); otherwise nothing is written. Every word
 * written is read back. Every write goes through kb_write_ok(): the level's table words with their exact
 * values, the level's ACT_CTRL with 3 or 2, and the three global words. The GPU's own part (GPUVM's page-table
 * attributes, GPUCP's slice IDs) is switched on only if all of this passed: kebab_llcc_gpu_level.
 * Nothing here outlives a reboot.
 */
#ifndef KEBAB_LLCC_BOOT_HOST
#include <kern/misc_protos.h>
#include <kern/clock.h>
#include <machine/machine_routines.h>
#include <mach/mach_time.h>
#include <string.h>
#endif

enum { KB_BANK0 = 0, KB_BCAST = 1, KB_REGIONS = 2 };

#define KB_BANK0_PA     0x09230000ULL   /* bank 0's 16 KiB page holding COMMON_STATUS0 (0x3000c) */
#define KB_BCAST_PA     0x09600000ULL
static const uint32_t kb_size[KB_REGIONS] = { 0x4000u, 0x34000u };

#define KB_STATUS0      0x000cu         /* in the page at KB_BANK0_PA */
#define KB_HW_INFO      0x30000u
#define KB_ACT_CTRLn(n) ((n) * 0x1000u)
#define KB_STATUSn(n)   (4u + (n) * 0x1000u)
#define KB_ATTR0n(n)    (0x21000u + 8u * (n))
#define KB_ATTR1n(n)    (0x21004u + 8u * (n))
#define KB_DIS_CAP      0x21f00u
#define KB_PCB_ACT      0x21f04u
#define KB_WRSC_EN      0x21f20u
#define KB_VERSION      0x02000000u
#define KB_BANKS        4u
#define KB_POLLS        100u
#define KB_ACTIVATE     3u              /* opcode ACTIVATE (1 << 1) and the trigger */
#define KB_TRIGGER_OFF  2u

struct kb_slice {
	uint32_t id;
	const char *name;
	uint32_t kib, priority, fixed, wrsc, retain, level;
};
static const struct kb_slice kb_slices[] = {
	{ 11, "GPUHTW", 1024, 1, 1, 0, 1, 1 },
	{ 12, "GPU", 1024, 1, 0, 1, 1, 1 },
	{ 1, "CPUSS", 3072, 1, 1, 0, 1, 2 },
	{ 13, "MMUHWT", 1024, 1, 1, 0, 0, 2 },
	{ 31, "WRCACHE", 256, 1, 1, 0, 0, 2 },
};
#define KB_SLICES (sizeof(kb_slices) / sizeof(kb_slices[0]))

enum { KB_OK = 0, KB_NOT_THIS = 1, KB_NOT_FRESH = 2, KB_TABLE = 3, KB_GLOBAL = 4, KB_UNFINISHED = 5, KB_NO_LEVEL = 6 };

struct kb_ops {
	uint32_t (*rd)(int region, uint32_t offset);
	void (*wr)(int region, uint32_t offset, uint32_t value);
	void (*delay_us)(uint32_t us);
};
struct kb_slice_state {
	uint32_t status_before, attr0_before, attr1_before, status_after, attr0, attr1, polls;
};
struct kb_state {
	uint32_t level, hw_info, status0, banks, dis0, pcb0, wrsc0, dis1, pcb1, wrsc1, touched, slices_read;
	struct kb_slice_state s[KB_SLICES];
};

static inline int
kb_in_level(const struct kb_slice *s, uint32_t level)
{
	return s->level <= level;
}

static inline uint32_t
kb_attr1(const struct kb_slice *s)
{
	return ((s->kib * 1024u / KB_BANKS / 64u) << 16) | (s->priority << 4) | (s->fixed << 3);
}

static inline uint32_t
kb_attr0(const struct kb_slice *s)
{
	(void)s;
	return 0xfffu << 16;
}

static uint32_t
kb_mask(uint32_t level, int what)       /* 0 the slices, 1 their retain bits, 2 their write-SCID bits */
{
	uint32_t m = 0;
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		const struct kb_slice *s = &kb_slices[i];
		if (kb_in_level(s, level) && (what == 0 || (what == 1 && s->retain) || (what == 2 && s->wrsc))) {
			m |= 1u << s->id;
		}
	}
	return m;
}

/* An aligned offset whose 4 bytes lie inside its region's mapping */
static inline int
kb_offset_ok(int region, uint32_t offset)
{
	return region >= 0 && region < KB_REGIONS && (offset & 3u) == 0 && offset <= kb_size[region] - 4u;
}

/* The only stores: the level's table words with their values, its ACT_CTRL with 3 or 2, the three global words */
static int
kb_write_ok(int region, uint32_t offset, uint32_t value, uint32_t level)
{
	if (region != KB_BCAST || !kb_offset_ok(region, offset) || (level != 1 && level != 2)) {
		return 0;
	}
	if (offset == KB_DIS_CAP || offset == KB_PCB_ACT || offset == KB_WRSC_EN) {
		return 1;
	}
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		const struct kb_slice *s = &kb_slices[i];
		if (!kb_in_level(s, level)) {
			continue;
		}
		if ((offset == KB_ATTR1n(s->id) && value == kb_attr1(s)) || (offset == KB_ATTR0n(s->id) && value == kb_attr0(s)) ||
		    (offset == KB_ACT_CTRLn(s->id) && (value == KB_ACTIVATE || value == KB_TRIGGER_OFF))) {
			return 1;
		}
	}
	return 0;
}

static int
kb_put(const struct kb_ops *o, uint32_t offset, uint32_t value)
{
	o->wr(KB_BCAST, offset, value);
	return o->rd(KB_BCAST, offset) == value;
}

static int
kb_setup(const struct kb_ops *o, uint32_t level, struct kb_state *st)
{
	memset(st, 0, sizeof(*st));
	st->level = level;
	if (level != 1 && level != 2) {
		return KB_NO_LEVEL;
	}
	st->hw_info = o->rd(KB_BCAST, KB_HW_INFO);
	st->status0 = o->rd(KB_BANK0, KB_STATUS0);
	st->banks = (st->status0 >> 28) & 0xfu;
	if (st->hw_info != KB_VERSION || st->banks != KB_BANKS) {
		return KB_NOT_THIS;
	}
	st->dis0 = o->rd(KB_BCAST, KB_DIS_CAP);
	st->pcb0 = o->rd(KB_BCAST, KB_PCB_ACT);
	st->wrsc0 = o->rd(KB_BCAST, KB_WRSC_EN);
	int fresh = 1;
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		const struct kb_slice *s = &kb_slices[i];
		if (!kb_in_level(s, level)) {
			continue;
		}
		struct kb_slice_state *x = &st->s[i];
		x->status_before = o->rd(KB_BCAST, KB_STATUSn(s->id));
		x->attr0_before = o->rd(KB_BCAST, KB_ATTR0n(s->id));
		x->attr1_before = o->rd(KB_BCAST, KB_ATTR1n(s->id));
		st->slices_read |= 1u << i;
		if (x->status_before != 2u || x->attr0_before || x->attr1_before) {
			fresh = 0;
		}
	}
	if (!fresh) {
		return KB_NOT_FRESH;
	}
	st->touched = 1;
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		const struct kb_slice *s = &kb_slices[i];
		if (!kb_in_level(s, level)) {
			continue;
		}
		if (!kb_put(o, KB_ATTR1n(s->id), kb_attr1(s)) || !kb_put(o, KB_ATTR0n(s->id), kb_attr0(s))) {
			return KB_TABLE;
		}
		st->s[i].attr1 = kb_attr1(s);
		st->s[i].attr0 = kb_attr0(s);
	}
	const uint32_t mine = kb_mask(level, 0);
	const int globals = kb_put(o, KB_DIS_CAP, st->dis0 & ~mine) &&
	    kb_put(o, KB_PCB_ACT, (st->pcb0 & ~mine) | kb_mask(level, 1)) &&
	    kb_put(o, KB_WRSC_EN, (st->wrsc0 & ~mine) | kb_mask(level, 2));
	st->dis1 = o->rd(KB_BCAST, KB_DIS_CAP);
	st->pcb1 = o->rd(KB_BCAST, KB_PCB_ACT);
	st->wrsc1 = o->rd(KB_BCAST, KB_WRSC_EN);
	if (!globals) {
		return KB_GLOBAL;
	}
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		const struct kb_slice *s = &kb_slices[i];
		if (!kb_in_level(s, level)) {
			continue;
		}
		struct kb_slice_state *x = &st->s[i];
		o->wr(KB_BCAST, KB_ACT_CTRLn(s->id), KB_ACTIVATE);
		o->wr(KB_BCAST, KB_ACT_CTRLn(s->id), KB_TRIGGER_OFF);
		uint32_t v = o->rd(KB_BCAST, KB_STATUSn(s->id));
		while ((v & 2u) && x->polls < KB_POLLS) {
			o->delay_us(1);
			x->polls++;
			v = o->rd(KB_BCAST, KB_STATUSn(s->id));
		}
		x->status_after = v;
		if (v & 2u) {
			return KB_UNFINISHED;
		}
	}
	return KB_OK;
}

static void
kb_print(const struct kb_state *st, int result, uint32_t gpu_level, uint32_t refused, unsigned long long us)
{
	printf("KEBAB LLCC BOOT: level %u; hw_info 0x%08x, %u banks; before: dis_cap 0x%08x pcb 0x%08x wrsc 0x%08x\n",
	    st->level, st->hw_info, st->banks, st->dis0, st->pcb0, st->wrsc0);
	for (uint32_t i = 0; i < KB_SLICES; i++) {
		if (!(st->slices_read & (1u << i))) {
			continue;
		}
		const struct kb_slice_state *x = &st->s[i];
		printf("KEBAB LLCC BOOT: slice %2u %-7s status 0x%08x -> 0x%08x after %u polls; attr1 0x%08x attr0 0x%08x "
		    "(were 0x%08x 0x%08x)\n", kb_slices[i].id, kb_slices[i].name, x->status_before, x->status_after, x->polls,
		    x->attr1, x->attr0, x->attr1_before, x->attr0_before);
	}
	printf("KEBAB LLCC BOOT: end; result %d (0 on, 1 not this cache, 2 not as the boot left it, 3 a table word, "
	    "4 a global word, 5 an activation unfinished, 6 no such level); after: dis_cap 0x%08x pcb 0x%08x wrsc 0x%08x; "
	    "gpu level %u; touched %u; refused %u; us %llu\n", result, st->dis1, st->pcb1, st->wrsc1, gpu_level,
	    st->touched, refused, us);
}

#ifndef KEBAB_LLCC_BOOT_HOST
uint32_t kebab_llcc_gpu_level;          /* read by GPUVM and GPUCP (kebab 0098) */
static const unsigned long long kb_pa[KB_REGIONS] = { KB_BANK0_PA, KB_BCAST_PA };
static vm_offset_t kb_base[KB_REGIONS];
static uint32_t kb_refused, kb_level_now;

static uint32_t
kb_rd(int region, uint32_t offset)
{
	if (!kb_offset_ok(region, offset) || kb_base[region] == 0) {
		++kb_refused;
		return 0;
	}
	uint32_t value;
	__asm__ volatile ("ldr %w0, [%1]" : "=r"(value) : "r"(kb_base[region] + offset) : "memory");
	return value;
}

static void
kb_wr(int region, uint32_t offset, uint32_t value)
{
	if (!kb_write_ok(region, offset, value, kb_level_now) || kb_base[region] == 0) {
		++kb_refused;
		return;
	}
	__asm__ volatile ("str %w0, [%1]\n\tdsb sy" : : "r"(value), "r"(kb_base[region] + offset) : "memory");
}

static void
kb_delay(uint32_t us)
{
	delay((int)us);
}

int kebab_llcc_boot(uint32_t level);
int
kebab_llcc_boot(uint32_t level)
{
	static uint32_t once;
	static struct kb_state st;
	if (__atomic_exchange_n(&once, 1, __ATOMIC_ACQ_REL)) {
		printf("KEBAB LLCC BOOT: once a boot; refused\n");
		return KB_NO_LEVEL;
	}
	const uint64_t begin = mach_absolute_time();
	for (int r = 0; r < KB_REGIONS; r++) {
		kb_base[r] = ml_io_map(kb_pa[r], kb_size[r]);
	}
	if (!kb_base[KB_BANK0] || !kb_base[KB_BCAST]) {
		printf("KEBAB LLCC BOOT: level %u; no mapping; nothing read\n", level);
		return KB_NOT_THIS;
	}
	const struct kb_ops ops = { kb_rd, kb_wr, kb_delay };
	kb_level_now = level;
	kb_refused = 0;
	const int result = kb_setup(&ops, level, &st);
	kb_level_now = 0;
	const uint32_t gpu = result == KB_OK && kb_refused == 0 ? level : 0;
	__atomic_store_n(&kebab_llcc_gpu_level, gpu, __ATOMIC_RELEASE);
	uint64_t ns = 0;
	absolutetime_to_nanoseconds(mach_absolute_time() - begin, &ns);
	kb_print(&st, result, gpu, kb_refused, (unsigned long long)(ns / 1000));
	return result;
}
#endif
