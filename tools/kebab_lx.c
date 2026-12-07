/*
 * bsd/dev/kebab_lx.c -- kebab 0014: the kernel's side of the Wi-Fi driver's object.
 *
 * The driver is Linux's ath11k (7.0.14, unmodified) on FreeBSD's LinuxKPI headers and the OnePlus 8
 * HackiOS port's wifi/lx runtime, built outside this tree into one object (tools/kebab-mk-ath11k.sh)
 * that the kernel's link takes when the build is given it (XNU_EXTRA_LD_ARCHIVES). That object asks
 * for the calls of sys/hk_lx.h, which are here. Adapted from that port's bsd/dev/hk_lx.c
 * (Evsio0n/instantnoodle-xnu 7ae24f5, APSL-2.0) for this kernel and this phone:
 *
 *   memory, threads, one lock, time, random   as hk_lx.c does them
 *   memory the radio sees                     one piece if it can be had (else page by page), a second
 *                                             view without the processor's cache, behind the radio's
 *                                             SMMU context (kebab_wifi_smmu.c) -- as proven on runs 13/14
 *   PCI                                       kebab_wifi_pcie.c: config space (widths 1, 2, 4), BAR 0
 *   interrupts                                the MSI goes to the GIC's SETSPI page (INTIDs 800..831, as
 *                                             in milestone 2). This kernel has no SPI interface for them, so
 *                                             they stay disabled at the GIC and a thread looks at their
 *                                             pending bits every millisecond, clears what it takes and
 *                                             calls the vector's function (masked until it is enabled again)
 *   firmware, the radio's address             /chosen of the ADT: hios-wifi-amss, -m3, -bdf (board.bin:
 *                                             persist's bdwlan.elf, as on run 14), -mac (never printed)
 *   QRTR and QMI                              the port's hk_qrtr_core.c, hk_qrtr_mhi.c and hk_qmi.c as
 *                                             they are, serialized here; datagrams from the radio go
 *                                             through a queue to a thread of their own
 *   the kernel's options                      fixed (the boot arguments have no room): see options[]
 *   network interface, station                not yet (milestone 4): said once, nothing done
 *
 * Console: WIFIATH -- after WIFIUP, never in a boot that ran WIFIFW (both take the chip): lx_start()
 * on a thread of its own: ath11k's PCI probe, MHI, QMI, the firmware ready, WMI, the radio
 * registered, a scan, and down again.
 */
#if defined(KEBAB)
#include <kern/clock.h>
#include <kern/kalloc.h>
#include <kern/locks.h>
#include <kern/sched_prim.h>
#include <kern/thread.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <mach/vm_param.h>
#include <machine/machine_routines.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <sys/errno.h>
#include <sys/param.h>
#include <sys/random.h>
#include <sys/systm.h>
#include <sys/hk_lx.h>
#include <sys/hk_qmi.h>
#include <sys/hk_qrtr.h>
#include <sys/hk_qrtr_mhi.h>
#include <vm/memory_types.h>
#include <arm/memory_types.h>
#include <vm/pmap.h>
#include <vm/vm_kern.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern vm_offset_t ml_io_map_unmappable(vm_offset_t phys_addr, vm_size_t size, unsigned int flags);
extern ppnum_t pmap_find_phys(pmap_t pmap, addr64_t va);
extern kern_return_t pmap_enter(pmap_t pmap, vm_map_offset_t v, ppnum_t pn, vm_prot_t prot, vm_prot_t fault_type,
    unsigned int flags, boolean_t wired);  /* (vm/pmap.h has it for MACH_KERNEL_PRIVATE only) */
