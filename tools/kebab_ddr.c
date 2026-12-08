/* SPDX-License-Identifier: MIT */
/*
 * kebab 0034: DDR? (console 97). Read only: no RPMh vote, no QMP message, no register write.
 *
 * 1. The AOP's DDR statistics. The Android device tree's qcom,ddr-stats node gives the AOP message RAM
 *    base 0x0c300000 and an offset word at 0x0c3f001c. The block uses Linux qcom_stats.c's layout:
 *    magic 0xA1157A75, an entry count, then {name, count, duration} entries. In name, bits 15:8 are the
 *    type (0 a low-power mode, 1 a frequency), bits 31:16 the MHz and bits 4:0 the clock-plan index.
 *    Durations are 19.2 MHz ticks. No "freqsync" QMP message is sent, so the level in use may only
 *    have its time added when it changes; the table is read twice, 1 s apart, to see what moves.
 * 2. Memory bandwidth: a 16 MiB memcpy and a 16 MiB read loop on CPU 0 (A55) and CPU 7 (A77), each
 *    after a 200 ms warm-up so the CPU governor has raised the clock. Buffers well beyond the caches
 *    (4 MiB L3, 3 MiB system cache), so DRAM sets the pace.
 *
 * Every register read goes through ddr_rd32(), one scalar 32-bit LDR. Run 50 showed why: plain volatile
 * reads of two EPSS registers were merged by the compiler into SIMD lane loads (ldr s0 / ld1.s), and the
 * bus answered with a synchronous external abort (panic in ddr_bandwidth, far = EPSS domain 0 + 0x20).
 */
#include <kern/misc_protos.h>
#include <kern/processor.h>
#include <kern/sched_prim.h>
#include <kern/thread.h>
#include <machine/machine_routines.h>
#include <mach/mach_time.h>
#include <vm/vm_kern.h>
#include <string.h>

#define DDR_AOP_MSGRAM      0x0c300000ULL
#define DDR_AOP_MSGRAM_SIZE 0x00100000ULL
#define DDR_INFO_PAGE       0x0c3f0000ULL   /* 16 KiB aligned; the offset word is at +0x1c */
#define DDR_MAGIC           0xA1157A75u
#define DDR_MAX             20u
#define DDR_EPSS_PAGE       0x18590000ULL   /* EPSS domains at +0x1000/+0x2000/+0x3000, state at +0x20 */
#define DDR_BW_BYTES        (16u << 20)

struct ddr_entry {
	uint32_t name, count;
	uint64_t duration;
};

static vm_offset_t ddr_info, ddr_stats, ddr_epss;

static inline uint32_t
ddr_rd32(vm_offset_t address)
{
	uint32_t value;

	__asm__ volatile ("ldr %w0, [%1]" : "=r"(value) : "r"(address) : "memory");
	return value;
}
static uint64_t ddr_stats_pa;

/* 0: read; 1: offset out of range; 2: no mapping; 3: magic differs; 4: count over DDR_MAX. */
static int
ddr_read(struct ddr_entry *e, uint32_t *count, uint32_t *offset, uint32_t *magic)
{
	*count = 0;
	*magic = 0;
	if (ddr_info == 0) {
		ddr_info = ml_io_map(DDR_INFO_PAGE, 0x4000);
		if (ddr_info == 0) {
			return 2;
		}
	}
	*offset = ddr_rd32(ddr_info + 0x1c);
	if (*offset > DDR_AOP_MSGRAM_SIZE - (8 + DDR_MAX * sizeof(*e))) {
		return 1;
	}
	uint64_t pa = DDR_AOP_MSGRAM + *offset;
	uint64_t page = pa & ~0x3fffULL;
	if (ddr_stats == 0 || ddr_stats_pa != page) {
		ddr_stats = ml_io_map(page, 0x8000);   /* the block may cross one 16 KiB boundary */
		ddr_stats_pa = page;
		if (ddr_stats == 0) {
			return 2;
		}
	}
	vm_offset_t w = ddr_stats + (pa - page);
	*magic = ddr_rd32(w);
	if (*magic != DDR_MAGIC) {
		return 3;
	}
	*count = ddr_rd32(w + 4);
	if (*count > DDR_MAX) {
		return 4;
	}
	for (uint32_t i = 0; i < *count; i++) {
		vm_offset_t entry = w + 8 + 16 * i;
		e[i].name = ddr_rd32(entry);
		e[i].count = ddr_rd32(entry + 4);
		e[i].duration = (uint64_t)ddr_rd32(entry + 8) | ((uint64_t)ddr_rd32(entry + 12) << 32);
	}
	return 0;
}

static void
ddr_cpu_mhz(uint32_t mhz[3])
{
	if (ddr_epss == 0) {
		ddr_epss = ml_io_map(DDR_EPSS_PAGE, 0x4000);
	}
	for (unsigned d = 0; d < 3; d++) {
		mhz[d] = ddr_epss ? (ddr_rd32(ddr_epss + 0x1000 * (d + 1) + 0x20) & 0xff) * 192 / 10 : 0;
	}
}

