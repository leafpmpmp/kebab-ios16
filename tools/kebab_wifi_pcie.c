/*
 * bsd/dev/kebab_wifi_pcie.c -- kebab 0011: the OnePlus 8T's Wi-Fi radio (QCA6390) powered and its
 * PCIe link (PCIe 0 of the SM8250) brought up, as far as reading the device's IDs. Milestone 1 of
 * the Wi-Fi port; MHI, firmware and the driver come later.
 *
 * Adapted from the OnePlus 8 HackiOS port, Evsio0n/instantnoodle-xnu 7ae24f5,
 * xnu/files/bsd/dev/instantnoodle_wifi.c (APSL-2.0), whose order and numbers are Android's on that
 * phone (pci-msm.c msm_pcie_enable()/msm_pcie_link_train(), cnss2 power.c, gcc-kona.c). The 8T
 * shares that base device tree: no DTBO entry overrides qcom,cnss-qca6390, qcom,pcie@1c00000 or
 * their pins (work/wifi-research/kebab-live.dts). Differences from the donor:
 *   - supplies go through this kernel's RPMh path (kebab_rpmh_wifi_command(): TCS1, the global
 *     one-shot lock, names/voltages fixed in kebab_rpmh_vrm.c, addresses from the command DB);
 *     nothing is ever turned off, the rails are shared (UFS PHY, the chip's Bluetooth half);
 *   - the 8T's chip supplies per its device tree: aon + dig pm8150 S6 950 mV, rfa1 S5 1.9 V, rfa2
 *     pm8150a S8 1.35 V, antenna switch pm8150a L5 1.8 V; io pm8150 S4 is always on (UFS) and not
 *     voted. The donor's pm8009 S2 (smpf2) vote is a separate, optional console step (WIFIF2);
 *   - TLMM NORTH-tile pin helpers here (GPIO20 WLAN_EN, 79 PERST#, 80 CLKREQ#, 81 WAKE#);
 *   - console commands only (WIFIPCI?, WIFIF2, WIFIUP, WIFIDOWN), nothing runs at boot.
 *
 * Rule from the donor: no register of PCIe 0 (PARF, PHY, DBI, iATU, config) is read before its
 * GDSC and clocks are on -- on this SoC that is a NoC error and Qualcomm's crash dump mode.
 */
#if defined(KEBAB)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <kern/clock.h>
#include <mach/boolean.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern void kebab_usb_log_flush(void);
extern int kebab_rpmh_wifi_command(const char *name, int what);
extern int kebab_rpmh_wifi_report(void);

#define KEBAB_RPMH_WIFI_VOLTAGE 0
#define KEBAB_RPMH_WIFI_ENABLE  1
#define KEBAB_RPMH_WIFI_BCM     2

#define say(...) printf("KEBAB WIFI: " __VA_ARGS__)

/* TLMM NORTH tile: pin n's control at +n * 0x1000, its in/out at +4 */
#define TLMM_NORTH_PHYS         0x0f900000ul
#define PIN_WLAN_EN             20u
#define PIN_PERST               79u
#define PIN_CLKREQ              80u
#define PIN_WAKE                81u
#define FUNCTION_PCI_E0         1u
#define PULL_NONE               0u
#define PULL_DOWN               1u
#define PULL_UP                 3u
#define TLMM_OE                 (1u << 9)
#define TLMM_OUT                (1u << 1)

/* GCC (0x100000), one page at a time */
#define GCC_PHYS                0x00100000ul
#define GCC_VOTE                0x52008         /* branch votes: bit 0 slv_axi, 1 mstr_axi, 2 cfg_ahb, 3 aux, 4 pipe, 5 slv_q2a */
#define GCC_PCIE_0_BCR          0x6b000
#define GCC_PCIE_0_GDSCR        0x6b004
#define GCC_PCIE_0_SLV_Q2A_CBCR 0x6b010
#define GCC_PCIE_0_SLV_AXI_CBCR 0x6b014
#define GCC_PCIE_0_MSTR_AXI_CBCR 0x6b01c
#define GCC_PCIE_0_CFG_AHB_CBCR 0x6b024
#define GCC_PCIE_0_AUX_CBCR     0x6b028
#define GCC_PCIE_0_PIPE_CBCR    0x6b02c
#define GCC_PCIE_0_AUX_RCG      0x6b038         /* command, then configuration at +4 */
#define GCC_PCIE_0_PHY_BCR      0x6c01c
#define GCC_PCIE_REFGEN_RCG     0x6f014
#define GCC_PCIE0_REFGEN_CBCR   0x6f02c
#define GCC_PCIE_WIFI_CLKREF    0x8c004
#define GCC_DDRSS_PCIE_SF_TBU   0x8d058
#define GCC_AGGRE_NOC_PCIE_TBU  0x9000c
#define CBCR_OFF                (1u << 31)
#define GDSC_COLLAPSE           (1u << 0)
#define GDSC_ON                 (1u << 31)
#define RCG_UPDATE              (1u << 0)
#define VOTES_ALL               0x3fu