extern kern_return_t thread_terminate(thread_t thread);
extern void thread_set_thread_name(thread_t thread, const char *name);
extern void kebab_usb_log_flush(void);
extern bool kebab_wifi_pcie_is_up(void);
extern uint32_t kebab_wifi_pcie_cfg_read_width(uint32_t offset, uint32_t width);
extern void kebab_wifi_pcie_cfg_write_width(uint32_t offset, uint32_t value, uint32_t width);
extern bool kebab_wifi_smmu_on(void);
extern bool kebab_wifi_smmu_map(uint64_t pa, uint64_t size, bool device, uint64_t *iova);
extern bool kebab_wifi_smmu_map_pages(const uint64_t *pa, uint32_t count, uint64_t page, uint64_t *iova);
extern bool kebab_wifi_smmu_align(uint64_t align);
extern void kebab_wifi_smmu_faults(void);
extern bool kebab_wifi_fw_touched(void);

#define say(...) printf("KEBAB WIFI ATH: " __VA_ARGS__)

#define BAR0_PHYS               0x60300000ull
#define BAR0_SIZE               0x100000ul
#define GICD_PHYS               0x17a00000ul
#define GICD_MSI_PAGE           0x17a10000ull
#define GICD_SETSPI_OFFSET      0x40u
#define MSI_FIRST               800u            /* INTID of vector 0 (dt pcie0_msi: SPI 768 + 32) */
#define LX_VECTORS              32u
#define GICD_ICENABLER(n)       (0x180 + 4 * (n))
#define GICD_ISPENDR(n)         (0x200 + 4 * (n))
#define GICD_ICPENDR(n)         (0x280 + 4 * (n))
#define GICD_ICFGR(n)           (0xc00 + 4 * (n))
#define MSI_WORD                25u             /* 800..831: the 26th word of pending bits */

static LCK_GRP_DECLARE(lx_lock_group, "kebab-lx");
static LCK_MTX_DECLARE(lx_lock, &lx_lock_group);

static struct {
	bool started, radio_ready;
	vm_offset_t gicd;
	uint64_t msi_iova;
	uint64_t radio_bytes;
} lx;

static void
cache_clean(vm_offset_t start, vm_size_t size)
{
	for (vm_offset_t line = start & ~63ul; line < start + size; line += 64) {
		__asm__ volatile ("dc civac, %0" : : "r" (line) : "memory");
	}
	__asm__ volatile ("dsb sy" ::: "memory");
}

static inline uint32_t
gicd_rd(uint32_t offset)
{
	return *(volatile uint32_t *)(lx.gicd + offset);
}

static inline void
gicd_wr(uint32_t offset, uint32_t value)
{
	*(volatile uint32_t *)(lx.gicd + offset) = value;
	__asm__ volatile ("dsb sy" ::: "memory");
}

/* The radio's SMMU context on, the GIC's MSI page shown to it, the SPIs disabled and edge-triggered. Once. */
static bool
radio_ready(void)
{
	if (lx.radio_ready) {
		return true;
	}
	lx.gicd = ml_io_map(GICD_PHYS, 0x1000);
	if (lx.gicd == 0 || !kebab_wifi_smmu_on() || !kebab_wifi_smmu_map(GICD_MSI_PAGE, 4096, true, &lx.msi_iova)) {
		say("the radio's SMMU context or the GIC's page cannot be had\n");
		return false;
	}
	gicd_wr(GICD_ICENABLER(MSI_WORD), ~0u);
	gicd_wr(GICD_ICFGR(2 * MSI_WORD), 0xaaaaaaaau);
	gicd_wr(GICD_ICFGR(2 * MSI_WORD + 1), 0xaaaaaaaau);
	gicd_wr(GICD_ICPENDR(MSI_WORD), ~0u);
	lx.radio_ready = true;
	return true;
}

/* ---- memory ------------------------------------------------------------------------------------- */

void *
lx_os_alloc(unsigned long size)
{
	return kalloc_data(size, Z_WAITOK | Z_ZERO);
}

void
lx_os_free(void *memory, unsigned long size)
{
	kfree_data(memory, size);
}

