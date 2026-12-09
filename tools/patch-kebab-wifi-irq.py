#!/usr/bin/env python3
"""The radio's interrupts delivered by the GIC, and a lost network's test (kebab 0037, on top of 0036).

SPIs for drivers (pexpert/arm/pe_fiq.c, osfmk/arm64/sleh.c): kebab_spi_claim() gives a driver a range
of up to 32 SPIs, disabled at the distributor, routed to the boot CPU at priority 0xa0 (the display's)
and left disabled; sleh_irq() calls the driver's function for any of them at interrupt level, before
the EOI (kebab_spi_dispatch(), after the display's and the GMU's). The driver then enables, disables
and sets pending only SPIs it claimed. The same path any later driver of ours takes (the GPU's).

Wi-Fi (bsd/dev/kebab_lx.c): INTIDs 800..831, the radio's MSIs, are claimed. At interrupt level the
vector's SPI is masked and the wifi-irq thread woken; the thread runs the runtime's function with the
vector masked until lx_os_irq_enable() unmasks it at the GIC (a threaded handler with IRQF_ONESHOT, in
Linux's terms). Every 100 ms the thread also looks at the pending bits of unmasked vectors (a delivery
that did not come is counted and run). This replaces looking at those bits every millisecond, which is
kept for a refused claim. WIFINET reports the counts.

WIFILOSS (console 104): the joined network taken as lost, as when its beacons stop (the runtime's
lx_station_lose(), lx-0001): iOS is told and the firmware's association taken down.

usage: patch-kebab-wifi-irq.py XNU_TREE
"""
import sys
from pathlib import Path

# --------------------------------------------------------------------------- pe_fiq.c