/* PCIe 0 */
#define PARF_PHYS               0x01c00000ul    /* 0x3000 */
#define PHY_PHYS                0x01c06000ul
#define DBI_PHYS                0x60000000ul    /* the root complex's own configuration space; ELBI at +0xf20 */
#define IATU_PHYS               0x60001000ul
#define CONF_PHYS               0x60100000ul    /* the device's configuration space, through iATU region 0 */
#define BAR_PHYS                0x60300000ul    /* the memory window: 0x60300000..0x63ffffff */
#define BAR_WINDOW              0x03d00000ul
#define PARF_SYS_CTRL           0x000
#define PARF_PM_CTRL            0x020
#define PARF_PHY_CTRL           0x040
#define PARF_MHI_CLOCK_RESET_CTRL 0x174
#define PARF_AXI_MSTR_WR_ADDR_HALT 0x1a8
#define PARF_LTSSM              0x1b0
#define PARF_INT_ALL_MASK       0x22c
#define PARF_DBI_BASE_ADDR      0x350
#define PARF_SLV_ADDR_SPACE_SIZE 0x358
#define PARF_DEVICE_TYPE        0x1000
#define PARF_BDF_TO_SID         0x2000
#define ELBI_SYS_STTS           0xf28
#define XMLH_LINK_UP            0x400
#define DBI_LINK_STATUS         0x080
#define DBI_DEVICE_CONTROL      0x078
#define DBI_LINK_CONTROL2       0x0a0
#define DBI_SPCIE_CAP           0x154
#define DBI_ACK_F_ASPM_CTRL     0x70c
#define DBI_GEN2_CTRL           0x80c
#define DBI_GEN3_RELATED        0x890
#define DBI_MISC_CONTROL        0x8bc
#define DBI_AUX_CLK_FREQ        0xb40
#define IATU_CTRL1              0x00
#define IATU_CTRL2              0x04
#define IATU_LBAR               0x08
#define IATU_UBAR               0x0c
#define IATU_LAR                0x10
#define IATU_LTAR               0x14
#define IATU_UTAR               0x18
#define PHY_STATUS              0x814           /* bit 6 set: not ready */
#define PHY_POWER_DOWN          0x840
#define EP_BDF                  0x0100          /* bus 1, device 0, function 0 */

/* The PHY's sequence: qcom,phy-sequence of the 8T's qcom,pcie@1c00000 (offset, value; no delays), 99 writes. */
static const uint16_t phy_sequence[][2] = {
	{ 0x840, 0x03 }, { 0x094, 0x08 }, { 0x154, 0x34 }, { 0x16c, 0x08 }, { 0x058, 0x0f }, { 0x0a4, 0x42 }, { 0x110, 0x24 },
	{ 0x11c, 0x03 }, { 0x118, 0xb4 }, { 0x10c, 0x02 }, { 0x1bc, 0x11 }, { 0x0bc, 0x82 }, { 0x0d4, 0x03 }, { 0x0d0, 0x55 },
	{ 0x0cc, 0x55 }, { 0x0b0, 0x1a }, { 0x0ac, 0x0a }, { 0x0c4, 0x68 }, { 0x0e0, 0x02 }, { 0x0dc, 0xaa }, { 0x0d8, 0xab },
	{ 0x0b8, 0x34 }, { 0x0b4, 0x14 }, { 0x158, 0x01 }, { 0x074, 0x06 }, { 0x07c, 0x16 }, { 0x084, 0x36 }, { 0x078, 0x06 },
	{ 0x080, 0x16 }, { 0x088, 0x36 }, { 0x1b0, 0x1e }, { 0x1ac, 0xca }, { 0x1b8, 0x18 }, { 0x1b4, 0xa2 }, { 0x050, 0x07 },
	{ 0x010, 0x01 }, { 0x01c, 0x31 }, { 0x020, 0x01 }, { 0x024, 0xde }, { 0x028, 0x07 }, { 0x030, 0x4c }, { 0x034, 0x06 },
	{ 0x29c, 0x12 }, { 0x284, 0x35 }, { 0x23c, 0x11 }, { 0x51c, 0x03 }, { 0x518, 0x1c }, { 0x524, 0x1e }, { 0x4e8, 0x00 },
	{ 0x4ec, 0x0e }, { 0x4f0, 0x4a }, { 0x4f4, 0x0f }, { 0x5b4, 0x04 }, { 0x434, 0x7f }, { 0x444, 0x70 }, { 0x510, 0x17 },
	{ 0x4d4, 0x04 }, { 0x4d8, 0x07 }, { 0x598, 0xd4 }, { 0x59c, 0x54 }, { 0x5a0, 0xdb }, { 0x5a4, 0x3b }, { 0x5a8, 0x31 },
	{ 0x584, 0x24 }, { 0x588, 0xe4 }, { 0x58c, 0xec }, { 0x590, 0x3b }, { 0x594, 0x36 }, { 0x570, 0x3f }, { 0x574, 0x3f },
	{ 0x578, 0xff }, { 0x57c, 0x7f }, { 0x580, 0x14 }, { 0x4fc, 0x00 }, { 0x4f8, 0xc0 }, { 0x460, 0x30 }, { 0x464, 0x00 },
	{ 0x5bc, 0x0c }, { 0x4dc, 0x1b }, { 0x408, 0x0c }, { 0x414, 0x03 }, { 0x5b8, 0x30 }, { 0x9a4, 0x01 }, { 0xc90, 0x00 },
	{ 0xc40, 0x01 }, { 0xc48, 0x01 }, { 0xc50, 0x00 }, { 0xcb4, 0x33 }, { 0xcbc, 0x00 }, { 0xce0, 0x58 }, { 0xca4, 0x0f },
	{ 0x048, 0x90 }, { 0xc1c, 0xc1 }, { 0x988, 0x77 }, { 0x998, 0x0b }, { 0x8dc, 0x0d }, { 0x9ec, 0x12 }, { 0x800, 0x00 },
	{ 0x844, 0x03 },
};

