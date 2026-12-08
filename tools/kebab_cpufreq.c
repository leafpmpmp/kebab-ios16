/*
 * osfmk/kern/kebab_cpufreq.c -- kebab 0021: CPU clocks and a thermal guard for the SM8250.
 *
 * The boot firmware leaves the A55 cluster at 1,516 MHz and the A77 clusters at their lowest steps
 * (710 and 844 MHz), and nothing manages temperature (PLAN.md, phase 8). This drives the three EPSS
 * frequency domains the way Linux's qcom-cpufreq-hw does (epss_soc_data: the step number written to
 * REG_PERF_STATE +0x320; the EPSS firmware sets the voltage) and reads TSENS as Linux's tsens-v2 does
 * (TM +0xA0 + 4n: bits 11:0 signed tenths of a degree, bit 21 valid):
 *
 *   governor  every 20 ms, a domain's load is its busiest CPU's (1 - idle/wall, recount's idle time
 *             counts the idle period in progress); next = 1.25 x load x current, straight to the top above
 *             90 %, down only after 3 quiet periods; the lowest table step at or above it
 *   guard     every 100 ms, the hottest valid CPU sensor (TSENS0 1..14) caps the domains: below 75 C none;
 *             75..90 C the A77 domains from their top down to their bottom; from 90 C the A77 at their
 *             bottom and the A55 no higher than the boot step; from 100 C everything at the bottom. A
 *             sensor still unreadable after 100 reads on three guard ticks in a row counts as 95 C. A cap
 *             comes down at once and goes up one step per 100 ms.
 *
 * /chosen/hios-cpufreq: 1 the governor, 2 every domain at the top its cap allows (a test); absent or 0:
 * nothing is touched, as before. Started from bsdinit_task() (kebab 0015's hook). Console: CPU?.
 */
#if defined(KEBAB)
#include <kern/clock.h>
#include <kern/misc_protos.h>
#include <kern/processor.h>
#include <kern/recount.h>
#include <kern/thread.h>
#include <machine/machine_routines.h>
#include <mach/mach_time.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <string.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern void thread_set_thread_name(thread_t thread, const char *name);
extern void kebab_usb_log_flush(void);

#define DOMAINS                 3
#define ROWS_MOST               40
#define CPUS_MOST               8
#define REG_ENABLE              0x000
#define REG_DOMAIN_STATE        0x020
#define REG_FREQ_LUT            0x100
#define REG_PERF_STATE          0x320
#define TSENS0_TM               0x0c263000ul
#define TSENS1_TM               0x0c265000ul
#define TSENS_STATUS(n)         (0xa0 + 4 * (n))
#define TICK_MS                 20u
#define GUARD_TICKS             5u              /* 100 ms */
#define REPORT_TICKS            1500u           /* 30 s */
#define T_FULL                  750             /* tenths of a degree C */
#define T_LOW                   900
#define T_FLOOR                 1000
#define T_UNREADABLE            950

static const struct {
	uint64_t base;
	unsigned first, last;
	const char *name;
} domain_def[DOMAINS] = {
	{ 0x18591000, 0, 3, "A55 0-3" },
	{ 0x18592000, 4, 6, "A77 4-6" },
	{ 0x18593000, 7, 7, "A77 7" },
};

static struct {
	volatile uint32_t *r;
	unsigned rows, boot, request, cap, quiet, load;   /* load: permille of the busiest CPU, last tick */
	uint32_t mhz[ROWS_MOST];
	uint64_t mhz_ticks, top_ticks, changes, short_reads;
} dom[DOMAINS];

static struct {
	unsigned mode;
	bool started;
	volatile uint32_t *tsens0, *tsens1;
	int hottest, hottest_sensor, window_hottest;   /* tenths of a degree C */
	uint64_t idle[CPUS_MOST], wall[CPUS_MOST];
	uint64_t ticks;
} cf;

static uint32_t
lut_mhz(uint32_t row)
{
	return (row >> 30) ? (row & 0xff) * 192 / 10 : 300;
}