/* Page by page: wired pages, a second view of them without the cache, the radio's addresses one after the other. */
static void *
radio_memory_pages(vm_size_t size, unsigned long long *address)
{
	uint32_t pages = (uint32_t)(size / PAGE_SIZE);
	uint64_t *pa = kalloc_data(pages * sizeof(uint64_t), Z_WAITOK | Z_ZERO), iova = 0;
	vm_offset_t cached = 0, view = 0;

	if (pa == NULL || kmem_alloc(kernel_map, &cached, size, KMA_ZERO | KMA_DATA | KMA_PERMANENT, VM_KERN_MEMORY_IOKIT) !=
	    KERN_SUCCESS) {
		say("no %llu bytes of memory for the radio, even in pieces\n", (uint64_t)size);
		return NULL;
	}
	for (uint32_t i = 0; i < pages; i++) {
		ppnum_t pn = pmap_find_phys(kernel_pmap, (addr64_t)(cached + (vm_offset_t)i * PAGE_SIZE));

		if (pn == 0) {
			say("a page of the radio's memory has no physical address\n");
			return NULL;
		}
		pa[i] = ptoa_64(pn);
	}
	cache_clean(cached, size);
	if (kmem_alloc(kernel_map, &view, size, KMA_PAGEABLE | KMA_DATA, VM_KERN_MEMORY_IOKIT) != KERN_SUCCESS) {
		say("no addresses for the uncached view\n");
		return NULL;
	}
	for (uint32_t i = 0; i < pages; i++) {
		if (pmap_enter(kernel_pmap, view + (vm_offset_t)i * PAGE_SIZE, (ppnum_t)atop_64(pa[i]), VM_PROT_READ | VM_PROT_WRITE,
		    VM_PROT_NONE, VM_WIMG_WCOMB, FALSE) != KERN_SUCCESS) {      /* (as io_map's pmap_map) */
			say("the uncached view of page %u cannot be made\n", i);
			return NULL;
		}
	}
	if (!kebab_wifi_smmu_map_pages(pa, pages, PAGE_SIZE, &iova)) {
		say("the radio cannot be shown its memory\n");
		return NULL;
	}
	*address = iova;
	return (void *)view;
}

void *
lx_os_radio_memory(unsigned long size, unsigned long long *address)
{
	vm_offset_t cached = 0, view;
	vm_size_t bytes = round_page(size);
	uint64_t pa = 0, iova = 0, align = 4096;
	bool whole = false;

	if (!radio_ready()) {
		return NULL;
	}
	/*
	 * The radio's address of the memory aligned to its size's power of two (up to 64 MiB): the runtime's
	 * pool aligns what it hands out within itself, and the QCA6390's firmware crashes on memory that is not
	 * aligned as Linux's DMA API promises (run 15: RDDM right after the answer to its memory request, with
	 * the pool at 0xa0001000).
	 */
	while (align < bytes && align < (64ull << 20)) {
		align <<= 1;
	}
	if (!kebab_wifi_smmu_align(align)) {
		say("no radio addresses aligned to 0x%llx are left\n", align);
		return NULL;
	}
	if (kmem_alloc_contig(kernel_map, &cached, bytes, 0, 0, 0, KMA_DATA | KMA_ZERO | KMA_PERMANENT, VM_KERN_MEMORY_IOKIT) ==
	    KERN_SUCCESS) {
		ppnum_t pn = pmap_find_phys(kernel_pmap, (addr64_t)cached);

		pa = pn ? ptoa_64(pn) : 0;
		whole = pa != 0;
		for (vm_size_t off = 0; whole && off < bytes; off += PAGE_SIZE) {
			ppnum_t page = pmap_find_phys(kernel_pmap, (addr64_t)(cached + off));

			whole = page != 0 && ptoa_64(page) == pa + off;
		}
	}
	if (!whole) {
		say("%llu bytes for the radio are not to be had in one piece: page by page\n", (uint64_t)bytes);
		view = (vm_offset_t)radio_memory_pages(bytes, address);
	} else {
		cache_clean(cached, bytes);
		view = ml_io_map_unmappable((vm_offset_t)pa, bytes, VM_WIMG_WCOMB);
		if (view == 0 || !kebab_wifi_smmu_map(pa, bytes, false, &iova)) {
			say("the radio cannot be shown %llu bytes\n", (uint64_t)bytes);
			return NULL;
		}
		*address = iova;
	}
	if (view != 0) {
		lx.radio_bytes += bytes;
		say("memory the radio sees: %llu KiB at 0x%llx (%llu KiB in all)\n", (uint64_t)bytes >> 10, *address,
		    lx.radio_bytes >> 10);
	}
	return (void *)view;
}

