#!/usr/bin/env python3
"""Power off, and shut down before the battery runs flat (kebab 0027, on top of 0026).

1. A real power-off. XNU's halt (reboot(RB_HALT): iOS's "slide to power off", or a kernel
   shutdown) ends in PEHaltRestart(kPEHaltCPU). KebabPlatformExpert::haltRestart sent that to the
   stock IODTPlatformExpert path, which returns -1 on this port (no PE_halt_restart), and
   halt_all_cpus() then parked the CPUs with the board still powered and draining. Now a halt
   outside a panic calls PSCI SYSTEM_OFF (0x84000008, mandatory since PSCI 0.2; the firmware
   switches the board off and does not return). If it returns, the halt goes on as before, logged.
   PSCI? also reports SYSTEM_OFF's PSCI_FEATURES answer.

2. The empty-battery guard (bsd/dev/kebab_battery.c, 0022). With no charger, a gauge reading of
   0 % or a pack under 6,500 mV (OnePlus's own qcom,vbatt_power_off, 3,250 mV a cell, two cells)
   for 3 readings in a row (15 s) shuts the system down: reboot_kernel(RB_HALT), which ends every
   program, syncs and unmounts the file systems, then powers off through (1). As the OnePlus 8
   port does (its battery_empty_mv / battery_shutdown). A failed reading never counts.
   Console BATTEMPTY arms a test for this boot: every reading without a charger counts as empty,
   so unplugging the cable shuts the phone down 15 s later.

3. init stays still while the file systems go. Run 36's first "slide to power off" panicked:
   reboot_kernel()'s first pass, vfs_unmountall(TRUE), unmounted the fork's own mounts (/usr/lib's
   bindfs union and the OS and App cryptexes, which hold dyld's extra libraries and the shared
   cache), a launchd thread then faulted (SIGBUS, exit namespace 2 code 0xa), and init's exit
   panicked before the halt. Data had already been unmounted cleanly. On an iPhone the cryptexes
   are grafts that no pass unmounts; stock XNU suspends init only in the second proc_shutdown().
   Now init is suspended right after the first proc_shutdown(), before any unmount; nothing in it
   runs again either way.

4. Preboot can be unmounted. Run 37's shutdown then stalled at "unmount(1) /private/preboot" for a
   minute, until the fork's software watchdog fired (watchdogd was already gone). The SystemOS
   image (kebab_cryptex_media.c: "Keep the FREAD open and its iocount for this immutable boot
   lifetime") and the AppOS image (0020's kebab_appos_media.c, the same) live on Preboot, and a
   vnode with a permanent iocount can never be reclaimed, so a forced unmount waits forever.
   Now Preboot is marked a system mount before the first pass (vfs_setmntsystem), which therefore
   leaves it alone; after that pass, with both cryptex volumes unmounted, both image files are
   closed (their ready flags cleared first; every read checks them), and the second pass
   unmounts Preboot.

usage: patch-kebab-battery-empty.py XNU_TREE
"""
import sys
from pathlib import Path

PE_EDITS = [
    ("""extern "C" bool kebab_usb_console_ready(void);
""", """extern "C" bool kebab_usb_console_ready(void);
extern "C" void kebab_usb_log_flush(void);      /* kebab 0027 */
"""),
    ("""	if (panic_active() && type == kPEHaltCPU) {
		printf("KEBAB PANIC: halt requested after a panic; rebooting via PSCI SYSTEM_RESET\\n");
		return kebab_psci_system_reset();
	}
	return IODTPlatformExpert::haltRestart(type);
""", """	if (panic_active() && type == kPEHaltCPU) {
		printf("KEBAB PANIC: halt requested after a panic; rebooting via PSCI SYSTEM_RESET\\n");
		return kebab_psci_system_reset();
	}
	/*
	 * kebab 0027: power off. The stock path returns -1 for a plain halt on this port and
	 * halt_all_cpus() then parks the CPUs with the board still powered. PSCI SYSTEM_OFF
	 * switches the board off and does not return; if it does, halt as before.
	 */
	if (type == kPEHaltCPU) {
		uint32_t features = kebab_psci_features(0x84000008u);
		printf("KEBAB POWER OFF: PSCI SYSTEM_OFF (PSCI_FEATURES 0x%08x)\\n", features);
		kebab_usb_log_flush();
		delay(300000);
		uint64_t rc = kebab_psci_call(0x84000008ULL, 0, 0);
		printf("KEBAB POWER OFF: SYSTEM_OFF returned 0x%llx; the CPUs halt instead\\n", rc);
		kebab_usb_log_flush();
	}
	return IODTPlatformExpert::haltRestart(type);
"""),
]

