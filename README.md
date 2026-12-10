# kebab-ios16: stock iOS 16.7.16 on a OnePlus 8T

A hobby port of unmodified iOS 16.7.16 (build 20H392, iPhone X identity) to a OnePlus 8T (`kebab`, KB2000, Snapdragon 865 / SM8250). It's built on the open UniXNU work for this phone and adds our own kernel patches, tools and a Wi-Fi driver port.

**This repository is the work record, not a ready-made image.** Nothing here contains Apple files, phone backups or device identifiers. [`PLAN.md`](PLAN.md) is the full log, with every step, hash, boot and result.

## Status (2026-12-08)

| Area | State |
|---|---|
| Boot chain (ABL → BootShim + Mu-Silicium UEFI → DarwinBoot → XNU 8796, 16 KiB pages) | Works; boots from `boot_b`, Android stays on slot `a` |
| Storage, Preboot, encrypted Data on the UFS userdata partition | Works |
| Setup skipped offline, activation state, home screen | Works: the home screen, Settings and the built-in apps open |
| Touch (Synaptics S3908), power and volume buttons | Works. After a cold start, volume-down needs GPIO7's pull-up restored, a PMIC write switched on by `/chosen/hios-keys-pullup` (0028) |
| Display | CPU-rendered (CoreAnimation `-cf`, no GPU); blur and vibrancy materials draw wrong, and bands of stale content appear until a redraw: both from the CPU renderer (the panel matches iOS's buffers). **App-switcher cards show the apps** (0031, 0032, and the ADT's `/product/artwork-display-gamut` set to `sRGB` with a one-time MobileGestalt cache reset: the CPU renderer draws only into BGRA, and a P3 gamut made SpringBoard ask for 10-bit `w30r` snapshots); cards further left get a white haze instead of being dimmed. The driver follows 20H392's `SwapWait` and partial updates (0024, 0026). On display-off the panel is dimmed, then switched off and put to sleep (DCS 0x28/0x10, 0029), so the panel's faulty columns go dark too. |
| CPU clocks and temperature | **Governor and thermal guard (0021, `/chosen/hios-cpufreq`).** Home-screen swipes went from a median of 8.9 to 14.4 presents/s, at up to about 71 °C |
| Battery | **Level and charging state for iOS (0022, `/chosen/hios-battery`).** The status bar, Control Center and the charging bolt follow the gauge and the cable. Charging is the MP2650's own, at the 500 mA USB default. **Power-off and an empty-battery shutdown (0027):** 0 % or under 6.5 V with no charger for 15 s shuts down in order and powers off; iOS's "slide to power off" powers off too |
| CommCenter (no modem) | Disabled through launchd's disabled list, so Settings → About opens |
| Wi-Fi, milestone 1: power and PCIe link | **Done.** QCA6390 `17cb:1101` on PCIe 0 at 5 GT/s |
| Wi-Fi, milestone 2: SMMU, MSI, MHI, firmware, QRTR, QMI | **Done.** The chip runs its firmware and reports FW_INIT_DONE, with our own code |
| Wi-Fi, milestone 3: Linux's ath11k driver on our kernel | **Done.** Unmodified ath11k runs on our kernel and scans: 53 access points on 2.4 and 5 GHz (run 16) |
| Wi-Fi, milestone 4: iOS sees the network (en0, wifid, Settings) | **Network part done.** Wi-Fi starts at boot, Settings lists networks and joins WPA3/WPA2, DHCP, auto-join after reboot, apps online (Maps, TV). Safari is parked: its App cryptex daemons need an Apple-authorized cryptex volume (launch constraints) |
| GPU, audio, cellular, Bluetooth | Not started (see the GPU and iPadOS 17 notes in `PLAN.md`) |

## How the pieces fit

- **Linux PC (this repository):** plans, tools, patch generators and the USB console capture (`tools/kebab-console.py`). Flashing goes through `fastboot`.
- **Mac Studio (`~/kebab`):** the kernel build (yecw/UniXNU-kebab `csfix-local` plus our compat patches in `scripts/xnu-16k-compat/`), the prelink, the device tree (ADT), the FAT payload and the boot image.
- **Phone:** `boot_b` holds the image. The kernel's USB console takes commands (`WIFIUP`, `WIFIFW`, `WIFIATH`, …) dropped into the console's send directory.