void *
lx_os_map_registers(unsigned long long physical, unsigned long size)
{
	unsigned long long page = trunc_page_64(physical);
	vm_offset_t mapped = ml_io_map((vm_offset_t)page, (vm_size_t)(round_page_64(physical + size) - page));

	return mapped == 0 ? NULL : (void *)(mapped + (vm_offset_t)(physical - page));
}

/* ---- saying things ------------------------------------------------------------------------------ */

void
lx_os_print(const char *text)
{
	printf("%s", text);
}

void
lx_os_tell(const char *text)
{
	printf("%s", text);
}

void
lx_os_panic(const char *text)
{
	panic("%s", text);
}

/* ---- time, threads, sleeping -------------------------------------------------------------------- */

unsigned long long
lx_os_nanoseconds(void)
{
	uint64_t ns;

	absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
	return ns;
}

void *
lx_os_thread_self(void)
{
	return current_thread();
}

struct lx_thread {
	void (*function)(void *);
	void *argument;
};

static void
lx_thread_runs(void *parameter, __unused wait_result_t result)
{
	struct lx_thread start = *(struct lx_thread *)parameter;

	kfree_type(struct lx_thread, parameter);
	start.function(start.argument);
	thread_terminate(current_thread());
}

int
lx_os_thread(const char *name, void (*function)(void *), void *argument)
{
	struct lx_thread *start = kalloc_type(struct lx_thread, Z_WAITOK | Z_ZERO);
	thread_t thread;

	if (start == NULL) {
		return ENOMEM;
	}
	start->function = function;
	start->argument = argument;
	if (kernel_thread_start(lx_thread_runs, start, &thread) != KERN_SUCCESS) {
		kfree_type(struct lx_thread, start);
		return EAGAIN;
	}
	thread_set_thread_name(thread, name);
	thread_deallocate(thread);
	return 0;
}

void
lx_os_lock(void)
{
	lck_mtx_lock(&lx_lock);
}

void
lx_os_unlock(void)
{
	lck_mtx_unlock(&lx_lock);
}

int
lx_os_sleep(const void *address, unsigned long long nanoseconds)
{
	uint64_t deadline;

	if (nanoseconds == 0) {
		return lck_mtx_sleep(&lx_lock, LCK_SLEEP_DEFAULT, (event_t)address, THREAD_UNINT) == THREAD_TIMED_OUT;
	}
	nanoseconds_to_absolutetime(nanoseconds, &deadline);
	deadline += mach_absolute_time();
	return lck_mtx_sleep_deadline(&lx_lock, LCK_SLEEP_DEFAULT, (event_t)address, THREAD_UNINT, deadline) == THREAD_TIMED_OUT;
}

void
lx_os_wakeup(const void *address)
{
	thread_wakeup((event_t)address);
}

/* ---- the rest of the machine -------------------------------------------------------------------- */

void
lx_os_random(void *buffer, unsigned long size)
{
	read_random(buffer, (u_int)size);
}