/* One sensor: tenths of a degree, or INT32_MIN when it is not valid. */
static int
tsens_read(volatile uint32_t *tm, unsigned sensor)
{
	uint32_t status;
	int value;

	if (tm == NULL) {
		return INT32_MIN;
	}
	/*
	 * The valid bit is clear for a few bus cycles while a new reading is stored: read again, as Linux's
	 * tsens get_temp_tsens_valid() does (run 26: single reads made the guard see phantom 95 C readings).
	 */
	for (unsigned tries = 0; tries < 100; tries++) {
		status = tm[TSENS_STATUS(sensor) / 4];
		if (status & (1u << 21)) {
			break;
		}
	}
	if (!(status & (1u << 21))) {
		return INT32_MIN;
	}
	value = (int)(status & 0xfff);
	return value & 0x800 ? value - 0x1000 : value;
}

static void
guard(void)
{
	static unsigned invalid_runs[16];
	int hottest = INT32_MIN, where = -1;
	bool unreadable = false;

	for (unsigned s = 1; s <= 14; s++) {
		int t = tsens_read(cf.tsens0, s);

		if (t == INT32_MIN || t < -400 || t > 1500) {
			/* (only a sensor that stays unreadable for three guard ticks counts as hot) */
			unreadable |= ++invalid_runs[s] >= 3;
		} else if ((invalid_runs[s] = 0), t > hottest) {
			hottest = t;
			where = (int)s;
		}
	}
	if (unreadable && hottest < T_UNREADABLE) {
		hottest = T_UNREADABLE;
		where = -1;
	}
	cf.hottest = hottest;
	cf.hottest_sensor = where;
	cf.window_hottest = hottest > cf.window_hottest ? hottest : cf.window_hottest;
	for (unsigned d = 0; d < DOMAINS; d++) {
		unsigned top = dom[d].rows - 1, want;

		if (hottest >= T_FLOOR) {
			want = 0;
		} else if (hottest >= T_LOW) {
			want = d == 0 ? (dom[0].boot < top ? dom[0].boot : top) : 0;
		} else if (hottest >= T_FULL && d != 0) {
			want = top * (unsigned)(T_LOW - hottest) / (T_LOW - T_FULL);
		} else {
			want = top;
		}
		/* down at once, up one step at a time */
		dom[d].cap = want < dom[d].cap ? want : (dom[d].cap < want ? dom[d].cap + 1 : want);
	}
	if (hottest >= T_FLOOR) {
		static uint64_t said_at;

		if (cf.ticks - said_at >= 50 || said_at == 0) {
			said_at = cf.ticks;
			printf("KEBAB CPUFREQ: HOT: %d.%d C at TSENS0 sensor %d: every domain at its lowest step\n",
			    hottest / 10, hottest % 10, where);
		}
	}
}

/* Each CPU's busy permille since the last tick; a domain's load is its busiest CPU's. */
static void
measure(void)
{
	uint64_t now = mach_absolute_time();

	for (unsigned d = 0; d < DOMAINS; d++) {
		dom[d].load = 0;
	}
	for (unsigned i = 0; i < CPUS_MOST; i++) {
		processor_t processor = processor_array[i];
		struct recount_usage usage = { 0 };
		uint64_t idle = 0, d_idle, d_wall;
		unsigned busy;

		if (processor == PROCESSOR_NULL) {
			continue;
		}
		recount_processor_usage(&processor->pr_recount, &usage, &idle);
		d_idle = idle - cf.idle[i];
		d_wall = now - cf.wall[i];
		cf.idle[i] = idle;
		cf.wall[i] = now;
		if (d_wall == 0 || cf.ticks == 0) {
			continue;
		}
		busy = d_idle >= d_wall ? 0 : (unsigned)(1000 - d_idle * 1000 / d_wall);
		for (unsigned d = 0; d < DOMAINS; d++) {
			if (i >= domain_def[d].first && i <= domain_def[d].last && busy > dom[d].load) {
				dom[d].load = busy;
			}
		}
	}
}