static struct {
	vm_offset_t gcc52, gcc6b, gcc6c, gcc6f, gcc8c, gcc8d, gcc90;
	vm_offset_t parf, phy, dbi, iatu, conf;
	vm_offset_t pin20, pin79;               /* TLMM NORTH pages: GPIO20, and GPIO79..81 */
	bool mapped;
	bool supplies;                          /* every supply command acknowledged at least once this boot */
	bool powered;                           /* WLAN_EN high */
	bool domain_attempted;
	bool clocked;                           /* all register clocks checked, resets done: PARF/PHY safe */
	bool poisoned;                          /* a failed unwind: only a fresh boot may retry */
	bool busy;
	uint32_t clocks_before[5], gdsc_before;
	bool up;                                /* the link: the device's configuration space may be touched */
	uint64_t bar_size;
	unsigned ups, failures;
} pcie;

static inline uint32_t
rd(vm_offset_t address)
{
	return *(volatile uint32_t *)address;
}

static inline void
wr(vm_offset_t address, uint32_t value)
{
	*(volatile uint32_t *)address = value;
	__asm__ volatile ("dsb sy" ::: "memory");
}

static void
set_bits(vm_offset_t address, uint32_t clear, uint32_t set)
{
	wr(address, (rd(address) & ~clear) | set);
	(void)rd(address);              /* (pci-msm.c reads every write back) */
}

static void
sleep_us(uint32_t us)
{
	delay(us);
}

static vm_offset_t
gcc(uint32_t offset)
{
	uint32_t page = offset & ~0xfffu;
	vm_offset_t base = page == 0x52000 ? pcie.gcc52 : page == 0x6b000 ? pcie.gcc6b : page == 0x6c000 ? pcie.gcc6c :
	    page == 0x6f000 ? pcie.gcc6f : page == 0x8c000 ? pcie.gcc8c : page == 0x8d000 ? pcie.gcc8d : pcie.gcc90;

	return base + (offset & 0xfff);
}

/* ---- TLMM NORTH pins ------------------------------------------------------------------------------- */

static vm_offset_t
pin_ctl(uint32_t pin)
{
	return pin == PIN_WLAN_EN ? pcie.pin20 : pcie.pin79 + (pin - PIN_PERST) * 0x1000u;
}

static uint32_t
pin_cfg(uint32_t pin)
{
	return rd(pin_ctl(pin));
}

static uint32_t
drive_bits(uint32_t ma)
{
	return ((ma / 2u - 1u) & 7u) << 6;
}

/* Output: the level first, then the control with the output enabled (no glitch to the other level). */
static void
pin_output(uint32_t pin, bool high, uint32_t pull, uint32_t ma)
{
	wr(pin_ctl(pin) + 4, high ? TLMM_OUT : 0);
	wr(pin_ctl(pin), pull | drive_bits(ma) | TLMM_OE);
	(void)rd(pin_ctl(pin));
}

static void
pin_function(uint32_t pin, uint32_t function, uint32_t pull, uint32_t ma)
{
	wr(pin_ctl(pin), pull | (function & 0xfu) << 2 | drive_bits(ma));
	(void)rd(pin_ctl(pin));
}

static void
pin_input(uint32_t pin, uint32_t pull)
{
	wr(pin_ctl(pin), pull | drive_bits(2));
	(void)rd(pin_ctl(pin));
}

/* ---- mappings -------------------------------------------------------------------------------------- */

static bool
map_all(void)
{
	if (pcie.mapped) {
		return true;
	}
	pcie.gcc52 = ml_io_map(GCC_PHYS + 0x52000, 0x1000);
	pcie.gcc6b = ml_io_map(GCC_PHYS + 0x6b000, 0x1000);
	pcie.gcc6c = ml_io_map(GCC_PHYS + 0x6c000, 0x1000);
	pcie.gcc6f = ml_io_map(GCC_PHYS + 0x6f000, 0x1000);
	pcie.gcc8c = ml_io_map(GCC_PHYS + 0x8c000, 0x1000);
	pcie.gcc8d = ml_io_map(GCC_PHYS + 0x8d000, 0x1000);
	pcie.gcc90 = ml_io_map(GCC_PHYS + 0x90000, 0x1000);
	pcie.pin20 = ml_io_map(TLMM_NORTH_PHYS + PIN_WLAN_EN * 0x1000u, 0x1000);
	pcie.pin79 = ml_io_map(TLMM_NORTH_PHYS + PIN_PERST * 0x1000u, 0x3000);
	/* mapped only, never read before the domain is on */
	pcie.parf = ml_io_map(PARF_PHYS, 0x3000);
	pcie.phy = ml_io_map(PHY_PHYS, 0x1000);
	pcie.dbi = ml_io_map(DBI_PHYS, 0x1000);
	pcie.iatu = ml_io_map(IATU_PHYS, 0x1000);
	pcie.conf = ml_io_map(CONF_PHYS, 0x1000);
	pcie.mapped = pcie.gcc52 && pcie.gcc6b && pcie.gcc6c && pcie.gcc6f && pcie.gcc8c && pcie.gcc8d && pcie.gcc90 &&
	    pcie.pin20 && pcie.pin79 && pcie.parf && pcie.phy && pcie.dbi && pcie.iatu && pcie.conf;
	if (!pcie.mapped) {
		say("the registers could not be mapped\n");
	}
	return pcie.mapped;
}

