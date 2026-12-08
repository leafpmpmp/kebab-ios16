/*
 * bsd/dev/kebab_battery.c -- kebab 0022: the battery's level and charging state, for iOS.
 *
 * The 8T's fuel gauge is a TI bq27541 at I2C address 0x55 on QUPv3 SE16 (our device tree:
 * i2c@888000, "oplus,bq27541-battery"; pins GPIO48 data and GPIO49 clock, SOUTH tile). As the
 * OnePlus 8 HackiOS port's instantnoodle_battery.c does on the same gauge and pins
 * (Evsio0n/instantnoodle-xnu, APSL-2.0), the bus is driven by hand on the two pins (no QUP clocks,
 * no serial engine): a line is let go (output off, the pin's pull-up) or pulled low (driven 0).
 *
 *   gauge     reads only, the bq27541 map of OnePlus's bq27541_fuelgauger.c: state of charge 0x2c,
 *             voltage 0x08, average current 0x14 (signed, more than 0 while charging), temperature
 *             0x06 (0.1 K), flags 0x0a, remaining 0x10 and full 0x12 charge (mAh), cycles 0x2a, design
 *             0x3c. What answers is the two-cell kind (run 28: an 8.7 V pack, and flags 0x0a reads as
 *             TI's BatteryStatus, as on the bq28z610: INIT bit 7, DSG bit 6, FC bit 5), with the same
 *             registers; the bq27541's own FC (bit 9) would be the remaining-capacity alarm here. Nothing is ever written to the gauge, and no other address on the bus is used (the
 *             Warp MCU 0x0a, the charge-pump divider 0x68, the hl6111r 0x25 are left alone).
 *   charger   PM8150B (SPMI slave 2), read only and twice: USBIN real-time status 0x1310 bit 4 (a cable
 *             in), the charger's state 0x1006 [2:0] (Linux smb5-reg.h), logged only. On the 8T the PM8150B
 *             only watches the port: its USB input is suspended (run 30: 0x1340 = 01, power path 0x52),
 *             so it reads 7 "disabled". The two-cell pack is charged by an MPS MP2650 buck-boost charger
 *             (I2C 0x5c on SE5, "oplus,mp2650-charger"), on its own as the boot chain leaves it; we do not
 *             talk to it.
 *   status    from the cable and the gauge: on a cable and below full is "charging" unless no charge at
 *             all has gone in for a minute (a busy phone on a 500 mA port can draw more than comes in;
 *             without the minute the status bar's bolt would come and go with the load).
 *   iOS       every 5 s the reading goes to iokit/Kernel/KebabBattery.cpp, an IOPMPowerSource.
 *   why       at the first reading, on every cable change and on BATT?, one line of the PM8150B's charger
 *             registers (reads only; Linux smb5-reg.h, the OnePlus 8 port's list plus the watchdog's):
 *             what stops or allows charging -- enable command, pause, inhibit, battery over-voltage,
 *             temperature, input suspend and limits, port type, power path, the charger watchdog.
 *
 * The one hardware change is the two pins' mux and output enable (TLMM SOUTH, 0x0f500000 + 0x1000 n:
 * Qualcomm's kona tile offsets, as the fork's touch code uses them). /chosen/hios-battery = 1 turns it
 * on; without it nothing happens. Console: BATT?.
 */
#if defined(KEBAB)
#include <kern/clock.h>
#include <kern/thread.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <sys/errno.h>
#include <sys/systm.h>
#include "kebab_spmi_bus.h"

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern kern_return_t thread_terminate(thread_t thread);
extern void thread_set_thread_name(thread_t thread, const char *name);
extern void kebab_usb_log_flush(void);
extern void KebabBatteryReport(const void *state, unsigned size);     /* iokit/Kernel/KebabBattery.cpp */

#define say(...) printf("KEBAB BATTERY: " __VA_ARGS__)

#define TLMM_SOUTH              0x0f500000ul
#define PIN_SDA                 48u
#define PIN_SCL                 49u
#define PULL_UP                 3u
#define GAUGE                   0x55
#define FLAG_FC                 (1u << 5)       /* two-cell gauge BatteryStatus: full charge */
#define PM8150B_SID             2u
#define USBIN_RT_STS            0x1310u
#define USBIN_PLUGIN            (1u << 4)
#define CHGR_STATUS_1           0x1006u
#define PERIOD_MS               5000u
#define QUIET_READINGS          12u             /* a minute of readings with no charge going in */

