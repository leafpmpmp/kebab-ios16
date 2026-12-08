#!/usr/bin/env python3
"""UI threads on the A77s (kebab 0033, on top of 0032).

Our kernel has one SMP processor set (KEBAB's MAX_CPU_CLUSTERS is 1, and the ADT's /cpus nodes carry no
cluster-type), and choose_processor() takes the lowest-numbered idle CPU. On the SM8250 those are the
A55s (CPUs 0-3); the A77s (4-6) and the prime A77 (7) only get work when the A55s are busy.

With the preference on, a user thread at or above a minimum priority takes an idle A77, highest first,
before an A55. A realtime thread takes an idle A77, then any A77 not running a realtime thread. Kernel
threads and lower priorities keep the old choice. Off (the default) changes nothing.

Switch: /chosen/hios-sched-a77 (1: priority 46 and up, the UI; 2: every user thread; absent or 0:
off), started from the 0015 bsdinit hook after the CPU governor. Console: SCHEDA77 (1), SCHEDALL (2),
SCHEDOFF, and SCHED? (93), which prints the counters and the user-thread priorities seen, then
empties them.

usage: patch-kebab-sched-a77.py XNU_TREE
"""
import sys
from pathlib import Path

BLOCK = r'''#if defined(KEBAB)
/*
 * kebab 0033: one SMP processor set holds the A55s (CPUs 0-3) and the A77s (4-7, 7 the prime), and the
 * idle searches below take the lowest-numbered CPU, so threads land on the slow cores first. With
 * kebab_sched_mode on, user threads at or above kebab_sched_minpri take an idle A77, highest first,
 * before an A55; realtime threads take an A77 first. Off: unchanged. Set from /chosen/hios-sched-a77
 * (1: priority 46 and up; 2: every user thread) or the console (SCHEDA77, SCHEDALL, SCHEDOFF; SCHED?).
 */
#include <pexpert/device_tree.h>
#define KEBAB_SCHED_A77_MASK 0xf0ULL
#define KEBAB_SCHED_UI_PRI 46
static uint32_t kebab_sched_mode;
static uint32_t kebab_sched_minpri = KEBAB_SCHED_UI_PRI;
/* Updated under the (single) pset lock or racily; statistics only, a lost count is harmless. */
static struct {
	uint64_t calls, moved, idle_a77, idle_a55, busy, rt_a77;
	uint32_t pri_count[128];
	int pri_pid[128];
} kebab_sched_stat;

static inline bool
kebab_sched_wants_a77(thread_t thread)
{
	return __atomic_load_n(&kebab_sched_mode, __ATOMIC_RELAXED) != 0 &&
	       get_threadtask(thread) != kernel_task &&
	       thread->sched_pri >= (int)__atomic_load_n(&kebab_sched_minpri, __ATOMIC_RELAXED);
}

static inline void
kebab_sched_note(thread_t thread)
{
	task_t task = get_threadtask(thread);

	kebab_sched_stat.calls++;
	if (task != kernel_task && thread->sched_pri >= 0 && thread->sched_pri < 128) {
		kebab_sched_stat.pri_count[thread->sched_pri]++;
		kebab_sched_stat.pri_pid[thread->sched_pri] = task_pid(task);
	}
}

void kebab_sched_set(uint32_t mode);
void
kebab_sched_set(uint32_t mode)
{
	if (mode == 2) {
		__atomic_store_n(&kebab_sched_minpri, 0u, __ATOMIC_RELAXED);
	} else if (mode == 1) {
		__atomic_store_n(&kebab_sched_minpri, (uint32_t)KEBAB_SCHED_UI_PRI, __ATOMIC_RELAXED);
	}
	__atomic_store_n(&kebab_sched_mode, mode ? 1u : 0u, __ATOMIC_RELEASE);
	printf("KEBAB SCHED: %s\n",
	    mode == 2 ? "every user thread and realtime threads prefer an idle A77 (CPU 7, then 6..4)" :
	    mode == 1 ? "user threads at priority 46 and up and realtime threads prefer an idle A77 (CPU 7, then 6..4)" :
	    "off: the lowest-numbered idle CPU, as before");
}

void kebab_sched_boot(void);
void
kebab_sched_boot(void)
{
	DTEntry entry;
	const void *data = NULL;
	unsigned int size = 0;
	uint32_t mode = 0;

	if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	    SecureDTGetProperty(entry, "hios-sched-a77", &data, &size) == kSuccess && data != NULL && size >= 4) {
		__builtin_memcpy(&mode, data, 4);
	}
	kebab_sched_set(mode == 1 || mode == 2 ? mode : 0);
}

/* SCHED?: the counters and the busiest user-thread priorities since the last report, then empty them. */
void kebab_sched_report(void);
void
kebab_sched_report(void)
{
	extern void proc_name(int pid, char *buf, int size);
	static uint32_t count[128];
	static int pid[128];
	uint64_t calls = kebab_sched_stat.calls, moved = kebab_sched_stat.moved;
	uint64_t idle_a77 = kebab_sched_stat.idle_a77, idle_a55 = kebab_sched_stat.idle_a55;
	uint64_t busy = kebab_sched_stat.busy, rt_a77 = kebab_sched_stat.rt_a77;

	__builtin_memcpy(count, kebab_sched_stat.pri_count, sizeof(count));
	__builtin_memcpy(pid, kebab_sched_stat.pri_pid, sizeof(pid));
	__builtin_memset(&kebab_sched_stat, 0, sizeof(kebab_sched_stat));
	printf("KEBAB SCHED: mode %s, min priority %u; since the last report %llu choices. Preferred threads: "
	    "%llu moved off an idle A55 hint, %llu to an idle A77, %llu to an idle A55 (no A77 idle), %llu with "
	    "nothing idle; realtime: %llu to an A77\n",
	    __atomic_load_n(&kebab_sched_mode, __ATOMIC_ACQUIRE) ? "on" : "off",
	    __atomic_load_n(&kebab_sched_minpri, __ATOMIC_RELAXED), calls, moved, idle_a77, idle_a55, busy, rt_a77);
	for (unsigned shown = 0; shown < 12; shown++) {
		unsigned best = 128;
		for (unsigned p = 0; p < 128; p++) {
			if (count[p] != 0 && (best == 128 || count[p] > count[best])) {
				best = p;
			}
		}
		if (best == 128) {
			break;
		}
		char name[32] = "?";
		proc_name(pid[best], name, sizeof(name));
		printf("KEBAB SCHED: user priority %u x %u (last pid %d %s)\n", best, count[best], pid[best], name);
		count[best] = 0;
	}
}
#endif /* KEBAB */

/*
 *	choose_processor:
'''

