/*
 * bsd/dev/kebab_wifi_smmu.c -- kebab 0012: the QCA6390's view of memory. Its DMA goes through the
 * application processors' SMMU (apps-smmu@15000000, an MMU-500 behind the hypervisor) as stream
 * 0x1c01 (dt iommu-map of qcom,pcie@1c00000: BDF 0x100), and ath11k gives QCA6390 a 32-bit DMA mask
 * while this kernel's RAM is above 4 GiB, so the stream needs a stage-1 context with our own page
 * tables: addresses from 0xa0000000, 256 MiB (dt qcom,iommu-dma-addr-pool of cnss_pci_iommu_group).
 * Wi-Fi milestone 2a.
 *
 * Adapted from the OnePlus 8 HackiOS port, Evsio0n/instantnoodle-xnu 7ae24f5,
 * xnu/files/bsd/dev/hk_wifi.c radio_space_* (APSL-2.0): the formats, the order of programming and
 * what that phone's hypervisor granted (a match register with mask 0, a context of our own). Rules
 * kept from it:
 *   - only a match register that is not valid, and the lowest context that no valid match register
 *     sends a stream to, are taken, and the global registers are read back to see what the
 *     hypervisor made of them;
 *   - the display's context is never read: on this SoC that read alone is a crash dump. On the 8T
 *     the display's stream goes to context 5 (fork docs/CONTINUOUS-6-7-8.md), so 5 is excluded
 *     whether or not a match register names it;
 *   - everything written is put back and read back on the way off.
 * The page-table pool is one physically contiguous, permanent allocation (16 KiB kernel pages,
 * 4 KiB SMMU tables inside them), so a table's physical address is an offset from one base.
 *
 * Console: WIFISMMU? (read-only: global registers and the match table; no context register is
 * read), WIFISMMUT (trial: the context with empty tables switched on, verified, then taken back).
 */
#if defined(KEBAB)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <kern/clock.h>
#include <mach/vm_param.h>
#include <machine/machine_routines.h>
#include <vm/pmap.h>
#include <vm/vm_kern.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern ppnum_t pmap_find_phys(pmap_t pmap, addr64_t va);       /* as kebab_ufs.c declares it */
extern void kebab_usb_log_flush(void);

#define say(...) printf("KEBAB WIFI SMMU: " __VA_ARGS__)

#define SMMU_PHYS               0x15000000ul    /* dt reg: 1 MiB */
#define SMMU_SCR0               0x000           /* bit 0 client bypass/off, bit 3 16-bit streams, bit 10 unmatched faults */
#define SMMU_IDR0               0x020           /* [7:0] stream match registers */
#define SMMU_IDR1               0x024           /* bit 31 64K pages, [30:28] log2(pages)-1, [7:0] contexts */
#define SMMU_SGFSR              0x048
#define SMMU_SGFSYNR0           0x050
#define SMMU_SGFSYNR1           0x054
#define SMMU_SMR(n)             (0x800 + 4 * (n))       /* bit 31 valid, [30:16] mask, [14:0] stream */
#define SMMU_S2CR(n)            (0xc00 + 4 * (n))       /* [17:16] 0 translate 1 bypass 2 fault, [7:0] context */
#define SMMU_CBAR(n)            (4 * (n))               /* in the second page */
#define SMMU_CBAR_STAGE_1       (1u << 16 | 3u << 8 | 0xfu << 12)
#define SMMU_CBA2R(n)           (0x800 + 4 * (n))
#define SMMU_CBA2R_64_BIT       1
#define SMMU_CB_SCTLR           0x00
#define SMMU_CB_TCR2            0x10
#define SMMU_CB_TTBR0           0x20
#define SMMU_CB_TTBR1           0x28
#define SMMU_CB_TCR             0x30
#define SMMU_CB_MAIR0           0x38
#define SMMU_CB_MAIR1           0x3c
#define SMMU_CB_FSR             0x58
#define SMMU_CB_FAR             0x60
#define SMMU_CB_FSYNR0          0x68
#define SMMU_CB_TLBIASID        0x610
#define SMMU_CB_TLBSYNC         0x7f0
#define SMMU_CB_TLBSTATUS       0x7f4
#define SMMU_SCTLR_ON           (1u << 0 | 1u << 1 | 1u << 2 | 1u << 5 | 1u << 8 | 1u << 12)  /* faults recorded, no IRQ, no stall */
#define SMMU_TCR_39_BITS        (25u | 1u << 8 | 1u << 10 | 3u << 12 | 1u << 23)               /* 4K granule, cached walks */
#define SMMU_TCR2               (1u | 1u << 4 | 7u << 15)                                      /* 36-bit PA, 16-bit ASID */
#define SMMU_MAIR0              0xf404ff44      /* Linux's: 0 uncached, 1 cached, 2 device */
#define SMMU_FSR_ALL            0xc00001fe
#define DISPLAY_CONTEXT         5u
#define FIRST_CONTEXT           7u

