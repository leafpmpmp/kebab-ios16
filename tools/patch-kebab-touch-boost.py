#!/usr/bin/env python3
"""Touch boost and frame pacing (kebab 0036, on top of 0035).

Touch boost (osfmk/kern/kebab_cpufreq.c, bsd/dev/kebab_touch.c): every touch report with a finger
down or an event in it extends a deadline to 500 ms ahead; while the deadline holds, the governor
asks every CPU domain for its top step (the thermal guard's cap still applies). A report that starts
a boost wakes the governor thread at once instead of at its next 20 ms tick. Off unless
/chosen/hios-touch-boost = 1; console BOOST? (101), BOOSTON (102), BOOSTOFF (103).

Frame pacing (iokit/Kernel/arm/KebabFramebuffer.cpp): for each FB PERF window, the intervals between
presents that copied at least a quarter of the panel ("big" frames): median, 95th percentile and
largest, and how many exceed 50 and 100 ms; and the time from a touch-down to the first big frame
after it. Printed as a KEBAB FB PACE line after the window's FB PERF line. Read-only.

usage: patch-kebab-touch-boost.py XNU_TREE
"""
import sys
from pathlib import Path

# --------------------------------------------------------------------------- kebab_cpufreq.c

CF_INCLUDE_OLD = '#include <kern/recount.h>\n'
CF_INCLUDE_NEW = '#include <kern/recount.h>\n#include <kern/sched_prim.h>\n'

CF_STATE_OLD = '''	uint64_t ticks;
} cf;
'''
CF_STATE_NEW = '''	uint64_t ticks;
} cf;

/*
 * kebab 0036: the touch boost. Every touch report with a finger down or an event in it moves
 * boost_until to 500 ms ahead; while it holds, govern() asks every domain for its top step (within
 * the guard's cap). A report that starts a boost wakes this thread at once (boost_event). The touch
 * thread is the only writer of boost_until and kebab_touch_down_at; the FB code reads the latter.
 */
#define BOOST_HOLD_MS           500u
static uint32_t boost_on;
static uint64_t boost_until, boost_hold;
static uint64_t boost_starts, boost_kicks, boost_ticks;
static int boost_event;
uint64_t kebab_touch_down_at;   /* mach_absolute_time of the last touch-down */
'''

CF_GOVERN_OLD = '''static void
govern(void)
{
	for (unsigned d = 0; d < DOMAINS; d++) {
		unsigned top = dom[d].rows - 1, next, chosen;

		if (cf.mode == 2 || dom[d].load > 900) {
'''
CF_GOVERN_NEW = '''static void
govern(void)
{
	bool boosted = __atomic_load_n(&boost_until, __ATOMIC_ACQUIRE) > mach_absolute_time();

	boost_ticks += boosted;
	for (unsigned d = 0; d < DOMAINS; d++) {
		unsigned top = dom[d].rows - 1, next, chosen;

		if (cf.mode == 2 || dom[d].load > 900 || boosted) {
'''

CF_LOOP_OLD = '''		delay_for_interval(TICK_MS, NSEC_PER_MSEC);
	}
}
'''
CF_LOOP_NEW = '''		/* kebab 0036: the 20 ms tick, or earlier when a touch starts a boost */
		for (;;) {
			assert_wait_timeout((event_t)&boost_event, THREAD_UNINT, TICK_MS, NSEC_PER_MSEC);
			if (thread_block(THREAD_CONTINUE_NULL) != THREAD_AWAKENED) {
				break;
			}
			boost_kicks++;
			for (unsigned d = 0; d < DOMAINS; d++) {
				unsigned top = dom[d].rows - 1;
				unsigned chosen = top < dom[d].cap ? top : dom[d].cap;

				if (chosen != dom[d].request) {
					dom[d].r[REG_PERF_STATE / 4] = chosen;
					__asm__ volatile ("dsb sy" ::: "memory");
					dom[d].changes++;
					dom[d].request = chosen;
				}
			}
		}
	}
}

/* kebab 0036: called by the touch thread for every touch report. */
void kebab_cpufreq_touch(bool any, bool down);
void
kebab_cpufreq_touch(bool any, bool down)
{
	uint64_t now = mach_absolute_time(), was;

	if (down) {
		__atomic_store_n(&kebab_touch_down_at, now, __ATOMIC_RELEASE);
	}
	if (!any || !cf.started || cf.mode != 1 || !__atomic_load_n(&boost_on, __ATOMIC_ACQUIRE)) {
		return;
	}
	was = __atomic_exchange_n(&boost_until, now + boost_hold, __ATOMIC_ACQ_REL);
	if (was <= now) {
		boost_starts++;
		thread_wakeup((event_t)&boost_event);
	}
}

/* kebab 0036: console BOOST? (report), BOOSTON (1), BOOSTOFF (0). */
void kebab_cpufreq_boost(int on);
void
kebab_cpufreq_boost(int on)
{
	if (on >= 0) {
		__atomic_store_n(&boost_on, (uint32_t)(on != 0), __ATOMIC_RELEASE);
		if (on == 0) {
			__atomic_store_n(&boost_until, 0, __ATOMIC_RELEASE);
		}
	}
	printf("KEBAB BOOST: touch boost %s (hold %u ms, governor %s); %llu boosts started, %llu early wakes, "
	    "%llu governor ticks boosted (%llu ms)\\n", boost_on ? "ON" : "off", BOOST_HOLD_MS,
	    cf.started && cf.mode == 1 ? "on" : "not running", boost_starts, boost_kicks, boost_ticks,
	    boost_ticks * TICK_MS);
	kebab_usb_log_flush();
}
'''