/* ---- clocks ---------------------------------------------------------------------------------------- */

static bool
branch_on(const char *name, vm_offset_t enable, uint32_t bit, uint32_t cbcr)
{
	set_bits(enable, 0, bit);
	for (unsigned us = 0; cbcr != 0 && (rd(gcc(cbcr)) & CBCR_OFF); us += 10) {
		if (us > 2000) {
			say("pcie: clock %s does not start (cbcr 0x%x)\n", name, rd(gcc(cbcr)));
			return false;
		}
		sleep_us(10);
	}
	return true;
}

/* An RCG to `source` divided by `half_divider` (2 x divider - 1). */
static bool
rcg_set(uint32_t rcg, uint32_t source, uint32_t half_divider)
{
	uint32_t cfg = rd(gcc(rcg + 4));

	if ((cfg & 0x71f) == (source << 8 | half_divider)) {
		return true;
	}
	wr(gcc(rcg + 4), (cfg & ~0x371fu) | source << 8 | half_divider);
	set_bits(gcc(rcg), 0, RCG_UPDATE);
	for (unsigned us = 0; rd(gcc(rcg)) & RCG_UPDATE; us += 10) {
		if (us > 2000) {
			say("pcie: the clock source at 0x%x does not take its configuration\n", rcg);
			return false;
		}
		sleep_us(10);
	}
	return true;
}

static void
reset_pulse(uint32_t bcr)
{
	wr(gcc(bcr), 1);
	sleep_us(1000);
	wr(gcc(bcr), 0);
	sleep_us(1000);
}

static const uint32_t clock_restore_offsets[] = { GCC_VOTE, GCC_PCIE0_REFGEN_CBCR, GCC_PCIE_WIFI_CLKREF,
	GCC_DDRSS_PCIE_SF_TBU, GCC_AGGRE_NOC_PCIE_TBU };

/* GCC-only unwind, valid even if the domain never came on; enables that were set before stay set. */
static bool
clocks_off(void)
{
	bool ok = true;

	for (unsigned i = 0; i < sizeof(clock_restore_offsets) / sizeof(clock_restore_offsets[0]); i++) {
		uint32_t mask = i == 0 ? VOTES_ALL : 1;

		set_bits(gcc(clock_restore_offsets[i]), mask, pcie.clocks_before[i] & mask);
		if ((rd(gcc(clock_restore_offsets[i])) & mask) != (pcie.clocks_before[i] & mask)) {
			ok = false;
		}
	}
	sleep_us(100);
	set_bits(gcc(GCC_PCIE_0_GDSCR), GDSC_COLLAPSE, pcie.gdsc_before & GDSC_COLLAPSE);
	for (unsigned us = 0; (rd(gcc(GCC_PCIE_0_GDSCR)) & GDSC_ON) != (pcie.gdsc_before & GDSC_ON); us += 10) {
		if (us >= 5000) {
			ok = false;
			break;
		}
		sleep_us(10);
	}
	pcie.clocked = pcie.domain_attempted = false;
	if (!ok) {
		pcie.poisoned = true;
	}
	say("pcie: GCC unwind %s, GDSCR 0x%x\n", ok ? "verified" : "FAILED", rd(gcc(GCC_PCIE_0_GDSCR)));
	return ok;
}

