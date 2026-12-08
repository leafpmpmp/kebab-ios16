/*
 * bsd/dev/kebab_wifi_net.c -- kebab 0015: Wi-Fi milestone 4, the radio as iOS's network.
 *
 * What the Wi-Fi driver's object (ath11k.o, kebab_lx.c) offers once its radio is registered, given to
 * the parts of the OnePlus 8 HackiOS port (Evsio0n/instantnoodle-xnu 7ae24f5, APSL-2.0) that make it
 * iOS's: en0 (hk_net.c), the station boundary (hk_sta.c), Apple80211 answered in the kernel
 * (hk_apple80211.c), and the registry entries iOS looks for (iokit/Kernel/HKWLAN.cpp,
 * MiniIONetworkStack.cpp). Adapted from that port's bsd/dev/hk_lx.c (frames) and hk_wifi.c (the start):
 *
 *   lx_os_net_*        en0's link: frames to send go through a queue to one thread (the runtime keeps a
 *                      record of each thread that enters it), frames that arrive straight to the stack
 *   lx_os_station*     the station's calls, to hk_sta.c
 *   kebab_wifi_boot()  from bsdinit_task(), before launchd: if /chosen/hios-wifi-auto is not 0, the
 *                      IONetworkStack stand-in, en0 and its registry entries with the radio's address
 *                      (wifid looks for its device once, when it starts), and on a thread of its own
 *                      WIFIUP's bring-up and WIFIATH: the driver comes up beside the system's start and
 *                      stays up as the station (kebab_lx.c's option wifi_station). Without the property
 *                      nothing is done, and the boot is as before.
 *   WIFINET            console: the station's state, the scan cache, the frames, and the Apple80211
 *                      requests iOS has made so far (never what they carry)
 *
 * The radio's address is never printed, and neither is a network's name or key.
 */
#if defined(KEBAB)
#include <kern/kalloc.h>
#include <kern/locks.h>
#include <kern/sched_prim.h>
#include <kern/thread.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <sys/errno.h>
#include <sys/kpi_mbuf.h>
#include <sys/systm.h>
#include <sys/hk_lx.h>
#include <sys/hk_net.h>
#include <sys/hk_sta.h>

extern kern_return_t thread_terminate(thread_t thread);
extern void thread_set_thread_name(thread_t thread, const char *name);
extern void kebab_usb_log_flush(void);
extern void kebab_wifi_pcie_up(void);
extern bool kebab_wifi_pcie_is_up(void);
extern void kebab_wifi_ath_run(void);
extern void MiniIONetworkStackStart(void);      /* iokit/Kernel/MiniIONetworkStack.cpp */

#define say(...) printf("KEBAB WIFI NET: " __VA_ARGS__)

static LCK_GRP_DECLARE(net_lock_group, "kebab-wifi-net");

/* ---- frames: the radio as the link behind en0 (sys/hk_net.h) -------------------------------------- */

#define LX_QUEUE        256

struct lx_frame {
	uint16_t length;
	uint8_t bytes[HK_NET_FRAME_MAX];
};

static bool lx_link_attached;
static LCK_MTX_DECLARE(lx_queue_lock, &net_lock_group);
static struct lx_frame *lx_queue;
static uint32_t lx_queue_in, lx_queue_out;      /* frames put in and taken out, counted from the start */
static uint64_t lx_queue_dropped, lx_refused;

static void
lx_queue_runs(__unused void *parameter, __unused wait_result_t result)
{
	for (;;) {
		struct lx_frame *frame;

		lck_mtx_lock(&lx_queue_lock);
		while (lx_queue_in == lx_queue_out) {
			lck_mtx_sleep(&lx_queue_lock, LCK_SLEEP_DEFAULT, (event_t)&lx_queue_in, THREAD_UNINT);
		}
		frame = &lx_queue[lx_queue_out % LX_QUEUE];     /* (stays ours until lx_queue_out moves) */
		lck_mtx_unlock(&lx_queue_lock);
		if (lx_transmit(frame->bytes, frame->length) != 0) {
			lx_refused++;
		}
		lck_mtx_lock(&lx_queue_lock);
		lx_queue_out++;
		lck_mtx_unlock(&lx_queue_lock);
	}
}

static bool
lx_link_transmit(mbuf_t packet, size_t length)
{
	struct lx_frame *frame;

	lck_mtx_lock(&lx_queue_lock);
	if (length > HK_NET_FRAME_MAX || lx_queue_in - lx_queue_out == LX_QUEUE) {
		lx_queue_dropped++;
		lck_mtx_unlock(&lx_queue_lock);
		return false;
	}
	frame = &lx_queue[lx_queue_in % LX_QUEUE];
	if (mbuf_copydata(packet, 0, length, frame->bytes) != 0) {
		lck_mtx_unlock(&lx_queue_lock);
		return false;
	}
	frame->length = (uint16_t)length;
	lx_queue_in++;
	lck_mtx_unlock(&lx_queue_lock);
	thread_wakeup((event_t)&lx_queue_in);
	return true;
}

static struct hk_net_link lx_link = {
	.name = "the QCA6390 (ath11k)",
	.wireless = true,
	.transmit = lx_link_transmit,
};