CF_BOOT_OLD = '''	if (cf.mode != 1 && cf.mode != 2) {
		return;
	}
'''
CF_BOOT_NEW = '''	if (cf.mode != 1 && cf.mode != 2) {
		return;
	}
	nanoseconds_to_absolutetime((uint64_t)BOOST_HOLD_MS * NSEC_PER_MSEC, &boost_hold);
	if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	    SecureDTGetProperty(entry, "hios-touch-boost", &data, &size) == kSuccess && data != NULL && size >= 4) {
		uint32_t on = 0;

		memcpy(&on, data, 4);
		boost_on = on == 1;
	}
	printf("KEBAB BOOST: touch boost %s at boot (/chosen/hios-touch-boost)\\n", boost_on ? "ON" : "off");
'''

# --------------------------------------------------------------------------- kebab_touch.c

TOUCH_DECL_OLD = '#include "kebab_geni.h"\n'
TOUCH_DECL_NEW = ('#include "kebab_geni.h"\n'
                  'extern void kebab_cpufreq_touch(bool any, bool down);   /* kebab 0036 */\n')

TOUCH_HOOK_OLD = '''	/* kebab_touch_dump=1: the decoded report behind a touch-down. */
	if (kt.dump && down_seen) {
'''
TOUCH_HOOK_NEW = '''	/* kebab 0036: the touch boost and the touch-down time for FB PACE */
	kebab_cpufreq_touch(kt.tracker.active != 0 || nev != 0, down_seen);

	/* kebab_touch_dump=1: the decoded report behind a touch-down. */
	if (kt.dump && down_seen) {
'''

# --------------------------------------------------------------------------- KebabFramebuffer.cpp