static void
govern(void)
{
	for (unsigned d = 0; d < DOMAINS; d++) {
		unsigned top = dom[d].rows - 1, next, chosen;

		if (cf.mode == 2 || dom[d].load > 900) {
			next = top;
		} else {
			uint64_t target = (uint64_t)dom[d].mhz[dom[d].request] * dom[d].load * 125 / 100000;

			for (next = 0; next < top && dom[d].mhz[next] < target; next++) {
			}
		}
		if (next < dom[d].request && ++dom[d].quiet < 3) {
			next = dom[d].request;
		} else if (next >= dom[d].request) {
			dom[d].quiet = 0;
		} else {
			dom[d].quiet = 0;
		}
		chosen = next < dom[d].cap ? next : dom[d].cap;
		if (chosen != dom[d].request || cf.ticks == 0) {
			dom[d].r[REG_PERF_STATE / 4] = chosen;
			__asm__ volatile ("dsb sy" ::: "memory");
			dom[d].changes += chosen != dom[d].request;
			dom[d].request = chosen;
		}
		dom[d].mhz_ticks += dom[d].mhz[chosen];
		dom[d].top_ticks += chosen == top;
	}
}

static void
report_window(void)
{
	uint64_t n = cf.ticks % REPORT_TICKS ? cf.ticks % REPORT_TICKS : REPORT_TICKS;

	printf("KEBAB CPUFREQ: %u s: average %llu/%llu/%llu MHz, at the top %llu/%llu/%llu %%, %llu/%llu/%llu changes; "
	    "hottest %d.%d C; caps %u/%u/%u of %u/%u/%u\n", (unsigned)(n * TICK_MS / 1000),
	    dom[0].mhz_ticks / n, dom[1].mhz_ticks / n, dom[2].mhz_ticks / n,
	    dom[0].top_ticks * 100 / n, dom[1].top_ticks * 100 / n, dom[2].top_ticks * 100 / n,
	    dom[0].changes, dom[1].changes, dom[2].changes, cf.window_hottest / 10, cf.window_hottest % 10,
	    dom[0].cap, dom[1].cap, dom[2].cap, dom[0].rows - 1, dom[1].rows - 1, dom[2].rows - 1);
	for (unsigned d = 0; d < DOMAINS; d++) {
		dom[d].mhz_ticks = dom[d].top_ticks = dom[d].changes = 0;
	}
	cf.window_hottest = INT32_MIN;
}

static void
cpufreq_runs(__unused void *parameter, __unused wait_result_t result)
{
	for (;;) {
		if (cf.ticks % GUARD_TICKS == 0) {
			guard();
		}
		measure();
		govern();
		/* (a read-back below the request: a hardware limit, LMh, lowered it) */
		for (unsigned d = 0; d < DOMAINS; d++) {
			uint32_t now = (dom[d].r[REG_DOMAIN_STATE / 4] & 0xff) * 192 / 10;

			if (cf.ticks % GUARD_TICKS == 1 && now + 20 < dom[d].mhz[dom[d].request]) {
				dom[d].short_reads++;
			}
		}
		cf.ticks++;
		if (cf.ticks % REPORT_TICKS == 0) {
			report_window();
		}
		delay_for_interval(TICK_MS, NSEC_PER_MSEC);
	}
}