#define RADIO_STREAM            0x1c01u
#define RADIO_ADDRESSES         0xa0000000ull
#define RADIO_ADDRESSES_SIZE    0x10000000ull
#define RADIO_TABLES            48u             /* of 4K: root, a second level, and 2 MiB of addresses each other */
#define RADIO_TABLE_BYTES       (RADIO_TABLES * 4096u)
#define PTE_ADDRESS             0x0000fffffffff000ull
#define RADIO_PTE               (3ull | 1ull << 6 | 2ull << 8 | 1ull << 10 | 1ull << 11)       /* MAIR 0: uncached, as Linux maps a device's DMA */
#define RADIO_PTE_DEVICE        (RADIO_PTE | 2ull << 2 | 1ull << 53 | 1ull << 54)              /* MAIR 2: device, never executed */

static struct {
	vm_offset_t global, second, context_regs;
	uint32_t page, pages, matches, contexts;
	bool found, on, attempted;
	uint32_t match, context;
	uint32_t old_smr, old_s2cr, old_sctlr;
	vm_offset_t tables;
	uint64_t tables_pa;
	uint32_t table_count;
	uint64_t next;
} rs;

static inline uint32_t
rd(vm_offset_t a)
{
	return *(volatile uint32_t *)a;
}

static inline void
wr(vm_offset_t a, uint32_t v)
{
	*(volatile uint32_t *)a = v;
	__asm__ volatile ("dsb sy" ::: "memory");
}

static bool
map_global(void)
{
	if (rs.global == 0) {
		rs.global = ml_io_map(SMMU_PHYS, 0x1000);
	}
	return rs.global != 0;
}

/* Global facts; false if this SMMU is not the one the code is written for. */
static bool
read_globals(uint32_t *scr0_out)
{
	uint32_t scr0 = rd(rs.global + SMMU_SCR0), idr0 = rd(rs.global + SMMU_IDR0), idr1 = rd(rs.global + SMMU_IDR1);

	*scr0_out = scr0;
	rs.matches = idr0 & 0xff;
	rs.contexts = idr1 & 0xff;
	rs.page = idr1 >> 31 ? 0x10000 : 0x1000;
	rs.pages = 2u << (idr1 >> 28 & 7);
	say("SCR0 0x%08x IDR0 0x%08x IDR1 0x%08x: %u match registers, %u contexts, %u pages of 0x%x before the contexts; "
	    "unmatched streams %s; %s stream numbers\n", scr0, idr0, idr1, rs.matches, rs.contexts, rs.pages, rs.page,
	    scr0 & 1u << 10 ? "fault" : "bypass", scr0 & 1u << 3 ? "16-bit" : "15-bit");
	if (scr0 & 1u << 3) {
		say("16-bit stream numbering is not what this code is written for\n");
		return false;
	}
	if (2 * rs.pages * rs.page != 0x100000) {
		say("the SMMU's size is not the device tree's 1 MiB; nothing is looked for\n");
		return false;
	}
	return true;
}