FB_PERF_OLD = '''static uint64_t kebab_fb_perf_start, kebab_fb_perf_last, kebab_fb_perf_n;
static uint64_t kebab_fb_perf_sum, kebab_fb_perf_max, kebab_fb_perf_queued0;

static void
kebab_fb_perf(uint64_t t0, uint64_t queued)
{
    uint64_t now = mach_absolute_time(), gap, window;
    nanoseconds_to_absolutetime(500000000ULL, &gap);
    nanoseconds_to_absolutetime(2000000000ULL, &window);
    if (kebab_fb_perf_n == 0 || now - kebab_fb_perf_last > gap) {
        kebab_fb_perf_start = t0;
        kebab_fb_perf_n = kebab_fb_perf_sum = kebab_fb_perf_max = 0;
        kebab_fb_perf_queued0 = queued;
    }
    uint64_t dt = now - t0;
    kebab_fb_perf_n++;
    kebab_fb_perf_sum += dt;
    if (dt > kebab_fb_perf_max) kebab_fb_perf_max = dt;
    kebab_fb_perf_last = now;
    if (now - kebab_fb_perf_start < window) return;
'''
FB_PERF_NEW = '''static uint64_t kebab_fb_perf_start, kebab_fb_perf_last, kebab_fb_perf_n;
static uint64_t kebab_fb_perf_sum, kebab_fb_perf_max, kebab_fb_perf_queued0;

/*
 * kebab 0036: frame pacing. In each window, the interval between consecutive "big" presents (at
 * least a quarter of the panel copied) in 1 ms buckets, and the time from a touch-down
 * (kebab_cpufreq_touch) to the first big present after it.
 */
extern "C" uint64_t kebab_touch_down_at;
#define KEBAB_PACE_BUCKETS 256
static uint32_t kebab_pace_hist[KEBAB_PACE_BUCKETS];
static uint64_t kebab_pace_last, kebab_pace_n, kebab_pace_max_ms, kebab_pace_over50, kebab_pace_over100;
static uint64_t kebab_touch_handled, kebab_touch_n, kebab_touch_sum_ms, kebab_touch_max_ms;

static uint64_t
kebab_pace_percentile(unsigned pct)
{
    uint64_t want = (kebab_pace_n * pct + 99) / 100, seen = 0;
    for (unsigned b = 0; b < KEBAB_PACE_BUCKETS; b++) {
        seen += kebab_pace_hist[b];
        if (seen >= want) return b;
    }
    return KEBAB_PACE_BUCKETS - 1;
}

static void
kebab_pace_reset(void)
{
    memset(kebab_pace_hist, 0, sizeof(kebab_pace_hist));
    kebab_pace_last = kebab_pace_n = kebab_pace_max_ms = kebab_pace_over50 = kebab_pace_over100 = 0;
    kebab_touch_n = kebab_touch_sum_ms = kebab_touch_max_ms = 0;
}

static void
kebab_pace_note(uint64_t now, bool big)
{
    uint64_t ns;
    if (!big) return;
    if (kebab_pace_last != 0) {
        absolutetime_to_nanoseconds(now - kebab_pace_last, &ns);
        uint64_t ms = ns / 1000000ULL;
        kebab_pace_hist[ms < KEBAB_PACE_BUCKETS ? ms : KEBAB_PACE_BUCKETS - 1]++;
        kebab_pace_n++;
        if (ms > kebab_pace_max_ms) kebab_pace_max_ms = ms;
        kebab_pace_over50 += ms > 50;
        kebab_pace_over100 += ms > 100;
    }
    kebab_pace_last = now;
    uint64_t down = __atomic_load_n(&kebab_touch_down_at, __ATOMIC_ACQUIRE);
    if (down != 0 && down != kebab_touch_handled && down < now) {
        kebab_touch_handled = down;
        absolutetime_to_nanoseconds(now - down, &ns);
        uint64_t ms = ns / 1000000ULL;
        if (ms < 1000) {
            kebab_touch_n++;
            kebab_touch_sum_ms += ms;
            if (ms > kebab_touch_max_ms) kebab_touch_max_ms = ms;
        }
    }
}

static void
kebab_fb_perf(uint64_t t0, uint64_t queued, bool big)
{
    uint64_t now = mach_absolute_time(), gap, window;
    nanoseconds_to_absolutetime(500000000ULL, &gap);
    nanoseconds_to_absolutetime(2000000000ULL, &window);
    if (kebab_fb_perf_n == 0 || now - kebab_fb_perf_last > gap) {
        kebab_fb_perf_start = t0;
        kebab_fb_perf_n = kebab_fb_perf_sum = kebab_fb_perf_max = 0;
        kebab_fb_perf_queued0 = queued;
        kebab_pace_reset();
    }
    uint64_t dt = now - t0;
    kebab_fb_perf_n++;
    kebab_fb_perf_sum += dt;
    if (dt > kebab_fb_perf_max) kebab_fb_perf_max = dt;
    kebab_fb_perf_last = now;
    kebab_pace_note(now, big);
    if (now - kebab_fb_perf_start < window) return;
'''

FB_PRINT_OLD = '''        avg_ns / 1000000ULL, (avg_ns / 10000ULL) % 100, max_ns / 1000000ULL, (max_ns / 10000ULL) % 100, cpu);
    kebab_fb_perf_n = 0;
}
'''
FB_PRINT_NEW = '''        avg_ns / 1000000ULL, (avg_ns / 10000ULL) % 100, max_ns / 1000000ULL, (max_ns / 10000ULL) % 100, cpu);
    if (kebab_pace_n != 0 || kebab_touch_n != 0) {
        IOLog("KEBAB FB PACE: %llu big-frame intervals: p50 %llu ms, p95 %llu ms, max %llu ms; %llu over 50 ms, "
            "%llu over 100 ms; touch-down to first big frame: %llu, avg %llu ms, max %llu ms\\n",
            kebab_pace_n, kebab_pace_n ? kebab_pace_percentile(50) : 0, kebab_pace_n ? kebab_pace_percentile(95) : 0,
            kebab_pace_max_ms, kebab_pace_over50, kebab_pace_over100, kebab_touch_n,
            kebab_touch_n ? kebab_touch_sum_ms / kebab_touch_n : 0, kebab_touch_max_ms);
    }
    kebab_fb_perf_n = 0;
}
'''