REBOOT_EDITS = [
    ("""	printf("KEBAB PSCI: FEATURES(0x%08x)=0x%08x SYSTEM_RESET2 %s\\n",
	    KEBAB_PSCI_RESET2, reset2,
	    reset2 != KEBAB_PSCI_RET_NOT_SUPPORTED ? "supported" : "NOT_SUPPORTED");
""", """	printf("KEBAB PSCI: FEATURES(0x%08x)=0x%08x SYSTEM_RESET2 %s\\n",
	    KEBAB_PSCI_RESET2, reset2,
	    reset2 != KEBAB_PSCI_RET_NOT_SUPPORTED ? "supported" : "NOT_SUPPORTED");
	{
		uint32_t off = kebab_psci_features(0x84000008u);   /* kebab 0027: the halt path uses it */
		printf("KEBAB PSCI: FEATURES(0x%08x)=0x%08x SYSTEM_OFF %s\\n", 0x84000008u, off,
		    off != KEBAB_PSCI_RET_NOT_SUPPORTED ? "supported" : "NOT_SUPPORTED");
	}
"""),
]

BATTERY_EDITS = [
    ("""#include <sys/errno.h>
#include <sys/systm.h>
""", """#include <sys/errno.h>
#include <sys/reboot.h>
#include <sys/systm.h>
"""),
    ("""#define PERIOD_MS               5000u
""", """#define PERIOD_MS               5000u
#define EMPTY_MV                6500    /* kebab 0027: qcom,vbatt_power_off 3250 mV a cell, two cells */
#define EMPTY_READINGS          3u      /* in a row: 15 s */
"""),
    ("""	uint32_t quiet;                 /* readings on a cable in a row with no charge going in */
} kb;""", """	uint32_t quiet;                 /* readings on a cable in a row with no charge going in */
	uint32_t empty_readings;        /* kebab 0027 */
	volatile bool empty_test;
	bool shutting_down;
} kb;"""),
    ("""static void
battery_runs(""", """/*
 * kebab 0027: no charger and the gauge empty (0 %, or the pack under EMPTY_MV) for EMPTY_READINGS
 * readings in a row: shut the system down in order before the cells are drained further.
 * BATTEMPTY's test mode counts every reading without a charger.
 */
static void
empty_check(const struct kebab_battery_state *b)
{
	int mv = b->voltage_uv / 1000, percent = b->percent_hundredths / 100;
	bool test = kb.empty_test;

	if (b->external || (!test && percent > 0 && mv >= EMPTY_MV)) {
		kb.empty_readings = 0;
		return;
	}
	kb.empty_readings++;
	say("%s: %d %%, %d mV, no charger (%u of %u readings)\\n", test ? "empty test" : "empty", percent, mv,
	    kb.empty_readings, EMPTY_READINGS);
	if (kb.empty_readings >= EMPTY_READINGS && !kb.shutting_down) {
		kb.shutting_down = true;
		say("EMPTY%s: no charger for %u readings: the system shuts down and powers off\\n",
		    test ? " (test)" : "", EMPTY_READINGS);
		kebab_usb_log_flush();
		reboot_kernel(RB_HALT, (char *)(test ? "battery empty (test)" : "battery empty"));
	}
}

static void
battery_runs("""),
    ("""			kb.readings++;
			kb.last = b;
			kb.have = true;
			KebabBatteryReport(&b, sizeof(b));
""", """			kb.readings++;
			kb.last = b;
			kb.have = true;
			KebabBatteryReport(&b, sizeof(b));
			empty_check(&b);        /* kebab 0027 */
"""),
    ("""void kebab_battery_boot(void);
void
kebab_battery_boot(void)
""", """/* kebab 0027: BATTEMPTY. For this boot, every reading without a charger counts as empty. */
void kebab_battery_empty_test(void);
void
kebab_battery_empty_test(void)
{
	if (!kb.started) {
		say("BATTEMPTY: the battery is not running\\n");
		return;
	}
	kb.empty_test = true;
	say("BATTEMPTY: test armed: %u readings in a row without a charger (about 15 s after unplugging) shut the system down and power it off\\n",
	    EMPTY_READINGS);
	kebab_usb_log_flush();
}

void kebab_battery_boot(void);
void
kebab_battery_boot(void)
"""),
]