static uint64_t
ddr_mb_per_s(uint64_t bytes, uint64_t abs)
{
	uint64_t ns;

	absolutetime_to_nanoseconds(abs, &ns);
	return ns ? bytes * 1000 / ns : 0;   /* bytes per ns * 1000 = MB/s */
}

static void
ddr_bandwidth(int cpu, uint8_t *a, uint8_t *b)
{
	processor_t target = cpu_to_processor(cpu);
	uint64_t limit, start, now, copy_abs, read_abs, sum = 0;
	uint32_t mhz[3];

	if (target == PROCESSOR_NULL) {
		printf("KEBAB DDR: CPU %d has no processor\n", cpu);
		return;
	}
	processor_t previous = thread_bind(target);
	thread_block(THREAD_CONTINUE_NULL);
	nanoseconds_to_absolutetime(200 * NSEC_PER_MSEC, &limit);
	start = mach_absolute_time();
	do {
		memcpy(b, a, DDR_BW_BYTES);
		now = mach_absolute_time();
	} while (now - start < limit);
	start = mach_absolute_time();
	for (unsigned pass = 0; pass < 8; pass++) {
		memcpy(b, a, DDR_BW_BYTES);
	}
	copy_abs = mach_absolute_time() - start;
	start = mach_absolute_time();
	for (unsigned pass = 0; pass < 8; pass++) {
		const volatile uint64_t *p = (const volatile uint64_t *)(const void *)a;   /* page-aligned buffer */
		uint64_t s0 = 0, s1 = 0, s2 = 0, s3 = 0;
		for (size_t i = 0; i < DDR_BW_BYTES / 8; i += 4) {
			s0 += p[i];
			s1 += p[i + 1];
			s2 += p[i + 2];
			s3 += p[i + 3];
		}
		sum += s0 ^ s1 ^ s2 ^ s3;
	}
	read_abs = mach_absolute_time() - start;
	ddr_cpu_mhz(mhz);
	int ran_on = cpu_number();
	thread_bind(previous);
	thread_block(THREAD_CONTINUE_NULL);
	printf("KEBAB DDR: CPU %d (ran on %d, %s): memcpy %llu MB/s (8 x 16 MiB), read %llu MB/s; clocks now %u/%u/%u MHz (check %llx)\n",
	    cpu, ran_on, cpu >= 4 ? "A77" : "A55",
	    ddr_mb_per_s(8ULL * DDR_BW_BYTES, copy_abs), ddr_mb_per_s(8ULL * DDR_BW_BYTES, read_abs),
	    mhz[0], mhz[1], mhz[2], (unsigned long long)(sum & 0xffff));
}

void kebab_ddr_report(void);
void
kebab_ddr_report(void)
{
	static struct ddr_entry first[DDR_MAX], second[DDR_MAX];
	uint32_t n1, n2, offset, magic;
	int r1 = ddr_read(first, &n1, &offset, &magic);

	printf("KEBAB DDR: AOP DDR stats offset 0x%x magic 0x%08x entries %u -> %d (0 read, 1 offset out of range, 2 no mapping, 3 magic differs, 4 too many)\n",
	    offset, magic, n1, r1);
	if (r1 == 0) {
		delay(1000 * 1000);
		int r2 = ddr_read(second, &n2, &offset, &magic);
		for (uint32_t i = 0; i < n1; i++) {
			uint32_t name = first[i].name;
			uint32_t type = (name >> 8) & 0xff;
			uint64_t ms = first[i].duration / 19200;
			long long dcount = (r2 == 0 && i < n2 && second[i].name == name) ? (long long)second[i].count - first[i].count : -1;
			long long dms = (r2 == 0 && i < n2 && second[i].name == name) ?
			    (long long)((second[i].duration - first[i].duration) / 19200) : -1;
			if (type == 1) {
				printf("KEBAB DDR: freq %4u MHz cp %2u: entered %u times, %llu ms in all; in the next second +%lld entries, +%lld ms\n",
				    name >> 16, name & 0x1f, first[i].count, ms, dcount, dms);
			} else {
				printf("KEBAB DDR: mode 0x%02x (type %u, name 0x%08x): %u times, %llu ms; next second +%lld, +%lld ms\n",
				    name & 0xff, type, name, first[i].count, ms, dcount, dms);
			}
		}
	}

	vm_offset_t a = 0, b = 0;
	if (kmem_alloc(kernel_map, &a, DDR_BW_BYTES, KMA_DATA, VM_KERN_MEMORY_DIAG) != KERN_SUCCESS ||
	    kmem_alloc(kernel_map, &b, DDR_BW_BYTES, KMA_DATA, VM_KERN_MEMORY_DIAG) != KERN_SUCCESS) {
		printf("KEBAB DDR: no 2 x 16 MiB for the bandwidth test\n");
	} else {
		memset((void *)a, 0x5a, DDR_BW_BYTES);
		memset((void *)b, 0, DDR_BW_BYTES);
		ddr_bandwidth(0, (uint8_t *)a, (uint8_t *)b);
		ddr_bandwidth(7, (uint8_t *)a, (uint8_t *)b);
	}
	if (a) {
		kmem_free(kernel_map, a, DDR_BW_BYTES);
	}
	if (b) {
		kmem_free(kernel_map, b, DDR_BW_BYTES);
	}
}