FIQ_CLAIMS_OLD = '''static vm_offset_t
find_gicr_pe_base()
{
'''
FIQ_CLAIMS_NEW = '''#if defined(KEBAB)
/*
 * kebab 0037: SPIs for drivers outside the platform expert, given out as an interrupt controller's
 * driver would. A driver claims a range within one word of 32 (all of it disabled at the
 * distributor): each SPI is routed to the boot CPU at priority 0xa0 and left disabled; sleh_irq()
 * then calls the driver's function for any of them at interrupt level, before the EOI. The function
 * may not block (kebab_lx.c's masks its SPI and wakes a thread). The driver enables, disables and sets
 * pending only SPIs it claimed. No claim is given back. Nothing here prints (kprintf does not reach
 * the USB log): the driver reports. Errors are errno numbers.
 */
typedef void (*kebab_spi_function_t)(void *argument, uint32_t intid);
#define KEBAB_SPI_CLAIMS        4u
#define KEBAB_SPI_PRIORITY      0xa0u
static struct {
	uint32_t first, count;
	kebab_spi_function_t function;
	void *argument;
	uint64_t delivered;
} kebab_spi_claims[KEBAB_SPI_CLAIMS];
static uint32_t kebab_spi_claimed;      /* entries published (release): sleh_irq() looks at those only */
static uint32_t kebab_spi_claiming;     /* one claim at a time */
static uint64_t kebab_spi_boot_mpidr;   /* the boot CPU's MPIDR_EL1 (pe_init_fiq()); bit 31 is RES1, never 0 */

static bool
kebab_spi_ours(uint32_t intid)
{
	uint32_t n = __atomic_load_n(&kebab_spi_claimed, __ATOMIC_ACQUIRE);

	for (uint32_t i = 0; i < n; i++) {
		if (intid - kebab_spi_claims[i].first < kebab_spi_claims[i].count) {
			return true;
		}
	}
	return false;
}

int kebab_spi_claim(uint32_t first, uint32_t count, kebab_spi_function_t function, void *argument);
int
kebab_spi_claim(uint32_t first, uint32_t count, kebab_spi_function_t function, void *argument)
{
	uint64_t route = (kebab_spi_boot_mpidr & 0xffffffULL) | (kebab_spi_boot_mpidr & 0xff00000000ULL);
	uint32_t word = first / 32, bits, n, lines;
	int error = 0;

	if (function == NULL || first < 32 || count == 0 || (first % 32) + count > 32) {
		return 22;                      /* EINVAL */
	}
	if (gicd_base == 0 || kebab_spi_boot_mpidr == 0) {
		return 6;                       /* ENXIO */
	}
	lines = 32 * ((gicd_read32(4) & 31) + 1);       /* GICD_TYPER.ITLinesNumber */
	if (first + count > lines || first + count > 1020) {
		return 22;
	}
	if (!__sync_bool_compare_and_swap(&kebab_spi_claiming, 0, 1)) {
		return 16;                      /* EBUSY */
	}
	bits = (count == 32 ? ~0u : (1u << count) - 1) << (first % 32);
	n = kebab_spi_claimed;
	if (n == KEBAB_SPI_CLAIMS) {
		error = 28;                     /* ENOSPC */
		goto done;
	}
	for (uint32_t i = 0; i < n; i++) {
		if (first < kebab_spi_claims[i].first + kebab_spi_claims[i].count && kebab_spi_claims[i].first < first + count) {
			error = 16;
			goto done;
		}
	}
	/* the display's INTID 115 is armed apart (KebabDisplayIrqArm()); one enabled already is somebody's */
	if ((first <= 115 && 115 < first + count) || (gicd_read32(0x100 + 4 * word) & bits)) {
		error = 16;
		goto done;
	}
	for (uint32_t intid = first; intid < first + count; intid++) {
		*(volatile uint64_t *)(gicd_base + 0x6000 + 8 * intid) = route;                 /* GICD_IROUTER */
		*(volatile uint8_t *)(gicd_base + 0x400 + intid) = KEBAB_SPI_PRIORITY;          /* GICD_IPRIORITYR */
	}
	__builtin_arm_dsb(DSB_SY);
	for (uint32_t intid = first; intid < first + count; intid++) {
		if (*(volatile uint64_t *)(gicd_base + 0x6000 + 8 * intid) != route ||
		    *(volatile uint8_t *)(gicd_base + 0x400 + intid) != KEBAB_SPI_PRIORITY) {
			error = 5;              /* EIO */
			goto done;
		}
	}
	kebab_spi_claims[n].first = first;
	kebab_spi_claims[n].count = count;
	kebab_spi_claims[n].function = function;
	kebab_spi_claims[n].argument = argument;
	kebab_spi_claims[n].delivered = 0;
	__atomic_store_n(&kebab_spi_claimed, n + 1, __ATOMIC_RELEASE);
done:
	__atomic_store_n(&kebab_spi_claiming, 0, __ATOMIC_RELEASE);
	return error;
}

void kebab_spi_enable(uint32_t intid);
void
kebab_spi_enable(uint32_t intid)
{
	if (kebab_spi_ours(intid)) {
		gicd_write32(0x100 + 4 * (intid / 32), 1u << (intid % 32));     /* GICD_ISENABLER */
		__builtin_arm_dsb(DSB_SY);
	}
}

/* settle: until the distributor says the disable has taken effect (GICD_CTLR.RWP; bounded); not at interrupt level */
void kebab_spi_disable(uint32_t intid, bool settle);
void
kebab_spi_disable(uint32_t intid, bool settle)
{
	if (kebab_spi_ours(intid)) {
		gicd_write32(0x180 + 4 * (intid / 32), 1u << (intid % 32));     /* GICD_ICENABLER */
		__builtin_arm_dsb(DSB_SY);
		for (unsigned spins = 0; settle && spins < 100000 && (gicd_read32(0) & 0x80000000u); spins++) {
		}
	}
}

void kebab_spi_pend(uint32_t intid);
void
kebab_spi_pend(uint32_t intid)
{
	if (kebab_spi_ours(intid)) {
		gicd_write32(0x200 + 4 * (intid / 32), 1u << (intid % 32));     /* GICD_ISPENDR */
		__builtin_arm_dsb(DSB_SY);
	}
}

/* How many times the claim that holds this SPI has been delivered (all of its SPIs) */
uint64_t kebab_spi_delivered(uint32_t intid);
uint64_t
kebab_spi_delivered(uint32_t intid)
{
	uint32_t n = __atomic_load_n(&kebab_spi_claimed, __ATOMIC_ACQUIRE);

	for (uint32_t i = 0; i < n; i++) {
		if (intid - kebab_spi_claims[i].first < kebab_spi_claims[i].count) {
			return __atomic_load_n(&kebab_spi_claims[i].delivered, __ATOMIC_RELAXED);
		}
	}
	return 0;
}

/* sleh_irq(), at interrupt level: true if the SPI is claimed (its function has run) */
bool kebab_spi_dispatch(uint32_t intid);
bool
kebab_spi_dispatch(uint32_t intid)
{
	uint32_t n = __atomic_load_n(&kebab_spi_claimed, __ATOMIC_ACQUIRE);

	for (uint32_t i = 0; i < n; i++) {
		if (intid - kebab_spi_claims[i].first < kebab_spi_claims[i].count) {
			__atomic_add_fetch(&kebab_spi_claims[i].delivered, 1, __ATOMIC_RELAXED);
			kebab_spi_claims[i].function(kebab_spi_claims[i].argument, intid);
			return true;
		}
	}
	return false;
}
#endif /* KEBAB */

static vm_offset_t
find_gicr_pe_base()
{
'''