void kebab_cpufreq_boot(void);
void
kebab_cpufreq_boot(void)
{
	DTEntry entry;
	const void *data = NULL;
	unsigned int size = 0;
	thread_t thread;

	if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	    SecureDTGetProperty(entry, "hios-cpufreq", &data, &size) == kSuccess && data != NULL && size >= 4) {
		memcpy(&cf.mode, data, 4);
	}
	if (cf.mode != 1 && cf.mode != 2) {
		return;
	}
	cf.tsens0 = (volatile uint32_t *)ml_io_map(TSENS0_TM, 0x1000);
	cf.tsens1 = (volatile uint32_t *)ml_io_map(TSENS1_TM, 0x1000);
	for (unsigned d = 0; d < DOMAINS; d++) {
		volatile uint32_t *r = (volatile uint32_t *)ml_io_map(domain_def[d].base, 0x1000);
		uint32_t prev = 0;

		if (r == NULL || !(r[REG_ENABLE / 4] & 1)) {
			printf("KEBAB CPUFREQ: domain %u (%s) not mapped or not enabled: nothing is changed\n", d, domain_def[d].name);
			return;
		}
		dom[d].r = r;
		for (unsigned j = 0; j < ROWS_MOST; j++) {
			uint32_t mhz = lut_mhz(r[(REG_FREQ_LUT + 4 * j) / 4]);

			if (j > 0 && mhz == prev) {
				break;
			}
			dom[d].mhz[j] = prev = mhz;
			dom[d].rows = j + 1;
		}
		dom[d].boot = r[REG_PERF_STATE / 4];
		if (dom[d].rows < 2 || dom[d].boot >= dom[d].rows) {
			printf("KEBAB CPUFREQ: domain %u (%s): %u table steps, boot step %u: nothing is changed\n", d,
			    domain_def[d].name, dom[d].rows, dom[d].boot);
			return;
		}
		dom[d].request = dom[d].boot;
		dom[d].cap = dom[d].rows - 1;
		printf("KEBAB CPUFREQ: domain %u (%s): %u steps %u..%u MHz, boot step %u = %u MHz\n", d, domain_def[d].name,
		    dom[d].rows, dom[d].mhz[0], dom[d].mhz[dom[d].rows - 1], dom[d].boot, dom[d].mhz[dom[d].boot]);
	}
	cf.window_hottest = INT32_MIN;
	guard();
	printf("KEBAB CPUFREQ: %s; TSENS0 hottest CPU sensor %d.%d C (sensor %d); guard 75/90/100 C\n",
	    cf.mode == 1 ? "governor on" : "TEST: every domain at its top (within the guard)", cf.hottest / 10, cf.hottest % 10,
	    cf.hottest_sensor);
	if (kernel_thread_start(cpufreq_runs, NULL, &thread) != KERN_SUCCESS) {
		printf("KEBAB CPUFREQ: no thread: nothing is changed\n");
		return;
	}
	thread_set_thread_name(thread, "kebab-cpufreq");
	thread_deallocate(thread);
	cf.started = true;
}

/* Console CPU?: what the governor and the guard see now. */
void kebab_cpufreq_report(void);
void
kebab_cpufreq_report(void)
{
	char temps[160];
	size_t at = 0;
	volatile uint32_t *tsens0 = cf.tsens0 ? cf.tsens0 : (volatile uint32_t *)ml_io_map(TSENS0_TM, 0x1000);
	volatile uint32_t *tsens1 = cf.tsens1 ? cf.tsens1 : (volatile uint32_t *)ml_io_map(TSENS1_TM, 0x1000);

	printf("KEBAB CPUFREQ: === CPU? (%s) ===\n", cf.started ? (cf.mode == 1 ? "governor" : "test, at the top") : "not started");
	for (unsigned d = 0; d < DOMAINS && cf.started; d++) {
		printf("KEBAB CPUFREQ: domain %u (%s): step %u = %u MHz asked, %u MHz read back, load %u.%u %%, cap %u of %u, "
		    "%llu reads under the request\n", d, domain_def[d].name, dom[d].request, dom[d].mhz[dom[d].request],
		    (dom[d].r[REG_DOMAIN_STATE / 4] & 0xff) * 192 / 10, dom[d].load / 10, dom[d].load % 10, dom[d].cap,
		    dom[d].rows - 1, dom[d].short_reads);
	}
	for (unsigned s = 0; s < 16 && tsens0 != NULL; s++) {
		int t = tsens_read(tsens0, s);

		at += (size_t)snprintf(temps + at, sizeof(temps) - at, t == INT32_MIN ? " -" : " %d", t == INT32_MIN ? 0 : t / 10);
		if (at >= sizeof(temps)) {
			break;
		}
	}
	printf("KEBAB CPUFREQ: TSENS0 sensors 0..15 (C):%s\n", temps);
	if (tsens1 != NULL) {
		int wifi = tsens_read(tsens1, 1);

		printf("KEBAB CPUFREQ: TSENS1 sensor 1 (the Wi-Fi chip): %d C\n", wifi == INT32_MIN ? -999 : wifi / 10);
	}
	kebab_usb_log_flush();
}
#endif /* KEBAB */
