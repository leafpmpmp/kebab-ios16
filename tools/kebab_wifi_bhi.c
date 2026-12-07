/*
 * bsd/dev/kebab_wifi_bhi.c -- kebab 0013: Wi-Fi milestone 2, the QCA6390's firmware boot without a
 * driver. With the link up (kebab_wifi_pcie.c) and the radio's SMMU context on (kebab_wifi_smmu.c):
 *
 *   WIFIBHI  ath11k's sw_reset, ASPM off, MSI on (through the SMMU to the GIC's SETSPI page, data
 *            800), then BHI of the first 512 KiB of amss.bin: the boot ROM (PBL) fetches it through
 *            the SMMU; success is BHI_STATUS 2, then MHISTATUS READY and EE SBL. (2b; worked on run 11)
 *   WIFIFW   the same, then MHI: channel/event/command contexts, the two software event rings given
 *            their credits, M0; in SBL the whole amss.bin through BHIe (512 KiB pieces from a vector
 *            table); then the mission EE (AMSS). Events of both rings are logged as they come. (2c;
 *            worked on run 12)
 *   WIFIQRTR after WIFIFW: the device-wake doorbell held, IPCR channels 20 (out) and 21 (in) started
 *            with START_CHAN commands, receive buffers posted on 21; the firmware's QRTR packets are
 *            decoded and logged, its HELLO answered with ours, its NEW_SERVER announcements listed
 *            (WLFW, service 0x45, is the one ath11k's QMI talks to). (2d; worked on run 13)
 *   WIFIQMI  after WIFIQRTR: ath11k qmi.c's exchange with WLFW (ath11k_qmi_event_server_arrive and what
 *            follows), our QMI coding: indication register, host capabilities, the firmware's
 *            memory request answered with size-aligned memory of ours, target capabilities, the
 *            board data (/chosen/hios-wifi-bdf, persist's bdwlan.elf) in 6 KiB pieces, M3
 *            (/chosen/hios-wifi-m3, m3.bin) by address; then FW_INIT_DONE. (2e)
 *
 * Every step and number is from work/wifi-research/bhi-spec.md (Linux master ath11k pci/pcic/mhi.c and
 * drivers/bus/mhi/host boot/init/pm.c, OpenBSD qwx(4), and the OnePlus 8 HackiOS port's
 * wifi/lx/src/mhi_host.c, whose mhi_host_power_up() and setup_mmio() this follows: READY, MMIO,
 * software event rings with credits, M0, SBL, BHIe, mission; event doorbells rung again every 100 ms).
 * ath11k's QCA6390 MHI config: two software event rings (32 elements on MSI vector 1, 256 on vector
 * 2), a 128-element command ring, IPCR 20/21 with 64 elements each on event ring 1. QRTR as Linux
 * net/qrtr (af_qrtr.c, ns.c) and the donor's hk_qrtr_core.c: our node 1, v1 headers out.
 *
 * Memory the chip writes (contexts, rings, buffers) is mapped a second time without the processor's
 * cache (Normal non-cacheable, as the donor's lx_os_radio_memory() does), so a cache line written back
 * can never undo what the chip wrote beside it; the cached view is cleaned once and not used again.
 *
 * The image comes from /chosen/hios-wifi-amss (the whole of linux-firmware ath11k/QCA6390/hw2.0/
 * amss.bin). All memory the chip sees is permanent and stays mapped: the chip keeps running its
 * firmware afterwards, so a new boot is the way back. One run per boot.
 */
#if defined(KEBAB)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <kern/clock.h>
#include <mach/vm_param.h>
#include <machine/machine_routines.h>
#include <pexpert/device_tree.h>
#include <vm/pmap.h>
#include <vm/vm_kern.h>
#include <vm/memory_types.h>
#include <arm/memory_types.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern vm_offset_t ml_io_map_unmappable(vm_offset_t phys_addr, vm_size_t size, unsigned int flags);
extern ppnum_t pmap_find_phys(pmap_t pmap, addr64_t va);
extern void kebab_usb_log_flush(void);
extern bool kebab_wifi_pcie_is_up(void);
extern uint32_t kebab_wifi_pcie_cfg_read(uint32_t offset);
extern void kebab_wifi_pcie_cfg_write(uint32_t offset, uint32_t value);
extern bool kebab_wifi_smmu_on(void);
extern bool kebab_wifi_smmu_map(uint64_t pa, uint64_t size, bool device, uint64_t *iova);
extern bool kebab_wifi_smmu_map_aligned(uint64_t pa, uint64_t size, uint64_t align, uint64_t *iova);
extern void kebab_wifi_smmu_faults(void);

#define say(...) printf("KEBAB WIFI FW: " __VA_ARGS__)

#define BAR_PHYS                0x60300000ul
#define BAR_SIZE                0x100000ul
#define WINDOW_REG              0x310c
#define WINDOW_ENABLE           0x40000000u
#define WINDOW_START            0x80000u
#define TCSR_SOC_HW_VERSION     0x224
#define PCIE_SOC_GLOBAL_RESET   0x3008
#define PARF_LTSSM              0x1e081b0
#define GCC_PCIE_HOT_RST        0x1e402bc
#define PCIE_INT_ALL_CLEAR      0x1e08228
#define WLAON_QFPROM_PWR_CTRL   0x1f8031c
#define QSERDES_SYSCLK_EN_SEL   0x1e0c0ac
#define PCS_OSC_DTCT_CONFIG1    0x1e0c628
#define PCS_OSC_DTCT_CONFIG2    0x1e0c62c
#define PCS_OSC_DTCT_CONFIG4    0x1e0c634
#define WLAON_WARM_SW_ENTRY     0x1f80504
#define WLAON_SOC_RESET_CAUSE   0x1f8060c
#define WLAON_SW_COLD_RESET     0x1f80500
/* MHI (drivers/bus/mhi/common.h) */
#define MHIREGLEN               0x00
#define MHIVER                  0x08
#define MHICFG                  0x10
#define CHDBOFF                 0x18
#define ERDBOFF                 0x20
#define BHIOFF                  0x28
#define BHIEOFF                 0x2c
#define MHICTRL                 0x38
#define MHISTATUS               0x48
#define CCABAP                  0x58
#define ECABAP                  0x60
#define CRCBAP                  0x68
#define CRDB                    0x70
#define CTRLBASE                0x80
#define CTRLLIMIT               0x88
#define DATABASE                0x98
#define DATALIMIT               0xa0
#define BHI_IMGADDR_LOW         0x08
#define BHI_IMGADDR_HIGH        0x0c
#define BHI_IMGSIZE             0x10
#define BHI_IMGTXDB             0x18
#define BHI_INTVEC              0x20
#define BHI_EXECENV             0x28
#define BHI_STATUS              0x2c
#define BHI_ERRCODE             0x30
#define BHI_ERRDBG1             0x34
#define BHIE_TXVECADDR_LOW      0x2c
#define BHIE_TXVECADDR_HIGH     0x30
#define BHIE_TXVECSIZE          0x34
#define BHIE_TXVECDB            0x3c
#define BHIE_TXVECSTATUS        0x44
#define STATE_M0                2u
#define STATE_SYS_ERR           0xffu
#define EE_SBL                  1u
#define EE_AMSS                 2u
#define EE_RDDM                 3u
#define SEGMENT                 0x80000u        /* SBL size and BHIe piece */
/* MSI: the GIC's SETSPI register, data = SPI 768 + 32 = INTID 800 (dt pcie0_msi@17a10040) */
#define GICD_PHYS               0x17a00000ul
#define GICD_MSI_PAGE           0x17a10000ull
#define GICD_SETSPI_OFFSET      0x40u
#define MSI_DATA                800u
#define MSI_VECTORS_LOG2        5u
#define GICD_ISENABLER(n)       (0x100 + 4 * (n))
#define GICD_ICENABLER(n)       (0x180 + 4 * (n))
#define GICD_ISPENDR(n)         (0x200 + 4 * (n))
#define GICD_ICFGR(n)           (0xc00 + 4 * (n))
/* the control block (64 KiB, one SMMU mapping): contexts, rings, the BHIe vector table */
#define CTL_SIZE                0x10000u
#define CTL_CHANNELS            0x0000u         /* 128 x 44 */
#define CTL_EVENTS              0x2000u         /* 2 x 44 */
#define CTL_COMMAND             0x2100u         /* 44 */
#define CTL_VECTORS             0x3000u
#define CTL_CMD_RING            0x4000u         /* 128 x 16, aligned to 2 KiB */
#define CTL_EV0_RING            0x5000u         /* 32 x 16: control events, MSI vector 1 */
#define CTL_EV1_RING            0x6000u         /* 256 x 16: data events, MSI vector 2 */
#define CTL_TX_RING             0x7000u         /* IPCR 20: 64 x 16 */
#define CTL_RX_RING             0x7400u         /* IPCR 21: 64 x 16 */
/* the data block: QRTR packets both ways */
#define BUF                     0x2000u
#define RX_BUFFERS              32u
#define TX_BUFFERS              8u
#define DATA_SIZE               0x50000u        /* (32 + 8) x 8 KiB */
#define IPCR_OUT                20u
#define IPCR_IN                 21u
#define CMD_START_CHAN          0x12u
#define TRE_FLAGS               (0x2u << 16 | 1u << 9)  /* a transfer element, interrupt at its end (MHI_EOT) */
#define CC_SUCCESS              1u
#define CC_EOT                  2u
#define CC_OVERFLOW             3u
#define CC_EOB                  4u
#define CC_OOB                  5u
#define CC_DB_MODE              6u
/* QRTR (include/uapi/linux/qrtr.h, net/qrtr/af_qrtr.c) */
#define QRTR_NODE_US            1u
#define QRTR_NODE_BCAST         0xffffffffu
#define QRTR_PORT_CTRL          0xfffffffeu
#define QRTR_DATA               1u
#define QRTR_HELLO              2u
#define QRTR_BYE                3u
#define QRTR_NEW_SERVER         4u
#define QRTR_DEL_SERVER         5u
#define QRTR_DEL_CLIENT         6u
#define QRTR_RESUME_TX          7u
#define QRTR_NEW_LOOKUP         10u
#define QRTR_DEL_LOOKUP         11u
#define WLFW_SERVICE            0x45u
#define MAX_SERVERS             16u
/* QMI (include/linux/soc/qcom/qmi.h) and WLFW (ath11k qmi.h; message layouts from qwx(4)'s tables) */
#define QMI_PORT_US             0x4000u
#define QMI_HEADER              7u
#define QMI_REQUEST             0u
#define QMI_RESPONSE            2u
#define QMI_INDICATION          4u
#define WLFW_IND_REGISTER       0x0020u
#define WLFW_FW_READY_IND       0x0021u
#define WLFW_CAP                0x0024u
#define WLFW_BDF_DOWNLOAD       0x0025u
#define WLFW_HOST_CAP           0x0034u
#define WLFW_REQUEST_MEM_IND    0x0035u
#define WLFW_RESPOND_MEM        0x0036u
#define WLFW_FW_MEM_READY_IND   0x0037u
#define WLFW_FW_INIT_DONE_IND   0x0038u
#define WLFW_M3_INFO            0x003cu
#define WLFW_COLD_CAL_DONE_IND  0x003eu
#define WLFW_CLIENT_ID          0x4b4e454cu
#define WLFW_PIECE              6144u           /* QMI_WLANFW_MAX_DATA_SIZE_V01 */
#define WLFW_MAX_SEGMENTS       52u
#define BDF_TYPE_BIN            0u
#define BDF_TYPE_ELF            1u
#define QMI_TIMEOUT_MS          10000u          /* ATH11K_QMI_WLANFW_TIMEOUT_MS */
#define QMI_BODY_MAX            6400u
#define CONTEXT                 44u
#define CTX_CFG                 0
#define CTX_TYPE                4
#define CTX_INDEX               8
#define CTX_RBASE               12
#define CTX_RLEN                20
#define CTX_RP                  28
#define CTX_WP                  36
#define ELEMENT                 16u
#define WAKE_DOORBELL           127u            /* MHI_DEV_WAKE_DB: the last channel doorbell */