static bool
clocks_on(void)
{
	uint32_t gdsc = rd(gcc(GCC_PCIE_0_GDSCR));

	say("pcie: domain 0x%x, votes 0x%x, aux 0x%x, cfg 0x%x: power and clocks on\n", gdsc, rd(gcc(GCC_VOTE)),
	    rd(gcc(GCC_PCIE_0_AUX_CBCR)), rd(gcc(GCC_PCIE_0_CFG_AHB_CBCR)));
	pcie.gdsc_before = gdsc;
	for (unsigned i = 0; i < sizeof(clock_restore_offsets) / sizeof(clock_restore_offsets[0]); i++) {
		pcie.clocks_before[i] = rd(gcc(clock_restore_offsets[i]));
	}
	pcie.domain_attempted = true;
	set_bits(gcc(GCC_PCIE_0_GDSCR), GDSC_COLLAPSE, 0);
	for (unsigned us = 0; !(rd(gcc(GCC_PCIE_0_GDSCR)) & GDSC_ON); us += 10) {
		if (us > 5000) {
			say("pcie: the power domain does not come on (0x%x)\n", rd(gcc(GCC_PCIE_0_GDSCR)));
			return false;
		}
		sleep_us(10);
	}
	/* aux 19.2 MHz from the crystal; the PHY's reference 100 MHz from GPLL0 (600 / 6) */
	if (!rcg_set(GCC_PCIE_0_AUX_RCG, 0, 1) || !rcg_set(GCC_PCIE_REFGEN_RCG, 1, 11)) {
		return false;
	}
	if (!branch_on("aggre noc pcie tbu", gcc(GCC_AGGRE_NOC_PCIE_TBU), 1, GCC_AGGRE_NOC_PCIE_TBU) ||
	    !branch_on("ddrss pcie sf tbu", gcc(GCC_DDRSS_PCIE_SF_TBU), 1, GCC_DDRSS_PCIE_SF_TBU) ||
	    !branch_on("pcie wifi clkref", gcc(GCC_PCIE_WIFI_CLKREF), 1, GCC_PCIE_WIFI_CLKREF) ||
	    !branch_on("pcie0 phy refgen", gcc(GCC_PCIE0_REFGEN_CBCR), 1, GCC_PCIE0_REFGEN_CBCR) ||
	    !branch_on("pcie_0_aux", gcc(GCC_VOTE), 1u << 3, GCC_PCIE_0_AUX_CBCR) ||
	    !branch_on("pcie_0_cfg_ahb", gcc(GCC_VOTE), 1u << 2, GCC_PCIE_0_CFG_AHB_CBCR) ||
	    !branch_on("pcie_0_mstr_axi", gcc(GCC_VOTE), 1u << 1, GCC_PCIE_0_MSTR_AXI_CBCR) ||
	    !branch_on("pcie_0_slv_axi", gcc(GCC_VOTE), 1u << 0, GCC_PCIE_0_SLV_AXI_CBCR) ||
	    !branch_on("pcie_0_slv_q2a_axi", gcc(GCC_VOTE), 1u << 5, GCC_PCIE_0_SLV_Q2A_CBCR)) {
		return false;
	}
	reset_pulse(GCC_PCIE_0_BCR);
	reset_pulse(GCC_PCIE_0_PHY_BCR);
	pcie.clocked = true;            /* only now may PCIe-domain registers be accessed */
	return true;
}

/* ---- supplies -------------------------------------------------------------------------------------- */

/*
 * Each supply: its voltage, then its enable, through the one-shot TCS1 path. A command already
 * acknowledged this boot is not resent (the lock would refuse it), so WIFIUP may be repeated.
 */
static struct {
	const char *name;
	bool voltage_done, enable_done;
} supply_state[] = {
	{ "smpa6", false, false },      /* QCA6390 aon + dig, 950 mV */
	{ "smpa5", false, false },      /* rfa1, 1.9 V */
	{ "smpc8", false, false },      /* rfa2, 1.35 V */
	{ "ldoc5", false, false },      /* antenna switch, 1.8 V */
	{ "ldoa9", false, false },      /* PCIe0 PHY 1.2 V (also the UFS PHY's) */
	{ "ldoa5", false, false },      /* PCIe0 PHY 0.88 V (also the UFS PHY's) */
};
static bool sn12_done, smpf2_voltage_done, smpf2_enable_done;

static bool
supply_on(unsigned i)
{
	if (!supply_state[i].voltage_done) {
		if (kebab_rpmh_wifi_command(supply_state[i].name, KEBAB_RPMH_WIFI_VOLTAGE) != 0) {
			return false;
		}
		supply_state[i].voltage_done = true;
	}
	if (!supply_state[i].enable_done) {
		if (kebab_rpmh_wifi_command(supply_state[i].name, KEBAB_RPMH_WIFI_ENABLE) != 0) {
			return false;
		}
		supply_state[i].enable_done = true;
	}
	return true;
}

static bool
supplies_on(void)
{
	for (unsigned i = 0; i < sizeof(supply_state) / sizeof(supply_state[0]); i++) {
		if (!supply_on(i)) {
			say("supplies: %s was not acknowledged; stopping before WLAN_EN\n", supply_state[i].name);
			return false;
		}
	}
	if (!sn12_done) {
		if (kebab_rpmh_wifi_command("SN12", KEBAB_RPMH_WIFI_BCM) != 0) {
			say("supplies: the PCIe NoC vote (SN12) was not acknowledged; stopping\n");
			return false;
		}
		sn12_done = true;
	}
	pcie.supplies = true;
	return true;
}

/* ---- the link -------------------------------------------------------------------------------------- */

/* CRC-8, polynomial 0x07, MSB first: the controller's hash of a BDF (big endian) into its SID table. */
static uint8_t
bdf_hash(uint16_t bdf)
{
	uint8_t bytes[2] = { (uint8_t)(bdf >> 8), (uint8_t)bdf }, crc = 0;

	for (unsigned b = 0; b < 2; b++) {
		crc ^= bytes[b];
		for (unsigned i = 0; i < 8; i++) {
			crc = (uint8_t)(crc & 0x80 ? crc << 1 ^ 0x07 : crc << 1);
		}
	}
	return crc;
}

/* The SMMU streams of the bus's two functions (iommu-map: the bridge 0x1c00, the radio 0x1c01). */
static void
sid_table(void)
{
	static const uint16_t bdfs[2] = { 0x0000, EP_BDF };

	for (unsigned i = 0; i < 256; i++) {
		wr(pcie.parf + PARF_BDF_TO_SID + 4 * i, 0);
	}
	for (unsigned i = 0; i < 2; i++) {
		uint8_t hash = bdf_hash(bdfs[i]);

		while (rd(pcie.parf + PARF_BDF_TO_SID + 4u * hash) != 0) {
			uint32_t entry = rd(pcie.parf + PARF_BDF_TO_SID + 4u * hash);
			uint8_t following = (uint8_t)(hash + 1);

			if ((entry & 0xff) == 0) {
				wr(pcie.parf + PARF_BDF_TO_SID + 4u * hash, entry | following);
			}
			hash = following;
		}
		wr(pcie.parf + PARF_BDF_TO_SID + 4u * hash, (uint32_t)bdfs[i] << 16 | (uint32_t)i << 8);
	}
}