/*
 * The options the port's kernel takes as boot arguments; this kernel's have no room (604 of 608 bytes),
 * so they are fixed: the registers for real (wifi_lx=2), a scan in lx_start() (wifi_scan=1), Android's
 * dwell for the QCA6390 (wifi_dwell=1, as the port's kernel does on its board); everything else 0
 * (no interrupts mode of its own, no station, no joining, no diagnostics).
 */
static const struct {
	const char *name;
	unsigned value;
} options[] = {
	{ "wifi_lx", 2 },
	{ "wifi_scan", 1 },
	{ "wifi_dwell", 1 },
};

unsigned
lx_os_option(const char *name)
{
	for (unsigned i = 0; i < sizeof(options) / sizeof(options[0]); i++) {
		if (strcmp(name, options[i].name) == 0) {
			return options[i].value;
		}
	}
	return 0;
}

static bool
chosen(const char *property, const void **data, unsigned *size)
{
	DTEntry entry;
	const void *raw = NULL;
	unsigned bytes = 0;

	if (SecureDTLookupEntry(NULL, "/chosen", &entry) != kSuccess ||
	    SecureDTGetProperty(entry, property, &raw, &bytes) != kSuccess || raw == NULL || bytes == 0) {
		return false;
	}
	*data = raw;
	*size = bytes;
	return true;
}

/* The files the driver asks for by Linux's names (ath11k/QCA6390/hw2.0/...), from the ADT. */
int
lx_os_firmware(const char *name, const void **data, unsigned long *size)
{
	static const char *const files[][2] = {
		{ "amss.bin", "hios-wifi-amss" }, { "m3.bin", "hios-wifi-m3" }, { "board.bin", "hios-wifi-bdf" },
	};
	const char *last = strrchr(name, '/');
	unsigned bytes = 0;

	last = last == NULL ? name : last + 1;
	for (unsigned i = 0; i < sizeof(files) / sizeof(files[0]); i++) {
		if (strcmp(last, files[i][0]) == 0 && chosen(files[i][1], data, &bytes)) {
			*size = bytes;
			say("firmware %s: /chosen/%s, %u bytes\n", name, files[i][1], bytes);
			return 0;
		}
	}
	say("firmware %s: none here\n", name);
	return ENOENT;
}

int
lx_os_rproc_boot(void)
{
	return ENXIO;                   /* (the WCN6750's; the QCA6390 is on PCIe) */
}

/* ---- the radio's bus: PCIe 0 (kebab_wifi_pcie.c) ------------------------------------------------ */

unsigned
lx_os_bus(void)
{
	return LX_BUS_PCI;
}

unsigned
lx_os_pci_config_read(unsigned offset, unsigned width)
{
	return kebab_wifi_pcie_cfg_read_width(offset, width);
}

void
lx_os_pci_config_write(unsigned offset, unsigned value, unsigned width)
{
	kebab_wifi_pcie_cfg_write_width(offset, value, width);
}

int
lx_os_pci_bar(unsigned bar, unsigned long long *physical, unsigned long *size)
{
	if (bar != 0 || !kebab_wifi_pcie_is_up()) {
		return 0;
	}
	*physical = BAR0_PHYS;
	*size = BAR0_SIZE;
	return 1;
}

/* the radio's address: /chosen/hios-wifi-mac (6 bytes, from persist's wlan_mac.bin). Never printed. */
int
lx_os_radio_address(unsigned char *address)
{
	const void *data = NULL;
	unsigned bytes = 0;

	if (!chosen("hios-wifi-mac", &data, &bytes) || bytes != 6) {
		say("the radio's address: none in the ADT\n");
		return 0;
	}
	memcpy(address, data, 6);
	say("the radio's address: given (6 bytes, from persist)\n");
	return 1;
}

int
lx_os_network(__unused unsigned char *name, __unused unsigned *name_length, __unused unsigned char *passphrase,
    __unused unsigned *passphrase_length)
{
	return 0;
}

/* ---- QRTR: the port's core and MHI adapter, one caller at a time ----------------------------------- */