static const struct {
	uint32_t ring, elements, vector, moderation_ms;
} event_rings[2] = {
	{ CTL_EV0_RING, 32, 1, 0 },
	{ CTL_EV1_RING, 256, 2, 1 },
};

/* ath11k_mhi_channels_qca6390: LOOPBACK 0/1 on event ring 0, IPCR 20/21 on ring 1; doorbell burst off */
static const struct {
	uint32_t number, type, event_ring;
} channels[4] = {
	{ 0, 1, 0 }, { 1, 2, 0 }, { 20, 1, 1 }, { 21, 2, 1 },
};

/* the rings we produce: commands, IPCR out, IPCR in; rp..wp are the elements the chip has */
struct ring_state {
	uint32_t at, elements, rp, wp;
};

static struct ring_state cmd_ring = { CTL_CMD_RING, 128, 0, 0 }, tx_ring = { CTL_TX_RING, 64, 0, 0 },
    rx_ring = { CTL_RX_RING, 64, 0, 0 };

static struct {
	vm_offset_t bar, gicd;
	vm_offset_t image, ctl, ctl_cached, data, data_cached;    /* ctl, data: the uncached views */
	uint64_t image_pa, image_iova, ctl_pa, ctl_iova, msi_iova, data_pa, data_iova;
	uint32_t image_size, image_alloc;
	uint32_t bhioff, bhieoff, erdboff, chdboff;
	uint32_t ev_rp[2], ev_wp[2];    /* per event ring: the next element to look at, the credit's end */
	uint32_t ee_event;              /* the EE of the newest EE event; ~0 when none */
	uint64_t cmd_ptr;               /* the command waited for, and its completion code (~0: none yet) */
	uint32_t cmd_code;
	bool done, mission, mission_told, qrtr_done, hello_replied;
	uint32_t peer_node, packets_in, packets_out, servers;
	struct {
		uint32_t service, instance, node, port;
	} server[MAX_SERVERS];
	uint64_t last_packet_ns;
	/* QMI: the transaction waited for and its reply; the indications seen */
	bool qmi_done, qmi_answered;
	uint16_t qmi_txn, qmi_wait_txn, qmi_wait_id;
	uint32_t qmi_reply_len, mem_ind_len;
	volatile bool ind_mem, ind_mem_ready, ind_fw_ready, ind_init_done, ind_cal_done;
	uint8_t qmi_reply[2048], mem_ind[2048], qmi_out[QMI_HEADER + QMI_BODY_MAX];
} fw = { .ee_event = ~0u };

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

static void
ms(uint32_t n)
{
	delay(n * 1000);
}

static void
cache_clean(vm_offset_t start, uint32_t size)
{
	for (vm_offset_t line = start & ~63ul; line < start + size; line += 64) {
		__asm__ volatile ("dc civac, %0" : : "r" (line) : "memory");
	}
	__asm__ volatile ("dsb sy" ::: "memory");
}

static void
window(uint32_t offset)
{
	wr(fw.bar + WINDOW_REG, WINDOW_ENABLE | ((offset >> 19) & 0x3f));
	(void)rd(fw.bar + WINDOW_REG);
}

static uint32_t
r32(uint32_t offset)
{
	if (offset < WINDOW_START) {
		return rd(fw.bar + offset);
	}
	window(offset);
	return rd(fw.bar + WINDOW_START + (offset & 0x7ffff));
}

static void
w32(uint32_t offset, uint32_t value)
{
	if (offset < WINDOW_START) {
		wr(fw.bar + offset, value);
		return;
	}
	window(offset);
	wr(fw.bar + WINDOW_START + (offset & 0x7ffff), value);
}

/* A 64-bit MHI register or doorbell: the high word first. */
static void
w64(uint32_t offset, uint64_t value)
{
	w32(offset + 4, (uint32_t)(value >> 32));
	w32(offset, (uint32_t)value);
}

static bool
w32_verified(uint32_t offset, uint32_t mask, uint32_t value, unsigned tries)
{
	for (unsigned i = 0; i < tries; i++) {
		w32(offset, (r32(offset) & ~mask) | (value & mask));
		if ((r32(offset) & mask) == (value & mask)) {
			return true;
		}
		ms(1);
	}
	say("0x%x does not keep 0x%x (reads 0x%x)\n", offset, value & mask, r32(offset));
	return false;
}

/* the control block, as the chip sees it: little-endian words, cleaned to memory by the caller */
static void
put32(uint32_t at, uint32_t v)
{
	*(volatile uint32_t *)(fw.ctl + at) = v;
}

static void
put64(uint32_t at, uint64_t v)
{
	put32(at, (uint32_t)v);
	put32(at + 4, (uint32_t)(v >> 32));
}

static uint32_t
get32(uint32_t at)
{
	return *(volatile uint32_t *)(fw.ctl + at);
}

/* what the chip writes: two loads of 32 bits, low first (its addresses here are below 4 GiB) */
static uint64_t
get64(uint32_t at)
{
	uint32_t low = get32(at);

	return (uint64_t)get32(at + 4) << 32 | low;
}

static void
fence(void)
{
	__asm__ volatile ("dsb sy" ::: "memory");
}

/* a doorbell: what was written to memory before it is visible first */
static void
doorbell(uint32_t offset, uint64_t value)
{
	fence();
	w64(offset, value);
}

static uint64_t
ctl_iova(uint32_t at)
{
	return fw.ctl_iova + at;
}

/* ---- ath11k_pci_power_up: sw_reset --------------------------------------------------------------- */

static bool
sw_reset(void)
{
	uint32_t hw = r32(TCSR_SOC_HW_VERSION);

	say("TCSR_SOC_HW_VERSION 0x%08x (major %u; QCA6390 hw2.0 is 2)\n", hw, hw >> 8 & 0xf);
	if (hw == 0xffffffffu) {
		say("BAR 0 reads all ones: the link is down\n");
		return false;
	}
	ms(100);
	if (!w32_verified(PARF_LTSSM, 0xffffffffu, 0x111, 5)) {
		return false;
	}
	w32(GCC_PCIE_HOT_RST, r32(GCC_PCIE_HOT_RST) | 0x10);
	ms(5);
	w32(PCIE_INT_ALL_CLEAR, 0xffffffffu);
	w32(WLAON_QFPROM_PWR_CTRL, r32(WLAON_QFPROM_PWR_CTRL) & ~0x4u);
	if (!w32_verified(QSERDES_SYSCLK_EN_SEL, 0xffffffffu, 0x10, 10) ||
	    !w32_verified(PCS_OSC_DTCT_CONFIG1, 0xff, 0x02, 10) ||
	    !w32_verified(PCS_OSC_DTCT_CONFIG2, 0xff, 0x52, 10) ||
	    !w32_verified(PCS_OSC_DTCT_CONFIG4, 0xff, 0xff, 10)) {
		return false;
	}
	w32(0x360, 0);
	w32(0x368, 0);
	w32(0x394, 0);
	w32(0x39c, 0);
	say("WLAON cold reset 0x%x, warm entry 0x%x\n", r32(WLAON_SW_COLD_RESET), r32(WLAON_WARM_SW_ENTRY));
	w32(WLAON_WARM_SW_ENTRY, 0);
	ms(10);
	say("SoC reset cause 0x%x (clears on read)\n", r32(WLAON_SOC_RESET_CAUSE));
	ms(10);
	w32(PCIE_SOC_GLOBAL_RESET, r32(PCIE_SOC_GLOBAL_RESET) | 1);
	(void)r32(PCIE_SOC_GLOBAL_RESET);
	ms(10);
	w32(PCIE_SOC_GLOBAL_RESET, r32(PCIE_SOC_GLOBAL_RESET) & ~1u);
	(void)r32(PCIE_SOC_GLOBAL_RESET);
	ms(10);
	window(0);
	if (r32(MHIREGLEN) == 0xffffffffu) {
		say("BAR 0 reads all ones after the global reset\n");
		return false;
	}
	w32(MHICTRL, 0x2);
	ms(10);
	for (unsigned i = 0; r32(MHICTRL) & 0x2; i++) {
		if (i == 50) {
			say("MHICTRL.RESET does not clear (0x%x)\n", r32(MHICTRL));
			return false;
		}
		ms(1);
	}
	return true;
}

/* ---- PCI: COMMAND, ASPM off, MSI on -------------------------------------------------------------- */

static uint32_t
find_capability(uint8_t id)
{
	uint32_t at = kebab_wifi_pcie_cfg_read(0x34) & 0xfc;

	for (unsigned n = 0; at != 0 && n < 48; n++) {
		uint32_t header = kebab_wifi_pcie_cfg_read(at);

		if ((header & 0xff) == id) {
			return at;
		}
		at = header >> 8 & 0xfc;
	}
	return 0;
}