FIQ_BOOT_OLD = '''		gicr_size = gicr_size_prop;
	}
'''
FIQ_BOOT_NEW = '''		gicr_size = gicr_size_prop;
#if defined(KEBAB)
		kebab_spi_boot_mpidr = __builtin_arm_rsr64("MPIDR_EL1");      /* kebab 0037: where claimed SPIs go */
#endif
	}
'''

# --------------------------------------------------------------------------- sleh.c

SLEH_DECL_OLD = 'extern int kebab_gpu_gmu_irq_dispatch(uint32_t intid);\n'
SLEH_DECL_NEW = ('extern int kebab_gpu_gmu_irq_dispatch(uint32_t intid);\n'
                 'extern bool kebab_spi_dispatch(uint32_t intid);   /* kebab 0037: pexpert/arm/pe_fiq.c */\n')

SLEH_CALL_OLD = '''		} else if (kebab_gpu_gmu_irq_dispatch(intid)) {
			/* Owned GMU source handled/masked before original architectural EOI. */
		} else if (cdp->interrupt_handler) {
'''
SLEH_CALL_NEW = '''		} else if (kebab_gpu_gmu_irq_dispatch(intid)) {
			/* Owned GMU source handled/masked before original architectural EOI. */
		} else if (kebab_spi_dispatch(intid)) {
			/* kebab 0037: a claimed SPI; its driver's function masked it before the EOI. */
		} else if (cdp->interrupt_handler) {
'''

# --------------------------------------------------------------------------- kebab_lx.c