/* The match table: which contexts are referenced, the first free register, the radio's coverage. Read only. */
static bool
survey(bool verbose)
{
	bool used[256] = { false };
	uint32_t scr0, valid = 0, covering = 0, match = ~0u, context, old_smr = 0, old_s2cr = 0;

	if (!map_global() || !read_globals(&scr0)) {
		return false;
	}
	used[DISPLAY_CONTEXT] = true;
	for (uint32_t n = 0; n < rs.matches && SMMU_SMR(n) < 0xc00; n++) {
		uint32_t smr = rd(rs.global + SMMU_SMR(n)), s2cr = rd(rs.global + SMMU_S2CR(n));
		uint32_t stream = smr & 0x7fff, mask = smr >> 16 & 0x7fff;

		if (smr >> 31) {
			valid++;
			used[s2cr & 0xff] = true;
			if (verbose) {
				say("SMR %u: stream 0x%x mask 0x%x, S2CR 0x%08x (%s, context %u)\n", n, stream, mask, s2cr,
				    (s2cr >> 16 & 3) == 0 ? "translate" : (s2cr >> 16 & 3) == 1 ? "bypass" : "fault", s2cr & 0xff);
			}
			if (((stream ^ RADIO_STREAM) & ~mask) == 0) {
				covering++;
				say("SMR %u covers the radio's stream 0x%x%s\n", n, RADIO_STREAM,
				    rs.on && n == rs.match ? " (ours, context on)" : " (NOT ours)");
			}
		} else if (match == ~0u) {
			match = n;
			old_smr = smr;
			old_s2cr = s2cr;
		}
	}
	/* from context 7 up: on this SoC the OnePlus 8 port never reads 4 (once the display's) and took 7 */
	for (context = FIRST_CONTEXT; context < rs.contexts && used[context]; context++) {
	}
	say("%u of %u match registers valid, %u cover stream 0x%x; first free register %d, first unreferenced context from %u: "
	    "%d (display context %u excluded, never read)\n", valid, rs.matches, covering, RADIO_STREAM,
	    match == ~0u ? -1 : (int)match, FIRST_CONTEXT, context >= rs.contexts ? -1 : (int)context, DISPLAY_CONTEXT);
	if (rs.found) {
		return true;            /* the pair is already chosen (and maybe on): a survey only reports */
	}
	if (covering != 0 || match == ~0u || context >= rs.contexts) {
		say("no clean register/context pair for the radio\n");
		return false;
	}
	rs.match = match;
	rs.context = context;
	rs.old_smr = old_smr;
	rs.old_s2cr = old_s2cr;
	return true;
}

/* The candidate context's own registers (never the display's), and a refusal if somebody has it on. */
static bool
find(void)
{
	if (rs.found) {
		return true;
	}
	if (!survey(false)) {
		return false;
	}
	rs.second = ml_io_map(SMMU_PHYS + rs.page, 0x1000);
	rs.context_regs = ml_io_map(SMMU_PHYS + (rs.pages + rs.context) * rs.page, 0x1000);
	if (rs.second == 0 || rs.context_regs == 0) {
		say("cannot map the context registers\n");
		return false;
	}
	rs.old_sctlr = rd(rs.context_regs + SMMU_CB_SCTLR);
	say("context %u (registers at 0x%lx): CBAR 0x%08x CBA2R 0x%08x SCTLR 0x%08x TTBR0 0x%08x FSR 0x%08x\n", rs.context,
	    SMMU_PHYS + (rs.pages + rs.context) * rs.page, rd(rs.second + SMMU_CBAR(rs.context)),
	    rd(rs.second + SMMU_CBA2R(rs.context)), rs.old_sctlr, rd(rs.context_regs + SMMU_CB_TTBR0),
	    rd(rs.context_regs + SMMU_CB_FSR));
	if (rs.old_sctlr & 1) {
		say("CONTEXT %u IS ON although no stream goes to it: somebody's; left alone\n", rs.context);
		return false;
	}
	rs.found = true;
	return true;
}

/* ---- page tables (4K granule, 3 levels, 39-bit addresses) ---------------------------------------- */

static uint64_t *
table(uint32_t n)
{
	return (uint64_t *)(rs.tables + 4096u * n);
}

static uint64_t
table_pa(uint32_t n)
{
	return rs.tables_pa + 4096ull * n;
}

static uint64_t *
next_level(uint64_t *entry)
{
	if (*entry & 1) {
		for (uint32_t i = 0; i < rs.table_count; i++) {
			if (table_pa(i) == (*entry & PTE_ADDRESS)) {
				return table(i);
			}
		}
		return NULL;
	}
	if (rs.table_count == RADIO_TABLES) {
		return NULL;
	}
	*entry = table_pa(rs.table_count) | 3;
	return table(rs.table_count++);
}

static bool
tables_ready(void)
{
	ppnum_t pn;

	if (rs.tables != 0) {
		return true;
	}
	if (kmem_alloc_contig(kernel_map, &rs.tables, round_page(RADIO_TABLE_BYTES), PAGE_MASK, 0, 0,
	    KMA_DATA | KMA_ZERO | KMA_PERMANENT, VM_KERN_MEMORY_IOKIT) != KERN_SUCCESS) {
		say("no memory for the page tables\n");
		rs.tables = 0;
		return false;
	}
	pn = pmap_find_phys(kernel_pmap, (addr64_t)rs.tables);
	if (pn == 0) {
		return false;
	}
	rs.tables_pa = ptoa_64(pn);
	for (vm_size_t off = 0; off < round_page(RADIO_TABLE_BYTES); off += PAGE_SIZE) {
		ppnum_t page = pmap_find_phys(kernel_pmap, (addr64_t)(rs.tables + off));

		if (page == 0 || ptoa_64(page) != rs.tables_pa + off) {
			say("the page-table pool is not contiguous\n");
			return false;
		}
	}
	rs.table_count = 1;
	return true;
}