static bool
pci_setup(void)
{
	uint32_t express = find_capability(0x10), msi = find_capability(0x05), ctrl;
	bool wide;

	if (express != 0) {
		uint32_t lnk = kebab_wifi_pcie_cfg_read(express + 0x10);

		kebab_wifi_pcie_cfg_write(express + 0x10, lnk & ~0x3u);
		say("endpoint LNKCTL 0x%x -> 0x%x\n", lnk & 0xffff, kebab_wifi_pcie_cfg_read(express + 0x10) & 0xffff);
	}
	if (msi == 0) {
		say("no MSI capability\n");
		return false;
	}
	ctrl = kebab_wifi_pcie_cfg_read(msi) >> 16;
	wide = (ctrl & 0x80) != 0;
	kebab_wifi_pcie_cfg_write(msi + 4, (uint32_t)(fw.msi_iova + GICD_SETSPI_OFFSET));
	if (wide) {
		kebab_wifi_pcie_cfg_write(msi + 8, (uint32_t)((fw.msi_iova + GICD_SETSPI_OFFSET) >> 32));
		kebab_wifi_pcie_cfg_write(msi + 0xc, MSI_DATA);
	} else {
		kebab_wifi_pcie_cfg_write(msi + 8, MSI_DATA);
	}
	{
		uint32_t capable = ctrl >> 1 & 7, mme = MSI_VECTORS_LOG2 <= capable ? MSI_VECTORS_LOG2 : capable;

		kebab_wifi_pcie_cfg_write(msi, (kebab_wifi_pcie_cfg_read(msi) & 0xffff) | ((ctrl & ~0x70u) | mme << 4 | 1u) << 16);
	}
	kebab_wifi_pcie_cfg_write(0x04, (kebab_wifi_pcie_cfg_read(0x04) & 0xffff) | 1u << 10);
	say("MSI at cap 0x%x: control 0x%x -> 0x%x (%s), address 0x%llx, data %u\n", msi, ctrl,
	    kebab_wifi_pcie_cfg_read(msi) >> 16, wide ? "64-bit" : "32-bit", fw.msi_iova + GICD_SETSPI_OFFSET, MSI_DATA);
	return true;
}

static void
gic_quiet(void)
{
	uint32_t enabled = rd(fw.gicd + GICD_ISENABLER(25));

	say("GIC INTID 800..831: enabled 0x%08x pending 0x%08x cfg 0x%08x 0x%08x\n", enabled, rd(fw.gicd + GICD_ISPENDR(25)),
	    rd(fw.gicd + GICD_ICFGR(50)), rd(fw.gicd + GICD_ICFGR(51)));
	if (enabled != 0) {
		wr(fw.gicd + GICD_ICENABLER(25), enabled);
	}
	wr(fw.gicd + GICD_ICFGR(50), 0xaaaaaaaau);
	wr(fw.gicd + GICD_ICFGR(51), 0xaaaaaaaau);
}

/* ---- memory ------------------------------------------------------------------------------------- */

static bool
contiguous(vm_offset_t *va, uint64_t *pa, uint32_t size, uint32_t align, const char *what)
{
	ppnum_t pn;

	if (kmem_alloc_contig(kernel_map, va, size, align - 1, 0, 0, KMA_DATA | KMA_ZERO | KMA_PERMANENT,
	    VM_KERN_MEMORY_IOKIT) != KERN_SUCCESS) {
		say("no contiguous memory for %s\n", what);
		*va = 0;
		return false;
	}
	pn = pmap_find_phys(kernel_pmap, (addr64_t)*va);
	*pa = pn ? ptoa_64(pn) : 0;
	for (vm_size_t off = 0; off < size; off += PAGE_SIZE) {
		ppnum_t page = pmap_find_phys(kernel_pmap, (addr64_t)(*va + off));

		if (page == 0 || ptoa_64(page) != *pa + off) {
			say("%s is not contiguous\n", what);
			return false;
		}
	}
	return true;
}

/* The same memory again, without the processor's cache; the cached view is clean and never used again. */
static vm_offset_t
uncached(uint64_t pa, uint32_t size, vm_offset_t cached)
{
	cache_clean(cached, size);
	return ml_io_map_unmappable((vm_offset_t)pa, size, VM_WIMG_WCOMB);
}

static bool
memory_ready(void)
{
	DTEntry chosen;
	const void *raw = NULL;
	unsigned bytes = 0;

	if (SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
	    SecureDTGetProperty(chosen, "hios-wifi-amss", &raw, &bytes) != kSuccess || raw == NULL) {
		say("no /chosen/hios-wifi-amss in this ADT\n");
		return false;
	}
	if (bytes < SEGMENT || bytes > 0x800000u || memcmp(raw, "\x7f" "ELF", 4) != 0) {
		say("/chosen/hios-wifi-amss is %u bytes or not an ELF\n", bytes);
		return false;
	}
	fw.image_size = bytes;
	fw.image_alloc = (bytes + SEGMENT - 1) & ~(SEGMENT - 1);
	if (!contiguous(&fw.image, &fw.image_pa, fw.image_alloc, SEGMENT, "the image") ||
	    !contiguous(&fw.ctl_cached, &fw.ctl_pa, CTL_SIZE, CTL_SIZE, "the control block") ||
	    !contiguous(&fw.data_cached, &fw.data_pa, DATA_SIZE, 0x10000u, "the data block")) {
		return false;
	}
	memcpy((void *)fw.image, raw, bytes);
	cache_clean(fw.image, fw.image_alloc);
	fw.ctl = uncached(fw.ctl_pa, CTL_SIZE, fw.ctl_cached);
	fw.data = uncached(fw.data_pa, DATA_SIZE, fw.data_cached);
	if (fw.ctl == 0 || fw.data == 0) {
		say("no uncached view of the control or data block\n");
		return false;
	}
	say("image: %u bytes (%u allocated) at PA 0x%llx; control block at PA 0x%llx, data block at PA 0x%llx (uncached views)\n",
	    bytes, fw.image_alloc, fw.image_pa, fw.ctl_pa, fw.data_pa);
	return kebab_wifi_smmu_on() && kebab_wifi_smmu_map(fw.image_pa, fw.image_alloc, false, &fw.image_iova) &&
	       kebab_wifi_smmu_map(fw.ctl_pa, CTL_SIZE, false, &fw.ctl_iova) &&
	       kebab_wifi_smmu_map(GICD_MSI_PAGE, 4096, true, &fw.msi_iova) &&
	       kebab_wifi_smmu_map(fw.data_pa, DATA_SIZE, false, &fw.data_iova);
}

/* ---- MHI ---------------------------------------------------------------------------------------- */

static void
mmio_setup(void)
{
	uint32_t cfg;

	for (uint32_t at = 0; at < CTL_VECTORS; at += 4) {
		put32(at, 0);                   /* every channel context: disabled, no type */
	}
	for (unsigned c = 0; c < 4; c++) {     /* the configured ones as mhi_init_dev_ctxt leaves them: DISABLED */
		uint32_t ctx = CTL_CHANNELS + channels[c].number * CONTEXT;

		put32(ctx + CTX_CFG, 2u << 8);  /* BRSTMODE: MHI_DB_BRST_DISABLE */
		put32(ctx + CTX_TYPE, channels[c].type);
		put32(ctx + CTX_INDEX, channels[c].event_ring);
	}
	for (unsigned e = 0; e < 2; e++) {
		uint32_t ctx = CTL_EVENTS + e * CONTEXT;
		uint64_t base = ctl_iova(event_rings[e].ring);

		put32(ctx + CTX_CFG, event_rings[e].moderation_ms << 16);
		put32(ctx + CTX_TYPE, 1);       /* a valid event ring */
		put32(ctx + CTX_INDEX, event_rings[e].vector);
		put64(ctx + CTX_RBASE, base);
		put64(ctx + CTX_RLEN, (uint64_t)event_rings[e].elements * ELEMENT);
		put64(ctx + CTX_RP, base);
		put64(ctx + CTX_WP, base + (uint64_t)(event_rings[e].elements - 1) * ELEMENT);   /* credits: all but one */
		fw.ev_rp[e] = 0;
		fw.ev_wp[e] = event_rings[e].elements - 1;
	}
	put64(CTL_COMMAND + CTX_RBASE, ctl_iova(CTL_CMD_RING));
	put64(CTL_COMMAND + CTX_RLEN, 128ull * ELEMENT);
	put64(CTL_COMMAND + CTX_RP, ctl_iova(CTL_CMD_RING));
	put64(CTL_COMMAND + CTX_WP, ctl_iova(CTL_CMD_RING));
	cmd_ring.rp = cmd_ring.wp = 0;
	fence();

	w64(CCABAP, ctl_iova(CTL_CHANNELS));
	w64(ECABAP, ctl_iova(CTL_EVENTS));
	w64(CRCBAP, ctl_iova(CTL_COMMAND));
	w64(CTRLBASE, 0);
	w64(CTRLLIMIT, 0xffffffffull);
	w64(DATABASE, 0);
	w64(DATALIMIT, 0xffffffffull);
	cfg = r32(MHICFG);
	w32(MHICFG, (cfg & 0xffffu) | 2u << 16);        /* two event rings, none of them hardware */
	fw.erdboff = r32(ERDBOFF);
	fw.chdboff = r32(CHDBOFF);
	say("MHI set up: CCABAP 0x%llx ECABAP 0x%llx CRCBAP 0x%llx; MHICFG 0x%x -> 0x%x; CHDBOFF 0x%x ERDBOFF 0x%x\n",
	    ctl_iova(CTL_CHANNELS), ctl_iova(CTL_EVENTS), ctl_iova(CTL_COMMAND), cfg, r32(MHICFG), fw.chdboff, fw.erdboff);
}

static void
ring_event_doorbells(void)
{
	for (unsigned e = 0; e < 2; e++) {
		doorbell(fw.erdboff + 8 * e, ctl_iova(event_rings[e].ring) + (uint64_t)fw.ev_wp[e] * ELEMENT);
	}
}

static void
set_state(uint32_t state)
{
	w32(MHICTRL, (r32(MHICTRL) & ~(0xffu << 8)) | state << 8);
}

static void transfer(uint32_t channel, uint64_t ptr, uint32_t length, uint32_t code);

static void
handle_event(unsigned e, uint32_t index)
{
	uint32_t at = event_rings[e].ring + index * ELEMENT;
	uint64_t ptr = get64(at);
	uint32_t w0 = get32(at + 8), w1 = get32(at + 12), type = w1 >> 16 & 0xff, code = w0 >> 24;

	if (type == 0x22) {
		transfer(w1 >> 24, ptr, w0 & 0xffff, code);
		return;
	}
	say("event ring %u #%u: type 0x%x%s ptr 0x%llx dword0 0x%08x dword1 0x%08x\n", e, index, type,
	    type == 0x20 ? " (state change)" : type == 0x40 ? " (EE change)" : type == 0x21 ? " (command completion)" : "", ptr, w0, w1);
	if (type == 0x40) {
		fw.ee_event = code;
		fw.mission_told |= code == EE_AMSS;
	} else if (type == 0x21 && ptr == fw.cmd_ptr) {
		fw.cmd_code = code;
	}
}