/* The same as struct hk_battery_state of the port's HKBattery.cpp, and as KebabBattery.cpp's copy. */
struct kebab_battery_state {
	uint32_t size;
	int32_t percent_hundredths;
	int32_t voltage_uv;
	int32_t current_ua;             /* more than 0 while the battery takes charge */
	int32_t temperature_hundredths;
	int32_t present, external, status;
	int32_t charge_uah, full_uah, design_uah, cycles;
	int32_t usb_type;
	int32_t usb_voltage_uv, usb_current_ua;
};

static struct {
	vm_offset_t pins;               /* GPIO48's registers; GPIO49's are 0x1000 on */
	uint32_t boot_cfg[2], boot_io[2];
	bool started, have;
	struct kebab_battery_state last;
	int flags, charger_state, raw_mv;
	uint64_t readings, failures, timeouts;
	uint32_t apid_usbin, apid_chgr, apid_dcdc, apid_misc;
	volatile bool dump_wanted;
	uint32_t quiet;                 /* readings on a cable in a row with no charge going in */
} kb;

/* ---- I2C by hand on GPIO48/49 ------------------------------------------------------------------- */

static inline vm_offset_t
pin_reg(unsigned pin, unsigned off)
{
	return kb.pins + (pin - PIN_SDA) * 0x1000u + off;
}

static inline void
wr(vm_offset_t a, uint32_t v)
{
	*(volatile uint32_t *)a = v;
	__asm__ volatile ("dsb osh" ::: "memory");
}

static inline uint32_t
rd(vm_offset_t a)
{
	return *(volatile uint32_t *)a;
}

/* TLMM CFG: [1:0] pull, [5:2] function (0 GPIO), [8:6] drive (2 mA = 0), [9] output enable; IN_OUT: bit 0 in, bit 1 out */
static void
line(unsigned pin, bool high)
{
	if (high) {
		wr(pin_reg(pin, 0), PULL_UP);
	} else {
		wr(pin_reg(pin, 4), 0);
		wr(pin_reg(pin, 0), PULL_UP | (1u << 9));
	}
}

static inline bool
level(unsigned pin)
{
	return rd(pin_reg(pin, 4)) & 1;
}

static inline void
half(void)
{
	delay(4);
}

/* SCL let go and waited for: the gauge stretches the clock while it works. 0, or ETIMEDOUT after 25 ms. */
static int
scl_high(void)
{
	line(PIN_SCL, true);
	for (unsigned us = 0; !level(PIN_SCL); us++) {
		if (us >= 25000) {
			kb.timeouts++;
			return ETIMEDOUT;
		}
		delay(1);
	}
	return 0;
}

static void
bb_start(void)
{
	line(PIN_SDA, true);
	scl_high();
	half();
	line(PIN_SDA, false);
	half();
	line(PIN_SCL, false);
	half();
}

static void
bb_stop(void)
{
	line(PIN_SDA, false);
	half();
	scl_high();
	half();
	line(PIN_SDA, true);
	half();
}

static int
bb_tx(uint8_t byte)
{
	bool nack;

	for (int i = 7; i >= 0; i--) {
		line(PIN_SDA, (byte >> i) & 1);
		half();
		if (scl_high() != 0) {
			return ETIMEDOUT;
		}
		half();
		line(PIN_SCL, false);
	}
	line(PIN_SDA, true);
	half();
	if (scl_high() != 0) {
		return ETIMEDOUT;
	}
	half();
	nack = level(PIN_SDA);
	line(PIN_SCL, false);
	half();
	return nack ? ENXIO : 0;
}

static uint8_t
bb_rx(bool ack)
{
	uint8_t v = 0;

	line(PIN_SDA, true);
	for (int i = 7; i >= 0; i--) {
		half();
		scl_high();
		half();
		v = (uint8_t)(v << 1 | (level(PIN_SDA) ? 1 : 0));
		line(PIN_SCL, false);
	}
	line(PIN_SDA, !ack);
	half();
	scl_high();
	half();
	line(PIN_SCL, false);
	line(PIN_SDA, true);
	half();
	return v;
}