static bool
link_train(void)
{
	uint32_t status = 0, link = 0;

	set_bits(pcie.dbi + DBI_GEN2_CTRL, 0x1f00, 1u << 8);           /* one lane */
	set_bits(pcie.dbi + DBI_GEN3_RELATED, 1, 0);
	set_bits(pcie.dbi + DBI_MISC_CONTROL, 0, 1);                    /* read-only registers writable */
	wr(pcie.dbi + DBI_SPCIE_CAP, 0x55555555);                       /* the Gen3 presets */
	set_bits(pcie.dbi + DBI_MISC_CONTROL, 1, 0);
	set_bits(pcie.dbi + DBI_LINK_CONTROL2, 0xf, 2);                 /* target 5 GT/s */
	set_bits(pcie.dbi + DBI_DEVICE_CONTROL, 0x7000, 5u << 12);      /* largest read request 4 KB */
	set_bits(pcie.parf + PARF_LTSSM, 0, 1u << 8);
	for (unsigned tries = 0; tries <= 20; tries++) {
		sleep_us(5000);
		status = rd(pcie.dbi + ELBI_SYS_STTS);
		link = rd(pcie.dbi + DBI_LINK_STATUS);
		if ((status & XMLH_LINK_UP) && (link & 1u << 29) && rd(pcie.dbi) != 0xffffffffu) {
			say("pcie: THE LINK IS UP after %u ms: %s, x%u (LTSSM 0x%x)\n", 5 * (tries + 1),
			    (link >> 16 & 0xf) == 1 ? "2.5 GT/s" : (link >> 16 & 0xf) == 2 ? "5 GT/s" : "8 GT/s",
			    link >> 20 & 0x3f, status >> 12 & 0x3f);
			return true;
		}
	}
	say("pcie: the link does not come up (ELBI status 0x%x, LTSSM 0x%x, link status 0x%x)\n", status,
	    status >> 12 & 0x3f, link);
	return false;
}

static void
iatu_config_window(void)
{
	wr(pcie.iatu + IATU_CTRL2, 0);
	wr(pcie.iatu + IATU_CTRL1, 0x4);                                /* configuration requests, type 0 */
	wr(pcie.iatu + IATU_LBAR, (uint32_t)CONF_PHYS);
	wr(pcie.iatu + IATU_UBAR, 0);
	wr(pcie.iatu + IATU_LAR, (uint32_t)CONF_PHYS + 0xfff);
	wr(pcie.iatu + IATU_LTAR, (uint32_t)EP_BDF << 16);             /* to bus 1, device 0 */
	wr(pcie.iatu + IATU_UTAR, 0);
	wr(pcie.iatu + IATU_CTRL2, 1u << 31);
}

static bool
enumerate(void)
{
	uint32_t ids, bar, size_mask;
	bool wide;

	for (unsigned ms = 0; (ids = rd(pcie.conf)) == 0xffffffffu; ms++) {
		if (ms > 1000) {
			say("pcie: the device's configuration space does not answer\n");
			return false;
		}
		sleep_us(1000);
	}
	wr(pcie.dbi + 0x18, 0x00010100);                                /* buses: primary 0, secondary/subordinate 1 */
	wr(pcie.dbi + 0x1c, 0x000000f0);                                /* no I/O window */
	wr(pcie.dbi + 0x20, (uint32_t)((BAR_PHYS + BAR_WINDOW - 1) >> 16 & 0xfff0) << 16 | (uint32_t)(BAR_PHYS >> 16 & 0xfff0));
	wr(pcie.dbi + 0x24, 0x0000fff0);                                /* no prefetchable window */
	set_bits(pcie.dbi + 0x04, 0, 0x6);                              /* memory, bus master */

	bar = rd(pcie.conf + 0x10);
	wide = (bar & 0x6) == 0x4;
	wr(pcie.conf + 0x10, 0xffffffffu);
	size_mask = rd(pcie.conf + 0x10) & ~0xfu;
	pcie.bar_size = size_mask == 0 ? 0 : (uint64_t)(~size_mask) + 1;
	if (pcie.bar_size == 0 || pcie.bar_size > BAR_WINDOW) {
		say("pcie: BAR 0 is not one this places (0x%x, size 0x%llx)\n", bar, pcie.bar_size);
		return false;
	}
	wr(pcie.conf + 0x10, (uint32_t)BAR_PHYS | (bar & 0xf));
	if (wide) {
		wr(pcie.conf + 0x14, 0);
	}
	say("pcie: DEVICE %04x:%04x behind the bridge (class 0x%06x); BAR 0 (%s) at 0x%lx, %llu KB\n", ids & 0xffff,
	    ids >> 16, rd(pcie.conf + 0x08) >> 8, wide ? "64-bit" : "32-bit", BAR_PHYS, pcie.bar_size >> 10);
	return true;
}