/* Every element the chip has written on either event ring since the last look, then given back. */
static void
service_events(void)
{
	for (unsigned e = 0; e < 2; e++) {
		uint32_t ctx = CTL_EVENTS + e * CONTEXT, n = event_rings[e].elements, upto, handled = 0;
		uint64_t base = ctl_iova(event_rings[e].ring), rp = get64(ctx + CTX_RP);

		if (rp < base || rp >= base + (uint64_t)n * ELEMENT || (rp - base) % ELEMENT != 0) {
			continue;
		}
		upto = (uint32_t)((rp - base) / ELEMENT);
		fence();                        /* (the elements are read after the pointer to them) */
		while (fw.ev_rp[e] != upto && handled < n) {
			handle_event(e, fw.ev_rp[e]);
			fw.ev_rp[e] = fw.ev_rp[e] + 1 == n ? 0 : fw.ev_rp[e] + 1;
			fw.ev_wp[e] = fw.ev_wp[e] + 1 == n ? 0 : fw.ev_wp[e] + 1;
			handled++;
		}
		if (handled != 0) {
			put64(ctx + CTX_WP, base + (uint64_t)fw.ev_wp[e] * ELEMENT);
			doorbell(fw.erdboff + 8 * e, base + (uint64_t)fw.ev_wp[e] * ELEMENT);
		}
	}
}

/* mhi_pm_m0_transition's wake_get(force) and wake_put: the device-wake doorbell set, then cleared */
static void
wake_pulse(void)
{
	doorbell(fw.chdboff + 8 * WAKE_DOORBELL, 1);
	doorbell(fw.chdboff + 8 * WAKE_DOORBELL, 0);
}

/*
 * Watch the device until the goal (or an error state, or the time); events are logged as they come and
 * the event doorbells are rung again every 100 ms (the donor's way: one rung while the device was on its
 * way can be lost).
 *   M0_SBL   M0 in the SBL, and the SBL's EE event (Linux starts BHIe on that event) or 1 s more
 *   BHIE     TXVECSTATUS [31:30] 2 (Linux looks at the status bits only); 3 is an error
 *   MISSION  EXECENV AMSS, or the AMSS EE event
 *   LISTEN   nothing: logs until the time is up
 */
enum watch { WATCH_M0_SBL, WATCH_BHIE, WATCH_MISSION, WATCH_LISTEN };

static bool
watch(enum watch what, uint32_t seconds, uint32_t seq)
{
	uint32_t last_st = ~0u, last_ee = ~0u, last_vec = ~0u, last_pend = ~0u;
	uint64_t start = mach_absolute_time(), ns = 0, last_ring = 0, m0_at = 0;
	bool m0 = false;

	fw.ee_event = ~0u;

	for (;;) {
		uint32_t st = r32(MHISTATUS), ee = r32(fw.bhioff + BHI_EXECENV), vec = r32(fw.bhieoff + BHIE_TXVECSTATUS);
		uint32_t pend = rd(fw.gicd + GICD_ISPENDR(25)), state = st >> 8 & 0xff;

		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		service_events();
		if (st != last_st || ee != last_ee || vec != last_vec || pend != last_pend) {
			say("+%llu ms: MHISTATUS 0x%x (state %u%s) EXECENV %u TXVECSTATUS 0x%08x MSI pending 0x%08x\n", ns / NSEC_PER_MSEC,
			    st, state, st & 4 ? ", SYSERR" : "", ee, vec, pend);
			last_st = st;
			last_ee = ee;
			last_vec = vec;
			last_pend = pend;
		}
		if (st == 0xffffffffu || state == STATE_SYS_ERR || (st & 4) || ee == EE_RDDM) {
			say("the device is in an error state (MHISTATUS 0x%x, EE %u)\n", st, ee);
			return false;
		}
		switch (what) {
		case WATCH_M0_SBL:
			if (state == STATE_M0 && ee == EE_SBL) {
				if (!m0) {
					m0 = true;
					m0_at = ns;
					wake_pulse();
				}
				if (fw.ee_event == EE_SBL) {
					say("M0, and the SBL's EE event\n");
					return true;
				}
				if (ns - m0_at > NSEC_PER_SEC) {
					say("M0 for 1 s without the SBL's EE event; going on\n");
					return true;
				}
			}
			break;
		case WATCH_BHIE:
			if ((vec >> 30) == 3) {
				say("BHIe ERROR: TXVECSTATUS 0x%08x\n", vec);
				return false;
			}
			if ((vec >> 30) == 2) {
				say("BHIe complete: TXVECSTATUS 0x%08x (sequence %s)\n", vec,
				    (vec & 0x3fffffffu) == seq ? "ours" : "not ours");
				return true;
			}
			break;
		case WATCH_MISSION:
			if (ee == EE_AMSS || fw.ee_event == EE_AMSS) {
				return true;
			}
			break;
		case WATCH_LISTEN:
			break;
		}
		if (ns > (uint64_t)seconds * NSEC_PER_SEC) {
			if (what == WATCH_LISTEN) {
				return true;
			}
			say("timed out after %u s\n", seconds);
			return false;
		}
		if (ns - last_ring > 100ull * NSEC_PER_MSEC) {
			ring_event_doorbells();
			last_ring = ns;
		}
		delay(200);
	}
}

/* ---- the run ------------------------------------------------------------------------------------ */

static bool
bhi(void)
{
	uint32_t status = 0, last = ~0u, seq = (uint32_t)(mach_absolute_time() & 0x3fffffffu) | 1u;
	uint64_t start, ns = 0;

	w32(fw.bhioff + BHI_STATUS, 0);
	w32(fw.bhioff + BHI_IMGADDR_HIGH, (uint32_t)(fw.image_iova >> 32));
	w32(fw.bhioff + BHI_IMGADDR_LOW, (uint32_t)fw.image_iova);
	w32(fw.bhioff + BHI_IMGSIZE, SEGMENT);
	__asm__ volatile ("dsb sy" ::: "memory");
	w32(fw.bhioff + BHI_IMGTXDB, seq);
	say("BHI DOORBELL: the first 0x%x bytes at IOVA 0x%llx, sequence 0x%x\n", SEGMENT, fw.image_iova, seq);
	kebab_usb_log_flush();
	start = mach_absolute_time();
	for (;;) {
		status = r32(fw.bhioff + BHI_STATUS);
		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		if (status != last) {
			say("+%llu us: BHI STATUS 0x%08x EXECENV %u MHISTATUS 0x%x\n", ns / 1000, status, r32(fw.bhioff + BHI_EXECENV),
			    r32(MHISTATUS));
			last = status;
		}
		if (status == 0xffffffffu || (status >> 30) >= 2 || ns > 20ull * NSEC_PER_SEC) {
			break;
		}
		delay(200);
	}
	if ((status >> 30) != 2) {
		say("BHI failed: STATUS 0x%x ERRCODE 0x%x ERRDBG 0x%x 0x%x 0x%x\n", status, r32(fw.bhioff + BHI_ERRCODE),
		    r32(fw.bhioff + BHI_ERRDBG1), r32(fw.bhioff + BHI_ERRDBG1 + 4), r32(fw.bhioff + BHI_ERRDBG1 + 8));
		return false;
	}
	for (unsigned i = 0; i < 400 && !((r32(MHISTATUS) & 1) && !(r32(MHICTRL) & 2)); i++) {
		ms(25);
	}
	say("BHI took the first stage after %llu ms; MHISTATUS 0x%x MHICTRL 0x%x EXECENV %u\n", ns / NSEC_PER_MSEC,
	    r32(MHISTATUS), r32(MHICTRL), r32(fw.bhioff + BHI_EXECENV));
	return (r32(MHISTATUS) & 1) != 0;
}

static bool
bhie(void)
{
	uint32_t pieces = (fw.image_size + SEGMENT - 1) / SEGMENT, seq = (uint32_t)(mach_absolute_time() & 0x3fffffffu) | 1u;

	for (uint32_t k = 0; k < pieces; k++) {
		uint32_t length = fw.image_size - k * SEGMENT < SEGMENT ? fw.image_size - k * SEGMENT : SEGMENT;

		put64(CTL_VECTORS + 16 * k, fw.image_iova + (uint64_t)k * SEGMENT);
		put64(CTL_VECTORS + 16 * k + 8, length);
	}
	fence();
	say("BHIe TXVECSTATUS before: 0x%08x\n", r32(fw.bhieoff + BHIE_TXVECSTATUS));
	w32(fw.bhieoff + BHIE_TXVECADDR_HIGH, (uint32_t)(ctl_iova(CTL_VECTORS) >> 32));
	w32(fw.bhieoff + BHIE_TXVECADDR_LOW, (uint32_t)ctl_iova(CTL_VECTORS));
	w32(fw.bhieoff + BHIE_TXVECSIZE, 16 * pieces);
	__asm__ volatile ("dsb sy" ::: "memory");
	w32(fw.bhieoff + BHIE_TXVECDB, (r32(fw.bhieoff + BHIE_TXVECDB) & ~0x3fffffffu) | seq);
	say("BHIe DOORBELL: %u pieces (%u bytes) from the vector table at IOVA 0x%llx, sequence 0x%x\n", pieces, fw.image_size,
	    ctl_iova(CTL_VECTORS), seq);
	kebab_usb_log_flush();
	if (!watch(WATCH_BHIE, 30, seq)) {
		return false;
	}
	say("BHIe: THE WHOLE IMAGE WAS TAKEN\n");
	return true;
}