/* A target left holding SDA low (a transfer cut short): nine clocks and a STOP, as I2C recovery goes. */
static void
bb_recover(void)
{
	line(PIN_SDA, true);
	for (int i = 0; i < 9; i++) {
		line(PIN_SCL, false);
		half();
		line(PIN_SCL, true);
		half();
	}
	bb_stop();
}

/* One 16-bit little-endian register of the gauge: write the command, repeated start, read two bytes. */
static int
gauge_word(uint8_t reg, int *value)
{
	uint8_t lo, hi;
	int err;

	bb_start();
	err = bb_tx(GAUGE << 1);
	if (err == 0) {
		err = bb_tx(reg);
	}
	if (err == 0) {
		bb_start();
		err = bb_tx(GAUGE << 1 | 1);
	}
	if (err == 0) {
		lo = bb_rx(true);
		hi = bb_rx(false);
		*value = lo | hi << 8;
	}
	bb_stop();
	return err;
}

/* ---- the charger, over SPMI --------------------------------------------------------------------- */

static int
pmic_read(uint32_t *apid, uint32_t ppid, uint32_t addr, uint8_t *value)
{
	struct kebab_spmi_match matches[4];
	uint8_t a = 0, b = 0;
	int err = 0;

	if (!kebab_spmi_bus_ready()) {
		return ENXIO;
	}
	kebab_spmi_bus_lock();
	if (*apid == 0 && kebab_spmi_scan(ppid, matches, 4) > 0) {
		*apid = matches[0].apid;
	}
	if (*apid == 0) {
		err = ENXIO;
	} else if (kebab_spmi_obs_read_ex(*apid, PM8150B_SID, addr, 1, false, true, &a) != 0 ||
	    kebab_spmi_obs_read_ex(*apid, PM8150B_SID, addr, 2, false, true, &b) != 0) {
		err = EIO;
	} else if (a != b) {
		err = EAGAIN;
	}
	kebab_spmi_bus_unlock();
	*value = a;
	return err;
}

/* ---- one reading -------------------------------------------------------------------------------- */

static bool
sample(struct kebab_battery_state *b)
{
	int soc, mv, ma, temp_dk, flags = 0, rm = 0, fcc = 0, cycles = 0, design = 0;
	uint8_t usbin = 0, chgr = 0xff;
	int err;

	if ((err = gauge_word(0x2c, &soc)) || (err = gauge_word(0x08, &mv)) || (err = gauge_word(0x14, &ma)) ||
	    (err = gauge_word(0x06, &temp_dk))) {
		return false;
	}
	gauge_word(0x0a, &flags);
	gauge_word(0x10, &rm);
	gauge_word(0x12, &fcc);
	gauge_word(0x2a, &cycles);
	gauge_word(0x3c, &design);
	if (soc > 100 || mv < 2500 || mv > 9500 || temp_dk < 2331 || temp_dk > 3631) {
		return false;                   /* (-24..90 C, 2.5..9.5 V: anything else is a bad read) */
	}
	ma = (int16_t)ma;
	bzero(b, sizeof(*b));
	b->size = sizeof(*b);
	b->percent_hundredths = soc * 100;
	b->voltage_uv = mv * 1000;
	b->current_ua = ma * 1000;
	b->temperature_hundredths = temp_dk * 10 - 27315;
	b->present = 1;
	b->charge_uah = rm * 1000;
	b->full_uah = fcc * 1000;
	b->design_uah = design > 1000 && design < 10000 ? design * 1000 : 0;
	b->cycles = cycles < 10000 ? cycles : 0;
	if (pmic_read(&kb.apid_usbin, (PM8150B_SID << 8) | (USBIN_RT_STS >> 8), USBIN_RT_STS, &usbin) == 0) {
		b->external = (usbin & USBIN_PLUGIN) != 0;
	} else {
		b->external = ma > 0;           /* (the charger cannot be asked: taking charge says it is there) */
	}
	if (pmic_read(&kb.apid_chgr, (PM8150B_SID << 8) | (CHGR_STATUS_1 >> 8), CHGR_STATUS_1, &chgr) == 0) {
		chgr &= 7;
	}
	if (!b->external || ma > 0) {
		kb.quiet = 0;
	} else if (kb.quiet < QUIET_READINGS) {
		kb.quiet++;
	}
	/* Linux POWER_SUPPLY_STATUS_*: 1 charging, 2 discharging, 3 not charging, 4 full */
	if (!b->external) {
		b->status = 2;
	} else if (soc >= 100 || (flags & FLAG_FC)) {
		b->status = 4;
	} else if (kb.quiet < QUIET_READINGS) {
		b->status = 1;
	} else {
		b->status = 3;
	}
	kb.flags = flags;
	kb.charger_state = chgr;
	kb.raw_mv = mv;
	return true;
}