struct qrtr_datagram {
	struct qrtr_datagram *next;
	uint32_t length;
	uint8_t data[];
};

static LCK_MTX_DECLARE(qrtr_lock, &lx_lock_group);      /* the core; taken again by its own holder */
static LCK_MTX_DECLARE(qrtr_queue_lock, &lx_lock_group);
static thread_t qrtr_holder;
static unsigned qrtr_depth;
static struct hk_qrtr_mhi qrtr;
static int (*volatile qrtr_carrier)(const void *data, unsigned long length);
static struct qrtr_datagram *qrtr_first, *qrtr_last;
static bool qrtr_made;

static void
qrtr_enter(void)
{
	if (qrtr_holder == current_thread()) {
		qrtr_depth++;
		return;
	}
	lck_mtx_lock(&qrtr_lock);
	qrtr_holder = current_thread();
	qrtr_depth = 1;
}

static void
qrtr_leave(void)
{
	if (--qrtr_depth == 0) {
		qrtr_holder = THREAD_NULL;
		lck_mtx_unlock(&qrtr_lock);
	}
}

static int
qrtr_emit(__unused void *context, const void *packet, size_t length)
{
	int (*send)(const void *, unsigned long) = qrtr_carrier;

	return send != NULL ? send(packet, length) : ENOTCONN;
}

static const struct hk_qrtr_ops *qrtr_inner;

static struct hk_qrtr_port *
qrtr_open(hk_qrtr_receive_t receive, hk_qrtr_server_t server, void *context)
{
	struct hk_qrtr_port *port;

	qrtr_enter();
	port = qrtr_inner->open(receive, server, context);
	qrtr_leave();
	return port;
}

static int
qrtr_send(struct hk_qrtr_port *port, uint32_t node, uint32_t to_port, const void *data, size_t length)
{
	int error;

	qrtr_enter();
	error = qrtr_inner->send(port, node, to_port, data, length);
	qrtr_leave();
	return error;
}

static int
qrtr_lookup(struct hk_qrtr_port *port, uint32_t service, uint32_t version, uint32_t instance)
{
	int error;

	qrtr_enter();
	error = qrtr_inner->lookup(port, service, version, instance);
	hk_qrtr_mhi_fresh(&qrtr);       /* (what is known already, told now) */
	qrtr_leave();
	return error;
}

static void
qrtr_close(struct hk_qrtr_port *port)
{
	qrtr_enter();
	qrtr_inner->close(port);
	qrtr_leave();
}

static const struct hk_qrtr_ops qrtr_ops = { .open = qrtr_open, .send = qrtr_send, .lookup = qrtr_lookup, .close = qrtr_close };

/* The datagrams the radio sent, to the core, on this thread only. */
static void
qrtr_runs(__unused void *parameter, __unused wait_result_t result)
{
	for (;;) {
		struct qrtr_datagram *d;

		lck_mtx_lock(&qrtr_queue_lock);
		while (qrtr_first == NULL) {
			lck_mtx_sleep(&qrtr_queue_lock, LCK_SLEEP_DEFAULT, (event_t)&qrtr_first, THREAD_UNINT);
		}
		d = qrtr_first;
		qrtr_first = d->next;
		qrtr_last = qrtr_first == NULL ? NULL : qrtr_last;
		lck_mtx_unlock(&qrtr_queue_lock);
		qrtr_enter();
		if (hk_qrtr_mhi_input(&qrtr, d->data, d->length) != 0) {
			say("QRTR: a datagram of %u bytes not taken\n", d->length);
		}
		qrtr_leave();
		kfree_data(d, sizeof(*d) + d->length);
	}
}