SCHED_EDITS = [
    ('/*\n *\tchoose_processor:\n', BLOCK),
    ("""	processor_set_t pset = starting_pset;
	processor_set_t nset;

	assert(thread->sched_pri <= MAXPRI);
""", """	processor_set_t pset = starting_pset;
	processor_set_t nset;

	assert(thread->sched_pri <= MAXPRI);
#if defined(KEBAB)
	kebab_sched_note(thread);
#endif
"""),
    ("""			case PROCESSOR_IDLE:
				/*
				 * Hint is for an idle processor. Assume it is no worse than any other
				 * idle processor. The platform layer had an opportunity to provide
				 * the "least cost idle" processor above.
				 */
				if ((thread->sched_pri < BASEPRI_RTQUEUES) || processor_is_fast_track_candidate_for_realtime_thread(pset, processor)) {
""", """			case PROCESSOR_IDLE:
#if defined(KEBAB)
				/* kebab 0033: an idle A77 beats an idle A55 hint for a preferred thread. */
				if (kebab_sched_wants_a77(thread) && !bit_test(KEBAB_SCHED_A77_MASK, processor->cpu_id)) {
					cpumap_t idle_a77 = pset->cpu_state_map[PROCESSOR_IDLE] & pset->primary_map &
					    pset->recommended_bitmask & KEBAB_SCHED_A77_MASK;
					if (idle_a77 != 0) {
						kebab_sched_stat.moved++;
						if (thread->sched_pri < BASEPRI_RTQUEUES) {
							return processor_array[bit_first(idle_a77)];
						}
						processor = PROCESSOR_NULL;   /* the realtime search prefers the A77s */
						break;
					}
				}
#endif
				/*
				 * Hint is for an idle processor. Assume it is no worse than any other
				 * idle processor. The platform layer had an opportunity to provide
				 * the "least cost idle" processor above.
				 */
				if ((thread->sched_pri < BASEPRI_RTQUEUES) || processor_is_fast_track_candidate_for_realtime_thread(pset, processor)) {
"""),
    ("""				 * realtime threads to preempt non-realtime threads
				 * to regain their previous executing processor.
				 */
				if (thread->sched_pri >= BASEPRI_RTQUEUES) {
""", """				 * realtime threads to preempt non-realtime threads
				 * to regain their previous executing processor.
				 */
#if defined(KEBAB)
				if (thread->sched_pri >= BASEPRI_RTQUEUES && kebab_sched_wants_a77(thread) &&
				    !bit_test(KEBAB_SCHED_A77_MASK, processor->cpu_id)) {
					processor = PROCESSOR_NULL;   /* kebab 0033: the realtime search prefers the A77s */
					break;
				}
#endif
				if (thread->sched_pri >= BASEPRI_RTQUEUES) {
"""),
    ("""		/* there shouldn't be a pending AST if the processor is idle */
		assert((idle_primary_map & pset->pending_AST_URGENT_cpu_mask) == 0);

		int cpuid = lsb_first(idle_primary_map);
""", """		/* there shouldn't be a pending AST if the processor is idle */
		assert((idle_primary_map & pset->pending_AST_URGENT_cpu_mask) == 0);

#if defined(KEBAB)
		/* kebab 0033: a preferred thread takes the highest idle A77 first. */
		if (kebab_sched_wants_a77(thread)) {
			int a77 = bit_first(idle_primary_map & KEBAB_SCHED_A77_MASK);
			if (a77 >= 0) {
				kebab_sched_stat.idle_a77++;
				return processor_array[a77];
			}
			if (idle_primary_map != 0) {
				kebab_sched_stat.idle_a55++;
			} else {
				kebab_sched_stat.busy++;
			}
		}
#endif
		int cpuid = lsb_first(idle_primary_map);
"""),
    ("""	cpumap_t primary_map = cpu_map & pset->primary_map;
	if (avoid_cpu0) {
		primary_map = bit_ror64(primary_map, 1);
	}

	int rotid = lsb_first(primary_map);
""", """	cpumap_t primary_map = cpu_map & pset->primary_map;
	if (avoid_cpu0) {
		primary_map = bit_ror64(primary_map, 1);
	}

#if defined(KEBAB)
	/* kebab 0033: realtime threads take an idle A77, then an A77 not running a realtime thread. */
	if (__atomic_load_n(&kebab_sched_mode, __ATOMIC_RELAXED) != 0) {
		int a77 = bit_first(primary_map & pset->cpu_state_map[PROCESSOR_IDLE] & KEBAB_SCHED_A77_MASK);
		if (a77 < 0) {
			a77 = bit_first(primary_map & KEBAB_SCHED_A77_MASK);
		}
		if (a77 >= 0) {
			kebab_sched_stat.rt_a77++;
			return processor_array[a77];
		}
	}
#endif
	int rotid = lsb_first(primary_map);
"""),
]