static const char *
status_name(int status)
{
	return status == 1 ? "charging" : status == 2 ? "on battery" : status == 4 ? "full" : "on a charger, not charging";
}

/* PM8150B CHGR_STATUS_1 [2:0], Linux smb5-reg.h's order. */
static const char *
charger_name(unsigned state)
{
	static const char *const names[8] = {
		"inhibit", "trickle", "pre-charge", "full-on", "taper", "done", "paused", "disabled",
	};
	return names[state & 7];
}

/* The PM8150B charger's own account, reads only (Linux smb5-reg.h; CHGR 0x10, DCDC 0x11, USBIN 0x13, MISC 0x16). */
static void
charger_dump(const char *why)
{
	static const struct {
		uint16_t addr;
		const char *name;
	} regs[] = {
		{ 0x1006, "status1" }, { 0x1007, "status2" }, { 0x100d, "status7" }, { 0x1042, "chg_en_cmd" },
		{ 0x1043, "pause_cmd" }, { 0x1051, "cfg2" }, { 0x1061, "fcc" }, { 0x1070, "fv" },
		{ 0x1106, "icl_max" }, { 0x1107, "icl_status" }, { 0x1108, "aicl_icl" }, { 0x110a, "aicl" },
		{ 0x110b, "power_path" }, { 0x1307, "apsd_status" }, { 0x1308, "apsd_result" }, { 0x1310, "usbin_rt" },
		{ 0x1340, "usbin_cmd_il" }, { 0x1366, "icl_options" }, { 0x1370, "icl_cfg" }, { 0x1606, "temp_range" },
		{ 0x1610, "misc_rt" }, { 0x1651, "wd_cfg" }, { 0x1653, "wd_timers" },
	};
	char line[256];
	size_t n = 0;

	for (unsigned i = 0; i < sizeof(regs) / sizeof(regs[0]); i++) {
		uint32_t base = regs[i].addr >> 8;
		uint32_t *apid = base == 0x10 ? &kb.apid_chgr : base == 0x11 ? &kb.apid_dcdc : base == 0x13 ? &kb.apid_usbin : &kb.apid_misc;
		uint8_t v = 0;

		if (i % 12 == 0) {
			if (n > 0) {
				say("%s\n", line);     /* (the console cuts lines past about 320 characters) */
			}
			n = snprintf(line, sizeof(line), "charger (%s, %u):", why, i / 12 + 1);
		}
		if (pmic_read(apid, (PM8150B_SID << 8) | base, regs[i].addr, &v) == 0) {
			n += snprintf(line + n, sizeof(line) - n, " %s %02x", regs[i].name, v);
		} else {
			n += snprintf(line + n, sizeof(line) - n, " %s -", regs[i].name);
		}
	}
	say("%s\n", line);
}