LX_IRQ_OLD_START = '/* ---- the radio\'s interrupts: the GIC\'s pending bits, looked at every millisecond ------------------- */\n'
LX_IRQ_OLD_END = '''unsigned long long
lx_os_irq_count(unsigned vector)
{
	return vector < LX_VECTORS ? vectors[vector].count : 0;
}
'''
LX_IRQ_NEW = '''/*
 * ---- the radio's interrupts (kebab 0037: delivered by the GIC) ------------------------------------
 *
 * The radio's MSIs set INTIDs 800..831 pending at the distributor (its SETSPI register). They are
 * claimed through pe_fiq.c (routed to the boot CPU, priority 0xa0) and delivered: at interrupt level
 * irq_fires() masks the vector's SPI and wakes the wifi-irq thread, which runs the runtime's function
 * for it (irq_ce(), irq_group(): they take mutexes, never at interrupt level) with the vector masked
 * until lx_os_irq_enable() unmasks it at the GIC -- a threaded handler with IRQF_ONESHOT, in Linux's
 * terms. An MSI that comes while its vector is masked stays pending at the GIC and is delivered when
 * it is unmasked. Every 100 ms the thread also looks at the pending bits of the unmasked vectors,
 * where nothing should be: what it finds (a delivery that did not come) is counted and run. If the
 * claim is refused, those bits are looked at every millisecond, as before 0037.
 */

#define IRQ_LOOK_MS     100u

extern int kebab_spi_claim(uint32_t first, uint32_t count, void (*function)(void *, uint32_t), void *argument);
extern void kebab_spi_enable(uint32_t intid);
extern void kebab_spi_disable(uint32_t intid, bool settle);
extern void kebab_spi_pend(uint32_t intid);
extern uint64_t kebab_spi_delivered(uint32_t intid);

static LCK_MTX_DECLARE(irq_lock, &lx_lock_group);
static struct {
	void (*function)(void *);
	void *argument;
	uint64_t count;
} vectors[LX_VECTORS];
static volatile uint32_t irq_attached, irq_enabled, irq_running;
static uint32_t irq_fired;                      /* vectors delivered since the thread last took them (irq_fires()) */
static bool irq_by_gic;                         /* the claim was had */
static int irq_claim_error;
static uint64_t irq_started, irq_wakes, irq_looked, irq_kept;
static thread_t irq_thread;

/* At interrupt level (sleh_irq(), kebab_spi_dispatch()): masked at the GIC, and handed to the thread. */
static void
irq_fires(__unused void *argument, uint32_t intid)
{
	kebab_spi_disable(intid, false);
	__atomic_fetch_or(&irq_fired, 1u << (intid - MSI_FIRST), __ATOMIC_RELEASE);
	thread_wakeup((event_t)&irq_fired);
}

/* The vectors to run: delivered, found pending and unmasked by the look, or (without the claim) pending. */
static uint32_t
irq_wait(void)
{
	uint32_t pending;

	while (!irq_by_gic) {
		pending = gicd_rd(GICD_ISPENDR(MSI_WORD)) & irq_attached & irq_enabled;
		if (pending != 0) {
			gicd_wr(GICD_ICPENDR(MSI_WORD), pending);       /* (one that comes while its function runs is pending again) */
			return pending;
		}
		delay(1000);
	}
	for (;;) {
		if ((pending = __atomic_exchange_n(&irq_fired, 0, __ATOMIC_ACQUIRE)) != 0) {
			irq_wakes++;
			return pending;
		}
		assert_wait_timeout((event_t)&irq_fired, THREAD_UNINT, IRQ_LOOK_MS, NSEC_PER_MSEC);
		if (__atomic_load_n(&irq_fired, __ATOMIC_ACQUIRE) != 0) {
			clear_wait(current_thread(), THREAD_AWAKENED);
			continue;
		}
		if (thread_block(THREAD_CONTINUE_NULL) != THREAD_TIMED_OUT) {
			continue;
		}
		pending = gicd_rd(GICD_ISPENDR(MSI_WORD)) & irq_attached & irq_enabled;
		if (pending != 0) {
			for (unsigned v = 0; v < LX_VECTORS; v++) {
				if (pending & 1u << v) {
					kebab_spi_disable(MSI_FIRST + v, true);
				}
			}
			gicd_wr(GICD_ICPENDR(MSI_WORD), pending);       /* (an MSI after this is a delivery again) */
			irq_looked += (uint64_t)__builtin_popcount(pending);
			return pending | __atomic_exchange_n(&irq_fired, 0, __ATOMIC_ACQUIRE);
		}
	}
}

static void
irq_runs(__unused void *parameter, __unused wait_result_t result)
{
	for (;;) {
		uint32_t pending = irq_wait();

		for (unsigned v = 0; v < LX_VECTORS; v++) {
			void (*function)(void *);
			void *argument;

			if (!(pending & 1u << v)) {
				continue;
			}
			lck_mtx_lock(&irq_lock);
			if (!(irq_attached & irq_enabled & 1u << v)) {
				if (irq_by_gic && (irq_attached & 1u << v)) {
					kebab_spi_pend(MSI_FIRST + v);  /* masked meanwhile: delivered again when it is unmasked */
					irq_kept++;
				}
				lck_mtx_unlock(&irq_lock);
				continue;
			}
			irq_enabled &= ~(1u << v);              /* masked until lx_os_irq_enable() (at the GIC already) */
			irq_running |= 1u << v;
			vectors[v].count++;
			function = vectors[v].function;
			argument = vectors[v].argument;
			lck_mtx_unlock(&irq_lock);
			function(argument);
			lck_mtx_lock(&irq_lock);
			irq_running &= ~(1u << v);
			lck_mtx_unlock(&irq_lock);
			thread_wakeup((event_t)&irq_running);
		}
	}
}

int
lx_os_irq_msi(unsigned long long *address, unsigned *data)
{
	if (!radio_ready()) {
		return 0;
	}
	*address = lx.msi_iova + GICD_SETSPI_OFFSET;
	*data = MSI_FIRST;
	return 1;
}

int
lx_os_irq_attach(unsigned vector, void (*function)(void *), void *argument)
{
	if (vector >= LX_VECTORS || function == NULL || !radio_ready()) {
		return EINVAL;
	}
	if (irq_thread == THREAD_NULL) {
		irq_claim_error = kebab_spi_claim(MSI_FIRST, LX_VECTORS, irq_fires, NULL);
		irq_by_gic = irq_claim_error == 0;
		irq_started = mach_absolute_time();
		if (kernel_thread_start(irq_runs, NULL, &irq_thread) != KERN_SUCCESS) {
			irq_thread = THREAD_NULL;
			return ENOMEM;
		}
		thread_set_thread_name(irq_thread, "wifi-irq");
		if (irq_by_gic) {
			say("interrupts: INTIDs %u..%u are claimed at the GIC (routed to the boot CPU, priority 0xa0) and delivered; "
			    "the wifi-irq thread runs their functions, and looks at their pending bits every %u ms in case\\n",
			    MSI_FIRST, MSI_FIRST + LX_VECTORS - 1, IRQ_LOOK_MS);
		} else {
			say("interrupts: THE GIC'S CLAIM IS REFUSED (%d): the pending bits of INTIDs %u..%u are looked at every "
			    "millisecond (the SPIs stay disabled)\\n", irq_claim_error, MSI_FIRST, MSI_FIRST + LX_VECTORS - 1);
		}
	}
	lck_mtx_lock(&irq_lock);
	vectors[vector].function = function;
	vectors[vector].argument = argument;
	irq_enabled &= ~(1u << vector);
	irq_attached |= 1u << vector;
	lck_mtx_unlock(&irq_lock);
	return 0;
}

void
lx_os_irq_enable(unsigned vector)
{
	if (vector < LX_VECTORS) {
		lck_mtx_lock(&irq_lock);
		if (irq_attached & 1u << vector) {
			irq_enabled |= 1u << vector;
			if (irq_by_gic) {
				kebab_spi_enable(MSI_FIRST + vector);
			}
		}
		lck_mtx_unlock(&irq_lock);
	}
}

void
lx_os_irq_disable(unsigned vector)
{
	if (vector >= LX_VECTORS) {
		return;
	}
	lck_mtx_lock(&irq_lock);
	irq_enabled &= ~(1u << vector);
	if (irq_by_gic && (irq_attached & 1u << vector)) {
		kebab_spi_disable(MSI_FIRST + vector, true);
	}
	while ((irq_running & 1u << vector) && current_thread() != irq_thread) {
		lck_mtx_sleep(&irq_lock, LCK_SLEEP_DEFAULT, (event_t)&irq_running, THREAD_UNINT);
	}
	lck_mtx_unlock(&irq_lock);
}

void
lx_os_irq_detach_all(void)
{
	lck_mtx_lock(&irq_lock);
	for (unsigned v = 0; irq_by_gic && v < LX_VECTORS; v++) {
		if (irq_attached & 1u << v) {
			kebab_spi_disable(MSI_FIRST + v, true);
		}
	}
	irq_attached = irq_enabled = 0;
	while (irq_running != 0 && current_thread() != irq_thread) {
		lck_mtx_sleep(&irq_lock, LCK_SLEEP_DEFAULT, (event_t)&irq_running, THREAD_UNINT);
	}
	lck_mtx_unlock(&irq_lock);
}

unsigned long long
lx_os_irq_count(unsigned vector)
{
	return vector < LX_VECTORS ? vectors[vector].count : 0;
}

/* WIFINET's line about the interrupts (kebab 0037) */
void kebab_lx_irq_say(void);
void
kebab_lx_irq_say(void)
{
	char line[256] = "";
	uint64_t ns = 0;

	if (irq_thread == THREAD_NULL) {
		say("interrupts: none attached yet\\n");
		return;
	}
	absolutetime_to_nanoseconds(mach_absolute_time() - irq_started, &ns);
	if (irq_by_gic) {
		say("interrupts in %llu s: %llu delivered by the GIC, the thread woken %llu times for them; %llu found pending by "
		    "the %u ms look (a delivery that did not come), %llu kept for a vector masked meanwhile; attached 0x%08x, "
		    "unmasked 0x%08x\\n", ns / NSEC_PER_SEC, kebab_spi_delivered(MSI_FIRST), irq_wakes, irq_looked, IRQ_LOOK_MS,
		    irq_kept, irq_attached, irq_enabled);
	} else {
		say("interrupts in %llu s: looked for every millisecond (the GIC's claim was refused: %d)\\n", ns / NSEC_PER_SEC,
		    irq_claim_error);
	}
	for (unsigned v = 0; v < LX_VECTORS; v++) {
		if (vectors[v].count != 0) {
			snprintf(line + strlen(line), sizeof(line) - strlen(line), " %u: %llu,", v, vectors[v].count);
		}
	}
	say("functions run by vector:%s\\n", line[0] ? line : " none");
}
'''