static void
pcie_off(void)
{
	pcie.up = false;
	pin_output(PIN_PERST, false, PULL_DOWN, 2);
	if (pcie.clocked) {
		wr(pcie.phy + PHY_POWER_DOWN, 0);
		set_bits(pcie.parf + PARF_PHY_CTRL, 0, 1);
	}
	if (pcie.domain_attempted) {
		(void)clocks_off();
	}
}

static bool
pcie_on(void)
{
	uint32_t ready = 0;

	pin_output(PIN_PERST, false, PULL_DOWN, 2);                     /* the device in reset meanwhile */
	pin_function(PIN_CLKREQ, FUNCTION_PCI_E0, PULL_UP, 2);
	pin_input(PIN_WAKE, PULL_UP);
	sleep_us(1000);
	if (!clocks_on()) {
		return false;
	}
	say("pcie: PARF 0x%x, PHY status 0x%x: root complex set-up\n", rd(pcie.parf + PARF_SYS_CTRL), rd(pcie.phy + PHY_STATUS));
	wr(pcie.parf + PARF_DEVICE_TYPE, 0x4);
	set_bits(pcie.parf + PARF_PM_CTRL, 1u << 5, 0);                 /* L1 allowed */
	set_bits(pcie.parf + PARF_PHY_CTRL, 1, 0);                      /* the PHY powered */
	wr(pcie.parf + PARF_DBI_BASE_ADDR, 0);
	wr(pcie.parf + PARF_SYS_CTRL, 0x365e);
	set_bits(pcie.parf + PARF_MHI_CLOCK_RESET_CTRL, 0, 1u << 4);
	wr(pcie.parf + PARF_INT_ALL_MASK, 0);                           /* the controller's own interrupts are not taken */
	wr(pcie.parf + PARF_SLV_ADDR_SPACE_SIZE, 0x4000000);
	set_bits(pcie.parf + PARF_AXI_MSTR_WR_ADDR_HALT, 0, 1u << 31);

	for (unsigned i = 0; i < sizeof(phy_sequence) / sizeof(phy_sequence[0]); i++) {
		wr(pcie.phy + phy_sequence[i][0], phy_sequence[i][1]);
		(void)rd(pcie.phy + phy_sequence[i][0]);
	}
	sleep_us(1000);
	(void)branch_on("pcie_0_pipe", gcc(GCC_VOTE), 1u << 4, 0);
	for (unsigned tries = 0; tries <= 10 && ((ready = rd(pcie.phy + PHY_STATUS)) & 1u << 6); tries++) {
		sleep_us(1000);
	}
	if (ready & 1u << 6) {
		say("pcie: the PHY is not ready (status 0x%x)\n", ready);
		return false;
	}
	say("pcie: the PHY is ready\n");
	sleep_us(10000);                                                /* qcom,ep-latency */
	pin_output(PIN_PERST, true, PULL_DOWN, 2);
	sleep_us(1000);
	if (!link_train()) {
		return false;
	}
	sid_table();
	iatu_config_window();
	set_bits(pcie.dbi + DBI_ACK_F_ASPM_CTRL, 0, 1u << 15);
	wr(pcie.dbi + DBI_AUX_CLK_FREQ, 0x14);                          /* aux 19.2 MHz */
	if (!enumerate()) {
		return false;
	}
	pcie.up = true;
	return true;
}

/* ---- console commands ------------------------------------------------------------------------------ */

/* WIFIPCI?: GCC, TLMM and the command DB only; no PCIe-domain register is read. */
void kebab_wifi_pcie_report(void);
void
kebab_wifi_pcie_report(void)
{
	static const uint32_t offsets[] = { GCC_VOTE, GCC_PCIE_0_GDSCR, GCC_PCIE_0_AUX_CBCR, GCC_PCIE_0_CFG_AHB_CBCR,
		GCC_PCIE_0_MSTR_AXI_CBCR, GCC_PCIE_0_SLV_AXI_CBCR, GCC_PCIE_0_SLV_Q2A_CBCR, GCC_PCIE_WIFI_CLKREF,
		GCC_PCIE0_REFGEN_CBCR, GCC_DDRSS_PCIE_SF_TBU, GCC_AGGRE_NOC_PCIE_TBU };

	say("=== read-only report: GCC, TLMM NORTH, command DB; no PCIe-domain access ===\n");
	if (!map_all()) {
		return;
	}
	for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
		say("GCC +0x%05x = 0x%08x\n", offsets[i], rd(gcc(offsets[i])));
	}
	say("pins: WLAN_EN(20) ctl 0x%x io 0x%x, PERST(79) 0x%x io 0x%x, CLKREQ(80) 0x%x, WAKE(81) 0x%x io 0x%x\n",
	    pin_cfg(PIN_WLAN_EN), rd(pin_ctl(PIN_WLAN_EN) + 4), pin_cfg(PIN_PERST), rd(pin_ctl(PIN_PERST) + 4),
	    pin_cfg(PIN_CLKREQ), pin_cfg(PIN_WAKE), rd(pin_ctl(PIN_WAKE) + 4));
	say("state: supplies %u powered %u clocked %u up %u poisoned %u ups %u failures %u\n", pcie.supplies, pcie.powered,
	    pcie.clocked, pcie.up, pcie.poisoned, pcie.ups, pcie.failures);
	(void)kebab_rpmh_wifi_report();
	if (pcie.up) {
		say("link up: device 0x%08x, BAR 0 0x%08x\n", rd(pcie.conf), rd(pcie.conf + 0x10));
	}
	say("report done; nothing was written\n");
	kebab_usb_log_flush();
}