SHUTDOWN_EDITS = [
    ("""		startTime = mach_absolute_time();
		proc_shutdown(TRUE);
		halt_log_enter("proc_shutdown", 0, mach_absolute_time() - startTime);
""", """		startTime = mach_absolute_time();
		proc_shutdown(TRUE);
		halt_log_enter("proc_shutdown", 0, mach_absolute_time() - startTime);
#if defined(KEBAB)
		/*
		 * kebab 0027: launchd runs from the fork's own mounts (the OS cryptex's shared cache,
		 * /usr/lib's union), which vfs_unmountall(TRUE) unmounts; a launchd thread then faulted
		 * and init's exit panicked (run 36). Suspend init now rather than in the second
		 * proc_shutdown(); the calling thread, if it is init's, goes on in the kernel.
		 */
		if (initproc != PROC_NULL) {
			task_suspend_internal(proc_task(initproc));
			printf("KEBAB SHUTDOWN: init suspended before the file systems are unmounted\\n");
		}
		{
			/* kebab 0027: Preboot holds the cryptex images; it waits for the second pass */
			extern void kebab_cryptex_media_shutdown_hold(void);
			extern void kebab_appos_media_shutdown_hold(void);
			kebab_cryptex_media_shutdown_hold();
			kebab_appos_media_shutdown_hold();
		}
#endif
"""),
    ("""		IOSystemShutdownNotification(howto, kIOSystemShutdownNotificationTerminateDEXTs);
""", """#if defined(KEBAB)
		{
			/* kebab 0027: the cryptex volumes are unmounted; close their images on Preboot */
			extern void kebab_cryptex_media_shutdown_release(void);
			extern void kebab_appos_media_shutdown_release(void);
			kebab_cryptex_media_shutdown_release();
			kebab_appos_media_shutdown_release();
		}
#endif
		IOSystemShutdownNotification(howto, kIOSystemShutdownNotificationTerminateDEXTs);
"""),
]

CRYPTEX_EDITS = [
    ("""static LCK_MTX_DECLARE(kcm_prepare_lock, &kcm_group);
""", """static LCK_MTX_DECLARE(kcm_prepare_lock, &kcm_group);

/*
 * kebab 0027: shutdown. The image's iocount lasts the whole boot, so a forced unmount of Preboot
 * would wait for it forever (run 37). Preboot sits out the first unmount pass as a system mount;
 * after that pass, with the cryptex volume gone, the image is closed and the second pass takes
 * Preboot.
 */
void kebab_cryptex_media_shutdown_hold(void);
void
kebab_cryptex_media_shutdown_hold(void)
{
 if (__atomic_load_n(&kcm_ready, __ATOMIC_ACQUIRE) && kcm_backing != NULL) vfs_setmntsystem(kcm_backing);
}

void kebab_cryptex_media_shutdown_release(void);
void
kebab_cryptex_media_shutdown_release(void)
{
 if (!__atomic_exchange_n(&kcm_ready, 0, __ATOMIC_ACQ_REL) || kcm_file == NULLVP) return;
 int error = vnode_close(kcm_file, FREAD, vfs_context_kernel());
 kcm_file = NULLVP;
 printf("KEBAB SHUTDOWN: SystemOS image on Preboot closed (%d)\\n", error);
}
"""),
]