static void
battery_runs(__unused void *parameter, __unused wait_result_t result)
{
	struct kebab_battery_state b;
	int said_percent = -1, said_external = -1;
	uint64_t said_at = 0;

	bb_recover();
	for (uint64_t tick = 0;; tick++) {
		bool ok = sample(&b);

		if (!ok) {
			kb.failures++;
			bb_recover();
			ok = sample(&b);
		}
		if (ok) {
			int percent = b.percent_hundredths / 100;

			kb.readings++;
			kb.last = b;
			kb.have = true;
			KebabBatteryReport(&b, sizeof(b));
			if (kb.readings == 1 || percent != said_percent || b.external != said_external || tick - said_at >= 12) {
				say("%d %%, %s; %d mV, %d mA, %d.%d C, %d of %d mAh (design %d), %d cycles; flags 0x%04x, charger %d (%s)\n",
				    percent, status_name(b.status), b.voltage_uv / 1000, b.current_ua / 1000, b.temperature_hundredths / 100,
				    (b.temperature_hundredths % 100) / 10, b.charge_uah / 1000, b.full_uah / 1000, b.design_uah / 1000, b.cycles,
				    (unsigned)kb.flags, kb.charger_state, charger_name(kb.charger_state));
				if (kb.readings == 1 || b.external != said_external) {
					charger_dump(kb.readings == 1 ? "first reading" : b.external ? "cable in" : "cable out");
				}
				said_percent = percent;
				said_external = b.external;
				said_at = tick;
			}
			if (kb.dump_wanted) {
				kb.dump_wanted = false;
				charger_dump("BATT?");
				kebab_usb_log_flush();
			}
		} else if (kb.failures <= 5 || kb.failures % 60 == 0) {
			say("the gauge did not answer (%llu times so far, %llu clock-stretch timeouts)\n", kb.failures, kb.timeouts);
		}
		delay_for_interval(PERIOD_MS, NSEC_PER_MSEC);
	}
}

void kebab_battery_boot(void);
void
kebab_battery_boot(void)
{
	DTEntry entry;
	const void *data = NULL;
	unsigned int size = 0;
	uint32_t on = 0;
	thread_t thread;

	if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	    SecureDTGetProperty(entry, "hios-battery", &data, &size) == kSuccess && data != NULL && size >= 4) {
		memcpy(&on, data, 4);
	}
	if (on != 1) {
		return;
	}
	kb.pins = ml_io_map(TLMM_SOUTH + PIN_SDA * 0x1000ul, 0x2000);
	if (kb.pins == 0) {
		say("the pins cannot be mapped: no battery\n");
		return;
	}
	for (unsigned i = 0; i < 2; i++) {
		kb.boot_cfg[i] = rd(pin_reg(PIN_SDA + i, 0));
		kb.boot_io[i] = rd(pin_reg(PIN_SDA + i, 4));
	}
	say("GPIO48/49 as the boot chain left them: cfg 0x%x/0x%x (function %u/%u), in/out 0x%x/0x%x; now by hand, pull-up\n",
	    kb.boot_cfg[0], kb.boot_cfg[1], (kb.boot_cfg[0] >> 2) & 0xf, (kb.boot_cfg[1] >> 2) & 0xf, kb.boot_io[0], kb.boot_io[1]);
	line(PIN_SDA, true);
	line(PIN_SCL, true);
	if (kernel_thread_start(battery_runs, NULL, &thread) != KERN_SUCCESS) {
		say("no thread: no battery\n");
		return;
	}
	thread_set_thread_name(thread, "kebab-battery");
	thread_deallocate(thread);
	kb.started = true;
}

/* Console BATT?: the last reading and the counts. */
void kebab_battery_report(void);
void
kebab_battery_report(void)
{
	struct kebab_battery_state b = kb.last;

	say("=== BATT? (%s) ===\n", kb.started ? "running" : "not started");
	if (kb.have) {
		say("%d %%, %s; %d mV, %d mA, %d.%02d C; %d of %d mAh, design %d, %d cycles; flags 0x%04x, charger %d (%s)\n",
		    b.percent_hundredths / 100, status_name(b.status), b.voltage_uv / 1000, b.current_ua / 1000,
		    b.temperature_hundredths / 100, b.temperature_hundredths % 100, b.charge_uah / 1000, b.full_uah / 1000,
		    b.design_uah / 1000, b.cycles, (unsigned)kb.flags, kb.charger_state, charger_name(kb.charger_state));
	}
	say("%llu readings, %llu that needed a bus recovery, %llu clock-stretch timeouts\n", kb.readings, kb.failures, kb.timeouts);
	if (kb.started) {
		kb.dump_wanted = true;          /* the battery thread reads the charger within 5 s */
		say("the charger's registers follow from the battery thread\n");
	}
	kebab_usb_log_flush();
}
#endif /* KEBAB */