/* There is a radio, and this is its address: en0 on it (once; the second call, the driver's, finds it made). */
void
lx_os_net_attach(const unsigned char *address)
{
	thread_t thread;

	if (lx_link_attached) {
		return;
	}
	lx_queue = kalloc_data(LX_QUEUE * sizeof(*lx_queue), Z_WAITOK | Z_ZERO);
	if (lx_queue == NULL || kernel_thread_start(lx_queue_runs, NULL, &thread) != KERN_SUCCESS) {
		say("no memory or no thread for the frames to send: no en0\n");
		return;
	}
	thread_set_thread_name(thread, "wifi-send");
	thread_deallocate(thread);
	memcpy(lx_link.address, address, sizeof(lx_link.address));
	lx_link_attached = hk_net_attach(&lx_link);
	say("%s\n", lx_link_attached ? "en0 is on the radio" : "EN0 CANNOT BE MADE: the radio's frames go nowhere");
}

void
lx_os_net_link(int up)
{
	if (lx_link_attached) {
		hk_net_link_state(up != 0);
	}
}

void
lx_os_net_address(const unsigned char address[6])
{
	if (lx_link_attached) {
		hk_net_address(address);
	}
}

void
lx_os_net_input(const unsigned char *frame, unsigned long length)
{
	if (lx_link_attached && length <= HK_NET_FRAME_MAX) {
		hk_net_input(frame, length);
	}
}

/* ---- the station (sys/hk_sta.h) ------------------------------------------------------------------- */

void
lx_os_station(const struct hk_sta_ops *ops)
{
	say("the driver's station is %s\n", ops != NULL ? "offered: iOS's requests go to it" : "withdrawn");
	hk_sta_attach(ops);
}

void
lx_os_station_lost(int error)
{
	hk_sta_lost(error);
}

/* ---- Wi-Fi at boot ---------------------------------------------------------------------------------- */

static uint32_t
chosen_u32(const char *property)
{
	DTEntry entry;
	const void *data = NULL;
	unsigned int size = 0;
	uint32_t value = 0;

	if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	    SecureDTGetProperty(entry, property, &data, &size) == kSuccess && data != NULL && size >= sizeof(value)) {
		memcpy(&value, data, sizeof(value));
	}
	return value;
}

static void
boot_runs(__unused void *parameter, __unused wait_result_t result)
{
	kebab_wifi_pcie_up();
	if (kebab_wifi_pcie_is_up()) {
		kebab_wifi_ath_run();
	} else {
		say("the link did not come up: no Wi-Fi this boot (en0 stays, without a radio)\n");
	}
	kebab_usb_log_flush();
	thread_terminate(current_thread());
}

void kebab_wifi_boot(void);
void
kebab_wifi_boot(void)
{
	uint8_t address[6];
	thread_t thread;

	if (chosen_u32("hios-wifi-auto") == 0) {
		return;
	}
	say("=== Wi-Fi at boot (/chosen/hios-wifi-auto): IONetworkStack, en0, then the radio beside the start ===\n");
	hk_net_init();
	MiniIONetworkStackStart();
	if (lx_os_radio_address(address)) {
		lx_os_net_attach(address);
	} else {
		say("no radio address in the ADT: en0 is made when the driver offers one\n");
	}
	bzero(address, sizeof(address));
	if (kernel_thread_start(boot_runs, NULL, &thread) != KERN_SUCCESS) {
		say("no thread: the radio is not brought up\n");
		return;
	}
	thread_set_thread_name(thread, "wifi-boot");
	thread_deallocate(thread);
}

/* ---- WIFINET ---------------------------------------------------------------------------------------- */

void kebab_wifi_net_report(void);
void
kebab_wifi_net_report(void)
{
	static const char *const phases[] = { "off", "idle", "scanning", "joining", "joined" };
	struct hk_sta_state *state = kalloc_data(sizeof(*state), Z_WAITOK | Z_ZERO);
	struct hk_sta_bss *bss = kalloc_data(sizeof(*bss), Z_WAITOK | Z_ZERO);
	unsigned heard = 0, low = 0, high = 0;

	say("=== WIFINET ===\n");
	say("en0 %s; the station %s, %s\n", lx_link_attached ? "made" : "not made", hk_sta_present() ? "offered" : "not offered",
	    hk_sta_powered() ? "powered" : "not powered");
	if (state != NULL) {
		hk_sta_state(state);
		say("phase %s, last error %d", (unsigned)state->phase < 5 ? phases[state->phase] : "?", state->last_error);
		if (state->phase == HK_STA_JOINED || state->phase == HK_STA_JOINING) {
			printf(", the network at %u MHz, %d dBm", state->bss.frequency, state->bss.rssi);
		}
		printf("\n");
		bzero(state, sizeof(*state));
	}
	while (bss != NULL && hk_sta_heard(heard, bss)) {
		heard++;
		low += bss->frequency < 4000;
		high += bss->frequency >= 4000;
	}
	say("scan cache: %u access points, %u at 2.4 GHz and %u at 5 GHz\n", heard, low, high);
	say("frames to send: %u queued, %u taken, %llu dropped (queue full), %llu refused by the driver\n", lx_queue_in,
	    lx_queue_out, lx_queue_dropped, lx_refused);
	hk_apple80211_summary();
	say("=== WIFINET end ===\n");
	if (state != NULL) {
		kfree_data(state, sizeof(*state));
	}
	if (bss != NULL) {
		bzero(bss, sizeof(*bss));
		kfree_data(bss, sizeof(*bss));
	}
	kebab_usb_log_flush();
}
#endif /* KEBAB */