static void
tables_clean(void)
{
	for (vm_offset_t line = rs.tables; line < rs.tables + RADIO_TABLE_BYTES; line += 64) {
		__asm__ volatile ("dc civac, %0" : : "r" (line) : "memory");
	}
	__asm__ volatile ("dsb sy" ::: "memory");
}

/* (the tables are cleaned to memory by the caller) */
static bool
enter_raw(uint64_t iova, uint64_t pa, uint64_t size, uint64_t attributes)
{
	for (uint64_t off = 0; off < size; off += 4096) {
		uint64_t at = iova + off;
		uint64_t *level2 = next_level(&table(0)[at >> 30 & 0x1ff]);
		uint64_t *level3 = level2 == NULL ? NULL : next_level(&level2[at >> 21 & 0x1ff]);

		if (level3 == NULL) {
			say("no page table left for 0x%llx\n", at);
			return false;
		}
		level3[at >> 12 & 0x1ff] = (pa + off) | attributes;
	}
	return true;
}

static bool
enter(uint64_t iova, uint64_t pa, uint64_t size, uint64_t attributes)
{
	bool entered = enter_raw(iova, pa, size, attributes);

	tables_clean();
	return entered;
}

/* ---- the context on and off ---------------------------------------------------------------------- */

static void
faults(void)
{
	uint32_t status, global;

	if (!rs.on) {
		return;
	}
	status = rd(rs.context_regs + SMMU_CB_FSR);
	global = rd(rs.global + SMMU_SGFSR);
	if ((status & SMMU_FSR_ALL) == 0 && global == 0) {
		say("no faults (context %u FSR 0x%x, SGFSR 0)\n", rs.context, status);
		return;
	}
	say("FAULT: context %u FSR 0x%x FAR 0x%llx FSYNR0 0x%x; SGFSR 0x%x SGFSYNR0 0x%x SGFSYNR1 0x%x\n", rs.context, status,
	    (uint64_t)rd(rs.context_regs + SMMU_CB_FAR + 4) << 32 | rd(rs.context_regs + SMMU_CB_FAR),
	    rd(rs.context_regs + SMMU_CB_FSYNR0), global, rd(rs.global + SMMU_SGFSYNR0), rd(rs.global + SMMU_SGFSYNR1));
}