## Repository layout

| Path | What |
|---|---|
| `PLAN.md` | The route map and the full progress log, phase by phase |
| `tools/` | Image tools (`kebab-adt.py`, `kebab-payload.py`, `kebab-bootimg.sh`, `kebab-trust-bundle.py`, `kebab-userdata.py`, …), console and capture (`kebab-console.py`, `kebab-capture.py`), offline-Setup helpers, the compat-patch generators (`patch-kebab-*.py`) and the C sources they add (`kebab_wifi_*.c`, `kebab_lx.c`), and the ath11k build (`kebab-mk-ath11k.sh`) |
| `local-changes/` | The generated patches: `0006`–`0064` for the kernel, `lx-*` for the Wi-Fi runtime (applied by `kebab-mk-ath11k.sh`), plus the UEFI, DarwinBoot and Preboot diffs |
| `build-records/` | One JSON per boot image: kernel arguments, hashes of the kernel, ADT and trust cache |
| `owner/` | The owner-manifest (the private platform seed next to it is not committed) |

### Kernel compat patches

| Patch | Adds |
|---|---|
| 0006, 0007 | UFS: TEST UNIT READY check condition, device wake |
| 0008 | Framebuffer: fast frame copy (table-driven scaling) |
| 0009 | Panel: DCS brightness 0 on display off, restored on display on |
| 0010 | A pre-launchd edit of launchd's `disabled.plist` from the ADT (CommCenter off) |
| 0011 | Wi-Fi M1: RPMh rails, TLMM pins, GCC/GDSC, PCIe 0 PHY and link (`WIFIPCI?`, `WIFIUP`, `WIFIDOWN`) |
| 0012 | Wi-Fi M2: the radio's apps-SMMU context, stream 0x1c01 (`WIFISMMU?`, `WIFISMMUT`), plus aligned and page-by-page mapping |
| 0013 | Wi-Fi M2: firmware boot without a driver: BHI, MHI, BHIe, mission mode, QRTR, QMI to FW_INIT_DONE (`WIFIBHI`, `WIFIFW`, `WIFIQRTR`, `WIFIQMI`) |
| 0014 | Wi-Fi M3: the kernel side of Linux's ath11k: 38 `lx_os_*` calls, polled MSI dispatch, QRTR/QMI helpers (`WIFIATH`) |
| 0015 | Wi-Fi M4: `en0`, the station boundary, Apple80211 in the kernel, the IORegistry stand-ins (the donor's `hk_net/hk_sta/hk_apple80211`, `HKWLAN`, `MiniIONetworkStack`), Wi-Fi at boot from `/chosen/hios-wifi-auto` (`WIFINET`) |
| 0016 | Panel: a failed display-off brightness write still counts as dark, so display-on restores it |
| 0017 | `en0`'s DNS/TCP trace switches from the ADT (`/chosen/hios-net-names`, `hios-net-trace`) |
| 0018 | `WEBKIT?`: thread snapshots of Safari's processes |
| 0019 | The App cryptex's files staged on Preboot in the fork's Preboot maintenance mode |
| 0020 | The App cryptex image staged and mounted read-only like SystemOS (a second `KebabBlockStorageDevice` slot) |
| 0021 | CPU clocks: an EPSS governor (Linux `qcom-cpufreq-hw`'s register use) and a TSENS thermal guard (`CPU?`) |
| 0022 | Battery: the two-cell fuel gauge over I2C by hand (GPIO48/49), the cable from the PM8150B (reads only), an `IOPMPowerSource` for iOS (`BATT?`) |
| 0023 | Display checks: `FBCHECK` (panel against the last surface, the two buffers against each other, `SwapWait` counts) and `FBREPAINT` |
| 0024 | `SwapWait` as 20H392 does it: [swap id, options, timeout ms], modes 0–2 wait, no-block answers Busy |
| 0025 | `FBREC`: the last 8 swap records |
| 0026 | Partial updates: each swap copies only the region it names (0x250, count at 0x260); swaps queue in order |
| 0027 | Power-off (PSCI `SYSTEM_OFF` on halt), init held and Preboot released during shutdown, the empty-battery shutdown (`BATTEMPTY` test) |
| 0028 | Volume-down after a cold start: the fork's GPIO7 pull-up repair switched from `/chosen/hios-keys-pullup`, and the `KEYS?` register dump |
| 0029 | Screen off fully off: DCS display off and sleep (0x28/0x10), and sleep out and display on (0x11/0x29), through the fork's DSI path, switched by `/chosen/hios-panel-off` |
| 0030 | The IOKit miss table: every lookup that finds nothing and every failed open, by process, with counts (`IOMISS?`) |
| 0031 | SpringBoard may use the CPU scaler (`IOSurfaceAccelerator`) for app snapshots, admitted by its 20H392 executable UUID like backboardd; the transfer log names the pixel formats |
| 0032 | The CPU scaler scales `w30r` (BGR10_XR, the snapshot format), through the extended-range path |
| 0033 | UI threads prefer the A77 cores (`/chosen/hios-sched-a77`, console `SCHEDA77`/`SCHEDALL`/`SCHEDOFF`/`SCHED?`); off by default, about 6–9 % more frames while swiping |
| 0034 | Console `DDR?`, read-only: the AOP's DDR frequency statistics (with no vote DDR sits at 1,353 of 2,092 MHz) and a memory bandwidth test on an A55 and an A77 |
| 0035 | Console `MC0?` (read-only), `MC0MAX` and `MC0BASE`: one RPMh `MC0` vote each per boot for the DDR clock (2,092 or 1,555 MHz); none at boot. Faster memory didn't change the swipe frame rate |
| 0036 | Touch boost: every core at its top step from a touch until 500 ms after it (`/chosen/hios-touch-boost`, console `BOOST?`/`BOOSTON`/`BOOSTOFF`; off by default), and `KEBAB FB PACE` frame-interval and touch-to-frame statistics. With the A77 preference, about 12 % more frames and fewer long gaps |
| 0037 | SPIs for our drivers: `kebab_spi_claim()` routes a range to the boot CPU and `sleh_irq()` calls its function. The radio's MSIs (INTIDs 800–831) are delivered this way instead of polled every millisecond. Console `WIFILOSS` simulates a lost network |
| 0038 | Apple80211: wifid's `APPLE80211_IOC_DEAUTH` (29) query after a link loss is answered (the reason in 802.11 terms and the access point last joined) instead of refused |
| 0039 | Console `WIFIKNOWN`, read-only: wifid's saved records of the networks (`com.apple.wifi.known-networks.plist` and the `SystemConfiguration` Wi-Fi plists) printed as hex, with the joined network's name, its passphrase and the phone's Wi-Fi addresses overwritten first; `tools/kebab-wifi-known.py` decodes it |
| 0040 | Console `PREFSLS`, read-only: lists the preferences folders (name, size, dates, owner, data-protection class) and looks for wifid's known-networks store; no file is read |
| 0041 | `WIFIKNOWN` also prints the XPC activity scheduler's record (`com.apple.xpc.activity2.plist`), to see which background activities are registered |
| 0042 | Console `LOGLS` and `LOGGET`: list iOS's unified-log folders and send a log file through the console (LZ4 chunks unpacked; the joined network's name and passphrase, also as hex, and the phone's addresses overwritten); `tools/kebab-log-pull.py` and `tools/kebab-logarchive.py` rebuild a `.logarchive` on the Mac |
| 0043 | Answers Apple80211 `RSSI_BOUNDS` (106), wifid's auto-join floor (−80 dBm) |
| 0044 | Sets `/chosen`'s `mac-address-wifi0` to the radio's address when the interface is made, so MobileGestalt's `WifiAddressData` isn't empty; wifid crashed on joining a known network without it. With 0043, iOS auto-joins, after a reboot too (run 65). The log reader also overwrites an address in Foundation's `<0a1b2c3d 4e5f>` form |
| 0045 | Refuses to execute the Astronomy wallpaper extension (`AegirPoster`): it draws only with Metal, threw on a nil Metal buffer with no GPU, and PosterBoard's gallery refresh restarted it about every 5 s |
| 0046 | Console `SHARINGD?`: `WEBKIT?`'s read-only thread report (kernel waits, user frames, the Mach port waited on) for `sharingd` |
| 0047 | 0010's launchd disabled-list one-shot can change the list again: when run 7's fixed-name backup exists, the replaced list is backed up under a name with its SHA-256's first 8 hex digits |
| 0048 | Publishes an `IOAcceleratorES` service with no driver behind it (no Metal plug-in, no user client), so CoreAnimation's once-per-process 30 s wait for a GPU driver ends at once (backboardd at boot, each WebKit GPU process before Safari's first frame) |
| 0049 | Console `SUPERGET <offset> <length>`: read-only bytes of Android's `super` partition on LU0 (and nothing else; the GPT is checked by CRC first), for the GPU firmware in `vendor_a`. `tools/kebab-super-read.py` drives it and reads LP metadata, ext4 and EROFS (LZ4) on the PC |
| 0050 | GPUPOWER's RPMh gate also accepts, in TCS1 cmd0 only, the last command our own RPMh owner sent (exactly a table command, its `used_mask` bit set, never ARC), so the GPU's CX/MX re-vote can run on boots that also voted Wi-Fi; every other RSC word must still equal the fork's binding |
| 0051 | GPUPOWER may put our own last RPMh command back into TCS1 after the CX/MX votes: before the run the native adapter reads TCS1 cmd0 and, if the RPMh owner confirms it as its own last command (0050's check), the register writer also accepts exactly that address and data; nothing else is widened |
| 0052 | The ZAP buffers come from one fixed hole below 4 GiB instead of a DarwinBoot claim: where LOWDMA's boot capture found no loader policy and an empty claim (ABSENT), it now describes 516 pages at 0x99000000 (image 0x99000000, metadata 0x99100000) after checking them against XNU's RAM, loader banks and map, the framebuffer and the bootstrap NC block; LOWDMANC, ZAPAUTH and the PAS13 probe accept exactly that receipt; ZAPSTAGE's metadata pin becomes this phone's `a650_zap.mdt` |
| 0053 | The GPU's interrupt, INTID 332: GPUIRQ (once per boot, after GPURENDER) claims it through 0037's `kebab_spi_claim()`, checks that an enable sticks (the group registers are Secure-only and read as 0), unmasks only CP_CACHE_FLUSH_TS and sends two fences; each is delivered at interrupt level (the handler masks the SPI and wakes the console thread, no GPU register), cleared at the GPU and checked down at the GIC. Afterwards the mask is 0 and the SPI disabled; record in capture source 47, the capture protocol's new last source (`tools/kebab-gpuirq-read.py`) |
| 0054 | The GPU's page table grows and shrinks while the GPU is live (stage 2, step 1): GPUMAP (once per boot, after GPUIRQ) hooks a new second- and third-level table under bank 1's empty root entry 0 and maps a 64 KiB buffer of four non-contiguous 16 KiB pages at 0x20000000 as sixteen 4 KiB GPU pages, walked on the CPU against the OS's own physical addresses first. The CP calls a command buffer inside it that marks each page; then it is unmapped, the TLB invalidated and a second buffer mapped at the same address and marked; then everything is unhooked and one fence runs on the fixed regions alone. Memory is freed only when nothing failed; record in capture source 48, the capture protocol's new last source (`tools/kebab-gpumap-read.py`); `KebabA650GpuBacking` gains `kebab_a650_gpu_backing_table()` |
| 0055 | The lasting interrupt and fence path (stage 2, step 2): GPUFENCE (once per boot, after GPUMAP) keeps CP_CACHE_FLUSH_TS unmasked and INTID 332 enabled for 10,000 fences on the 1,024-word ring (68 wraps, packets straddling the end). A kernel driver thread sleeps on GPUIRQ's handler, clears the status, reads the fence page, retires and re-enables the SPI; the submitter sleeps until its fence retires (2,000 one at a time, then 8,000 with up to 128 in flight). Both threads take one lock around every CP gate pass; a lost interrupt is told from a hang. Afterwards the mask is 0 and the SPI disabled; record in capture source 49, the capture protocol's new last source (`tools/kebab-gpufence-read.py`) |
| 0056 | The cheap CP gate (stage 2, between steps 2 and 3): GPUFAST (once per boot, after GPUFENCE) times each part of the full CP gate alone (64 rounds, read-only), then runs GPUFENCE's 10,000 fences again from where GPUFENCE ended with a cheap gate on every access: the owners' tokens and books in memory, the GPU's power and the SMMU's fault status read again. The full gate runs first, after at most 1,024 cheap passes or 10 ms, at every status sample and at the end. GPUFENCE's engine takes its start and gate as parameters; GPUFENCE itself is unchanged. Record in capture source 50, the capture protocol's new last source (`tools/kebab-gpufence-read.py`) |
| 0057 | Per-client tables (stage 2 step 3): GPUSPACE (once per boot, after GPUFAST) gives two loopback clients their own tables for the GPU's SMMU bank and their own ASIDs (3 and 4), each mapping its own 64 KiB buffer and the kernel's ring and fence page. The CPU switches bank 1's TTBR0 and invalidates that ASID with the CP idle; each submission starts with CACHE_INVALIDATE. A and B run in turn, then the kernel's table, then A reads B's address: bank 1 must fault there and A must not get B's data. Nothing acknowledges the fault, so the GPU is quarantined for that boot. The full CP gate's SMMU check accepts the client table installed. Record in capture source 51, the capture protocol's new last source (`tools/kebab-gpuspace-read.py`) |
| 0058 | Faults and hangs (stage 2 step 4): GPUFAULT or GPUHANG (one of them per boot, after GPUFAST) runs GPUFENCE's engine with a 500 ms watchdog: 8 fences, then one batch that calls a command buffer in region 4, followed by 4 fences. GPUFAULT's buffer reads 0x20000000, which the kernel's table does not map; GPUHANG's waits (`CP_WAIT_REG_MEM`) for a word nothing writes. The watchdog, or the driver thread's gate at a delivery, gives the verdict: bank 1's fault (EFAULT) or a hang (ETIMEDOUT). Every wait fails, a later submission is refused before the GPU, the SPI is disabled and the mask cleared if the gate still allows it. GPUHANG's wait is then released by the CPU and the CP drains to idle. Either way the GPU is quarantined for that boot. The engine gains this classified stop, settable limits and submissions of any words, and now closes the interrupt in a safer order: the handler's waiting flag falls only after the GIC shows nothing pending or in flight. Record in capture source 52, the capture protocol's new last source (`tools/kebab-gpufault-read.py`) |
| 0059 | The user client (stage 2 step 5): houji's version 1 ABI (`kebab_gpu_abi.h`) and its decoder (every method direct or through the NTNL tunnel, plus SubmitBatch; a handle table per connection), over an A650 core that gives each connection its own table and ASID, maps objects at the client's own addresses, switches tables on the ring (drain, TTBR0, TLBIASID) and frees an object only after the last fence that could use it. Client tables carry the kernel's ring and fence pages privileged-only (`CP_APRIV_CNTL` is 0x6e since GPUCP). `AGXDeviceUserClient` is registered but matched by nothing until stage 3. GPUCLIENT (once per boot, after GPUFAST, GPU-ending) drives three loopback connections through the same decoder and core: C's whole life; A and B at the same GPU addresses in their own tables, an import, metadata, CPU-map tokens and refused calls; then A's command buffer writes the fence page and gets a permission fault in bank 1: A is told, B is not, and the GPU is quarantined. Record in capture source 53, the capture protocol's new last source (`tools/kebab-gpuclient-read.py`) |
| 0060 | The GPU chain at boot (stage 2 step 6): if `/chosen/hios-gpu-boot` is set, bsdinit_task starts a `gpu-boot` kernel thread that runs the console's stage 1 chain, GPUPOWER to GPUIRQ (ZAPAUTH once), through the console's own functions, and stops at the first step that does not answer as a healthy boot does. It first waits for Wi-Fi's boot votes on the shared RPMh channel (`kebab_wifi_boot_votes`), and touches nothing if they never end or if the console already ran a step. While it runs, the console refuses GPU and RPMh commands. Console `GPUBOOT` prints the record and backboardd's spawn time against the chain's end (boot clock). Record in capture source 54, the capture protocol's new last source (`tools/kebab-gpuboot-read.py`) |
| 0061 | Recovery by CP restart (stage 2 step 7, first attempt): GPURECOVER (once per boot, after GPUFAST) runs three rounds on GPUFENCE's engine. Each round is 8 fences, then 0058's batch whose call hangs, reads 0x20000000 or writes there, and 0058's verdict. Each is followed by a recovery without a reset or power cycle: the thread is stopped, the interrupt closed, bank 1's FSR cleared after a fault, `CP_SQE_CNTL` 0 until RBBM is idle, the ring CP_NOPs and its registers written again, `CP_ME_INIT` and a fence at the CP's read pointer, then `CP_SQE_CNTL` 1. Every register write is on an allow-list. On run 88 the SQE stop did not bring the hung CP to idle (CP busy stayed set), so round 1 stopped there and the GPU was quarantined. Record in capture source 55, the capture protocol's new last source (`tools/kebab-gpurecover-read.py`) |
| 0062 | GX off on a hung GPU (stage 2 step 7, second attempt, first half): GPUGXOFF (once per boot, after GPUFAST) hangs the CP with 0061's round 1, then switches GX off as Linux does for a hung A650 (`a6xx_gmu_force_off()` and the GX GDSC's disable): `CP_SQE_CNTL` 3; the GMU's keepalive cleared if set and its interrupt masked by its owner; the RSCC's four TCS awaited idle; the AHB fence opened; `CM3_SYSRESET` 1; GBIF halted (GX side, client, arbiter, each acknowledged) and released; `RBBM_SW_RESET_CMD` 1; then, from the CPU, GX_GDSCR's SW_COLLAPSE, "power-down complete", and the GX clamp. CX stays on. A missing acknowledge or a GDSC that does not collapse stops it. Every GX access is gated on the GDSC and SPTPRAC status, and every store is on an allow-list. Nothing powers GX up again in that boot, so the GPU ends quarantined. Run 89: GX off, no panic. Record in capture source 56, the capture protocol's new last source (`tools/kebab-gpugxoff-read.py`) |
| 0063 | A full GPU power cycle (stage 2 step 7, second attempt, second half): GPUCYCLE (once per boot, after GPUFAST) runs 0062's power-off, then the power-on in Linux's order: the GMU's TCMs reloaded and read back; its interrupt re-armed by its owner; the GPU RSC woken; stage 1's init table and the CM3 released; HFI_CTRL_INIT; the five HFI messages at sequence 6..10; OOB GPU_SET (the GMU powers GX up; a clamp still set stops it); GPUCP's 143-store register table; the SQE started; CP_ME_INIT; `CP_SET_SECURE_MODE` 0; then GPUFENCE's 10,000 fences. 0062 drops its `RBBM_SW_RESET_CMD` read-back check (the register reads 0xdeafbead). Run 90: the power-off as in run 89, the TCMs reloaded cleanly, then the RSC never acknowledged the wake (ETIMEDOUT): it was still awake from boot. 0063b puts the RSC to sleep at the end of the power-off, as Linux's `a6xx_rpmh_stop()` (`RSCC_CONTROL_REQ` 1, `RSC_STATUS0` bit 16, REQ 0). Run 91: the whole cycle worked, with no panic; the GMU removed the clamp itself, all 10,000 fences retired afterwards, and the GPU is left running. Record in capture source 57 (KGY1 schema 2), the capture protocol's new last source (`tools/kebab-gpucycle-read.py`) |
| 0064 | Recovery in the driver (stage 2 step 8): with recovery on, the user client's core call that takes a verdict in (the watchdog's hang or bank 1's fault) power-cycles the GPU under the core's lock: the engine's thread joined, the SPI off, CB1's FSR acknowledged by writing its own fault bits back (the first FSR store), the RBBM mask 0 and the GIC drained, 0062's power-off, the fence page read with GX off, 0063b's power-on to the secure exit (the installed client's table stays in bank 1), `CP_APRIV_CNTL` and TTBR0 checked, the engine restarted from `CP_ME_INIT`'s fence. The client whose table was installed is blamed: GetStatus `faults` + 1, its lost fences and later submissions and maps refused (it can still free and close); other clients' work waits through the recovery and runs. GPUCLIENT keeps step 5's behaviour. Console GPURESET (123, once per boot after GPUFAST): A hangs (`CP_WAIT_REG_MEM`), B submits through recovery 1; A closes; C faults (`CP_MEM_TO_MEM` from an unmapped address), recovery 2; B runs 1,000 submissions; all close. Run 92: both recoveries worked (about 120 ms each: 102 ms power-off, 18–19 ms power-on), the first CB1 FSR store cleared C's fault, A and C were told, B lost nothing, everything was freed, no panic, and the GPU is left running. Record in capture source 58 (KGF1 + KGC1 + KGZ1 + the last recovery's KGX1 and KGY1; `tools/kebab-gpureset-read.py`) |
| lx-0001 | Wi-Fi runtime: a join the access point drops before it completes fails (and is tried once more), and a lost network's association is taken down in the firmware at once |
| lx-0002 | Wi-Fi runtime: a 5 GHz access point is preferred (10 dB) when heard at −70 dBm or better; one that dropped a join is passed over for a minute; a join left unanswered after "come back later" is started over once |
| lx-0003 | Wi-Fi runtime: a drop during the handshake after SAE has proved the passphrase is retried on another access point instead of reported as a wrong passphrase; the 5 GHz preference is 20 dB at −75 dBm or better |

## Not in the repository (and why)

- `backup-kebab-*/`: phone partition backups, which hold IMEI and calibration data.
- `owner/platform-seed.txt`: the private platform seed baked into every image.
- `logs/`, `captures/`: device logs and files read from the phone (identifiers, activation state).
- `work/`: extracted firmware, the persist-derived MAC, research copies of other projects' sources, scratch trees.
- Apple's files (IPSW contents, kernelcache, shared cache) and built images (`*.img`).

## Wi-Fi in short

The QCA6390 has no driver in iOS. The route transplants the OnePlus 8 HackiOS port's stack ([Evsio0n/instantnoodle-xnu](https://github.com/Evsio0n/instantnoodle-xnu)), keeping stock iOS with real AMFI, Sandbox and encrypted Data:
1. Our own kernel code brings up power, the PCIe link, the SMMU context and the MSI path (milestones 1–2, proven on runs 8–14).
2. Linux's unmodified ath11k (7.0.14), built on FreeBSD 15.1's LinuxKPI headers and the port's `wifi/lx` runtime (with our `local-changes/lx-*.patch`) into one object (`tools/kebab-mk-ath11k.sh`), is linked into our kernel and runs on `kebab_lx.c` (milestone 3). Its interrupts are delivered by the GIC (0037).
3. Then iOS's side (milestone 4, network part done): `en0` with the kernel's interface KPI, the Apple80211 requests answered in the kernel, and registry stand-ins so wifid and configd find the radio. wifid only loads when the device tree has a `wlan` entry (an empty `/chosen/wlan` node, `tools/kebab-adt-node.py`).

Firmware comes from linux-firmware `ath11k/QCA6390/hw2.0` (`amss.bin`, `m3.bin`) and the phone's own board file from persist (`bdwlan.elf`), passed in through `/chosen` properties of the ADT.

## Credits and licences

- yecw/UniXNU-kebab and GFander/UniXNU-kebab (the kernel series this builds on), UniXNU, DarwinBoot, Project Silicium / Mu-Silicium.
- The OnePlus 8 HackiOS port (Evsio0n/instantnoodle-xnu, APSL-2.0): `wifi/lx`, `hk_qrtr_*`, `hk_qmi`, and the design `kebab_lx.c` follows.
- Linux ath11k (BSD-3-Clause-Clear), FreeBSD LinuxKPI (BSD-2-Clause), OpenBSD qwx(4) (ISC; the QMI message layouts used by `WIFIQMI`).
- XNU and the patches to it are under the Apple Public Source License 2.0.

Apple, iOS and XNU are trademarks of Apple Inc. This project is not affiliated with Apple, OnePlus or Qualcomm.

## Safety notes

- Never write the modem, persist, EFS or other calibration partitions. Keep the backups off this PC as well.
- Change one thing per flash; every image, its arguments and its log are recorded.
- iOS sees the battery (0022) and the phone shuts down before it runs flat (0027), but a busy phone can drain even on a charger (500 mA input), and the thermal guard (0021) only lowers CPU clocks: watch it while it runs.