/* WIFIF2: the OnePlus 8 port's extra pm8009 S2 (smpf2) vote, 950 mV, only if WIFIUP's link fails without it. */
void kebab_wifi_pcie_smpf2(void);
void
kebab_wifi_pcie_smpf2(void)
{
	if (!smpf2_voltage_done && kebab_rpmh_wifi_command("smpf2", KEBAB_RPMH_WIFI_VOLTAGE) == 0) {
		smpf2_voltage_done = true;
	}
	if (smpf2_voltage_done && !smpf2_enable_done && kebab_rpmh_wifi_command("smpf2", KEBAB_RPMH_WIFI_ENABLE) == 0) {
		smpf2_enable_done = true;
	}
	say("smpf2: voltage %s, enable %s\n", smpf2_voltage_done ? "acknowledged" : "NOT acknowledged",
	    smpf2_enable_done ? "acknowledged" : "NOT acknowledged");
	kebab_usb_log_flush();
}

/* Gate: refuse a PCIe 0 that somebody else has on or left half-on. */
static bool
pcie_available(void)
{
	uint32_t votes = rd(gcc(GCC_VOTE)), gdsc = rd(gcc(GCC_PCIE_0_GDSCR));
	bool ok = !pcie.poisoned && !pcie.up && !pcie.domain_attempted && !(gdsc & GDSC_ON) && (gdsc & GDSC_COLLAPSE) &&
	    !(votes & VOTES_ALL);

	say("ownership %s: GDSCR 0x%x votes 0x%x%s\n", ok ? "available" : "REFUSED", gdsc, votes,
	    pcie.poisoned ? " (an earlier unwind failed: reboot first)" : "");
	return ok;
}

/* WIFIUP: supplies, WLAN_EN, PCIe 0 on, link, enumerate. On failure everything but the supplies is undone. */
void kebab_wifi_pcie_up(void);
void
kebab_wifi_pcie_up(void)
{
	if (__atomic_exchange_n(&pcie.busy, true, __ATOMIC_ACQ_REL)) {
		say("busy\n");
		return;
	}
	say("=== WIFIUP: QCA6390 supplies, WLAN_EN, PCIe 0, link ===\n");
	kebab_usb_log_flush();
	if (!map_all()) {
		say("no mappings; nothing done\n");
		goto out;
	}
	if (pcie.up) {
		say("the link is already up\n");
		goto out;
	}
	if (!pcie_available()) {
		goto out;
	}
	say("pins before: WLAN_EN 0x%x io 0x%x, PERST 0x%x, CLKREQ 0x%x\n", pin_cfg(PIN_WLAN_EN),
	    rd(pin_ctl(PIN_WLAN_EN) + 4), pin_cfg(PIN_PERST), pin_cfg(PIN_CLKREQ));
	if (!supplies_on()) {
		goto out;
	}
	pin_output(PIN_WLAN_EN, true, PULL_UP, 16);
	sleep_us(1000);
	pcie.powered = true;
	say("supplies acknowledged, WLAN_EN high\n");
	kebab_usb_log_flush();
	if (pcie_on()) {
		pcie.ups++;
		say("=== WIFIUP done: link up, device answered ===\n");
	} else {
		pcie.failures++;
		pcie_off();
		pin_output(PIN_WLAN_EN, false, PULL_DOWN, 2);
		pcie.powered = false;
		say("=== WIFIUP failed: PCIe 0 off again, WLAN_EN low (supplies stay on) ===\n");
	}
out:
	kebab_usb_log_flush();
	__atomic_store_n(&pcie.busy, false, __ATOMIC_RELEASE);
}

/* WIFIDOWN: PERST, PHY down, clocks and domain off, WLAN_EN low; the shared supplies stay on. */
void kebab_wifi_pcie_down(void);
void
kebab_wifi_pcie_down(void)
{
	if (__atomic_exchange_n(&pcie.busy, true, __ATOMIC_ACQ_REL)) {
		say("busy\n");
		return;
	}
	if (pcie.mapped && (pcie.up || pcie.powered || pcie.clocked || pcie.domain_attempted)) {
		pcie_off();
		pin_output(PIN_WLAN_EN, false, PULL_DOWN, 2);
		pcie.powered = false;
		say("WIFIDOWN: link down, WLAN_EN low%s\n", pcie.poisoned ? "; the GCC unwind FAILED: reboot before WIFIUP" : "");
	} else {
		say("WIFIDOWN: nothing is on\n");
	}
	kebab_usb_log_flush();
	__atomic_store_n(&pcie.busy, false, __ATOMIC_RELEASE);
}

/* On a panic's way out: the device held in reset, so it cannot write into memory the next kernel uses. */
void kebab_wifi_pcie_quiesce(void);
void
kebab_wifi_pcie_quiesce(void)
{
	if (!pcie.mapped || !(pcie.up || pcie.clocked || pcie.powered)) {
		return;
	}
	pcie.up = false;
	wr(pin_ctl(PIN_PERST) + 4, 0);
	wr(pin_ctl(PIN_WLAN_EN) + 4, 0);
}
#endif /* KEBAB */