static bool
context_on(void)
{
	uint32_t sees = 1u << 31 | RADIO_STREAM;        /* mask 0: the hypervisor refuses a mask */
	uint64_t root = table_pa(0) | (uint64_t)rs.context << 48;

	say("WRITING: context %u gets our tables (root 0x%llx) and match register %u sends stream 0x%x to it; before: "
	    "SMR 0x%x S2CR 0x%x SCTLR 0x%x\n", rs.context, table_pa(0), rs.match, RADIO_STREAM, rs.old_smr, rs.old_s2cr,
	    rs.old_sctlr);
	kebab_usb_log_flush();
	rs.attempted = true;
	wr(rs.context_regs + SMMU_CB_SCTLR, 0);
	wr(rs.second + SMMU_CBA2R(rs.context), SMMU_CBA2R_64_BIT);
	wr(rs.second + SMMU_CBAR(rs.context), SMMU_CBAR_STAGE_1);
	wr(rs.context_regs + SMMU_CB_TCR2, SMMU_TCR2);
	wr(rs.context_regs + SMMU_CB_TCR, SMMU_TCR_39_BITS);
	wr(rs.context_regs + SMMU_CB_TTBR0, (uint32_t)root);
	wr(rs.context_regs + SMMU_CB_TTBR0 + 4, (uint32_t)(root >> 32));
	wr(rs.context_regs + SMMU_CB_TTBR1, 0);
	wr(rs.context_regs + SMMU_CB_TTBR1 + 4, 0);
	wr(rs.context_regs + SMMU_CB_MAIR0, SMMU_MAIR0);
	wr(rs.context_regs + SMMU_CB_MAIR1, 0);
	wr(rs.context_regs + SMMU_CB_FSR, SMMU_FSR_ALL);
	wr(rs.context_regs + SMMU_CB_TLBIASID, rs.context);
	wr(rs.context_regs + SMMU_CB_TLBSYNC, 1);
	for (unsigned ms = 0; rd(rs.context_regs + SMMU_CB_TLBSTATUS) & 1; ms++) {
		if (ms == 100) {
			say("the TLB sync does not finish\n");
			return false;
		}
		delay(1000);
	}
	wr(rs.context_regs + SMMU_CB_SCTLR, SMMU_SCTLR_ON);
	rs.on = true;
	wr(rs.global + SMMU_S2CR(rs.match), rs.context);
	wr(rs.global + SMMU_SMR(rs.match), sees);
	if (rd(rs.global + SMMU_SMR(rs.match)) != sees || (rd(rs.global + SMMU_S2CR(rs.match)) & 0x300ff) != rs.context ||
	    (rd(rs.second + SMMU_CBAR(rs.context)) & 0x30000) != (SMMU_CBAR_STAGE_1 & 0x30000) ||
	    !(rd(rs.context_regs + SMMU_CB_SCTLR) & 1) || rd(rs.context_regs + SMMU_CB_TTBR0) != (uint32_t)root ||
	    rd(rs.context_regs + SMMU_CB_TTBR0 + 4) != (uint32_t)(root >> 32)) {
		say("THE SMMU DID NOT TAKE IT: SMR 0x%x S2CR 0x%x CBAR 0x%x SCTLR 0x%x TTBR0 0x%x_%08x\n",
		    rd(rs.global + SMMU_SMR(rs.match)), rd(rs.global + SMMU_S2CR(rs.match)), rd(rs.second + SMMU_CBAR(rs.context)),
		    rd(rs.context_regs + SMMU_CB_SCTLR), rd(rs.context_regs + SMMU_CB_TTBR0 + 4), rd(rs.context_regs + SMMU_CB_TTBR0));
		return false;
	}
	say("STREAM 0x%x NOW GOES THROUGH CONTEXT %u with our tables (TCR 0x%x TCR2 0x%x CBA2R 0x%x)\n", RADIO_STREAM, rs.context,
	    rd(rs.context_regs + SMMU_CB_TCR), rd(rs.context_regs + SMMU_CB_TCR2), rd(rs.second + SMMU_CBA2R(rs.context)));
	faults();
	return true;
}

static bool
context_off(void)
{
	bool ok;

	if (!rs.on && !rs.attempted) {
		return true;
	}
	faults();
	wr(rs.global + SMMU_SMR(rs.match), rs.old_smr);
	wr(rs.global + SMMU_S2CR(rs.match), rs.old_s2cr);
	wr(rs.context_regs + SMMU_CB_SCTLR, rs.old_sctlr);
	ok = rd(rs.global + SMMU_SMR(rs.match)) == rs.old_smr && rd(rs.global + SMMU_S2CR(rs.match)) == rs.old_s2cr &&
	    rd(rs.context_regs + SMMU_CB_SCTLR) == rs.old_sctlr;
	if (ok) {
		rs.on = rs.attempted = false;
	}
	say("put back as found: %s (SMR %u 0x%x, S2CR 0x%x, context %u SCTLR 0x%x)\n", ok ? "verified" : "FAILED", rs.match,
	    rd(rs.global + SMMU_SMR(rs.match)), rd(rs.global + SMMU_S2CR(rs.match)), rs.context,
	    rd(rs.context_regs + SMMU_CB_SCTLR));
	return ok;
}

/* ---- for the Wi-Fi driver ------------------------------------------------------------------------ */

/* The stream through our context (empty tables at first); true if it is on. */
bool kebab_wifi_smmu_on(void);
bool
kebab_wifi_smmu_on(void)
{
	if (rs.on) {
		return true;
	}
	return find() && tables_ready() && context_on();
}

/* Our memory at `pa` behind the radio's next addresses; *iova gets the first. device: MAIR 2, for the MSI page. */
bool kebab_wifi_smmu_map(uint64_t pa, uint64_t size, bool device, uint64_t *iova);
bool
kebab_wifi_smmu_map(uint64_t pa, uint64_t size, bool device, uint64_t *iova)
{
	size = (size + 4095) & ~4095ull;
	if (!rs.on || (pa & 4095) != 0 || rs.next + size > RADIO_ADDRESSES_SIZE) {
		return false;
	}
	*iova = RADIO_ADDRESSES + rs.next;
	if (!enter(*iova, pa, size, device ? RADIO_PTE_DEVICE : RADIO_PTE)) {
		return false;
	}
	rs.next += size;
	wr(rs.context_regs + SMMU_CB_TLBIASID, rs.context);
	wr(rs.context_regs + SMMU_CB_TLBSYNC, 1);
	for (unsigned us = 0; rd(rs.context_regs + SMMU_CB_TLBSTATUS) & 1 && us < 100000; us += 10) {
		delay(10);
	}
	say("radio sees %llu KiB of ours (0x%llx) at 0x%llx%s\n", size >> 10, pa, *iova, device ? " (device page)" : "");
	return true;
}