LX_WEAK_OLD = '''__attribute__((weak)) int
lx_diagnostic(unsigned command)
{
	return command == 0 ? 0 : ENOTSUP;
}
'''
LX_WEAK_NEW = '''__attribute__((weak)) int
lx_diagnostic(unsigned command)
{
	return command == 0 ? 0 : ENOTSUP;
}

/* kebab 0037: the runtime's (lx-0001) */
int lx_station_lose(void);
__attribute__((weak)) int
lx_station_lose(void)
{
	return ENXIO;
}

/* WIFILOSS (console 104): the joined network taken as lost, as when its beacons stop; a test of the loss path */
void kebab_lx_lose(void);
void
kebab_lx_lose(void)
{
	int error = lx_station_lose();

	say("WIFILOSS: %d (%s)\\n", error, error == 0 ? "the network is taken as lost: iOS is told, and its association let go of" :
	    error == ENOTCONN ? "no network is joined" : "the driver is not built in");
	kebab_usb_log_flush();
}
'''

# --------------------------------------------------------------------------- kebab_wifi_net.c

NET_DECL_OLD = 'extern void MiniIONetworkStackStart(void);      /* iokit/Kernel/MiniIONetworkStack.cpp */\n'
NET_DECL_NEW = (NET_DECL_OLD +
                'extern void kebab_lx_irq_say(void);             /* kebab 0037: kebab_lx.c */\n')