APPOS_EDITS = [
    ("""static uint32_t appos_ready;
""", """static uint32_t appos_ready;

/* kebab 0027: shutdown, as kebab_cryptex_media.c's (the image's iocount lasts the whole boot) */
void kebab_appos_media_shutdown_hold(void);
void
kebab_appos_media_shutdown_hold(void)
{
	if (__atomic_load_n(&appos_ready, __ATOMIC_ACQUIRE) && appos_backing != NULL) {
		vfs_setmntsystem(appos_backing);
	}
}

void kebab_appos_media_shutdown_release(void);
void
kebab_appos_media_shutdown_release(void)
{
	if (!__atomic_exchange_n(&appos_ready, 0, __ATOMIC_ACQ_REL) || appos_file == NULLVP) {
		return;
	}
	int error = vnode_close(appos_file, FREAD, vfs_context_kernel());
	appos_file = NULLVP;
	printf("KEBAB SHUTDOWN: AppOS image on Preboot closed (%d)\\n", error);
}
"""),
]

USB_EDITS = [
    ('#define UD_FB_RECORDS 89u   /* kebab 0025 */\n',
     '#define UD_FB_RECORDS 89u   /* kebab 0025 */\n#define UD_BATTERY_EMPTY_TEST 90u   /* kebab 0027 */\n'),
    ('extern void kebab_framebuffer_records(void);   /* kebab 0025 */\n',
     'extern void kebab_framebuffer_records(void);   /* kebab 0025 */\nextern void kebab_battery_empty_test(void);   /* kebab 0027 */\n'),
    ("""		if (ud_command_seen(buf, received, "FBREC\\n", sizeof("FBREC\\n") - 1)) {
			return UD_FB_RECORDS;         /* kebab 0025 */
		}
""", """		if (ud_command_seen(buf, received, "FBREC\\n", sizeof("FBREC\\n") - 1)) {
			return UD_FB_RECORDS;         /* kebab 0025 */
		}
		if (ud_command_seen(buf, received, "BATTEMPTY\\n", sizeof("BATTEMPTY\\n") - 1)) {
			return UD_BATTERY_EMPTY_TEST; /* kebab 0027 */
		}
"""),
    ("""	} else if (command == UD_FB_RECORDS) {      /* kebab 0025 */
		kebab_framebuffer_records();
""", """	} else if (command == UD_FB_RECORDS) {      /* kebab 0025 */
		kebab_framebuffer_records();
	} else if (command == UD_BATTERY_EMPTY_TEST) {      /* kebab 0027 */
		kebab_battery_empty_test();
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
    if 'kebab_battery_empty_test' in (tree / 'bsd/dev/kebab_battery.c').read_text():
        raise SystemExit('already patched')
    patch(tree / 'iokit/Kernel/arm/KebabPlatformExpert.cpp', PE_EDITS)
    patch(tree / 'bsd/dev/kebab_reboot.c', REBOOT_EDITS)
    patch(tree / 'bsd/dev/kebab_battery.c', BATTERY_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)
    patch(tree / 'bsd/kern/kern_shutdown.c', SHUTDOWN_EDITS)
    patch(tree / 'bsd/dev/kebab_cryptex_media.c', CRYPTEX_EDITS)
    patch(tree / 'bsd/dev/kebab_appos_media.c', APPOS_EDITS)


if __name__ == '__main__':
    main()