static void
run(bool full)
{
	say("=== %s: SMMU context, sw_reset, MSI, BHI%s ===\n", full ? "WIFIFW" : "WIFIBHI",
	    full ? ", MHI, M0, BHIe of the whole amss.bin, mission" : " of the first 512 KiB");
	kebab_usb_log_flush();
	if (fw.done) {
		say("already run this boot; reboot for another attempt\n");
		goto out;
	}
	if (!kebab_wifi_pcie_is_up()) {
		say("the link is not up: run WIFIUP first\n");
		goto out;
	}
	fw.done = true;
	fw.bar = ml_io_map(BAR_PHYS, BAR_SIZE);
	fw.gicd = ml_io_map(GICD_PHYS, 0x1000);
	if (fw.bar == 0 || fw.gicd == 0 || !memory_ready()) {
		say("memory or mappings not ready\n");
		goto out;
	}
	{
		uint32_t command = kebab_wifi_pcie_cfg_read(0x04) & 0xffff;

		kebab_wifi_pcie_cfg_write(0x04, command | 0x6);         /* memory space, bus master */
		say("endpoint COMMAND 0x%x -> 0x%x\n", command, kebab_wifi_pcie_cfg_read(0x04) & 0xffff);
	}
	kebab_usb_log_flush();
	if (!sw_reset()) {
		goto out;
	}
	gic_quiet();
	if (!pci_setup()) {
		goto out;
	}
	fw.bhioff = r32(BHIOFF);
	fw.bhieoff = r32(BHIEOFF);
	say("MHI: REGLEN 0x%x CFG 0x%08x BHIOFF 0x%x BHIEOFF 0x%x CTRL 0x%x STATUS 0x%x EXECENV %u\n", r32(MHIREGLEN), r32(MHICFG),
	    fw.bhioff, fw.bhieoff, r32(MHICTRL), r32(MHISTATUS), fw.bhioff < BAR_SIZE ? r32(fw.bhioff + BHI_EXECENV) : ~0u);
	if (fw.bhioff == 0 || fw.bhioff >= BAR_SIZE || fw.bhieoff == 0 || fw.bhieoff >= BAR_SIZE) {
		say("BHI offsets out of range\n");
		goto out;
	}
	for (uint32_t off = 0x60; off <= 0x78; off += 4) {
		w32(fw.bhieoff + off, 0);
	}
	w32(fw.bhioff + BHI_INTVEC, 0);
	if (!bhi()) {
		goto out;
	}
	kebab_wifi_smmu_faults();
	if (!full) {
		goto out;
	}
	mmio_setup();
	ring_event_doorbells();
	set_state(STATE_M0);
	say("M0 asked for (MHICTRL 0x%x)\n", r32(MHICTRL));
	kebab_usb_log_flush();
	if (!watch(WATCH_M0_SBL, 20, 0)) {
		goto faults;
	}
	say("the device is in M0, in its SBL\n");
	if (!bhie()) {
		goto faults;
	}
	if (!watch(WATCH_MISSION, 30, 0)) {
		goto faults;
	}
	say("=== THE CHIP RUNS ITS MISSION FIRMWARE (EE AMSS); MHISTATUS 0x%x ===\n", r32(MHISTATUS));
	kebab_usb_log_flush();
	fw.mission = true;
	(void)watch(WATCH_LISTEN, 3, 0);
faults:
	kebab_wifi_smmu_faults();
out:
	say("=== end ===\n");
	kebab_usb_log_flush();
}

void kebab_wifi_bhi_run(void);
void
kebab_wifi_bhi_run(void)
{
	run(false);
}

void kebab_wifi_fw_run(void);
void
kebab_wifi_fw_run(void)
{
	run(true);
}

/* ---- QRTR over IPCR (WIFIQRTR) -------------------------------------------------------------------- */