/* The same, at the radio's next address that is a multiple of `align` (a power of two), as Linux's DMA API
 * gives a size-aligned address; the addresses skipped stay unmapped. */
/* The radio's next address moved on to a multiple of `align` (a power of two); the addresses skipped stay unmapped. */
bool kebab_wifi_smmu_align(uint64_t align);
bool
kebab_wifi_smmu_align(uint64_t align)
{
	uint64_t next;

	if (align < 4096 || (align & (align - 1)) != 0) {
		return false;
	}
	next = (rs.next + align - 1) & ~(align - 1);
	if (!rs.on || next > RADIO_ADDRESSES_SIZE) {
		return false;
	}
	rs.next = next;
	return true;
}

bool kebab_wifi_smmu_map_aligned(uint64_t pa, uint64_t size, uint64_t align, uint64_t *iova);
bool
kebab_wifi_smmu_map_aligned(uint64_t pa, uint64_t size, uint64_t align, uint64_t *iova)
{
	return kebab_wifi_smmu_align(align) && kebab_wifi_smmu_map(pa, size, false, iova);
}

/* Pages of ours that are not one piece, at the radio's next addresses, one after the other (kebab 0014: the
 * Wi-Fi driver's memory when it cannot be had in one piece). */
bool kebab_wifi_smmu_map_pages(const uint64_t *pa, uint32_t count, uint64_t page, uint64_t *iova);
bool
kebab_wifi_smmu_map_pages(const uint64_t *pa, uint32_t count, uint64_t page, uint64_t *iova)
{
	uint64_t size = (uint64_t)count * page;
	bool entered = true;

	if (!rs.on || page < 4096 || (page & 4095) != 0 || count == 0 || rs.next + size > RADIO_ADDRESSES_SIZE) {
		return false;
	}
	*iova = RADIO_ADDRESSES + rs.next;
	for (uint32_t i = 0; i < count && entered; i++) {
		entered = (pa[i] & 4095) == 0 && enter_raw(*iova + (uint64_t)i * page, pa[i], page, RADIO_PTE);
	}
	tables_clean();
	if (!entered) {
		return false;
	}
	rs.next += size;
	wr(rs.context_regs + SMMU_CB_TLBIASID, rs.context);
	wr(rs.context_regs + SMMU_CB_TLBSYNC, 1);
	for (unsigned us = 0; rd(rs.context_regs + SMMU_CB_TLBSTATUS) & 1 && us < 100000; us += 10) {
		delay(10);
	}
	say("radio sees %llu KiB of ours in %u pieces at 0x%llx\n", size >> 10, count, *iova);
	return true;
}

void kebab_wifi_smmu_faults(void);
void
kebab_wifi_smmu_faults(void)
{
	faults();
}

bool kebab_wifi_smmu_off(void);
bool
kebab_wifi_smmu_off(void)
{
	return context_off();
}

/* ---- console ------------------------------------------------------------------------------------- */

void kebab_wifi_smmu_report(void);
void
kebab_wifi_smmu_report(void)
{
	say("=== read-only survey: global registers and match table; no context register is read ===\n");
	(void)survey(true);
	if (rs.on) {
		faults();
	}
	say("survey done; nothing was written\n");
	kebab_usb_log_flush();
}

void kebab_wifi_smmu_trial(void);
void
kebab_wifi_smmu_trial(void)
{
	bool on;

	say("=== trial: a context for stream 0x%x with empty tables, switched on, then taken back ===\n", RADIO_STREAM);
	if (rs.on) {
		say("the context is already on (in use); not a trial\n");
		kebab_usb_log_flush();
		return;
	}
	on = kebab_wifi_smmu_on();
	delay(100000);
	(void)context_off();
	say("%s\n", on ? "THE SMMU GRANTED A CONTEXT FOR THE RADIO'S STREAM, and it was taken back" :
	    "THE SMMU DID NOT GRANT A CONTEXT (see above)");
	kebab_usb_log_flush();
}
#endif /* KEBAB */