INIT_EDITS = [
    ("""		extern void kebab_cpufreq_boot(void);   /* kebab 0021: CPU clocks, if /chosen/hios-cpufreq asks */
		kebab_cpufreq_boot();
	}
""", """		extern void kebab_cpufreq_boot(void);   /* kebab 0021: CPU clocks, if /chosen/hios-cpufreq asks */
		kebab_cpufreq_boot();
	}
	{
		extern void kebab_sched_boot(void);     /* kebab 0033: UI threads on the A77s, if /chosen/hios-sched-a77 asks */
		kebab_sched_boot();
	}
"""),
]

USB_EDITS = [
    ('#define UD_IOKIT_MISSES 92u   /* kebab 0030 */\n',
     '#define UD_IOKIT_MISSES 92u   /* kebab 0030 */\n#define UD_SCHED_REPORT 93u   /* kebab 0033 */\n'
     '#define UD_SCHED_A77 94u   /* kebab 0033 */\n#define UD_SCHED_ALL 95u   /* kebab 0033 */\n'
     '#define UD_SCHED_OFF 96u   /* kebab 0033 */\n'),
    ('extern void kebab_iokit_miss_report(void);   /* kebab 0030 */\n',
     'extern void kebab_iokit_miss_report(void);   /* kebab 0030 */\n'
     'extern void kebab_sched_report(void);   /* kebab 0033 */\nextern void kebab_sched_set(uint32_t);   /* kebab 0033 */\n'),
    ("""		if (ud_command_seen(buf, received, "IOMISS?\\n", sizeof("IOMISS?\\n") - 1)) {
			return UD_IOKIT_MISSES;       /* kebab 0030 */
		}
""", """		if (ud_command_seen(buf, received, "IOMISS?\\n", sizeof("IOMISS?\\n") - 1)) {
			return UD_IOKIT_MISSES;       /* kebab 0030 */
		}
		if (ud_command_seen(buf, received, "SCHED?\\n", sizeof("SCHED?\\n") - 1)) {
			return UD_SCHED_REPORT;       /* kebab 0033 */
		}
		if (ud_command_seen(buf, received, "SCHEDA77\\n", sizeof("SCHEDA77\\n") - 1)) {
			return UD_SCHED_A77;          /* kebab 0033 */
		}
		if (ud_command_seen(buf, received, "SCHEDALL\\n", sizeof("SCHEDALL\\n") - 1)) {
			return UD_SCHED_ALL;          /* kebab 0033 */
		}
		if (ud_command_seen(buf, received, "SCHEDOFF\\n", sizeof("SCHEDOFF\\n") - 1)) {
			return UD_SCHED_OFF;          /* kebab 0033 */
		}
"""),
    ("""	} else if (command == UD_IOKIT_MISSES) {      /* kebab 0030 */
		kebab_iokit_miss_report();
""", """	} else if (command == UD_IOKIT_MISSES) {      /* kebab 0030 */
		kebab_iokit_miss_report();
	} else if (command == UD_SCHED_REPORT) {      /* kebab 0033 */
		kebab_sched_report();
	} else if (command == UD_SCHED_A77) {      /* kebab 0033 */
		kebab_sched_set(1);
	} else if (command == UD_SCHED_ALL) {      /* kebab 0033 */
		kebab_sched_set(2);
	} else if (command == UD_SCHED_OFF) {      /* kebab 0033 */
		kebab_sched_set(0);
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
    if 'kebab_sched_wants_a77' in (tree / 'osfmk/kern/sched_prim.c').read_text():
        raise SystemExit('already patched')
    patch(tree / 'osfmk/kern/sched_prim.c', SCHED_EDITS)
    patch(tree / 'bsd/kern/bsd_init.c', INIT_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