static bool
qrtr_start(void)
{
	thread_t thread;

	if (qrtr_made) {
		return true;
	}
	hk_qrtr_mhi_init(&qrtr, 1, qrtr_emit, NULL);
	hk_qrtr_mhi_set_active(&qrtr);
	hk_qrtr_mhi_set_up(&qrtr, true);        /* (ports may be opened before the channel is there; sends wait for it) */
	qrtr_inner = hk_qrtr_mhi_ops();
	hk_qmi_set_transport(&qrtr_ops);
	if (kernel_thread_start(qrtr_runs, NULL, &thread) != KERN_SUCCESS) {
		return false;
	}
	thread_set_thread_name(thread, "wifi-qrtr");
	thread_deallocate(thread);
	qrtr_made = true;
	return true;
}

void
lx_os_qrtr_input(const void *data, unsigned long length)
{
	struct qrtr_datagram *d;

	if (length == 0 || length > 16384 || (d = kalloc_data(sizeof(*d) + length, Z_WAITOK)) == NULL) {
		return;
	}
	d->next = NULL;
	d->length = (uint32_t)length;
	memcpy(d->data, data, length);
	lck_mtx_lock(&qrtr_queue_lock);
	if (qrtr_last != NULL) {
		qrtr_last->next = d;
	} else {
		qrtr_first = d;
	}
	qrtr_last = d;
	lck_mtx_unlock(&qrtr_queue_lock);
	thread_wakeup((event_t)&qrtr_first);
}

/* The radio's IPCR channel up (send given) or gone (NULL): when it goes, its node's services go with it. */
void
lx_os_qrtr_attach(int (*send)(const void *data, unsigned long length))
{
	qrtr_carrier = send;
	say("QRTR: the radio's IPCR channel %s\n", send != NULL ? "is up" : "is gone");
	if (send == NULL && qrtr_made) {
		qrtr_enter();
		hk_qrtr_mhi_set_up(&qrtr, false);
		hk_qrtr_mhi_set_up(&qrtr, true);
		qrtr_leave();
	}
}

/* ---- the network interface and the station: milestone 4 ----------------------------------------- */

void
lx_os_net_attach(__unused const unsigned char *address)
{
	say("the driver offers a network interface: not yet (milestone 4)\n");
}

void
lx_os_net_link(__unused int up)
{
}

void
lx_os_net_address(__unused const unsigned char address[6])
{
}

void
lx_os_net_input(__unused const unsigned char *frame, __unused unsigned long length)
{
}

void
lx_os_station(const struct hk_sta_ops *ops)
{
	if (ops != NULL) {
		say("the driver offers its station: not yet (milestone 4)\n");
	}
}

void
lx_os_station_lost(__unused int error)
{
}

/* ---- the radio's interrupts: the GIC's pending bits, looked at every millisecond ------------------- */

static LCK_MTX_DECLARE(irq_lock, &lx_lock_group);
static struct {
	void (*function)(void *);
	void *argument;
	uint64_t count;
} vectors[LX_VECTORS];
static volatile uint32_t irq_attached, irq_enabled, irq_running;
static thread_t irq_thread;