static uint32_t
le32(const volatile uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint32_t
le16(const volatile uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8;
}

static uint32_t
port32(uint32_t port)
{
	return port == 0xfffeu || port == 0xffffu ? QRTR_PORT_CTRL : port;
}

static const char *
qrtr_name(uint32_t type)
{
	static const char *const names[] = { "?", "DATA", "HELLO", "BYE", "NEW_SERVER", "DEL_SERVER", "DEL_CLIENT",
		                             "RESUME_TX", "EXIT", "PING", "NEW_LOOKUP", "DEL_LOOKUP" };

	return type < sizeof(names) / sizeof(names[0]) ? names[type] : "?";
}

static uint32_t
channel_context(uint32_t channel)
{
	return CTL_CHANNELS + channel * CONTEXT;
}

static uint64_t
element_iova(const struct ring_state *r, uint32_t index)
{
	return ctl_iova(r->at) + (uint64_t)index * ELEMENT;
}

static void
put_element(struct ring_state *r, uint64_t ptr, uint32_t w0, uint32_t w1)
{
	uint32_t at = r->at + r->wp * ELEMENT;

	put64(at, ptr);
	put32(at + 8, w0);
	put32(at + 12, w1);
	r->wp = r->wp + 1 == r->elements ? 0 : r->wp + 1;
}

/* the chip has the elements rp..wp-1 of a ring (also across its end) */
static bool
outstanding(const struct ring_state *r, uint32_t index)
{
	return r->rp <= r->wp ? index >= r->rp && index < r->wp : index >= r->rp || index < r->wp;
}

/* mhi_ring_chan_db: the context's WP, then the channel's doorbell */
static void
channel_doorbell(uint32_t channel, const struct ring_state *r)
{
	put64(channel_context(channel) + CTX_WP, element_iova(r, r->wp));
	doorbell(fw.chdboff + 8 * channel, element_iova(r, r->wp));
}

static bool qrtr_send(uint32_t type, uint32_t from_port, uint32_t to_node, uint32_t to_port, uint32_t w1, uint32_t w2);
static void qrtr_input(const volatile uint8_t *p, uint32_t length);

/* A transfer event: IPCR out gives its elements back; IPCR in has filled them (the last with `length` bytes). */
static void
transfer(uint32_t channel, uint64_t ptr, uint32_t length, uint32_t code)
{
	struct ring_state *r = channel == IPCR_IN ? &rx_ring : channel == IPCR_OUT ? &tx_ring : NULL;
	uint64_t base;
	uint32_t at;

	if (r == NULL) {
		say("transfer event for channel %u (code %u, %u bytes)\n", channel, code, length);
		return;
	}
	if (code == CC_DB_MODE || code == CC_OOB) {
		say("channel %u: code %u, its doorbell rung again\n", channel, code);
		channel_doorbell(channel, r);
		return;
	}
	if (code != CC_EOT && code != CC_EOB && code != CC_OVERFLOW) {
		say("channel %u: completion code 0x%x for 0x%llx\n", channel, code, ptr);
		return;
	}
	base = ctl_iova(r->at);
	at = ptr >= base && (ptr - base) % ELEMENT == 0 ? (uint32_t)((ptr - base) / ELEMENT) : ~0u;
	if (at >= r->elements || !outstanding(r, at)) {
		say("channel %u: a completion for 0x%llx, not an element the chip has\n", channel, ptr);
		return;
	}
	if (r == &tx_ring) {
		r->rp = at + 1 == r->elements ? 0 : at + 1;
		return;
	}
	for (;;) {
		uint32_t done = r->rp, got = done == at ? length : BUF;
		uint64_t where = get64(r->at + done * ELEMENT);

		r->rp = done + 1 == r->elements ? 0 : done + 1;
		if (where < fw.data_iova || where >= fw.data_iova + (uint64_t)RX_BUFFERS * BUF || (where - fw.data_iova) % BUF) {
			say("channel %u: element %u names no receive buffer of ours (0x%llx)\n", channel, done, where);
		} else {
			if (code == CC_OVERFLOW && done == at) {
				say("channel %u: more came than a buffer holds; dropped\n", channel);
			} else {
				qrtr_input((const volatile uint8_t *)(fw.data + (where - fw.data_iova)), got);
			}
			put_element(r, where, BUF, TRE_FLAGS);          /* the buffer back on the ring */
		}
		if (done == at) {
			break;
		}
	}
	channel_doorbell(IPCR_IN, r);
}

/* A command on the command ring, and its completion (looked for on event ring 0) within 5 s. */
static bool
command(uint32_t channel, uint32_t type)
{
	uint64_t start = mach_absolute_time(), ns = 0, last_ring = 0;

	fw.cmd_ptr = element_iova(&cmd_ring, cmd_ring.wp);
	fw.cmd_code = ~0u;
	put_element(&cmd_ring, 0, 0, channel << 24 | type << 16);
	put64(CTL_COMMAND + CTX_WP, element_iova(&cmd_ring, cmd_ring.wp));
	doorbell(CRDB, element_iova(&cmd_ring, cmd_ring.wp));
	for (;;) {
		service_events();
		if (fw.cmd_code != ~0u) {
			break;
		}
		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		if (ns > 5ull * NSEC_PER_SEC || (r32(MHISTATUS) & 4)) {
			say("command 0x%x for channel %u: no completion (MHISTATUS 0x%x)\n", type, channel, r32(MHISTATUS));
			return false;
		}
		if (ns - last_ring > 100ull * NSEC_PER_MSEC) {
			ring_event_doorbells();
			doorbell(CRDB, element_iova(&cmd_ring, cmd_ring.wp));
			last_ring = ns;
		}
		delay(100);
	}
	cmd_ring.rp = cmd_ring.wp;
	absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
	say("command 0x%x for channel %u: completion code %u after %llu us%s\n", type, channel, fw.cmd_code, ns / 1000,
	    fw.cmd_code == CC_SUCCESS ? "" : " (not success)");
	return fw.cmd_code == CC_SUCCESS;
}

/* mhi_init_chan_ctxt + START_CHAN: the context ENABLED with its ring, then the command. */
static bool
channel_start(uint32_t channel, struct ring_state *r, uint32_t type)
{
	uint32_t ctx = channel_context(channel);
	uint64_t base = ctl_iova(r->at);

	r->rp = r->wp = 0;
	put32(ctx + CTX_CFG, (get32(ctx + CTX_CFG) & ~0xffu) | 1u);     /* MHI_CH_STATE_ENABLED, burst bits kept */
	put32(ctx + CTX_TYPE, type);
	put32(ctx + CTX_INDEX, 1);                                      /* event ring 1 */
	put64(ctx + CTX_RBASE, base);
	put64(ctx + CTX_RLEN, (uint64_t)r->elements * ELEMENT);
	put64(ctx + CTX_RP, base);
	put64(ctx + CTX_WP, base);
	fence();
	if (!command(channel, CMD_START_CHAN)) {
		return false;
	}
	say("channel %u (%s) started: context state %u\n", channel, type == 1 ? "to the chip" : "from the chip",
	    get32(ctx + CTX_CFG) & 0xff);
	return true;
}

/* A packet of ours on IPCR out, QRTR v1: the 32-byte header, the payload, zeros to a multiple of 4. */
static bool
qrtr_packet(uint32_t type, uint32_t from_port, uint32_t to_node, uint32_t to_port, const void *payload, uint32_t size)
{
	uint32_t inflight = (tx_ring.wp + tx_ring.elements - tx_ring.rp) % tx_ring.elements, padded = (size + 3) & ~3u;
	uint32_t header[8] = { 1, type, QRTR_NODE_US, from_port, 0, size, to_node, to_port };
	vm_offset_t buffer;
	uint64_t where;

	if (inflight >= TX_BUFFERS || 32 + padded > BUF) {
		say("QRTR out: %s of %u bytes not sent (%s)\n", qrtr_name(type), size, inflight >= TX_BUFFERS ? "no buffer free" :
		    "too long");
		return false;
	}
	where = fw.data_iova + (uint64_t)(RX_BUFFERS + tx_ring.wp % TX_BUFFERS) * BUF;
	buffer = fw.data + (where - fw.data_iova);
	memcpy((void *)buffer, header, sizeof(header));
	memcpy((void *)(buffer + 32), payload, size);
	for (uint32_t i = size; i < padded; i++) {
		*(volatile uint8_t *)(buffer + 32 + i) = 0;
	}
	put_element(&tx_ring, where, 32 + padded, TRE_FLAGS);
	channel_doorbell(IPCR_OUT, &tx_ring);
	fw.packets_out++;
	return true;
}

/* A control packet of ours: the 20-byte control payload. */
static bool
qrtr_send(uint32_t type, uint32_t from_port, uint32_t to_node, uint32_t to_port, uint32_t w1, uint32_t w2)
{
	uint32_t words[5] = { type, w1, w2, 0, 0 };

	if (!qrtr_packet(type, from_port, to_node, to_port, words, sizeof(words))) {
		return false;
	}
	say("QRTR out: %s from %u:0x%x to %u:0x%x (52 bytes)\n", qrtr_name(type), QRTR_NODE_US, from_port, to_node, to_port);
	return true;
}

static void qmi_input(uint32_t from_node, uint32_t from_port, const volatile uint8_t *p, uint32_t size);

static void
qrtr_input(const volatile uint8_t *p, uint32_t length)
{
	uint32_t version, type, from_node, from_port, to_node, to_port, size, header;
	bool confirm;

	fw.packets_in++;
	absolutetime_to_nanoseconds(mach_absolute_time(), &fw.last_packet_ns);
	if (length >= 32 && p[0] == 1) {
		version = 1;
		type = le32(p + 4);
		from_node = le32(p + 8);
		from_port = port32(le32(p + 12));
		confirm = le32(p + 16) != 0;
		size = le32(p + 20);
		to_node = le32(p + 24);
		to_port = port32(le32(p + 28));
		header = 32;
	} else if (length >= 16 && p[0] == 3) {
		version = 2;
		type = p[1];
		confirm = (p[2] & 1) != 0;
		header = 16 + p[3];
		size = le32(p + 4);
		from_node = le16(p + 8);
		from_port = port32(le16(p + 10));
		to_node = le16(p + 12);
		to_port = port32(le16(p + 14));
	} else {
		say("QRTR in: %u bytes, not a QRTR header: %08x %08x %08x %08x\n", length, length >= 4 ? le32(p) : 0,
		    length >= 8 ? le32(p + 4) : 0, length >= 12 ? le32(p + 8) : 0, length >= 16 ? le32(p + 12) : 0);
		return;
	}
	if (header > length || size > length - header) {
		say("QRTR in: v%u %s, %u bytes said, %u came\n", version, qrtr_name(type), size, length);
		return;
	}
	if (type != QRTR_DATA || confirm) {
		say("QRTR in: v%u %s from %u:0x%x to %u:0x%x, %u bytes%s\n", version, qrtr_name(type), from_node, from_port, to_node,
		    to_port, size, confirm ? ", confirm asked" : "");
	}
	if (fw.peer_node == 0) {
		fw.peer_node = from_node;
	}
	if (confirm) {          /* qrtr_send_resume_tx: from the port it came to, back to its sender */
		(void)qrtr_send(QRTR_RESUME_TX, to_port, from_node, from_port, to_node, to_port);
	}
	p += header;
	if (type == QRTR_DATA) {
		if (to_port == QMI_PORT_US) {
			qmi_input(from_node, from_port, p, size);
		} else {
			say("  data for port 0x%x: %08x %08x %08x %08x\n", to_port, size >= 4 ? le32(p) : 0, size >= 8 ? le32(p + 4) : 0,
			    size >= 12 ? le32(p + 8) : 0, size >= 16 ? le32(p + 12) : 0);
		}
		return;
	}
	if (size < 4) {
		return;
	}
	{
		uint32_t command = le32(p), w[4];

		for (unsigned i = 0; i < 4; i++) {
			w[i] = size >= 8 + 4 * i ? le32(p + 4 + 4 * i) : 0;
		}
		switch (command) {
		case QRTR_HELLO:
			fw.peer_node = from_node;
			if (!fw.hello_replied) {        /* ns.c ctrl_cmd_hello: say_hello back (once, as the donor does) */
				fw.hello_replied = qrtr_send(QRTR_HELLO, QRTR_PORT_CTRL, from_node, QRTR_PORT_CTRL, 0, 0);
			}
			break;
		case QRTR_NEW_SERVER:
			say("  SERVICE %u (0x%x) version %u instance %u at node %u port 0x%x%s\n", w[0], w[0], w[1] & 0xff, w[1] >> 8, w[2],
			    w[3], w[0] == WLFW_SERVICE ? ": WLFW, the firmware's QMI service that ath11k talks to" : "");
			if (fw.servers < MAX_SERVERS) {
				fw.server[fw.servers].service = w[0];
				fw.server[fw.servers].instance = w[1];
				fw.server[fw.servers].node = w[2];
				fw.server[fw.servers].port = w[3];
				fw.servers++;
			}
			break;
		case QRTR_DEL_SERVER:
			say("  service %u instance 0x%x at node %u port 0x%x went away\n", w[0], w[1], w[2], w[3]);
			break;
		default:
			say("  control %s: %08x %08x %08x %08x\n", qrtr_name(command), w[0], w[1], w[2], w[3]);
			break;
		}
	}
}

void kebab_wifi_qrtr_run(void);
void
kebab_wifi_qrtr_run(void)
{
	uint64_t start, ns = 0, last_ring = 0, now = 0;
	uint32_t last_st = ~0u;
	bool hello_tried = false;

	say("=== WIFIQRTR: device wake, IPCR 20/21 started, QRTR HELLO, the firmware's services ===\n");
	kebab_usb_log_flush();
	if (!fw.mission) {
		say("the chip is not in mission mode: run WIFIUP, then WIFIFW\n");
		goto out;
	}
	if (fw.qrtr_done) {
		say("already run this boot; reboot for another attempt\n");
		goto out;
	}
	fw.qrtr_done = true;
	service_events();
	say("MHISTATUS 0x%x EXECENV %u; the AMSS EE event %s\n", r32(MHISTATUS), r32(fw.bhioff + BHI_EXECENV),
	    fw.mission_told ? "came" : "has not come");
	doorbell(fw.chdboff + 8 * WAKE_DOORBELL, 1);     /* held from now on: the chip stays in M0 */
	for (unsigned i = 0; i < 100 && (r32(MHISTATUS) >> 8 & 0xff) != STATE_M0; i++) {
		service_events();
		ring_event_doorbells();
		ms(20);
	}
	if ((r32(MHISTATUS) >> 8 & 0xff) != STATE_M0 || (r32(MHISTATUS) & 4)) {
		say("the chip is not in M0 (MHISTATUS 0x%x)\n", r32(MHISTATUS));
		goto faults;
	}
	kebab_usb_log_flush();
	if (!channel_start(IPCR_OUT, &tx_ring, 1) || !channel_start(IPCR_IN, &rx_ring, 2)) {
		goto faults;
	}
	for (uint32_t i = 0; i < RX_BUFFERS; i++) {
		put_element(&rx_ring, fw.data_iova + (uint64_t)i * BUF, BUF, TRE_FLAGS);
	}
	channel_doorbell(IPCR_IN, &rx_ring);
	say("%u receive buffers of %u bytes posted on channel %u\n", RX_BUFFERS, BUF, IPCR_IN);
	kebab_usb_log_flush();

	start = mach_absolute_time();
	fw.last_packet_ns = 0;
	for (;;) {
		uint32_t st = r32(MHISTATUS);
		uint64_t since;

		service_events();
		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		absolutetime_to_nanoseconds(mach_absolute_time(), &now);
		if (st != last_st) {
			say("+%llu ms: MHISTATUS 0x%x (state %u%s)\n", ns / NSEC_PER_MSEC, st, st >> 8 & 0xff, st & 4 ? ", SYSERR" : "");
			last_st = st;
		}
		if (st == 0xffffffffu || (st & 4) || (st >> 8 & 0xff) == STATE_SYS_ERR) {
			say("the chip is in an error state\n");
			break;
		}
		if (!hello_tried && fw.packets_in == 0 && ns > 3ull * NSEC_PER_SEC) {
			say("nothing from the chip in 3 s: our HELLO, broadcast (as Linux's name service says it at start)\n");
			hello_tried = true;
			(void)qrtr_send(QRTR_HELLO, QRTR_PORT_CTRL, QRTR_NODE_BCAST, QRTR_PORT_CTRL, 0, 0);
		}
		since = fw.last_packet_ns != 0 ? now - fw.last_packet_ns : 0;
		if (ns > 15ull * NSEC_PER_SEC || (fw.servers != 0 && since > 3ull * NSEC_PER_SEC)) {
			break;
		}
		if (ns - last_ring > 100ull * NSEC_PER_MSEC) {
			ring_event_doorbells();
			last_ring = ns;
		}
		delay(200);
	}
	say("QRTR: %u packets in, %u out; the chip is node %u; %u service(s) announced%s\n", fw.packets_in, fw.packets_out,
	    fw.peer_node, fw.servers, fw.servers != 0 ? ":" : "");
	for (uint32_t i = 0; i < fw.servers; i++) {
		say("  service %u (0x%x) version %u instance %u at %u:0x%x\n", fw.server[i].service, fw.server[i].service,
		    fw.server[i].instance & 0xff, fw.server[i].instance >> 8, fw.server[i].node, fw.server[i].port);
	}
	for (uint32_t i = 0; i < fw.servers; i++) {
		if (fw.server[i].service == WLFW_SERVICE) {
			say("=== THE FIRMWARE'S WLFW SERVICE IS THERE: QMI can begin ===\n");
			break;
		}
	}
faults:
	kebab_wifi_smmu_faults();
out:
	say("=== WIFIQRTR end ===\n");
	kebab_usb_log_flush();
}

/* ---- QMI: the WLFW client (WIFIQMI) ---------------------------------------------------------------- */

static const char *
wlfw_name(uint32_t id)
{
	switch (id) {
	case WLFW_IND_REGISTER: return "IND_REGISTER";
	case WLFW_FW_READY_IND: return "FW_READY";
	case WLFW_CAP: return "CAP";
	case WLFW_BDF_DOWNLOAD: return "BDF_DOWNLOAD";
	case WLFW_HOST_CAP: return "HOST_CAP";
	case WLFW_REQUEST_MEM_IND: return "REQUEST_MEM";
	case WLFW_RESPOND_MEM: return "RESPOND_MEM";
	case WLFW_FW_MEM_READY_IND: return "FW_MEM_READY";
	case WLFW_FW_INIT_DONE_IND: return "FW_INIT_DONE";
	case WLFW_M3_INFO: return "M3_INFO";
	case WLFW_COLD_CAL_DONE_IND: return "COLD_BOOT_CAL_DONE";
	default: return "?";
	}
}

static void
copy_in(uint8_t *to, const volatile uint8_t *from, uint32_t n)
{
	for (uint32_t i = 0; i < n; i++) {
		to[i] = from[i];
	}
}

/* A QMI message on our port 0x4000: a response we wait for, or an indication. */
static void
qmi_input(uint32_t from_node, uint32_t from_port, const volatile uint8_t *p, uint32_t size)
{
	uint32_t type, txn, id, len;

	if (size < QMI_HEADER) {
		say("QMI in: %u bytes from %u:0x%x, shorter than a header\n", size, from_node, from_port);
		return;
	}
	type = p[0];
	txn = le16(p + 1);
	id = le16(p + 3);
	len = le16(p + 5);
	if (QMI_HEADER + len > size) {
		say("QMI in: message 0x%x says %u bytes, %u came\n", id, len, size - QMI_HEADER);
		return;
	}
	p += QMI_HEADER;
	if (type == QMI_RESPONSE) {
		if (txn == fw.qmi_wait_txn && id == fw.qmi_wait_id && len <= sizeof(fw.qmi_reply) && !fw.qmi_answered) {
			copy_in(fw.qmi_reply, p, len);
			fw.qmi_reply_len = len;
			fw.qmi_answered = true;
		} else {
			say("QMI in: a response nobody waits for: message 0x%x (%s), transaction %u, %u bytes\n", id, wlfw_name(id), txn, len);
		}
		return;
	}
	if (type != QMI_INDICATION) {
		say("QMI in: message type %u, id 0x%x, %u bytes\n", type, id, len);
		return;
	}
	say("QMI in: INDICATION 0x%x (%s), %u bytes\n", id, wlfw_name(id), len);
	switch (id) {
	case WLFW_REQUEST_MEM_IND:
		if (len <= sizeof(fw.mem_ind)) {
			copy_in(fw.mem_ind, p, len);
			fw.mem_ind_len = len;
			fw.ind_mem = true;
		}
		break;
	case WLFW_FW_MEM_READY_IND:
		fw.ind_mem_ready = true;
		break;
	case WLFW_FW_READY_IND:
		fw.ind_fw_ready = true;
		break;
	case WLFW_FW_INIT_DONE_IND:
		fw.ind_init_done = true;
		break;
	case WLFW_COLD_CAL_DONE_IND:
		fw.ind_cal_done = true;
		break;
	default:
		say("  %08x %08x %08x %08x\n", len >= 4 ? le32(p) : 0, len >= 8 ? le32(p + 4) : 0, len >= 12 ? le32(p + 8) : 0,
		    len >= 16 ? le32(p + 12) : 0);
		break;
	}
}

/* The TLVs of a request: type, 16-bit length, value (qmi_encode, in the order of the message's table). */
struct tlvs {
	uint32_t n;
	uint8_t b[QMI_BODY_MAX];
};

static void
tlv(struct tlvs *t, uint8_t type, const void *value, uint32_t length)
{
	t->b[t->n] = type;
	t->b[t->n + 1] = (uint8_t)length;
	t->b[t->n + 2] = (uint8_t)(length >> 8);
	memcpy(t->b + t->n + 3, value, length);
	t->n += 3 + length;
}

static void
tlv8(struct tlvs *t, uint8_t type, uint8_t value)
{
	tlv(t, type, &value, 1);
}

static void
tlv32(struct tlvs *t, uint8_t type, uint32_t value)
{
	tlv(t, type, &value, 4);        /* (little-endian, as this processor) */
}

static void
tlv64(struct tlvs *t, uint8_t type, uint64_t value)
{
	tlv(t, type, &value, 8);
}

/* A TLV of the reply waited for; NULL when it isn't there. */
static const uint8_t *
reply_tlv(uint8_t type, uint32_t *length)
{
	for (uint32_t at = 0; at + 3 <= fw.qmi_reply_len;) {
		uint32_t l = fw.qmi_reply[at + 1] | (uint32_t)fw.qmi_reply[at + 2] << 8;

		if (at + 3 + l > fw.qmi_reply_len) {
			return NULL;
		}
		if (fw.qmi_reply[at] == type) {
			*length = l;
			return fw.qmi_reply + at + 3;
		}
		at += 3 + l;
	}
	return NULL;
}

/* Wait (servicing the rings) until *flag is set or ms have passed. */
static bool
wait_flag(volatile bool *flag, uint32_t ms_max)
{
	uint64_t start = mach_absolute_time(), ns = 0, last_ring = 0;

	for (;;) {
		service_events();
		if (*flag) {
			return true;
		}
		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		if (ns > (uint64_t)ms_max * NSEC_PER_MSEC || (r32(MHISTATUS) & 4)) {
			return false;
		}
		if (ns - last_ring > 100ull * NSEC_PER_MSEC) {
			ring_event_doorbells();
			last_ring = ns;
		}
		delay(100);
	}
}

static uint32_t wlfw_node, wlfw_port;

/* One request to WLFW and its response; true when the response's result (TLV 2) is success. */
static bool
qmi_ask(const char *what, uint16_t id, const struct tlvs *t, bool quiet, bool expect_failure)
{
	uint64_t start = mach_absolute_time(), ns = 0;
	const uint8_t *result;
	uint32_t length = 0, code = ~0u, error = ~0u;

	if (++fw.qmi_txn == 0) {
		fw.qmi_txn = 1;
	}
	fw.qmi_out[0] = QMI_REQUEST;
	fw.qmi_out[1] = (uint8_t)fw.qmi_txn;
	fw.qmi_out[2] = (uint8_t)(fw.qmi_txn >> 8);
	fw.qmi_out[3] = (uint8_t)id;
	fw.qmi_out[4] = (uint8_t)(id >> 8);
	fw.qmi_out[5] = (uint8_t)t->n;
	fw.qmi_out[6] = (uint8_t)(t->n >> 8);
	memcpy(fw.qmi_out + QMI_HEADER, t->b, t->n);
	fw.qmi_wait_txn = fw.qmi_txn;
	fw.qmi_wait_id = id;
	fw.qmi_answered = false;
	if (!qrtr_packet(QRTR_DATA, QMI_PORT_US, wlfw_node, wlfw_port, fw.qmi_out, QMI_HEADER + t->n)) {
		return false;
	}
	if (!wait_flag(&fw.qmi_answered, QMI_TIMEOUT_MS)) {
		say("QMI: %s (0x%x, %u bytes): NO ANSWER (MHISTATUS 0x%x)\n", what, id, t->n, r32(MHISTATUS));
		return false;
	}
	absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
	result = reply_tlv(0x02, &length);
	if (result != NULL && length >= 4) {
		code = result[0] | (uint32_t)result[1] << 8;
		error = result[2] | (uint32_t)result[3] << 8;
	}
	if (!quiet || (code != 0 && !expect_failure)) {
		say("QMI: %s (0x%x, %u bytes): %s (result %u, error %u) after %llu us\n", what, id, t->n,
		    code == 0 ? "SUCCESS" : "REFUSED", code, error, ns / 1000);
	}
	return code == 0;
}

/* Memory the chip alone uses: contiguous, zeroed, cleaned, mapped at a multiple of `align`. */
static bool
dma_block(uint32_t size, uint64_t align, const void *content, uint32_t content_size, uint64_t *iova, const char *what)
{
	vm_offset_t va = 0;
	uint64_t pa = 0;
	uint32_t alloc = (uint32_t)round_page(size);

	if (!contiguous(&va, &pa, alloc, 0x10000u, what)) {
		return false;
	}
	if (content != NULL) {
		memcpy((void *)va, content, content_size);
	}
	cache_clean(va, alloc);
	if (!kebab_wifi_smmu_map_aligned(pa, alloc, align, iova)) {
		say("%s: no radio address for it\n", what);
		return false;
	}
	return true;
}

static bool
chosen_file(const char *name, const uint8_t **data, uint32_t *size)
{
	DTEntry chosen;
	const void *raw = NULL;
	unsigned bytes = 0;

	if (SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
	    SecureDTGetProperty(chosen, name, &raw, &bytes) != kSuccess || raw == NULL || bytes == 0) {
		say("no /chosen/%s in this ADT\n", name);
		return false;
	}
	*data = raw;
	*size = bytes;
	return true;
}

/* The firmware's memory request (TLV 1: count, then size, type, configurations) answered. */
static bool
answer_memory(bool *answered)
{
	const uint8_t *v = NULL;
	uint32_t l = 0, n, at = 1;
	static struct tlvs answer;
	uint64_t total = 0;
	bool all = true;

	*answered = false;
	for (uint32_t at2 = 0; at2 + 3 <= fw.mem_ind_len;) {
		uint32_t len2 = fw.mem_ind[at2 + 1] | (uint32_t)fw.mem_ind[at2 + 2] << 8;

		if (at2 + 3 + len2 > fw.mem_ind_len) {
			break;
		}
		if (fw.mem_ind[at2] == 0x01) {
			v = fw.mem_ind + at2 + 3;
			l = len2;
			break;
		}
		at2 += 3 + len2;
	}
	if (v == NULL || l < 1 || (n = v[0]) > WLFW_MAX_SEGMENTS) {
		say("QMI: the memory request cannot be read (%u bytes)\n", fw.mem_ind_len);
		return false;
	}
	answer.n = 0;
	answer.b[0] = 0x01;
	answer.b[3] = (uint8_t)n;
	answer.n = 4;
	for (uint32_t i = 0; i < n; i++) {
		uint32_t size, type, configs;
		uint64_t align = 4096, iova = 0;
		uint8_t restore = 0;

		if (at + 9 > l) {
			say("QMI: memory request segment %u runs past its TLV\n", i);
			return false;
		}
		size = le32(v + at);
		type = le32(v + at + 4);
		configs = v[at + 8];
		at += 9 + 13 * configs;
		while (align < size) {
			align <<= 1;
		}
		total += size;
		if (all && (size == 0 || !dma_block(size, align, NULL, 0, &iova, "a firmware memory segment"))) {
			all = false;
		}
		say("QMI: memory segment %u: %u bytes (0x%x), type %u, %u configuration(s)%s at IOVA 0x%llx\n", i, size, size, type,
		    configs, all ? "" : " NOT ALLOCATED", iova);
		memcpy(answer.b + answer.n, &iova, 8);
		memcpy(answer.b + answer.n + 8, &size, 4);
		memcpy(answer.b + answer.n + 12, &type, 4);
		answer.b[answer.n + 16] = restore;
		answer.n += 17;
	}
	if (!all) {
		/* ath11k's "delayed" answer: none, and the firmware asks again in smaller pieces */
		say("QMI: not all of the %llu bytes could be had in one piece each: an empty answer\n", total);
		answer.b[3] = 0;
		answer.n = 4;
	}
	answer.b[1] = (uint8_t)(answer.n - 3);
	answer.b[2] = (uint8_t)((answer.n - 3) >> 8);
	*answered = all && n != 0;
	return qmi_ask("memory answer", WLFW_RESPOND_MEM, &answer, false, !*answered) || !*answered;
}

static void
show_capabilities(uint32_t *board_id)
{
	const uint8_t *v;
	uint32_t l = 0;
	char text[129];

	*board_id = 0xff;               /* no board TLV: ath11k takes 0xff */
	if ((v = reply_tlv(0x10, &l)) != NULL && l >= 8) {
		say("  chip id 0x%x, family 0x%x\n", le32(v), le32(v + 4));
	}
	if ((v = reply_tlv(0x11, &l)) != NULL && l >= 4) {
		*board_id = le32(v);
		say("  board id 0x%x\n", *board_id);
	} else {
		say("  no board id (0xff used)\n");
	}
	if ((v = reply_tlv(0x12, &l)) != NULL && l >= 4) {
		say("  SoC id 0x%x\n", le32(v));
	}
	if ((v = reply_tlv(0x13, &l)) != NULL && l >= 5) {
		uint32_t n = v[4] < l - 5 ? v[4] : l - 5;

		n = n < sizeof(text) - 1 ? n : sizeof(text) - 1;
		memcpy(text, v + 5, n);
		text[n] = 0;
		say("  firmware version 0x%x, built %s\n", le32(v), text);
	}
	if ((v = reply_tlv(0x14, &l)) != NULL) {
		uint32_t n = l < sizeof(text) - 1 ? l : sizeof(text) - 1;

		memcpy(text, v, n);
		text[n] = 0;
		say("  firmware build id %s\n", text);
	}
	if ((v = reply_tlv(0x15, &l)) != NULL && l >= 1) {
		say("  MACs: %u\n", v[0]);
	}
	if ((v = reply_tlv(0x18, &l)) != NULL && l >= 4) {
		say("  OTP version 0x%x\n", le32(v));
	}
}

void kebab_wifi_qmi_run(void);
void
kebab_wifi_qmi_run(void)
{
	static struct tlvs req;
	const uint8_t *bdf = NULL, *m3 = NULL;
	uint32_t bdf_size = 0, m3_size = 0, board_id = 0xff, pieces = 0;
	uint64_t m3_iova = 0, start = mach_absolute_time(), ns = 0;
	bool answered = false;

	say("=== WIFIQMI: WLFW as ath11k's qmi.c: indications, host caps, memory, caps, board data, M3, FW_INIT_DONE ===\n");
	kebab_usb_log_flush();
	if (!fw.qrtr_done || fw.packets_in == 0) {
		say("QRTR is not up: run WIFIUP, WIFIFW, WIFIQRTR first\n");
		goto out;
	}
	if (fw.qmi_done) {
		say("already run this boot; reboot for another attempt\n");
		goto out;
	}
	for (uint32_t i = 0; i < fw.servers; i++) {
		if (fw.server[i].service == WLFW_SERVICE) {
			wlfw_node = fw.server[i].node;
			wlfw_port = fw.server[i].port;
		}
	}
	if (wlfw_node == 0 || !chosen_file("hios-wifi-bdf", &bdf, &bdf_size) || !chosen_file("hios-wifi-m3", &m3, &m3_size)) {
		say("no WLFW service, or a file missing\n");
		goto out;
	}
	fw.qmi_done = true;
	say("WLFW at %u:0x%x; board data %u bytes (%s), M3 %u bytes\n", wlfw_node, wlfw_port, bdf_size,
	    bdf_size >= 4 && memcmp(bdf, "\x7f" "ELF", 4) == 0 ? "ELF" : "not ELF", m3_size);

	req.n = 0;      /* ath11k_qmi_fw_ind_register_send */
	tlv8(&req, 0x10, 1);                    /* fw_ready_enable */
	tlv32(&req, 0x15, WLFW_CLIENT_ID);      /* client_id */
	tlv8(&req, 0x16, 1);                    /* request_mem_enable */
	tlv8(&req, 0x17, 1);                    /* fw_mem_ready_enable */
	tlv8(&req, 0x18, 1);                    /* fw_init_done_enable */
	tlv8(&req, 0x1b, 1);                    /* cal_done_enable */
	if (!qmi_ask("indication register", WLFW_IND_REGISTER, &req, false, false)) {
		goto faults;
	}
	req.n = 0;      /* ath11k_qmi_host_cap_send, QCA6390's hw_params */
	tlv32(&req, 0x10, 1);                   /* num_clients */
	tlv8(&req, 0x13, 0x04 | 0x02 | 0x08 | 0x10);    /* nm_modem: CSTATE, internal sleep clock, global reset, PME D3cold */
	tlv8(&req, 0x14, 1);                    /* bdf_support */
	tlv8(&req, 0x16, 1);                    /* m3_support */
	tlv8(&req, 0x17, 1);                    /* m3_cache_support */
	tlv8(&req, 0x1a, 0);                    /* cal_done */
	tlv8(&req, 0x1c, 0);                    /* mem_cfg_mode: fw_mem_mode 0 */
	if (!qmi_ask("host capabilities", WLFW_HOST_CAP, &req, false, false)) {
		goto faults;
	}
	kebab_usb_log_flush();
	for (unsigned attempt = 0; attempt < 3 && !answered; attempt++) {
		if (!wait_flag(&fw.ind_mem, QMI_TIMEOUT_MS)) {
			say("QMI: no memory request from the firmware in %u ms\n", QMI_TIMEOUT_MS);
			goto faults;
		}
		fw.ind_mem = false;
		if (!answer_memory(&answered)) {
			goto faults;
		}
	}
	if (!answered) {
		goto faults;
	}
	if (!wait_flag(&fw.ind_mem_ready, QMI_TIMEOUT_MS)) {
		say("QMI: no FW_MEM_READY in %u ms\n", QMI_TIMEOUT_MS);
		goto faults;
	}
	kebab_usb_log_flush();
	req.n = 0;      /* ath11k_qmi_request_target_cap: an empty request */
	if (!qmi_ask("target capabilities", WLFW_CAP, &req, false, false)) {
		goto faults;
	}
	show_capabilities(&board_id);
	kebab_usb_log_flush();
	for (uint32_t left = bdf_size, seg = 0; left > 0; seg++) {     /* ath11k_qmi_load_file_target_mem */
		uint32_t piece = left > WLFW_PIECE ? WLFW_PIECE : left;
		uint16_t piece16 = (uint16_t)piece;
		static uint8_t data[2 + WLFW_PIECE];    /* (not on the console thread's stack) */

		req.n = 0;
		tlv8(&req, 0x01, 1);                    /* valid */
		tlv32(&req, 0x10, board_id);            /* file_id */
		tlv32(&req, 0x11, left);                /* total_size: what is left */
		tlv32(&req, 0x12, seg);                 /* seg_id */
		memcpy(data, &piece16, 2);
		memcpy(data + 2, bdf + (bdf_size - left), piece);
		tlv(&req, 0x13, data, 2 + piece);       /* data_len (16 bits), data */
		tlv8(&req, 0x14, left == piece);        /* end */
		tlv8(&req, 0x15, bdf_size >= 4 && memcmp(bdf, "\x7f" "ELF", 4) == 0 ? BDF_TYPE_ELF : BDF_TYPE_BIN);
		if (!qmi_ask("board data piece", WLFW_BDF_DOWNLOAD, &req, true, false)) {
			say("QMI: board data refused at piece %u (%u bytes left)\n", seg, left);
			goto faults;
		}
		left -= piece;
		pieces++;
	}
	say("QMI: board data taken: %u bytes in %u pieces\n", bdf_size, pieces);
	if (!dma_block(m3_size, 0x10000u, m3, m3_size, &m3_iova, "M3")) {
		goto faults;
	}
	req.n = 0;      /* ath11k_qmi_wlanfw_m3_info_send */
	tlv64(&req, 0x01, m3_iova);
	tlv32(&req, 0x02, m3_size);
	if (!qmi_ask("M3 at its address", WLFW_M3_INFO, &req, false, false)) {
		goto faults;
	}
	kebab_usb_log_flush();
	if (wait_flag(&fw.ind_init_done, QMI_TIMEOUT_MS)) {
		absolutetime_to_nanoseconds(mach_absolute_time() - start, &ns);
		say("=== FW_INIT_DONE: THE FIRMWARE IS READY FOR THE DRIVER (%llu ms after the first request) ===\n",
		    ns / NSEC_PER_MSEC);
	} else {
		say("QMI: no FW_INIT_DONE in %u ms (FW_READY %s, cold-boot calibration done %s)\n", QMI_TIMEOUT_MS,
		    fw.ind_fw_ready ? "came" : "did not come", fw.ind_cal_done ? "came" : "did not come");
	}
	(void)wait_flag(&fw.ind_fw_ready, 2000);        /* anything else it says, logged */
	say("QMI: FW_READY %s; MHISTATUS 0x%x EXECENV %u\n", fw.ind_fw_ready ? "came" : "did not come", r32(MHISTATUS),
	    r32(fw.bhioff + BHI_EXECENV));
faults:
	kebab_wifi_smmu_faults();
out:
	say("=== WIFIQMI end ===\n");
	kebab_usb_log_flush();
}
#endif /* KEBAB */