NET_SAY_OLD = '''	    lx_queue_out, lx_queue_dropped, lx_refused);
	hk_apple80211_summary();
'''
NET_SAY_NEW = '''	    lx_queue_out, lx_queue_dropped, lx_refused);
	kebab_lx_irq_say();
	hk_apple80211_summary();
'''

# --------------------------------------------------------------------------- kebab_usb.c

USB_EDITS = [
    ('#define UD_BOOST_OFF 103u   /* kebab 0036 */\n',
     '#define UD_BOOST_OFF 103u   /* kebab 0036 */\n'
     '#define UD_WIFI_LOSS 104u   /* kebab 0037 */\n'),
    ('extern void kebab_cpufreq_boost(int);   /* kebab 0036 */\n',
     'extern void kebab_cpufreq_boost(int);   /* kebab 0036 */\n'
     'extern void kebab_lx_lose(void);   /* kebab 0037 */\n'),
    ("""		if (ud_command_seen(buf, received, "BOOSTOFF\\n", sizeof("BOOSTOFF\\n") - 1)) {
			return UD_BOOST_OFF;          /* kebab 0036 */
		}
""", """		if (ud_command_seen(buf, received, "BOOSTOFF\\n", sizeof("BOOSTOFF\\n") - 1)) {
			return UD_BOOST_OFF;          /* kebab 0036 */
		}
		if (ud_command_seen(buf, received, "WIFILOSS\\n", sizeof("WIFILOSS\\n") - 1)) {
			return UD_WIFI_LOSS;          /* kebab 0037 */
		}
"""),
    ("""		kebab_cpufreq_boost(command == UD_BOOST_ON ? 1 : command == UD_BOOST_OFF ? 0 : -1);
	} else if (command == UD_REBOOT_SPMI_REPORT) {
""", """		kebab_cpufreq_boost(command == UD_BOOST_ON ? 1 : command == UD_BOOST_OFF ? 0 : -1);
	} else if (command == UD_WIFI_LOSS) {    /* kebab 0037 */
		kebab_lx_lose();
	} else if (command == UD_REBOOT_SPMI_REPORT) {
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
    if 'kebab_spi_claim' in (tree / 'pexpert/arm/pe_fiq.c').read_text():
        raise SystemExit('already patched')
    lx = tree / 'bsd/dev/kebab_lx.c'
    text = lx.read_text()
    start, end = text.find(LX_IRQ_OLD_START), text.find(LX_IRQ_OLD_END)
    if start < 0 or end < start or text.count(LX_IRQ_OLD_START) != 1:
        raise SystemExit(f'{lx}: the interrupts section is not as expected')
    lx.write_text(text[:start] + LX_IRQ_NEW + text[end + len(LX_IRQ_OLD_END):])
    patch(lx, [(LX_WEAK_OLD, LX_WEAK_NEW)])
    patch(tree / 'pexpert/arm/pe_fiq.c', [(FIQ_CLAIMS_OLD, FIQ_CLAIMS_NEW), (FIQ_BOOT_OLD, FIQ_BOOT_NEW)])
    patch(tree / 'osfmk/arm64/sleh.c', [(SLEH_DECL_OLD, SLEH_DECL_NEW), (SLEH_CALL_OLD, SLEH_CALL_NEW)])
    patch(tree / 'bsd/dev/kebab_wifi_net.c', [(NET_DECL_OLD, NET_DECL_NEW), (NET_SAY_OLD, NET_SAY_NEW)])
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