static void
irq_runs(__unused void *parameter, __unused wait_result_t result)
{
	for (;;) {
		uint32_t pending = gicd_rd(GICD_ISPENDR(MSI_WORD)) & irq_attached & irq_enabled;

		if (pending == 0) {
			delay(1000);
			continue;
		}
		gicd_wr(GICD_ICPENDR(MSI_WORD), pending);       /* (one that comes while its function runs is pending again) */
		for (unsigned v = 0; v < LX_VECTORS; v++) {
			void (*function)(void *);
			void *argument;

			if (!(pending & 1u << v)) {
				continue;
			}
			lck_mtx_lock(&irq_lock);
			if (!(irq_attached & irq_enabled & 1u << v)) {
				lck_mtx_unlock(&irq_lock);
				continue;
			}
			irq_enabled &= ~(1u << v);              /* masked until lx_os_irq_enable() */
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
		if (kernel_thread_start(irq_runs, NULL, &irq_thread) != KERN_SUCCESS) {
			irq_thread = THREAD_NULL;
			return ENOMEM;
		}
		thread_set_thread_name(irq_thread, "wifi-irq");
		say("interrupts: the GIC's pending bits of INTIDs %u..%u looked at every millisecond (the SPIs stay disabled)\n",
		    MSI_FIRST, MSI_FIRST + LX_VECTORS - 1);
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
		irq_enabled |= (irq_attached & 1u << vector);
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
	while ((irq_running & 1u << vector) && current_thread() != irq_thread) {
		lck_mtx_sleep(&irq_lock, LCK_SLEEP_DEFAULT, (event_t)&irq_running, THREAD_UNINT);
	}
	lck_mtx_unlock(&irq_lock);
}

void
lx_os_irq_detach_all(void)
{
	lck_mtx_lock(&irq_lock);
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

/* ---- the driver: the object's entry points, or these when it was not linked in -------------------- */

__attribute__((weak)) int
lx_start(void)
{
	say("THE DRIVER IS NOT BUILT IN: this kernel was linked without ath11k.o (tools/kebab-mk-ath11k.sh, "
	    "XNU_EXTRA_LD_ARCHIVES)\n");
	return ENXIO;
}

__attribute__((weak)) void
lx_stop(void)
{
}

__attribute__((weak)) int
lx_prepare(void)
{
	return 0;
}

__attribute__((weak)) int
lx_transmit(__unused const unsigned char *frame, __unused unsigned long length)
{
	return ENXIO;
}

__attribute__((weak)) int
lx_suspend(void)
{
	return ENXIO;
}

__attribute__((weak)) int
lx_resume(void)
{
	return ENXIO;
}

__attribute__((weak)) int
lx_diagnostic(unsigned command)
{
	return command == 0 ? 0 : ENOTSUP;
}

bool kebab_lx_started(void);
bool
kebab_lx_started(void)
{
	return lx.started;
}

static void
ath_runs(__unused void *parameter, __unused wait_result_t result)
{
	uint64_t start = mach_absolute_time(), ns = 0;
	int error;

	say("lx_start(): ath11k's PCI probe, MHI, QMI, the firmware, WMI, the radio, a scan\n");
	kebab_usb_log_flush();
	error = lx_start();
	absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
	say("=== lx_start() returned %d after %llu ms; radio memory %llu KiB; interrupts taken: MHI %llu/%llu/%llu ===\n", error,
	    ns / NSEC_PER_MSEC, lx.radio_bytes >> 10, vectors[0].count, vectors[1].count, vectors[2].count);
	kebab_wifi_smmu_faults();
	say("=== WIFIATH end ===\n");
	kebab_usb_log_flush();
	thread_terminate(current_thread());
}

void kebab_wifi_ath_run(void);
void
kebab_wifi_ath_run(void)
{
	thread_t thread;

	say("=== WIFIATH: Linux's ath11k (7.0.14) on the radio ===\n");
	if (lx.started) {
		say("already run this boot; reboot for another attempt\n");
		goto out;
	}
	if (!kebab_wifi_pcie_is_up()) {
		say("the link is not up: run WIFIUP first\n");
		goto out;
	}
	if (kebab_wifi_fw_touched()) {
		say("WIFIFW ran this boot and holds the chip: reboot, then WIFIUP and WIFIATH\n");
		goto out;
	}
	lx.started = true;
	if (!radio_ready() || !qrtr_start()) {
		say("the radio's memory, interrupts or QRTR cannot be set up\n");
		goto out;
	}
	if (kernel_thread_start(ath_runs, NULL, &thread) != KERN_SUCCESS) {
		say("no thread for the driver\n");
		goto out;
	}
	thread_set_thread_name(thread, "wifi-ath");
	thread_deallocate(thread);
	say("the driver runs on its own thread; its log follows\n");
out:
	kebab_usb_log_flush();
}
#endif /* KEBAB */