FB_CALL_OLD = '''	uint64_t perf_queued = fTraceQueued;
	IOLockUnlock(fLock);
	kebab_fb_perf(perf_t0, perf_queued);
'''
FB_CALL_NEW = '''	uint64_t perf_queued = fTraceQueued;
	IOLockUnlock(fLock);
	kebab_fb_perf(perf_t0, perf_queued, trace.bytes >= (uint64_t)fWidth * fHeight);   /* a quarter of 4 B/pixel */
'''

# --------------------------------------------------------------------------- kebab_usb.c

USB_EDITS = [
    ('#define UD_MC0_BASE 100u   /* kebab 0035 */\n',
     '#define UD_MC0_BASE 100u   /* kebab 0035 */\n'
     '#define UD_BOOST_REPORT 101u   /* kebab 0036 */\n'
     '#define UD_BOOST_ON 102u   /* kebab 0036 */\n'
     '#define UD_BOOST_OFF 103u   /* kebab 0036 */\n'),
    ('extern int kebab_rpmh_ddr_command(uint32_t);   /* kebab 0035 */\n',
     'extern int kebab_rpmh_ddr_command(uint32_t);   /* kebab 0035 */\n'
     'extern void kebab_cpufreq_boost(int);   /* kebab 0036 */\n'),
    ("""		if (ud_command_seen(buf, received, "MC0BASE\\n", sizeof("MC0BASE\\n") - 1)) {
			return UD_MC0_BASE;           /* kebab 0035 */
		}
""", """		if (ud_command_seen(buf, received, "MC0BASE\\n", sizeof("MC0BASE\\n") - 1)) {
			return UD_MC0_BASE;           /* kebab 0035 */
		}
		if (ud_command_seen(buf, received, "BOOST?\\n", sizeof("BOOST?\\n") - 1)) {
			return UD_BOOST_REPORT;       /* kebab 0036 */
		}
		if (ud_command_seen(buf, received, "BOOSTON\\n", sizeof("BOOSTON\\n") - 1)) {
			return UD_BOOST_ON;           /* kebab 0036 */
		}
		if (ud_command_seen(buf, received, "BOOSTOFF\\n", sizeof("BOOSTOFF\\n") - 1)) {
			return UD_BOOST_OFF;          /* kebab 0036 */
		}
"""),
    ("""	} else if (command == UD_MC0_MAX || command == UD_MC0_BASE) {      /* kebab 0035 */
		(void)kebab_rpmh_ddr_command(command == UD_MC0_MAX ? 0u : 1u);
		kebab_usb_log_flush();
""", """	} else if (command == UD_MC0_MAX || command == UD_MC0_BASE) {      /* kebab 0035 */
		(void)kebab_rpmh_ddr_command(command == UD_MC0_MAX ? 0u : 1u);
		kebab_usb_log_flush();
	} else if (command == UD_BOOST_REPORT || command == UD_BOOST_ON || command == UD_BOOST_OFF) {   /* kebab 0036 */
		kebab_cpufreq_boost(command == UD_BOOST_ON ? 1 : command == UD_BOOST_OFF ? 0 : -1);
"""),
]


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree = Path(sys.argv[1])
    if 'kebab_cpufreq_touch' in (tree / 'osfmk/kern/kebab_cpufreq.c').read_text():
        raise SystemExit('already patched')
    patch(tree / 'osfmk/kern/kebab_cpufreq.c', [(CF_INCLUDE_OLD, CF_INCLUDE_NEW), (CF_STATE_OLD, CF_STATE_NEW),
                                                (CF_GOVERN_OLD, CF_GOVERN_NEW), (CF_LOOP_OLD, CF_LOOP_NEW),
                                                (CF_BOOT_OLD, CF_BOOT_NEW)])
    patch(tree / 'bsd/dev/kebab_touch.c', [(TOUCH_DECL_OLD, TOUCH_DECL_NEW), (TOUCH_HOOK_OLD, TOUCH_HOOK_NEW)])
    patch(tree / 'iokit/Kernel/arm/KebabFramebuffer.cpp', [(FB_PERF_OLD, FB_PERF_NEW), (FB_PRINT_OLD, FB_PRINT_NEW),
                                                           (FB_CALL_OLD, FB_CALL_NEW)])
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
