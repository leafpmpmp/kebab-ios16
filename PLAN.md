# Plan: OnePlus 8T (kebab) to the iOS 16 home screen

Written 2026-12-06 from the state of the public repos on that day.

**Goal:** boot iOS 16.7.16 (build 20H392) on your 8T to a home screen you can tap through, with touch and the power and volume buttons. The built-in apps open. Graphics are drawn by the CPU.

**Not in scope:** Wi-Fi, cellular, audio, GPU acceleration, Apple ID and the App Store. None of these exist on this iOS 16 route. The appendix covers the iPadOS 17 route, where they're being built.

**Your hardware:** a KB2000 with 12 GB RAM and 256 GB storage, now running Nameless AOSP 14 on slot `_a`. The original developer (GFander) used the same RAM and storage. The fork's developer (yecw) used a 128 GB phone.

This is a route map, not a tested recipe. Nobody has rebuilt this from public sources on a second phone. Every step below names where it came from, so you can check it. Four parts are reconstructed from code or other people's notes and have never run on a second phone. Expect to debug them:
- the owner-manifest change (Phase 4, step 5);
- the boot image assembly (Phase 4, step 9);
- the IOHID prelink roots (Phase 4, step 4);
- the one-time setup sequence (section 5.3).

---

## 0. Which code you're using

| Piece | Source | Why |
|---|---|---|
| Kernel patches | [yecw/UniXNU-kebab](https://github.com/yecw/UniXNU-kebab), branch **`csfix-local`** (475 patches, through 0614) | Furthest on an 8T: Setup screen, touch and buttons (Dec 4–5). Adds 16 KiB early-boot fixes 0486–0490 and button fixes 0610–0614 on top of GFander's series. |
| Build scripts | [yecw/UniXNU-kebab-ios16](https://github.com/yecw/UniXNU-kebab-ios16): `BUILDING.md`, `scripts/build-boot.sh` | The only clean-checkout recipe: fetch sources, kernel, donor kernelcache, prelink, payload, firmware, image. It ships 464 patches, so swap in the 475 from `csfix-local`. It has never booted a phone. |
| UEFI firmware | **Use [yecw/uefi-kebab](https://github.com/yecw/uefi-kebab)** (Mu-Silicium `kebabPkg`: 70 MiB FD, a 3 MiB FV plus the payload region at `0x300000`) | It matches the fork's working images (74,199,040 bytes, payload spliced into the FD at `0x300000`). UniXNU's official record of yecw's kebab work (`docs/.vitepress/device-records/kebab-yecw.toml` in UniXNU/UniXNU) confirms the layout. It also confirms two requirements:<br>- the SEC-stage watchdog write must be removed;<br>- **the boot image must carry the phone's own live device tree.** Without it, ABL never hands over the framebuffer and the screen stays black.<br>[chizuki67889/UniXNU-kebab](https://github.com/chizuki67889/UniXNU-kebab) has the boot image header settings. |
| Fallback firmware | GFander/kebab-UEFI via `build-boot.sh firmware`; or Mu-Silicium plus UniXNU/DarwinBoot with `UniXNURamDiskDxe` (what oianmol booted, unpublished) | kebab-UEFI stops at a missing `onecrypto-bin_extdep` download, and its 26 KB DarwinBoot doesn't write `memSizeActual` where XNU 8796 reads it |
| Trust-cache bundle tool | [wh1stl3/UniXNU-nuwa](https://github.com/wh1stl3/UniXNU-nuwa) `scripts/build-ios16-system-trust-bundle.py` | The fork used it to fix the dyld shared cache signature error. |
| Setup-skip tooling | `patches/xnu-8796-kebab/0410-kebab-add-measured-offline-setup-transactions.patch` and `scripts/tests/offline-setup/make-offline-plan.py` in the kebab repo | GFander's way past Setup, on the phone's own encrypted Data volume. |
| Reference only | [GFander/UniXNU-kebab](https://github.com/GFander/UniXNU-kebab) (inactive since Nov 5), [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU) docs | Background and contracts |

The fork's day-by-day log is your main guide. It's `docs/16K-BRING-UP-20261203.md` and `docs/CHECKPOINT-16K-t12keys0615-20261205.md` on `csfix-local`, and the sections below cite it by timestamp.

**Who to ask:** the fork doesn't accept issues, and the original author isn't answering. [GFander/UniXNU-kebab#17](https://github.com/GFander/UniXNU-kebab/issues/17) asks the same questions and has had no reply since 2026-11-11. Its author, oianmol, rebuilt GFander's 0609 tree on a second 8T (KB2001, 12 GB). The kernel booted and storage setup got partway, then stopped at `cryptex1 sniff: ignition failed: 8` (no shared cache). That's the wall the yecw fork got past. Your useful contact is oianmol, in that thread. This plan fills in what neither the fork nor the issue wrote down, using the kernel patch code (section 5.3).

---

## Phase 1: Prepare the phone (Linux PC, ~1 hour)

**Done 2026-12-06, except step 4.** Measured on your phone:

| Check | Result |
|---|---|
| Bootloader | `unlocked: yes`. Android's `locked`/`green` values are spoofed by the ROM. |
| Active slot | `a` (Nameless AOSP 14). Slot `b` is free for the iOS boot image. |
| userdata size | `0x381D3DB000` = **241,008,750,592 bytes** (58,840,027 × 4 KiB). **Identical to GFander's unit**, so his container size (`docs/STORAGE-PLAN.md`) applies byte for byte. |
| boot_b / recovery_a | 96 MiB (`0x6000000`) / 100 MiB |
| `fastboot boot` | Works for a normal recovery image: OrangeFox ran from RAM without being flashed, which gave a root shell. |
| Backups | `backup-kebab-20261206/`: 25 partitions (541 MB) plus the live device tree. All 25 SHA-256 hashes match between phone and PC (`SHA256SUMS`). |
| Live device tree | `kebab-live-recovery.dtb` (787,199 bytes, valid `d00dfeed` header), with `/reserved-memory/cont_splash_region@9c000000`. It was captured under OrangeFox, not Android. If the firmware needs Android's own tree, it's inside the `boot_a.img` backup. |

`backup-kebab-*/` is now in `.gitignore`, because the backups hold the phone's IMEI and calibration data. Copy the folder somewhere off this PC too.

**Still to do:** step 4. Download the Nameless AOSP ROM zip, and on Windows, the MSM Download Tool for KB2000.

1. **Confirm the bootloader is really unlocked.** Android reports `locked` and `green`, but a custom ROM can't run on a locked 8T, so those values are spoofed.
   ```bash
   ./adb reboot bootloader
   ./fastboot getvar unlocked
   ```
2. **Record the exact userdata size.** You need it byte-for-byte in Phase 3. Expect about 241 GB (GFander's 256 GB unit had 241,008,750,592 bytes).
   ```bash
   ./fastboot getvar partition-size:userdata
   ```
3. **Back up the partitions you can't get back.** Nothing in this plan writes to them, but a wrong command or an unbrick tool could. Boot OrangeFox (`rom/OrangeFox-R12.0-OPKONA-V34.img`, installed per OrangeFox's kebab instructions), use its backup or `dd`, and copy the results off the phone:
   - `persist`, `modemst1`, `modemst2`, `fsg`, `fsc` (calibration and IMEI data unique to this phone)
   - `boot_a`, `boot_b`, `dtbo_a`, `dtbo_b`, `vbmeta_a`, `vbmeta_b` (to return to Android)
   - **the live device tree** from the recovery shell. The firmware's boot image needs it (section 0). The 8T's framebuffer node is `cont_splash_region@9c000000`; check it's in the file. You can read this file as root in recovery, but not from normal Android.
     ```bash
     adb pull /sys/firmware/fdt kebab-live.dtb
     ```
4. **Keep a way back to Android:** the Nameless ROM zip (and its `vbmeta.img`). As a last resort for a hard brick, the OnePlus MSM Download Tool for KB2000 (Windows, EDL mode) restores stock ColorOS.
5. **Don't use the files in `rom/` except OrangeFox.** The LineageOS zip, `payload.bin`, `output/boot.img` and `magisk_patched.img` are for a Sony Xperia 10 II.

---

## Phase 2: Set up the Mac Studio (half a day)

The Mac can run entirely over SSH (`ssh studio`, user `uclab`). It only builds. The phone stays on the Linux PC, which does all flashing and USB log capture. Copy finished images back with `rsync`.

**State of the Mac on 2026-12-06** (`ssh studio`: key login works, `192.168.1.99`):

| Item | Found | Needed |
|---|---|---|
| Hardware | Apple M5 Max, 18 cores, 128 GB RAM | Plenty |
| macOS | 27.2 | Fine for the fork's script. GFander's original recipe (Xcode 15.4, KDK 13.5) would need an older macOS VM. |
| Xcode | **Xcode 27.2 (27B52)**, iPhoneOS 27.2 SDK, Apple clang 21.0.0. License accepted, first launch done. A test compile for iPhone arm64 works. | `xcode-select` still points at Command Line Tools, so `~/kebab/env.sh` sets `DEVELOPER_DIR` to Xcode instead. Run `sudo xcode-select -s /Applications/Xcode.app` to make that system-wide. |
| Repos | **Cloned 2026-12-06 into `~/kebab`:** UniXNU-kebab `csfix-local` @ `0fe8c72` (475 patches, 5 compat patches, submodules KebabCPU and KebabEarlyConsole), UniXNU-kebab-ios16 @ `15cd6d4`, uefi-kebab @ `8fee73a`, kebab-UEFI @ `5d7942b`, UniXNU-nuwa @ `45d60ee`, UniXNU @ `f383c9f` | About 350 MB; 164 GB still free |
| Free disk | **186 GB** after you cleared space (was 45 GB) | About 50 GB at peak. Done. |
| Build tools | **Installed 2026-12-06:** Homebrew LLVM 23.1.6 (keg-only), mtools, NASM 3.02, CMake 4.5.1, Ninja 1.13.2. A venv at `~/kebab/.venv` with Python 3.15.2 and `lzfse` 0.4.2. Already there: `unifdef`, `tmux`, `git`. | Run `. ~/kebab/env.sh` before building. It puts the venv and Homebrew LLVM first on `PATH` without touching `~/.zshrc`. The kernel build itself uses Xcode's clang through `xcrun`, so Homebrew's `clang` being first on `PATH` shouldn't affect it. |
| Power | `sleep 0`, `womp 1` (good); `autorestart 0` | `autorestart 1` if you want it back after a power cut |
| FileVault | On | After an unplanned reboot, someone must unlock it at the Mac |
| Access | `~/Downloads` readable over SSH; up 37 days; `uclab` also logged in at the console | It looks like a shared lab machine, so check before installing or deleting things |

The Linux PC can take over the steps that don't need macOS, which also saves Mac disk space:
- fetching sources;
- extracting the donor kernelcache;
- the Mu-Silicium firmware build;
- packing the payload and assembling the boot image.

Only these need the Mac:
- linking the kernel (Xcode);
- building the APFS userdata image (`diskutil`, `hdiutil`).

**Headless setup, once:**
- **Keep it reachable:**
  ```bash
  sudo pmset -a sleep 0 disksleep 0 womp 1 autorestart 1
  ```
  This turns off sleep, enables wake-on-network, and restarts it after a power cut. On 2026-12-06 it didn't answer at `192.168.1.201` at all (not even ARP), so it was off, asleep or on another address.
- **FileVault:** if it's on, an unplanned reboot stops at the unlock screen and SSH won't come back until someone types the password at the Mac. For planned restarts, use:
  ```bash
  sudo fdesetup authrestart
  ```
- **Work in `~/kebab`,** not `~/Desktop`, `~/Documents` or `~/Downloads`. macOS privacy controls block SSH sessions from those folders unless Remote Login has Full Disk Access.
- **Xcode:** installing it needs an Apple ID download (the `xcodes` CLI works over SSH; type the Apple ID yourself). Then run:
  ```bash
  sudo xcodebuild -license accept
  ```
  ```bash
  sudo xcodebuild -runFirstLaunch
  ```
  ```bash
  sudo xcode-select -s /Applications/Xcode.app
  ```
- **Long jobs:** run builds inside `tmux` with `caffeinate -dims`, so a dropped SSH session doesn't kill a build.
- **Phase 3 disk work:** `hdiutil` and `diskutil apfs` are command-line tools and work over SSH. Writing the root-owned SystemOS file into Preboot needs `sudo`.
- **If you need macOS 13.5 for the fallback recipe:** [tart](https://github.com/cirruslabs/tart) runs macOS VMs headless on Apple Silicon.
- **For anything that insists on a GUI prompt,** enable Screen Sharing and tunnel it:
  ```bash
  ssh -L 5900:localhost:5900 studio
  ```

1. **Install the toolchain:**
   - Xcode with the iphoneos SDK, then `xcode-select` it. oianmol built GFander's original recipe with Xcode 15.4 and KDK 13.5 (22G74). If the fork's script fails on your current Xcode, that pair is known to work, in a macOS 13.5 VM if needed.
   - Homebrew tools and `lzfse`: **done** (see the state table above).
   - The fork's kernel script (`scripts/build-xnu-16k-kebab.sh`) builds Apple's headers from public sources and carries 5 compatibility patches for newer compilers, so you don't need the macOS 13.5 KDK that GFander pinned.
2. **Clone everything side by side** (**done**, see the state table):
   ```bash
   mkdir ~/kebab && cd ~/kebab
   git clone --recurse-submodules -b csfix-local https://github.com/yecw/UniXNU-kebab.git
   git clone https://github.com/yecw/UniXNU-kebab-ios16.git
   git clone https://github.com/yecw/uefi-kebab.git
   git clone https://github.com/GFander/kebab-UEFI.git
   git clone https://github.com/wh1stl3/UniXNU-nuwa.git
   git clone https://github.com/UniXNU/UniXNU.git
   ```
3. **Merge the build recipe into the fork branch** (**done 2026-12-06** on the Mac, branch `build-ios16` from `csfix-local` @ `0fe8c72`, not committed). Copied from UniXNU-kebab-ios16:
   - `BUILDING.md` and `feeds.toml` (which adds the libplatform, libdispatch and AvailabilityVersions pins);
   - `firmware/bootshim/`;
   - these scripts: `assemble-bootimg.py`, `build-boot.sh`, `build-bootshim.sh`, `build-darwinboot.sh`, `build-firehose.sh` (gitignored in the fork), `build-firmware.sh`, `check-loader.py`, `extract-donor-kernelcache.py`, `fetch-refer.sh`, `firmware-inputs.json`, `pack-fat-payload.py`, `prepare-firmware.sh`, `test-boot-image.py`.

   The fork's own `build-xnu-16k-kebab.sh`, `make-kebab-adt.py` and all patches are unchanged. `fetch-refer.sh` cloned all four sources at their pinned commits (xnu `1b191cb`).

   The steps as originally planned:
   - Copy the new scripts from `UniXNU-kebab-ios16/scripts/` (`build-boot.sh`, `fetch-refer.sh`, `extract-donor-kernelcache.py`, `pack-fat-payload.py`, `assemble-bootimg.py`, `check-loader.py`, `prepare-firmware.sh`, `build-bootshim.sh`, `firmware/bootshim/`) and its `feeds.toml` into a new branch of `UniXNU-kebab`.
   - Keep `csfix-local`'s own `patches/xnu-8796-kebab/`, `scripts/build-xnu-16k-kebab.sh` and `scripts/make-kebab-adt.py`. They carry the 0486/0489 page-table fixes and `display-scale=3`. Only `csfix-local`'s kernel script sets the large-memory flag; the copy in `UniXNU-kebab-ios16` doesn't.
4. **Download the donor IPSW** (**done 2026-12-06**). It's at `~/kebab/ipsw/iPhone10,3,iPhone10,6_16.7.16_20H392_Restore.ipsw` on the Mac.
   - **Verified:** 6,171,035,648 bytes, SHA-256 `ece1194f7e233e9109c5790a8d23a4564a10a254e15ec5b09978a343265568fb`. Both match ipsw.me's published values and Apple's `Content-Length`.
   - **Contents:** its `BuildManifest.plist` says 16.7.16 / 20H392. The d22ap Erase identity lists:

     | Component | File | Size |
     |---|---|---|
     | OS | `087-86698-044.dmg` | 4,730,814,044 bytes |
     | Cryptex1,SystemOS | `087-86593-047.dmg` | 2,743,074,816 bytes |
     | StaticTrustCache | `Firmware/087-86698-044.dmg.trustcache` | |
     | Cryptex1,SystemTrustCache | `Firmware/087-86593-047.dmg.trustcache` | |
     | KernelCache | `kernelcache.release.iphone10b` | |
     | DeviceTree | `Firmware/all_flash/DeviceTree.d22ap.im4p` | |

   The URL, from `board.toml`:
   `https://updates.cdn-apple.com/2025FallFCS/fullrestores/122-77006/1158E502-D76D-4226-AA06-ED5E30CD1111/iPhone10,3,iPhone10,6_16.7.16_20H392_Restore.ipsw`

---

## Phase 3: Build the userdata image (1–2 days)

This replaces the entire userdata partition. The image is an APFS container sized exactly to your partition, with the original iOS System volume and a Preboot volume. Data is **not** created here; the phone creates it in Phase 5.

1. From the IPSW, extract the `OS` disk image and the `Cryptex1,SystemOS` disk image. `scripts/prepare-apfs-inputs.py` in the kebab repo prepares host files from the IPSW without touching a device; start there. Expected sizes: OS 5,635,047,424 bytes and SystemOS 2,743,074,816 bytes (`docs/STORAGE-PLAN.md`).
2. Clone the OS container into a raw file **exactly** the size from Phase 1. Grow the container to fill it:
   ```bash
   diskutil apfs resizeContainer <disk> 0
   ```
   The fork learned this the hard way: a 5.6 GB container on the full partition fails root mount (`apfs: unable to root from devvp: 2`). See the log entry 2026-12-03 01:15.
3. Add a **Preboot** volume (role B). Copy the raw SystemOS image to `/private/preboot/.hios-systemos-v1.apfs` with mode 0600, owner root:wheel and one link. Its SHA-256 must start `9cd738f3`. See the log entry 2026-12-03 02:50.
4. **Don't add a Data volume on the Mac.** `diskutil apfs addVolume -role D -groupWith` fails on this container (error -69624), and the kernel's on-device formatter creates an encrypted Data volume instead.
5. **Check the volume UUIDs.** The patches pin the container UUID `0E25F331-6279-458A-9CFE-F39598DA17AA` and the System UUID `DADD93F8-DBBF-4B17-A1DF-0F11E64172F7`. Both come from the IPSW, so a clone of its OS container keeps them. Check with `diskutil apfs list`. Your new Preboot volume gets a random UUID. oianmol had to put their own Data and Preboot UUIDs into `KebabVolumeLookup.cpp` and `kebab_apfs_probe.c`. I didn't find GFander's Preboot UUID (`EF45F98E…`) in the current patch files, but after applying the patches, grep the XNU tree for `EF45F98E` and `4C56203C` (GFander's Data UUID) and replace any hits.
6. Convert to Android sparse format for flashing. `img2simg` is in Android's tools (Homebrew `android-platform-tools` or AOSP `simg2img`/`img2simg` builds).
   ```bash
   img2simg userdata.raw userdata.sparse.img
   ```

**Progress, 2026-12-06** (`tools/kebab-userdata.py`, records in `build-records/userdata-*.json` and `apfs-inputs.json`):
- **Inputs:** the fork's `prepare-apfs-inputs.py` wrote `~/kebab/work/apfs/inputs/`. OS is 5,635,047,424 bytes (`0c638c90…`, container `0e25f331…`), and SystemOS is 2,743,074,816 bytes with SHA-256 `9cd738f3…`, exactly what `kebab_cryptex_stage.h` pins. Container and volume features are `0/0/2`, the same as the fork's.
- **Image:** `~/kebab/work/apfs/userdata.work.raw`, a sparse 241,008,750,592-byte file (5.3 GB allocated) with the OS container at offset 0 and no GPT. `diskutil apfs resizeContainer disk9 0` grew it to the full size, and fsck passed. The IPSW's System volume is named `SydneyUpdate20H392.D22D221OS`.
- **Slots matter.** `KebabVolumeLookup.cpp` requires the phone-made Data to be `disk1s2`, while the fork's Preboot was `disk1s3` (dev 1/4, `docs/standardization-run-20261029/RUN.md`). The phone's `newfs_apfs -A` takes the first free slot. So the tool adds a placeholder volume (s2), adds Preboot (APFSX, role B, s3), and deletes the placeholder. The result is s1 System `DADD93F8…`, s2 free, and s3 Preboot **`0E972CAD-7F22-48C0-A452-553486BFC5BF`**. macOS 27.2 kept the fork's features: System `0x12/0/8` unchanged, and Preboot `2/0/8`, which matches the fork's 14.6.1-made volumes.
- **Kernel:** it pinned the fork's Preboot UUID `415E540F-ABCF-4E22-A9B6-67D66E455B97` in patches 0191, 0192 and 0256 (5 places). These are replaced with ours (`local-changes/preboot-uuid.diff`), and kernel run 3 is rebuilding. The run-2 kernel and prelink are kept as `*.run2`.
- **Host-staged Preboot content is only the SystemOS file.** The kernel creates everything else itself on the phone: `Cryptexes/`, the boot-firmware tree under the owner namespace, and the proof and nonce files.
- **SystemOS staged** (`sudo kebab-userdata.py stage`, run by the user). Read back from a fresh read-only mount, `/.hios-systemos-v1.apfs` on Preboot is a regular file of 2,743,074,816 bytes with uid 0, gid 0, 1 link, mode 0600, flags 0, no xattrs and SHA-256 `9cd738f3…`. It's the only entry in Preboot's root.
- **fsck:** `diskutil verifyVolume disk9` passed for the container, System and Preboot. The image is detached, with 8,053,948,416 bytes allocated.
- **Sparse image: `~/kebab/work/apfs/userdata.sparse.img`**, 7,986,845,500 bytes, SHA-256 `da7d7ab8883ee8b073c1bcc2adc67d35e47d74a91a1db42fe3a475e71d9b6c7c`, made by the fork's `export-apfs-sparse.py`. It has 490 chunks (RAW plus zero FILL, no DONT_CARE) covering all 241,008,750,592 bytes, so all 233 GB of free space is written as zeros. Every allocated byte was compared with the source. The final superblocks are container xid 265, System xid 255 (untouched) and Preboot xid 265. A stale `KebabSlot2` superblock sits in freed space; nothing references it.
- **Kernel run 3** (patches with our Preboot UUID): `kernel.macho` `35b9f31c…`, `prelink.bin` `987634c6…`. All prelink checks passed. It has the new UUID twice and the old one nowhere. The layout matches run 2, so `_kebab_console_muted` is still at `0xfffffe0006d92400`.
- **`tools/kebab-unmute.py`** replaces the hard-coded `--unmute` address. It finds `_kebab_console_muted` with `llvm-nm`, checks that the kernel and prelink have the same entry point, and flips 1 → 0. On run 2 it gave the same 1-byte change as probe 2.
- **Phase 3 done 2026-12-06.** The phone reports `partition-size:userdata 0x381D3DB000` (equal to the image), `max-download-size 805306368`, unlocked, slot b. `out/userdata.sparse.img` on the PC has SHA-256 `da7d7ab8…`, the same as on the Mac.
- **Phase 5 boot 0 image ready, not flashed:** `out/kebab-p5boot0.img` (SHA-256 `1e50a5af…`) has fw9, the 1 GiB-window ADT (`d0cf9f09…`), the trust bundle, kernel run 3 unmuted (`ba9122ae…`), and a 10 s menu. Args (160 bytes): `-v keepsyms=1 debug=0x14e cpus=8 kebabusb=1 kebabusb_early=1 kebab_pmgr_nub=1 kebab_pon_write=1 ufsmedia=1 ufsmedia_root=2 kebab_cs=15 kebab_qsee_utc=1796554814`. It leaves out touch, VRM and the setup-sequence settings, so it only reads. It checks the APFS root mount and how far userland gets before 5.3 row 1. Expected: root mounts from System `DADD93F8…`, then a stop at the keybag (`MKB_INIT`) or earlier.
- **Flashed 2026-12-06 19:03–19:07.** `boot_b` OKAY, and userdata 11/11 pieces sent and written OKAY in 225 s. **This ABL writes in a background thread.** Each `Writing` returns in 1 ms, and the next command waits for the write to finish. The last piece's 216.7 GiB zero FILL kept a `getvar` blocked for 20 minutes. All APFS data ends at 8,365,867,008 bytes (3.47%), before that FILL, so stopping it only leaves old bytes in free space. The phone restarted at 19:27:32 during the fill.
- **Boot 0 result: `panic: Failed to mount root device`** after `Still waiting for root device` on UUID `DADD93F8…`. The log has no UFS or IOMedia lines at all. **Cause: the args lacked `rd=ufsroot0`.** The UFS driver (`kebab_ufs_rootdev`, then `kebab_blockstorage_start` for `ufsmedia=1`) runs only when `IOFindBSDRoot` sees `rd=ufsroot0` (`IOKitBSDInit.cpp:778`). After that, `ufsmedia_root=2` hands over to the UUID root-matching. Every fork boot line has `rd=ufsroot0 ufsroot=userdata` (`docs/BRING-UP-STATE.md`).
  - **The USB console works now** (`kebabusb=1`): `1209:0001` → `/dev/ttyACM0`, log in `logs/p5boot0.log`. It starts a little after the framebuffer, so the very first lines appear only on screen.
  - All 8 CPUs came up (`8/8 CPUs initialized`).
  - **SPMI registered this time** (`bus registered; 3 scoped nubs`, `KebabPmicKeys`, `KebabVrm`, `KebabPon` matched). Power and volume up work; volume down is withheld (`PM8150 GPIO7 is not an enabled input with a pull-up`, and `kebab_keys_gpio_write=0`). GENI is still `contract rejected` (touch I2C); touch is off anyway.
  - **Panic recovery works:** writing `FASTBOOT\n` through `kebab-console.py --send-dir` made the kernel set the IMEM cookie (`read back 0x77665500 (MATCH)`) and reset into the bootloader.
- **Boot 0b:** the same image with `rd=ufsroot0 ufsroot=userdata` added (args 189 bytes). `out/kebab-p5boot0b.img`, SHA-256 `ca2c783b…`.
- **Boot 0b result (19:33): Qualcomm crash dump (`05c6:900e`).** The USB log (`logs/p5boot0b.log`) is identical to boot 0 up to the network interfaces, then cuts off mid-line 39 s after the console opened. It shows no panic. That's the point where `IOFindBSDRoot` now calls `kebab_ufs_rootdev` → `kebab_ufs_init`. The init maps UFSHCI and reads VER/CAP/HCE/HCS, then prints `KEBAB UFS: VER …`. Next it allocates contiguous DMA memory, prints `KEBAB UFS: DMA PA …`, and rings the doorbell. A hard reset with no panic means the bus or memory-protection hardware stopped the SoC.
  - `kebab_ufs.c` "reuses" the UFS link "left enabled, idle, with the link up" by the bootloader. **Firmware must retain its UFS clocks, PHY, power and identity/bypass IOMMU configuration.** Our Mu build doesn't load `UFSDxe` (commented out: "vendor driver hangs/asserts"). Neither does the fork's `uefi-kebab` (8fee73a), so the link is the one Qualcomm's XBL/ABL left up.
  - Candidates: (1) something in our firmware path gates the UFS clocks, so the first register read faults; (2) the registers are fine but the first DMA faults. Our kernel window is 1 GiB at `0xC0000000` (smoke 9 onward); the fork's was 8 GiB at `0x200000000`. Other differences from the fork's firmware: `SKIP_ALL` (skips every ExitBootServices callback), the watchdog write in Sec.c, and the DXE heap size.
  - The panel console draws each line synchronously, so the last screen lines show which step faulted (no `KEBAB UFS: VER` line means candidate 1).
- **Boot 0b retry (19:40), the same image: candidate 2.** The USB log (`logs/p5boot0b-retry.log`) and the user's screen photos both show `KEBAB UFS: VER 0x300 CAP 0x1587031f HCE 0x1 HCS 0x10f` (the controller is on and the link is up; the same values as the fork's notes) and `KEBAB UFS: DMA PA 0xc6494000 size 0x104000`. Two HID lines from another thread follow, then the crash dump. The registers are fine; the first DMA kills the SoC. The live DTB has no static reservation in `0xC0000000+`; the only fixed one above `0xA0000000` is `ramoops@0xB0000000`.
  - **Root cause:** an IOMMU domain is missing. The fork's `crypto-bearssl/ufs-audit.md`: "the vendor HALIOMMU domain had to be configured/attached before UFS DMA worked, even when registers appeared to indicate bypass". GFander's own firmware (`GFander/kebab-UEFI`, `SiliciumPkg/Library/BootManagerLib/BootManager.c`) does it in `XnuUfsIommuSetup`: "Leaving S2CR at TRANSLATE with a context bank whose stage-1 is disabled makes the first transfer fault (SError)". It locates the HALIOMMU protocol `54B6D3B4-5D33-4F91-8600-6C41D5DEB19A`, gets its ops, creates a domain (ops[0]), configures mode 0 (ops[8]), and attaches `\_SB_.UFS0` ARIDs 0x00 and 0x10 (ops[2]). It then reinitialises UFS with EDK2's UfsPassThru. **yecw's `uefi-kebab`, which our firmware follows, has none of this**, and it comments out Qualcomm's `UFSDxe`, the driver that would normally attach the domain. Our firmware does load `DALSYSDxe` (which knows `UFS0`) and `HALIOMMUDxe` (which contains the protocol GUID).
  - **Fix, firmware 10:** `tools/patch-darwinboot-ufs-iommu.py` adds the same five calls to DarwinBoot just before ExitBootServices and prints their raw results as `HANDOFF ufs-iommu locate … ops … create … mode0 … arid00 … arid10 …` (`0xDEAD` = step not reached). Diff: `local-changes/darwinboot-ufs-iommu-and-handoff.diff`. `SKIP_ALL` keeps HALIOMMU's ExitBootServices handler from undoing the attach. The link is already up from XBL/ABL, so the UFS reinitialisation isn't copied. GFander also sets `EnableUfsIOC = 0` where yecw's has 1; that isn't changed yet.
  - **Boot 0c:** fw10 (`SILICIUM_UEFI-fw10.fd`, `e8855d1a…`) + boot 0b's payload (kernel run 3 unmuted, same args). `out/kebab-p5boot0c.img`, SHA-256 `1961796f…`.
- **Boot 0c result (19:49): the IOMMU fix works.** There was no crash dump. `KEBAB UFS: VER 0x300 … HCS 0x10f`, then `DMA PA 0xc6394000`, then the first command completed over DMA with `ocs 0x0`. But TEST UNIT READY came back as `upiu 0x21 response 0x1 status 0x2` (CHECK CONDITION with the UPIU Response byte at 01h, Target Failure), followed by `panic: IOFindBSDRoot: KEBAB UFS root ufsroot0 unavailable: 5` (`logs/p5boot0c.log`). `ufs_scsi` latches any nonzero Response byte as fatal (`ufs_fail`), so the driver's own "first command after the bootloader may report a unit attention" retry never runs. GFander's firmware re-initialised UFS through UfsPassThru/ScsiDisk before hand-off, which consumed that condition. Ours doesn't touch UFS. Linux ufshcd ignores the Response byte; only the SCSI status and sense data count.
  - **Fix: compat patch `scripts/xnu-16k-compat/0006-kebab-ufs-tur-check-condition.patch`** (`tools/patch-kebab-ufs-tur.py`, copy in `local-changes/`). (1) Response 01h + CHECK CONDITION is a normal SCSI result and isn't latched. (2) Every CHECK CONDITION prints `KEBAB UFS: sense format … key … asc … ascq …`. (3) TEST UNIT READY is retried up to 20 times, 100 ms apart, on UNIT ATTENTION (6) or NOT READY (2). Kernel run 4 is building; run 3 is kept as `*.run3`.
  - FASTBOOT over the panic console worked again.
- **Boot 0d:** kernel run 4 (`kernel.macho` `42834a96…`, `prelink.bin` `fdd92734…`, all prelink checks pass), unmuted (`2797d50e…`), boot 0b's args, fw10. `out/kebab-p5boot0d.img`, SHA-256 `f640b67c…`.
- **Boot 0d result (20:02):** patch 0006 worked as designed. The CHECK CONDITION is no longer fatal, and the sense data is `format 0x70 key 0x2 asc 0x04 ascq 0x02`, 20 times in a row, then `TEST UNIT READY still not ready after 20 tries` and the same root panic (`logs/p5boot0d.log`). **2/04/02 is NOT READY, LOGICAL UNIT NOT READY, INITIALIZING COMMAND REQUIRED.** This is what a UFS LU reports while the device is in UFS-Sleep or PowerDown, where XBL/ABL leave it at ExitBootServices. It's not a unit attention.
  - **Fix: compat patch `0007-kebab-ufs-wake-device.patch`** (`tools/patch-kebab-ufs-wake.py`, copy in `local-changes/`). `ufs_scsi` remembers the last sense, and the first 2/04/02 sends START STOP UNIT with POWER CONDITION = Active (CDB `1b 00 00 00 10 00`) to the UFS Device well-known LU, UPIU LUN `0xD0`. That's what Linux `ufshcd_set_dev_pwr_mode(UFS_ACTIVE_PWR_MODE)` does. It tries up to 4 times, so a unit attention on the W-LUN gets consumed, logs `KEBAB UFS: START STOP UNIT (power condition active) to the device W-LUN: <error>`, then tests again. Kernel run 5 is building; run 4 is kept as `*.run4`.
- **Boot 0e:** kernel run 5 (`kernel.macho` `40c48d87…`, `prelink.bin` `1e1df518…`, one page larger, all prelink checks pass), unmuted (`8204c4ea…`), boot 0b's args, fw10. `out/kebab-p5boot0e.img`, SHA-256 `3e76a824…`.
- **Boot 0e result (20:18): root mounted, launchd running.** (`logs/p5boot0e.log`)
  - **Storage:** `START STOP UNIT (power condition active) to the device W-LUN: 0` → `"userdata" on LUN 0: first block 0x2c7420, 229843 MiB, read-only` → `block0 … nxsb 4e585342 bs 4096 blocks 58840027` → `KEBAB BLOCK: block storage up` → `UFS provider ready; selecting APFS volume through root-matching`.
  - **APFS:** `nx_mount … checkpoint search: largest xid 265, best xid 265`, our image exactly as exported, so the interrupted zero-fill did no harm. Then `Got boot device = …/AppleAPFSContainer/SydneyUpdate20H392.D22D221OS@1`, `BSD root: disk1s1, major 1, minor 2`, and the System volume mounted (`vol-uuid: DADD93F8…`). `root volume is not sealed (error 80); continuing` is the fork's known development path. No `system-volume-auth-blob` in the ADT and `Need authenticator (81)` both come before it and are expected.
  - **Userland:** `load_init_program` → `/sbin/launchd` exec'd (`KEBAB CS … platform=1`), pid 1 → `Darwin Ignition Sequence Version 1.0.0` → `libignition: ignition level 0x5`. Then nothing more on USB. The phone stays up (console still enumerated, no panic). AppleImage4 is waiting on `IOAESAccelerator`, which is expected before the NativeAES/keymaster setup rows. libignition's cryptex stage needs `kebab_cryptex_media=1 kebab_owner_dsc=1` and the rest of the pinned set.
  - **Phase 5 boot 0 is done.** The required pieces beyond the fork's plan are firmware 10 (UFS IOMMU domain), compat patches 0006 + 0007 (UFS CHECK CONDITION and device wake-up), and `rd=ufsroot0`.
- **Setup row 1 image:** boot 0e's args + `kebab_apfs_probe=2 ufsrw=1` (216 bytes). `out/kebab-p5setup1.img`, SHA-256 `f8476e3c…`. Not flashed. This is the first boot that writes to userdata: a 65,559-byte proof file `/private/preboot/.hios-apfs-proof-v1` on Preboot. Root stays read-only.
- **Setup row 1 result (20:26): PASS.** (`logs/p5setup1.log`) UFS came up `read-write`. `KEBAB APFS PROBE: target uuid=0E972CAD… path=/dev/disk1s3 dev=1/3 … System=1/2` (our Preboot UUID patch works), then `mounted dev=1/3 readonly=0 System-readonly=1 identity=PASS`, `KEBAB APFS PROOF: write/read bytes=65559 sha256=3f2f47b4… PASS`, and `durable flush filesystem=0 UFS=0`. **Writes through the kebab UFS driver work.** The boot then stops in libignition like boot 0e. The `no static trust cache at /System/Library/Caches/com.apple.kernelcaches/static.trustcache` line appears in every boot (a fallback path; the payload's trust-cache bundle is loaded later).
- **Setup row 2 image:** base args with a fresh `kebab_qsee_utc` + `kebab_apfs_probe=4 kebab_nonce_root=1 kebab_keymaster_version=1 kebab_qsee_time=1 ufsrw=1` (279 bytes). `out/kebab-p5setup2.img`, SHA-256 `4cd36d44…`. Mode 4 asks the phone's QSEE keymaster for a storage-wrapped nonce root, then writes the opaque 4 KiB record `/private/preboot/.hios-nonce-root-v1` (`O_EXCL`, so this row can only succeed once). Expect `KEBAB NONCE ROOT: exclusive write/read record PASS (0)`.
- **Setup row 2 result (20:30): FAIL before anything was written.** `KEBAB APFS PROOF: reboot-read bytes=65559 sha256=3f2f47b4… PASS` (row 1's proof survived the reboot), then `panic: kebab APFS probe failed: 5`, with no QSEE lines at all (`logs/p5setup2.log`). `qsee_probe_locked` returns silently unless `kebab_qsee_probe=1` (`bsd/kern/kebab_qsee_probe.c:799`). The nonce witness is produced inside `qsee_storage_probe`, which also returns early unless `kebab_wrapped_key_probe=1`. EIO comes before the `O_EXCL` open, so no record exists and the row can be rerun.
- **Setup row 2b image:** row 2 + `kebab_qsee_probe=1 kebab_wrapped_key_probe=1` (all four QSEE switches, as in the pinned set; args 324 bytes). `out/kebab-p5setup2b.img`, SHA-256 `5020a442…`.
- **Setup row 2b result (20:34): PASS.** (`logs/p5setup2b.log`) The proof re-read passes. QSEE capabilities are all available, then bridge enable/create, `QSEE TIME: register status=0` with the host UTC anchor, `app=keymaster64 … found`, `keymaster reply … protocol=4.1 app=4.558`, `HiOS configure … OS_VERSION=160716 … VENDOR_PATCHLEVEL=20241005`, `key generation route=storage wrapped`, `QSEE TIME: served listener=0xb cmd=0x302` (the time listener served mid-generate), storage generate (192 bytes), export/derive twice, `hardware-wrapped repeated derivation PASS`, `NONCE ROOT: generated consistency witness PASS`, `NONCE ROOT: exclusive write/read record PASS (0)`, and `durable flush … 0`. This matches oianmol's issue #17 notes. `/private/preboot/.hios-nonce-root-v1` now exists, and it can't be recreated (`O_EXCL`).
- **Setup row 3 image:** base + fresh UTC + `kebab_apfs_probe=5 kebab_nonce_root=2` + the four QSEE switches, without `ufsrw` (read mode; 316 bytes). `out/kebab-p5setup3.img`, SHA-256 `02d683ca…`. Expect `KEBAB NONCE ROOT: reboot restore record PASS (0)`. `kebab_hardware_nonce=1` (NativeAES publish on restore, `kebab_qsee_nonce_record_locked`) is left out; it has to be absent in the pinned set.
- **Setup row 3 result (20:38): PASS.** (`logs/p5setup3.log`) Preboot was mounted read-only (`readonly=1`) and the proof re-read passed. Then keymaster 4.1 → `NONCE ROOT: restoring opaque keyblob; generation skipped` → storage derive ×2 → `hardware-wrapped repeated derivation PASS` → `NONCE ROOT: restored consistency witness PASS` → **`NONCE ROOT: reboot restore record PASS (0)`**. The nonce root survives a cold boot.
- **Row 4 is different from what the table said.** Mode 6 calls `kebab_cryptex_prepare_directories` (`bsd/dev/kebab_cryptex_media.c`), which does nothing unless **`kebab_cryptex_dirs=1`** (and `ufsrw=1`). It creates `/private/preboot/Cryptexes` and `/private/preboot/Cryptexes/OS` with `kcm_mkdir_fixed`. It neither stages nor checks SystemOS; `kebab_cryptex_media=1` verifies that file (size, root:wheel 0600, 1 link, full SHA-256) whenever it runs. `kebab_cryptex_dirs` belongs only to this row and must be absent in the pinned set. Mode 6 must not set `kebab_nonce_root`, so the QSEE switches are left out.
- **Setup row 4 image:** base + fresh UTC + `kebab_apfs_probe=6 kebab_cryptex_dirs=1 ufsrw=1` (237 bytes). `out/kebab-p5setup4.img`, SHA-256 `4f7d1bf7…`. Expect `KEBAB CRYPTEX: fixed mount directories PASS (0)`.
- **Setup row 4 result (20:41): PASS.** `KEBAB CRYPTEX: fixed mount directories PASS (0)`, flush 0/0, then libignition as usual (`logs/p5setup4.log`).
- **Setup row 5 image:** base + fresh UTC + `kebab_apfs_probe=7 kebab_boot_firmware=1 ufsrw=1` (238 bytes). `out/kebab-p5setup5.img`, SHA-256 `6b6c298a…`. `kebab_boot_firmware_impl.h` requires `ufsrw=1`, `kebab_boot_firmware=1` (not the pinned set's 2) and probe 7, and refuses (EPERM) if any of `rootrw`, `kebab_owner_fast`, `kebab_install`, `kebab_owner_startup/dsc/os`, `kebab_cryptex_media` or `kebab_nonce_root` is set. It copies the 30-entry, 4,522,225-byte firmware tree from System `/usr/standalone/firmware/…` to `/private/preboot/A31D1ACA…` (our owner namespace), re-reads the proof, then **panics on purpose**: `KEBAB OWNER FW: maintenance durable, original proof/nonce preserved; no userland started`.
- **Setup row 5 result (20:45): PASS.** `KEBAB OWNER FW: provision PASS (0), nodes=30 bytes=4522225 nonce-record-preserved=1`, the proof re-read passed, flush 0/0, then the deliberate panic (`logs/p5setup5.log`).
- **Rows 6–8b settings, from `kdr_policy` (`bsd/kern/kebab_data_root_policy.h`):** it requires `kebab_data_root` = row mode, `kebab_apfs_probe` = 8/9 (or `kebab_file_keys_test`+8 for tests 7/8), `ufsrw` = 1 only for mode 1 or key tests 2/4/6/7, and all four QSEE switches = 1. It refuses (EPERM) any of `rootrw`, the owner flags, `kebab_install`, `kebab_dsc(_map)`, `kebab_cryptex_media`, `kebab_nonce_root`, `kebab_hardware_nonce`, `kebab_boot_firmware`, `kebab_driver_test` or `kebab_aes_key_probe`. `kebab_cpx_xts` must be 1 only for key tests 5/6, `kebab_aks_fs/fv` only for 5/8, and key tests need mode 2.
- **Setup row 6 image:** base + fresh UTC + `kebab_apfs_probe=8 kebab_data_root=1` + the four QSEE switches + `ufsrw=1` (323 bytes). `out/kebab-p5setup6.img`, SHA-256 `18e643be…`. Success is a deliberate panic: `KEBAB DATA ROOT: independent opaque record durable; no Data mount/userland started`.
- **Setup row 6 result (20:49): PASS.** `DATA ROOT: generic QSEE probe deferred until fixed-file client is ready`, then the probe ran with keymaster 4.1 → storage generate (192 bytes) → `repeated derivation PASS` → `DATA ROOT: generated independent hardware consistency witness PASS` → `independent opaque blob differs from nonce record PASS` → `original nonce record preserved=1` → `exclusive write/read PASS (0)` → flush 0/0 → the deliberate panic (`logs/p5setup6.log`).
- **Setup row 7 image:** base + fresh UTC + `kebab_apfs_probe=9 kebab_data_root=2` + the four QSEE switches, `ufsrw` off (315 bytes). `out/kebab-p5setup7.img`. Success is a deliberate panic: `KEBAB DATA ROOT: cold hardware restore verified; no Data mount/userland started`.
- **Setup row 7 result (20:54): PASS.** Preboot `readonly=1` → `DATA ROOT: restoring opaque keyblob; generation skipped` → `repeated derivation PASS` → `restored hardware consistency witness PASS` → `original nonce record preserved=1` → `DATA ROOT: cold restore PASS (0)` → the deliberate panic (`logs/p5setup7.log`).
- **Setup row 8a image:** base + fresh UTC + `kebab_apfs_probe=15 kebab_data_root=2 kebab_file_keys_test=7` + the four QSEE switches + `ufsrw=1` (`kdr_policy`: test 7 → probe 15, writable). `out/kebab-p5setup8a.img`. Mode 15 restores the Data root, commits the file keys, runs the file/metadata/volume key self-tests, writes the C/D device class bag (`kdb_file(…, true)`), and re-reads the proof. Success is a deliberate panic: `KEBAB DEVICE BAG: C/D owner bag durable; real Data still pending`. It reads no proof from the optional key tests 2–6.
- **Setup row 8a result (20:57): PASS.** Data root cold restore PASS → `FILE KEYS: native RFC3394/AES128-XTS public KAT PASS` → `METADATA KEYS: Root-backed numeric14 volume wrap/unwrap/tamper PASS (0)` → `VOLUME KEYS: Root/UUID-backed VEK32 envelope/tamper PASS (0)` → `DEVICE BAG: original nonce/Root records preserved=1` → `DEVICE BAG: exclusive durable readback PASS (0); C/D random independent keys, factory no-passcode` → `FILE KEYS: private context erased` → flush 0/0 → the deliberate panic (`logs/p5setup8a.log`). **Key tests 2–6 were not needed.**
- **Setup row 8b image:** base + fresh UTC + `kebab_apfs_probe=16 kebab_data_root=2 kebab_file_keys_test=8` + the four QSEE switches, `ufsrw` off (339 bytes). `out/kebab-p5setup8b.img`. Success is a deliberate panic: `KEBAB DEVICE BAG: C/D cold restore verified; real Data still pending` (`kebab_apfs_probe.c:276`).
- **Setup row 8b result (21:00): PASS.** Data root cold restore → the three key KATs/self-tests PASS → `DEVICE BAG: cold authenticated restore PASS (0)` → the deliberate panic (`logs/p5setup8b.log`). **Rows 1–8 are complete; Preboot holds the proof, nonce root, Data root, C/D bag, cryptex folders and boot-firmware tree.**
- **Setup row 9 image:** base + fresh UTC + the full pinned set with `kebab_apfs_tool=2` (568 bytes, under 608): `kebab_apfs_tool=2 ufsrw=1 rootrw=0 kebab_apfs_probe=17 kebab_data_root=2 kebab_file_keys_test=9 kebab_aks_fs=1 kebab_aks_fv=1 kebab_cpx_xts=1 kebab_owner_fast=1 kebab_owner_startup=1 kebab_owner_dsc=1 kebab_owner_os=1 kebab_dsc=1 kebab_dsc_map=1 kebab_cryptex_media=1 kebab_boot_firmware=2 kebab_qsee_probe=1 kebab_keymaster_version=1 kebab_wrapped_key_probe=1 kebab_qsee_time=1`. Touch/VRM args are still left out. `out/kebab-p5setup9.img`, SHA-256 `500f19ce…`. In place of launchd, pid 1 is Apple's signed `newfs_apfs -A -E -W -R d -e -v Data -w /dev/disk1` (`kebab_apfs_tool_impl.h`), gated by `kebab_lookup_apfs_empty_data_target` (exactly System + Preboot on `disk1`). Its exit is reported by `kebab_data_setup_finish`: `KEBAB DATA FORMAT: signed formatter exit=<n> UFS sync=<n> …`. **Recovery if it goes wrong:** reflash `out/userdata.sparse.img` and rerun rows 1–8; their `O_EXCL` records go away with Preboot.
- **Setup row 9 result (21:04): PASS — the Data volume exists.** (`logs/p5setup9.log`)
  - Pre-steps all passed: Data root restore, the C/D bag cold restore, `KEBAB AKS LIVE: original FS/FV resources published`, `KEBAB CRYPTEX MEDIA: DEVELOPMENT FAST header/RO identity PASS (0); full SHA skipped` (`kebab_owner_fast=1`), and **`KEBAB CRYPTEX: mounted fixed original SystemOS UUID/dev_t/RO PASS (0)`** (`disk3s1`, UUID `96096B28…`).
  - `KEBAB APFS TOOL: original formatter SHA/size/RO identity PASS (0)`. `DATA INVENTORY` showed exactly `disk1`, `disk1s1` (System) and `disk1s3` (Preboot). `DATA FORMAT: … exactly System/Preboot, no Data`, then `exec signed original newfs_apfs -A -E -W -R d -e -v Data -w /dev/disk1`.
  - **Shared cache:** `KEBAB DSC: 43 original CodeDirectory signatures installed`, `mapped 0xa2de8000 bytes at 0x180000000`, `OWNER DSC: actual mapping/RO identity PASS`.
  - newfs_apfs: `AKS new_media_key_wrapped_by_class succeeded` for tags 8 and 7, `wrote APFS/media keybag`, `wrote APFS/container keybag`, `made key for volume 61706673-7575-6964-0040-766F6C756D01` (the Data UUID `kebab_lookup_apfs_live_data` pins). Then `pid 1 exited … (signal 0, exit 0)` and `KEBAB DATA FORMAT: signed formatter exit=0 UFS sync=0`. The coredump attempt (`/private/var/cores` doesn't exist) and `panic: initproc failed to start … exit status 0` are XNU's normal response to pid 1 exiting. **This is the expected end of profile 2.**
- **Row 9b, a missing step: Data profile 4.** Profile 11 (template restore) calls `kdp_files(…, create = tool==4, …)`, which reads `/private/var/.hios-cp-c-v1` and `.hios-cp-d-v1` (protected classes C and D) on Data. Only profile 4 creates them (`kebab_data_files_impl.h`). Profile 4: cold read-only Data mount (`KEBAB DATA MOUNT: cold UUID61706673… /dev/disk1s2`), RW update keeping `MNT_CPROTECT`, write/read both files, sync. It ends in a deliberate panic: `KEBAB DATA FILES: original protected C/D write/read PASS (0); fsck/full regression still pending` (`kern_exec.c:7289`). Image: the pinned line with `kebab_apfs_tool=4` (568 bytes), `out/kebab-p5setup9b.img`, SHA-256 `0350b709…`.
- **The corrected order after row 9 is profile 4 → 11 → 12.** Optional: 3 (cold read-only Data mount only), 7 (read-only fsck), 8 (rewrap), 10 (refresh proofs), 13 (template cold-verify).
- **Setup row 9b result (21:11): PASS — Data mounts and protected I/O works.** (`logs/p5setup9b.log`) `KEBAB DATA MOUNT: cold UUID61706673… /dev/disk1s2 dev=1/2`. `handle_mount: disk1s2 … (encrypted; …)`. `mounted /private/var … readonly=1 System-readonly=1 identity=PASS`. `DATA CLASSES: … persistent factory C/D activated`. `DATA FILE: RW update … preserve-cprotect=1` → `original Data RW update error=0`. For each class: `class=3/4 … ciphertext-sha256=… differs from plaintext` and `write/read class=3/4 bytes=65559 original APFS protected IO … PASS`, then `fixed exclusive create … PASS (0)`, `durable filesystem=0 UFS=0`, `Preboot nonce/Root/device-bank preserved=1`, and the deliberate panic. One warning before the mount, `apfs_crypto_check_class_availabilty: AKS check_class failed with unexpected error = e00002d8`, didn't stop anything; watch it in later boots.
- **Setup row 10 image (profile 11, template restore):** the pinned line with `kebab_apfs_tool=11 ufsrw=1`. `out/kebab-p5setup10.img`. The 9,624 template entries are copied from the read-only System volume (`kdi_lookup(e->source, …, kcm_system)`, table in `bsd/dev/kebab_data_template_contract.h`); no extra file is needed. Progress prints every 256 entries. Success ends in a deliberate panic: `KEBAB DATA TEMPLATE: explicit restore PASS (0); original launchd not run`.
- **Setup row 10 result (21:15): PASS.** `KEBAB DATA TEMPLATE: restore PASS (0), entries=9624 bytes=511467595`, `final durable filesystem=0 UFS=0`, Preboot records preserved, then the deliberate panic (`logs/p5setup10.log`).
- **Setup row 11 (profile 12, first normal boot, 21:22): userland up.** Image `out/kebab-p5setup11.img` (`3a5a53c3…`, args 569 bytes). Log `logs/p5setup11.log`: 11k lines, 1.1 MB over about 30 minutes.
  - `KEBAB AES FAIRPLAY: … KAT PASS`, `KEBAB KEYBAG BOOT: authenticated no-passcode bootstrap result=0`, `KEBAB OWNER DSC: original launchd/dyld SHA and RO roots PASS`. The class A/B probes created and checked their files (lock/unlock events, locked reopen refused): `B PROBE: private file lifecycle PASS`, `A PROBE: private file lifecycle PASS`.
  - **`KEBAB DATA USERLAND: genuine encrypted Data mounted; … original launchd handoff`**, then `launchd … hello` and launchd boot tasks (fsck, mount-phase-1/2, data-protection, keybag …). **`MKB_INIT: System Keybag loaded`, `DONE MKB_INIT`**, `DONE EARLYBOOT SETUP`, and **`Early boot complete. Continuing system boot.`**
  - backboardd opens the framebuffer and creates 1125×2436 BGRA surfaces. **The user saw the Apple logo and progress bar**, with screen-console text flashing over it.
  - Problems: CommCenter crashes repeatedly (signal 11; there's no iPhone baseband, so this is expected). **lockdownd and installcoordinationd were killed with signal 9, reason 1/0x4 (jetsam, VM page shortage).** **SpringBoard (pid 26) was killed with signal 9, reason 20/0x1, "checkin with service: SpringBoard failed to send ping message, SpringBoard watchdog request…"** About 30 minutes in, the system is alive (hardware watchdog client beating, new processes exec'ing) with no SpringBoard.
  - **Likely cause: memory.** The win1g ADT gives iOS 1 GiB (`darwinboot-memory-size 0x3FE00000`, from smoke 9). An iPhone X has 3 GB, and the fork ran with GFander's 8 GiB window at `0x200000000`. The first thing to try is the original 8 GiB ADT (`kernel.macho.adt`, `c4cf61f0…`). Smoke 8 showed DarwinBoot hands off fine with it (`pa 0x200004000`, window `0x1FFE00000`); the kernel was muted then, so its behaviour with that window is unverified.
- **Row 11b: the same with the 8 GiB ADT (`kernel.macho.adt`), 21:54. The memory problem is gone; SpringBoard and Setup start.** (`out/kebab-p5setup11b.img` `433da22c…`, `logs/p5setup11b.log`, 19k lines over 40 min)
  - The kernel is fine above 4 GiB. UFS DMA is now at `0x208634000` and works (firmware 10's IOMMU domain covers it). The same userland milestones as row 11.
  - **No jetsam kills, and SpringBoard isn't killed.** Over the whole run the only exits were one CommCenter crash (signal 11) and one bluetoothd exit.
  - **SpringBoard draws** (its own surfaces, plus `CollectionsPoster` lock-screen/wallpaper surfaces at 1326×1326). **`com.apple.purplebuddy` (Setup, the "Hello" screen) is running** and writes its saved scene state.
  - backboardd presented about 726 frames, then turned the panel off itself (`KEBAB FB POWER: request=0 … completed pending swap 726 before off`). That's iOS's idle screen-off with no touch input. The power key is live in the HID driver, so pressing Power should wake it. **This is probably the fork's "Hello screen" state (Dec 4)**, but nobody has seen the screen yet.
  - **The 8 GiB window is now the default.** The win1g ADT was only a precaution from smoke 9.
- **Row 11c: row 11b + `-cf` (573 bytes).** `-cf` is the fork's GUI mode (`KebabFramebuffer.cpp`, `kern_exec.c`): backboardd gets `CA_DISABLE_FRAMEBUFFER_COMPRESSION=1` (uncompressed BGRA, "measured CPU-framebuffer mode"), the kernel's screen console hands the panel to the first validated full GUI frame (`KEBAB FB CONSOLE: normal-screen=0 usb-tee=1 panic-screen=1`), and the MobileGestalt cache tool (`kebab_bootdiag.c`) is allowed. `out/kebab-p5setup11c.img`, SHA-256 `bb42ed89…`.
- **Row 11c result (22:37): the same as 11b plus a clean hand-off.** (`logs/p5setup11c.log`) `KEBAB FB CONSOLE: normal-screen=0 usb-tee=1 panic-screen=1; validated full CPU frame takes GOP`. Setup (purplebuddy), SpringBoard and CollectionsPoster surfaces all come up; the only exits are one bluetoothd and one CommCenter. The display pattern is the same in 11b and 11c: on for the boot animation, a short off while SpringBoard takes over (5 swaps), on again (726 swaps in 11b, 249 in 11c), then backboardd turns the panel off (idle). This matches the fork's note: "screen goes black after the progress bar → press Power". **The phone is left running 11c overnight** (display off, USB capture still writing `logs/p5setup11c.log`). There's no charger driver in our kernel, so whether it charges over USB depends on the PMIC's own state.

**Phase 5 done 2026-12-06.** The one-time setup sequence that actually worked (all with `rd=ufsroot0`, fw10, kernel run 5 = compat patches 0006 + 0007, 8 GiB ADT for userland):
| Row | Boot settings beyond the base | Result |
|---|---|---|
| 1 | `kebab_apfs_probe=2 ufsrw=1` | Preboot proof written |
| 2b | `kebab_apfs_probe=4 kebab_nonce_root=1` + 4 QSEE switches + `ufsrw=1` | nonce root generated (keymaster 4.1) |
| 3 | `kebab_apfs_probe=5 kebab_nonce_root=2` + 4 QSEE | nonce root cold restore |
| 4 | `kebab_apfs_probe=6 kebab_cryptex_dirs=1 ufsrw=1` | cryptex mount folders |
| 5 | `kebab_apfs_probe=7 kebab_boot_firmware=1 ufsrw=1` | boot-firmware tree, 30 nodes (planned panic) |
| 6 | `kebab_apfs_probe=8 kebab_data_root=1` + 4 QSEE + `ufsrw=1` | Data root generated (planned panic) |
| 7 | `kebab_apfs_probe=9 kebab_data_root=2` + 4 QSEE | Data root cold restore (planned panic) |
| 8a | `kebab_apfs_probe=15 kebab_data_root=2 kebab_file_keys_test=7` + 4 QSEE + `ufsrw=1` | C/D device bag (planned panic) |
| 8b | `kebab_apfs_probe=16 kebab_data_root=2 kebab_file_keys_test=8` + 4 QSEE | C/D bag cold restore (planned panic) |
| 9 | pinned set, `kebab_apfs_tool=2` | newfs_apfs adds encrypted Data (init exit panic) |
| 9b | pinned set, `kebab_apfs_tool=4` | Data C/D proof files (planned panic) |
| 10 | pinned set, `kebab_apfs_tool=11` | 9,624-entry template restore (planned panic) |
| 11 | pinned set, `kebab_apfs_tool=12` (+ `-cf`, 8 GiB ADT) | normal boot: launchd, keybag, SpringBoard, Setup |

## Phase 6 status and next steps (2026-12-06 night)

- **Overnight 2026-12-06 → 07:** row 11c ran 12 hours without a panic or new crash (only on-demand daemons; pids reached 4961; 71k log lines). The display stayed off from about 22:45. The capture continues in `logs/p5setup11c-day2.log`.

- **Normal boot image: `out/kebab-p7cc1.img`** (kernel run 7 + touch + activation ADT + CommCenter disabled; Setup marked done in Data, see Phase 6 below). Fallbacks: `out/kebab-p6act1.img` (run 6, same ADT without the disabled-list property), `out/kebab-p6fast1.img` (no activation values), `out/kebab-p6touch1b.img` (run 5 + touch). **Never boot `out/kebab-p6apply1.img` again** (one-time plan). Recover with `FASTBOOT\n` on the USB console; it works from a running userland too.
- **To check first (needs a person):** press Power on the running phone. If the display comes back, it should show the Setup "Hello" screen. That's the fork's Dec 4 state.
- **Touch works (2026-12-07, owner approved the PMIC writes): `out/kebab-p6touch1b.img`** (`8290d5ce…`, `logs/p6touch1b.log`). It's 11c + `kebab_touch=1 kebab_touch_boot=1 kebab_touch_power=1 kebab_vrm_write=1`, 604 bytes. To fit under 608 it drops `-v`, `keepsyms=1`, `ufsroot=userdata` (default) and `rootrw=0` (default). (`kebab-p6touch1.img` was the same with a stale clock and was never flashed.)
  - **Rails:** RPMh acknowledged one ENABLE each for `ldoa13` and `ldoc1`; both read back `0x80`.
  - **Controller:** Synaptics S3908 on QUPv3 SE13 (I2C `0x4b`, 100 kHz) identifies as `s3908-15.0.0`. App info: 1080×2400 (`max_x 1079 max_y 2399`), 10 objects, 16×36 sensor. It accepted the 40-bit report config.
  - **Input path:** finger down/move/up events with real positions (scaled to the 1125×2436 logical screen) reach the HID layer: `KebabTouch matched S3908@4b`, `KEBAB HID EDGE … real child`, `KEBAB HID PANEL: digitizer=N display-integrated=0->1`. Two-finger input (`obj 1`) also reports.
  - The GENI `ADT/backend resource contract rejected` line is gone this boot; it now logs `S3908@4b scoped nub; existing transport retained`. `cdev major 9, but no /dev node` is informational.
  - Same userland as 11c: SpringBoard draws and Setup (purplebuddy) runs. backboardd turned the display on, off, then on again within the first minutes. **The owner confirmed Setup reacts to taps and swipes**, but the swipe-up animation is laggy.
- **Lag (2026-12-07):** `DRV?` (read-only console command) printed `KEBAB FRAME: queued=2598 presented=1888`: about 27% of backboardd's frames were replaced in the one-deep swap queue before the kernel copied them. Causes:
  1. No GPU: CoreAnimation draws every 1125×2436 frame on the CPU (`-cf`, CPU-framebuffer mode). The fork's Adreno work isn't usable.
  2. `AppleCLCD::present()` scales each frame to the 1080×2400 panel pixel by pixel: 64-bit multiplies, a 64-bit division and four byte loads per pixel, ~2.6 M pixels per frame, on the framebuffer work loop.
  3. CPU clocks are whatever the bootloader left; nothing in our kernel drives the SM8250 EPSS CPU frequency domains (`kebab.dts` `qcom,cpufreq-hw-epss` at `0x18591000`/`0x18592000`/`0x18593000`, cpus 0-3/4-6/7). The fork's `package/CpuFreqProbe.cpp` is for SM8550 and isn't built into this kernel.
  - **Compat patch `0008-kebab-fb-fast-copy.patch`** (`tools/patch-kebab-fb-fastcopy.py`): the horizontal mapping once per layer into a table, then one 32-bit load + one 32-bit volatile store per pixel (bit-identical output). Prints `KEBAB FB PERF:` every 2 s of continuous presenting (presents/s, frames queued, copy avg/max) with the CPU clocks read from EPSS (`KEBAB CPU CLOCK:` lines once with each LUT). Read-only; nothing writes the EPSS registers.
- **Screen never really turns off:** "off" was only a black frame (`AppleCLCD::blank`), so the panel stays lit and its line defects (a panel fault, per the owner) stay visible.
  - **`DSIPROBE` (console command, owner-approved) passed on the touch boot at 14:56:** `result error=0 count=9 power=9c brightness=399/349/399 id=a5/5/1`, then `native backlight-control published after real DCS qualification`. Power mode `0x9c` = booster on, sleep out, normal mode, display on. The fork's DSI path only allows DCS 51 (brightness) writes.
  - **Compat patch `0009-kebab-fb-panel-off.patch`** (`tools/patch-kebab-fb-panel-off.py`): the first display-on runs the same qualification once; display off then sets DCS 51 = 0 after the black frame (not while the boot logo is retained); display on restores the kept level (up to 3 tries). One `KEBAB FB PANEL:` line per change.
  - Kernel run 6 = run 5 + 0008 + 0009 (`kernel.macho` `a59ea7a9…`, `prelink.bin` `71083309…`, all prelink checks pass; unmuted `a3fd3dfb…`, `_kebab_console_muted` now at VA `0xfffffe0006d96400`; run 5 kept as `kernel.macho.run5` / `prelink.bin.run5`).
- **Run 6 boot (2026-12-07 15:07, owner-approved): `out/kebab-p6fast1.img`** (`bc9b58cc…`, touch args with a fresh clock, 604 bytes; `logs/p6fast1.log`). Boots to Setup like p6touch1b; touch works.
  - **CPU clocks (read-only EPSS):** cpus 0-3 at 1516 MHz (perf_state 13, LUT 300..1804 MHz, 17 rows); **cpus 4-6 at 710 MHz** (perf_state 0, the lowest; LUT 710..2419, 18 rows); **cpu 7 at 844 MHz** (perf_state 0, the lowest; LUT 844..2841, 20 rows). The big cores run at their minimum. This is now the main lag lever: requesting a higher `perf_state` (0x320) is what Linux qcom-cpufreq-hw does. Not done; it's a hardware write with heat/battery cost and no software thermal control here, so it needs the owner's OK.
  - **Copy cost after 0008:** 7.3–8.3 ms average, ~11 ms max per frame. During interaction the kernel presents 35–52 frames/s, and presents ≈ queued in every window (no more dropped frames).
  - **Screen-off (0009) half works:** the first-display-on probe passed again (`error=0 … brightness=399/349/399`). The first display off set `DCS51 399 -> 0 error 0`. The next display on failed: `DCS51 0 -> 399 error 95`, three tries. Error 95 is the fork's precondition check in `kebab_dsi_pio_transfer` (`KebabDsiPioCore.h`): DSI hw version, `CTRL & 0x1f7 == 0x1f5`, `DMA 0x3c == 0x14000000`, `length 0x4c == 8`, no test pattern, and `INT_CTRL 0x110` with no bits outside `0x15500` (no IRQ enables, no stale command/BTA/error status). One of those changed during the off period. **Yet the owner saw a normal screen afterwards**, so something restored the panel's brightness (or re-initialised the panel/DSI, which would also explain the changed registers). After the failure `kebab_brightness_ready` is 0, so later offs are black-frame only and the phone stays usable; each display on retries the restore and logs error 95 (harmless).
  - Next for screen-off: log the `KebabDsiPioObservation` fields on any failure (which register broke the precondition), and read DCS 0A/52 at each display power change to see the panel's real state.
- **Settings → General → About freezes Settings (owner, 2026-12-07).** The kernel log shows no crash or stall, so Settings is blocked in user space. Likely cause (inference): About asks CoreTelephony for modem firmware, IMEI and carrier, and **CommCenter crash-loops all the time** — 56 distinct CommCenter pids on the 15:43 boot (`logs/p6home1.log`), about one a minute. `kebab_runtime_exit_evidence()` (`bsd/kern/kern_exit.c:1984`) prints only the first exit per daemon name, which hid this. bluetoothd also exits at boot and there's no Wi-Fi, so the Bluetooth/Wi-Fi address rows are other suspects. Fix options: keep CommCenter from launching (launchd's disabled list on Data needs a new plan target, since the offline-Setup core only allows files 0/8/13/14; or a kernel exec refusal for CommCenter), which also removes the once-a-minute restart load. Workaround: avoid About; close Settings from the app switcher.
  - **Diagnosis refined (16:45, `PROC?`):** CommCenter wasn't running at all. Its last start was pid 778; launchd had stopped relaunching it but kept its MachServices, so a CoreTelephony request just queued. launchd's job list (from `OS.apfs.raw`, mounted read-only on the Mac) has two `com.apple.CommCenter` entries, `_LimitLoadToDeviceTree: baseband` and `_LimitLoadFromDeviceTree: baseband` (Wi-Fi-only variant), same program; our ADT has no `baseband` node, only `/product/baseband-chipset`.
  - **Fix: kernel run 7 = run 6 + compat patch `0010-kebab-launchd-disabled.patch`** (`tools/patch-kebab-launchd-disabled.py`; `kernel.macho` `b9911a89…`, `prelink.bin` `649a9ee2…`, all prelink checks pass, unmuted `9066b3ea…`). It adds capture index 24 = `/private/var/db/com.apple.xpc.launchd/disabled.plist` and a pre-launchd one-shot driven by `/chosen/hios-launchd-disabled` (`'LDD1'`, version, old size + SHA-256 or absent, new size + SHA-256, new file). It writes only if the file matches exactly (backup `disabled.plist.hios-before-launchd-20H392`), is a no-op once applied, and never panics. Tools: `tools/kebab-launchd-disabled.py` (builds the blob, keeps format and entries), `tools/kebab-adt-chosen.py` (adds `/chosen` properties to an ADT, checked by removal).
  - **The phone's disabled list (17:00):** XML, 459 B, root:wheel 0644, class 4; Apple's defaults disable `bootpd`, `dhcp6d`, `magicswitchd.companion`, `otpaird`, `relevanced` (and leave `ftp-proxy-embedded` enabled). Added `com.apple.CommCenter: true` (501 B).
  - **Boot `out/kebab-p7cc1.img` (`3ef11998…`, run 7 + touch + activation ADT + the property, `logs/p7cc1.log`), 17:00:** `KEBAB LAUNCHD DISABLED: result=0 action=rewritten-with-backup existed=1 old-bytes=459 new-bytes=501`. No CommCenter process, crash or restart on the boot; `PROC?` shows only `CommCenterMobileHelper`. This image can stay the normal image: the property is a no-op from now on.
  - **Owner, 17:10: About shows Model Number, Serial Number and Wi-Fi Address as "N/A"; every other row is fine.** Our ADT root has only `model`, `target-type`, `compatible` (no `serial-number`, `model-number` or `region-info`, which iOS reads for those rows), there is no `wlan` node, and `wifid` isn't running (`PROC?` 17:10: nfcd, seserviced and bluetoothuserd run; no wifid). So the slow row is most likely the Wi-Fi address request waiting for Wi-Fi state that never comes (inference). Serial/model could be filled with placeholder root properties, but MobileGestalt has already cached them as absent, so that would also need another MG cache reset; cosmetic, not done.
  - **Owner, 17:08: About does open after a long freeze** on the CommCenter-off boot (it hadn't opened before the change). The delay is most likely requests to services with no hardware behind them timing out (inference).
  - **Owner, 17:06: About still freezes.** Disabling CommCenter was worth doing anyway (no more restart churn), but About waits on something else as well. The kernel console shows nothing for this attempt (no exits, no new daemons). Remaining suspects (inference): the Bluetooth address (bluetoothd exits with status 0 at boot; no Bluetooth driver), the SEID (nfcd/seserviced with no NFC hardware) and the Wi-Fi address. Finding it for certain needs a hang diagnostic: e.g. a console command that takes an in-kernel stackshot with thread wait info (`stack_snapshot_from_kernel`, `STACKSHOT_THREAD_WAITINFO`) and streams it as a capture source, parsed on the host with XNU's `tools/lldbmacros/kcdata.py`; the wait info names the process that owns the port Settings is blocked on.
- **Known issues, not urgent:** CommCenter crashes (no baseband); volume-down withheld (PM8150 GPIO7 pull-up, `kebab_keys_gpio_write=1` would repair it with a PMIC write); `AKS check_class … e00002d8` warning at the Data mount.

---

## Phase 4: Build the boot image (2–4 days the first time)

The steps run in this order (`build-boot.sh` stages in brackets). Check each output against the expected value before going on.

1. **[fetch-refer]** XNU `xnu-8796.141.3` @ `1b191cb`, libplatform, libdispatch and AvailabilityVersions, at the commits in `feeds.toml`.
2. **[kernel]** Runs `scripts/build-xnu-16k-kebab.sh` with 475 board patches and 5 compatibility patches. Output: `build/xnu/kernel.macho`, linked at `0xfffffe0006004000`.

   **Done 2026-12-06, first try, no source changes.** Built on the Mac Studio with Xcode 27.2 (Apple clang 21) in 9 minutes. Command:
   ```bash
   . ~/kebab/env.sh; XNU_NATIVE_PAN=1 JOBS=18 bash scripts/build-xnu-16k-kebab.sh
   ```
   The log is `~/kebab/logs/kernel-1.log`: 3.1 million lines, almost all warnings, with 0 compiler errors.

   | Check | Result |
   |---|---|
   | File | Mach-O 64-bit arm64 executable, 22,552,504 bytes |
   | SHA-256 | `ca54cff3685e914fb5173c6a8aba4639ebaae86a769b0ca050a462b085b4e8ad` |
   | Version | `Darwin Kernel Version 22.6.0 … DEVELOPMENT_ARM64_KEBAB` |
   | Layout | `__TEXT` at `0xfffffe0006004000`, `__TEXT_EXEC` at `0xfffffe00064b8000`, empty prelink segments ready for step 4 |
   | Board code | 2,122 kebab symbols, including `kdf_policy` with its pinned boot-argument table |
   | `scripts/check-loader.py` | Passed |

   This kernel hasn't run on the phone. It has no prelinked Apple drivers yet; step 4 adds them.
   - It needs `-DARM_LARGE_MEMORY=1` (`LARGE_MEMORY_DEFINE`). Without it, the kernel panics in `kebab_early_map_final` (log entry 2026-12-03 00:45).
   - Only committed patches count. The script clones the **HEAD** of `refer/xnu`, so uncommitted edits in that tree never reach the build (log entry 00:16).
3. **[donor]** `extract-donor-kernelcache.py` reads only the kernelcache out of the IPSW over HTTP ranges. Its SHA-256 must be `2ec297bac95bcba01046fd0148e97e7e5885c05a6c18827f39f534ba375c1221`.

   **Done 2026-12-06** (`bash scripts/build-boot.sh donor`). It fetched `kernelcache.release.iphone10b` (18,176,350 bytes compressed) and wrote `build/donor/kernelcache.macho` (50,937,856 bytes). **Hash matches.**
4. **[prelink]** `scripts/p1-run/prelink-fix/emit_prelink.py --slide=-0x1effcdc8000 --early-security-init AMFI=0xfffffff005703c54`. The roots must cover more than `BUILDING.md`'s three (apfs, AMFI, zlib). The fork's final image also needed:
   - `AppleARMWatchdogTimer` and `sandbox` (roots from `scripts/boot123-20261029/package-graphics-normal.py`, then `adapt-watchdog-sandbox-policy.py`; log entry 2026-12-04 00:36);
   - the FairPlay closure, passing `--relocation-profile scripts/data/fairplay-relocation-profile-20H392.json` (log entry 18:33). Without it, setup migration hangs on `fairplayd.H2`;
   - the IOHID closure (log entry 18:55, "`--hid-roots` as in GFander stage 0426"). `emit_prelink.py` has no `--hid-roots` option, so that flag belongs to one of the packaging scripts. Add the IOHID bundles as extra `--root` arguments if you can't find it.

   Then run `scripts/check-loader.py`.

   **Done 2026-12-06** with all 9 roots: apfs, AMFI, zlib, AppleARMWatchdogTimer, sandbox, FairPlayIOKit, IOTextEncryptionFamily, IOHIDFamily, IOHIDEventDriver. The two HID bundles are what the fork's `package-graphics-normal.py --hid-roots` adds. Steps, run from `~/kebab/UniXNU-kebab` after `. ~/kebab/env.sh`:
   1. Prelink, with the AMFI early init (`com.apple.driver.AppleMobileFileIntegrity=0xfffffff005703c54`) and the FairPlay relocation profile:
      ```bash
      python3 scripts/p1-run/prelink-fix/emit_prelink.py --kernel build/xnu/kernel.macho --prelinked build/donor/kernelcache.macho --root … --slide=-0x1effcdc8000 --early-security-init com.apple.driver.AppleMobileFileIntegrity=0xfffffff005703c54 --relocation-profile scripts/data/fairplay-relocation-profile-20H392.json --output build/prelink/prelink-unadapted.bin
      ```
   2. Map the watchdog class in the sandbox policy (21 read-only data bytes):
      ```bash
      python3 scripts/boot123-20261029/adapt-watchdog-sandbox-policy.py build/prelink/prelink-unadapted.bin build/prelink/prelink.bin
      ```

   Results:

   | Check | Result |
   |---|---|
   | Output | `build/prelink/prelink.bin`, 60,551,168 bytes, SHA-256 `97bd2763f504efff1874b8681656f08ddff7fb8e99f9a878e2770d8140ef682a` |
   | Linked components | 20: the 9 roots plus their dependencies AppleImage4, CoreTrust, corecrypto, AppleMatch, ApplePMGR, AppleARMPlatform, AppleEffaceableStorage, IOStorageFamily, IOCryptoAcceleratorFamily, IOReportFamily, CoreAnalyticsFamily and IOSlowAdaptiveClockingFamily. IOHIDEventDriver is codeless. |
   | Original Apple executable bytes | Unchanged, as the tool reports |
   | `check-loader.py` | Passed |
   | Storage ABI audit (`audit-storage-abi.py`) | Passed: 10 bindings, 22 bridge slots |

   For comparison, the fork's watchdog-plus-FairPlay prelink was 62,722,048 bytes. The difference is probably the native kernel itself, built with a different toolchain, but I haven't checked that. This image is **not yet tested on the phone.**
5. **ADT** (`scripts/make-kebab-adt.py` from `csfix-local`). Each setting fixes a specific failure:

   | Setting | Without it |
   |---|---|
   | `--dram-size 0x300000000` (12 GiB) | Required; the script won't run |
   | `--development-boot` and `--owner-boot-manifest <json>` | AppleImage4 panics (`mix-n-match policy: 2`, `previous stage manifest hash: 2`) |
   | `--root-match-volume-uuid DADD93F8-DBBF-4B17-A1DF-0F11E64172F7` | Root mount fails |
   | `--unique-chip-id <your seed>` (step 8) | No stable platform identity |
   | `--iphone-identity` (oianmol used it), optionally `--product-file` with the real D22AP `/product` node (from `ipsw dtree`) | The device is described as a generic board |
   | `--trust-cache` | No slot for the trust-cache bundle |
   | `/arm-io/kebab-display` node (`scripts/driver-standardization/adt-gop-display.py`) | SpringBoard's display monitor crashes |
   | `/chosen/display-scale = 3` (already in the fork's script) | SpringBoard traps on `preferred-scale=0` |
   | `/defaults/kebab,hid-input = 3` (`scripts/boot123-20261029/adt-hid-input.py`) | No touch or buttons |

   **Owner manifest** (from the code; untested on a new phone):
   - **What it is:** a JSON file such as `{"domain":"<any name>","components":{...}}`. The script stores it in `/chosen/owner-boot-manifest` and its SHA-384 in `/chosen/boot-manifest-hash`.
   - **Why it matters:** patch 0236 hardcodes GFander's hash as `kebab_boot_fw_namespace[48]` (starting `0x60,0xb9,0x08,0x99`) and refuses to provision or check the Preboot firmware (`EAUTH`) unless the ADT hash matches. GFander's JSON isn't published, so on your phone:
     1. Write your own manifest JSON once.
     2. Compute its SHA-384 (`shasum -a 384`).
     3. Replace the 48 bytes of `kebab_boot_fw_namespace` in patch 0236 with that hash.
   - **Then never change the manifest.** The kernel bakes in the manifest's hash, so it can't also record the kernel's own hash. That's why the fork says not to refresh the manifest after a kernel change (`OWNER DSC FAIL (80)`).
   - **Don't run `scripts/refresh_owner_manifest.py`.** It rewrites the manifest, and it also imports the unpublished `pack-payload.py`.

   **Done 2026-12-06:**
   - **Manifest:** `owner/owner-manifest.json` (also `~/kebab/owner-manifest.json` on the Mac), exactly these 57 bytes:
     ```
     {"components":{},"domain":"UniXNU.Kebab.OwnerBootSet.v1"}
     ```
     Its SHA-384 is `A31D1ACAF57DA9C3FA6F0A2AC7F2504A053326494DD7077FA61E1BF4B7FB82C7F43DA601C85BA13B2E9FB8E30AD9A5DB` (`owner/owner-manifest.sha384`).
   - **Patch 0236:** two lines changed on the Mac's `build-ios16` branch (saved as `local-changes/0236-owner-namespace.diff`). One is the 48-byte `kebab_boot_fw_namespace`. The other is `KEBAB_BOOT_FW_ROOT`, the Preboot folder for the original firmware files, which is named after the same hash: `/private/preboot/A31D1ACA…A5DB`. Nothing else in the patch series uses either value.
   - **Kernel rebuilt (run 2)** with `~/kebab/rebuild.sh 2`. That script runs the kernel build, the 9-root prelink, the watchdog policy mapping, the loader check and the storage ABI audit; all passed.
     - `build/xnu/kernel.macho`: SHA-256 `6fa9bd6d208b3b1d5db3a447e37196b23a4f2c61767029837527789972cddc88`
     - `build/prelink/prelink.bin`: SHA-256 `8a1a1ae9da416988091acd75d3ca227eeb7b122544e658dc15beb4cf9550b3b8`
     - Both contain the new hash and Preboot path once each, and none of GFander's.
     - Run 1, with GFander's value, is kept as `kernel-run1.macho` and `prelink-run1.bin`.
   - **Trade-off:** the manifest's `components` is empty. Patches 0448 and 0471 read `adt-without-owner-manifest` and `firmware-prefix` from it, but only to measure the GPU low-DMA handoff (the `LOWDMA*` console commands). So those GPU measurements won't validate. That doesn't affect reaching the home screen; the fork's `LOWDMA*` also returned 1.
   - **Use with `make-kebab-adt.py`:** pass exactly this file to `--owner-boot-manifest`, and never change it. Any byte change means editing 0236 again and rebuilding.

   **ADT built 2026-12-06:** `~/kebab/work/payload/kernel.macho.adt` on the Mac, 20,456 bytes, SHA-256 `c4cf61f0…e079d`. The summary is in `build-records/adt.json`, with the seed left out.
   - **Tool:** `tools/kebab-adt.py`, which also exists as `~/kebab/tools/` on the Mac. It runs the fork's `make-kebab-adt.py` and then adds the `/arm-io/kebab-display` node and `/defaults/kebab,hid-input = 3`. Those two edits are the same ones `adt-gop-display.py` and `adt-hid-input.py` make, applied to the ADT file directly because both scripts import the unpublished `pack-payload.py` and `owned-memory.py`. Each edit is checked by undoing it.
   - **Settings passed:**
     ```
     --dram-size 0x300000000 --owned-memory-size 0x1FFE00000
     --root-match-volume-uuid DADD93F8-DBBF-4B17-A1DF-0F11E64172F7
     --unique-chip-id <seed> --chip-id 0x8015 --development-boot
     --owner-boot-manifest owner-manifest.json --iphone-identity --trust-cache
     ```
   - **Readback:** model `iPhone10,3` ("iPhone X"). In `/chosen`: `boot-manifest-hash` equals the SHA-384 of the manifest, the owner domain is `UniXNU.Kebab.OwnerBootSet.v1`, `root-matching` points to the System UUID, `display-scale` is 3, `chip-id` is `0x8015`, `unique-chip-id` is set, and `boot-nonce` and `mix-n-match-prevention-status` are present. `kebab-display` and `hid-input = 3` are present.
   - **Choices made here:**
     - `0x1FFE00000` (8 GiB − 2 MiB) is the contiguous window GFander's status reports.
     - `chip-id 0x8015` is the iPhone X's chip (A11), which matches `--iphone-identity` and the IPSW. The fork's old `board.toml` used `0x8250`.
   - **Keep this ADT fixed.** `make-kebab-adt.py` writes a fresh random `random-seed` and `boot-nonce` on every run, so a rebuilt ADT is a different file. No patch reads `boot-nonce` directly, but the fork kept one ADT across kernel changes. For later changes such as the Phase 6 activation profile, edit this file rather than regenerating it.
   - **Platform seed:** a random 64-bit value, in `owner/platform-seed.txt` (gitignored, mode 600) and `~/kebab/secrets/platform-seed` on the Mac (mode 600).
6. **Trust-cache bundle.** Build it with nuwa's `build-ios16-system-trust-bundle.py`, combining the OS StaticTrustCache (2,760 entries) and Cryptex1,SystemTrustCache (61 entries) into a 2-module bundle. It goes in the payload as `EFI/UniXNU/Payloads/kernel.macho.trustcache`. With one module, AMFI rejects the shared cache (log entry 2026-12-03 23:40).

   **Done 2026-12-06** with `tools/kebab-trust-bundle.py`. It imports nuwa's IM4P parser, module checks, pinned donor hashes and its port of DarwinBoot's `ValidTrustCaches`; nuwa's own `main()` assumes Windows/WSL paths. Output is `~/kebab/work/payload/kernel.macho.trustcache` (record in `build-records/trust-bundle.json`):
   - **67,764 bytes, SHA-256 `eb1475f643f45a974ebd40596f6e2b1cdf40205d2ca3c6094d774886099399c3`.** That's byte-identical to the fork's bundle in its log (67,764 bytes, `eb1475f6…`).
   - Modules at offsets 12 and 66276, with 2,760 and 61 entries. Both IM4Ps match the BuildManifest digests.
   - It contains the shared-cache cdhash `2e6af99c…` the fork needed.
7. **Boot arguments** (in `unixnu.toml` inside the payload). The hard limit is **608 bytes**, and anything past it is cut silently.

   Once Data exists, every boot uses a pinned set. `kdf_policy()` in patches 0255, 0263, 0267 and 0269 checks these 30 values **exactly** and refuses to boot (`early profile rejected`, EPERM) if any is different, missing, or set when it should be absent:

   ```
   kebab_apfs_tool=<profile> ufsrw=1 rootrw=0 ufsmedia_root=2 cpus=8
   kebab_apfs_probe=17 kebab_data_root=2 kebab_file_keys_test=9
   kebab_aks_fs=1 kebab_aks_fv=1 kebab_cpx_xts=1
   kebab_owner_fast=1 kebab_owner_startup=1 kebab_owner_dsc=1 kebab_owner_os=1
   kebab_dsc=1 kebab_dsc_map=1 kebab_cryptex_media=1 kebab_boot_firmware=2
   kebab_qsee_probe=1 kebab_keymaster_version=1 kebab_wrapped_key_probe=1 kebab_qsee_time=1
   ```

   - Leave these **out** (they must read as 0): `kebab_install`, `kebab_driver_test`, `kebab_nonce_root`, `kebab_hardware_nonce`, `kebab_cpx_handles`, `kebab_aes_key_probe`, `kebab_cryptex_dirs`.
   - With read-only profiles 3, 6, 7, 9 and 13, `ufsrw` must be 0.
   - `kebab_owner_fast` may be 0 or 1 with profile 7.

   Add the fork's non-policy settings:

   ```
   ufsmedia=1 kebab_pmgr_nub=1 kebab_pon_write=1 kebab_cs=15 kebab_qsee_utc=<current epoch>
   kebab_touch=1 kebab_touch_boot=1 kebab_touch_power=1 kebab_vrm_write=1
   kebabusb=1 kebabusb_early=1
   ```

   - `kebabusb=1 kebabusb_early=1`: the USB CDC console. `kebabusb_early` alone does nothing (probe test 2). They add 28 bytes.
   - **`rd=ufsroot0`** (and `ufsroot=userdata`, the default): **required**. Without it the UFS driver never starts and the root wait panics (Phase 5 boot 0). It's not part of the `kdf_policy` 30. Watch the 608-byte budget: the pinned set + fork extras + USB + `rd=` comes to about 597 bytes without `ufsroot=userdata`. Drop the `ufsroot=` default, and trim `-v`/`keepsyms`/`debug` if needed.
   - `kebab_pmgr_nub=1`: AMFI needs it.
   - `kebab_pon_write=1`: lets the PC send the phone back to fastboot after a panic.
   - `kebab_qsee_utc`: without it, the time service doesn't register and Data probing panics.

   With profile 12, the whole string is about 557 bytes, or about 585 with the USB console args, which still fits under 608. Leave out `kebab_apfs_tool`, `kebab_apfs_probe` and the owner flags until Phase 5's setup sequence calls for them.
8. **[payload]** `UNIXNU_UNIQUE_CHIP_ID=<hex> scripts/build-boot.sh payload` writes a 64 MiB FAT volume labeled `KEBABESP`. The chip ID is **not read from the phone. You choose it.** UniXNU's docs call it the "platform seed": it becomes the device tree's `unique-chip-id` (Apple's ECID equivalent), which seeds `IOPlatformUUID` (`docs/porting/device-tree.md`). The docs describe it as 64-bit, though the packaging guide says 8 hex digits. Pick one value and keep it private, since images baked with it serve only that device. Use the same value for every build, because it sets the device's identity.

   **Note:** `pack-fat-payload.py` builds its own ADT from the old `board.toml` settings (`chip_id 0x8250`, no owner manifest, no trust-cache slot), and the board's old boot arguments. Don't use it as-is. Pack the FAT from the files already in `~/kebab/work/payload/` (`kernel.macho` = `prelink.bin`, `kernel.macho.adt`, `kernel.macho.trustcache`) plus a `unixnu.toml` with the boot arguments from step 7.
9. **Firmware and image.**
   1. Build uefi-kebab.
   2. Splice the FAT payload into the FD at `0x300000`, as the fork did.
   3. Pack it as an Android boot image with your `kebab-live.dtb` from Phase 1. The settings from chizuki67889/UniXNU-kebab are header v2, 4096-byte pages, kernel = BootShim + FD, and `--kernel_offset 0x8000 --tags_offset 0x100 --dtb_offset 0x1f00000`.

   The image must be 96 MiB or smaller. ABL rejects `fastboot boot` for these images, so always flash them.

   Fallback: `build-boot.sh firmware shim image` assembles GFander's layout instead (3 MiB FV, FAT at `0x800000`).

   **Done 2026-12-06 on the Mac (firmware build 2).** What went into the firmware:

   | Piece | Version and changes |
   |---|---|
   | Mu-Silicium | `42fe563`. Applied uefi-kebab's `patches/0001-mu-silicium-kebab-base.patch`; copied in uefi-kebab's whole `Platform/kebabPkg` and the known-good prebuilt `KebabRamDisk.efi` (SHA-256 `2f22018a…`). `kebab.fdf`'s payload placeholder path pointed at the author's machine, so it now points at `~/kebab/work/empty-payload.img` (`0x4300000` zero bytes). |
   | Mu_Basecore | `3c9c7b2` with UniXNU-kebab-4k's `docs/patches/mu-basecore-kebab.patch`. That patch only applies after converting it to CRLF line endings. Its exported `Event.c` hunk is just a debug print, so I added the `SKIP_ALL=1` guard in `CoreNotifySignalList` that the uefi-kebab README calls required. The 4K bring-up notes show the firmware never finishes `ExitBootServices` without it. Saved as `local-changes/mu-basecore-skipall.diff`. |
   | SiliciumPkg | Declared `PcdUsbLogBufferAddress` (UINT64, token `0x0000A004`) in `SiliciumPkg.dec` and `FrameBufferSerialPortLib.inf`. The overlay uses it, but the declaration was never published. Saved as `local-changes/mu-silicium-usblog-pcd.diff`. |
   | UniXNU core (boot menu, UniXNUPkg) | Worktree `~/kebab/UniXNU-fw` at `fc0eb17` (2026-11-10), the newest commit that pins DarwinBoot `8544957`. |
   | DarwinBoot | `8544957` plus the 4K repo's `darwinboot-kebab.patch`, which only applies up to this commit. The fork's corrected notes (`UniXNU-kebab-ios16/docs/DARWINBOOT-YECW.md`) say every DarwinBoot writes the Darwin 23 boot-args layout, and the 8796 kernel falls back from `memSizeActual = 0` to `memSize`. |
   | Toolchain | Homebrew LLVM 23 plus `lld` (installed for `lld-link`), linked together in `~/kebab/work/clang-bin`. BaseTools built from Mu_Basecore. |

   - **Build script:** `~/kebab/build-firmware.sh N` mirrors UniXNU's `scripts/unixnu/firmware.py`, with the `[firmware]` packages and defines from UniXNU-kebab-4k's `board.toml`.
   - **Output:** `Mu-Silicium/Build/kebabPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd`, 73,400,320 bytes (`0x4600000`): `FVMAIN_COMPACT` 3 MiB (49% full), payload region at `0x300000`.
   - **Contents check:** `Guid.xref` lists DarwinBoot, UniXNU, UniXNUDxe, AdvancedLogDxe and KebabRamDisk.

   **Payload and image tools** (in `tools/`, copied to `~/kebab/tools/`):
   - `kebab-payload.py` packs the 64 MiB `KEBABESP` FAT (same layout and mtools settings as UniXNU's `payload.py`). It refuses kernel arguments of 608 bytes or more.
   - `kebab-bootimg.sh` writes the FAT into the FD's payload region and packs header v2 + BootShim + FD + live DTB with UniXNU-kebab-4k's `pack-bootimg.sh`.

   **Smoke-test image `out/kebab-smoke1.img`:** 74,199,040 bytes, SHA-256 `eec8694e462d43e167642ce7e6b18953121aedf6efab36b8dc24602be2f25d44`. **That's exactly the size of the fork's working `boot_b` images.**
   - **Arguments:** `-v keepsyms=1 debug=0x14e kebabusb_early=1 kebab_pmgr_nub=1 kebab_pon_write=1 ufsmedia=1 ufsmedia_root=2 kebab_qsee_utc=<build time>`. It has no storage-setup or tool profile, and UFS stays read-only.
   - **Parsed back:** header v2, 4 KiB pages; kernel `0x4600070` at `0x8000` (BootShim with the ARM64 magic, then the FD); payload byte-identical at FD+`0x300000` with the rest of the region zero; FAT label `KEBABESP`; DTB byte-identical to the live tree at `0x1f00000`.
   - **Not run on the phone yet.**

---

## Phase 5: First boots (several evenings)

### 5.0 Smoke test before userdata (no data touched)

`out/kebab-smoke1.img` checks the firmware, DarwinBoot hand-off, kernel, prelink, ADT and USB console before you wipe anything.
- **What it writes:** only `boot_b` and the `vbmeta` slots. Android stays on slot A with its data.
- **What should happen:**
  1. The UniXNU menu appears and boots the "kebab smoke test 1" entry.
  2. The kernel log scrolls on the panel (`-v`) and over USB (`kebabusb_early=1`).
  3. It gets through FIPSPOST, AppleImage4/AMFI and `bsd_init`.
  4. It panics at root mount (`apfs: unable to root from devvp` or `cannot mount root`), because userdata is still Android.
- **How to get back:** that panic is the end of this test. Send `FASTBOOT` on the console, or use the button combo, then run `fastboot --set-active=a` to boot Android again.

**Results, 2026-12-06 (all failed the same way).** Each test flashed `boot_b` only; test 1 also flashed `vbmeta_b` with verification off and set slot b active. Logs are in `logs/smokeN-usb.log`.

| Test | Image | Screen | USB |
|---|---|---|---|
| 1 | firmware build 2, 3 s menu | OnePlus logo, then black | Crash-dump mode (`05c6:900e`, QUSB_BULK) 18 s after `fastboot reboot`; no kernel console |
| 2 | same, 60 s menu | entirely black | crash-dump 21 s after reboot |
| 3 | firmware build 4 (APSS watchdog disabled after `MemoryPeim`), 3 s menu | not reported | crash-dump 21 s after reboot |

What this tells us:
- **None of our firmware's output ever reached the screen.** The 60-second menu didn't change the timing, and disabling the watchdog didn't either. So the fault is early: in our firmware build, or in how this phone's ABL handles the image.
- **The image layout is not the problem.** It is byte-identical in layout and size to the fork's working images.
- **The phone's memory map doesn't conflict.** Its device tree reserves nothing in `0xA0000000`–`0xA4200000`. `kboot_uboot_logmem` (`0x9FE00000`–`0xA0000000`) overlaps the standard Mu-Silicium FD base, which every kebab Mu build uses.
- **Open difference:** the fork authors' phones ran ColorOS 14 firmware (2024; chizuki67889 notes "KB2000 12+256, ColorOS 14"). This phone's firmware base is `ro.oplus.version.base 19839.3.123.2022082613…` (August 2022), so its ABL is older.
- **Other candidates:** our firmware differs from the fork's unpublished Nov-20 tree (Mu_Basecore patch level, the reconstructed `SKIP_ALL`, the `PcdUsbLogBufferAddress` declaration); and the live DTB was captured under OrangeFox rather than Android.

**Bisect, 2026-12-06 (also failed).** Each image was flashed to `boot_b` only; every one entered crash-dump mode 16–18 s after `fastboot reboot`.

| Test | What changed | Result |
|---|---|---|
| 4 | **Stock Mu-Silicium `42fe563`**, unmodified, 3 MiB FD (`out/SILICIUM_UEFI-stock.fd`, build script `~/kebab/build-firmware-stock.sh`), fork-style header v2 + live DTB | crash-dump |
| 5 | Stock Mu in **Mu's own official format** (header v1, gzip kernel, appended DTB) + live DTB | crash-dump |
| 6 | Stock Mu, header v2 + **Android's own DTB set** (9.4 MB from the `boot_a` backup) | crash-dump |

Facts established:
- **Slot b's firmware matches slot a's.** Every firmware partition hashes the same on both slots, read under OrangeFox: XBL `BOOT.XF.3.2-00358-SM8250-1`, TZ `TZ.XF.5.8-00274`, AOP `AOP.HO.2.0-00194`. Only `dtbo` and `vbmeta_system` differ, and those belong to the ROM.
- **Linux boots fine on the same slot.** OrangeFox, started with `fastboot boot`, runs normally under slot b's firmware.
- **There's no way to read the bootloader log here:** OrangeFox has no `/dev/mem` and no bootloader-log interface.

Conclusion so far:
- **Any Mu-Silicium firmware dies early on this phone,** whatever the overlay, packing format or DTB. The fork authors ran the same firmware layout on ColorOS 14 bootloader firmware, while this phone's firmware dates from 2022.
- **Still untested:** whether a known-good Linux image boots when *flashed* to `boot_b` (the normal boot path, with `vbmeta_b` modified) rather than via `fastboot boot`.

**Update from the user's screen observation.** Stock Mu tests 5 and 6 showed **rolling Mu debug text** after the OnePlus logo, then crash-dumped. So:
- **The normal `boot_b` path, display hand-off and stock Mu all work.** Stock Mu is then reset about 16 s in, very likely by the APSS watchdog, which stock Mu never disables.
- **Smoke tests 1–3 showed nothing at all,** so the overlay firmware died before its first log line. The cause found in uefi-kebab's `FrameBufferSerialPortLib` change (patch 0001): `UsbLogMirror()` reads a magic word at `PcdUsbLogBufferAddress` (`0xBAFE0000`) on every serial write, from SEC onward, before `MemoryPeim` has set up the firmware's own page tables. This phone's ABL evidently doesn't have that address mapped yet, so the read faults.
- **Firmware 5:** `PcdUsbLogBufferAddress = 0` in `kebab.dsc` (the mirror returns immediately at 0), plus build 4's watchdog disable. Built into `out/kebab-smoke4.img` (SHA-256 `5be4ae0e…`, 10-second menu). Not yet flashed.
- **Flashing mistake:** OrangeFox (100 MiB) doesn't fit `boot_b` (96 MiB), and the refused flash was masked by a pipe, so the phone rebooted the previous image. Flashes are now checked for `OKAY` before rebooting. The `boot_b` path question is answered by the Mu text anyway.

**Smoke test 4 (firmware 5), 2026-12-06:**
- **What it showed:** three lines, then a reset about 21 s in:
  ```
  Project Silicium for OnePlus 8T
  Firmware Version 4.0 build at 06:26:51 on Oct 21 2026
  MMU In
  ```
  `MMU In` is printed as `MemoryPeim` starts building page tables from the platform memory map, so the firmware got past the early fault and hung inside `MemoryPeim`.
- **Root cause:** this phone's first DRAM bank is `0x80000000`–`0xB9900000` (921 MiB; live DTB `/memory`). The overlay grew the DXE heap to 176 MiB (`0xB0000000`–`0xBB000000`), sized for its author's phone whose bank ran to `0xBBB00000`. So the top 22 MiB of the heap, where the page tables and HOBs go, isn't RAM here. The old log-ring address `0xBAFE0000` is in that same gap, which also explains smoke tests 1–3. Both failures share this one cause.
- **Smoke test 5 (firmware 6) result, 2026-12-06:**
  - **The firmware now works end to end:** Mu's log, the UniXNU menu, the countdown, booting the entry.
  - **Hand-off:** about 10 `NOTIFY … type 201` lines appeared (the ExitBootServices callbacks that `SKIP_ALL` skips). Then DarwinBoot's markers: **three white marks** (ExitBootServices succeeded) and the **green band** (DarwinBoot jumped into the kernel).
  - **Then nothing:** no kernel text on screen, no USB console, and no crash-dump. The phone reboots by itself every 1–2 minutes and goes round the loop again. So the kernel dies before its early console.
- **Firmware 7 changes, and why:**
  - **DarwinBoot alignment.** DarwinBoot (`8544957` + the 4K repo's patch) aligned the kernel window to the link address modulo 2 MiB (`BLOCK_SIZE SIZE_2MB`), which suits 4K kernels. The 16K kernel maps itself with 32 MiB L2 blocks and needs PA ≡ `0x4000` (mod 32 MiB). Now `BLOCK_SIZE SIZE_32MB`, and the preferred candidates are aligned to it.
  - **Readable hand-off text.** The Event.c `NOTIFY` debug print is removed, so DarwinBoot's large hand-off lines (`kernel va … pa …`, `args … window …`, `entry words …`) stay on screen.
  - **Saved changes:** `local-changes/darwinboot-8544957-kebab.diff` and `mu-basecore-skipall.diff`.
  - **Image:** `out/kebab-smoke6.img`, SHA-256 `48ccf10f…`. Not yet flashed.
- **Smoke test 6 (firmware 7) result, from the user's photo:**
  - **Same sequence up to the green band,** with no `NOTIFY` lines now.
  - **DarwinBoot's last screen:** `entry words 14000719 …` (the kernel's first instruction, a branch, is in place); `CurrentEL 1`, `SCTLR_EL1 0xC0180D`; `ID_AA64MMFR0_EL1 0x101122` (16K pages supported); the firmware-volume image list; "Exiting boot services…".
  - **New:** thin vertical green and magenta lines across the panel, typical of the display losing refresh.
  - **Still no kernel text, no USB console, no crash-dump;** the phone reboots by itself after 1–2 min.
  - **What it means:** the kernel's own early console maps the panel (`start.s` maps `0x9C000000`; `kebab_early.c` draws early panics), so a kernel that panicked after turning on its MMU would show text. It most likely dies before or at the MMU switch-on.
  - **Hidden numbers:** DarwinBoot's `kernel va … pa …` / `args … window …` lines are printed at the top, under the green band, so they weren't readable.
- **Smoke test 8 (firmware 9, hand-off lines moved below the band), from the user's photo:**
  ```
  HANDOFF kernel va 0xFFFFFE0006004000 pa 0x200004000 entry 0x20066F488
  HANDOFF args 0x204E44000 window 0x1FFE00000 end 0x3FFE04000
  HANDOFF video 0x9C000000 row 4320 1080x2400
  ```
  - **The PA is congruent** (32 MiB × 256 + `0x4000`).
  - **But the 8 GiB − 2 MiB window I chose** (from GFander's status, which used GFander's own loader) only fits in the top RAM bank, so the kernel runs at 8 GiB.
  - **Why that's suspect:** the fork's `start.s` comment says "all bring-up RAM is below 4GB". DarwinBoot's default window is 256 MiB (`WINDOW_SIZE SIZE_256MB`), and the fork's notes never set `darwinboot-memory-size`. So the fork's kernel most likely ran in a small window at `0xC0004000`.
- **Smoke test 9:** the same firmware 9, with the existing ADT's `/chosen/darwinboot-memory-size` changed in place to `0x3FE00000` (1 GiB − 2 MiB; boot nonce kept). The window should land at `0xC0004000`–`0xFFE04000`, below 4 GiB. Files: `~/kebab/work/payload/kernel.macho-win1g.adt` and `out/kebab-smoke9.img` (SHA-256 `d1b9b8e3…`). If this boots, revisit how the full 12 GB gets used later (GFander's 8 GiB window came with other loader and kernel pieces).
- **Smoke test 9 result (user's photo):**
  ```
  HANDOFF kernel va 0xFFFFFE0006004000 pa 0xC0004000 entry 0xC06?F488
  HANDOFF args 0xC4E44000 window 0x3FE00000 end 0xFFE04000
  ```
  - **The window landed as intended,** below 4 GiB.
  - **Unchanged otherwise:** green band, the vertical lines, no kernel text, no USB console, and a reboot after 1–2 min. So neither the PA congruence nor the window location is the cause. The kernel still dies before any output of its own.
- **Kernel stage probes built (`tools/kebab-stage-probe.py`):**
  - **What it does:** patches a copy of `prelink.bin` into `out/prelink-probe.bin` (SHA-256 `9ab4f1e7…`; 155 bytes changed; record in `build-records/prelink-probe1.json`).
  - **Probe code:** lives in the 0xB74-byte zero padding after `__start` (`0xfffffe000665F490`). It uses only `x16`/`x17` and the flags, which the patched code never touches (checked by disassembly).
  - **Patched sites:**
    - `__start` (`b _start_first_cpu`) gets band 1.
    - `msr SCTLR_EL1, x0` at `0xfffffe00066613FC` gets band 2 before it, then the original `msr`+`isb`, then band 3.
    - The first instruction of `_arm_init` (`0xfffffe0006CE3744`) gets band 4, then its displaced `sub sp, sp, #0xe0`.
  - **Band layout:** each band is a striped 150-row block written straight to the panel at `0x9C000000`: band 1 rows 1100–1249, band 2 1300–1449, band 3 1500–1649, band 4 1700–1849.
  - **Image:** `out/kebab-probe1.img` (SHA-256 `8838d756…`): firmware 9 + 1 GiB-window ADT + probed kernel.
  - **How to read it:**
    - No band: the kernel never ran.
    - Band 1 only: it dies before the MMU setup.
    - Bands 1–2: switching the MMU on fails.
    - Bands 1–3: it dies between MMU-on and `arm_init`.
    - Bands 1–4: it reaches C code and dies later.
- **Probe test 1 result, 2026-12-06 (user's photo): all four bands appear.** The kernel runs its entry, switches its MMU on successfully, and reaches `_arm_init`. HANDOFF showed `pa 0xC0004000`, `window 0x3FE00000`, `entry 0xC065F488`. So DarwinBoot, the window, PA congruence and MMU setup are all fine. The kernel dies after `arm_init` starts, and before `kernel_bootstrap` brings up the USB console. It shows no early-console panic text.
- **Why nothing was drawn:** `int kebab_console_muted = 1` (`iokit/Kernel/arm/KebabFramebuffer.cpp`, "normal boot logs go to USB; panic still draws"). So `kebab_early_mark()` (called about ten times in `arm_init`: platform init, `arm_vm_init`, `serial_init`, …) and early kernel output never reach the panel. They're recorded for the USB console, which never came up here. The only unmute switch, `kebabfb_noconsole=0`, is read in `kebab_display_start`, far later. A real panic would still have drawn, so the kernel is probably hanging or resetting rather than panicking.
- **Probe test 2:** `kebab-stage-probe.py --unmute` additionally sets the initial value of `_kebab_console_muted` (`0xfffffe0006D92400`, `__DATA,__data`) to 0. It differs from probe 1 by exactly that one byte. Kernel `out/prelink-probe2.bin` (`205abfcc…`), image `out/kebab-probe2.img` (`69a9820b…`). Expected: "KEBAB EARLY n: …" lines from the top of the panel as `arm_init` progresses.
- **Probe test 2 result, 2026-12-06 (user's photo): the smoke test passes.** The panel shows a full kernel log: IOKit, BSD init, AMFI, the APFS kext. It ends at `Waiting on <dict>…IOMedia…UUID DADD93F8-DBBF-4B17-A1DF-0F11E64172F7</dict>`, the wait for the root volume, which can't succeed while userdata is still Android's. The reboot after a minute or two is that wait timing out. Smoke tests 5–9 were most likely the same boot, only muted. **The boot chain (Mu firmware → UniXNU menu → DarwinBoot → XNU 8796 16K → prelinked kexts) works up to the root mount.**
  - **No USB console:** the args had `kebabusb_early=1` but not `kebabusb=1`. `kebab_usb_kdp_start()` calls `kebab_usb_start()`, which returns at once unless `kebabusb` is nonzero (`bsd/dev/kebab_usb.c:2714`). Add `kebabusb=1` to every boot from now on; it isn't one of the 30 pinned `kdf_policy` values.
  - `KEBAB CPU: requested=1 selected=1 (limit=8)`: only one core without `cpus=8`, which is in the pinned set anyway.
  - `KEBAB VRM: kebab_vrm_write=0 … touch stays unpowered`, and the PM8150 key registers could not be read: the touch/VRM args (`kebab_touch*`, `kebab_vrm_write=1`) weren't set yet.
  - `KEBAB SPMI IOKIT` and `KEBAB GENI IOKIT: ADT/backend resource contract rejected`: the ADT **does** carry every property these drivers check (`reg`, `qcom,ee`, `kebab,pon`, `kebab,pmic-keys`, `kebab,rpmh-rsc`, `kebab,rpmh-cmd-db`, `kebab,touch-address`). So the backend side failed: the SPMI arbiter wasn't mapped, its version wasn't recognised, or an RPMh/TLMM block wasn't mapped (`KebabSPMI.cpp:101`, `KebabGeni.cpp:60`). The `KEBAB SPMI:` lines just before would say which; the next USB log will show them. This blocks the volume keys and touch, not booting.
  - `AMFI: Enabling developer mode since protected data is not available`: expected without Data.
- **Next step: kernel-side stage probes** (done above; originally planned as follows). In a copy of `prelink.bin`, patch the LC_UNIXTHREAD entry (`b start_first_cpu`) to branch through a small code cave that paints a band at physical `0x9C000000` + offset with the MMU still off. Then add the same just before and just after `msr SCTLR_EL1` (MMU on). `scripts/patch-xnu-entry-probe.py` does this for the 4K baseline kernel with hard-coded VAs; its approach can be ported, but its addresses can't be reused.
- **Firmware 8:** DarwinBoot repeats the hand-off facts at the bottom (`HANDOFF kernel va/pa/entry`, `HANDOFF args/window/end`, `HANDOFF video`). Image `out/kebab-smoke7.img`, SHA-256 `bd531537…`.
- **Firmware 6:** DXE heap `0xB0000000` + `0x09900000` (153 MiB, ends exactly at `0xB9900000`). Stock Mu used 69 MiB, which the overlay author found too small for DXE. `PcdUsbLogBufferAddress` stays 0. Saved as `local-changes/kebabpkg-heap-and-usblog.diff` (diff against stock Mu). Image `out/kebab-smoke5.img`, SHA-256 `55b0c8ab…`, with the smoke-4 payload and 10 s menu. Not yet flashed.

### Flashing

1. Flash the boot image and disable verified boot. The fork's 4K notes say vbmeta must be disabled. Flash both slots, using `vbmeta.img` = your backup `backup-kebab-20261206/partitions/vbmeta_b.img` (or `vbmeta_a.img`):
   ```bash
   fastboot flash boot_b kebab-boot.img
   ```
   ```bash
   fastboot --disable-verity --disable-verification flash vbmeta_a vbmeta.img
   ```
   ```bash
   fastboot --disable-verity --disable-verification flash vbmeta_b vbmeta.img
   ```
   ```bash
   fastboot flash userdata userdata.sparse.img
   ```
   ```bash
   fastboot --set-active=b
   ```
   ```bash
   fastboot reboot
   ```
   The userdata flash took 76 seconds over 22 chunks on GFander's unit. Don't reboot until every `Sending` and `Writing` line says OKAY.
2. **Capture the log over USB.** Once the kernel is running, it shows up as a USB serial device (CDC-ACM, vendor 1209), so `/dev/cu.usbmodem*` on the Mac. Run exactly one capture program at a time, and save one log file per boot.
3. **Recover from a hang:**
   - After a panic, the console accepts `FASTBOOT` and the phone drops to the bootloader (`kebab_pon_write=1`).
   - Otherwise: hold Power for about 15 seconds, then hold Volume Down and Power to reach fastboot.

### Checkpoints

Read the log in this order. Each line is where the fork got stuck and what fixed it.

| You see | Meaning or fix |
|---|---|
| `KEBAB EARLY PANIC: phystokv: illegal PA: 0x0` | Patches 0486 or 0489 are missing (empty L1 entries) |
| FIPSPOST PASS, AppleImage4/AMFI, `bsd_init`, `vfs_mountroot` | Kernel and drivers OK |
| `apfs: unable to root from devvp: 2` | Container isn't sized to the partition (Phase 3, step 2) |
| `load_init_program`, then launchd killed (`adhoc`, `CT policy 0`) | Trust cache or shared-cache staging is missing (Phase 3 step 3, Phase 4 step 6) |
| `cryptex1 sniff: ignition failed: 8`, `Library not loaded: /usr/lib/libSystem.B.dylib … (no dyld cache)` | Where oianmol stopped (issue #17). SystemOS isn't staged on Preboot, or `kebab_cryptex_media=1 kebab_owner_dsc=1` is missing. oianmol also had to add a `/filesystems/fstab` ADT node, copied from the IPSW's `DeviceTree.d22ap` with only the system, preboot and data-vol entries, before the early-boot `hello`/`preboot` steps would pass. |
| `attempting to load 2 external trust cache modules` and `43 original CodeDirectory signatures installed` | Shared cache OK |
| `MKB_INIT: FATAL KEYBAG ERROR: failed to load system bag` | Expected until you've done the one-time setup sequence (5.3) |
| `KEBAB DATA ROOT: cold restore FAIL (2)` | Preboot nonce/data-root files are missing. Rows 2–7 of the setup sequence (5.3) create them. |
| `MKB_INIT: System Keybag loaded`, `Early boot complete`, SpringBoard exec | Userland is up |
| SpringBoard `signal=5` at `FBSDisplayMonitor` | Add the ADT display node |
| `KEBAB FBS MODE … preferred-scale=0` | Add `display-scale=3` and the one-time MobileGestalt cache reset (`hios-mg-cache-reset`, log entry 2026-12-04 00:58) |
| Blue Apple logo and progress bar that never finishes; `fairplayd.H2` exits | Prelink the FairPlay closure (Phase 4, step 4) |
| "Hello" screen | You've matched the fork's Dec 4 state |
| `early profile rejected 1` | A required key-derivation boot argument is missing |
| Touch works; screen goes black after the progress bar | Backlight `ready=0`. Press Power (works with 0610–0614). |

### 5.3 One-time setup sequence (empty Preboot to working Data)

Neither the fork nor issue #17 writes this order down. I reconstructed it from the mode checks in the patch code, so it is **unverified on a phone**. Run it once, one boot per row, in order. Save every log.

Rows 1–8 use your base boot arguments (no `kebab_apfs_tool`, no owner flags) plus that row's settings. **Write modes (2, 4, 6, 7, 8, 10, 12, 15) also need `ufsrw=1`, and every other mode needs it off:** `kebab_apfs_probe_prepare` returns EINVAL otherwise (`bsd/kern/kebab_apfs_probe.c`). Base arguments now include `rd=ufsroot0` (Phase 5 boot 0). Rows 9–11 use the full pinned set from Phase 4 step 7 with the profile shown.

| # | Settings for this boot | What it does (patch) | Look for |
|---|---|---|---|
| 1 | `kebab_apfs_probe=2` | Writes and checks a proof file on Preboot (0191, 0192) | Preboot proof PASS (oianmol: mode 2, survives reboot) |
| 2 | `kebab_apfs_probe=4 kebab_nonce_root=1 kebab_qsee_probe=1 kebab_keymaster_version=1 kebab_wrapped_key_probe=1 kebab_qsee_time=1 kebab_qsee_utc=<epoch> ufsrw=1` (all four QSEE switches are needed: see the row 2 result) | Generates the nonce root in the phone's Qualcomm keymaster and stores it, wrapped, on Preboot (0211) | oianmol: keymaster64 4.1, storage-wrapped generate after the time listener |
| 3 | `kebab_apfs_probe=5 kebab_nonce_root=2` plus row 2's four QSEE switches and a fresh `kebab_qsee_utc` (read mode: `ufsrw` off) | Restores the nonce root (0211) | `NativeAES registered with hardware-root selector 2212` |
| 4 | `kebab_apfs_probe=6 kebab_cryptex_dirs=1 ufsrw=1` (creates the cryptex mount folders only; see the row 3/4 notes) | Stages and checks the SystemOS image on Preboot (0214). It's a write mode, but the fork copied the file in on the Mac instead (Phase 3, step 3), so this may only verify. | SHA starting `9cd738f3`, mode 0600 |
| 5 | `kebab_apfs_probe=7 kebab_boot_firmware=1 ufsrw=1` (owner flags, `kebab_cryptex_media`, `kebab_nonce_root` must be off; ends in a deliberate panic) | Provisions the original boot-firmware subtree on Preboot (0236) | `KEBAB OWNER FW: provision … (0)` |
| 6 | `kebab_apfs_probe=8 kebab_data_root=1` + four QSEE switches + `ufsrw=1` (deliberate panic on success) | Creates the hardware-backed Data root (0237) | `.hios-data-root-v1` written |
| 7 | `kebab_apfs_probe=9 kebab_data_root=2` + four QSEE switches, `ufsrw` off (deliberate panic on success) | Restores the Data root (0237) | Restore PASS |
| 8a | `kebab_apfs_probe=15 kebab_data_root=2 kebab_file_keys_test=7` | Creates the C/D class bank (0251) | Panics **on purpose**: `KEBAB DEVICE BAG: C/D owner bag durable` |
| 8b | `kebab_apfs_probe=16 kebab_data_root=2 kebab_file_keys_test=8` | Cold-checks the class bank (0251) | Panics **on purpose**: `C/D cold restore verified` |
| 9 | Pinned set, profile `kebab_apfs_tool=2` | Runs Apple's own `newfs_apfs -A -E -W -R d -e -v Data` to add the encrypted Data volume (0255, 0256) | `KEBAB DATA FORMAT: … exactly System/Preboot, no Data` |
| 10 | Pinned set, profile `kebab_apfs_tool=11` | Restores the 9,624-entry Data template (0269) | Template restore PASS (9624 entries) |
| 11 | Pinned set, profile `kebab_apfs_tool=12` | Normal boot. The kernel writes `systembag.kb` on first use (0270–0272). | `MKB_INIT: System Keybag loaded`, `DONE MKB_INIT` |

Other profiles you may want: 3 (cold read-only Data mount), 6 and 7 (read-only fsck runs), 10 (refresh Data proofs), and 13 (cold read-only template check).

How the key-test numbers fit together: patch 0251 requires `kebab_apfs_probe` to equal `kebab_file_keys_test + 8`, and any key test needs `kebab_data_root=2`. Tests 2–6 (probe modes 10–14) are file-key, XTS and keybag proofs that may be optional; try 8a without them first. The normal pinned set's `kebab_file_keys_test=9` with `kebab_apfs_probe=17` follows the same rule.

Notes:
- Rows 2–8 derive keys from your phone's Qualcomm secure hardware, so the outputs are unique to your phone. Don't copy anyone else's files.
- If a row fails, don't skip ahead. Later rows check that earlier records exist and refuse to run otherwise (the fork's `cold restore FAIL (2)` came from running row 9 before rows 2–8).
- Background reading: `docs/DATA-PHASE2-QUALIFIED-0351.md`, `docs/KEYBAGD-BOOTSTRAP-0356.md` and `docs/LOCAL-IDENTITY-AND-PROTECTED-DATA-LIFECYCLE-20261031.md`.

---

## Phase 6: Past Setup to the home screen (2–5 days)

The Setup app stops at the Wi-Fi page because there's no Wi-Fi driver.

1. **Look for a "Continue without Wi-Fi" link** on that page first. The fork asked its user to check but never recorded the answer.
2. **Mark Setup as done in Data,** the way GFander did (`docs/OFFLINE-SETUP-0536.md`). Patch 0410 adds measured, backed-up transactions inside the kernel, and `scripts/tests/offline-setup/make-offline-plan.py` builds the plan. It does three things:
   - merges `SetupDone=true`, `SetupFinishedAllSteps=true` and `SetupVersion=11` into `com.apple.purplebuddy`;
   - moves the old MobileGestalt cache aside so the system rebuilds it;
   - sets four `/chosen` ADT properties to `0/0/1/1` (32-bit little-endian), so the original activation daemon reports a local "Activated" development state. The fork's `make-kebab-adt.py` has an option for this, `--development-activation-profile 20H392`, which needs `--iphone-identity`. Use it rather than editing the ADT by hand.

   Keep `setupMigratorVersion` and the migration state as they are.
3. **Turn off auto-dim and idle sleep.** The official UniXNU skip-setup tool (`unixnu.com/guide/skip-setup`, option `--no-auto-dim`) sets `SBDisableAutoDim`, `SBDontDimOrLockOnAC` and `SBDisableIdleSleep` in `com.apple.springboard`. Its docs say a board without a working idle timer turns the display off after about 30 seconds, which probably explains the fork's black screens. Add these three keys to the same plan.
4. Expect SpringBoard to crash when you swipe. Upstream saw this at stage 0536 and fixed it with the layout and edge-gesture work of stages 0541 and 0544. Stage numbers aren't patch numbers, but those fixes come before the 0609 baseline that `csfix-local` builds on, so they should already be in your patch series. If it still crashes, symbolicate it against the original shared cache as `docs/USERLAND-CRASHES-20261031.md` describes.

**Done when:** a cold boot reaches the icon grid with no input, you can open Settings and go back to the home screen, and the screen stays on for 10 minutes.

**Progress 2026-12-07:**
- **What the fork's Data route actually needs** (read from the source): each Data change is a separate measured plan passed through `/chosen` and applied once before PID 1. The Setup plan uses `/chosen/hios-offline-setup-plan` (packet from `make-offline-plan.py`, ≤128 KiB) and `/chosen/hios-offline-dataark-path`; the kernel runs it from `kern_exec.c` via `kebab_offline_setup_once()`. The MobileGestalt reset and the CA preference have their own plans. `make-offline-plan.py` needs a backup proof JSON (contents + full metadata of fixed files 0, 8, 13, 14: MG cache, `com.apple.purplebuddy.plist`, `/private/var/root/Library/Lockdown/data_ark.plist`, and the System DataArk under `/private/var/containers/Data/System/<UUID>/Library/internal/`). The kernel prints the metadata (`KEBAB OFFLINE PREF/TIMES/OWNER/ACL`) when `kebab_identity_cache_snapshot()` reads a file, but the contents only leave through the framebuffer user client to an on-phone helper. **The repo has no tool that builds the backup proof or puts the plan into the ADT**; those were in the fork's private workbench.
- **Activation profile first (ADT only, no Data writes by us):** `tools/kebab-adt-activation.py` adds the four `/chosen` values (`certificate-production-status`=0, `effective-production-status-ap`=0, `certificate-security-mode`=1, `effective-security-mode-sep`=1, u32le) before `darwinboot-memory-size`, as `make-kebab-adt.py --development-activation-profile 20H392` would, and checks that removing them gives back the input bytes. Output `~/kebab/work/payload/kernel.macho-activation.adt`, 20,616 bytes, `32e9602b…` (the original `c4cf61f0…` is unchanged). In the kernel only `osfmk/arm64/cpu.c` reads one of them (`effective-production-status-ap`=0 enables coresight debug; harmless here because the ADT has no `coresight-reg`, as the fork's notes say).
- **Boot `out/kebab-p6act1.img`** (`5e70de5c…`, run 6 + touch + activation ADT, `logs/p6act1.log`), 15:25: boots to Setup as before; `mobileactivationd` (pid 129) runs and writes its own log on the phone. This boot's screen-off/on worked both ways (`DCS51 399 -> 0` and `0 -> 399`, error 0), so run 6's error 95 is intermittent.
- **Result:** no skip option on the Wi-Fi page. The activation log (captured later) shows why: on this boot `is_devfused_undemoted: false`, `Activation State: Unactivated`. mobileactivationd reads the `/chosen` values through MobileGestalt, whose cache still held the old answers.
- **Read-only export (no kernel change needed):** the kernel's capture protocol 1 (`bsd/dev/kebab_capture_core.h`) streams source 6 = the fixed file table in `kebab_bootdiag.c` (0 MG cache, 8 purplebuddy, 11 springboard, 13 Lockdown data_ark, 14 System DataArk once mobileactivationd has opened it, 15 `mobileactivationd.log.0`, 16 the DataArk ACL record) in CRC-checked chunks over the USB console, and prints `KEBAB OFFLINE PREF/TIMES/OWNER` metadata while it reads. New host tools:
  - `tools/kebab-capture.py`: the protocol client. It drops `@F1 …` command files into kebab-console's send-dir and parses the binary `KFB1` replies from its raw log. Request numbers must fit uint32 (a too-big one is answered with ERROR 22, request 0). Tested on source 1 (5,000-byte pattern exact). Captures go to `captures/` (gitignored: device identifiers).
  - `tools/kebab-offline-proof.py`: builds the fork's backup-proof JSON from one capture run (content + metadata lines + ACL record; refuses if log bytes were dropped). The fork's own `make-offline-plan.py` accepts it.
  - `tools/kebab-adt-offline-plan.py`: adds `/chosen/hios-offline-setup-plan` and `/chosen/hios-offline-dataark-path` to an ADT (checked by removing them again).
- **Files on this phone (15:37):** MG cache 7,980 B (uid 501, gid 0, 0644, class 4); purplebuddy 233 B (`setupMigratorVersion` 12, `UserChoseLanguage`, no `SetupDone`); Lockdown data_ark 382 B (root); System DataArk `/private/var/containers/Data/System/2DD7B102-732C-43AD-B6B3-A5B4270C3901/Library/internal/data_ark.plist`, 515 B, uid 501, gid -2, 0666, one 32-byte ACL. Both DataArks are rewritten every boot (`-BootSessionID`, `-LastBootClockTime`), so the capture must be the last step before the apply reboot.
- **Apply boot `out/kebab-p6apply1.img` (owner-approved, 15:38, booted once):** `captures/apply1/plan-apply.bin`, 2,353 B, `645e15e8…` (13 and 14 byte-identical checkpoints, 0 moved aside, 8 merged with the three keys). Kernel: `KEBAB OFFLINE SETUP: measured transaction result=0`. Then `MobileGestaltHelper` rebuilt the cache, **mobileactivationd logged `should_hactivate: true`, `is_devfused_undemoted: true`, "Hactivation is enabled, short circuiting activation state to Activated", `Activation State: Activated`**, and Setup (purplebuddy) never launched. purplebuddy now reads `SetupDone`/`SetupFinishedAllSteps` true, `SetupVersion` 11, all other keys kept. The originals are on the phone as `*.hios-before-offline-20H392` / `….hios-before-development-20H392`.
- **Never boot an image with the plan again.** Its old hashes no longer match, and the kernel panics before launchd on a refused plan. `boot_b` was switched back to `out/kebab-p6act1.img` (activation ADT, no plan) right after.
- **Cold boot `logs/p6home1.log` (15:43, `kebab-p6act1.img`):** no plan, no Setup process, SpringBoard up (13 surfaces), display idle-off with DCS51 dimming working both ways. **Normal boot image is now `out/kebab-p6act1.img`.**
- **Owner confirmed 15:47: the home screen works** (Power, swipe up), "other than some rendering issues". No SpringBoard crash on swipe (the fork's 0536 SIGABRT is gone; only the usual bluetoothd exit and CommCenter crash). Home-screen animation runs at about 7–13 presented frames/s (copy ~7.5 ms), so CPU drawing at the big cores' minimum clocks is now the limit. The fork listed widget proportions, Control Center centring and red UIKit fallback bars as unfixed at this stage; check whether those are the rendering issues seen here.
- **Rendering issues (owner photos, 15:50):** solid layers are right (icons, text, home grid, swiping between home pages). Blur materials are wrong: the App Library background and folder platters show as solid black or plain white (entering it flashes black, then white), the Today view shows raw wallpaper in its top part and black below, and the App Library search field is a flat light panel. These are CABackdropLayer/material blurs, which a real iPhone draws on the GPU; CoreAnimation's CPU renderer (`-cf`) doesn't produce them. First thing to try: Settings → Accessibility → Display & Text Size → Reduce Transparency (opaque materials, no backdrop blur), and Motion → Reduce Motion (cross-fades instead of zooms, cheaper on the CPU). Whites also look lavender in every photo; possibly the panel, possibly backboardd's colour matrix, which the framebuffer refuses (`sel 55 in 1/72 … -> 0xe00002c7`, kIOReturnUnsupported). Not yet checked in person.
- **Reduce Transparency tried (owner, 15:55): changed, not better.** App Library becomes a flat light background; the folder platters disappear into it, the category labels sit on smudged dark pills, and the search field has a dark shadowed edge. So App Library's vibrancy (blend-mode filters on labels and platters) is also wrong in the CPU renderer, not only the backdrop blur. The fork's docs have no notes on materials or vibrancy (only the red UIKit fallback bars, which it fixed). A real fix needs GPU compositing; workarounds only (Dark Mode may hide the black fallbacks, or just avoid App Library and Today view).
- **Dark Mode (owner, 16:00):** the App Library folder borders become visible; the owner keeps it on. GPU research started (fork status + iOS GPU stack + prior art).
- **Still open for "done":** open Settings and return; keep the screen on 10 minutes (step 3, the SpringBoard auto-dim keys, not applied; the fork's plan core only allows files 0/8/13/14, so `com.apple.springboard.plist` (file 11, 2,106 B, captured) would need its own plan).

---

## Getting back to Android

1. Get to fastboot (console `FASTBOOT`, or the button combination).
2. Switch back to slot A and flash your stock vbmeta backup:
   ```bash
   fastboot --set-active=a
   ```
   ```bash
   fastboot flash vbmeta_a backup-kebab-20261206/partitions/vbmeta_a.img
   ```
3. Boot recovery and **format data**. Userdata is APFS now, so Android can't use it until it's formatted.
4. If slot A won't boot, reinstall the ROM from recovery. For a hard brick, use the MSM tool from Phase 1.

---

## Time budget

| Phase | First time | Notes |
|---|---|---|
| 1. Phone prep | 1 hour | |
| 2. Mac setup | Half a day | Mostly downloads |
| 3. Userdata | 1–2 days | Exact sizing and Preboot layout |
| 4. Boot image | 2–4 days | Firmware choice and boot arguments are the hard part |
| 5. First boots | 3–7 evenings | Includes the 11-boot setup sequence. The order is reconstructed from code, so expect to debug it. |
| 6. Past Setup | 2–5 days | |
| **Total** | **About 2–3 weeks part-time** | Both developers did their iteration with AI coding agents. The repos include `AGENTS.md` and are written for that. Budget a lot more time doing it all by hand. |

## Phase 7: Wi-Fi (QCA6390), started 2026-12-07

**Approach:** transplant the OnePlus 8 HackiOS port's Wi-Fi stack into our kernel, keeping stock 16.7.16 with real AMFI/Sandbox/encrypted Data (see the HackiOS evaluation in the appendix). Donor: [Evsio0n/instantnoodle-xnu](https://github.com/Evsio0n/instantnoodle-xnu) at 7ae24f5 (2026-11-17). Licences: its own code APSL-2.0; Linux ath11k BSD-3-Clause-Clear; FreeBSD LinuxKPI BSD-2-Clause; its MHI host was written from OpenBSD qwx(4)'s description, not Linux GPL code. Read copies of every donor file, the decompiled live DTB (serial/AVB redacted) and the DTBO entries are in `work/wifi-research/` (gitignored).

**Donor stack, hardware to wifid** (lines): `instantnoodle_wifi.c` (748: rails, GCC/GDSC, PHY, link, iATU, BAR) → `hk_wifi.c` (5,156, ~2,200 for PCIe: QRTR, apps-SMMU context, firmware/MAC, PCI lifecycle) → `hk_qmi.c` (1,044) → `hk_lx.c` (681: the ~40-call `lx_os_*` kernel ABI) → `ath11k.o` = Linux 7.0.14 ath11k (unmodified, 20 files, built against FreeBSD 15.1 LinuxKPI headers by `tools/mk-ath11k.sh`) + `wifi/lx/src` (11,218: LinuxKPI runtime + DMA pool, PCI, own MHI host with BHI/BHIe, QRTR over IPCR 20/21, mac80211/cfg80211 replacement with the station, in-kernel WPA2/SAE) → `hk_sta.c` (496) → `hk_net.c` (390: en0) → `hk_apple80211.c` (905: SIOC[GS]A80211 answered in the kernel) → `HKWLAN.cpp` + `MiniIONetworkStack.cpp` (IORegistry stand-ins so wifid uses the ioctl path and configd doesn't wait 5 minutes). HakiOS-only services it leans on: its GIC SPI API, RPMh TCS0/cmd-db/BCM helpers, TLMM helpers, an APFS "small image" firmware loader, loader log/halt.

**8T hardware (live DTB, `work/wifi-research/kebab-live.dts`):**
- WLAN `qcom,cnss-qca6390@b0000000` (L8521): WLAN_EN = TLMM GPIO20 (output high, 16 mA); MSI only (event rings on MSI 1/2); MHI channels 20/21 = IPCR; `cmd_db_name "smpf2"` + `set-wlaon-pwr-ctrl` (`tcs_cmd` 0x0b2e5510); `use-nv-mac`.
- Chip supplies: aon + dig `smpa6` 950 mV; io `smpa4` 1.8 V; rfa1 `smpa5` 1.9 V; rfa2 `smpc8` 1.35 V; antenna switch `ldoc5` 1.8 V. **The OnePlus 8 code also votes `smpf2` (pm8009 S2) 950 mV for "dig"; the 8T's DTBO puts BT DIG on S6A instead, so check before copying that vote.**
- PCIe0 `qcom,pcie@1c00000` (L11175): PARF 0x01c00000, PHY 0x01c06000 (ver 0x44e, 99-entry `phy-sequence`, status 0x814 bit 6), DBI 0x60000000, ELBI 0x60000f20, iATU 0x60001000, config 0x60100000, MEM window 0x60300000; GDSC 0x0016b004; resets PCIE_0_BCR 0x6b000, PHY_BCR 0x6c01c; clocks via GCC vote 0x52008 bits 0–5 (shared with the BT SE6 bit), phy_refgen 0x6f02c, wifi_clkref 0x8c004, TBUs; PCIe rails `ldoa9` 1.2 V and `ldoa5` 0.88 V plus `cx.lvl` ≥ NOM (ARC). PERST# GPIO79, CLKREQ# GPIO80 (`pci_e0`), WAKE# GPIO81 (NORTH tile). MSI: GICD SETSPI 0x17a10040, SPIs 800–831 (edge). IOMMU: apps-SMMU, chip RID 0x100 → SID 0x1c01, IOVA pool 0xa0000000 + 256 MiB.
- Same as the OnePlus 8: the DTBO has six variants (three 8T, three 8/8 Pro) and none overrides WLAN, PCIe0 or the pins.

**Firmware:** `amss.bin` (3,628,672 B), `m3.bin` (266,684 B), `board-2.bin` (231,980 B) from linux-firmware `ath11k/QCA6390/hw2.0` (the Android `amss20.bin` asserts under ath11k, per the donor); not in our backups (modem/vendor/bluetooth partitions weren't backed up). From our `persist` backup: `/bdwlan.elf` (57,908 B, the board data), `/regdb.bin` (19,348 B), MAC in `/qca6390/wlan_mac.bin`.

**What our kernel already has:** RPMh VRM writes through DRV2 TCS1 (`kebab_rpmh_vrm.c`, allow-list only `ldoa13`/`ldoc1`, no ARC; `kebab_vrm_write` boot arg); SOUTH-tile TLMM writes (`kebab_geni.c`), NORTH tile read-only; GCC vote-register writes for SE6 (`kebab_bluetooth.c`); GDSC writes only in the GPU CC code; apps-SMMU read-only (display owns CB5), SMMUv2 programming only for the GPU SMMU; one SPI enabled by hand (`KebabDisplayIrqCore.h`), no MSI; contiguous DMA helpers; VFS/ADT/raw-FAT firmware readers; the USB console command framework. No PCIe, MHI, ifnet or IO80211/IONetworking kexts (so the donor's IORegistry stand-ins won't collide).

**Firmware fetched 2026-12-07 (owner-approved download):** `work/firmware/qca6390/linux-firmware/` (`amss.bin` `8ab2a064…`, `m3.bin` `1921d25e…`, `board-2.bin` `4aa9f0fe…`, from git.kernel.org linux-firmware `ath11k/QCA6390/hw2.0`) and `work/firmware/qca6390/persist/` (`bdwlan.elf` `4a6d6690…`, 57,908 B; `regdb.bin` `32d4c59b…`), each with a `SHA256SUMS`.

**Milestone 1 code: kernel run 8 = run 7 + compat patch `0011-kebab-wifi-pcie-link.patch`** (`tools/patch-kebab-wifi-pcie.py`, new file `tools/kebab_wifi_pcie.c`; `kernel.macho` `44b0d178…`, `prelink.bin` `110d64eb…`, all prelink checks pass, no warnings in the new code; unmuted `edb22061…`). Console commands: `WIFIPCI?` (read-only: GCC, TLMM north pins, resolved RPMh addresses), `WIFIUP` (supplies → WLAN_EN → GDSC/clocks/resets → PARF → PHY sequence → PERST release → link → iATU → enumerate BAR 0), `WIFIDOWN`, `WIFIF2` (optional smpf2). The RPMh table (`kebab_rpmh_vrm.c`) gains the Wi-Fi rails with fixed names/voltages and addresses resolved from the command DB; sends use TCS1, the `kebab_vrm_write` gate and the one-shot lock exactly like VRMON; no rail is ever turned off.

**Boot `out/kebab-p8wifi1.img` (`06fdea57…`, `logs/p8wifi1.log`), 18:14, `WIFIPCI?`:** command DB resolves `smpa6` 0x40200, `smpa5` 0x40100, `smpc8` 0x40400, `ldoc5` 0x41000, `ldoa9` 0x41d00, `ldoa5` 0x41a00, BCM `SN12` 0x50088; **`smpf2` is not in the 8T's command DB** (the OnePlus 8 port's extra rail doesn't exist here; `WIFIF2` will refuse). PCIe 0 free: GDSCR 0x0022f001 (collapsed, off), vote register bits 0–5 clear, all PCIe 0 branch clocks off; PHY refgen and both PCIe TBU clocks already running (someone else's). Pins: WLAN_EN low (ctl 0x1), PERST# low (0x1), CLKREQ# 0x3, WAKE# input high.

**Milestone 1 DONE 2026-12-07 18:17 (owner-approved run, `WIFIUP` on `kebab-p8wifi1.img`, first try):** all seven RPMh commands acknowledged (`smpa6` 950 mV, `smpa5` 1900, `smpc8` 1350, `ldoc5` 1800, `ldoa9` 1200, `ldoa5` 880, each voltage then enable; BCM `SN12` 0x60004001), WLAN_EN high, GDSC on, clocks and resets, PARF, PHY ready, PERST released, **link up after 15 ms at 5 GT/s x1 (LTSSM 0x11), device `17cb:1101` (QCA6390, class 0xff0000), BAR 0 64-bit 1 MB at 0x60300000**. Afterwards `WIFIPCI?`: GDSCR 0xf822f000 (on), votes 0x3f set, config space still answers (0x110117cb), no panic; the UI kept running.

**Milestone 2 code (2026-12-07):**
- No fixed low-memory region exists for Wi-Fi: `cnss_wlan_region` is a 28 MiB CMA pool placed at run time below 4 GiB. So the chip gets a stage-1 SMMU context, IOVA 0xa0000000 + 256 MiB (dt `cnss_pci_iommu_group`), as Android and the donor do.
- **Run 9 = run 8 + `0012-kebab-wifi-smmu-context.patch`** (`tools/kebab_wifi_smmu.c`, `tools/patch-kebab-wifi-smmu.py`): `WIFISMMU?` (read-only: global registers and the match table, no context register read) and `WIFISMMUT` (trial). The first build failed on an undeclared `pmap_find_phys` (declared `extern` as `kebab_ufs.c` does). **Survey on `kebab-p9wifi2a.img` (18:46):** SCR0 0x00270406 (unmatched streams fault, 15-bit streams), 87 SMRs, 74 contexts, 128 pages of 4 KiB before the contexts. Valid SMRs 0–6: stream 0x4a0→ctx 0, 0xc0→1, 0x0→2, 0x20→2, 0x4e0→3, 0xe0→3, 0x820/mask 0x402→**ctx 5 (display)**. First free SMR 7; lowest unreferenced context 4, which the donor never reads on this SoC ("the display's, as it once was"), so the search now starts at 7 (the donor's proven choice).
- Spec for the first firmware handshake: `work/wifi-research/bhi-spec.md` (ath11k sw_reset sequence, MHI/BHI registers, MSI through the SMMU to the GIC SETSPI page with data 800, BHI of the first 512 KiB; success = BHI STATUS 2 then MHISTATUS READY; the EE only turns SBL after MHI contexts and M0). Reference sources in `work/wifi-research/refsrc/`.
- **Run 10 = run 9 + `0013-kebab-wifi-bhi-handshake.patch`** (`tools/kebab_wifi_bhi.c`, `tools/patch-kebab-wifi-bhi.py`; `kernel.macho` `de8f8de3…`, `prelink.bin` `3772893c…`, no warnings in the new files): `WIFIBHI` (SMMU context on and kept, image mapped at IOVA 0xa0000000 and the GICD page as a device page, sw_reset, ASPM off, MSI on, GIC INTID 800–831 disabled + edge, BHI doorbell, poll and log every change), context search from 7, config-space accessors. The image comes from `/chosen/hios-wifi-sbl` (first 512 KiB of `amss.bin`, `97471514…`) in `kernel.macho-wifi-sbl.adt` (545,560 B). **`kebab-p10wifi2.img` (`664c025d…`) boots normally with that larger ADT (19:01);** survey picks SMR 7 / context 7.

**Live runs 2026-12-07 (owner-approved: WIFIUP, IOMMU trial, WIFIBHI):**
- `kebab-p10wifi2.img`, 19:01: `WIFIUP` link up again (15 ms, 5 GT/s, `17cb:1101`). **`WIFISMMUT`: the hypervisor granted SMR 7 → context 7 with our tables** (TCR 0x803519, TCR2 0x38071, CBA2R 0x1), every global and context register read back as written, no faults (FSR 0x400 is the FORMAT field), put back and verified. `WIFIBHI` (first version): BAR 0 read all ones — the endpoint's own COMMAND register had memory space and bus master off (M1 only set the bridge's; Linux does it in `pci_enable_device`/`pci_set_master`). Fixed in 0013. Also found: `WIFISMMU?` while the context was on overwrote the recorded slot/context with the next free ones (would have broken the restore); the survey now keeps its findings local once a pair is chosen, and starts at context 7 (both now in 0012).
- **Run 11** (0012 and 0013 regenerated with those fixes; `kernel.macho` `6c55c3c4…`, `prelink.bin` `66831c06…`, unmuted `74620a96…`), **`kebab-p11wifi2.img` (`52fa26b7…`, `logs/p11wifi2.log`), 19:15: MILESTONE 2 HANDSHAKE WORKS.** Endpoint COMMAND 0x0 → 0x6; TCSR_SOC_HW_VERSION 0x400a0200 (major 2, QCA6390 hw2.0); sw_reset clean; GIC INTID 800–831 disabled, now edge; MSI cap 0x50 (32-bit) control 0x10a → 0x15b (32 vectors, on), address IOVA 0xa0080040, data 800. MHI: REGLEN 0x100, CFG 0x00800080, BHIOFF 0x100, **BHIEOFF 0x224** (the spec's 0x324 guess was wrong; read from the chip), CTRL/STATUS 0. BHI doorbell with the image at IOVA 0xa0000000: **after 46 ms STATUS 0xa4577221 (2 = success, sequence echoed), MSI pending bit for INTID 800 set (the chip's MSI went through the SMMU to the GIC), then MHISTATUS 0x101 (READY, state READY, no SYSERR) and EXECENV 1 (SBL)**; no SMMU faults throughout; UI unaffected. The DMA path, the MSI path and the chip's boot ROM all work on our kernel.
- **Run 12 code (milestone 2c, full firmware):** 0013 regenerated with a new console command `WIFIFW` (`WIFIBHI` keeps stopping at the SBL). After BHI and READY it follows Linux `mhi_ready_state_transition` / the donor's `mhi_host_power_up`. It sets up a 64 KiB control block mapped through the SMMU: 128 channel contexts (LOOPBACK 0/1 and IPCR 20/21 typed as ath11k configures them, all DISABLED), event ring 0 (32 elements, MSI vector 1) and ring 1 (256, vector 2, 1 ms moderation), and a 128-element command ring. It writes CCABAP/ECABAP/CRCBAP, CTRL/DATA base 0 and limit 0xffffffff, and MHICFG NER 2. Each event ring gets its credits (WP = last element) and a doorbell. Then it asks for M0 and pulses the device-wake doorbell. It waits for M0 in the SBL plus the SBL's EE event (or 1 s). Next comes BHIe of the whole `amss.bin` (7 vector entries of 512 KiB, the last 0x75e80; table size 112) until TXVECSTATUS reports 2, then the wait for EE AMSS. Every event element is decoded and logged; event doorbells are rung again every 100 ms. The image now comes from `/chosen/hios-wifi-amss` (the whole file) in `kernel.macho-wifi-amss.adt` (3,649,944 B). It is copied to a 3.5 MiB contiguous buffer, and the first 512 KiB of it serves BHI.
- **Run 12** (`kernel.macho` `e9b7eae2…`, `prelink.bin` `66fe95ce…`, unmuted `b194e142…`, no warnings in the new file), **`kebab-p12wifi3.img` (`5c466334…`, `logs/p12wifi3.log`; payload FAT 1.7 MB free), 19:52: boots normally with the 3.6 MB ADT. `WIFIUP` then `WIFIFW` (19:53): THE QCA6390 RUNS ITS MISSION FIRMWARE, first try.**
  - IOVAs: image 0xa0000000 (3.5 MiB), control block 0xa0380000, MSI page 0xa0390000.
  - BHI again took 46 ms, then READY and EE SBL.
  - MHI: MHICFG 0x02800880 → 0x00020880; CHDBOFF 0x300, ERDBOFF 0x700.
  - M0 asked for → MHISTATUS 0x201 (M0) at once. Control event ring: #0 state change M0, #1 EE change SBL.
  - BHIe of all 3,628,672 bytes (7 pieces): TXVECSTATUS 0x8d289a9b (2 = complete, our sequence) after 75 ms.
  - EXECENV 2 (AMSS) 4 ms later, then event #2 EE change AMSS. The MHI state stays M0.
  - MSI pending 0x3 (vectors 0/1, INTID 800/801), no SMMU faults, no further events in 3 s, no panic, UI unaffected.
  - Still missing from milestone 2's "done when": the QRTR/QMI side. The firmware now waits for the host to start the IPCR channels 20/21 and answer QMI (WLFW: host capabilities, memory request, BDF `bdwlan.elf`, `m3.bin`, then FW READY).
- **Run 13 code (milestone 2d, QRTR):**
  - Memory the chip writes is now mapped uncached. The control block and a new 320 KiB data block get a second, Normal non-cacheable view (`ml_io_map_unmappable(..., VM_WIMG_WCOMB)`), as the donor's `lx_os_radio_memory()` does. The cached view is cleaned once and never used again, so a cache write-back can't undo what the chip wrote in the same line.
  - Event elements are recycled: our WP advances, the context is updated and the doorbell rung.
  - New console command `WIFIQRTR` (after `WIFIFW`). It holds the device-wake doorbell and starts IPCR 20 (out) and 21 (in): the context set ENABLED with a 64-element ring, then START_CHAN (0x12) on the command ring (CRDB 0x70) and the completion on event ring 0. It posts 32 receive buffers of 8 KiB on 21.
  - It decodes and logs every QRTR packet. It answers the chip's HELLO with ours (node 1, v1 header, 52 bytes on channel 20) and RESUME_TX when a confirm is asked, and lists the NEW_SERVER announcements. If nothing came in 3 s it would broadcast HELLO itself.
  - Linux master's QCA6390 table has only IPCR 20/21; our contexts for LOOPBACK 0/1 (from the donor) are harmless and stay DISABLED.
- **Run 13** (`kernel.macho` `778079b5…`, `prelink.bin` `3a07528b…`, unmuted `4b6ee13f…`), **`kebab-p13qrtr.img` (`05c16493…`, `logs/p13qrtr.log`), 21:03–21:04: QRTR WORKS, first try.**
  - `WIFIFW` with the uncached views: mission mode as in run 12. The data block is at IOVA 0xa0391000; no faults.
  - `WIFIQRTR` (21:04): START_CHAN for 20 and 21 each completed with code 1 (success) in under 0.5 ms; both contexts read RUNNING (2).
  - The chip, **QRTR node 7**, said HELLO at once (broadcast). We answered, and it announced **service 69 (0x45, WLFW) version 1 instance 1 at node 7 port 1**.
  - 2 packets in, 1 out; M0 throughout; no SMMU faults, no panic, UI unaffected.
  - **Next (2e): the QMI WLFW client** on that port, following ath11k `qmi.c`: indication register, host capabilities, the firmware's memory request and our answer, target capabilities, BDF (`bdwlan.elf`), M3 (`m3.bin`), then wait for FW READY. That reaches milestone 2's "done when".
- **Run 14 code (milestone 2e, QMI):**
  - New console command `WIFIQMI` (after `WIFIQRTR`), a hand-written WLFW client in ath11k's order (`ath11k_qmi_event_server_arrive`).
  - Message layouts come from qwx(4)'s `qmi_elem_info` tables (`refsrc/obsd_sys_dev_ic_qwx.c`, ISC). IDs and constants come from Linux master `ath11k/qmi.h` and `soc/qcom/qmi.h`, read 2026-12-07. QCA6390's `hw_params` come from `refsrc/..._ath11k_core.c`.
  - QMI over QRTR DATA from our port 0x4000 to WLFW (node 7, port 1): a 7-byte header, then TLVs.
  - The sequence:
    1. IND_REGISTER 0x20: fw_ready, client id 0x4b4e454c, request_mem, fw_mem_ready, fw_init_done, cal_done.
    2. HOST_CAP 0x34: one client; nm_modem 0x1e (CSTATE, internal sleep clock, global reset, PME D3cold); BDF, M3 and M3-cache support; cal_done 0; mem_cfg_mode 0.
    3. Wait for REQUEST_MEM 0x35. Each segment gets contiguous memory mapped at a size-aligned IOVA, through the new `kebab_wifi_smmu_map_aligned` in 0012. If any segment can't be had, it sends ath11k's empty ("delayed") answer and waits for the smaller re-request. Then RESPOND_MEM 0x36, and wait for FW_MEM_READY 0x37.
    4. CAP 0x24: chip, board, SoC, firmware version and build are logged. With no board TLV, board id 0xff.
    5. BDF_DOWNLOAD 0x25: `bdwlan.elf` from persist (57,908 B, ELF type) in 6,144-byte pieces, with file id = board id and total = what is left.
    6. M3_INFO 0x3c: `m3.bin` (266,684 B) copied to 64 KiB-aligned memory, sent by IOVA.
    7. Wait for FW_INIT_DONE 0x38.
  - The donor's notes say its QCA6390 took the modem's `qca6390/bdwlan.elf` (57,932 B) in 10 pieces with board 0xff.
  - The ADT `kernel.macho-wifi-qmi.adt` (3,974,608 B) adds `/chosen/hios-wifi-bdf` and `/chosen/hios-wifi-m3` to the amss one.
- **Run 14** (`kernel.macho` `a57c7aa9…`, `prelink.bin` `179643c0…`, unmuted `5127f84b…`), **`kebab-p14qmi.img` (`d18e3f6c…`, `logs/p14qmi.log`), 21:24–21:25: MILESTONE 2 DONE: FW_INIT_DONE, first try.**
  - `WIFIUP`, `WIFIFW` (mission) and `WIFIQRTR` (WLFW at 7:1) ran as before.
  - `WIFIQMI`: IND_REGISTER succeeded in 0.9 ms. REQUEST_MEM came at once.
  - HOST_CAP succeeded.
  - The firmware asked for 2 segments: 3,522,560 B type 1 (DDR) and 884,736 B type 4 (CAL), no configurations. Both were contiguous on the first try, at IOVA 0xa0400000 and 0xa0800000. RESPOND_MEM succeeded, and FW_MEM_READY came.
  - CAP: chip id 0x0, family 0xb, no board TLV (0xff used), SoC id 0xffffffff, firmware 0x10121492 built 2021-11-04 11:23, 2 MACs, OTP 0x48001e. This matches the donor's notes for the same linux-firmware build.
  - `bdwlan.elf` was taken in 10 pieces. M3 at IOVA 0xa08e0000 succeeded.
  - **FW_INIT_DONE came 16 ms after the first request.** FW_READY didn't come; per the donor's notes it waits for a WLAN mode, which is the driver's job.
  - The firmware's DATA packets ask for confirmation, and we answer RESUME_TX. No SMMU faults, no panic, UI unaffected.
  - **The QCA6390 now runs its firmware, configured, on our kernel without a Linux driver.** What remains is the driver itself: milestone 3, ath11k (copy engines, HTC/WMI, the data path), then milestone 4.

**Milestone 3 plan (2026-12-07): ath11k on our kernel, the donor's way.**

How the donor does it (`tools/mk-ath11k.sh`, `wifi/lx/`, `xnu-build.sh`):
- Linux's `drivers/net/wireless/ath/ath11k` from Linux **7.0.14**, unmodified, plus `ath/spectral_common.h`. Its LinuxKPI 802.11 headers follow mac80211 of Linux 7.0, so the driver has to match. Only 21 of the driver's files are built: core hal qmi ce hw fw htc wmi mac reg peer dp dp_rx dp_tx hal_rx hal_tx dbring p2p pci pcic mhi. Anything they call in the unbuilt files becomes a logging stub returning 0, listed in `out/stubs.txt`.
- It compiles against FreeBSD **15.1-RELEASE**'s LinuxKPI headers and the kernel headers under them, with the donor's 8 header patches (`wifi/lx/patches`).
- On top sits the donor's runtime `wifi/lx/src` (APSL-2.0, 11,218 lines): base (locks, work, timers, memory, firmware), bus/PCI, `lx_mhi.c` on its own MHI host `mhi_host.c` (the sequence we proved in runs 12–14), and `lx_80211.c`. That last one replaces mac80211/cfg80211 with a station, scanning and in-kernel WPA2/SAE.
- Everything is linked into one `ath11k.o` exporting `lx_prepare/start/stop/transmit/suspend/resume`. Below it, it asks the kernel only for ~40 `lx_os_*` calls (`bsd/sys/hk_lx.h`), Linux's QMI helpers (`qmi_*`, in the kernel's `hk_qmi.c` over `hk_qrtr_*`), and a few libc names. The kernel's make links it in through a variable (`HK_OBJECTS`).

What the ~40 kernel calls map to here:

| Donor kernel service | Ours |
|---|---|
| memory, threads, locks, sleep/wakeup, time, random, print | XNU as is (`kalloc_data`, `kernel_thread_start`, `lck_mtx`, `assert_wait`, `read_random`, `printf` + USB log) |
| `lx_os_radio_memory` (contiguous, uncached second view, radio address) | M2's `contiguous()` + `ml_io_map_unmappable(WCOMB)` + `kebab_wifi_smmu_map` (proven on runs 13–14) |
| `lx_os_map_registers`, PCI config/BAR | `ml_io_map`; `kebab_wifi_pcie_cfg_read/write` (add 8/16-bit widths); BAR 0 at 0x60300000 (M1) |
| `lx_os_irq_msi`/`attach`/`enable`/`count` (the donor has a GIC SPI API) | MSI to the GICD SETSPI page as in M2. Interrupts are **polled first**: a thread reads GICD ISPENDR25 (INTIDs 800–831) every ~1 ms, clears and dispatches. Real SPI routing is for milestone 5. |
| `lx_os_firmware` (the donor's APFS image) | ADT `/chosen`: `hios-wifi-amss`, `hios-wifi-m3`, and `board.bin` → `hios-wifi-bdf` (`bdwlan.elf`, as the donor's native-BDF rule; proven on run 14) |
| `lx_os_radio_address` (persist MAC) | a new ADT property from persist `/qca6390/wlan_mac.bin`; never printed |
| QRTR/QMI (`hk_qrtr_core.c`, `hk_qrtr_mhi.c`, `hk_qmi.c`, 1,576 lines APSL) | port them as they are, credited. Our hand QMI in `kebab_wifi_bhi.c` stays as a diagnostic. |
| `lx_os_option` (boot args) | fixed defaults: the boot-args budget is 604/608 bytes |
| `lx_os_net_*`, `lx_os_station*`, `lx_os_network` | logging stubs now; milestone 4 (`hk_net.c`, `hk_apple80211.c`, `hk_sta.c`, `HKWLAN.cpp`) |
| `lx_os_rproc_boot` (WCN6750 DSP) | not used (the QCA6390 is on PCIe) |

Steps:
0. **Room in the boot image (check first).** The payload FAT is 64 MiB with 1.37 MB free (prelink 60.6 MB, ADT 3.97 MB). `ath11k.o` plus glue is likely ~2 MB. `kebab-bootimg.sh` allows a payload region of 0x4300000 (67 MiB), so try a 67 MiB FAT with one boot-only flash (no other change). Fallback: move `amss.bin` out of the ADT, and have the driver read it with our VFS firmware reader once user space is up.
1. **Fetch and audit (downloads need your OK):**
   - `linux-7.0.14.tar.xz` from `https://cdn.kernel.org/pub/linux/kernel/v7.x/` (157,262,664 B, 150 MiB; donor's SHA-256 `de9999b7…`).
   - `src.txz` from `https://download.freebsd.org/releases/amd64/15.1-RELEASE/` (253,039,000 B, 241 MiB; donor's SHA-256 `cf5762da…`).
   - Both go to the Mac (118 GiB free); sizes were checked with HEAD requests. Each SHA-256 is checked against the donor's pin.
   - Only `ath11k/`, `spectral_common.h` and the FreeBSD `sys/` subset the script lists are extracted. Every file's licence is checked as the script does (BSD-3-Clause-Clear / ISC; FreeBSD BSD-2-Clause). Nothing goes in git.
2. **Build `ath11k.o` on the Mac**, with no kernel change and no phone run. Adapt `mk-ath11k.sh` to Apple clang (`-target arm64-apple-ios16`), `ld -r` and `xcrun llvm-nm`, with the donor's `wifi/lx` (commit 7ae24f5). Our kernel headers stand in for `hk_lx.h`/`hk_qmi.h`. **Done when** it links and `stubs.txt` names only unbuilt parts. Record its size, which decides step 0.
3. **Kernel glue, compat patch 0014:**
   - `kebab_lx.c` (the table above), the ported QRTR/QMI helpers, the IRQ polling thread, and the files and MAC from the ADT.
   - The link hook: an object list added to the kernel's final link, like the donor's `HK_OBJECTS`.
   - Console command `WIFIATH`: after `WIFIUP`, it starts ath11k's PCI probe. It refuses if `WIFIFW` ran this boot, because both claim the chip and the SMMU context.
   - Check the radio page-table pool (48 × 4 KiB covers 92 MiB of IOVA) against what ath11k allocates, and grow it if needed.
4. **Runs:**
   - Expected order: MHI mission (as run 12), QMI FW_INIT_DONE (as run 14), then the new parts: `ath11k_core_qmi_firmware_ready`, CE/HTC connect, WMI ready, WLAN mode, the radio registered with `lx_80211`, and a scan.
   - **Done when** a scan lists networks on the console. Logs stay out of git; the plan records only counts, channels and signal strength, not network names.

Risks:
- Image size (step 0).
- Polled interrupts. ath11k's WMI/HTC timeouts are seconds and polling adds ~1 ms, so this is probably fine.
- DMA volume and IOVA page tables.
- Anything the donor's runtime needs beyond `lx_os_*`, which step 2 will show.
- The radio running warm: watch the phone during scans.

Licences: ath11k BSD-3-Clause-Clear, `spectral_common.h` ISC, FreeBSD LinuxKPI BSD-2-Clause, the donor's `wifi/lx` and `hk_*` APSL-2.0 (headers kept, credited), qwx ISC. All fit our APSL kernel patches.

**Milestone 3 progress (2026-12-07 evening):**
- **Step 1 DONE (owner-approved download, 21:55).**
  - `linux-7.0.14.tar.xz` (157,262,664 B) and FreeBSD 15.1 `src.txz` (253,039,000 B) are in `~/kebab/work/ath11k/` on the Mac. Both SHA-256s equal the donor's pins (`de9999b7…`, `cf5762da…`).
  - Unpacked: `ath11k/` (71 files; 69 BSD-3-Clause-Clear, the rest and `spectral_common.h` ISC, each checked) and the FreeBSD `sys/` subset (66 MB). The donor's 8 header patches applied cleanly.
  - The donor's `wifi/lx` and `hk_{lx,qmi,sta}.h` are copied to `~/kebab/work/ath11k/donor/`. Nothing is in git.
- **Step 2 DONE: `tools/kebab-mk-ath11k.sh`.** It is the donor's `mk-ath11k.sh` adapted to the Mac: Apple clang 21 `-target arm64-apple-ios16.5 -mkernel`, `ld -r`, `shasum`, bsdtar, Apple `patch`, `xcrun llvm-nm`.
  - It builds all 21 driver files and the 8 runtime files with no errors, in 1.5 s.
  - **`out/ath11k.o`: 874,472 B on disk (`e7814151…`), 611,080 B of code and data, 0 stubs** (every ath11k function the 21 files call is among them).
  - It exports only `lx_diagnostic/prepare/start/stop/transmit/suspend/resume`.
  - **It needs from the kernel:** 38 `lx_os_*` calls; 9 QMI names (`qmi_add_lookup`, `qmi_handle_init/release`, `qmi_response_type_v01_ei`, `qmi_send_request`, `qmi_txn_init/cancel`, `hk_qmi_connect`, `hk_qmi_txn_wait_ms`); libc names XNU has (`memcmp memcpy memmove bzero snprintf vsnprintf strcmp strncmp strlen strlcpy`, stack-protector); and its `__DATA,lx_sysinit` section bounds. The list is in `work/wifi-research/ath11k-o-needs.txt`.
  - **Step 0 answered by the size:** ~0.6 MB of code and data plus glue should fit in the payload's 1.37 MB free (the debug info isn't kept in the kernel). Enlarging the FAT to 67 MiB stays the fallback.
- **Next: step 3, kernel glue (compat patch 0014),** implementing exactly that list.
- **Step 3 code: compat patch `0014-kebab-wifi-ath11k-glue.patch`** (`tools/patch-kebab-wifi-ath.py`, new `tools/kebab_lx.c`; 0012 gains `kebab_wifi_smmu_map_pages` and `kebab_wifi_smmu_align`).
  - `kebab_lx.c` implements the 38 calls:
    - Radio memory: one contiguous piece if possible, else page by page (wired pages, a WCOMB view built with `pmap_enter`, and the SMMU mapping page by page).
    - PCI config at widths 1/2/4 (new sub-word accessors in `kebab_wifi_pcie.c`) and BAR 0.
    - Interrupts: MSI to the GICD SETSPI page as in M2. A `wifi-irq` thread checks ISPENDR25 every 1 ms, clears what it takes, masks the vector and calls its function, which re-enables it, as the runtime expects.
    - Firmware and MAC from `/chosen` (new `hios-wifi-mac`: 6 bytes from persist `wlan_mac.bin` `Intf0MacAddress`, never printed).
    - Fixed options: `wifi_lx=2 wifi_scan=1 wifi_dwell=1`.
    - Network/station calls are logging stubs.
  - The donor's `hk_qrtr_core.c`, `hk_qrtr_mhi.c`, `hk_qmi.c` and 7 `hk_*.h` are copied unchanged (provenance line added; the cellular `hk_qmux_nas.inc` include dropped). They're serialized by a recursive lock, and datagrams go through a queue to a `wifi-qrtr` thread.
  - New console command `WIFIATH` (number 82), which runs `lx_start()` on its own thread. It and `WIFIBHI/WIFIFW` refuse each other within one boot.
  - The link needs no makefile patch: `build-xnu-16k-kebab.sh` already appends `$XNU_EXTRA_LD_ARCHIVES` to `LD_KERNEL_ARCHIVES`, so `rebuild.sh` runs with `XNU_EXTRA_LD_ARCHIVES=~/kebab/work/ath11k/out/ath11k.o`.
  - The first build failed on an undeclared `pmap_enter` (it's `MACH_KERNEL_PRIVATE`); fixed with an extern, like `pmap_find_phys`.
- **Run 15** (`kernel.macho` `a4a2f550…` (+733 KB, `_lx_start` from the object, 805 ath11k symbols), `prelink.bin` `bec91cc4…`, unmuted `f2001d3f…`, payload FAT 634,880 B free), **`kebab-p15ath.img` (`ce78d957…`, `logs/p15ath.log`), 22:35: `WIFIUP` then `WIFIATH`: ATH11K RUNS ON OUR KERNEL and gets to QMI.**
  - The 64 MB pool was contiguous (after a `zone_gc`; PA 0x3f8ef0000) at IOVA 0xa0001000.
  - ath11k's PCI probe: `qca6390 hw2.0`, 32 MSI vectors at 0xa0000040, data 800, split MHI 3 / CE 10 / DP 18 as in Linux.
  - ath11k's own sw_reset: ltssm 0x111, mhistatus 0xff04 before reset, as Linux.
  - `firmware-2.bin` is absent, so fw API 1 is used.
  - The donor's MHI host: BHI 46 ms, BHIe 124 ms, mission at 130 ms. QRTR came up, and ath11k's QMI registered indications, sent host caps and got the memory request (2 segments, the same as run 14).
  - **Then the firmware crashed (MHI_CB_EE_RDDM, then SYS_ERROR) right after ath11k's memory answer.** ath11k timed out at 10 s and `lx_start` returned EIO; the polled interrupts had dispatched MHI vectors 5/4/6 times. No SMMU fault, no panic.
  - **Cause (from the runtime's source):** `lx_dma_alloc` aligns offsets *within* the pool ("aligned as Linux promises … the QCA6390's firmware counts on it"). The pool started at 0xa0001000, one page past our MSI page, so every big segment was misaligned by 4 KiB. Run 14's hand-written answer used size-aligned IOVAs and worked.
  - **Fix for run 16:** radio memory now starts at an IOVA aligned to its size's power of two (up to 64 MiB): `kebab_wifi_smmu_align()` in 0012, called by `lx_os_radio_memory`. The pool goes to 0xa4000000.
- **Run 16** (`kernel.macho` `faa78378…`, `prelink.bin` `da57847a…`, unmuted `3c9b1b4c…`), **`kebab-p16ath.img` (`ec8920aa…`, `logs/p16ath.log`), 22:48–22:49: MILESTONE 3 DONE: LINUX'S ATH11K SCANS ON OUR KERNEL, first try after the fix.**
  - Pool at IOVA 0xa4000000 (64 MB, contiguous). The memory answer was accepted, then FW_MEM_READY.
  - Target cap matches run 14 (chip 0x0, family 0xb, board 0xff, firmware 0x10121492, 2021-11-04).
  - ath11k looked for `board-2.bin` (absent) and took `board.bin` (persist `bdwlan.elf`, BDF type ELF, 10 pieces). Then M3, FW_INIT_DONE, firmware start, WLAN config and mode 0 (mission).
  - CE and DP rings set up; HTC services Control, HTT Data and WMI connected; WMI service ready and service ready ext; `wmi init`.
  - Regulatory: country US, FCC, 5 rules (2402–2472, 5170–5250, 5250–5330 DFS, 5490–5730 DFS, 5735–5835).
  - The radio was registered with the persist MAC (never printed; the firmware itself reports only a placeholder).
  - **The driver was up 237 ms after start ("unified ready").**
  - The firmware's description: 1 radio, 2 chains (tx/rx 0x3), up to 68 scan channels, HT 0x381b, VHT 0x7391f9b2, HE on 2.4 and 5 GHz.
  - A 36-channel scan (11 at 2.4 GHz, 25 at 5 GHz; DFS ones passive): **53 access points heard, 13 at 2.4 GHz and 40 at 5 GHz, on channels 1, 2, 6, 7, 36, 40, 48, 64, 100, 120, 132, 140, 149, 153, 157 and 161, at −26 to −90 dBm.** Their names are only in the gitignored log.
  - Then the 11d scan stopped, the vdev was deleted, the firmware stopped and mode 4 (off) was requested. The mode-off reply didn't come within 5 s (`-60`), as the donor's runtime quiets the copy engines first. The channel went away, ath11k's own reset ran, and the driver was down: **`lx_start()` returned 0 after 15,556 ms.**
  - The polled interrupts dispatched MHI vectors 4/2/25 times; no SMMU fault, no panic, UI unaffected.
  - **Next: milestone 4 (iOS sees the network).** `en0` through `lx_os_net_*` (the donor's `hk_net.c`), the station (`hk_sta.c`), the Apple80211 ioctls (`hk_apple80211.c`), the IORegistry stand-ins, and wifid under the real sandbox. Also: the mode-off timeout, real SPI interrupts instead of polling (milestone 5), and a boot that starts the driver without a console command.

**Milestone 4 plan (2026-12-08): iOS sees the network, the donor's way.**

How the donor's iOS side works (`docs/subsystems/wifi.md`, verified there on iOS 16.5 with AMFI and Sandbox stubbed):
- **`hk_net.c` (390 lines):** `en0` made with the kernel's own interface KPI, the way `if_fake.c` makes `feth`: family Ethernet, subfamily Wi-Fi, legacy output model, no Skywalk nexus. Frames out are copied into a queue that one thread hands to `lx_transmit()`; frames in come from the runtime's ring polling through `lx_os_net_input()` into `ifnet_input()`. Link up/down is a `KEV_DL_LINK_ON/OFF` event (configd starts DHCP on it). Every interface ioctl it doesn't know goes to `hk_apple80211.c`.
- **`hk_sta.c` (496):** the station boundary. One thread makes every call into the runtime's station (power, scan, join, leave), one at a time, while askers return at once. It keeps what scans heard for 120 s, as a driver's scan cache does.
- **`hk_apple80211.c` (905):** `SIOCGA80211/SIOCSA80211` answered in the kernel: power, card capabilities, channels, scan request and results, ASSOCIATE (the passphrase as typed; the runtime does WPA2/SAE itself), state, SSID/BSSID/RSSI, plus the events wifid listens for (class 6, subclass 1). Layouts were read from 16.5's IO80211.framework and are checked with static asserts. It logs each request's type and length, never what it carries.
- **`HKWLAN.cpp` (137) + `MiniIONetworkStack.cpp` (114):** an `IO80211Controller` under the platform with an `IONetworkInterface` child carrying `IO80211InterfaceRole = Infrastructure` and no user client. wifid's attempt to open one fails, and it falls back to the ioctl path. configd then makes a "Wi-Fi" service and runs DHCP itself. `IONetworkStack` exists only so configd's interface namer doesn't wait 5 minutes, with SpringBoard behind wifid. We have no IONetworkingFamily or IO80211Family in the prelink (9 roots), so the class names don't collide.
- **The radio must be there at boot:** wifid looks for its device once, as it starts. The donor creates `en0` and the registry entries with the persist MAC before launchd, and brings the radio up beside the system's start. Until the station is there, scans get `EBUSY` and the framework retries.
- The runtime's station mode is the option `wifi_station=1`: `lx_start()` registers the radio, attaches `en0` and offers the station, then returns with the driver up.

Steps:
1. **Kernel, compat patch 0015** (`tools/patch-kebab-wifi-net.py`):
   - The five files from the donor, credited. Edits: the donor's logging calls become `printf` (our USB log keeps working under iOS), the driver name says QCA6390, and the virtio link goes away.
   - `kebab_lx.c`: real `lx_os_net_*` (send queue + `wifi-send` thread, as the donor's `hk_lx.c`) and `lx_os_station*`. Options: `wifi_station=1` in place of `wifi_scan=1`. Block ack and wide channels stay off for now.
   - `kebab_wifi_boot()`, called late in `bsdinit_task` (after the trust-cache load, before launchd): if `/chosen/hios-wifi-auto` is nonzero, it starts `IONetworkStack`, attaches `en0` + HKWLAN with the ADT MAC, then on a thread runs WIFIUP's bring-up and WIFIATH. Without the property, the boot is unchanged.
   - Console command `WIFINET` (83): station state, scan cache size, `en0` counters and the Apple80211 request summary.
2. **Run 17:** the ADT gains `hios-wifi-auto` = 1. Expected: `en0`, HKWLAN and IONetworkStack at boot, then the radio up and the station offered; wifid falls back to ioctls, asks power, capabilities and channels, and scans. **Done when Settings → Wi-Fi lists networks.**
3. **Joining (the owner, on the phone):** the owner picks their own WPA2 network in Settings and types the passphrase. Nothing in the kernel logs it; only lengths are logged. Then DHCP, the Wi-Fi icon, and Safari. **Milestone 4 is done when Safari loads a page.**

Risks:
- **iOS 16.7.16 vs 16.5 layouts.** The request lengths are in the log; the scan request is refused on a size mismatch.
- **The real Sandbox and AMFI** for wifid's ioctls and configd's opening of IONetworkStack (the donor had both stubbed).
- **The bring-up now overlaps the system's start** (it always ran from the console with iOS up before). Fallback: the ADT without `hios-wifi-auto`.
- **The data path is polled** (the runtime looks at the rings every 1 ms), and logging is still verbose.
- Our `/private/var` persists, so joined networks should be remembered across boots. The donor couldn't test that.

**Milestone 4 progress (2026-12-08 morning):**
- **Step 1 DONE: compat patch `0015-kebab-wifi-net.patch`** (`tools/patch-kebab-wifi-net.py`, new `tools/kebab_wifi_net.c`).
  - All seven new or changed files compiled first time.
  - **Build 17:** `kernel.macho` `6834bdf4…`, `prelink.bin` `a55bcbb5…`, unmuted `9e81ed06…` (+65,536 B; the payload FAT has 568,832 B free).
  - **ADT `kernel.macho-wifi-net.adt`** (`753bde6e…`): run 16's plus `/chosen/hios-wifi-auto` = 1.
- **Run 17** (`kebab-p17net.img` `f9dcb1a9…`, `logs/p17net.log`, 08:19): **Wi-Fi at boot works.**
  - `en0` and HKWLAN were made before launchd. WIFIUP and WIFIATH ran on the `wifi-boot` thread.
  - **The station was offered 1,685 ms after `lx_start()`**, before launchd's disabled-list step, with the same 64 MB pool and no fault.
  - configd opened the IONetworkStack stand-in. `WIFINET` showed `en0` made and the station powered and idle.
  - **But wifid never ran (0 requests).** launchd's job for it has `_LimitLoadToDeviceTree = [wlan, marconi-wifi]`. launchd asks the kernel `io_device_tree_entry_exists_with_name` (MIG 2887; `IODTFindMatchingEntries` over the whole IODeviceTree plane), and our ADT has neither name. The donor had its own device tree. Read from the 20H392 rootfs (`087-86698-044.dmg`, mounted read-only on the Mac) and launchd's disassembly. Only wifid uses these names; CommCenter uses `baseband`.
- **Run 18** (same kernel; ADT `kernel.macho-wifi-wlan.adt` `465c3ea0…` = run 17's + an empty `/chosen/wlan` node, made by the new `tools/kebab-adt-node.py`; `kebab-p18wlan.img` `9bb14859…`, `logs/p18wlan.log`, 08:26): **wifid runs and talks to our kernel.**
  - A child of `/chosen` exists in the IODeviceTree plane but never becomes an IOService. So fairplayd's IOService lookup of `wlan` (kind 3 in its boot trace) still finds nothing, as before.
  - wifid (pid 42) found HKWLAN and was refused a user client (`KEBAB MACF OPEN … HKWLAN … NotPermitted`). As the donor designed, it fell back to the ioctl path and stayed up.
  - It asked for CARD_CAPABILITIES (13 B), POWER (24 B), HW_SUPPORTED_CHANNELS (4,824 B), CHANNELS_INFO (10,016 B), CURRENT_NETWORK (1,164 B), STATE and OP_MODE, all answered at 16.5's sizes. SSID, BSSID, CHANNEL, RSSI and AUTH_TYPE got ENXIO (not joined).
  - Refused as in the donor: 96, 97, RSSI_BOUNDS, 383 (4,104 B), HOST_AP_MODE, COUNTRY_CODE, PHY_MODE, RATE, MCS, NOISE, INT_MIT, POWERSAVE, PROTMODE.
  - configd made the same requests. No scan yet: wifid scans when the Wi-Fi list is looked at.
  - **Next:** Settings → Wi-Fi on the phone (step 2's check), then the owner's own join (step 3).
- **Owner, 08:45: "power button doesn't respond" (run 18). The cause is the panel, not Wi-Fi or input.**
  - Every press reached the kernel (`KEBAB KEYS`) and iOS (`KEBAB HID` reports). backboardd switched the display on and off for them (`KEBAB FB POWER request=0/1`).
  - **But the first display-off logged `KEBAB FB PANEL: display off, DCS51 399 -> 0 error 5`, and no panel line came after it.** Runs 16 and 17 had error 0 every time, and nothing else ran in the kernel at that moment.
  - Error 5 is the DSI path's register check failing (the display clock at GCC+0xb00c, the MDSS GDSC/AHB, or the DSI controller's version word). The write goes out before the read-back, so the 0 most likely reached the panel.
  - 0009 marked the panel dark only on success, and display-on restores only a panel marked dark. The failed write also cleared `kebab_brightness_ready`, so later display-offs and iOS's brightness requests were refused. Result: black until reboot. No process crashed (`PROC?`: SpringBoard 26, backboardd 57, wifid 42 since boot).
  - Rebooted with the console's `REBOOT` (08:46). Wi-Fi came up again at boot the same way (station offered after 1,689 ms).
  - **Fix: compat patch `0016-kebab-fb-panel-retry.patch`** (`tools/patch-kebab-fb-panel-retry.py`). Display-off marks the panel dark and keeps the level whatever the write returned, so the next display-on restores it (3 tries, as 0009). Built as kernel 19. Why the register check failed once is still open.
- **Run 18 after the reboot, 08:47–08:56: SETTINGS LISTS NETWORKS AND THE PHONE JOINS THE OWNER'S NETWORK OVER WI-FI.**
  - wifid scanned: 11, 25 and then all channels, at 16.5's 5,456-byte scan request. One scan of 25 channels kept 75 access points (30 at 2.4 GHz, 45 at 5 GHz, 27 on DFS channels). Settings listed them.
  - **The owner picked their network and typed the passphrase.** wifid disassociated, then sent ASSOCIATE (592 B; a 10-byte name, auth 0x1/0x1000, the passphrase as typed, kind 10). The kernel logs only lengths.
  - The runtime joined at 5,240 MHz (channel 48), −39 dBm, **WPA3 SAE** (hunting and pecking), CCMP, protected management frames.
  - Association accepted (status 0); the 4-way handshake finished, with the keys given to the driver 113 ms after association. Then `net: the link … is up`, ASSOCIATE_RESULT 1 (success), and STATE 4 (run).
  - wifid, configd and wifip2pd then read SSID, BSSID, channel, RSSI and auth type, all answered.
  - **The owner's router lists the phone, and traffic flows.** By 08:56 `en0` had sent 105,024 frames (7.7 MB) and received 218,048 (321 MB), none dropped. The data path runs on the runtime's 1 ms ring polling.
  - **But Safari and the App Store show no connection.** The App Store never loaded in the donor's port either (Apple ID and FairPlay: their K11). Safari did work there.
  - Next: kernel 20 = 0015 + 0016 + **0017** (`tools/patch-kebab-net-trace.py`: hk_net's DNS/TCP trace switches from `/chosen/hios-net-names` and `hios-net-trace`, since the boot arguments are full). ADT `kernel.macho-wifi-trace.adt` (`3e25ffeb…`) = run 18's + `hios-net-names` = 1. It shows whether Safari tries the network at all, and the trace goes only to the gitignored log.
  - Owner, after the join: Safari's progress bar stays at its first step, and Settings → Safari is an empty page. `WIFINET` at 09:00: joined at −35 dBm, 105,721 frames queued and all taken by the driver, 0 refused.
- **Run 20** (`kernel.macho` `4fe29dd5…`, `prelink.bin` `741de221…`, unmuted `4216871c…`; `kebab-p20trace.img` `a0cb147a…`, `logs/p20trace.log`, 09:10):
  - The panel fix's normal path works (display off/on twice, error 0). The trace is on (`net: tracing … DNS names and TCP connections`).
  - **iOS rejoined the owner's network by itself after the reboot.** The network and its passphrase are remembered across boots on our persistent `/private/var`, which the donor couldn't test.
  - This time it chose the 2.4 GHz side (channel 2, −34 dBm). SAE, association (station 3) and the handshake succeeded. **Then, right after our message 4, the access point disassociated us (reason 1).**
  - The runtime logged it but finished the join anyway: keys given 34 ms after association, "joined", link up, ASSOCIATE_RESULT 1.
  - The access point then sent deauthentications with reasons 6 and 7 (class 2/3 frames from a station it doesn't consider associated). Our PMF check asked by SA Query, got no answer, and declared the network lost (link down).
  - After that the access point kept sending reason 7 about every 10 s (20 by 09:13). The firmware evidently still sends frames as an associated station: **the runtime's loss path doesn't take the firmware's association down.**
  - Neither run used iOS's private Wi-Fi address (no `en0's address` line), so this isn't an address mismatch.
  - Likely trigger (inference): the router still held run 18's association (the phone rebooted without leaving) and dropped the new one.
  - Two runtime fixes to make (`wifi/lx/src/lx_80211.c`): a disassociation or deauthentication arriving during the join must fail the join, and losing the network must take the firmware's peer/vdev association down.
  - 7 frames sent and 12 received on this boot. No DNS query or TCP connection was traced, because nothing could pass.
  - Owner, 09:14: "Unable to join the network …" (iOS's generic advice after a failed join). **Turning Wi-Fi off and on rejoined properly.**
  - The trace then showed normal life: 68 DNS questions and 27 TCP connections in a few minutes (time, update checks, location, captive check, store bag). iOS discovered encrypted DNS through `_dns.resolver.arpa` (DDR) and connected to public DoT/DoH servers, so later lookups are invisible to the trace.
  - Every `connectx() - failed necp_set_socket_domain_attributes` line is the tracker-domain bookkeeping in `soconnectxlocked` (privacy report). It's logged and ignored; each of those connections proceeded.
- **Safari, run 20 (owner tests):**
  - `http://1.1.1.1` freezes Safari, yet the trace shows port 80, then 443, then a lookup of `one.one.one.one`: the redirect was received and followed.
  - The router's own IP gives a white page after one connection to port 80 and four to 443.
  - `http://captive.apple.com` (plain HTML) also freezes, after its lookup and a connection to 443.
  - **So the network works for Safari, and the fault comes after the data arrives.**
- **Run 21** (kernel 21 = + **0018** `0018-kebab-webkit-report.patch`, `tools/patch-kebab-task-report.py`, new `tools/kebab_task_report.c`: console `WEBKIT?` (84) snapshots every thread of `com.apple.WebKit.*`, MobileSafari and `com.apple.Safari.*` through the existing `kebab_task_threads_report`; `kernel.macho` `80a40386…`, `kebab-p21wk.img` `c9d52013…`, `logs/p21wk.log`).
  - User frames were symbolized with a new shared-cache symbolizer (scratchpad `dsc_sym.py`: split cache, exports, function starts and the `.symbols` locals; our kernel maps the cache unslid). The OS cryptex (`087-86593-047.dmg`) is mounted read-only on the Mac for this.
  - **Snapshot with Safari frozen (09:55):** 6 processes, every thread waiting, none spinning (MobileSafari's main thread had used 4.6 s of CPU since start).
  - **MobileSafari's main thread** waits in `dispatch_sync` under `-[WBSHistoryItem lastVisit]` ← `-[WBSHistory itemVisitedAtURLString:…]` ← `-[History _webView:didNavigateWithNavigationData:]`: recording the visit.
  - History's queue is held by `-[WBSHistoryServiceStore loadWithCompletionHandler:]`, which waits for the History service. Another thread waits behind it in `-[History visitedLinkStore]`.
  - **WebContent's main thread** waits for a synchronous reply from the GPU process (`RemoteRenderingBackend::GetPixelBufferForImageBufferWithNewMemory`, from `PageColorSampler::sampleTop` in `Page::updateRendering`). The GPU process's stream thread is idle. Most likely a consequence: the UI process brokers WebContent's GPU connection, and its main thread is stuck (to be confirmed).
  - **Root cause: Safari's History daemon doesn't exist on this install.** launchd: `Missing executable detected. Job: 'com.apple.Safari.History' Executable: '/System/Cryptexes/App/usr/libexec/com.apple.Safari.History'`, and the same for `webbookmarksd` and `SafariBookmarksSyncAgent`.
  - iOS 16 ships Safari's daemons in the **App cryptex** (`Cryptex1,AppOS` = `087-86715-047.dmg`, 10 MB; trust cache `Firmware/087-86715-047.dmg.trustcache`, 767 B). We staged only SystemOS (Phase 3).
  - Its contents: `usr/libexec/{com.apple.Safari.History, webbookmarksd, webpushd, safarifetcherd, webinspectord, passwordbreachd, AuthenticationServicesAgent}`, `SafariSupport.bundle` (SafariBookmarksSyncAgent), **`MobileSafariSettings.bundle`** (hence the empty Settings → Safari page), the Safari data migrators, usage, Siri and notification bundles. In all 884 files in 164 directories, 4.4 MB (2.1 MB gzip), no symlinks.
  - On the sealed system volume, `/System/Cryptexes/App` is a symlink to `../../private/preboot/Cryptexes/App`, a directory on our writable Preboot, as `OS` is.

**App cryptex plan (proposed 2026-12-08, not started):**
1. **Trust cache:** add `Cryptex1,AppTrustCache` as a third module to `kernel.macho.trustcache` (`tools/kebab-trust-bundle.py`; check its digest against the BuildManifest as for the other two).
2. **One staging boot:** an ADT without the Wi-Fi firmware and with `/chosen/hios-app-cryptex`, a compressed archive of the App cryptex's files (~2.1 MB; the FAT has room once the 3.6 MB `amss.bin` is out for that boot).
3. **Kernel, compat patch 0019:** at boot, if the property is there, write the files under `/private/preboot/Cryptexes/App` with their modes. It is idempotent: it skips files already present with the same size and hash, and logs counts only.
4. **Then the normal Wi-Fi image.** Expected: launchd starts `com.apple.Safari.History` on demand, Settings → Safari has its page, and Safari loads.
- Also queued: the runtime fixes for a disassociation during the join, and for taking the firmware's association down when the network is lost (run 20).

**App cryptex progress (2026-12-08, owner: "Yes, stage it"):**
- **Trust cache:** `tools/kebab-trust-bundle.py --app` adds `Cryptex1,AppTrustCache` as module 2. The path and SHA-384 are read from the BuildManifest (`Firmware/087-86715-047.dmg.trustcache`), and the module rules are the same as before.
  - `work/payload/kernel.macho-app.trustcache`: 68,512 B, `2d97b2a4…`; modules 2,760 + 61 + **30** entries at offsets 16 / 66,280 / 67,768. It passes the ValidTrustCaches port (up to 128 modules).
  - Without `--app`, the tool still writes the current two-module bundle byte for byte.
- **Archive:** `tools/kebab-app-cryptex.py` packs the read-only mounted `087-86715-047.dmg`.
  - 163 directories and 884 regular files (15 of them mode 755), 7,936,372 B of content: the 4.4 MB `du` showed was APFS compression.
  - Archive 8,041,623 B (`2e5be1e5…`) → zlib 1,996,309 B; property `work/hios-app-cryptex.bin` 1,996,357 B, `663a0ae1…`. Every parent precedes its entries (checked with a separate parser).
- **Compat patch 0019** (`tools/patch-kebab-app-cryptex.py`, new `tools/kebab_app_cryptex.c`):
  - In the fork's Preboot maintenance mode 6 (`kebab_apfs_probe=6 kebab_cryptex_dirs=1 ufsrw=1`: Preboot read-write, no Data, no userland; setup row 4 on 2026-12-06), after the mount directories are prepared, it stages `/chosen/hios-app-cryptex` under `/private/preboot/Cryptexes/App`.
  - It checks the header, the zlib stream and the archive's SHA-256, plus each path (relative, no `.`/`..`/`//`). It creates directories with `namei`+`vn_create` on the Preboot mount only, and files with `O_CREAT|O_EXCL`, `IO_SYNC`, exact mode, root:wheel and fsync.
  - It never overwrites: identical files are skipped, different ones refused.
  - The probe's existing `VFS_SYNC` + UFS sync follow, then a deliberate panic `KEBAB APP CRYPTEX: staged on Preboot, durable; no userland started`. Normal mode-17 boots are untouched.
- **Staging ADT:** `kernel.macho-app-stage.adt` (2,017,632 B, `221bccef…`) = `kernel.macho-activation-cc1.adt` + `hios-app-cryptex`. The Wi-Fi firmware is left out to make room in the FAT.
- **Run 22a** (kernel 22 `f5b4a922…`, prelink `c95307e6…`; `kebab-p22stage.img` `ac3dd890…`; setup row 4's 237-byte arguments with a fresh `kebab_qsee_utc`; `logs/p22stage.log`, 10:04):
  - The three-module trust cache was accepted (the boot reached the kernel), and Preboot mounted read-write (`readonly=0`). Proof PASS, mount directories PASS.
  - **Then `Kernel instruction fetch abort at pc 0`, lr in `inflateInit_`.** This kernel's zlib is built with `NO_ZCFUNCS`, so `uncompress()` without allocators calls address 0. It happened before any file was written.
  - `FASTBOOT` over the panic console worked as before.
  - **Fix:** an explicit `z_stream` with kalloc-backed `zalloc`/`zfree` and `inflate(Z_FINISH)`, then a total length check. Built as kernel 23.
- **Run 23a** (kernel 23 `82a6a5bc…`, prelink `09a8516d…`; `kebab-p23stage.img` `0da7ed1a…`, `logs/p23stage.log`, 10:15): **STAGED.**
  - 1,047 entries, SHA-256 `2e5be1e5…` verified; 164 directories made, 884 files (7,936,372 B) made, 0 there before.
  - `durable flush filesystem=0 UFS=0`, then the deliberate panic. `FASTBOOT` over the console worked.
- **Run 23b** (`kebab-p23app.img` `7e1ea50a…` = kernel 23 + the Wi-Fi trace ADT + the three-module trust cache, normal arguments; `logs/p23app.log`, 10:17): a normal boot.
  - **Owner: Safari still freezes. Maps search and the TV app work (apps do reach the network). Location isn't available.**
  - launchd now finds the executables, but **AMFI refuses them: `Launch Constraint Violation (enforcing) … (Constraint not matched) launching … /private/preboot/Cryptexes/App/usr/libexec/com.apple.Safari.History`**. That's 157 refusals for `com.apple.Safari.History`, `webbookmarksd` and `SafariBookmarksSyncAgent`, each failing its own (self) constraint. Nothing outside the App cryptex was refused on runs 16, 21 or 23.
  - **Trust-cache constraint categories (v2 entries, byte 22):**
    - StaticTrustCache 0:170 1:431 2:1,406 3:109 4:428 5:215 18:1;
    - SystemTrustCache 0:49 1:1 2:3 5:8 (`adattributiond` is 1; WebKit's WebContent/Networking/GPU XPC services are 5);
    - **AppTrustCache 1:16 2:14**, with History, `webbookmarksd` and `SafariBookmarksSyncAgent` all 1 (arm64 and arm64e slices).
  - AMFI's rule tables (DER, in the prelinked AMFI around 0x16c4dca) begin every non-zero category's self rule with `$or(on-authorized-authapfs-volume, on-system-volume)`, plus launch-type and validation-category terms.
  - **WebKit's category-5 services run fine from the fork's OS cryptex mount**, a plain read-only APFS `mount()` of the sealed SystemOS volume, no graft, on `KebabBlockStorageDevice` over the Preboot file. So AMFI treats that mount as an authorized authapfs volume.
  - **Loose files on Preboot are on neither kind of volume.** Changing the categories in our trust cache would bypass a code-signing check, which this project doesn't do (working rules).
  - **The way through:** mount the App cryptex disk image itself, exactly as SystemOS is mounted. Stage the unchanged `087-86715-047.dmg` (10,485,760 B) as a Preboot file, add a second `KebabBlockStorageDevice` instance with its pinned size, SHA-256 and volume UUID, and mount it read-only at `/private/preboot/Cryptexes/App` (over the staged loose files, which then stay hidden).
  - The fork's block device (`iokit/Kernel/arm/KebabBlockStorageDevice.cpp`, 927 lines) and `kebab_cryptex_media.c` are written for one pinned SystemOS instance, so this is a real change to its verified storage path.
- **Compat patch 0020** (`tools/patch-kebab-appos-mount.py`; new `tools/kebab_appos_media.c`; `tools/kebab_app_cryptex.c` extended; owner: "Yes, mount it"):
  - The maintenance boot also stages `/chosen/hios-app-cryptex-image`: Apple's unchanged `087-86715-047.dmg` (10,485,760 B, SHA-256 `391f2df3…`, equal to the IPSW member). It's a raw sealed APFS container with one volume, "AppCryptex" `9E10DDA7-90D9-4677-844A-E984BB1CCD0A`. It's written as `/private/preboot/.hios-appos-v1.apfs` (root:wheel, 0600). `tools/kebab-app-cryptex.py --image` makes the property (2,374,568 B).
  - `KebabBlockStorageDevice` gains a file slot: `KebabCryptexSlot` 1 selects the AppOS media (bytes, reads, "Verified AppOS"); slot 0 is SystemOS, unchanged. It also gains `kebab_appos_blockstorage_start/volume`.
  - `kebab_appos_media.c` checks the staged file in full (size, owner, mode, links, SHA-256, NXSB header) and mounts the volume read-only, nosuid, nodev at `/private/preboot/Cryptexes/App` with the fork's own APFS payload, right after SystemOS. It's never fatal.
  - Kernel 24 `ec4c12e0…`, prelink `a8c7443e…`.
- **Run 24a** (`kebab-p24stage.img` `7321bf04…`, ADT `kernel.macho-appos-stage.adt` `0ed78504…`, `logs/p24stage.log`, 10:43): the disk image was written (0), durable flush 0/0, deliberate panic.
- **Run 24b** (`kebab-p24app.img` `3bdc1c18…`, `logs/p24app.log`, 10:45): **the App cryptex mounts.**
  - `KEBAB APPOS MEDIA: original AppOS full SHA/RO identity PASS`; registered; `APFS mount uuid=9E10DDA7-… dev=/dev/disk5s1 status=0`; `original AppOS mounted at /private/preboot/Cryptexes/App read-only PASS`. The boot went on normally.
  - **But AMFI still refuses the same three daemons: 110 `Launch Constraint Violation`s** (SafariBookmarksSyncAgent 50, `webbookmarksd` 51, History 9). Safari still freezes.
  - Owner: Wi-Fi now sometimes reconnects at boot without being toggled.
  - **Conclusion:** a plain read-only mount of Apple's sealed image is *not* an "authorized authapfs volume". That needs the volume's root hash authorized by the boot chain: a graft with the per-device Cryptex1 ticket (`Cryptex1,AppVolume` root hash), which this phone can't have. WebKit's category-5 services pass by another term: one rule block reads `$or(in-tc-with-constraint-category, is-sip-protected, on-authorized-authapfs-volume, on-system-volume)`, and being in the trust cache with a category satisfies that. Category 1 (Safari's launch daemons) has no such term.
  - **The only remaining route is an exception to a code-signing check** (for example, these 30 App cryptex entries' constraint category in our own trust-cache bundle). Under this project's working rules that's the owner's decision, not a default.
  - The App cryptex mount stays: it's the faithful layout, and harmless. The loose files staged by run 23a are hidden under it.
- **Owner, 2026-12-08: "Park Safari".** Milestone 4's network part is done; Safari waits for a way to authorize the App cryptex.
  - `tools/kebab_app_cryptex.c` is now in its 0020 state. `local-changes/0019-kebab-app-cryptex.patch` keeps the 0019 state as it was built.
- **Still open from milestone 4:**
  - ~~The runtime's join/loss handling (run 20)~~: done 2026-12-09, lx-0001 (see "Wi-Fi polish" below).
  - The mode-off timeout at driver stop.
  - Location (no GPS driver, no Wi-Fi positioning).
  - ~~The 1 ms polled interrupts (milestone 5)~~: done 2026-12-09, 0037.
  - ~~2.4 GHz joins dropped by the owner's access point~~: 5 GHz preferred, done 2026-12-09, lx-0002 (see "Band and rejoin" below).
  - ~~iOS doesn't rejoin by itself after a loss (runs 20, 54, 55), even with wifid's DEAUTH query answered (0038).~~ Done 2026-12-09, run 66: the auto-join floor (0043) and the hardware address (0044) were the cause (see "Rejoin after a loss" below).
- **Normal image without the DNS trace:** `kebab-p25wifi.img` (`dcce19fc…`) = kernel 24 + `kernel.macho-wifi-wlan.adt` (Wi-Fi, `/chosen/wlan`, no `hios-net-names`) + the three-module trust cache, normal arguments. It's the image to keep on the phone.


**Wi-Fi polish (owner: "Wi-Fi polish", 2026-12-09): lx-0001 and 0037**

- **How the runtime is changed:** the donor's `wifi/lx` stays as copied on the Mac (`~/kebab/work/ath11k/donor/lx`). `tools/kebab-mk-ath11k.sh` now copies its `src/` to `$B/lx/src`, applies `$B/lx-patches/*.patch` (the repository's `local-changes/lx-*.patch`), and builds from that copy. The copy and its objects are remade when the donor's files or the patches change. The object also exports `lx_station_lose`.
- **lx-0001 (`lx_80211.c`): join and loss.**
  - **A dismissal during the join fails the join.** The "go away" handler sets the answer and reads `joined` under one hold of the runtime's lock. The join reads the answer and sets `joined` under the same lock at its end, so a disassociation or deauthentication either fails the join or finds the network joined and loses it. There's also a check before the keys are given. The join then returns `ECONNRESET` and is tried once more after a second (`boundary_join`).
  - **A lost network is left at once.** `link_lost()` (beacon loss, connection loss, an unanswered SA Query, a protected "go away", a firmware restart) clears `joined` atomically, tells iOS, and queues `loss_runs()` on a new ordered queue, `wifi-loss`. `loss_runs()` takes the station mutex and, if the network is still lost and not yet left, runs `station_leave()`. That sends our deauthentication unless the access point already let us go, drops the keys, deletes the firmware's peer and gives the channel back. It needs its own queue because a job on the runtime's `wifi-80211` queue waiting for that mutex would block the driver's management-frame sending, which a join holding the mutex waits for.
  - `lx_station_lose()`: the console's `WIFILOSS`, a loss as when the beacons stop.
- **0037 (`tools/patch-kebab-wifi-irq.py`): SPIs delivered by the GIC.**
  - `pe_fiq.c`: `kebab_spi_claim(first, count, function, argument)` takes up to 32 SPIs within one word. They must all be disabled, must not overlap another claim or the display's 115, and must lie within `GICD_TYPER`'s lines. Each gets `GICD_IROUTER` = the boot CPU (its MPIDR saved in `pe_init_fiq()`) and priority 0xa0, both read back. `kebab_spi_enable`/`disable`/`pend` act only on claimed SPIs. `sleh_irq()` calls `kebab_spi_dispatch()` after the display's and the GMU's, before the EOI. Up to 4 claims; none given back. The GPU driver would use the same path.
  - `kebab_lx.c`: INTIDs 800–831 are claimed when the first vector is attached. At interrupt level, `irq_fires()` masks the SPI (`ICENABLER`) and wakes `wifi-irq`. The thread runs the runtime's function with the vector masked until `lx_os_irq_enable()` unmasks it at the GIC (Linux's threaded handler with `IRQF_ONESHOT`). An MSI that arrives while its vector is masked stays pending and is delivered on unmask. A vector delivered after the driver masked it is set pending again ("kept"). Every 100 ms the thread checks the pending bits of unmasked vectors ("found by the look"). If the claim is refused, the old 1 ms polling is used.
  - `WIFINET` adds the interrupt counts; console `WIFILOSS` (104).
- **Run 54** (kernel 51 = 0036 + 0037, with `ath11k.o` + lx-0001; `kernel.macho` `84ce8867…`, `prelink.bin` `f346de90…`, unmuted `7ac119a1…`; `kebab-p54irq.img` `cee6b742…`, `logs/p54irq.log`):
  - The claim was accepted: "INTIDs 800..831 are claimed at the GIC". The driver was up 264 ms after its start (309 ms on run 53).
  - **Interrupts:** 326 in the first 32 s while scanning (about 10/s, where the old thread woke 1,000 times a second); 19,480 in 532 s with traffic. **None found by the look and none kept**: every MSI was delivered by the GIC.
  - **Join:** the owner joined at 5,240 MHz, −41 dBm, and used an app: 5,234 frames sent and 8,226 received.
  - **`WIFILOSS`:** the loss was told to iOS (link down, error 60), then "the lost network is left (the access point is told so …)" and "the firmware holds no station of the lost network any more". On run 20 the firmware stayed associated for about 3 minutes, and the access point sent reason 7 every 10 s.
  - **iOS doesn't rejoin by itself after a loss:** for 2 minutes wifid only scanned (14 scan requests). Right after the link event it asks `APPLE80211_IOC_DEAUTH` (29), which we refuse. Run 20 behaved the same. Not a runtime issue: a follow-up for the Apple80211 side.
  - **The owner's first manual rejoin reproduced run 20:** the runtime picked the 2.4 GHz side (channel 2, −35 dBm, the strongest), and the access point disassociated us (reason 1) and deauthenticated us (reason 6) right after our handshake. **New:** "THE ACCESS POINT HAS LET US GO during the join, after the handshake: the join fails" (run 20 reported "joined"). The retry a second later was refused at the SAE commit (status 37, "request declined"), as on run 20, so iOS showed a failed join. The owner's second tap went to the 5 GHz side (channel 48) and joined at once.
  - **Reading:** the access point turns this dual-band phone away from its 2.4 GHz radio (inference: band steering). Every 2.4 GHz join since run 20 was dropped; every 5 GHz join succeeded (runs 18, 54 ×2). The runtime picks the strongest signal, and 2.4 GHz reads a few dB stronger here.
  - **Owner, with a photo: "wait safari works! Takes a while to load but it works!"** Safari showed apple.com (Traditional Chinese store page) on run 54. It's the first page Safari is recorded loading since "Park Safari".
    - AMFI still refuses all three App cryptex daemons on this boot: 231 `Launch Constraint Violation`s (`com.apple.Safari.History` 16, `webbookmarksd` 108, `SafariBookmarksSyncAgent` 107). So Safari now works without them.
    - Likely reading (unverified): History's XPC requests now fail when the spawn is refused, where on run 21 they waited. That would make the slow first load Safari's timeout. Nothing in 0037 or lx-0001 touches this.
    - The photo's vertical lines are the known panel fault.

**Band and rejoin (owner: "Yes, build it", 2026-12-09): lx-0002 and 0038**

- **lx-0002 (`lx_80211.c`): which access point is joined.**
  - `target_score()`: the signal, plus 10 dB for a 5 GHz access point heard at −70 dBm or better, minus 100 dB for the one that let us go during a join in the last minute. It's used in both places a target is chosen: from the scan cache in `station_join()` and while scanning in `heard()`. The join logs the score.
  - `door_in_join()` records the access point that dropped us and passes it over for 60 s, unless nothing else of the network is heard.
  - **The retry also covers "come back later":** when the access point answers the association with status 30 and then never answers, the join is started over once, authentication included (`comeback_seen`). Before this, only a drop during the join (`ECONNRESET`) was retried.
- **0038 (`tools/patch-kebab-wifi-deauth.py`, `hk_apple80211.c`): wifid's `APPLE80211_IOC_DEAUTH` (29) is answered.** It returns 16 bytes: version 1, a reason, and the access point's address. The address is kept when the link comes up and is never printed. The reason is in 802.11 terms: 3 when wifid took the link down, 4 when the beacons stopped (`ETIMEDOUT`, and `WIFILOSS`), 1 otherwise. The runtime passes an errno, not the access point's own code.
- **Run 55** (kernel 52 = 0037 + 0038, `ath11k.o` + lx-0001 + lx-0002 without the comeback retry; `kernel.macho` `4e5c9009…`, `prelink.bin` `e962189b…`, unmuted `177b5c66…`; `kebab-p55band.img` `a3386464…`, `logs/p55band.log`):
  - **Every join chose the 5 GHz side** (channel 48): score −30 (−40 dBm + 10), then −90 and −88.
  - **The first tap after the flash failed:** the access point said "come back in 1024 ms" (it was asking the station it still had from before the reboot, since the flash rebooted a joined phone), then didn't answer three requests (status 30). The join timed out. The owner's second tap joined at once (station number 4).
  - **`WIFILOSS`:** the link went down, and the firmware's association was let go, as on run 54. **wifid now gets its answer** ("wifid gets 29 (DEAUTH), value 0, 16 bytes: answered"), **but it still didn't rejoin:** in 100 s it sent 16 scan requests and no join. So the refused query wasn't what kept iOS from rejoining. The owner's later tap joined first time on 5 GHz.
- **Run 56** (kernel 53 = kernel 52's sources, `ath11k.o` with the comeback retry; `kernel.macho` `00674d94…`, `prelink.bin` `8824ff03…`, unmuted `efef1b3a…`; `kebab-p56back.img` `e3485d85…`, `logs/p56back.log`). Flashed while joined, to repeat run 55's case:
  - **Owner: "Joined first time".** The log shows the case and the retry: "come back in 1024 ms", NO ANSWER (status 30), "the join is tried once more in a second (no answer after its "come back later")", then score −24 (−34 dBm + 10), channel 48, "THE ACCESS POINT ACCEPTS", "THE NETWORK IS JOINED".
- **Build note:** `rebuild.sh` passes `ath11k.o` only as a link input (`XNU_EXTRA_LD_ARCHIVES`), so `make` doesn't relink when only the object changes. Kernel 53's first build came out identical to kernel 52 (`4e5c9009…`). Touching `bsd/dev/kebab_lx.c` in `xnu-work` forced the relink. **After a runtime-only change, touch `kebab_lx.c` before `rebuild.sh`.**
- **Seen, not explained:** in three of the four scans that chose the target while scanning, the 5 GHz side read −88 or −90 dBm, where the cache read −34 to −40 dBm a moment before. At that reading it gets no 5 GHz bonus, so a 2.4 GHz side heard in the same scan would still win. 5 GHz was chosen every time anyway.
- ~~**Still open:** iOS doesn't rejoin by itself after a loss; the decision is inside wifid. Next would be to read what wifid logs after the link event.~~ Done 2026-12-09, run 66 (below).

**Why iOS doesn't auto-join (owner: "Yes, dig into wifid", 2026-12-09)**

- **What wifid does:** after a loss, after a Wi-Fi toggle, after the Auto-Join switch is toggled, and at boot, it scans the known channels (2 and 48), hears both sides of the owner's network (2.4 GHz at −27 to −34 dBm), then scans everything, and never sends `ASSOCIATE`. Boot auto-join hasn't happened since run 20 (runs 26–58: 17–73 scans each). A tap in Settings always gets a join request.
- **wifid's own log can't be copied out (0039 first version, runs 57 and 58, not kept).** The kernel started wifid with `OS_ACTIVITY_DT_MODE=YES` (run 57), then `ACTIVITY_LOG_STDERR=1` and `CFLOG_FORCE_STDERR=YES` (run 58), and copied its stderr to the console, scrubbed. Only wifid's `AssertMacros` lines came (it prints those with `fprintf`). The reason, from `libsystem_trace.dylib` of 20H392: `_os_trace_init` takes those three variables only when `_os_trace_allow_development_env_vars` is set, and that comes from `amfi_check_dyld_policy_self()`, which allows development variables only for processes AMFI lets have them. Apple's wifid on a retail build isn't one, and changing AMFI's answer is a check we don't bypass. **That patch was backed out and isn't kept.** Runs 57–58: kernels 54 (`590b5005…`) and 55 (`8c326847…`), `kebab-p57wlog.img` `7b7f0b2e…`, `kebab-p58wlog.img` `0ca188ce…`.
- **"Wrong password" on a tap (owner, runs 56 and 58: tap the network, then leave Settings at once).** In both, the join had no fresh scan results to choose from, so it scanned for the network itself. That scan heard the 5 GHz side weakly, the 2.4 GHz side won, and the access point disassociated us (reason 1) right after the handshake's first message. SAE had already been confirmed on both sides, so the passphrase was right, but the runtime reported a dropped handshake as `EAUTH`, which iOS shows as "Incorrect password" (`ASSOCIATE_RESULT` 21). Taps made while staying in Settings picked from the cache and chose 5 GHz. Results per run: `ASSOCIATE_RESULT` 21 appears only on runs 56 and 58, so it isn't what first stopped auto-join (runs 26–53 have none). Whether wifid now counts those two results against the network is what the saved record below should show.
- **lx-0003 (`local-changes/lx-0003-kebab-wifi-handshake.patch`, `lx_80211.c`):**
  - A drop during the handshake after SAE is no longer `EAUTH`: it goes through `door_in_join()` ("not a wrong passphrase"), so the access point is passed over for a minute and the join is retried once (`ECONNRESET`), on the 5 GHz side.
  - The 5 GHz bonus is 20 dB at −75 dBm or better (was 10 dB at −70): 10 dB wasn't enough where the 2.4 GHz side reads −27 to −31 dBm and the 5 GHz side −40 to −45.
  - A wrong passphrase with WPA2-PSK, or with SAE (refused at SAE commit or confirm, before the handshake), still returns `EAUTH`.
- **0039 (`tools/patch-kebab-wifi-known.py`, new `bsd/dev/kebab_wifi_known.c`): wifid's saved records, read on the console's `WIFIKNOWN`.** The owner agreed to it ("sure", 2026-12-09) after the log route closed. It reads `/private/var/preferences/com.apple.wifi.known-networks.plist` and the three `SystemConfiguration` Wi-Fi plists (the paths Apple's `BackupAgent2` names), read only, and prints them as hex lines. Before printing, it overwrites byte for byte: the joined network's name (`N`) and its passphrase (`P`), both also in UTF-16 (how a binary plist keeps text that isn't all ASCII), and the phone's Wi-Fi addresses (`M`: the radio's own and the private one of the join, raw and as text). A binary plist still decodes after that. It refuses until a join on that boot, and doesn't print a file that isn't a binary plist. `tools/kebab-wifi-known.py` decodes it on the PC and also hides access points' addresses, other networks' names and any place fields.
- **Run 59** (kernel 57 = kernel 56 + 0039; kernel 56 = kernel 55's sources without the wifid log patch, `ath11k.o` + lx-0003; `kernel.macho` `2872e627…`, `prelink.bin` `00448267…`, unmuted `c8b01e7b…`; `kebab-p59known.img` `9e25e0bb…`, `logs/p59known.log`):
  - **No auto-join at boot** (32 scans, no join request until the owner's tap).
  - **The owner's hit-and-run tap joined first time** ("Joined"): chosen from the cache, score −20 (−40 dBm + 20), 5 GHz, station number 6.
  - **`WIFIKNOWN`:** `com.apple.wifi.known-networks.plist` **doesn't exist** (error 2), nor do `com.apple.wifi-networks.plist` and `com.apple.wifi-private-mac-networks.plist`. `SystemConfiguration/com.apple.wifi.plist` (5,285 bytes, the name overwritten 4 times) holds the legacy list, with the network:
    - Known, `enabled` true, added 2026-12-08 00:49 UTC, last joined at the tap. `networkDisabledReason` "ByClient" by "Preferences" at 2026-12-09 02:53 UTC, probably the owner's Auto-Join toggle that day; it's enabled again.
    - `WiFiNetworkIsAutoJoined` false, `JOIN_EXTENDED_STATUS` −3902. Top level: `JoinMode` "Preferred", `mStageAutoJoin` and `optimizedAutoJoin` true.
    - Its private-address record: generated again at the tap, `NoAssociationWithNewMac` true, `FailureCountThresholdCurrent` 2.
  - **Ruled out: wifid's battery admission check.** `WiFiDeviceManagerEnable` and every automatic association go through `WiFiBatteryManager` (`requestPowerResource::`, `isPowerResourceAvailable:`; an automatic join is cancelled while no resource is claimed). But the manager is only created when `+[CPMSAgent isCPMSSupported]` or libPPM's `PPMClient` finds an `ApplePPM` IOKit service, and `IOMISS?` shows wifid's two `ApplePPM` lookups missing. So there's no manager, and auto-join isn't gated by it.
  - **The likely cause (not yet proved):** 20H392's feature flags turn on `CoreWiFi/UnifiedAutoJoin` and `CoreWiFi/UnifiedKVS`, and `WiFiDeviceManagerEnable` takes the unified auto-join path when the first is on. Unified auto-join keeps known networks in CoreWiFi's key-value store, the preferences domain `com.apple.wifi.known-networks`. On iOS, `/Library/Preferences` points to `/private/var/preferences`, so the missing file means that store is empty: auto-join would have no known network to pick, while a tap passes the network directly. wifid fills the store by a "PNL migration" (to "class C standalone plist" and "unified KVS") that `WiFiMaintenanceTaskManager` schedules as a background task. Either that task never runs on this port, or the store's writes fail.
  - **The migration's schedule** (`-[WiFiMaintenanceTaskManager schedulePNLMigration]`): an XPC activity, `com.apple.wifimanager.ListMigrationActivity`, repeating every hour with a 30-minute grace period, priority MAINTENANCE, allowed on battery, needing class C keys (unlocked since boot), and allowed to wake the device. Maintenance-priority activities run when dasd judges the phone idle. `com.apple.wifi.plist` has no `isWiFiPNLMigrationComplete` key.
- **0040 (`tools/patch-kebab-prefs-list.py`, new `bsd/dev/kebab_prefs_list.c`): console `PREFSLS`**, read only, owner: "Yes, list it". It lists `/private/var/preferences`, its `SystemConfiguration` folder and root's `Library/Preferences` (name, kind, size, mode, owner, modified and created times, data-protection class), and looks for the known-networks store in root's and mobile's `Library/Preferences` too. It reads no file.
- **Run 60** (kernel 58 = kernel 57 + 0040; `kernel.macho` `2cb79d9b…`, `prelink.bin` `be3db254…`, unmuted `592a37ce…`; `kebab-p60prefs.img` `932775f9…`, `logs/p60prefs.log`):
  - **The store isn't anywhere:** not in `/private/var/preferences`, root's `Library/Preferences` or mobile's (error 2 each time).
  - **Preference writes work there:** 12 entries in `/private/var/preferences`, several rewritten this boot (`com.apple.networkextension.*`, `com.apple.networkd.networknomicon`, `com.apple.security.cloudkeychainproxy3.keysToRegister`). `com.apple.captive.plist` was created at 2026-12-08 00:49 UTC, the minute the network was added. `SystemConfiguration/com.apple.wifi.plist` was rewritten this boot.
  - **Every file listed has data-protection class 4 (D)**, in all three folders. The migration writes "class C standalone plist", so whether a class C file can be created here is worth a check.
  - **Root's `Library/Preferences` holds `com.apple.xpc.activity2.plist`** (64 KB, rewritten this boot): the XPC activity scheduler's record. It would show whether `com.apple.wifimanager.ListMigrationActivity` is registered and when it last ran.
  - `/private/var/preferences/Logging` exists (owned by uid 272): where logging configuration for subsystems lives.
- **0041 (`tools/patch-kebab-wifi-known-activity.py`): `WIFIKNOWN` also prints the XPC activity scheduler's record**, `/private/var/root/Library/Preferences/com.apple.xpc.activity2.plist` (file 4), owner: "Yes, read it". `tools/kebab-wifi-known.py` gains `--file` and `--match`.
- **Run 61** (kernel 59 = kernel 58 + 0041; `kernel.macho` `8b9e7b83…`, `prelink.bin` `987a187f…`, unmuted `1fed9604…`; `kebab-p61xpc.img` `ea07423e…`, `logs/p61xpc.log`). The owner joined, then `WIFIKNOWN`:
  - **The record has 1,049 activities with base dates, five of them wifid's** (`com.apple.wifimanager.wcaDownloadActivity`, `HistoricNetworkPerformanceFeedActivity`, `3BarsObserverActivity`, `3BarsCacheObserverActivity`, and `OutdatedListEntriesCleanUpActivity`, the last two touched today). **`com.apple.wifimanager.ListMigrationActivity` isn't there:** wifid has never registered the migration, so the store is missing because wifid never asked for it, not because the scheduler never ran it. Setup Assistant's `com.apple.purplebuddy.finishsetup.*` activities are registered too, one updated at run 59's join.
  - **The missing store probably isn't what stops auto-join (correcting run 59's reading).** `WiFiDeviceManagerStartAutoJoinAndReply` builds the parameters (supported channels, location, mode, trigger, `knownNetworks`) and calls CoreWiFi's `performAutoJoinWithParameters:reply:`. CoreWiFi's auto-join first scans the channels of each known network's access points ("Discovering known networks", "Preparing optimized channel/SSID list"). Every attempt we've logged starts with directed scans on channels 2 and 48, exactly the two in the network's `networkKnownBSSListKey`. So the auto-join manager knows the network, and the rejection comes after discovery, in CoreWiFi's candidate checks. Among the possible messages: "Known network '%@' is not allowed", "Join candidate '%@' is not allowed", "Candidate known network does not match candidate BSS", "Candidate known network is not WPA2 or WPA3", "Skipping network with 'Association Disallowed' attribute", "No matches found".
  - **What our driver refuses on every boot:** `COUNTRY_CODE` (51), both reads and writes (23 times on run 61), and `PHY_MODE` (14) reads (39 times). `CURRENT_NETWORK` (103) gets error 6 while unassociated. The supported-channel lists (27, 254) are answered, every channel as 20 MHz only, while the network's record gives channel 2 as `CHANNEL_WIDTH` 40.
  - The join at the tap chose an access point at score −88, that is a reading too weak for the 5 GHz bonus; it joined anyway.
- **Driver fixes considered and not built (owner: "Driver fixes first", 2026-12-09):**
  - From the request sizes, the framework passes the version word for most requests (`POWER` 24 bytes, `CHANNEL` 16, `RSSI` 52) and the bare field for a few (`CARD_CAPABILITIES` 13, `COUNTRY_CODE` 3, `SSID` 32, `BSSID` 6). So `PHY_MODE` (12) is `{version, supported modes, active mode}`, the country-code read is the code alone, and its 8-byte set is `{version, code}`.
  - **Run 20, which auto-joined, got the same refusals:** `PHY_MODE` 39 times, `COUNTRY_CODE` read 27 times and set 39 times. A diff of every request kind and answer between run 20 and run 61 differs only in `DEAUTH` (answered since 0038) and requests run 61 had no reason to make (`POWER` sets, `BTCOEX_MODE`). The driver's answers haven't changed since auto-join last worked.
  - Channel widths: CoreWiFi's "BSS channel … is not supported" check is made while it builds its scan list, and channels 2 and 48 were scanned, so both passed it.
  - **So what changed is wifid's saved state for the network**, not the driver. The cheapest test is to forget the network and join it again, then reboot, as on run 20, when the network was about 20 minutes old. Comparing `WIFIKNOWN` before (run 61) and after would show which saved field matters.
- **Forget-and-rejoin test (owner: "Yes, forget it", run 61, same boot, then a reboot of the same image, `logs/p61reboot.log`):**
  - The owner forgot the network and joined it again (one ASSOCIATE, result 1). `WIFIKNOWN` then: the record is fresh (added and joined today, 61 keys rather than 73). Gone: `networkDisabledReason`/`ClientName`, `enabled`, `__OSSpecific__`, the usage history, the old router signature. The private-address entry came back with the same values (`NoAssociationWithNewMac` true, `FailureCountThresholdCurrent` 2, `PrivateMacAddReason` 6), and `JOIN_EXTENDED_STATUS` is still −3902.
  - **Wi-Fi off and on: no auto-join.** wifid scanned the network's two channels (2 and 48) and never sent ASSOCIATE.
  - **Reboot: no auto-join either.** About a minute after boot wifid made its discovery scan of the two channels, then only background scans, no ASSOCIATE in over 3 minutes. The keybag had been unlocked before that scan, so this isn't "before first unlock".
  - The keychain layer behaves as on run 20: the kernel's AKS keychain unwraps (selectors 10/11, classes 6–11) all succeed on both runs, with the same counts.
  - **So the network's saved record isn't the cause, nor anything that a reboot clears.**
- **wifid's veto, found in the binary:** wifid installs three callbacks in CoreWiFi's auto-join manager (`setAllowAutoJoinHandler:`, `setAllowKnownNetworkHandler:`, `setAllowJoinCandidateHandler:`, at `0x1000dd1d4`–`0x1000dd2c4`, only when `CoreWiFi/UnifiedAutoJoin` is on). The known-network callback (block `0x1001276f0`) refuses with "Known network profile not suitable for auto-join" when `__WiFiDeviceManagerKnownNetworkSuitabilityCheck` (`0x100109f78`) says no. Its other refusals are about SSID transitions ("private MAC policy not matching", "IP configuration not matching").
  - The suitability check's reasons, each with its own log line: a user-cancelled set; "disabled until first user join"; an infrequently joined public network; captive-detection bypass; the missing-password list; a "problematic" network (`isNetworkInBlacklistedState:state:` and `isNetworkBlacklistedForAutoJoinDueToTrigDisc:rssi:timestamp:`, the trigger-disconnect denylist); "Fully Loaded"; a missing password (keychain fetch); CarPlay; the current network. Which one fires is only in wifid's log.
- **The private address is never applied, on any run:** no `net: en0's address is … now` line in any log, run 20 included. So wifid never hands a locally administered address in ASSOCIATE (offset `0x1fc` as 0015 found it on iOS 16.5), or the field has moved in 16.7. Gemini's report says a healthy record has `NoAssociationWithNewMac` false plus `FailureCountCurrent` and `FirstJoinWithNewMacTimestamp`. Ours has neither of the last two. Run 20 auto-joined without the private address too, so this is probably not the blocker, but it is a difference from stock.
- **Gemini's report** (`iOS 16 wifid Autojoin Diagnostics.pdf`, the owner's, not in the repo), checked against what we have:
  - Its chain A (dasd vetoes the migration, so CoreWiFi has no profile) doesn't fit: the migration activity was never registered (run 61), and CoreWiFi does have the profile (it scans the network's two channels).
  - Its chain B (the 2.4 GHz access point kicks after the handshake, which trips wifid's BSSID or trigger-disconnect denylists) can't explain a fresh boot where no join was attempted before auto-join gave up. Its band-steering reading of the 2.4 GHz kicks (reason 1 after message 4, then a few seconds of refusals) is plausible.
  - Useful: on stock iOS 16 a manual join writes `com.apple.wifi.known-networks.plist` at once. Ours doesn't, even after forget and rejoin.
  - Useful for reading the logs: wifid's `AUTO-JOIN:` and suitability lines are logged at Default level, so `logd` keeps them in `/private/var/db/diagnostics/Persist/*.tracev3`. A `.logarchive` is the contents of `diagnostics/` and `uuidtext/` flattened into one folder plus an `Info.plist`. The Mac runs macOS 27.2, whose `log show` wants `OSArchiveVersion` 5 plus metadata from the archive (Polewczyk's `logarchive_info.py`); Mandiant's `macos-UnifiedLogs` needs no `Info.plist`. CoreWiFi's format strings need `uuidtext/dsc/<uuid>` (about 31 MB); wifid's own are in `uuidtext/<2 hex>/<30 hex>`.
- ~~**Next: wifid's log.**~~ Done 2026-12-09 (0042, run 62), below.

**wifid's log, read (0042, run 62, 2026-12-09): the auto-join floor was +7 dBm.**
- **The reader (0042):**
  - Console `LOGLS` lists `/private/var/db/diagnostics` and `uuidtext`.
  - `LOGGET <offset> <length> <path>` sends one file as base64 lines with a CRC-32. It refuses until a network has been joined on this boot.
  - Log files are sent with their LZ4 chunk sets unpacked (`bv4-` chunks), so the Mac needs no LZ4 step.
  - Before sending, the joined network's name and passphrase are overwritten with letters (raw, UTF-16, and since run 63 as hex three ways), and so are the phone's addresses.
  - About 1.8 MB/s: a 10 MB Persist file unpacks to about 37 MB and takes about 21 s.
- **On the Mac:**
  - `tools/kebab-log-pull.py` rebuilds each file in the layout of a `.logarchive`. It checks the CRC and prints any missing range as a `LOGGET` request.
  - `tools/kebab-logarchive.py` writes the `Info.plist` time references that macOS 27's `log show` needs; without them it shows nothing.
  - Tested first on the Mac's own logs: the unpacked form decodes to exactly the same lines.
- **Pulled:**
  - Persist 0x75 and 0x76 (run 61's reboot, 13:00–13:42), timesync and `version.plist`.
  - wifid's format strings (`uuidtext/F0/919F…`, 414 KB), the shared cache's (101 MB), and that boot's own small one (2.7 MB).
  - Result: 60,698 wifid lines, all decoded.
- **Found:** CoreWiFi's auto-join finds the owner's network on both bands at −29 to −45 dBm ("Found matching network") and refuses it every time: `Join candidate … is not allowed (error=(1 'Below minimum RSSI threshold'))`, 208 times out of 208. No refusal text from wifid's known-network or suitability checks appears.
- **Why, in wifid's binary:**
  - The refusal comes from wifid's own join-candidate handler (block 0x10012897c): `candidate.RSSI < __WiFiDeviceManagerGetAutoJoinThreshold(network)` (0x10010b0a0).
  - That threshold is the device manager's +0x80. Only networks with a bad history get −70 or −65 (+0x84/+0x8c, debug-settable).
  - +0x80 is copied at start from the Wi-Fi device's +0x100. That field is `RSSI_THRESHOLD` from `Apple80211CopyValue(106 = RSSI_BOUNDS)` (0x10004b8d8), with `RSSI_MIN` and `RSSI_MAX` stored alongside.
  - **The device starts +0x100 at +7 (0x100045a64), and the driver refused 106** (`wifid gets 106 (RSSI_BOUNDS), 16 bytes: REFUSED`, once per boot). So every network is below the threshold.
- **The request's layout** (IO80211.framework, `Apple80211GetWithIOCTL` case 106): 16 bytes, `{ u32 version = 1; i32 RSSI_MIN; i32 RSSI_MAX; i32 RSSI_THRESHOLD }`.
- **Run 20 refused 106 too, yet rejoined after a reboot.** Its unified log has already rotated away (the oldest Persist file is from 12:31 on 12-08), so how it did is unknown. A boot at 09:00 on 12-09 (Persist 0x63–0x64) shows the same refusal 147 times.
- **Fix (0043):** `bsd/dev/hk_apple80211.c` answers 106 with −100/−10 dBm as the range and −80 dBm as the floor. That is looser than wifid's own −70/−65 for problem networks.
- **A leak, fixed:** CoreWiFi prints a network's name as hex text (`ssid=…`), which 0042's first version didn't overwrite. The pulled copies were cleaned on both machines, and 0042 now also overwrites the name and passphrase as hex (plain, uppercase, and NSData's spaced form).
- **Run 63** (`kernel.macho` `f2818079…`, `prelink.bin` `2f0fabde…`, unmuted `b5661f5c…`; `kebab-p63rssi.img` `688487d2…`, `logs/p63rssi.log`, 14:24):
  - 106 is answered (`wifid gets 106 (RSSI_BOUNDS) … answered`).
  - **wifid now crashes:** 10 instances in 4 minutes (pids 42, 219, 256 … 365, against one all boot on run 62). Each asks its startup questions again (106, `HOST_AP_MODE`, 96), and each dies right after reading a scan's results. There's no `ASSOCIATE` and no kernel exit line for it.
  - Not the RSSI range: wifid uses MIN/MAX only for a "scaled RSSI" on each scan result (0x10003f4d0, a smooth curve). The likely place is the join path a candidate reaches only once it passes the threshold, which no earlier run ever reached.
  - **Next:** kernel 62 (0042 without 0043) for a stable wifid. Then join, pull run 63's own Persist file, and read wifid's crash lines.
- **Run 64** (kernel 62 = 0042 without 0043; `kebab-p64logs.img` `478853b9…`, `logs/p64logs.log`, 14:31):
  - wifid is stable until a join: the owner's three taps on the known network ("Unable to join") each killed it (pids 42 → 368 → 379 → 390).
  - Each time: the tap, a keychain unwrap (`AKS KEYCHAIN selector=11 class=7`, success), then death, before wifid opens `HKWLAN` and before any `ASSOCIATE`. On run 62 the same tap went: unwrap, two `HKWLAN` opens, `ASSOCIATE`.
  - **So 0043 isn't the cause:** wifid dies whenever it goes to join this network (auto-join on run 63, manual on run 64). The kernel isn't involved before `ASSOCIATE` (`kebab_wifi_known_secret` is called only there). That leaves wifid's saved state for the network, changed after run 62's join.
  - `WIFIKNOWN` and `LOGGET` both refuse until a join on this boot, so the record and the crash lines can't be read yet. Next: forget the network and join it fresh, then pull run 63's and run 64's logs.
- **wifid's crash, read (run 64 after a fresh join; `logs/p64archive` = run 63's boot, `logs/p64barchive` = run 64's):**
  - The fresh join worked (one `ASSOCIATE`, result 1). The log reader then pulled run 63's Persist file (`0x79`) and run 64's (`0x7a`, `0x7b`). The hex form of the name was blanked 327 times, with no readable hex left.
  - **Every death is one exception:** `-[__NSDictionaryM __setObject:forKey:]: object cannot be nil (key: PRIVATE_MAC_ADDRESS_VALUE)`. That's 22 times on run 63 (auto-join; wifid lived about 16 s each time) and 3 on run 64 (the owner's taps). On run 64 it came 4 ms after the Settings app's `ASSOC` request began, after `CURRENT_NETWORK` (103) queries and before any `ASSOCIATE`.
  - **Where:** `__WiFiManagerUpdatePrivateMac` (inside `__WiFiManagerWillAssociateCallback`, `0x100092354`) has branches that put the hardware address into the join's `PRIVATE_MAC_ADDRESS_VALUE` and `PRIVATE_MAC_ADDRESS_IN_USE` without a test (`0x1000930d0`, `0x100093164`). The hardware address is the WiFiManager's `0x1e0`, filled at creation from `MGCopyAnswer("WifiAddressData")` (`0x100062da4`). On this port that answer is NULL (About's "Wi-Fi Address: N/A"). Which saved field sends a join down those branches isn't known; a record that has been joined twice does (run 62's join was its second).
  - **Where MobileGestalt looks** (`libMobileGestalt` `0x19c5716e8`): syscfg `WMac` when a capability says so; `IODeviceTree:/chosen` `mac-address-wifi0`; `local-mac-address` on a device-tree node named `sdio`, `wlan` or `marconi-wifi`. Our ADT has none of them. The MobileGestalt cache has no entry for the key (cache captured on run 47), so it asks each time.
  - **A multi-boot archive shows only its oldest boot:** `log show` printed nothing from run 64's boot until those files got an archive of their own. One boot per archive from now on.
  - **Another privacy slip:** a message-type summary printed three neighbouring networks' names (`AUTO-JOIN: -- <name>` lines). From now on, wifid/CoreWiFi messages are shown only as the format string they match in wifid's or CoreWiFi's binary (`log show --style ndjson`; the binary's constant text), or as counts of named message types. Never as decoded text.
- **0044 (`tools/patch-kebab-wifi-address.py`): the radio's address for MobileGestalt.** `HKWLANStart` (made at the interface's attach, console line ~246, long before wifid) also sets `/chosen`'s `mac-address-wifi0` in the registry, the same 6 bytes as the controller's `IOMACAddress`; the value is never logged. The log reader and `WIFIKNOWN` also overwrite an address as Foundation prints it (`<0a1b2c3d 4e5f>`). Kernel 63 = 0042 + 0043 + 0044.
- **Run 65: auto-join works, after a reboot too** (`kernel.macho` `45b8ccb2…`, `prelink.bin` `f4d7b1ad…`, unmuted `46c6120e…`; `kebab-p65mac.img` `2d220044…`).
  - **First boot** (15:19, `logs/p65mac.log` from 15:29 only, see below; its own log pulled into `logs/p65archive`): wifid was one process all boot. 17 s after it started, CoreWiFi logged `AUTO-JOIN: Joining network`, with no request from Settings, and the round ended with result 1. Later rounds found wifid "Already associated". No exception from wifid.
  - **Reboot of the same image** (15:33, `logs/p65reboot.log`), with the record joined twice (run 64's fresh join, run 65's auto-join), the state that crashed run 63: `ASSOCIATE` 78 s after `fastboot reboot`, with no touch, result 1, `THE NETWORK IS JOINED`. wifid stayed pid 42. Traffic both ways (3,417 frames received in the first two minutes, none dropped), no disassociation.
  - **iOS's private address is used for the first time:** `net: en0's address is a private one, for the network now`, right after `ASSOCIATE`. With `WifiAddressData` NULL, wifid had skipped its private-address setup at start (`0x100062dac`), which is why no earlier run ever handed one over.
  - **Run 20's auto-join is still unexplained.** It had no `WifiAddressData` and a refused `RSSI_BOUNDS`.
  - **Another crash, not Wi-Fi:** the Astronomy lock-screen poster, a background crash loop. See "The Astronomy poster's crash loop" below.
- **`tools/kebab-console.py` took the wrong port:** started while the phone sat in fastboot, it fell back to "any `/dev/ttyACM*`" and opened another USB serial board on this computer (a MicroPython board), keeping it until it was stopped. Nothing was written to it (no command files), but run 65's first ten minutes of console are lost (`logs/p65mac-wrongport.log` is empty). It now opens only USB `1209:0001`, the phone's console.
- **The Astronomy poster's crash loop (owner: "Yes, look into it", 2026-12-09):**
  - **Which process:** `/System/Library/CoreServices/AegirProxyApp.app/PlugIns/AegirPoster.appex/AegirPoster` (`com.apple.NanoUniverse.AegirProxyApp.AegirPoster`), the Astronomy wallpaper (Earth, Moon, Orrery). Found by matching the log's process-image UUID against the `LC_UUID`s on the root file system and the cryptexes (`/tmp/uuidmap.py` on the Mac; the archive only names processes whose string files were pulled).
  - **The stack** (symbolized with `/tmp/dsc_sym.py` against the OS cryptex's shared cache; the cache slide is 0 on this port): PosterKit's `-[PRRenderer scene:willConnectToSession:options:]` asks for a snapshot. ClockKitUI's `-[CLKUIMetalQuadView snapshotInRect:scale:time:]` then renders NanoUniverse's `-[NUNIAegirRenderer renderWithScene:…]`, and `getOrCreateUniformBufferforFrameBufferIndex:` inserts a Metal buffer that is nil into an `NSMutableArray`. With no Metal device every Metal call returns nil, and this is the first place that throws. Just before it, `IOSurfaceSharedEventAddEventListener failed` twice.
  - **Why it loops:** PosterBoard's gallery refresh snapshots every poster extension's descriptors (Emoji, Gradient, Collections, Pride, Unity, Photos, Weather, Extragalactic, Astronomy). The others succeed and are cached on disk. Astronomy's six descriptors never do, so it retries without end. The extension's `Info.plist` requires only `arm64`, and PosterBoard has no GPU check ("Weather & Astronomy" is a gallery section).
  - **Untouched boot (run 65's reboot, `logs/p65barchive`, Persist `0x7e`):** the refresh starts by itself 5 minutes after boot (281 snapshot starts in that minute, then 12 a minute). AegirPoster crashed 60 times from 15:38:35 to 15:43:27, the end of the file, about every 5 s. No other process threw.
  - **Cost:** a launch and a crash every ~5 s, for as long as the phone is on (CPU, battery), and the unified log fills faster, so older evidence rotates away sooner. Run 20's did.
  - **Not fixable inside the extension** (Apple's code, Apple's trust caches). Ways out: a GPU with Metal (the pending GPU decision), or keeping the extension from launching (Astronomy would then be missing or blank in the gallery; it can't render here anyway).
- **Pulling a later boot's log needs that boot's `timesync` file:** with the one pulled on the boot before, `log show` decoded 4 lines.
- **0045 (`tools/patch-kebab-poster-block.py`), owner: "Block it for now":** `exec_activate_image` refuses (`EPERM`) to execute `AegirPoster`, matched by its full path after the usual permission check. The kernel prints `KEBAB EXEC REFUSED` on the first refusal and every 100th. Kernel-only: undo by building without it. Kernel 64 = 0042 + 0043 + 0044 + 0045.
- **Run 66** (`kernel.macho` `18daf182…`, `prelink.bin` `f8838e1f…`, unmuted `2ae14daa…`; `kebab-p66poster.img` `0276a447…`, `logs/p66poster.log`, `logs/p66archive`, 16:06):
  - Auto-join as on run 65: `ASSOCIATE` 75 s after `fastboot reboot`, no touch, private address, wifid one process, traffic both ways.
  - The gallery refresh came at 16:11 (5 minutes after boot, as before; 335 snapshot starts). Astronomy's 60 launches all failed in that minute (`Bootstrapping failed`, then `Finished with error`), and **PosterBoard then stopped**: no message from it from 16:12 to 16:16:42, the end of the pull. On run 65's reboot it had retried 12 times a minute without end, crashing each time.
  - No uncaught exception from any process. Exec lines in 10 minutes: 825 (846 on run 65's reboot), so the loop was a small part of the launches.
  - Astronomy is now missing or blank in the wallpaper gallery. Choosing it would give a blank Lock Screen until there's a GPU.
- **Rejoin after a loss (owner: "Yes, test rejoin", run 66, 16:43):** console `WIFILOSS` twice, 20 s apart, with nobody touching the phone.
  - Each time: link down, the lost network left, wifid's `DEAUTH` query answered, a scan of the network's 2 channels, then **`ASSOCIATE` and result 1, 3 s after the loss**. wifid stayed pid 42, and traffic carried on (6 frames sent during the gap were dropped).
  - Runs 54 and 55 got the same scans and no join. So the cause was the same as at boot: every candidate refused below +7 dBm (0043), and, once one passed, wifid's crash on a saved network (0044).
- **A real outage (owner's phone hotspot, run 66, about 16:47–16:50; the home network's Auto-Join turned off for the test):**
  - The owner joined the hotspot by hand (2.4 GHz, channel 11, a private address of its own), then turned it off for a minute or two and on again.
  - **Off:** the hotspot let us go (disassociation and deauthentication, reason 1). The loss reached iOS, and wifid asked to join it again at once. The driver's directed scans (6 per attempt) didn't find it, so the attempt failed (result 2). A second attempt the same way, with background scans and a passive 36-channel scan between.
  - **On again:** the third attempt found it, now on channel 6 at −18 dBm, and joined (result 1).
  - No touch between the loss and the rejoin, wifid stayed pid 42, no crash. So iOS comes back by itself after a real outage too.
  - Console lines have no times, so the gap isn't measured. One `net: so far` line falls inside it.
  - While the phone is on another network, the log reader blanks that network's name, not the home one. Pull iOS logs only after it's back on the home network.
  - **Then with the home network's Auto-Join back on** (owner: "it auto joined the Wi-Fi after hotspot is off"): the hotspot let us go again (reason 1, then 3). wifid tried the hotspot once (result 2), then joined the home network (result 1) with no touch in between. wifid still pid 42.

**The password prompt comes 10 s late (owner: "it takes quite a while for the password prompt to show up", 2026-12-09)**

- **Seen in run 64's log** (the forget-and-rejoin, read as format strings only):
  - 22:54:37.6: WiFiKit in Settings finds no password in the keychain, and the join fails as "needs a password".
  - Then the activity `Sharing/SFClient/wifiPasswordSharingAvailabilityWithCompletion`, and nothing more from Settings until "Hang detected: 10.05s" at 22:54:47.7. The keyboard and the password field appear right after.
- **The 10 s is Apple's timeout.** `+[SFPasswordSharingService passwordSharingAvailability]` (Sharing) asks `sharingd` whether a nearby Apple device could share the password. It then waits on a semaphore for `dispatch_time(0, 0x2540BE400)` (10 s) and logs "Availability check timed out". WiFiKit calls it on Settings' main thread, so the screen is frozen meanwhile.
- **`sharingd` never answers.** Its handler, `-[SDXPCConnection wifiPasswordSharingAvailabilityWithCompletion:]`, waits on nothing: an entitlement check, a cached value, "PWS availability", then the reply. So the request never reaches it.
  - `sharingd` is alive (pid 60 since boot, run 64 and run 66, `PROC?`).
  - It logged nothing after 16 s from boot (run 64: 71 lines, the last at 22:32:37, then 23 minutes of silence).
- **`bluetoothd` restarts every 10.1 s.** Run 64: 141 launches in 23 minutes, about 50 ms each. Its lines can't be composed (no uuidtext), so they were read at their call sites in the binary. Each run reports no `BT_DEVICE_ADDRESS`, no Bluetooth service in the device tree, and "No valid serial port found (tried cu.bluetooth and uart.bluetooth)", then exits with an error. launchd restarts it (`KeepAlive` `SuccessfulExit = false`).
- ~~**Not proven:** that `sharingd` is stuck waiting on Bluetooth.~~ Proven on run 67 (below; owner: "Yes, dig deeper").
- **0046 (`tools/patch-kebab-sharingd-report.py`): console `SHARINGD?`.** 0018's selection gets a name filter, and `SHARINGD?` runs the same read-only report for the process named `sharingd`. `WEBKIT?` prints as before. Kernel 65 = kernel 64 + 0046 (`kernel.macho` `e21146e4…`, `prelink.bin` `0293549f…`, unmuted `540b6e28…`).
- **Run 67** (`kebab-p67share.img` `99cb3d1f…`, `logs/p67share.log`, `logs/p67share-sd1.txt`, 17:05): `SHARINGD?` 90 s after boot.
  - `sharingd` (pid 60) had **3 threads**. The main thread (0.06 s of CPU since boot) waited in `mach_msg` on a reply port of its own: `_SFIsBluetoothEnabled` (Sharing) → `+[CBController controllerInfoWithEndpoint:error:]` (CoreBluetooth) → `xpc_connection_send_message_with_reply_sync` → `_dispatch_mach_send_and_wait_for_reply`.
  - So `sharingd` asks `bluetoothd` early in its startup, synchronously and with no timeout. `bluetoothd` exits about 50 ms after each launch without reading its messages. launchd holds the service's port and keeps the message queued across restarts. The reply never comes and neither does an error, so `sharingd`'s main queue is blocked for good. Every request to it waits, including Settings' password-sharing question.
  - The same pattern as CommCenter on run 7: a daemon with no hardware behind it keeps its launchd services, and requests to them queue for ever.
- **The fix: `com.apple.bluetoothd` added to launchd's disabled list** with 0010's one-shot. A disabled job registers no services, so CoreBluetooth's request fails at once. `bluetoothd` can't do anything without a Bluetooth driver, and it was restarting every 10 s. Undo: a blob back to the 501-byte list (kept on the phone as the backup below).
  - The current list was taken from the CommCenter blob in `kernel.macho-srgb.adt` (its new file, size and SHA-256 checked: 501 bytes, `4531765d…`); run 67's kernel had measured the phone's file as that one ("already-applied"). `tools/kebab-launchd-disabled.py --disable com.apple.bluetoothd` gave 543 bytes (`77e59af5…`), all earlier entries kept. Only one job has that label (`BluetoothUIService` and `bluetoothuserd` are separate jobs, left enabled).
  - `tools/kebab-adt-chosen.py` gained `--replace NAME=FILE`, checked like `--prop`: undoing the edit gives the input bytes. `kernel.macho-srgb-bt.adt` `af9a549d…` (from `d512e390…`), property 581 → 623 bytes.
- **Run 68** (kernel 65 + the new ADT, `kebab-p68btoff.img` `314e54fa…`, `logs/p68btoff.log`, 17:09): `KEBAB LAUNCHD DISABLED: result=17 action=refused`. 0010 backs up to one fixed name, created exclusively, and run 7's backup (Apple's own 459-byte list) is still there. Nothing was written.
- **0047 (`tools/patch-kebab-launchd-backup.py`):** the fixed name is tried first; if it exists, the backup goes to `disabled.plist.hios-before-<the old list's SHA-256, first 8 hex digits>`, also exclusively, and the kernel prints the name. Kernel 66 = kernel 65 + 0047 (`kernel.macho` `e36c3bd6…`, `prelink.bin` `1a0e766f…`, unmuted `d987427d…`). A first draft sized the name buffer for the hashed name only (74 bytes), which would have cut the 80-byte fixed name short; fixed before the build to `sizeof(KEBAB_LAUNCHD_DISABLED_BACKUP) + 8`.
- **Run 69** (kernel 66 + `kernel.macho-srgb-bt.adt`, `kebab-p69btoff.img` `b9f33865…`, `logs/p69btoff.log`, `logs/p69btoff-sd1.txt`, 17:12):
  - `KEBAB LAUNCHD DISABLED: backup …/disabled.plist.hios-before-4531765d: result=0`, then `result=0 action=rewritten-with-backup existed=1 old-bytes=501 new-bytes=543`, read back.
  - Auto-join 78 s after `fastboot reboot`. No `bluetoothd` process.
  - `SHARINGD?` at about 2 minutes: **13 threads; the main thread idles in its run loop** (`-[NSRunLoop run]` from `main`, `mach_msg` on the run loop's port).
  - Two `PROC?` lists a minute apart: no daemon restarting. `sharingd` 60, `rapportd` 82, `nearbyd` 211, `bluetoothuserd` 69 and `findmydeviced` 104 kept their pids; the changes were one-shot jobs and poster extensions after boot.
  - **Owner, tapping a secured network never joined: "Prompt is instant".** The 10 s wait is gone. The image to keep on the phone is now `kebab-p69btoff.img`; the disabled-list property is a no-op on later boots ("already-applied").
- Also seen in the hang, unrelated: `SafariBookmarksSyncAgent` refused at launch (Launch Constraint Violation), the App cryptex case that parked Safari.
- **Research brief for outside help:** `research/gemini-wifid-autojoin.md` (the owner hands it to Gemini). It covers what unified auto-join reads, how to force the migration, dasd's conditions, reading iOS's logs offline, and what the record's values mean.

**Safari's black page and stuck bar (owner's video, 2026-12-09: "the safari window is black but when I pinch it it renders… it varies run-by-run")**

- **From run 66's unified log** (its Persist file pulled on run 69 and decoded on the Mac; format strings only): Safari committed the load 0.4 s after launch, but `-[WKWebView _updateVisibleContentRects:]` kept logging "have not received a commit … after visible content rect update" until the first layer-tree commit, **30.34 s after the load** (16:59:08.111 → 16:59:38.453). The earlier launch in the same log: 30.29 s. The owner's pinch at 16:59:37 just preceded it.
- **Live on run 69** (`WEBKIT?` every 3.5 s for 95 s, `logs/p69btoff-wk.txt`):
  - WebContent's `RemoteLayerTreeDrawingArea::updateRendering` waited in `RemoteImageBufferProxyFlusher::flush()` for the GPU process.
  - The GPU process's renderer (`RemoteDisplayListRecorder::flushContext` → `CA::CG::ContextDelegate::operation_`) waited in `dispatch_sync` on CoreAnimation's render queue. That queue's thread slept in `usleep` inside `CAMetalContextCreate`'s `dispatch_once` (from `CA::CG::AccelRenderer::acquire`). Both were released between 17:59:03 and 17:59:06.
- **The wait** (QuartzCore 20H392, `___CAMetalContextCreate_block_invoke`): `IOServiceGetMatchingServices(IOServiceMatching("IOAcceleratorES"))` every 100 ms (`usleep(0x186a0)`), at most 300 times, then `MTLCreateSystemDefaultDevice`. With no GPU driver, **the first accelerated drawing in each process waits 30 s**. IOMISS: `com.apple.WebKit find-all ProviderClass:IOAcceleratorES x302`, and the same for backboardd at boot.
- **Everything that matches `IOAcceleratorES`** in the 20H392 shared cache:
  - Metal's `MTLRegisterDevices` skips a service without `MetalPluginName` (`getMetalPluginClassForService` returns nil).
  - OpenGL ES's `eagl_init` hands the service to GLEngine; on failure it unloads GLEngine and reports no GL.
  - The rest only read statistics: IOAccelMemoryInfo, GPURawCounter, SpriteKit's and SceneKit's performance statistics, ConditionInducer, DVTInstrumentsFoundation.
- **0048 (`tools/patch-kebab-no-accelerator.py`):** a registered service of class `KebabNoAccelerator`, a subclass of a class named `IOAcceleratorES`, attached to the platform expert next to the CPU scaler.
  - It has no `MetalPluginName` and no user client: opens are refused with `kIOReturnUnsupported`, and the first 16 are logged.
  - Neither the kernel nor its prelinked kexts had a class of that name.
  - Kernel 67 = kernel 66 + 0048 (`kernel.macho` `824f4d39…`, `prelink.bin` `425d7ee0…`, unmuted `e2eb711c…`).
- **Run 70** (`kebab-p70noaccel.img` `7c9ebd1f…`, `logs/p70noaccel.log`, 18:11):
  - No `IOAcceleratorES` miss from any process.
  - Gone from backboardd: 302 `find-all` lookups, 4,136 `find-one`, and as many for `IOAcceleratorESLegacy`.
  - Nothing opened the service. 0048's boot line doesn't reach the USB console (early `IOLog`).
- **Owner: "progress bar is stuck again".** `WEBKIT?` showed two waits, one on the other:
  - MobileSafari's main thread is in `-[WBSHistoryItem lastVisit]`: a `dispatch_sync` onto History's queue, from `-[History _webView:didNavigateWithNavigationData:]`.
  - That queue is held by `-[WBSHistoryServiceStore loadWithCompletionHandler:]`, waiting on a group (`waitForGroupOrStopCondition`) for `com.apple.Safari.History`. AMFI refuses that daemon (the App cryptex case).
  - launchd keeps the request queued across its retries, so neither a reply nor an error comes: bluetoothd's pattern.
  - **Not 0048:** run 69's snapshots show the main thread in that same wait, unmoved (0.99 s of CPU), for all 95 s of the black-page test. That test hit both waits.
  - Run 69's refusals: `SafariBookmarksSyncAgent` 311, `webbookmarksd` 311, `com.apple.Safari.History` 77.
- **The fix: the three refused App cryptex jobs added to launchd's disabled list.** They are `com.apple.Safari.History`, `com.apple.WebBookmarks.webbookmarksd` and `com.apple.SafariBookmarksSyncAgent`, all system LaunchDaemons running as `mobile`.
  - A disabled job registers no services, so Safari's requests fail at once. The daemons can't run anyway.
  - Undo: a blob back to the 543-byte list, which is kept on the phone as the backup below.
  - `tools/kebab-launchd-disabled.py` was run on the 543-byte list (`77e59af5…`, from `launchd-disabled-bt.blob`; run 70 measured it on the phone as "already-applied"). Result: 703 bytes (`afba2b9d…`), 8 → 11 entries, none changed.
  - `kernel.macho-srgb-saf.adt` `c6f477d6…` (from `af9a549d…`): the property grows from 623 to 783 bytes.
- **Run 71** (kernel 67 + `kernel.macho-srgb-saf.adt`, `kebab-p71safari.img` `df76eb50…`, `logs/p71safari.log`, 18:22):
  - The kernel wrote the backup `disabled.plist.hios-before-77e59af5` (`result=0`), then the new list (`rewritten-with-backup old-bytes=543 new-bytes=703`).
  - Auto-join 78 s after `fastboot reboot`.
  - **0 Launch Constraint Violations** (run 69: 699). No `IOAcceleratorES` miss.
  - **Owner: "It's the best it's ever been. Previously it mostly load apple.com only, now I tried three and all of them works, and quite a lot faster."** The image to keep on the phone is now `kebab-p71safari.img`.
  - Still seen, not looked at: MobileSafari is refused the CPU scaler once (`open KebabSoftwareScaler type 0 -> 0xe00002e2`), because 0031 admits only backboardd and SpringBoard. Probably Safari's tab snapshots.
  - Safari still has no history and no bookmark sync, because those daemons can't run. That was already so.

**Milestones:**
1. **Power and PCIe link.** Extend the VRM allow-list (S6A, S4A, S5A, S8C, L5C, L9A, L5A) and add ARC for `cx.lvl`; NORTH-tile TLMM writes for GPIO20/79/80/81 (keep BT_EN GPIO21 low, ≥100 ms between them); GDSC, clocks, BCR resets, PARF, the DTB's PHY sequence, LTSSM. Staged console commands. **Done when** config space reads `17cb:1101`. Never touch a PCIe0 register while its GDSC is off (NoC error → crash dump).
2. **IOMMU, MSI, DMA, MHI.** **DONE 2026-12-07 (run 14: FW_INIT_DONE).** Our RAM is above 4 GiB and ath11k uses a 32-bit DMA mask for QCA6390, so the chip needs its own SMMU context (SID 0x1c01, stage-1 4K tables, IOVA below 4 GiB) without disturbing the display's CB5 or the UFS bypass domain. Contiguous DMA pool, MSI to GICD SETSPI (poll first, as the donor also does), MHI host, BHI/BHIe for `amss.bin`, mission mode. **Done when** QRTR/QMI reports the firmware ready.
3. **ath11k.** **DONE 2026-12-07 (run 16: a scan heard 53 access points).** Build ath11k + LinuxKPI + `lx` into our kernel, audit for 4K-page assumptions, deliver firmware. **Done when** a scan prints networks on the console.
4. **iOS.** en0, Apple80211 ioctls, IORegistry stand-ins, wifid under the real Sandbox/AMFI, MAC from persist. **Done when** Settings lists networks, joins WPA2, gets DHCP, and Safari loads a page.
   **Network part DONE 2026-12-08 (runs 17–24).** Wi-Fi starts at boot. wifid runs under the real Sandbox/AMFI. Settings lists networks and joined the owner's WPA3 (SAE) network. DHCP, traffic (321 MB on run 18), auto-join after a reboot, and apps on the network (Maps search, TV). **Safari loads pages, slowly, without those daemons (run 54, 2026-12-09; see "Wi-Fi polish").** **Fast and reliable since run 71 (2026-12-09; see "Safari's black page and stuck bar").** **Safari was parked (owner, 2026-12-08):** its History and bookmark daemons are in the App cryptex, whose launch constraint (category 1) needs a cryptex volume authorized by Apple's per-device ticket. The App cryptex is staged and mounted (0019, 0020), but AMFI still refuses them, and the only route left is an exception to that check, which the owner declined.
5. **Robustness.** Keep system sleep off while Wi-Fi is up at first (the donor's firmware crashes on resume); then sleep, throughput, auto-join.

## Phase 8: CPU clocks and a thermal guard (2026-12-08)

**Why (owner: "CPU clocks first", over the GPU).** The UI is drawn on the CPU (`-cf`). Patch 0008's read-only EPSS report shows the boot firmware's clocks left in place: domain 0 (CPUs 0–3, A55) at step 13 = 1,516 MHz of 300–1,804 (17 steps); **domain 1 (CPUs 4–6, A77) at step 0 = 710 MHz of 710–2,419 (18 steps); domain 2 (CPU 7, prime A77) at step 0 = 844 MHz of 844–2,841 (20 steps).** Nothing in the kernel manages temperature either. On run 25 the framebuffer's perf lines show 10–38 presents/s on the home screen with a frame copy of 7–8 ms.

**What the hardware wants (Linux `qcom-cpufreq-hw`, epss_soc_data):** one write of the step number to the domain's `REG_PERF_STATE` (+0x320); the EPSS firmware sets the voltage itself. The current frequency reads back from `REG_DOMAIN_STATE` (+0x20, ×19.2 MHz), and the frequency table is at +0x100. **Temperatures (our device tree):** TSENS0's status registers at 0x0c263000 + 0xA0 + 4·n (`qcom,tsens24xx`: bits 11:0 signed tenths of °C, bit 21 valid). Sensors 1–4 are the A55 cores, 5–6 the CPU subsystem, 7–14 the A77 cores, 15 the GPU. TSENS1 (0x0c265000) sensor 1 is the Wi-Fi chip. Device-tree trips are at 115 and 125 °C.

**Plan (compat patch 0021, `osfmk/arm64/kebab_cpufreq.c`):**
1. **Governor thread**, every 20 ms. Each CPU's busy fraction is 1 − Δidle/Δwall (`recount_processor_usage`, which counts the idle period in progress); a domain's load is its busiest CPU's. Next frequency = 1.25 × load × current (schedutil-like), straight to the top when load is over 90 %, and down only after 3 quiet periods. Take the lowest table step at or above it.
2. **Thermal guard**, every 100 ms: the hottest valid CPU sensor caps every domain.
   - Below 75 °C: no cap. 75–90 °C: the A77 domains are capped linearly from top to bottom. At or above 90 °C: A77 at their lowest steps, A55 no higher than the boot step. At or above 100 °C: everything at the lowest step, logged loudly.
   - An unreadable sensor counts as hot.
   - Hardware limits (LMh) may also lower the clock; a read-back below the request is logged.
3. **Switch:** `/chosen/hios-cpufreq` (1 = governor; 2 = all domains at their top step, a test only); absent means as today. It starts from the bsdinit hook of 0015, before launchd.
4. **Console `CPU?`** (85): per domain, step and MHz requested and read back, load, cap, and the hottest sensors. Plus one log line every 30 s: average MHz per domain, time at the top, step changes, hottest temperature.
5. **Measure:** the framebuffer's perf lines (presents/s, copy time) on the same home-screen swipes before and after, the temperatures under load, and the owner's feel. If memory turns out to be the limit (the 8 ms copy), L3 and DRAM bandwidth votes are step 2. The OnePlus 8 port found DRAM votes mattered (`ddr_vote`).

Risks: heat (hence the guard, and watching the phone); a firmware limit on the top steps (read back); scheduler interplay (XNU's scheduler doesn't know about the frequency changes; on this kernel it sees one SMP cluster, see "Speed options checked" below).

**Progress (2026-12-08):**
- **Compat patch 0021** (`tools/patch-kebab-cpufreq.py`, new `tools/kebab_cpufreq.c` → `osfmk/kern/kebab_cpufreq.c`). The ADT is `kernel.macho-cpufreq.adt` (`e1c55810…`) = the trace-free Wi-Fi ADT + `hios-cpufreq` = 1.
- **Baseline (run 25, boot clocks 1,516/710/844 MHz, 11:15):** 15 s of continuous home-screen page swipes. 15 windows of 2 s: 5.5–26.5 presents/s, **median 8.9/s**; frame copy 7.2–8.6 ms on average.
- **Run 26** (kernel 25 `ac5677e9…`, prelink `d09497ad…`, `kebab-p26cpu.img` `6dc4e84c…`, `logs/p26cpu.log`, 11:24):
  - The governor started (three tables as above; 38.5 °C at start).
  - **EPSS writes work:** `CPU?` shows step 16 = 1,804 MHz requested and read back on the A55s, and 825 MHz on the A77s. TSENS0 reads 38–45 °C, the Wi-Fi chip 39 °C.
  - **But the A77 caps stood at 4 of 17 and 4 of 19,** and the 30 s summary said "hottest 95.0 C". Single TSENS reads sometimes find the valid bit clear (it drops for a few bus cycles while a reading is stored), and the guard treated each such read as unreadable, that is 95 °C. The caps then climbed back one step per 100 ms. The first summary: average 1,659/1,257/1,225 MHz, at the top 77/25/15 %.
  - **Fix (0021 regenerated, kernel 26):** up to 100 re-reads, as Linux's `get_temp_tsens_valid()` does. A sensor counts as unreadable only after three guard ticks in a row.
- **Run 27** (kernel 26 `13b21b08…`, prelink `3cea2934…`, `kebab-p27cpu.img` `ba7c197c…`, `logs/p27cpu.log`, 11:35): **the governor works as designed.**
  - Caps 16/17/19 of 16/17/19; requests read back exactly; 39–47 °C at idle.
  - At idle the A55s carry the load (75 % busy at 1,804 MHz) and the A77s idle low (14 % and 1 %): XNU's scheduler puts most work on cores 0–3.
  - **The same 15 s home-screen swipe as the baseline (11:36):** 13 windows of 2 s at 10.4–32.0 presents/s, **median 14.4/s, against 8.9/s at boot clocks (about 1.6×)**. Frame copy averaged 3.2–5.0 ms while swiping (was 7.2–8.6 ms). Clocks mostly 1,804/2,419/2,841 MHz while swiping.
  - 30 s summaries: averages 1,338–1,737 / 1,289–1,798 / 1,223–1,780 MHz; the A55s at the top 65–94 % of the time, the A77s 30–42 % and 17–22 %; **hottest 64.6–70.9 °C**, under the guard's 75 °C. The guard hasn't had to act yet.
  - Owner, on run 26: "it is indeed a bit faster now". **Kept on the phone.**
- **Seen meanwhile (owner, 11:30, photo):** horizontal bands of old content appear "in some places sometimes", Safari included, and go away when the page redraws. (The vertical lines are the known panel fault.)
  - Likely mechanism, not yet proven: the driver queues a frame one deep and copies it at the next vsync, about 8 ms; it reports the displayed surface (selector 83) and completion only then. A frame read while iOS's strip-wise software renderer reuses that buffer, or partial updates applied against the wrong buffer, would leave strips from an older frame that last until a full redraw.
  - Next: log swaps, presents and selector 83 answers with surface ids and times, and catch a banded frame.
- **Bands, 2026-12-08 afternoon (run 31, read-only):**
  - **How frames reach the panel:**
    - iOS double-buffers surfaces 2 and 3 (1125×2436 BGRA, layer 0 only, full-screen rectangles). Each present copies the whole surface, so a lasting band is either in iOS's surface or left by a copy that overlapped iOS drawing, with no later copy.
    - Dropped swaps occur (for example 17 and 19 both on surface 2; 18 was replaced before the vsync).
    - backboardd never registers for notifications (no selector 72 calls) and never asks for the displayed surface (selector 83). Its first `SwapWait` returned "not found" (0xe00002f0).
  - **The capture tool** (`tools/kebab-capture.py`, source 2 = panel, source 3 = a surface by id) works but runs at about 10 KB/s, about 18 min a buffer, and opens one image at a time. That's too slow to catch the panel and the surface together.
  - **Patch 0023** (`tools/patch-kebab-fb-check.py`) adds two console commands:
    - `FBCHECK`: the last copied swap against the panel, row by row through present()'s mapping. It reports which rows differ, whether they equal the previous buffer, timings, and `SwapWait` outcome counts.
    - `FBREPAINT`: `FBCHECK`, then the vsync timer copies the last swap again.
  - **Interpretation:** differing rows that a repaint clears mean a copy-time problem. A band with no differing rows is in iOS's own surface.
- **Also seen (owner, 2026-12-08 afternoon, photo):** in the app switcher every card except the current app is a solid grey. Those cards are snapshots that iOS renders offscreen, so this is a different failure from the bands.
  - **Fixed 2026-12-08 (run 48):** both candidates were real. SpringBoard was refused the scaler (0031), and the CPU renderer can't draw into the 10-bit snapshot format that the P3 gamut asked for (0032, ADT gamut `sRGB` and a MobileGestalt cache reset). Details below.
  - **Investigation (owner: "App switcher cards", 2026-12-08):**
    - No userland message about snapshots, sandbox denials or scalers reaches the console (only launchd's do).
    - The shared cache has SplashBoard's `XBApplicationSnapshot*` classes, `CARenderServerRenderDisplay`, `_UICreateScreenUIImage`, and `AppleM2ScalerCSCDriver` (the hardware scaler `IOSurfaceAccelerator` opens). That is a candidate, not proof.
    - The fork's IOKit observer only watches FairPlay's daemon (32 events).
    - **Compat patch 0030** (`tools/patch-kebab-iokit-misses.py`) records every IOKit lookup that finds nothing and every open that fails, by process and query, each once with a count. `IOMISS?` prints the table and empties it. Plan: dump, have an app open and the switcher shown, dump again.
    - **Run 43** (kernel 42, `kebab-p43miss.img` ae2255c1…):
      - **The boot dump:** 110 kinds of miss, mostly absent hardware (NFC, cameras, SMC, baseband). backboardd asked for `IOAcceleratorES` 302 times.
      - **The dump after two apps and the switcher (64 kinds):** `SpringBoard open KebabSoftwareScaler type 0 -> 0xe00002e2` and the same from CollectionsPoster (`kIOReturnNotPermitted`).
      - **What that is:** `KebabSoftwareScaler` (`KebabSoftwareScaler.cpp`) is the fork's CPU stand-in for `AppleM2ScalerCSCDriver`, i.e. iOS 16's `IOSurfaceAccelerator` ABI. Its `ksc_authorized()` admits exactly one executable, 20H392's backboardd (UUID 70B72340-737A-3973-8B47-4E9970F4ECB9, confirmed from the root image), as uid 501. So SpringBoard, which scales the app snapshots, is refused.
      - The fork's reason ("both global IDs are only exposed to the exact original compositor task") protects nothing: its IOSurface root lets any client look up any surface by id (selector 4).
    - **Compat patch 0031** (`tools/patch-kebab-scaler-springboard.py`) also admits 20H392's SpringBoard (UUID E1A4FE7D-29FF-3269-B3AB-50AED40C4495), uid 501. The open log names the process.
    - **Run 44** (kernel 43, `kebab-p44scaler.img` e060e318…): **SpringBoard opens the scaler now** ("original SpringBoard CPU client opened", 6 times). Owner: the cards are still grey.
      - **Its requests:** 1125×2436 → 787×1705 or → 282×609 (the snapshot sizes), flags 0x3000. Every one ends `result=0xe00002c7 validation=2` (`KSC_UNSUPPORTED`).
      - **What passes:** the flags (0x3480 mask, filter 0x2000) and the reserved bytes (`reserved-first` none). Both layouts are 4 bytes per pixel, 1×1 elements, one plane.
      - **What's left is the pixel format.** `ksc_extent()` takes only `BGRA` and the fork's `w40a`, and the log line didn't print the formats, so 0031 now adds them.
      - **Also:** CollectionsPoster (the wallpaper extension) is still refused. The owner sees the grey placeholder dimmed more the further right the card sits.
    - **Run 45** (kernel 44, `kebab-p45fmt.img` 5ab7112c…): every snapshot transfer is **`0x77333072` 'w30r' to 'w30r'**. That is CoreVideo's 30RGBLEPackedWideGamut, Metal's BGR10_XR: one LE 32-bit word per pixel, B bits 0–9, G 10–19, R 20–29, two padding bits. It uses w40a's extended-range code (384 = 0.0, 894 = 1.0). So the request is a plain downscale in the iPhone X's wide-colour format, which the scaler doesn't know.
    - **Compat patch 0032** (`tools/patch-kebab-scaler-w30r.py`) makes w30r (4 bytes per element, one plane) a third scaler format, through the w40a path: code → linear (the existing table) → bilinear → nearest code. No alpha: it reads as opaque, and the padding is written as 11. `kpf_write_pixel()` stores a w30r pixel as one word. The first two transfers log the code ranges and padding values.
      - **Host test** (the real headers, g++): all 1024 codes round-trip unchanged. A 1125×2436 → 787×1705 gradient lands on its exact corner codes in about 70 ms, and no byte past the row width is written. BGRA still validates, and w30r with 8 bytes per element is refused.
    - **Run 46** (kernel 45, `kebab-p46w30r.img` 4d69868e…): every transfer now succeeds (`result=0x0`), but the cards are still grey (owner). The storage report shows why: **every source pixel is 0**, padding bits included (`code-min=0,0,0 code-max=0,0,0 padding-00=2740500` = 1125×2436). Nothing ever drew into SpringBoard's snapshot surface, so the scaler shrinks a blank image.
    - **Why the snapshot is blank** (20H392 shared cache, extracted on the Mac to `/private/tmp/dsc20H392`, read with otool):
      - FrontBoardServices `-[_FBSSnapshot _synchronizedCaptureWithCompletion:]` sets `kCASnapshotFormatWideGamut` = (display configuration `colorGamut` == P3) and `kCASnapshotFormatOpaque` = the scene's opacity. QuartzCore `CARenderServerCreateSnapshots` turns those into the surface format: wide and opaque → `w30r`, wide and not opaque → `b3a8`, otherwise `BGRA`. backboardd renders into it (`CARenderServerSnapshot`).
      - The software renderer accepts only one destination format. `CA::OGL::SWContext::create_surface_from_iosurface` returns NULL unless the format index is 1, and `CA::Render::fourcc_to_format` maps only `BGRA` to 1. So a `w30r` snapshot is never drawn.
      - The gamut chain: `FBSDisplayMode` ← `-[CADisplayMode colorGamut]` = P3 if `-[CADisplay supportsExtendedColors]`. On the server that is bit 3 of the `IOMFBDisplay` flags word (+0x220), set in the `AppleDisplay` constructor when **`CADeviceUseCIF10()`**, the deep framebuffer.
      - `CADeviceUseCIF10()` = MobileGestalt `Aixt/MEN2O2B7f+8m4TxUA`. backboardd's preference `CAEnableDeepFramebuffer` (`kCFPreferencesCurrentApplication`) can override it. libMobileGestalt answers that key as **`IODeviceTree:/product/artwork-display-gamut` == "P3"** (absent → false; device class 6 shortcuts to P3).
      - **Our ADT has `artwork-display-gamut = "P3"`**, inherited from the iPhone X tree. So the deep framebuffer is on, the display claims extended colour, SpringBoard asks for `w30r`, and the CPU renderer skips it.
      - The fork knew this lever: `hios-ca-sdr-preference` (kebab_bootdiag.c) is a pinned rewrite of `com.apple.backboardd.plist` (backups named "sdr8"), and historical tests pass `-CAEnableDeepFramebuffer` to backboardd. CoreFoundation has no command-line preferences source, so only the file would work.
      - **Read-only capture** (`captures/p46gamut`, gitignored): the MobileGestalt cache (7,980 B) has the key neither in `CacheExtra` nor visibly elsewhere. `com.apple.backboardd.plist` exists (175 B, uid 501, 0600, only `BKDigitizerPersistentServiceProperties`).
    - **Run 47** (kernel 45, `kebab-p47srgb.img` 79f06086…): ADT `kernel.macho-srgb.adt` (d512e390…) = the panel-off ADT with **`/product/artwork-display-gamut` "P3" → "sRGB"** (`tools/kebab-adt-product.py`, checked by undoing). That is what our 8-bit BGRA display path really is, and nothing is written on the phone.
      - **Result:** the snapshots are still `w30r` and blank. The owner sees the previous app's card white instead of grey (probably SplashBoard's fallback image; not checked). The MobileGestalt cache captured on run 47 (`captures/p47gamut`) is byte-identical to run 46's (inode 83886, 7,980 B, `648f26a4…`), so MobileGestalt never re-read the device tree and kept answering P3 from its cache.
    - **Run 48** (kernel 45, `kebab-p48mg.img` 014f9e9c…): ADT `kernel.macho-srgbmg.adt` (3f40b91f…) = the sRGB ADT plus the fork's **`/chosen/hios-mg-cache-reset`**. That is 64 bytes, `'MGID'`, version 1, size 7,980, inode 83886, and the SHA-256 of the captured cache. It's built from `captures/p47gamut/s6-a0.bin` and added with `tools/kebab-adt-chosen.py`. The project did the same after the `display-scale` change.
      - Kernel: `KEBAB MG RESET: exact old cache moved exclusively; backup digest verified and fsync complete`. The old cache stays on the phone as `com.apple.MobileGestalt.plist.hios-before-iphone-x-20261102`; the offline-Setup plan had used a different backup name. The boot was normal, with only bluetoothd's usual exit.
      - **Owner, with a photo: the switcher cards show the apps** (Settings, Safari, Files). Log: every snapshot surface is `BGRA`, 1125×2436 → 787×1705 and 282×609 → 94×203. All 11 transfers end `result=0x0`, and SpringBoard also writes `JPEG` and `420f` copies.
      - **Left over:** cards further left get a white haze; in iOS they should be dimmed darker (the owner noticed the same gradient on the grey cards). That is the switcher's dimming or material layer drawn by the CPU renderer, the same family as the wrong blurs. Not chased.
      - **Owner, after run 48:** the App Library background is now black instead of white, and the bands still appear when the UI is stretched (rubber-band overscroll). So the deep-framebuffer change also altered how the CPU renderer fills material backdrops. It doesn't fix them: the bands are still the renderer's (conclusion below).
      - **From now on**, images use `kernel.macho-srgb.adt` (no reset property). The reset is pinned to the old inode, so `kernel.macho-srgbmg.adt` would only log "differs; no cache changed".
      - 0032 (w30r) is no longer exercised by snapshots now that they are BGRA. It stays as correct support for that format.
  - The same photo shows more vertical lines than the 11:30 one.
  - **Owner, later:** the vertical lines (10) are there all the time, including on the fastboot screen. A panel hardware fault, not ours.
- **Band photos (owner, run 31):**
  - **Lock screen pulled up:** a sharp boundary, lock screen above, home screen below. That fits a real mid-animation frame (the cover sheet sliding up, its buttons moved up with it).
  - **App Library list:** dark horizontal bars across the material background.
  - **App Library folder:** above it, dark blobs and a dark bar on the pink blur, with blocky, stair-step edges.
  - **Reading:** stair-steps mean a low-resolution buffer scaled up. That is how iOS draws blur materials (a backdrop rendered small, blurred, scaled up). The driver copies at full resolution, so it can't make blocks; the blobs look like the home screen's icons and dock, downsampled but not blurred.
  - **So most bands are likely iOS's software backdrop/blur path** (the GPU section above already notes that path skips blurs). `FBCHECK` should confirm it with no differing rows.
  - **Run 32** (kernel 31 with 0023, `kebab-p32fb.img` 5d324840…), first `FBCHECK` after boot, at the home screen:
    - iOS called `SwapWait` 609 times: 537 "not found", 56 already done, 16 timed out, 0 done after a wait. The last call's arguments were 0 / 2 / 0.
    - **So iOS mostly waits on id 0, and our driver rejects it at once.** The fork's notes say its `[swap id, timeout ms, 0]` reading was a convention with no reverse-engineering evidence.
    - The donor kernel's real driver has `swap_wait_gated` with "blocked for more than 5 seconds … Panicking" and "retried > 2 times, clearing swaps". So Apple's version queues swaps and blocks; ours keeps one waiting swap and drops it when a newer one comes first.
  - **`FBCHECK` with a band on the panel (App Library):**
    - **0 of 2,400 panel rows differ from surface 3**, the one last copied. The band is in what iOS drew, not in our copy.
    - `SwapWait` by then: 263 already done, 25 timed out, 752 not found, 0 done after a wait. The last call was 0 / 0x80000003 / 0.
  - **Apple's `swap_wait`, read from the donor kernelcache** (`IOMobileFramebufferLegacy`, unoptimised code):
    - The functions: `swap_wait` at 0xfffffff005c130d8 and `swap_wait_gated` at 0xfffffff005c11160. Their log format is "swapId = %d, options = 0x%x, noBlock = 0x%x"; the state is `fDisplaySwapID`, `fPendingSwap` and `fSwapQueue`.
    - **The arguments are [swap id, options, timeout ms];** options bit 31 means no-block.
    - **The modes:**

      | Mode | Waits until |
      |---|---|
      | 0 | the swap is neither displayed nor queued |
      | 1 | the swap is no longer queued |
      | 2 | nothing is pending or queued |
      | 3 and 4 | (answered at once; with no-block, Busy while swaps are in flight) |

    - **Return values:** nothing to wait for is success (the common exit). No-block where a wait is needed is `kIOReturnBusy`. The wait is `commandSleep` on the queue, re-checked after each wake, with a 5 s guard.
    - **So iOS's usual (0, 2, 0) means "wait until everything I submitted is shown".** Our driver never waited, so iOS never paced its drawing on the display.
  - **Patch 0024** (`tools/patch-kebab-fb-swapwait.py`) does it Apple's way. Shown = copied. While the panel is dark, a queued swap completes without a copy, so no wait stalls. `FBCHECK` gains outcome counts, the modes asked for, and how many swaps were replaced before their copy.
  - **Run 33** (kernel 32 with 0024, `kebab-p33wait.img` 52cb828d…):
    - **iOS now uses the wait differently:** at the home screen, modes 0/1/2/3 were called 47/4/2/2 times, mostly mode 0 with real swap ids (the last call 27 / 0x80000000 / 0). 3 calls waited, 50 had nothing to wait for, 2 were busy, 0 timed out.
    - 1 swap was replaced before its copy. The panel equals the last copied surface.
    - **Owner: still bands.** `FBCHECK`: the panel still equals the last copied surface. 7 waits, 268 nothing to wait for, 24 busy, 0 timed out. Modes 0/1/2/3 were called 286/4/6/3 times; 6 swaps were replaced before their copy.
    - No `KEBAB FB PERF` line yet: that line needs 2 s of presents without a 0.5 s gap.
  - **The next idea on the driver side: partial updates.**
    - The donor's IOMFB has `iomfb_RuntimeProperty_enablePartialUpdate` and per-layer "active regions" (`getCurrentActiveRegions_gated`, "active region size violation").
    - If a swap names a changed region and iOS keeps only that region of each alternating buffer current, a whole-surface copy shows two-frame-old strips, and they stay until redrawn. The real driver would send only that region to the panel.
    - **Patch 0025:** `FBREC` dumps the last 8 queued 0x46c-byte swap records (their non-zero words), and `FBCHECK` also compares the two buffers row by row.
  - **Run 34** (kernel 33 with 0025, `kebab-p34rec.img` 273ac6e3…): **the cause found.**
    - **Swap records carry a changed region:** x, y, w, h at 0x250–0x25c and 1 at 0x260.
      - At boot it is the whole screen (0,0 1125×2436).
      - In the App Library with the search cursor blinking, it is 207,216 6×72: the cursor's fade frames, about every 35–50 ms.
      - A swap with nothing there (0x260 = 0, for example swap 191 between the fades) changed no pixels.
    - **The other fields:** timestamps at 0x000/0x008/0x018/0x020, 0x0a4 = 1, a second mask at 0x108, 0xff000000 at 0x10c (likely the background colour), and 0x1000000 at 0x464.
    - **The two buffers** (surfaces 2 and 3) differ in rows 216–287 (the cursor) and in rows 396–397, a stale strip only one buffer has. The panel equals the last surface.
    - **So iOS repaints only the changed region of the buffer it draws into,** and counts on the display sending only that region to the panel (a partial update). The fork's whole-surface copy shows each buffer's stale strips: the bands.
  - **Patch 0026** (`tools/patch-kebab-fb-partial.py`):
    - Each swap copies only its region (mapped like the layers); a swap with no region copies nothing; any other count copies everything.
    - Swaps queue in order, 8 deep, instead of a newer one replacing the waiting one. The vsync timer copies all of them, oldest first.
    - **Whole copies remain** at display on (the panel was blanked), after a queue overflow (for the newest swap), and for `FBREPAINT`.
    - The queue's 16 records (18 KB) are allocated once, because the object must stay under 16 KB.
    - `FBCHECK` counts copies by kind, queue depth and overflows. Panel rows that now differ from the last surface are stale strips the panel no longer shows.
  - **Test:** Reduce Transparency (it swaps blur materials for solid colours). **Owner: it was already on in these photos.** So the App Library list and folder still draw a backdrop despite the setting. Zoomed in, the dark shapes are soft (blurred) with blocky steps, which still reads as a low-resolution backdrop, now with stale content in it.
  - **Run 35** (kernel 34 with 0026, `kebab-p35part.img` fb8acbfb…):
    - Since boot: 122 copies of a changed region, 1 whole copy, 5 swaps with no change. 5 swaps were queued behind another (2 deep at most); none was lost.
    - **Owner: the bands are the same.** No new fault was seen either.
  - **Conclusion (2026-12-08): the bands are drawn by iOS's software renderer, not by the display driver.**
    - The panel equalled iOS's surface while a band showed (run 32).
    - With only the changed regions copied (run 35), the bands still come, so iOS drew the stale content inside regions it declared changed. They also come while scrolling, not only after a whole copy.
    - They sit in blurred-material backgrounds (the App Library list and folder; Reduce Transparency doesn't cover these), as do the wrong blurs. The grey app-switcher snapshots are offscreen renders by the same renderer.
    - **That is CoreAnimation's CPU path** (`-cf`), which no iPhone ships with. A GPU-backed renderer (Metal) replaces it as a whole.
  - **Kept, because they match 20H392's own driver:**
    - 0024: `SwapWait` with Apple's arguments.
    - 0026: partial updates, which also cut the copy to the changed region.
    - 0023/0025: the console checks.
  - **Not measured:** frame rate with 0024 and 0026.
- **Still possible later for speed:** the 150 ms all-cores boost on touch (the OnePlus 8 port's), a DRAM bandwidth vote (`ddr_vote`), and scheduling the render threads onto the A77s.
- **Speed options checked (2026-12-08, read-only, owner asked after a Gemini list):**
  - **The scheduler fills the slow cores first.** `board_config.h` gives KEBAB `MAX_CPU_CLUSTERS 1` (so no `__AMP__`), and the ADT's `/cpus` nodes have no `cluster-type`, so all eight CPUs are one SMP processor set. `choose_processor()` (`sched_prim.c`) takes `lsb_first()` of the idle CPUs, which means CPUs 0–3 (the A55s) before the A77s. That matches run 27 (the A55s carry the load at idle). In run 48's screen-off summaries the A77 domains sit at their lowest steps (721/844 MHz average).
    - **Fix candidate (kernel only, no hardware writes):** for UI-priority threads, take the highest-numbered idle CPU (7, then 6–4); everything else keeps `lsb_first`. Switched by a `/chosen` property, measured with the same 15 s swipe as runs 25/27. A real AMP setup (two clusters, the edge scheduler) is far larger and expects Apple's performance controller.
  - **Touch boost:** the governor already reaches the top within one or two 20 ms ticks. It helps mostly together with the A77 preference, because those domains start from their lowest step.
  - **DRAM vote:** the kernel already sends one RPMh BCM vote (`SN12`, the Wi-Fi PCIe NoC, `kebab_rpmh_vrm.c`), so `MC0`/`SH0` would reuse that path. The DDR frequency now is unknown. The AOP's `qcom,ddr-stats` block (`0x0c300000`, offset word at `0x0c3f001c`, Android DT) records time per DDR frequency and can be read without writing anything; measure before voting. A DDR vote is a new resource, so ask first.
  - **Wi-Fi interrupts:** the `wifi-irq` thread's `delay(1000)` blocks rather than spins (no CPU registers an idle latency, so `ml_delay_should_spin()` is false). It costs about 1,000 wakeups a second, not a busy core. The fork already dispatches two SPIs from `sleh_irq` (display INTID 115 and the GMU), which is the pattern a Wi-Fi dispatcher for INTIDs 800–831 would follow. The GPU's own interrupts are wired SPIs 332/336/337, so little of the MSI-specific part carries over to a GPU.
  - **Wi-Fi join/loss (run 20):** `lx_os_station_lost()` in `tools/kebab_lx.c` is still an empty stub.
- **UI threads on the A77s (owner: "Yes, A77 first", 2026-12-08), compat patch 0033** (`tools/patch-kebab-sched-a77.py`):
  - **The change:** in `choose_processor()`, a preferred thread takes the highest idle A77 (CPU 7, then 6–4) before an A55, including when its last CPU is an idle A55. A realtime thread takes an idle A77, then any A77 not running a realtime thread. Kernel threads and lower priorities keep the old choice.
  - **The switch:** `/chosen/hios-sched-a77` = 1 (user threads at priority 46 and up) or 2 (every user thread); absent means off. The console has `SCHEDA77`, `SCHEDALL` and `SCHEDOFF`. `SCHED?` (93) prints the counters and the user-thread priorities seen, then empties them.
  - **Run 49** (kernel 46: `kernel.macho` `c51c6eae…`, prelink `9c35848c…`, unmuted `700f2e7c…`; `kebab-p49sched.img` `c073614f…` with `kernel.macho-srgb.adt`, so the preference starts off; `logs/p49sched.log`).
  - **Priorities seen:** backboardd's busiest threads run at 53–55 while swiping (63 at boot) and SpringBoard's main thread at 47, all inside mode 1. Priority 31 is the most frequent overall, with backboardd among its last users.
  - **The same 15 s home-page swipe four times in one boot (owner), medians of the 2 s windows with full-frame copies:**

    | Test | Preference | Median | Range |
    |---|---|---|---|
    | 1 | off (soon after boot) | 12.7/s | 11.7–15.8 |
    | 2 | mode 1 (priority 46 and up) | 15.7/s | 11.5–16.8 |
    | 3 | mode 2 (every user thread) | 16.2/s | 11.4–22.2 |
    | 4 | off again (control) | 14.8/s | 13.7–15.6 |

  - **Reading:** the real gain is about 6–9 % (tests 2/3 against test 4), within run-to-run noise. Test 1 was low because of work soon after boot. Copy times stayed at 3–6 ms (the copy is a kernel thread). The hottest sensor reached 72.4 °C, under the guard.
  - **Why so small:** while swiping, all eight CPUs are busy most of the time (mode 2: 207k of 413k preferred choices found nothing idle). The A77s already run at their top steps because the A55s overflow. So placement matters little, and the CPU renderer is limited by total CPU throughput.
  - **One visible effect:** with the preference on, the first window of each swipe was slow (11.4–11.5/s). Preferred threads land on A77s idling at 710/844 MHz, and the governor needs a tick or two to raise them. A touch boost targets exactly that.
  - **Kept off by default** (the phone stays on run 49). Turn it on with the console or the ADT property once a touch boost is in.
- **DDR clock and memory bandwidth (owner: "Read DDR clock first", 2026-12-08/09), compat patch 0034** (`tools/patch-kebab-ddr-report.py`, `tools/kebab_ddr.c` → `osfmk/kern/kebab_ddr.c`). It adds console `DDR?` (97), which is read-only: no RPMh vote, QMP message or register write.
  - **What it reads:** the AOP's DDR statistics. The message RAM base is `0x0c300000`, with the offset word at `0x0c3f001c` (the Android DT's `qcom,ddr-stats`). It uses Linux `qcom_stats.c`'s layout: magic `0xA1157A75`, count, then `{name, count, duration}` entries in 19.2 MHz ticks. The table is read twice, 1 s apart.
  - **What it measures:** a 16 MiB memcpy and a 16 MiB read loop on CPU 0 (A55) and CPU 7 (A77), each after a 200 ms warm-up, with the thread bound to that CPU.
  - **Run 50** (kernel 47, `kebab-p50ddr.img` c774080a…): the statistics printed, then the kernel panicked in `ddr_bandwidth()`. The fault was a synchronous external abort at EPSS domain 0 + 0x20.
    - **Cause:** the compiler merged two volatile 32-bit register reads into SIMD lane loads (`ldr s0` / `ld1.s`), and the bus rejected them. The governor reads the same register with a scalar `ldr w` without trouble.
    - **Fix:** every register read in `kebab_ddr.c` now goes through `ddr_rd32()`, one inline-asm `ldr w`. The object has no SIMD loads.
    - **Recovery:** `FASTBOOT` sent through the panic console brought the phone back.
  - **Run 51** (kernel 48: `kernel.macho` `f80f8a89…`, prelink `2abc7857…`, unmuted `699e33c9…`; `kebab-p51ddr.img` `15f3175d…`, `kernel.macho-srgb.adt`; `logs/p51ddr.log`). Booted normally, and `DDR?` ran without fault.
    - **The DDR clock plan** (LPDDR4X): 100, 200, 300, 451, 547, 681, 768, 1017, 1353, **1555**, 1804 and 2092 MHz (2092 twice, at clock-plan indexes 12 and 13).
    - **The only level with an entry is 1,555 MHz** (index 10): once at boot, 275 ms recorded (274 ms on run 50), and no change within the second. Read then as "DDR has run at 1,555 MHz since early boot". Nothing in our kernel votes for DDR.
    - **Corrected on run 52 (0035 below):** the AOP writes a level's time when DDR *leaves* it, so the 275 ms was only the first moment after boot. With no vote, DDR then sits at **1,353 MHz** (index 9, 65 % of the 2,092 MHz top); that level only showed up once the vote moved DDR away from it.
    - **DDR low-power modes** (types 0 and 2: 0xd0, 0xd3, 0xd4, 0x11, 0x0e–0x10) were entered 0 times. The SoC never puts DDR into a low-power state under our kernel, which fits having no system sleep. That costs battery, not speed.
    - **Bandwidth:**

      | CPU | memcpy | read | Clock during the test |
      |---|---|---|---|
      | 0 (A55) | 3,990 MB/s | 5,259 MB/s | 1,804 MHz |
      | 7 (A77) | 9,577 MB/s | 19,391 MB/s | 2,841 MHz |

  - **Reading:**
    - DDR is not starved. At 1,555 MHz the LPDDR4X bus peaks at about 24.9 GB/s, and one A77 already reads 19.4 GB/s. (Corrected: DDR was at 1,353 MHz, a peak of about 21.6 GB/s, so one A77 came closer to the limit than this said.)
    - The A55s are limited by their own cores (about 4–5 GB/s each, typical for that core).
    - A vote for 2,092 MHz would raise the peak by about a third. It matters only where all eight cores together approach that limit, as during swipes, so the gain is uncertain and probably modest.
    - The vote itself is an RPMh BCM command for `MC0` (and `SH0`) through the path the Wi-Fi `SN12` vote already uses. It is a new kind of hardware write, so the owner's OK comes first.
- **DDR vote (owner: "Yes, try the vote", 2026-12-09), compat patch 0035** (`tools/patch-kebab-ddr-vote.py`):
  - **The change:** two fixed `MC0` votes join the RPMh allow-list. Each has its own one-shot slot (`used_mask` bits 24 and 25), so each can be sent once per boot. They use the same gate (`kebab_vrm_write`), SPMI bus lock, encoder and TCS1 path as the Wi-Fi votes. Nothing votes at boot, and `SH0` is not touched.
  - **Console:** `MC0?` (98) is read-only: the command-DB entry and both vote words. `MC0MAX` (99) asks for 2,092 MHz, `MC0BASE` (100) for 1,555 MHz.
  - **The vote words:** `MC0` is at RPMh address `0x50000`. Its command-DB aux data gives unit 2,700,000, width 16 and VCD 0. Linux icc-rpmh's formula for the `ebi` node (4-byte bus, peak = MHz × 4,000 kB/s) gives y = 12,397 for 2,092 MHz (`0x6000306d`) and 9,214 for 1,555 MHz (`0x600023fe`), with x = 0 and commit and valid set. The resolver refuses a word that is zero, over 14 bits, or equal to the other.
  - **Run 52** (kernel 49: `kernel.macho` `4b53898d…`, prelink `6fbdc0a7…`, unmuted `77a2d524…`; `kebab-p52mc0.img` `6883d43a…` with `kernel.macho-srgb.adt`; `logs/p52mc0.log`). Both votes were acknowledged (ISSUED and COMPL), and the phone kept running normally.
  - **What the AOP statistics show:**
    - **How they are written:** a level's time is added when DDR leaves it.
    - **1,353 MHz** appeared only after `MC0MAX`: once, 430.9 s, the whole time from boot (the vote went out 433 s after the reboot).
    - **2,092 MHz** (index 12) appeared after `MC0BASE`: once, 287.1 s, the time between the two votes (287.2 s).
    - **The sequence:** DDR boots at 1,555 MHz for 275 ms, then sits at 1,353 MHz with no vote. `MC0MAX` took it to 2,092 MHz and `MC0BASE` to 1,555 MHz, so the vote words map as computed.
  - **Bandwidth (`DDR?`, MB/s):**

    | DDR | A55 memcpy | A55 read | A77 memcpy | A77 read |
    |---|---|---|---|---|
    | 1,353 MHz (no vote) | 3,738 | 5,221 | 9,359 | 18,881 |
    | 2,092 MHz | 4,392 | 5,357 | 12,634 | 21,301 |
    | 1,555 MHz | 4,192 | 5,277 | 10,506 | 19,967 |

    A first run at 2,092 MHz gave A77 read 16,344 (memcpy 11,372), which looks like noise.
  - **The same 15 s home-page swipe three times in one boot (owner), medians of the 2 s windows with full-frame copies:**

    | Test | DDR | Median | Range | A77 clocks while swiping |
    |---|---|---|---|---|
    | 1 | 1,353 MHz (no vote) | 15.0/s | 13.7–15.9 | at the top steps (2,419/2,841 MHz) in all but one window |
    | 2 | 2,092 MHz | 15.4/s | 11.3–17.4 (first window still ramping) | mostly lower: trio 1,478–2,419, prime 844–2,841 |
    | 3 | 1,555 MHz | 14.8/s | 14.2–15.7 | mixed |

  - **Reading:**
    - Memory speed doesn't move the swipe frame rate (within ±4 %, which is noise).
    - At 2,092 MHz the A77s did the same work at lower clocks, so the CPUs stall less on memory. The frame rate still stays near 15/s, so the limit is the CPU renderer's own work per frame, not memory. Copy times stayed at 3–5 ms.
  - **Kept off by default:** no vote at boot, and a reboot clears the vote. A boot-time vote would keep DDR at its most power-hungry level for no visible gain. The commands stay for later tests (with a touch boost, or a GPU).
  - **The owner's view:** "I feel more lag when the core clock is slower, so there's more to the smoothness than just framerates." That fits test 2: the governor ran the A77s lower with fast memory. A 2 s average hides how quickly frames start and how even they are, which led to 0036.
- **Touch boost and frame pacing (owner: "Sure", 2026-12-09), compat patch 0036** (`tools/patch-kebab-touch-boost.py`):
  - **The boost** (`kebab_cpufreq.c`, `kebab_touch.c`):
    - Every touch report with a finger down or an event in it moves a deadline to 500 ms ahead. While the deadline holds, the governor asks every CPU domain for its top step; the thermal guard's cap still applies.
    - A report that starts a boost wakes the governor thread at once (`assert_wait_timeout` on a boost event) instead of at its next 20 ms tick.
    - Off unless `/chosen/hios-touch-boost` = 1. The console has `BOOST?` (101), `BOOSTON` (102) and `BOOSTOFF` (103).
  - **Frame pacing** (`KebabFramebuffer.cpp`, read-only): a `KEBAB FB PACE` line after each `FB PERF` window. It covers the intervals between "big" presents (at least a quarter of the panel copied): median, 95th percentile, largest, and how many exceed 50 and 100 ms. It also gives the time from a touch-down to the first big present after it.
  - **Run 53** (kernel 50: `kernel.macho` `6c0beae1…`, prelink `91748e9d…`, unmuted `e40ad7e5…`; `kebab-p53boost.img` `b51c9e9e…` with `kernel.macho-srgb.adt`, so both start off; `logs/p53boost.log`). Booted normally.
  - **The same 15 s home-page swipe four times in one boot (owner).** These are swipe windows with at least 10 big-frame intervals. "Slow gap" is the median of the windows' 95th percentiles; "worst" is the largest interval in any window.

    | Test | Setting | Frames/s (median) | Typical gap | Slow gap | Worst | Gaps over 100 ms | Touch-down to first frame |
    |---|---|---|---|---|---|---|---|
    | 1 | both off | 14.3 | 70 ms | 116 ms | 271 ms | 7.5 % (16 of 212) | 41 ms (33 touches) |
    | 2 | boost | 14.6 | 67 ms | 95 ms | 133 ms | 4.1 % (7 of 171) | 32 ms (30) |
    | 3 | boost + A77 preference (mode 1) | **16.2** | 65 ms | 90 ms | 162 ms | 5.2 % (11 of 213; 3 of 192 after the first window) | 35 ms (29) |
    | 4 | both off (control) | 14.4 | 69 ms | 98 ms | 286 ms | 6.3 % (17 of 268) | 33 ms (46) |

  - **Reading:**
    - **Boost:** the boost removes the worst stalls. Both off tests had their worst gap (271 and 286 ms) in the first window of the session, as a swipe starts on cores idling at 710/844 MHz. With the boost the worst was 133 ms, and gaps over 100 ms fell by about a third.
    - **Boost with the A77 preference:** the only setting that raised the frame rate, by about 12 % (16.2 against 14.3–14.6). Its typical gap is shorter too. On run 49, without the boost, the preference gave only 6–9 %, because threads moved to A77s that were still at low clocks.
    - **Touch-to-frame time** is about 30–40 ms in every test, so the response to a touch-down is not the problem. The roughly 70 ms typical gap (about 14 frames/s) is the CPU renderer's cost per frame.
    - **Heat:** the boost held the cores at their top for the whole of each session (4 boosts, 25.5 s). The hottest sensor read 51 °C after all four tests, well under the 75 °C guard.
  - **The owner's verdict:** "I actually don't feel better with either boosts. Responsiveness is equally bad. Maybe we can improve on other things and come back later when the gap is smaller."
    - **Why that's plausible:** a 12 % gain moves the typical gap only from about 70 to 62 ms. At roughly 14–16 frames/s the content trails the finger by several frames whatever the clocks, so the per-frame render cost is what the owner feels.
    - **Decision:** the boost, the A77 preference and the DDR vote all stay off by default. Their switches stay in, to be tried again once frames are much cheaper (a GPU, or a cheaper CPU render path). The phone stays on run 53 with all three off.

## Phase 9: Battery level (owner: "Battery level first", 2026-12-08)

The status bar's battery is drawn red and empty: iOS has no power source. The OnePlus 8 port's `instantnoodle_battery.c`, `hk_battery.c` and `HKBattery.cpp` (APSL-2.0, read from its public repository) show the whole path on the same gauge.

**Plan (compat patch 0022):**
1. **`bsd/dev/kebab_battery.c`:**
   - **I2C:** bit-banged on SE16's pins, GPIO48 (data) and GPIO49 (clock), SOUTH tile (registers at 0x0f500000 + n·0x1000, so 0x0f530000 and 0x0f531000. Qualcomm's kona pinctrl tiles are WEST +0x100000, SOUTH +0x500000 and NORTH +0x900000 in the TLMM block; the fork's touch code adds the same `TLMM_TILE_SOUTH` for GPIO36–39, and the OnePlus 8 port uses the same), as the port does. That means no QUP clocks or engine. The pins go to GPIO function with the internal pull-up, as the port found necessary. A line is released by turning its output off and pulled low by driving 0. About 100 kHz, waiting while the clock is stretched, with the usual 9-clock bus recovery.
   - **This is the one new kind of hardware write:** the mux and output-enable of these two pins. **Nothing is written to the gauge or to the charger.** The port's one control subcommand (asking the gauge its type) is left out, and the bq27541 map is assumed, as our device tree's `oplus,bq27541-battery` says. Only address 0x55 is ever addressed; the Warp MCU (0x0a), the charge-pump divider (0x68) and the `hl6111r` (0x25) on the same bus are not.
   - **Gauge reads (bq27541 map):** state of charge 0x2c, voltage 0x08, average current 0x14 (signed, positive while charging), temperature 0x06 (0.1 K), flags 0x0a, remaining 0x10 and full 0x12 capacity (mAh), cycles 0x2a, design capacity 0x3c.
   - **Charger, over SPMI** (pm8150b SID 2, read twice and compared, as `kebab_spmi_power.c` does): USBIN real-time status 0x1310 bit 4 (cable in), and the charger state 0x1006 [2:0] (Linux `smb5-reg.h`).
   - **A thread every 5 s;** a log line every minute or when the cable changes. Console `BATT?` (86) reports the last reading.
   - The dual-cell 8T may report one cell's or the pack's voltage; the first readings will tell. The percentage comes from the gauge's own state of charge either way.
2. **`iokit/Kernel/KebabBattery.cpp`:** the port's `HKBattery.cpp` almost unchanged. An `IOPMPowerSource` under the platform, with `CurrentCapacity` = percent of `MaxCapacity` 100, charging, external power, voltage, amperage, temperature, raw and design mAh, cycles and adapter details, then `updateStatus()`. powerd builds the status bar, the lock screen's "Charging" and Settings → Battery from it.
3. **Switch:** `/chosen/hios-battery` = 1, started from the bsdinit hook.
4. **Not now:** the empty-battery shutdown and charger input limits (both never run on the port's phone), and Warp fast charging.

**Done when** the status bar shows the real percentage and the charging state follows the cable.

**Progress:**
- **Run 28** (kernel 27, `kebab-p28batt.img` 47874b42…, ADT `kernel.macho-battery.adt` e0bcad05… = the CPU-clock ADT + `hios-battery` = 1, normal 604-byte arguments):
  - The pins were left by the boot chain in their I2C function (cfg 0x7, function 1). From then on they are driven by hand.
  - The gauge answers from the first reading: 100 %, 8,679 mV, 27.6 °C, 1,796 of 1,796 mAh (design 2,220), 1,080 cycles. In 5 readings there were no bus recoveries and no clock-stretch timeouts.
  - KebabBattery comes up under the platform, and iOS uses it. Control Center shows 100 %, and the status bar shows a full green battery with the bolt (on the charger, fully charged).
  - A second bolt beside it went away after a lock and unlock, so it was the stale-content display bug, not the battery.
- **The gauge is the two-cell kind:**
  - It reports the pack voltage (8.7 V, about 4.34 V a cell), and the design capacity 2,220 mAh is one cell's (the 4,500 mAh total is two cells in series).
  - Register 0x0a reads 0x0080 at rest and 0x00c0 while discharging. That is TI's BatteryStatus layout (as on the bq28z610: INIT bit 7, DSG bit 6, FC bit 5), not the bq27541's FLAGS, whose full-charge bit 9 is the remaining-capacity alarm here.
  - The other registers are the same. Fixed in the source for kernel 28: the full-charge test now uses bit 5, and the log names the charger state.
- **Charging is not proven yet:**
  - The PM8150B reports charger state 7 ("disabled" in Linux `smb5-reg.h`).
  - On USB the gauge current moved between +4 and −192 mA at 100 %. The cable is in (USBIN bit 4), but the battery is partly carrying the load.
  - The 2:1 divider (`da9313`) on the gauge's bus suggests the PM8150B does charge the pack through it. Then state 7 would mean charging is switched off under our kernel.
  - **Next:** an unplug test (10–15 min off USB, then plugged back in) to see whether the current turns positive once the battery is below 100 %. If charging stays disabled, enabling it is a PMIC write: a new kind of hardware write, so ask first.
- **Unplug test (run 28, 12:06–12:32):**
  - **Unplugged:** "on battery", 100 %, −191 mA.
  - **Plugged back in at 94 %:** "charging", +66 to +99 mA on the computer's port with the screen on, voltage rising 8,462 → 8,532 mV, DSG cleared.
  - **The owner saw** the status-bar bolt follow the cable both ways, a few seconds late (the 5 s reading interval).
  - **So the phone charges under our kernel, and the done criterion is met.** Charging is slow: the charger stays in "USB 500" mode, so a wall charger gets 500 mA too until the input limit is raised (the OnePlus 8 port's 2,000 mA for a wall charger; a PMIC write, ask first).
  - **The PM8150B reads state 7 the whole time while charging.** A failed read would show 255, so the 7 is read, but it doesn't mean "not charging" here. The status reported to iOS goes by the gauge's current.
- **Research while waiting (read-only):**
  - **The live device tree's smb5 node** (`work/wifi-research/kebab-live.dts`) settles that the PM8150B is the pack's charger. It has `qcom,vbatt_num = 2`, per-cell float voltages (4,435 mV), `qcom,auto-recharge-soc = 98` and `recharge-mv = 100`, so test charging below 98 %. It also has `qcom,wd-bark-time-secs = 16`, and USB limits of SDP 500 mA, CDP 1,500 mA and a wall charger 2,000 mA.
  - **The OnePlus 8 port's notes:**
    - Its kernel leaves the charger as the boot chain set it.
    - On a computer's port the charger stays in "USB 500" mode, which drains a busy phone and charges a sleeping one. That fits our −192 mA with the screen on.
    - Its phone showed charger state 3 (full-on), not 7.
  - **The UEFI (`SILICIUM_UEFI-fw10.fd`, decompressed volume)** contains Qualcomm's charger app. Its config reads `EnableChargerWdog = 0`, with an OEM comment that the watchdog is disabled, so the UEFI does not arm the charger watchdog.
  - **Linux's smb5** (LineageOS sm8250 `qpnp-smb5.c` and `smb5-reg.h`) does arm it:
    - It sets bark and bite timers with `BITE_WDOG_DISABLE_CHARGING_CFG_BIT` (MISC 0x1653 bit 7).
    - It sets `WDOG_TIMER_EN_ON_PLUGIN_BIT` (MISC 0x1651 bit 1), so the watchdog starts on each plug-in.
    - It resets the watchdog only from the bark interrupt (`BARK_BITE_WDOG_PET_REG` 0x1643).
    - If those bits survived in the PMIC from the last Android boot, a plug-in under our kernel would end in a bite that disables charging. The registers will tell.
  - **Other reasons for state 7 to tell apart:** the enable command (0x1042 bit 0), pause (0x1043), inhibit (0x1051 bit 0), battery over-voltage (0x1007 bit 1), temperature (0x100d, 0x1606) and input suspend (0x1340 bit 0, 0x110b bit 6).
- **Kernel 29:** `BATT?` and every cable change now also log one line with these PM8150B registers, reads only, from the battery thread.
- **Run 30** (kernel 29, `kebab-p30batt.img` b61c0fa9…): the dump explains state 7.
  - **The PM8150B is not the charger on the 8T.** Its USB input is suspended by command (USBIN_CMD_IL 0x1340 = 01; power path 0x110b = 0x52: USBIN suspended, no valid input), with charging enabled (0x1042 = 01, no pause, no inhibit) and status1 0x47 (state 7). It only watches the port (APSD 0x1308 = 01, SDP; USBIN_RT bit 4).
  - **The two-cell pack is charged by an MPS MP2650 buck-boost charger** (I2C 0x5c on SE5 `i2c@994000`, `oplus,mp2650-charger` in the live device tree). It charges on its own as the boot chain leaves it, so state 7 is normal here and only logged. Faster charging would mean talking to the MP2650 on another bus (later, and a write, so ask first).
  - **Net current follows the load:** +169 mA at the first reading, −280 and −207 mA while iOS started (CPUs busy; caps 16/17/19), then +69 mA. Judged by the current's sign, the status would flicker during load.
  - The dump line was cut after about 320 characters, at `icl_cfg`.
- **Kernel 30:**
  - **Steadier status:** on a cable and below full is "charging" unless no charge has gone in for a whole minute (12 readings).
  - **The PM8150B state is no longer used** for the status.
  - **The dump is split** into lines of 12 registers.
- **Run 31** (kernel 30, `kebab-p31batt.img` ffcb458b…; the image kept on the phone):
  - **The status holds "charging" through iOS start-up:** 96 %, +172, −176, −155 and +71 mA, all reported as charging.
  - **The full dump:** the PM8150B watchdog is off (`wd_cfg` 00, timers 0x0c), its temperature is within range (`temp_range` 02), and there are no interrupts pending (`misc_rt` 00). The watchdog theory is ruled out; the suspended USB input was the whole story.
- **Phase 9 done (2026-12-08).**
  - **Left for later:** a low-battery shutdown (reads only), faster charging through the MP2650 (I2C 0x5c on SE5, a write, so ask first), and reacting to the cable at once instead of within 5 s.

**Low-battery shutdown (owner: "Low-battery shutdown", 2026-12-08), compat patch 0027** (`tools/patch-kebab-battery-empty.py`):
- **The fork had no power-off.** XNU's halt (iOS's "slide to power off", or `reboot_kernel(RB_HALT)`) ends in `PEHaltRestart(kPEHaltCPU)`. `KebabPlatformExpert::haltRestart` passed it to the stock path, which returns -1 here (no `PE_halt_restart`), and `halt_all_cpus()` then parked the CPUs with the board still powered.
- **Power-off:** a halt outside a panic now calls PSCI `SYSTEM_OFF` (0x84000008, mandatory since PSCI 0.2). If that returns, the halt goes on as before, logged. `PSCI?` reports `SYSTEM_OFF`'s `PSCI_FEATURES` answer.
- **The guard:** with no charger, a reading of 0 %, or a pack under 6,500 mV, three times in a row (15 s) calls `reboot_kernel(RB_HALT, "battery empty")`. That ends every program, syncs and unmounts, then powers off.
  - 6,500 mV is OnePlus's `qcom,vbatt_power_off` (3,250 mV a cell, two cells), as the OnePlus 8 port does it. Failed readings never count.
- **Test:** console `BATTEMPTY` arms test mode for this boot. Every reading without a charger counts as empty, so unplugging shuts the phone down about 15 s later.
- **Run 36** (kernel 35, `kebab-p36off.img` a13d414d…): `PSCI?` reports version 1.1 and `SYSTEM_OFF` supported (`PSCI_FEATURES` 0); the negative control is OK.
  - **"Slide to power off" panicked: "initproc exited -- exit reason namespace 2 subcode 0xa".**
  - The steps: launchd's shutdown ran through to `reboot(2)` with flags 0x8, then "syncing disks... Killing all processes". `vfs_unmountall(nonsystem)` unmounted factorydata, Pearl, firmware, `/usr/lib`, `/private/var` (Data, cleanly), the App and OS cryptexes and Preboot. Then launchd exited on signal 10 (SIGBUS), and init's exit panicked before the halt.
  - **The cause:** the fork's `/usr/lib` bindfs union (`kebab_cryptex_libraries_prepare`) and its OS cryptex mount carry launchd's code (dyld's extra libraries, the shared cache). Pass 1 unmounts them while launchd still runs.
  - On an iPhone the cryptexes are grafts. Stock XNU suspends init only in the second `proc_shutdown()`.
  - **Fix in 0027:** suspend init right after the first `proc_shutdown()`, before any unmount (`KEBAB SHUTDOWN:` line).
- **Run 37** (kernel 36, `kebab-p37off.img` 4ef0427e…): **init stayed suspended, with no fault this time.**
  - The shutdown then stalled after `unmount(1) /private/preboot`. About a minute later the fork's software watchdog panicked ("KEBAB WATCHDOG software deadline expired"; watchdogd was already gone).
  - **The cause:** the SystemOS image on Preboot is opened once and keeps its iocount for the whole boot (`kebab_cryptex_media.c`, deliberately), as does 0020's AppOS image. A vnode with a permanent iocount can't be reclaimed, so Preboot's forced unmount waits forever. Run 36 had the same stall under its panic.
  - **Fix in 0027:**
    - `vfs_setmntsystem()` on Preboot before the first pass, so that pass leaves it alone.
    - After that pass, with both cryptex volumes unmounted, both images are closed (ready flags cleared first; every read checks them).
    - The second pass then unmounts Preboot.
- **Run 38** (kernel 37, `kebab-p38off.img` 2d4dbf82…): **both tests pass.**
  - **"Slide to power off", cable in:**
    - The shutdown ran in order. Init was suspended; pass 1 unmounted Data and both cryptexes and skipped Preboot; both images were closed (0); pass 2 unmounted Preboot, /dev and /.
    - Then "done", "CPU halted", `KEBAB POWER OFF: PSCI SYSTEM_OFF` (`PSCI_FEATURES` 0), and the port closed. The PMIC started the phone again 17 s later because of the cable, and it booted normally.
  - **`BATTEMPTY`, then unplugged (owner, 17:27):** the phone switched itself off.
    - After the owner switched it on, the boot was clean: System and Data mounted with identity PASS, and no replay or corruption messages.
    - `serializeVariables failed` (NVRAM, no backend) at each halt is harmless.
  - **The guard is on whenever `hios-battery` is set.** The test mode lasts one boot.
- **Not covered:** charging while switched off. A cable plugged into a switched-off phone starts it, as the OnePlus 8 port also found. The boot chain then runs, and the phone comes back on.
- **Earlier plan for verifying (done above):**
  - iOS's "slide to power off" switches the phone off; with the cable in, the PMIC may start it again.
  - `BATTEMPTY`, then unplugging, powers it off cleanly.
  - The next boot mounts Data normally.

**Cold starts (seen once 0027 made a real power-off possible, 2026-12-08):** until now every boot was a warm restart (fastboot, `REBOOT`). The power-key start after run 38's battery test showed two differences:
- **Volume-down:** the boot chain left PM8150 GPIO7 with the pull-down (`DIG_PULL_CTL` 0xc642 = 0x04), so the fork's keys driver withheld volume-down. Warm starts, including one triggered by the cable, leave the pull-up (0x00). This explains the old note on the 7 December boot.
  - **Compat patch 0028** (`tools/patch-kebab-keys-pullup.py`): `/chosen/hios-keys-pullup` = 1 also turns on the fork's existing gated repair (`kebab_keys_gpio_write`; the boot arguments are full).
  - The repair writes `DIG_PULL_CTL` = 0x00 (`PMIC_GPIO_PULL_UP_30`, the vendor device tree's `bias-pull-up`), only when GPIO7 is an enabled input with the pull-down, and reads it back.
  - A PMIC write: owner's OK needed. **Owner: "Yes, turn it on".**
  - **Run 39** (kernel 38, `kebab-p39keys.img` 23475c9e…, ADT `kernel.macho-keys.adt` 65ee3175… = the battery ADT + `hios-keys-pullup` = 1):
    - **Warm start:** the pull-up was already there; nothing was written.
    - **Cold start** (powered off unplugged, started with the power key): "GPIO7 pull repair: DIG_PULL_CTL 0xc642 0x04 -> 0x00 … verified: readback 0x00", and volume-down was enabled.
    - **But no presses arrived** (owner: "nothing"). The log is complete (power presses are in it), and GPIO7's `RT_STS` (0xc610) stayed 0x01. On warm starts a press reads 0x00.
    - **Suspect:** the driver samples the interrupt real-time status, which follows the pin only once the pin's interrupt is set up. Linux reads `STATUS1` bit 0 instead, and a cold start may leave the interrupt unset.
    - **0028 now also adds `KEYS?`:** GPIO6/GPIO7's status, interrupt, mode, power-source, pull and enable registers plus PON `RT_STS`, reads only, to compare warm and cold starts.
  - **Run 40** (kernel 39, `kebab-p40keys.img` f71d5c35…, the same keys ADT): **volume-down works after a cold start.**
    - **Warm start:** GPIO6 and GPIO7 are identical: `STATUS1` 0x81, `RT_STS` 0x01, no interrupt set up (0x11–0x15 all 0), mode 0, `DIG_VIN` 1, pull 0, `OUT_CTL` 1, EN 0x80. Holding volume-down drops GPIO7 to `STATUS1` 0x80 and `RT_STS` 0x00. So `RT_STS` follows the pin without an interrupt; the suspect was wrong.
    - **Cold start:**
      - The repair ran again (0x04 → 0x00, verified), after which every GPIO7 register matched the warm start.
      - Held, GPIO7 read 0x80/0x00 and the driver logged "volume-down PRESSED".
      - Each press went to iOS as a key report (`KEBAB HID: report role=1 … keys=4`, result 0).
      - Owner: side + volume-down brings up the power-off slider.
    - **Run 39's cold-start test logged no presses at all;** most likely the key was pressed before the keys driver was polling.
    - **iOS can't change the volume, from the keys or from Control Center:** there is no audio on this route.
- **Brightness:** the DSI probe that qualifies DCS 51 brightness writes refused (`DSIPROBE: result error=95 count=0`); warm boots pass (`error=0`, 399/349/399). So display-off is only a black frame at full brightness, and the panel's faulty columns stay bright when the screen is off (owner noticed).
  - Error 95 is the fork's precondition check in `kebab_dsi_pio_transfer`. Which condition fails on a cold start is not yet known. Workaround: any warm restart.
  - **Not on every cold start:** runs 39/40's cold starts dimmed normally (`DCS51 399 -> 0 error 0`). Intermittent; not chased further.
- **Screen off fully off (owner: "still welcome if you can make it entirely off"), compat patch 0029** (`tools/patch-kebab-panel-off.py`):
  - **The problem:** at brightness 0 the panel still drives its pixels, so the faulty columns glow faintly.
  - **The change:** with `/chosen/hios-panel-off` = 1, display off also sends DCS `set_display_off` (0x28) after the brightness write, and display on sends `set_display_on` (0x29, up to 3 tries) before brightness is restored.
  - **How it is sent:** the fork's PIO path gains a no-parameter command mode for 0x28/0x29 only. It is a long write with a word count of 1 (header 0xc0390001, payload 0xffffff28/29, the same 8 bytes as the brightness write), with all preconditions, polls and restores unchanged; the allow-list gains exactly those three values.
  - **The check:** the panel's power mode (DCS 0x0a), bit 2 = display on. Warm boots read 0x9c.
  - **The ADT:** `kernel.macho-paneloff.adt` = the keys ADT + `hios-panel-off` = 1.
  - **Run 41** (kernel 40, `kebab-p41panel.img` 5a63dd7f…): **both commands work, but the lines stay lit.**
    - Every screen off logged `DCS28 error 0 power mode 0x98` (display-on bit cleared); every screen on, `DCS29 error 0 power mode 0x9c`, with brightness restored.
    - **Owner: the lines are still there** with the display off. The faulty columns light while the panel's booster runs (power mode bit 7).
  - **0029 extended:**
    - Off is now 0x28 then `enter_sleep_mode` (0x10, which also stops the booster), with 10 ms settling.
    - On is `exit_sleep_mode` (0x11), the spec's 120 ms, then 0x29.
    - Checked by power mode bits 4 and 2 (sleep out, display on). Same long-write form; the allow-list gains 0xffffff10/11.
    - **Risk:** if the panel or its Pixelworks Iris 5 bridge doesn't come out of sleep, the screen stays black until a restart.
  - **Run 42** (kernel 41, `kebab-p42sleep.img` 31bc45e9…, ADT `kernel.macho-paneloff.adt` 87998071…): **done.**
    - Screen off: `DCS28+10 error 0 power mode 0x88` (4 times). Screen on: `DCS11+29 error 0 power mode 0x9c` with brightness restored (3 times).
    - **Owner: "Gone, wakes fine".** The faulty columns are dark while the screen is off.

## Phase 10: GPU, option B, kernel first (owner, 2026-12-09)

**The decision:** option B of "GPU feasibility under this route's rules" (appendix). The kernel stages come first and need no rule change; the owner trust module, the `/System/Library/Extensions` overlay and the sandbox naming matter only when the userland driver loads (stage 3), and patching Apple's code (QuartzCore text fixups) stays over the line unless the owner decides otherwise.

**Stages:**
1. **Bring-up:** firmware, a low-memory region for the ZAP image, GPU power and clocks, the GMU, ZAP authentication, the secure-mode exit, a first command. Standing rule until the owner lifts it for a step: no GPU command runs on the phone without asking first (each new kind of hardware write is asked for).
2. **The kernel driver:** the user client the userland driver talks to, GPU memory and page tables, fences and interrupts (0037's SPI claims), recovery.
3. **Userland:** AdrenoMetal + metal2vulkan + Turnip for 20H392 (houji's), loaded by backboardd. Needs the rule changes above.
4. **Metal for apps, heat, stability.**

**Stage 1 research (2026-12-09):**

**Firmware, from the phone itself: DONE (run 72, read-only, no download).**
- **Where it is:** Android's `vendor_a`, a logical partition inside `super` on LU0. iOS lives only in `userdata`, so `super` is as OnePlus left it. Its LP metadata (10.2, 3 slots, 7,516,192,768 B) lists `odm_a`, `product_a`, `system_a`, `system_ext_a`, `vendor_a` (680,583,168 B, one linear extent) and leftover snapshot entries `odm_a-cow` and `product_a-cow` (a Virtual A/B merge never finished). `vendor_a` has no `-cow`, so its blocks in `super` are final. It is EROFS, LZ4 with zero padding, 4 KiB clusters and compact 2-byte indexes.
- **0049 (`tools/patch-kebab-super-pull.py`):** console `SUPERGET <offset> <length>` sends bytes of the partition named exactly `super` on LU0, in LOGGET's line format with a CRC32. `kebab_ufs_super_read()` follows the keymaster reader: the GPT header and table are checked by CRC, whole 4 KiB blocks of at most 1 MiB, nothing written, the driver's state restored under the root's lock. Kernel run 72 (`kernel.macho` `e9134579…`, `prelink.bin` `bdd295be…`, unmuted `2b4e0430…`), same ADT/trust caches/arguments as run 71; `kebab-p72super.img` `c3f51c2d…`, `logs/p72super.log`. Associated with Wi-Fi 84 s after `fastboot reboot`, as before.
- **`tools/kebab-super-read.py`** drives SUPERGET through the console's `--send-dir`, caches blocks in `work/super-cache/`, and reads LP metadata (SHA-256 checked), ext4 and EROFS (plain, inline and compact-index LZ4 per Linux `fs/erofs/zmap.c`). About 30 requests in all.
- **`/vendor/firmware` has:** `a650_sqe.fw` 31,632 B (`b4c27420…`), `a650_gmu.bin` 41,548 B (`df79fa84…`), `a650_zap.mdt` 6,860 B (`dc4cd6a3…`), `.b00` 148 B (`ec9b9d5a…`), `.b01` 6,712 B (`ebf259d2…`), `.b02` 1,676 B (`a415e545…`), `a650_zap.elf` 13,964 B (`3dd2292c…`). Copied to `work/firmware/a650/` (gitignored: OEM firmware stays out of the repo).
- **Checked:** `.mdt` = `.b00` + `.b01`; the `.elf`'s three segments equal `.b00`/`.b01`/`.b02` (each file decompressed on its own); the signed hash segment holds the SHA-384 of `.b00` and `.b02`; `a650_gmu.bin`'s 16 blocks end exactly at its end. The SQE is not the 31,964 B one pinned earlier: a different version.
- **The ZAP image:** ELF32 (machine 164), one loadable segment of 1,676 B at `p_paddr` 0x5000, flags 0x08000007 (relocatable), `p_align` 1 MiB; the hash segment is 6,712 B (8 KiB in memory). Android's device tree has an 8 KiB `pil_gpu_region@8e21a000` for PAS id 13, but the 1 MiB `p_align` decides the region's shape (see the ZAP buffers below).

**The ZAP buffers: the fork's shape, in a hole below 4 GiB that nothing in our chain uses.** (Corrected the same day: the first draft said Android's `pil_gpu_region`.)
- **The shape stays the fork's:** a 1 MiB image region aligned to 1 MiB (the ZAP's `p_align`) and 16 KiB of metadata, both below 4 GiB, 260 pages in all. That is what PAS INIT, MEM_SETUP and AUTH accepted on its 0609 boot, and `KebabA650ZapPlan`, ZAPSTAGE and ZAPAUTH all check it. Android's 8 KiB `pil_gpu_region@8e21a000` probably isn't where Android puts it either: Qualcomm's downstream PIL rounds a 1 MiB-aligned relocatable image up to 1 MiB, more than that pool holds.
- **Where:** [0x98700000, 0x9bc00000), between Android's `cdsp_secure_heap` (ends 0x98700000) and our UEFI's "Sched Heap" (0x9BC00000). It's outside every entry of Mu-Silicium's kebab memory map, so UEFI, its PIL configs and DarwinBoot never place anything there. Android treats it as ordinary RAM (no reservation), and XNU maps nothing below 4 GiB but the framebuffer at 0x9c000000. Proposed: image 0x99000000 (1 MiB), metadata 0x99100000 (16 KiB).
- **Nothing loads a ZAP before XNU.** Mu-Silicium runs Qualcomm's PILDxe, but its `uefipil.cfg` auto-loads only `ABL`; there is no subsystem 13. (Its unused `FULL_CDSP` entry would land on 0x8D500000–0x8E900000, one reason not to use the 4 MiB hole at 0x8d800000.) The donor's alioth chain hung copying into a region TrustZone already owned; that shouldn't happen here, and even a CPU read of a TrustZone-owned region can fault, so nothing reads the region before the fork's own checks.

**What the fork's kernel already has** (inventory of `.cache/xnu-work`; pins, gate and votes checked in the code):
- **A console chain, each command once per boot:** GPUPOWER → GPUCCPWR → GMUROOT → GPUBUS → GPUSMMU → GMUSTAGE → GMUMAP → GMUCOLD → GMUIRQ → GMUFW → GMUHFI → GMUINIT → GPUVM → GPUOOB → GPUCP. ZAPAUTH runs GPUVM/GPUOOB/GPUCP itself and refuses if they already ran; ZAPEXIT (CP_SET_SECURE_MODE 0) and GPURENDER (one fixed workload) need it. The fork's 0609 checkpoint (2026-11-05, its 4K line): PAS INIT/MEM_SETUP/AUTH returned 0, two 32×32 targets rendered with 0 wrong pixels. No GPU interrupt (INTID 332 has no code; completion is polled), no user client, no recovery.
- **Inputs are `/chosen` properties pinned by size and SHA-256:** `kebab-gmu-firmware` 41,548 B `df79fa84…` (= this phone's), `kebab-gpu-zap-load` 1,676 B `a415e545…` (= this phone's `.b02`), `kebab-gpu-zap-metadata` 6,860 B `e2def9eb…` (not this phone's `.mdt` `dc4cd6a3…`: same load segment, differently signed build), `kebab-gpu-sqe-firmware` 31,964 B `c863ceac…` with version 0x112 (this phone's is 31,632 B, version 0x093).
- **Blocker 1, GPUPOWER's gate:** it sends the CX/MX votes only if the APPS RSC's TCS1 has carried exactly the two touch-rail votes (`expected_used_mask` 5) and 676 words equal a compiled snapshot (`KebabGpuCxMxReassert.h:170-171`). Our Wi-Fi bring-up votes six rails and SN12 through the same TCS at boot, so it would refuse.
- **Blocker 2, the ZAP buffers:** LOWDMA → LOWDMANC → LOWDMARW → ZAPSTAGE want a 1 MiB-aligned image and the metadata in EFI memory below 4 GiB, claimed by a DarwinBoot loader (KEBMMAP1, a boot-args +0x380 claim, a 72-byte policy, a binding constant, the owner manifest). That loader is not in the fork's repo, and on the fork's own 16K line LOWDMA returned ABSENT and ZAPAUTH 95.
- **Blocker 3, the SQE:** this phone's 0x093 is older than Linux's minimum for a650 (0x095, for security fixes) and isn't the microcode the fork's CP sequence was qualified with.
- **Hazards:** a GPU stage that quarantines marks the shared RPMh lock dead (no more Wi-Fi, touch or memory-clock votes on that boot); GDSC, GPLL0 and CX/MX holds are never released; raw SMCs can't be time-limited; after GMUFW the GMU firmware votes on its own; no SoC reset path. A GPU test boot that goes wrong is rebooted, nothing more.

**Stage 1 plan (2026-12-09).** Kernel work first; each hardware step is asked for on its own.
1. **DONE (run 73). Firmware into the ADT** (no hardware): the four properties from `work/firmware/a650/`; the GMU and ZAP load as pinned, the ZAP metadata re-pinned to this phone's `.mdt` (this phone's TrustZone accepted it under Android). The SQE is the owner's choice: linux-firmware's `qcom/a650_sqe.fw` (a download, used only if it hashes to the fork's `c863ceac…`) or this phone's 0x093 re-pinned.
2. **DONE (0050, run 73). GPUPOWER's gate for our boot** (no hardware): first a read-only report of TCS1 (register reads only), then a gate that proves TCS1 idle and accounts for our Wi-Fi and touch votes instead of one fixed snapshot. Check whether a refused gate quarantines the shared lock.
3. **DONE (0052, run 75). The ZAP buffers without the loader** (no hardware): replace only the LOWDMA producer (its DarwinBoot claim, KEBMMAP1, policy, binding constant and owner-manifest checks) with the fixed region above; keep LOWDMANC, LOWDMARW (the RAM pattern test), ZAPSTAGE and ZAPAUTH and their bounds, alignment and ownership checks; re-pin ZAPSTAGE's metadata hash to this phone's `.mdt`.
4. **DONE (0051, run 74; owner: "Yes, run them"). On the phone: GPUPOWER → GMUINIT.** Rails, GDSC, clocks, the GMU's firmware and the HFI handshake: the first new kind of hardware write. Stopped there.
5. **DONE (run 75, fresh boot; owner: "Yes, run step 5"). GPUVM → GPUOOB → GPUCP** on a fresh boot (the first command, without the ZAP).
6. **DONE (run 75, fresh boot; owner: "Yes, run step 6"). PASQUERY, then ZAPAUTH (once per boot) → ZAPEXIT → GPURENDER.** The first TrustZone calls for the GPU.

**Steps 1 and 2 done (2026-12-09, run 73):**
- **SQE (owner: "Download linux-firmware's"):** `qcom/a650_sqe.fw` from git.kernel.org linux-firmware, 31,964 B, SHA-256 `c863ceac…`, version 0x112: exactly the fork's pin. Kept in `work/firmware/linux-firmware-a650/` (gitignored).
- **ADT:** `kernel.macho-srgb-saf-gpu.adt` `eaae87e5…` = run 71's `c6f477d6…` + `/chosen` `kebab-gmu-firmware` (this phone's, `df79fa84…`), `kebab-gpu-sqe-firmware` (linux-firmware's), `kebab-gpu-zap-metadata` (this phone's `.mdt` `dc4cd6a3…`) and `kebab-gpu-zap-load` (`.b02` `a415e545…`); 82,192 B larger.
- **TCS1, read-only (capture source 17, the fork's RSC owner query: a read-only uncached map of APPS DRV2, query offsets only):** on runs 72 and 73 the 676 words are identical (snapshot `378a3fc7…`). TCS0 holds the bootloader's CX/MX floor at level 5 exactly as the fork's binding; TCS1 is idle (status 1, nothing enabled, no IRQ). Only two words differ from the binding: TCS1 cmd0's address and data, our own last vote (SN12, BCM 0x50088 ← 0x60004001), and `used_mask` is 0x4fff5, not 5.
- **0050 (`tools/patch-kebab-gpu-power-gate.py`):** the gate also accepts, in TCS1 cmd0 only, a command our own owner provably sent: `kebab_rpmh_cmd_allowed()` (message, address and data exactly a table command), its `kebab_rpmh_cmd_bit()` set in `used_mask`, never an ARC address; `used_mask` must contain the binding's touch bits (5). Every other word still equals the binding. Host test with the run 72 snapshot: passes under 0050, refused under the fork's rule, refused for a changed CX floor, an ARC address elsewhere, a pending or different TCS1 command, missing bits, or any other changed word.
- **Run 73:** kernel `d611572b…` (0049 + 0050), prelink `f36502da…`, unmuted `d3381b47…`, `kebab-p73gpu.img` `4d4e6d6c…`, `logs/p73gpu.log`. Wi-Fi associated 72 s after `fastboot reboot`, no panic. No GPU command has run.

**Step 4 done (2026-12-09, runs 73 and 74):**
- **Run 73, GPUPOWER: result 5, quarantined.** The 0050 gate passed (gate_reason 0) and both votes were acknowledged (ack_mask 3), but GPUPOWER then writes TCS1 cmd0's message, address and data back to what they were, and the fork's native register writer (`KebabNativeGpuCxMx.h`) accepts only its own addresses (0x30000, 0x30010, 0x42f04) and data (5, 1). Writing our SN12 address 0x50088 back was refused (EINVAL at 0xfd4), so the run quarantined and marked the shared RPMh lock dead for that boot. The phone kept running (watchdog beats, Wi-Fi interrupts, no panic). Nothing after GPUPOWER was sent. Record: `captures/gpupower-p73/`.
- **0051 (`tools/patch-kebab-gpu-power-restore.py`):** before the run, the native adapter reads TCS1 cmd0's message, address and data. If the new `kebab_rpmh_gpu_own_command()` (0050's check: exactly a table command, its `used_mask` bit set, never ARC) confirms them as the owner's own last command, the writer also accepts exactly that address and that data value. The other value checks are unchanged, and the restore never triggers a command. A host simulation on run 73's snapshot reproduces run 73's failure with the fork's writer (0xfd4, error 22, quarantined) and completes with 0051 (no RSC word changed afterwards); the fork's own state still completes with the fork's writer.
- **Run 74:** kernel `6fec3d1f…` (0049–0051), prelink `16ffa5a4…`, unmuted `700f5be1…`, `kebab-p74gpu.img` `0f8233a5…`, `logs/p74gpu.log`. Wi-Fi associated 74 s after `fastboot reboot`; the RSC snapshot before GPUPOWER is word-for-word run 73's.
- **All twelve commands returned 0:** GPUPOWER (ack 3, lease 3, one reference held, not quarantined, the owner still alive), GPUCCPWR, GMUROOT, GPUBUS, GPUSMMU, GMUSTAGE (accepted the ADT's GMU firmware against its pin), GMUMAP, GMUCOLD (phase 3, reset held), GMUIRQ (armed), GMUFW (phase 5, the CM3 released; six `GMURSC` diagnostic lines, which the fork labels "not-ACK"), GMUHFI and GMUINIT.
- **HFI (capture source 30):** the GMU firmware answered with version 0x20010008, the version the fork expects; verified in 547 µs, no I/O error, no quarantine.
- **GMUINIT (capture source 32):** four HFI messages published and acknowledged with no error (perf, bandwidth, core and DCVS acks all 1; sequence 1 → 5). Its `bandwidth_qualified`, `gx_qualified` and `cp_qualified` are 0: nothing in the fork ever sets them.
- **Afterwards:** watchdog beats, Wi-Fi interrupts and the console all continue; no panic. Records: `captures/rsc-p74/`, `captures/gpupower-p74/`, `captures/gmu-p74/` (gitignored).
- **Next:** step 3 (the ZAP buffers, no hardware), then ask for step 5 (GPUVM → GPUOOB → GPUCP on a fresh boot).

**Step 3 done (2026-12-09, 0052, run 75):**
- **What our boots give LOWDMA:** our DarwinBoot hands XNU no KEBMMAP1 memory map (status 2, no records; `KEBAB MEMMAP` in older logs), so nothing at runtime can say whether firmware uses a range. On run 74 the fork's boot capture (source 20, a passive copy) reported ABSENT: the boot-args page and the ADT walk pass, the ADT has no `kebab-pas-dma-policy`, and the claim at boot-args + 0x380 is all zero.
- **0052 (`tools/patch-kebab-zap-fixed-region.py`):** at exactly that point (no policy, empty claim) the capture now describes the fixed region: 516 pages at 0x99000000, the 1 MiB image at 0x99000000 and the 16 KiB metadata at 0x99100000. A compile-time check keeps it inside [0x98700000, 0x9bc00000). At boot it is refused if it overlaps XNU's RAM (`physBase`/`memSize`), a loader-owned bank, the framebuffer, the bootstrap NC block at 0x9c000000, or any record of a loader map when one is handed over. The receipt is the new `KLDC_FIXED_RETAINED` with flags CAPTURED|RANGE|RETAINED|FIXED_REGION (0x419): no loader binding, no measurement flags, the loader hash zeroed. With a policy in the ADT the fork's own path runs as before.
- **Consumers:** LOWDMANC, ZAPAUTH's preflight and the PAS13 resource probe accept exactly that receipt (state, result, flags, the three addresses and sizes) where they required the loader's measured one (result 0, flags 831). All their other bounds, alignment, mapping (Normal-NC, PAR checked page by page) and namespace checks are unchanged, as are LOWDMARW and ZAPSTAGE's checks.
- **ZAPSTAGE's metadata pin** is this phone's `a650_zap.mdt` (`dc4cd6a3…`); run 74's ADT carries exactly those 6,860 bytes, and its 1,676-byte load property still matches the unchanged pin (`a415e545…`). On the host, the fork's ZAP planner (`KebabA650ZapCore.h`) accepts this phone's `.mdt`/`.b02`/`.elf` with exactly ZAPSTAGE's numbers (metadata 6,860, load 1,676, logical 4,096, region and alignment 1 MiB) and refuses a flipped header byte.
- **Host test of the capture** (minimal ADT, fake boot-args page): our boot's shape gives FIXED_RETAINED and an accepted receipt. These are all refused: XNU RAM over the region, the framebuffer there, a loader map record or loader-owned bank inside it, records without a valid handoff, a non-zero claim. A disabled ADT policy still takes the fork's path (DISABLED). The receipt check refuses the loader's measured receipt, a moved image and a receipt that is not DONE.
- **Run 75:** kernel `c8e2fe3b…` (0049–0052), prelink `3d08ff05…`, unmuted `282ee86c…`, `kebab-p75zap.img` `c6bf268b…`, `logs/p75zap.log`. Wi-Fi associated 74 s after `fastboot reboot`, no panic. Source 20 reads `FIXED_RETAINED`, flags 0x419, state DONE, raw 0x99000000 (0x204000 B), image 0x99000000, metadata 0x99100000, no loader records or banks. No command touched the region.
- **Next, asked for separately:** LOWDMANC maps the region Normal-NC, which the CPU may read speculatively (the first hardware touch), and LOWDMARW writes and reads back a pattern and zeros over all 260 pages. Then ZAPSTAGE copies the ZAP there (CPU only). Step 5 (GPUVM → GPUOOB → GPUCP) is a separate ask.

**The ZAP buffers on the phone (2026-12-09, run 75; owner: "Yes, run them"):** LOWDMA → LOWDMANC → LOWDMARW → ZAPSTAGE, one command at a time, each once.
- **LOWDMA:** result 17 (`FIXED_RETAINED`), flags 0x419: software only, it publishes the boot capture's receipt.
- **LOWDMANC:** result 0, flags 0xf, 260 pages. Both buffers are mapped Normal non-cacheable (PAR attribute 0x44) at exactly 0x99000000 and 0x99100000, page by page.
- **LOWDMARW (capture source 42):** result 0, phase 8, flags 0x7f, guard 0. All 266,240 words of both buffers were written with the pattern and read back, then zeroed and read back, with no mismatch, in 178 ms. The region is plain RAM the CPU can use.
- **ZAPSTAGE (capture source 44):** result 0, phase 4, flags 0x3f, guard 0. It took the ADT's 6,860 B metadata and 1,676 B load, both matching the pins, and copied and verified 1,064,960 bytes in 221 ms. Hashed on the PC: the staged metadata is exactly this phone's `.mdt` zero-padded to 16 KiB, and the staged image exactly `.b02` zero-padded to 1 MiB. These are the values ZAPAUTH's preflight requires (flags 63, phase 4, 1,064,960 copied and verified, two barriers).
- **Afterwards:** watchdog beats, Wi-Fi interrupts and the console continue; no panic. Records in `captures/zap-p75/` (gitignored).
- **Next, each asked for:** step 5 (GPUVM → GPUOOB → GPUCP, the first GPU command without the ZAP, on a fresh boot), then step 6 (PASQUERY, then ZAPAUTH once per boot → ZAPEXIT → GPURENDER), which runs GPUVM/GPUOOB/GPUCP itself and needs the GMU chain and these buffers on the same boot.

**Step 5 done (2026-12-09, run 75, fresh boot, `logs/p75cp.log`):** the GPU ran its first commands.
- **GPUPOWER → GMUINIT again:** all twelve returned 0 on the fresh boot with no change, so run 74 was not a one-off.
- **GPUVM:** result 0, phase 2 (ATTACHED): the GPU's SMMU context and address space published.
- **GPUOOB:** result 0: the GMU's GPU-active vote held.
- **GPUCP (capture source 37):** result 0, phase 6 (EXECUTED), not quarantined, 65 ms:
  - SQE 31,964 B, version 0x112, verified and copied (linux-firmware's).
  - SQE started; CP_ME_INIT completed with fence 1 and read pointer 16.
  - The second submission completed with fence 2 and read pointer 27.
  - The indirect buffer's GPU write replaced the sentinel 0x13579bdf with the marker 0xa6500c0d (GPU DMA observed).
  - IRQ mask unchanged at 0; RBBM_CLOCK_CNTL 0x8aa8aa82 as programmed; 148 writes, 64 reads.
- **Afterwards:** a watchdog beat after GPUCP, Wi-Fi interrupts continue, no panic.
- **Next, asked for separately: step 6** on a fresh boot: the GMU chain, the ZAP buffers (LOWDMA → LOWDMANC → LOWDMARW → ZAPSTAGE), PASQUERY (an INFO-only TrustZone query), then ZAPAUTH once (PAS INIT / MEM_SETUP / AUTH for PAS id 13; it runs GPUVM/GPUOOB/GPUCP itself), ZAPEXIT (CP_SET_SECURE_MODE 0) and GPURENDER.

**Step 6 done (2026-12-09, run 75, fresh boot, `logs/p75auth.log`): stage 1 bring-up is complete; the GPU authenticated its ZAP, left secure mode and rendered.**
- **Before the TrustZone calls:** the GMU chain (all twelve 0) and the ZAP buffers (LOWDMA 17/0x419, LOWDMANC 0/0xf/260 pages, LOWDMARW 0/phase 8/0x7f, ZAPSTAGE 0/phase 4/0x3f with 1,064,960 bytes copied and verified, read before ZAPAUTH).
- **PASQUERY (capture source 16):** INFO calls only, no PAS call. SMCCC 1.1 (0x10001), 64-bit convention; INIT 0x02000201, MEM_SETUP 0x02000202, AUTH_RESET 0x02000205, SHUTDOWN 0x02000206 and IS_SUPPORTED 0x02000207 all available.
- **ZAPAUTH, sent once:** all three PAS calls for PAS id 13 returned x0=0, x1=0:
  - INIT (0x42000201, this phone's metadata at 0x99100000): 15 ms, 4 attempts (TrustZone's "call again" responses).
  - MEM_SETUP (0x42000202, image 0x99000000, 4 KiB): 0.1 ms. Then the 4 KiB logical image was copied and verified, and the GPU chain (GPUVM/GPUOOB/GPUCP) ran inside the same SCM transaction.
  - AUTH_AND_RESET (0x42000205): 1.3 ms.
  - Terminal result 0, phase 11 (DONE), authenticated=1, no quarantine. TrustZone accepted this phone's own `a650_zap.mdt`/`.b02` in the fixed region.
- **ZAPEXIT:** result 0, phase 7, one kick, complete=1. CP_SET_SECURE_MODE 0 went through the GPU's own command stream; no SMC and no direct TRUST register write.
- **GPURENDER (capture source 38, 136,512 B):** result 0, two passes, not quarantined, 35 ms. Pass 1: 248 dwords submitted, fence 3; pass 2: 460 dwords, fence 4. Neither pass had a CP fault, CP protect error or SMMU global fault (GFSR 0). Checked on the PC against the fork's expected layout, both 64 KiB readbacks have 0 wrong bytes: two 32×32 RGBA targets of four quadrants (red, green, blue, yellow) plus the untouched sentinels and control words. Picture: `captures/zap-p75auth/gpurender-targets.png` (gitignored).
- **Afterwards:** watchdog beats, Wi-Fi interrupts (1,608 after GPURENDER) and the console continue; no panic.

**The GPU interrupt done (2026-12-09, 0053, runs 76–78; owner: "Yes, start it", then "Yes, run them"):** INTID 332 is delivered, handled and cleared.
- **The line:** the phone's device tree gives `kgsl_3d0_irq` as GIC SPI 300 (INTID 332), level high; the GMU's are 336/337. Nothing in the fork handled 332.
- **0053 (`tools/patch-kebab-gpu-irq.py`), console GPUIRQ, once per boot after GPURENDER:**
  - It checks the CP as GPURENDER left it (idle at ring word 460, fence 4, mask and status 0, no fault) and the line (level, not enabled, pending or active).
  - It claims INTID 332 through 0037's `kebab_spi_claim()` (the second of four claims; boot CPU, priority 0xa0). Before any GPU write it enables the SPI, reads it back and disables it: the enable sticks only for a non-secure SPI.
  - It unmasks only RBBM_INT_0 CP_CACHE_FLUSH_TS (bit 20), then runs two rounds. Each round is one fence in the render's own words (CP_EVENT_WRITE CACHE_FLUSH_TS with its IRQ bit).
  - At interrupt level the handler only masks the SPI, keeps the time and wakes the console thread, which waits with `assert_wait` before the WPTR store. The thread checks the fence, clears bit 20 (RBBM_INT_CLEAR_CMD) and waits for the line to drop at the GIC.
  - Afterwards the mask is 0 and the SPI disabled; the claim stays. GPU stores: the mask, the clear and WPTR, under the GPU owner's lock and the CP's gate.
  - Record: capture source 47 (KGQ1, 1,256 B; the capture protocol's limit moves from 46 to 47), `tools/kebab-gpuirq-read.py`. Its `reason` field names the check that stopped it.
  - Host model (GPU ring, fence and interrupt status, GIC line): 19 cases.
- **Run 76: result 1, reason "gic", nothing written.** The distributor's group registers are Secure-only here (GICD_CTLR.DS is 0) and read as 0 from the kernel, as pe_fiq.c already notes for the redistributor. The group check could never pass. Its capture was refused (source limit 46). Fixed: the group is recorded, not checked, and the enable probe takes its place.
- **Run 77: result 5, reason "unmask", quarantined.** The probe passed (the enable sticks). The moment bit 20 was unmasked the status read 0x100000: CP_CACHE_FLUSH_TS latches even while masked (the CP's and the render's fences set it) and RBBM_INT_0_STATUS reads it through the mask. The SPI was still disabled, so nothing was delivered; everything was restored. Fixed: bit 20 is cleared while masked and, if it still shows after the unmask, again until the status and the GIC's pending bit are 0 (`stale` in the record).
- **Run 78: result 0, phase done, not quarantined, 2.5 ms (capture source 47).**
  - Probe: enabled 1, nothing pending; no stale status at the unmask.
  - Round 1 (fence 5, ring 460→467): one delivery of INTID 332 on the boot CPU 5.1 µs after the WPTR store; the thread woke at 20.6 µs. The status read exactly 0x100000, the GIC showed the line still pending with the SPI masked, and after the clear both were 0 at the first look.
  - Round 2 (fence 6, ring 467→474): delivered after 3.9 µs, woken at 18.2 µs, the same checks.
  - No stray delivery, two in all. Mask 0 and SPI disabled at the end. No CP fault, protect error or SMMU fault (GFSR 0) at any point.
- **Builds:** run 76 kernel `4790d145…`, prelink `e5c67199…`, unmuted `f1af1f34…`, `kebab-p76irq.img` `b4d8e371…`. Run 77: kernel `25ee037e…`, prelink `771bcd93…`, unmuted `034006f5…`, `kebab-p77irq.img` `947739ee…`. Run 78: kernel `2bb31983…`, prelink `81088faf…`, unmuted `eba270ef…`, `kebab-p78irq.img` `62457172…`. All have run 75's ADT, trust caches and arguments. Wi-Fi associated 70–72 s after `fastboot reboot`. On each boot the full stage 1 chain (GMU, ZAP buffers, PASQUERY, ZAPAUTH once, ZAPEXIT, GPURENDER) returned what run 75's did.
- **Afterwards:** the console, Wi-Fi and the watchdog continue; no panic. Logs `logs/p76irq.log`, `logs/p77irq.log`, `logs/p78irq.log`; records `captures/irq-p76/`, `captures/irq-p77/`, `captures/irq-p78/` (gitignored).
- **Next: stage 2,** the kernel driver: a user client, GPU memory and page tables, fences on this interrupt, recovery.

**Stage 2 design (2026-12-09; owner: "Yes, start stage 2"). Research only, no hardware.**

Sources:
- **On the Mac, read only:**
  - the community A6xx driver in `UniXNU-kebab-4k/drivers/Adreno650` (yecw 4e939b8, MIT). Its board is the Xiaomi Pad 6, and it has never run on an 8T.
  - its Turnip backend, `UniXNU/patches/mesa/turnip-darwin-kmd.patch`.
  - our kernel tree.
- **On the web** (pages read, nothing cloned or built): `lonzzi/UniXNU-houji` (99beb109, 2026-11-01), `UniXNU/Adreno740` (fabdf173), and the forks `xVanTuring/Adreno650` and `FFT-infra/Adreno650`.
- **This phone's Android device tree,** `work/kebab-android-boot_a.dtb`.

**What the userland expects (houji's, the stage 3 plan):**
- **Discovery:**
  - Metal matches `IOAcceleratorES` and reads `MetalPluginName` (`NativeAdrenoMetal`) and `MetalPluginClassName` (`NativeAdrenoMetalDevice`).
  - It then loads `/System/Library/Extensions/NativeAdrenoMetal.bundle`.
  - Turnip, inside the bundle, opens the same service itself with open type 0x4147.
- **Names for the stock sandbox:**
  - The accelerator class is `AGXAccelerator`, a subclass of a class named `IOAcceleratorES`. The user client is `AGXDeviceUserClient`.
  - The sandbox admits only some method selectors, so every call travels through one of them as `{'NTNL', method, payload}`. Turnip finds that selector by probing 0–255 with method 0xffffffff.
  - houji keeps the stock sandbox verdict. Upstream instead patches the sandbox, which our rules don't allow. **(Corrected 2026-12-10, stage 3 research: houji runs no Apple sandbox at all. Its own AMFI stand-in, `sweet_amfi.c`, registers a permissive "Sandbox" policy, so houji says nothing about the stock profiles.)**
- **The ABI is NativeAdreno version 1 plus SubmitBatch.** houji's Turnip refuses any other version. Every call takes fixed-size little-endian records:

  | # | Method | Notes |
  |---|---|---|
  | 1 | Query | version, VA and PA bits, flags, maximum BO size |
  | 2 | BoAlloc | |
  | 3 | BoMap | the client chooses the GPU address |
  | 4 | BoFree | |
  | 5 | Submit | up to 16 IBs |
  | 6 | WaitFence | |
  | 7 | GetTimestamp | the 19.2 MHz always-on counter |
  | 8 | GetStatus | fault and reset counters |
  | 9, 10 | SetMetadata, GetMetadata | |
  | 11, 12 | CreateQueue, CloseQueue | |
  | 13, 14 | BoCpuMap, BoCpuUnmap | through `clientMemoryForType`, write-combined |
  | 15 | GetDeviceInfo | |
  | 16 | BoImport | pins the caller's own pages (IOSurfaces) |
  | 17 | SubmitBatch | up to 128 IBs |

  - Upstream has moved to version 2, where method 17 is SetPriority and methods 18–20 were added. The copy on the Mac is version 2.
  - The two don't interoperate, but they differ only in Submit's size, method 17 and one Query flag.
- **Device facts for GetDeviceInfo,** from the Redmi K40 port; chip, highest bank bit and UBWC mode agree with this phone's Android DT:
  - chip 0x06050002, which Turnip reads as A650;
  - GMEM 0x120000 at 0; UCHE trap 0x1fffffffff000;
  - highest bank bit 16 (`qcom,highest-bank-bit`);
  - UBWC swizzle 6, 8-channel macrotile, UBWC 4 (`qcom,ubwc-mode` 4);
  - the client chooses its GPU addresses.
- **16 KiB pages:**
  - houji runs the iPhone X userland on a 16 KiB kernel, as we do.
  - GPU pages stay 4 KiB. Each BO's CPU memory is rounded up to whole 16 KiB pages it owns alone, so a CPU map never shows a neighbour's memory.
  - Imports stay 4 KiB-aligned, Turnip's minimum. The kernel therefore pins whole 16 KiB pages and maps only the 4 KiB pages asked for.

**The community driver, and why we don't port it as is:**
- **Size:** about 7,300 dense lines for the part we need (user client, memory, VM, submit, ring, IRQ, SMMU tables). Without diagnostics, the A7xx framing and its own table code, it would be about 3,500–4,500.
- **It refuses to run on a 16 KiB kernel.**
  - `NativeAdrenoQueryCpu4K` requires a page size of 4096 and 4 KiB TCR granules, on every allocation and import.
  - It also computes CPU page numbers as `pa>>12` when it re-applies cache attributes before every submission.
- **Its `IOAcceleratorES` base** is bound to addresses in the iOS 17 kernelcache. Ours (0048) is our own class.
- **Other differences from our style:**
  - Waits poll the fence word, woken by the interrupt or every 100 µs.
  - One global lock covers everything.
  - Fences are one global sequence with no owner check.
  - The client whose job hung isn't told.
- **What it confirms:**
  - **Per-client page tables on one context bank.** The CPU switches them when the submitting client changes: drain, write TTBR0 with the client's ASID, invalidate that ASID.
    - The CP's own switch (CP_SMMU_TABLE_UPDATE) needs a TrustZone call (`qcom_scm_set_gpu_smmu_aperture`) and isn't used on A650.
  - The A6xx ring framing per submission, and the A6xx interrupt mask 0x03d0e242.
  - **Hang detection:** a check every 500 ms; neither the fence nor the IB position moved means a hang.
  - **Recovery:** a CP restart without a power cycle (hardware init, SQE, ring, CP_ME_INIT), then the later jobs are replayed.

**What our kernel already has:**
- **The address space:**
  - SMMU context bank 1, ASID 2, stream SID 0 with mask 0x401 (GPUVM).
  - A 3-level table with 4 KiB granules and 32-bit GPU addresses (TCR 0x00802020), from a 64 KiB table pool.
  - Six fixed regions at 0x90000000–0x90021000 (ring, IB, SQE, shader, 64 KiB readback, fence; 27 pages). The table is built once; nothing maps or unmaps afterwards.
  - CPU memory comes in 16 KiB pages mapped as four 4 KiB GPU pages, Normal non-cacheable.
  - The SMMU reports 48-bit input, 36-bit output and five non-secure banks; bank 0 is the GMU's.
- **Faults:**
  - Bank 1 aborts the faulting access and records it in its status register. It has no fault interrupt and doesn't stall.
  - The DT gives the GPU SMMU's interrupts as SPIs 672/673 (global) and 678–685 (context banks), that is INTIDs 704/705 and 710–717. Which one is bank 1's is unverified.
- **The CP:**
  - One privileged 1,024-word ring.
  - The A650 protect table (39 registers, CP_PROTECT_CNTL 0xb), so command buffers can't reach RBBM, SMMU or GMU registers.
  - `CP_INDIRECT_BUFFER`, already used by GPUCP.
- **Fences and the interrupt (0053):**
  - CP_EVENT_WRITE CACHE_FLUSH_TS writes the fence and raises RBBM bit 20, which reaches INTID 332 in about 5 µs.
  - The claim stays; the mask is open only during GPUIRQ.
- **Every step is a once-per-boot console command** that holds the previous step's owner token.

**The design:**
1. **The device core** takes over the CP from GPUIRQ as its only owner. It writes the ring with wrap-around, keeps 64-bit sequence numbers in a privileged fence page, and retires work in order.
2. **GPU memory (BOs):**
   - Pinned 16 KiB pages, contiguous only on request, zeroed and cleaned, mapped as 4 KiB GPU pages.
   - CPU maps go write-combined into the client's task, rounded to 16 KiB.
   - Imports pin the caller's pages (`withAddressRange` + `prepare`).
   - A BO is unmapped and freed only after the last fence that used it has retired.
3. **Address spaces:**
   - Our own table code replaces the fixed 64 KiB table with one that allocates table pages as needed, maps and unmaps, and invalidates the TLB by VA and ASID.
   - **One table per client from the start,** each with its own ASID. The CPU switches tables when the submitting client changes, as in the community driver: drain, write TTBR0, invalidate.
   - The kernel's ring, fence and scratch pages appear in every table as privileged-only, so a client's command buffers can't write them. APRIV lets the CP's own accesses through.
   - **The client address window is open.**
     - The community driver gives user clients [4 GiB, 2^input bits) and refuses them outright when the SMMU's input size is 32 bits or less. K40's 0x20000000 plus 1.5 GiB is only its kernel connection's window.
     - houji gives each connection a slot with its own window (`kClientWindows`); the values weren't in the pages read.
     - If clients need addresses above 4 GiB, bank 1's TCR widens from 32 bits. The SMMU supports 48.
4. **Submission.** Each submission puts on the ring, in order:
   1. the per-client table switch, if needed;
   2. cache invalidates;
   3. one `CP_INDIRECT_BUFFER` per IB;
   4. CP_EVENT_WRITE CACHE_FLUSH_TS with its IRQ bit, writing the sequence number.

   Every IB must lie inside a readable mapping of that client.
5. **The interrupt:**
   - INTID 332 stays claimed and is handled for good, not just during GPUIRQ.
   - The handler masks the SPI and wakes a driver thread.
   - The thread reads and clears the RBBM status, retires fences, wakes waiters, then unmasks. Waits are real sleeps, not polling.
   - The A6xx error bits are unmasked too: CP hardware error, opcode error, protect fault, AHB error, hang.
6. **Hangs and faults:**
   - A watchdog checks every 500 ms; no progress means a hang. Bank 1's fault status is read at each retire and on a timeout.
   - On either, the driver:
     1. stops new submissions;
     2. records the ring pointers, the IB, the CP and SMMU status and the faulting address;
     3. tells the guilty client (GetStatus faults) and fails its waits.
   - **First version: the GPU then stays off until reboot.** CPU drawing is unaffected.
   - **Later, as its own step:** the community driver's CP restart without a power cycle. Only if that isn't enough, a full GX power cycle, whose ZAP "resume" would be a new kind of TrustZone call.
7. **The user client:**
   - `AGXDeviceUserClient`, speaking houji's ABI (version 1 + SubmitBatch) and the NTNL tunnel.
   - A handle table per connection; on close, everything is freed once the client's work has retired.
   - The core below it doesn't depend on the ABI version, so upstream's version 2 could be added later as a second decoder.
8. **Nothing is published to Metal in stage 2.** 0048's `KebabNoAccelerator` stays as it is. Setting `MetalPluginName` before the bundle exists would make every Metal client try to load a missing plug-in. The `AGXAccelerator` service with the plug-in names comes with stage 3.

**Testing without userland:**
- Under the current rules no owner-built program can run on the phone, so stage 2 is tested in the kernel.
- Console commands drive a loopback client through the same core calls the user client makes.
- Host models, like 0053's, cover the method decoding, the handle tables, the page tables and the ring.
- The user client's own IOKit path first runs from userland at stage 3.

**Steps.** Each is a patch, tested on the host, then a run; each GPU step is asked for.
1. **Page tables that grow.** Map a fresh BO at a new address in bank 1's table, have the render's command words write into it, unmap it and invalidate. On the phone: GPU writes land in a BO mapped after GPUVM. **Done (0054, run 79).**
2. **The lasting interrupt and fence path.** The driver thread, sleeping waits, and many submissions across the ring's wrap (for example 10,000), with latency and throughput numbers. **Done (0055, run 80).**
   - **Between 2 and 3: the cheap CP gate.** **Done (0056, run 81).**
3. **Per-client tables.** Two loopback clients with their own tables and ASIDs submit in turn. Neither can reach the other's BOs: a read of the other's address faults. **Done (0057, run 82).**
4. **Faults and hangs.** Each ends the GPU for that boot. **Done (0058, run 83).**
   - Tests: an IB that reads an unmapped address, and an IB that waits forever.
   - Expected: detected and recorded, the GPU stopped cleanly, the rest of the phone unaffected.
5. **The user client.** Decoder and tunnel tested on the host; registered, but nothing matches it until stage 3. **Done (0059, run 84).**
6. **The chain at boot without the console.** A kernel thread runs the stage 1 chain (ZAPAUTH still once), so the GPU is ready before backboardd starts. Needed before stage 3. **Done (0060, runs 85–87).**
7. **Recovery by CP restart,** asked for separately.
8. **Recovery in the driver.** A watchdog verdict or a fault power-cycles the GPU by itself (step 7's cycle); the guilty client is told and the others carry on. Owner: "Wire recovery in". **Done (0064, run 92).**

**Size:** roughly 3,000–4,000 lines of our own, plus host models.

**Licences:**
- NativeAdreno is MIT. houji keeps each file's upstream terms: its own kernel code is BSD-2-Clause, and metal2vulkan (userland, stage 3) is GPL-2.0-or-later or LGPL-3.0-or-later.
- Our kernel takes facts and small pieces with attribution, as `KebabA650CpRegisters.h` already does.

**Owner's decisions (2026-12-09):**
- **Our own core** (not an adapted community driver). The community driver and houji are the reference for the user-client contract; small pieces are taken with MIT attribution.
- **Testing:** kernel console commands and host models only until stage 3. No early trust module for a test tool.

**Open points:**
- Where houji puts each client's GPU addresses (`kClientWindows`), whether its slots share one table, and whether we must widen bank 1's window past 32 bits.
- The highest bank bit: the Android DT says 16, but it hasn't been checked against this phone's DDR type. It affects UBWC only.
- Which INTID is bank 1's fault interrupt, if we ever enable it.

**Step 1 done (2026-12-09, run 79; owner: "Yes, start step 1", then "Yes, run the chain and GPUMAP"): 0054, GPUMAP.**
- **What runs:** console GPUMAP, once per boot after GPUIRQ, under the GPU owner's lock, on the CP GPUIRQ left (ring word 474, fence 6).
  - A new 16 KiB chunk gives a second-level table under bank 1's empty root entry 0 and a third-level table for 0x20000000.
  - Two 64 KiB buffers (A, B), each four non-contiguous 16 KiB CPU pages, are mapped as sixteen 4 KiB GPU pages. Before the root entry points at them, the CPU walks the new tables against the OS's own physical addresses.
  - Round 1: A mapped; the ring calls a command buffer in A's last page (CP_INDIRECT_BUFFER at 0x2000f000), which marks A's other fifteen pages (fence 7).
  - Round 2: A unmapped, TLBIASID 2 + TLBSYNC, B mapped at the same address; the same call marks B (fence 8). A stale translation or a stale fetch would leave B unmarked or holding round 1's markers.
  - Round 3: everything unhooked, the TLB invalidated, one fence (9) on the fixed regions alone. The memory is freed only when nothing failed.
  - `KebabA650GpuBacking` gained `kebab_a650_gpu_backing_table()` (the root table, for the holder of the published token).
- **Host model** (`t54/host`, kept out of the repo like 0053's): 14 cases, including a TLB that ignores the invalidation (caught in round 2 as CONTENT), a bad leaf (caught by the walk before anything is hooked), a used root entry, a GPU fault, a hang, a stuck TLB sync, refusals and a failed allocation.
- **On the phone (run 79):** the chain matched run 78 line for line, then GPUMAP returned `result=0 phase=done`.
  - 15/30/30 markers, no mismatches.
  - All 32 leaf entries are exactly `pa | 0x0060000000000F63`, and each buffer's CPU pages are scattered.
  - Root entry 0 went 0 → table → 0; memory freed; no fault and no CP error.
  - TLB sync completed in 2–4 polls; 3.8 ms in all.
- **Facts learned:**
  - The CP fetches command buffers through bank 1's ordinary 4 KiB user mappings (unprivileged, never-executable leaves are fine).
  - Invalidating by ASID with GPUVM's two stores is enough between unmap and remap; the CP's fetch kept no stale copy.
  - `rbbm_irq` reads 0 with the mask at 0, even after fences with the interrupt flag (as 0053 found).
  - Bank 1's FSR reads 0x400 throughout. That is its FORMAT field (AArch64), not a fault; `KFContextFaultBits` already ignores it.
  - `done_us` (about 250 µs a round) is the cost of the first status sample (many gated register reads), not GPU time. Step 2 needs a cheaper completion check.
- **Reading the chain's end lines:** only some commands print `result=0;`.
  - LOWDMA normally ends `result=17 flags=0x419`.
  - ZAPAUTH, ZAPEXIT and ZAPSTAGE end with `worker=0`; their `terminal;` line or run 78's identical line is the check.
  - GPURENDER ends `result=0` without `;`.
- After GPUMAP the CP is idle at ring word 503, fence 9; the interrupt is masked and the SPI disabled.
- Record: capture source 48 (KGM1, 1,584 B), `tools/kebab-gpumap-read.py`; the capture protocol's last source is 48.
- **Next:** step 2, the lasting interrupt and fence path; asked for before it runs.

**Step 2 done (2026-12-09, run 80; owner: "Yes, start step 2", then "Yes, run the chain and GPUFENCE"): 0055, GPUFENCE.**
- **What runs:** console GPUFENCE, once per boot after GPUMAP, under the GPU owner's lock for the whole run, on the CP GPUMAP left (ring word 503, fence 9).
  - RBBM_INT_0_MASK opens CP_CACHE_FLUSH_TS for the run (the latch cleared first) and INTID 332 is enabled. GPUIRQ's claim and handler are reused: claims are permanent, and the handler only disables the SPI, keeps the time and wakes a waiter.
  - A kernel driver thread (`kernel_thread_start`) sleeps on the handler's event. Per delivery, under one IOLock and one gate pass: read the status, clear CP_CACHE_FLUSH_TS, then read the fence page, retire, enable the SPI again and wake the submitter. With work in flight and nothing retired for 100 ms it reports a lost interrupt (the fence moved) or a hang (it didn't).
  - The console thread submits 10,000 seven-word fences on the 1,024-word ring (68 wraps; packets straddle the end as Linux's do): 2,000 one at a time, each followed by a sleep until it retires, then 8,000 with up to 128 in flight. A full status sample comes after the first part and every 1,024 fences.
  - At the end the thread stops, the mask goes back to 0, the latch is cleared and the SPI disabled.
  - **Why one lock for both threads:** the CP gate's backing check takes a guard that refuses a second caller, so two threads may never be in the gate at once.
- **Host model** (`t55/host`): real threads (a GPU thread with a level-triggered line, the XNU wait calls on a condition variable, a gate that flags two callers). 12 cases: lost interrupts, a CP hang, a fence going backwards and one running ahead, the gate refusing mid-run, a GPU fault in a sample, a missing driver thread, a slow-falling line, and refusals before anything is touched. It passes repeatedly, four copies in parallel, and under ThreadSanitizer with no races in the new code.
- **On the phone (run 80):** the chain matched run 79, then GPUFENCE returned `result=0 phase=done`.
  - All 10,009 fences retired in order; the ring ended at word 871 after 68 wraps; up to 128 in flight.
  - 2,063 deliveries (2,000 for the one-at-a-time part, 63 for the other 8,000), none empty, no stray ones, no fault in 9 samples.
  - The mask is 0, the SPI disabled, and the GIC line quiet afterwards. 1.2 s in all.
- **Numbers (averages; min–max):**
  - WPTR store to the handler: 4.4 µs (2.9–16.1). To the driver thread running: 15.9 µs (11.1–36.7). To the submitter running again: 138 µs (125–192).
  - One pass of the CP gate: **91.8 µs** (80.5–138). A submission: 90.3 µs. A service: 108.7 µs.
  - One at a time: 246 µs per fence. With 128 in flight: 11,213 fences/s.
- **Facts learned:**
  - Packets that straddle the ring's end work, and so do 68 wraps.
  - Clearing the status before reading the fence page loses nothing; after a clear the line had always fallen by the time the SPI was enabled again (no empty deliveries).
  - The interrupt path itself is fast. **The CP gate dominates everything:** about 92 µs per pass, so submissions and services are gate-bound and throughput stops near 11,000 fences/s.
- **What this means for the design:** the device core needs a cheap check for the hot path. The full gate (owner tokens, backing pins, the VM's live check, clock gates, power) runs when the core takes the GPU and when something fails; per access, only what can change underneath (power and the fault registers).
- Record: capture source 49 (KGF1, 1,344 B), `tools/kebab-gpufence-read.py`; the capture protocol's last source is 49.
- After GPUFENCE the CP is idle at ring word 871, fence 10,009; the interrupt is masked and the SPI disabled.

**The cheap CP gate done (2026-12-09, run 81; owner: "Yes, cheap gate first", then "Yes, run chain and GPUFAST"): 0056, GPUFAST.**
- **What runs:** console GPUFAST, once per boot after GPUFENCE, under the GPU owner's lock.
  - **Profile:** 64 rounds, each timing every part of the full CP gate alone. Read-only, the same calls the gate makes, nothing else running.
  - **Run:** GPUFENCE's 10,000 fences again (the same engine, now told where to start and which gate to use), from where GPUFENCE ended (word 871, fence 10,009) to word 215, fence 20,009, 69 wraps.
  - Every access in the run takes the cheap gate; the full gate runs first, after at most 1,024 cheap passes or 10 ms, at every status sample and at the end.
- **The cheap gate** keeps the thread context, the GPU owner's lock and every owner's token and book (in memory). It reads what can change underneath: the clock controller's CX and config (before any GPU register), the GPU's power status, and the SMMU's fault status (global and the five context banks).
  - It leaves to the full gate what changes only through owners the held lock keeps out: the GMU and its resources and interrupt, the bus, the clock branches, the SMMU's programming and the backing's pins.
- **Host model** (`t56/host`): GPUFENCE's 10 cases unchanged, plus 6. GPUFAST as on the phone (the cadence held, the run's passes counted), GPUFAST before GPUFENCE or after a failed one, a part refusing in the profile (nothing touched or quarantined), the cheap gate refusing mid-run, a full pass refusing mid-run, and an 11 ms cheap pass (the next pass is a full one). It passes repeatedly, four copies in parallel, and under ThreadSanitizer with no races in the new code.
- **On the phone (run 81):** the chain matched run 80, GPUFENCE ran as in run 80 (full gate 90.7 µs, 2,063 deliveries), then GPUFAST returned `result=0`, profile and run done.
  - All 10,000 fences retired in order; 2,219 deliveries, none empty or stray; no fault in 9 samples; the mask is 0 and the SPI disabled afterwards.
  - Gate passes: 12,195 cheap, 24 full. The longest cheap run was 778: the 10 ms limit came before 1,024.
- **Where the full gate's time goes** (each part alone, averages; 129 µs in all, timed alone; 92 µs inside GPUFENCE):

  | Part | µs |
  |---|---|
  | The SMMU's live check (fault status and programming, 23 register reads) | 67.1 |
  | The VM owner and its parents | 40.0 |
  | – of which the GMU's interrupt owner | 22.1 |
  | – of which the GMU's resources after firmware (bus, 3 clock branches) | 16.6 |
  | – of which the namespace and first attach, the GMU boot gate (memory) | 0.6, 0.4 |
  | The CP context | 15.2 |
  | – of which the backing's pins (every page of 7 pools) | 13.7 |
  | The clock gates (12 registers) | 5.9 |
  | The GPU's power (5 registers) | 2.5 |
  | The thread check | 0.1 |
  | **The cheap gate** | **16.0** (11.6 in the run) |

- **Numbers, GPUFAST against GPUFENCE (averages):**

  | | GPUFENCE (run 80) | GPUFAST (run 81) |
  |---|---|---|
  | One gate pass | 91.8 µs | 11.6 µs cheap, 115 µs full |
  | A submission | 90.3 µs | 12.4 µs |
  | A delivery's service | 108.7 µs | 17.8 µs |
  | WPTR store to the handler | 4.4 µs | 4.3 µs |
  | WPTR store to the driver thread | 15.9 µs | 18.9 µs |
  | WPTR store to the submitter | 138 µs | 48.8 µs |
  | One at a time | 246 µs per fence | 63.8 µs per fence |
  | 128 in flight | 11,213 fences/s | **72,307 fences/s** |

- **Facts learned:**
  - The SMMU's registers are the slow ones. Its live check is half the full gate; the GPU's and the clock controller's registers cost about 0.5 µs a read. Each SMMU read through the VM owner also repeats the VM's memory checks (0.6 µs).
  - The cheap gate is now most of a submission (11.6 of 12.4 µs). If it matters later, the SMMU fault status could be read without the per-read VM checks, or once per delivery instead of per access. Not needed for steps 3–7.
  - Waking the submitter now takes about 30 µs after the driver thread runs, where it took 120 µs; the interrupt path itself did not change.
- Record: capture source 50 (KGF1 for the run, then KGS1, 3,456 B), `tools/kebab-gpufence-read.py` reads both; the capture protocol's last source is 50.
- After GPUFAST the CP is idle at ring word 215, fence 20,009; the interrupt is masked and the SPI disabled.

**Step 3 done (2026-12-09, run 82; owner: "Yes, start step 3", then "Yes, run chain + GPUSPACE"): 0057, GPUSPACE.**
- **What runs:** console GPUSPACE, once per boot after GPUFAST, under the GPU owner's lock, polled (the interrupt stays masked).
  - Two clients, each with its own 16 KiB table chunk (root, L2, L3) and ASID: A (ASID 3) with a 64 KiB buffer at 0x20000000, B (ASID 4) at 0x20100000.
  - Each table also has the kernel table's root entries 1–3 (the ring and the fence page) and nothing else. The CPU walks both tables before the GPU sees them.
  - **Switch,** with the CP idle: the full gate; bank 1's TTBR0 (root and ASID), read back; TLBIASID for that ASID and TLBSYNC; the full gate again.
  - Every submission starts with `CP_EVENT_WRITE CACHE_INVALIDATE` (0x31), as msm's `a6xx_set_pagetable()` ends.
  - **Rounds 1–4:** A, B, A, B. Each client's IB marks its 15 other pages and copies its secret from page 0 to page 1 with `CP_MEM_TO_MEM`. Both buffers are compared whole after every round.
  - **Round 5:** the kernel's table again (ASID 2), a fence only.
  - **Round 6:** A's IB copies from B's secret's address into A's page 2, then writes a word into A's page 3.
  - After round 6 nothing is written to the GPU or the SMMU. Only the fence page, bank 1's fault registers and both gates' answers are read. The CP is quarantined and the GPU ends for the boot.
- **The full gate's SMMU check** compared bank 1's TTBR0 with the attach value. It now compares it with `kvg_space_ttbr0`, the client table installed, while one is.
- **Host model** (`t57/host`, 14 cases). It models bank 1 with TTBR0, an ASID-tagged TLB and fault registers; a UCHE tagged by address only; and the CP fetching the ring and IBs through the current table.
  - The run, with the GPU continuing past the fault and with the CP stopping at it.
  - A UCHE that ignores the invalidate: B's secret reaches A and is caught as a leak.
  - B's page in A's table: the walk refuses before anything is touched.
  - TTBR0 not taking; TLBSYNC stuck; `CP_MEM_TO_MEM` ignored (round 1 fails, the switch back to the kernel's table works).
  - The fault reported elsewhere or as a global fault; the preconditions; an allocation failure.
- **On the phone (run 82):** the chain and GPUFAST matched run 81. GPUSPACE returned `result=0`, phase done, in 106 ms (100 of them the final wait).
  - **Rounds 1–5:** every word of both buffers as expected after each round (15 marked pages per client, the copies right). TTBR0 read back every time, each TLB sync took 2 polls, and every fence had landed by the first status sample.
  - **Round 6:** bank 1's FSR 0x402 (a translation fault; bit 10 is the FORMAT field, long descriptor), FAR 0x20100100 (exactly B's secret), FSYNR0 0x70003 (level 3, a read), GFSR 0.
  - A's landing word and the word after it stayed untouched; nothing else changed in either buffer. B's secret did not reach A.
  - The CP stopped at the faulting read: the fence stayed at 20,014 and the RPTR shadow at word 280 for the whole 100 ms wait. Both gates refuse afterwards (5).
  - The phone stayed up: the record was captured over USB afterwards.
- **Facts learned:**
  - Per-client tables work with the CPU switching them: TTBR0 at run time, TLBIASID per ASID. The CP fetches the ring through each client's table, which shares the kernel's root entries.
  - `CP_MEM_TO_MEM` (0x73: flags, destination, source A) and `CACHE_INVALIDATE` work on this A650.
  - With bank 1 terminating faults (no stall), the CP does not continue past a faulted read. It stops there and nothing after it runs, so a fault leaves the ring stuck. Step 4 can detect it by the fence not landing together with bank 1's FSR; the GPU then stays off until recovery (step 7) exists.
  - Bank 1's FSR reads 0x400 with no fault (the FORMAT field). The fault mask (`KFContextFaultBits`) already ignores it.
- **Still open:**
  - The kernel's pages are in every client table with the same unprivileged attributes. Privileged-only needs `CP_APRIV_CNTL` programming, which nothing does yet; needed before step 5.
    - *Corrected at step 5:* GPUCP has written `CP_APRIV_CNTL` 0x6e (Linux's a650 value) since run 75. What was missing was clearing AP[1] on those leaves in the client tables; 0059 does that.
  - A round's `done_us` stops at the start of the status sample that saw the fence, so it reads 0–1 µs. The real time is under one sample.
- Record: capture source 51 (KGT1, 2,496 B), `tools/kebab-gpuspace-read.py`; the capture protocol's last source is 51.
- After GPUSPACE the GPU is quarantined for this boot; run 82 stays up without it.

**Step 4 done (2026-12-09, run 83; owner: "Yes, start step 4", then "Yes, both"): 0058, GPUFAULT and GPUHANG.**
- **What runs:** console GPUFAULT or GPUHANG, one of them per boot, after GPUFAST (GPUSPACE must not have run), under the GPU owner's lock. It uses GPUFENCE's engine (driver thread, interrupt, sleeping waits) with the cheap gate, under the kernel's table.
  - The watchdog: no retirement for 500 ms with work in flight. A waiter's own limit is 2 s. GPUFENCE and GPUFAST keep 100 ms and 250 ms.
  - 8 fences, each retired before the next. Then one batch with a single WPTR store: `CP_INDIRECT_BUFFER` into region 4 (0x90010000, GPURENDER's target before), its fence, and 3 fences behind it.
  - **GPUFAULT's buffer:** `CP_MEM_TO_MEM` from 0x20000000 (nothing maps it in the kernel's table), then `CP_MEM_WRITE` of a marker word.
  - **GPUHANG's buffer:** `CP_WAIT_REG_MEM` (WRITE_EQ, POLL_MEMORY, delay 16) on a region 4 word that never holds the awaited value, then the same marker write.
  - **The verdict:** when the watchdog fires, or the driver thread's gate refuses at a delivery, the cheap gate is asked why. 5 (an SMMU fault) means bank 1's FSR, FAR, FSYNR0/1 and GFSR are read through the VM owner: a fault there is EFAULT. A gate that passes means a hang (ETIMEDOUT). Any other answer is passed on as it is.
  - The driver thread stops. Every wait in flight returns the verdict, and a later submission returns it before any gate or GPU access.
  - **The close:** the SPI is disabled, then the mask is set to 0 and the latch cleared if the gate allows it. After a fault the gate refuses, so the mask stays at the timestamp bit with the SPI off. The CP is sampled if the gate allows it.
  - **GPUHANG only:** the CPU then writes the awaited value. The CP must finish the batch and go idle.
  - The CP is quarantined whatever the result. Bank 1's fault is never acknowledged.
- **The engine** (KebabNativeA650Fence.h) gains the classified stop (`KGFClassify()`), settable watchdog and wait limits, and submissions of any words.
  - It also closes the interrupt in a safer order: SPI off, then the GIC read until nothing is pending or active, and only then does the handler's waiting flag fall.
  - A parallel host stress showed the old order (flag first) could count a handler already taken as a stray, failing GPUFENCE's final check. The chain's GPUFENCE and GPUFAST passed with the new order on both boots.
- **Host model** (`t58/host`, 25 cases: GPUFENCE's and GPUFAST's 16, plus 9). The model's GPU runs the call (copy, memory wait, write), faults on any read outside region 4 (both gates then refuse with 5), and holds the GIC's active bit while a delivery is in flight.
  - Both tests as on the phone. One of the two per boot. Before GPUFAST, or after GPUSPACE: nothing touched.
  - A read that does not fault: the bad fence retires and the run fails, quarantined.
  - A wait never released: the drain times out after 100 ms.
  - A stale interrupt after the fault: the driver thread's gate gives the verdict at once.
  - A power refusal during the good fences, and at the watchdog: neither a fault nor a hang.
  - Under 64 parallel runs, the only failures came from the model's handler being descheduled for over 1 ms while marked active (the close's GIC poll bound); with a wider bound in a copy of the model, 64 of 64 passed.
- **On the phone (run 83), one boot each.** The chain matched run 82 both times.
  - **GPUFAULT:** `result=0`, phase done, in 508 ms. The 8 fences retired (client wait 61 µs on average).
    - The watchdog gave the verdict after 506 ms: EFAULT. Bank 1: FSR 0x402 (translation fault), FAR 0x20000000, FSYNR0 0x70001 (level 1, a read), GFSR 0.
    - All four waits and a later submission got EFAULT, the late one with no gate pass.
    - The fence stayed at 20,017; the landing and marker words stayed untouched. The CP sample and the mask write were refused (5); the SPI is off, and nothing is pending at the GIC.
  - **GPUHANG:** `result=0`, phase done, in 513 ms. The verdict after 511 ms: ETIMEDOUT, with no fault anywhere and every wait failed.
    - The CP while waiting: `RBBM_STATUS` 0xc00015, `CP_RB_RPTR` 303 (the batch's end), but the RPTR shadow at 272.
    - The mask went back to 0 and the SPI off. After the CPU's write the CP finished the batch in 18 µs: fence 20,021, shadow 303, `RBBM_STATUS` 0x1, the marker word written.
  - The phone ran on normally after each: no panic, no Wi-Fi drop, the records captured over USB.
- **Facts learned:**
  - The kernel's table reports an unmapped address at level 1 (its root entry is empty); a client table's empty L3 entry was level 3.
  - `CP_RB_RPTR` runs ahead of execution (the CP had read the whole batch while stuck in its first packet); the RPTR shadow stays at the packet being run. Use the shadow, or the fence, to know where the CP is.
  - `CP_WAIT_REG_MEM` on memory works, and the CP sees a CPU write to non-cacheable memory within tens of µs. With the mask 0, the trailing fences left nothing in `RBBM_INT_0_STATUS`.
  - With no fence after a bad call, only the watchdog can notice. Detection costs the watchdog period (500 ms, plus up to 10 ms for the idle wakeup).
- **Still open:**
  - RBBM's error interrupts (CP hardware error, opcode error, protect fault, hang detection) are still masked. Errors other than SMMU faults are found by the watchdog and recorded through the CP sample's status registers.
  - After a fault the RBBM mask stays set for the boot (the gate refuses the write; the SPI is what is off). Recovery (step 7) has to clear it.
  - From step 3: privileged-only kernel pages (`CP_APRIV_CNTL`) before step 5. Done in step 5 (0059).
- Record: capture source 52 (KGF1 for the engine, then KGE1, 1,904 B), `tools/kebab-gpufault-read.py`; the capture protocol's last source is 52.
- After GPUFAULT or GPUHANG the GPU is quarantined for that boot. The phone is on run 83's second boot (after GPUHANG) without it.
- **Next:** step 5, the user client (decoder and tunnel on the host, registered but matched by nothing until stage 3). `CP_APRIV_CNTL` for the kernel's pages comes first. Asked for before it runs.

**Step 5 done (2026-12-09, run 84; owner: "Yes, start step 5", then "you get my permit to go on when things go as plan"): 0059, the user client and GPUCLIENT.**
- **What it adds:**
  - `kebab_gpu_abi.h`: houji's version 1 records (17 methods, plus SubmitBatch), with their sizes asserted.
  - **The decoder** (`KebabGpuAbiDecoder.h`): every method direct or through the NTNL tunnel, exact sizes in and out, a handle table per connection (up to 4,096), queues, metadata, CPU-map tokens. On close, everything goes back to the core.
  - **The A650 core** (`KebabNativeA650Client.h`), the only part that knows the GPU:
    - a table and ASID per connection (ASIDs 16–19, 4 at most; the kernel keeps ASID 2), objects at the addresses the client chooses inside its window (0x01000000–0x80000000);
    - each submission is a cache invalidate, the command buffers and a fence on the ring, through the engine's word submission. When the client changes, a switch comes first: drain, then under the engine's lock the full gate, TTBR0, read back, TLBIASID and TLBSYNC, then the full gate again;
    - an object is freed only once the last fence that could use it has retired, and a closed space's table goes with its last object;
    - each client table carries the kernel's ring and fence pages privileged-only (AP[1] clear) and the 8 SQE pages as the kernel maps them.
  - **`AGXDeviceUserClient`** (`KebabGpuUserClient.h`), the name the stock sandbox admits: open type 0x4147, structures inline only, CPU maps returned write-combined by `clientMemoryForType()`. Its metaclass is registered from boot, but no service names it and nothing creates one until stage 3.
- **What runs:** console GPUCLIENT, once per boot, after GPUFAST (GPUSPACE, GPUFAULT and GPUHANG must not have run), under the GPU owner's lock, on GPUFENCE's engine with the cheap gate, from where GPUFAST left the CP (ring word 215, fence 20,009). It is GPU-ending: once client work is on the ring, the CP is quarantined whatever the result (code 14).
  - First the checks: the class registered, `CP_APRIV_CNTL` reading 0x6e, and the kernel's ring, SQE and fence leaves as expected.
  - Three loopback connections go through the same decoder and core a user client would use.
  - **C** lives a whole life: objects, mappings, a command buffer writing its own object, the wait, the frees, the close. Then its table and objects are gone and the kernel's table is back.
  - **A and B** have objects at the same GPU addresses in their own tables, written in turn (each change of client a switch). A also uses SubmitBatch, an import of kernel pages (4 KiB of a 16 KiB page), metadata, a CPU-map token, queues, timestamps and status.
  - Calls that the decoder or the core must refuse: none of them may reach the GPU.
  - **The privilege test:** A's command buffer writes a marker, then a word of the fence page (0x90020100), then a second marker.
- **Host tests** (`t59/host`, kept out of the repo like the others):
  - The decoder against a fake core: 14 groups, 136 checks (sizes one byte short and long, the tunnel, the window's edges, overlaps, stale handles, the table full, close while a wait runs), under AddressSanitizer and UBSan.
  - The core and GPUCLIENT with the real engine, on real threads. The model's CP sits behind bank 1 with an ASID-tagged TLB filled by walks and emptied only by TLBIASID, AP checks as `CP_APRIV_CNTL` 0x6e has them, and physical pages that are never reused, so a stale leaf, TLB entry or freed table is caught. 17 cases:
    - the run with a faulted write dropped (terminate) and with the CP stopping;
    - the refusals before GPUFAST or after GPUSPACE or GPUFAULT;
    - the class missing, `CP_APRIV_CNTL` reading 0x6f, an SQE leaf or the ring leaf changed;
    - the ring fetched unprivileged (the ring itself faults), no privilege check at all (the bad word lands; caught);
    - an allocation or table chunk refused, a hang in A;
    - three stresses, with 3–7 threads opening, mapping, submitting and closing (up to 600 spaces, 9,600 submissions, one with a slow CP so the ring fills).
  - 8 copies in parallel passed. The first build had flagged the decoder writing Submit's reply through a cast pointer (alignment); fixed before the run.
- **On the phone (run 84):** the chain matched run 83's second boot (ZAPAUTH once), then GPUCLIENT returned `result=0`, phase done, in 22.9 ms.
  - The checks passed: the class registered, `CP_APRIV_CNTL` 0x6e, bank 1's SCTLR 0xc00027.
  - The leaves: the ring page is unprivileged in the kernel's table and privileged-only in the clients' (only AP[1] differs); the fence page the same way; the 8 SQE pages are copied unchanged.
  - 3 spaces (ASIDs 16, 17, 18), 5 switches, 10 TLB invalidations (2 polls each).
  - 9 objects and an import; 39 pages mapped; 17 table pages.
  - 6 submissions (fences 20,010 to 20,015), every word as expected: C's own; A's data, copy, batch and small object; B's word at A's GPU address (B never saw A's); the import's word, with the rest of the 16 KiB page untouched.
  - 69 calls (65 tunnelled), 19 refused, all 76 logged results as expected. Nothing reached the GPU while refusing.
  - **The privilege test:** the first marker was written; the fence page's word kept its old value; the second marker was not written.
    - Bank 1: FSR 0x408 (a permission fault, long format), FAR 0x90020100, FSYNR0 0x70013 (level 3, a write, unprivileged), GFSR 0.
    - The verdict was EFAULT, from the driver thread's gate at a delivery (not the watchdog).
    - A's GetStatus reported 1 fault and B's 0. B's earlier fence still waited fine; B's new submission got `kIOReturnIOError` before the GPU.
  - Retired 20,014 of 20,015. C's space was freed; A's and B's 2 spaces stay with the boot, since the lost GPU may still hold them.
  - The SPI is off and the mask is left set (the gate refuses after a fault), as in 0058. The phone ran on normally: no panic, the record captured over USB.
- **Facts learned:**
  - `CP_APRIV_CNTL` 0x6e works as Linux relies on. The ring's own fetch, its fence writes (`CP_EVENT_WRITE`) and the RPTR write-back went through privileged-only leaves in every client table (5 fences landed). A command buffer's write is unprivileged and gets a permission fault.
  - **A faulted write is not a faulted read.** After the read faults (runs 82, 83) nothing raised an interrupt, and only the watchdog noticed (500 ms). After this write fault a fence interrupt did come, so the verdict took milliseconds. Yet the command buffer's next write did not land.
    - Most likely the CP left the command buffer at the fault and ran the ring's fence 20,015. Not proved: the gate refuses before the fence page is read.
    - The model's "write dropped, buffer continues" variant is not what this A650 does.
  - Clients sharing GPU addresses in their own tables and ASIDs, switched by the CPU between submissions, never see each other's objects. The same holds with frees deferred to the last fence and tables freed with the space.
- **Still open:**
  - Whether the ring runs on after a command buffer's faulted write. Record the CPU's own read of the fence page at the verdict, as 0058 did (for step 7).
  - The user client's IOKit path (`externalMethod`, `clientMemoryForType`'s write-combined maps, `clientClose` and `clientDied`) runs only from userland at stage 3. The host tests cover the decoder and core under it.
  - When the GPU is lost, live clients' objects and tables stay allocated for the boot. Recovery (step 7) has to free them.
  - 4 client spaces at most (ASIDs 16–19).
  - From step 4: RBBM's error interrupts are still masked.
- Record: capture source 53 (KGF1 for the engine, then KGC1 with every call's result, 2,600 B), `tools/kebab-gpuclient-read.py`. The capture protocol's last source is 53.
- After GPUCLIENT the GPU is quarantined for this boot; the phone is on run 84 without it.
- **Next:** step 6, the chain at boot without the console (a kernel thread runs the stage 1 chain, ZAPAUTH still once). Asked for before it runs.

**Step 6 done (2026-12-10, runs 85–87; owner: "Yes, start step 6", with the standing permit to go on when things go as planned): 0060, the GPU chain at boot.**
- **What it adds:**
  - **The switch:** `/chosen/hios-gpu-boot` (not 0). Without it nothing runs and the boot is as before.
  - **The thread:** `kebab_gpu_boot()` is called in bsdinit_task right after Wi-Fi's boot hook, before launchd. It starts the `gpu-boot` kernel thread and returns.
  - The thread runs the console's stage 1 chain, GPUPOWER to GPUIRQ (21 steps), through the console's own functions, in the console's order, each once. ZAPAUTH still runs once per boot. Each step prints the console's own end line, then `KEBAB GPUBOOT: step N NAME; result= ok= us=`.
  - **A step passes** only with what a healthy boot shows: result 0; LOWDMA's fixed receipt (result 17, flags 0x419); LOWDMANC's 260 pages; LOWDMARW's phase 8; ZAP*'s worker 0. The first other answer stops the chain. The GPU is then left as that step left it, as on the console.
  - **The RPMh channel:** a vote that finds the channel taken fails instead of waiting. Its users at boot:
    - touch votes before bsdinit_task;
    - Wi-Fi votes on its own `wifi-boot` thread, beside the hook;
    - the console.
  - So the thread first waits, at most 30 s, until Wi-Fi says its supply votes are over. That is the new `kebab_wifi_boot_votes`: 0 no Wi-Fi at boot, 1 voting, 2 over. If the wait times out, nothing is touched.
  - It also touches nothing if a hold wrapper's once-only state is already set (a console run). While it runs, the console refuses the GPU and RPMh commands (41 ids) and captures 17 and 33.
  - **Console `GPUBOOT`** (read-only) prints the record. It also shows backboardd's spawn time (`p_stats->ps_start`, the boot clock) against the chain's end.
  - **The record:** capture source 54 (KGB1 schema 2, 688 B), `tools/kebab-gpuboot-read.py`. The capture protocol's last source is 54.
  - Patch script `tools/patch-kebab-gpu-boot.py`.
- **Host test** (`t60/host`): the stop logic with fake steps, under AddressSanitizer and UBSan.
  - All 21 pass with Wi-Fi absent, already done, done after 500 ms and after 29.99 s. A Wi-Fi wait that times out touches nothing.
  - A console run first touches nothing, and the record names the state.
  - Each of the 21 steps failing, with a result and without one (EIO), stops the chain exactly there.
  - The LOWDMA, LOWDMANC and LOWDMARW judgements were checked against run 84's end lines, one field off each way.
  - The record's layout.
- **ADT:** `kernel.macho-gpu-boot.adt` (`7b02ae28…`) = run 84's `kernel.macho-srgb-saf-gpu.adt` (`eaae87e5…`) + `hios-gpu-boot` = 1. Nothing else differs. Normal 604-byte arguments.
- **Run 85** (kernel 85, `kebab-p85gpuboot.img` 14abd568…): the thread refused, reason "a step had already run", and touched nothing. The phone booted normally and Wi-Fi joined.
  - The cause was my guard. It also read LOWDMA's snapshot, and before LOWDMA runs that snapshot already shows state 3: the boot's fixed receipt counts as complete.
  - LOWDMA*, ZAP* and PASQUERY keep their own once-only latches, and ZAP* need GMUINIT's. So the guard now reads only the 15 hold states, and the record keeps which one was set.
- **Run 86** (kernel 86, `kebab-p86gpuboot.img` a18b7ac4…):
  - All 21 steps passed. The thread started 42.85 s after boot, Wi-Fi's votes were over 50 ms later, and the chain ran from 42.900 s to 43.175 s (274.8 ms).
  - Every step's end line was identical to run 84's (GPUIRQ's timings aside). ZAPAUTH ran once.
  - Then on the console:
    - GPUMAP, GPUFENCE and GPUFAST gave `result=0`.
    - GPUCLIENT gave `result=0`, its lines as run 84's. Only the leaves' physical addresses (same attribute bits) and the protected word's value differed; that word was unchanged by the attempted write, as before.
  - backboardd had not been spawned when the chain ended. The report's comparison was wrong (about 61 h): schema 1 compared calendar times, and the calendar clock is set later in boot than the chain ends.
- **Run 87** (kernel 87, `kebab-p87gpuboot.img` d46c7fe7…, the committed patch; schema 2 uses the boot clock):
  - All 21 steps passed again. The chain ran from 42.895 s to 43.619 s (724.2 ms).
    - LOWDMARW (180 ms) and ZAPSTAGE (223 ms) were slower than in run 86 (34 ms and 33 ms): the rest of the boot runs beside the thread.
  - **backboardd was spawned at 48.175 s, 4.56 s after the chain ended.** The GPU is ready before backboardd starts.
  - The console chain and GPUCLIENT matched run 86. Only GPUCLIENT's TLB-sync poll counts differed (12,5,16 against 10,5,10).
  - No panic; Wi-Fi joined (the ASSOCIATE answer at about 72 s).
- **Facts learned:**
  - The RPMh channel's only users before launchd are touch (synchronous, before bsdinit_task) and Wi-Fi's supplies on `wifi-boot`. Wi-Fi's are over about 50 ms after the hook.
  - The calendar clock is not usable for boot timing before launchd; the boot clock is.
  - Under boot load the chain takes 0.3–0.7 s, and backboardd comes about 4.5 s after it ends.
- **Still open:**
  - The console refusal path did not run on the phone (no command came while the thread ran); it is not host-tested either, being kernel code. Its only effect is a printed refusal.
  - A chain that stops at boot leaves its steps latched, as on the console: no retry until the next boot.
  - From step 5: the user client's IOKit path waits for stage 3; a lost GPU's client objects stay allocated (step 7); 4 client spaces at most; RBBM's error interrupts are still masked.
- After GPUCLIENT the GPU is quarantined for this boot; the phone is on run 87 without it.
- **Next:** step 7 (recovery by CP restart), asked for separately, or stage 3's first piece. Stage 2's other steps are done.

**Step 7, first attempt (2026-12-10, run 88; owner: "Yes, start step 7", then "Yes, run it"): 0061, GPURECOVER. A CP restart without a power cycle is not enough: stopping the SQE does not bring a hung CP to idle.**
- **What it adds:**
  - Console `GPURECOVER` (120), once per boot, after GPUFAST and before GPUSPACE, GPUFAULT, GPUHANG and GPUCLIENT. It is refused while the boot chain runs.
  - Three rounds on GPUFENCE's engine with GPUFAST's gate. Each runs 8 fences (the first behind a call that writes a proof word), then 0058's batch and 0058's verdict. The batch's call hangs (round 1), reads 0x20000000 (round 2) or writes there (round 3).
  - Recovery uses no reset, power cycle or TrustZone call:
    1. Stop the driver thread and close the interrupt.
    2. After a fault, write bank 1's fault bits back to its FSR. Only TF or PF; no global fault, no stall. Then set the RBBM mask to 0 and clear the latch.
    3. Write `CP_SQE_CNTL` 0 and wait until `RBBM_STATUS` is idle, 10 ms at most.
    4. Fill the bad call and the whole ring with CP_NOPs, and write the ring registers again with GPUCP's values.
    5. Set `CP_RB_WPTR` to the CP's read pointer. Put `CP_ME_INIT` (GPUCP's words) and a fence there, write `CP_SQE_CNTL` 1, and wait for the fence.
  - After round 3, GPUFENCE's 10,000 fences run. Then round 1's wait word gets its value, and the abandoned wait must not come back.
  - An allow-list checks each register write (register and value).
  - A recovered GPU stays up. A failure after the GPU was touched quarantines the CP.
  - Record: capture source 55 (four KGF1 engine records, then KGR1; 8,256 B), `tools/kebab-gpurecover-read.py`. The capture protocol's last source is 55.
- **Host model:** 13 cases. They cover a phone-like run, a read pointer that runs ahead, a read pointer reset by the stop, a CP that runs on after a fault, a CP that replays, an SQE that only pauses, a CP that never goes idle, an ignored FSR write, a stalled fault, a wait that comes back, and refusals. All pass, also under ASan/UBSan and with 8 copies in parallel. The model found one ordering bug: the bad call was overwritten with CP_NOPs before the SQE stop. That now happens after the stop.
- **Run 88** (kernel 88, `kebab-p88recover.img` 44bd8504…):
  - The boot chain passed 21/21, Wi-Fi joined, and there was no panic. GPUMAP, GPUFENCE and GPUFAST gave the same results as in run 87.
  - The first GPUFENCE never reached the phone, and the phone printed nothing for it. GPUBOOT answered right after, and the resent GPUFENCE ran normally. The console takes a command only when it arrives whole in one USB packet.
  - **GPURECOVER: `result=60` (ETIMEDOUT), round 1, reason halt.**
    - Round 1's 8 fences and its proof word were right. The watchdog found the hang after 500.8 ms. At the verdict the fence was 20,017 and the shadow 275 (the CP at the call), and region 4 was untouched.
    - `RBBM_STATUS` was 0xc00015 at the verdict and 0x800005 after the thread stopped and the interrupt closed. Bits 2 and 23 (CP busy, GPU busy) stayed set. RPTR = WPTR = 307.
    - `CP_SQE_CNTL` 0 was written and read back as 0, but `RBBM_STATUS` stayed 0x800005 for 10.1 ms (27 polls). So nothing more was written, and the CP was quarantined. Rounds 2 and 3 did not run.
  - The phone kept running, with no panic.
- **Facts learned:**
  - `CP_SQE_CNTL` 0 does not bring a CP that is in `CP_WAIT_REG_MEM` to idle: CP busy stays set. A restart without a reset or power cycle would start the CP again with the old wait still in progress.
  - Step 4 found that a faulted read also leaves the CP stopped at that point. So a restart without a power cycle does not cover a hang, and probably not a fault either.
  - A console command can be lost on its way in. The phone ignores a command that does not arrive whole.
- **Next:** asked for. The options are the plan's fallback (a full GX power cycle with the ZAP "resume" TrustZone call, as Linux's own recovery does) or a cheaper probe first.

**Step 7, second attempt, first half (2026-12-10, run 89; owner: "Full power cycle", then "Yes, run it"): 0062, GPUGXOFF. GX is switched off on a hung GPU as Linux does it, and it works.**
- **Why in two halves:** the power-off comes first. The power-on half (0063: GMU cold boot, HFI, CP init, and the secure exit with `CP_SET_SECURE_MODE` 0) is designed from the state run 89 recorded.
- **What it adds:**
  - Console `GPUGXOFF` (121), once per boot, after GPUFAST and before GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG and GPUCLIENT. It is refused while the boot chain runs, and after GPURECOVER.
  - It hangs the CP with 0061's round 1 (8 fences, then a call stuck in `CP_WAIT_REG_MEM`, found by the 500 ms watchdog; the thread stopped, the interrupt closed).
  - Then the power-off Linux runs for a hung A650 (`a6xx_recover()`, `a6xx_gmu_force_off()`, the GX GDSC's disable):
    1. `CP_SQE_CNTL` 3.
    2. The GMU's keepalive cleared if set, and the GMU interrupt masked through its owner (SPI 336/337 off, its bits masked at the GMU).
    3. The RSCC's four TCS awaited idle (10, 10, 10, 1 ms; waited, never refused).
    4. The AHB fence opened (`AHB_FENCE_STATUS_CLR` 7, `AO_AHB_FENCE_CTRL` 0), then `CM3_SYSRESET` 1.
    5. `RBBM_GBIF_HALT` 1, `GBIF_HALT` 1 then 2, each acknowledged, then `GBIF_HALT` 0.
    6. `RBBM_SW_RESET_CMD` 1, held 100 us.
    7. From the CPU (GPU CC, newly mapped): GX_GDSCR SW_COLLAPSE, CFG_GDSCR "power-down complete" within 1.5 ms, then the GX clamp (`GX_DOMAIN_MISC` bit 0).
  - CX stays on. Unlike Linux, a missing acknowledge or a GDSC that does not collapse stops it.
  - Every GX access is gated on GX_GDSCR and SPTPRAC; every store is on an allow-list. The RSCC is mapped read-only.
  - Nothing powers GX up again in that boot: once the GPU was touched it is quarantined, ECANCELED when all went to plan.
  - Record: capture source 56 (the hang round's KGF1, KGR1 with round 1, then KGX1; 5,376 B), `tools/kebab-gpugxoff-read.py`. The capture protocol's last source is 56.
- **Host model:** 17 cases: a phone-like run (the exact store sequence), keepalive set, TCS never idle, each of the three GBIF acknowledges never coming, a GDSC that never collapses, the interrupt owner refusing, the GX clock reading off after the CM3 reset, a clamp already set, a GMU watchdog bite, and five refusals before any store. No case touches GX after its collapse was asked. All pass, also under ASan/UBSan and with 8 copies in parallel.
- **Run 89** (kernel 89, `kebab-p89gxoff.img` c910234e…):
  - The boot chain passed 21/21, Wi-Fi joined, and there was no panic. GPUMAP, GPUFENCE and GPUFAST gave the same results as in run 88.
  - **GPUGXOFF: `result=0`, phase done, 615 ms** (the hang round 514 ms of it).
    - The hang was run 88's: the watchdog's verdict after 508.3 ms, fence 20,017, shadow 275, `RBBM_STATUS` 0x800005 after the stop.
    - `CP_SQE_CNTL` read back 3. The keepalive was already 0. The interrupt owner's mask answered 0. The TCS were idle at the first poll. The AHB fence control was 0. `CM3_SYSRESET` read back 1.
    - The GBIF acknowledges came at the first poll (see below). The reset was held 244 us.
    - GX_GDSCR 0xf8222800 was written 0xf8222801; "power-down complete" came after 2 polls, 28 us. The clamp read back set.
    - After: GX_GDSCR 0x222801 (power-on bit clear), CFG 0x88400, `GX_DOMAIN_MISC` 0x3c0001, SPTPRAC 0xc0 (GX headswitch and clock off). CX_GDSCR stayed 0xf8222800. The same 100 ms later. No AO interrupt.
    - `CX_BUSY` went from 0x70800004 (hung) to 0x30000000.
  - The phone kept running, with no panic. Since then the console has sent only the capture.
- **Facts learned:**
  - The CPU can collapse GX's GDSC with the GMU's CM3 held in reset; it takes about 28 us.
  - `RBBM_SW_RESET_CMD` is not readable: it reads 0xdeafbead before and after the write. 0062's check that its bit 0 reads back set passed only because 0xdeafbead has bit 0 set. Linux reads it only to order the write; 0063 drops the check.
  - `GBIF_HALT_ACK` already read 0x1 on the hung GPU before any halt request, and 0x3 once the CM3 was held. So its acknowledges came at the first poll and do not show the halts were processed (Linux's polls have the same limit). `RBBM_GBIF_HALT_ACK` did go from 0 to 1 after its request.
  - The RBBM software reset clears the CP: `CP_SQE_CNTL`, `CP_RB_RPTR` and `CP_RB_WPTR` read 0 and `RBBM_STATUS` 0x1 (idle) while it is held.
  - `RPMH_POWER_STATE` and the RSCC control acknowledge read 0 throughout.
  - The kernel log cuts a printf line at about 300 characters: GPUGXOFF's hang line lost its end and ran into the next line. The capture has it all. Keep lines shorter.
- **Next:** 0063, the power-on half, asked for separately.

**Step 7, second attempt, second half (2026-12-10, run 90; owner: "Yes, start 0063", then "Yes, run it"): 0063, GPUCYCLE. The power-off works again; the power-on stops at the GPU RSC's wake.**
- **What it adds:**
  - Console `GPUCYCLE` (122), once per boot, after GPUFAST. It is refused while the boot chain runs, and after GPUGXOFF or GPURECOVER.
  - It runs 0062's power-off (hang round, SQE halt, GMU interrupt masked, TCS idle, AHB fence, CM3 held, GBIF, core reset, GX collapsed and clamped).
  - Then the power-on in Linux's order (`a6xx_gmu_resume()`, `a6xx_gmu_fw_start()`, `a6xx_hfi_start()`, OOB GPU_SET, `a6xx_hw_init()`):
    1. The off state checked: GX off and clamped, the CM3 held, the HFI queues as stage 1 left them.
    2. The GMU's TCMs reloaded from the GMU backing's image and read back (8,192 words). `GENERAL_7` 1 if it is not.
    3. The GMU interrupt re-armed by its owner (new `KebabGmuIrqRearm`: masked to armed, owner's token only).
    4. The GPU RSC woken: `RSCC_CONTROL_REQ` 2, its acknowledge, RSCC `SEQ_BUSY` 0, REQ 0 (stage 1's boot sequence).
    5. Stage 1's init table, the CM3 released, `CM3_FW_INIT_RESULT` 0x100, `HFI_CTRL_INIT` 1.
    6. The five HFI messages at sequence 6..10 (version, PERF, BW, CORE_FW_START, DCVS), each acknowledged.
    7. OOB GPU_SET: GX_GDSCR on, CFG "power-up complete", SPTPRAC on. A clamp still set stops it; SW_COLLAPSE is only recorded (Linux never clears it on power-up).
    8. The CP state checked, the GBIF halts cleared if set, the SQE image compared; GPUCP's 143-store table with the SP clock toggle; the ring; the SQE started; `CP_ME_INIT` and its fence.
    9. `CP_SET_SECURE_MODE` 0 and its fence (slot 0x500, apart from GPUFENCE's).
    10. GPUFENCE's run (10,000 fences); the hang round's abandoned wait must stay dead.
  - 0062's `RBBM_SW_RESET_CMD` read-back check is dropped (the register reads 0xdeafbead).
  - Record: capture source 57 (0062's record, a KGF1 for the final run, then KGY1; 8,896 B), `tools/kebab-gpucycle-read.py`. The capture protocol's last source is 57.
- **Host model:** 28 cases (a phone-like run, each step's failure, the refusals, the allow-lists); 0062's 16 cases pass against the new model. All pass, also under ASan/UBSan and in 8 parallel runs.
- **Build:** the first kernel build failed on a name clash (GPUCLIENT's `kebab_gpu_client.h` already uses `KGC_` enumerators). The prefix became `KGY`, record tag "KGY1".
- **Run 90** (kernel `97c88318…`, `kebab-p90cycle.img` `af26823c…`):
  - The boot chain passed 21/21; GPUMAP, GPUFENCE and GPUFAST gave the same results as in run 89.
  - **GPUCYCLE: `result=60` (ETIMEDOUT), phase "GMU interrupt", reason RSC, 638 ms; quarantined.**
    - The power-off was run 89's: the watchdog's verdict after 510.5 ms; GX_GDSCR 0xf8222800 written 0xf8222801, "power-down complete" in 18 us; the clamp set; CFG 0x88400.
    - The TCMs: 8,192 words written and read back, no mismatch, 11.2 ms. `GENERAL_7` was already 1. The interrupt owner re-armed it (0).
    - The RSC: REQ 2 written; `RSCC_CONTROL_ACK` stayed 0 for 81 polls, 10 ms. `RSC_STATUS0` read 0x1000000 throughout, as during boot; `SEQ_BUSY` 0, the TCS idle.
    - Nothing after it ran: the CM3 still held, no HFI, GX still off and clamped. REQ was left at 2.
  - The phone kept running, with no panic. Since then the console has sent only the capture.
- **Facts learned:**
  - Linux v6.12 always puts the GPU RSC to sleep (`a6xx_rpmh_stop()`: REQ 1, `RSC_STATUS0` bit 16, REQ 0) before its next wake: at the end of `a6xx_gmu_rpmh_init()` (probe), in `a6xx_gmu_shutdown()`, and after a failed resume.
  - `a6xx_gmu_force_off()`, the hung path 0062 follows, skips it. But `a6xx_gmu_stop()` then disables the GMU's clocks and drops the GMU device's power domain (CX).
  - 0062 keeps CX on, so the RSC stays awake from stage 1's boot-time wake, and a second wake gets no acknowledge.
  - `RSC_STATUS0` reads 0x1000000 (bit 24) while the RSC is awake: with the GPU running, and after the power-off.
- **Next:** 0063b, asked for (owner: "Yes, build and run"): the RSC put to sleep at the end of the power-off, as Linux's `a6xx_rpmh_stop()`. The new write is `RSCC_CONTROL_REQ` 1 (then 0).

**Step 7, second attempt, done (2026-12-10, run 91; owner: "Yes, build and run"): 0063b, GPUCYCLE with the RSC's sleep. A hung GPU is power-cycled and runs again: the full power cycle works.**
- **What changes (0063's patch and generator revised in place; run 90's version is in commit `d3029cd`):**
  - At the end of the off check, the RSC is put to sleep as Linux's `a6xx_rpmh_stop()`: no request may be pending; `RSCC_CONTROL_REQ` 1; `RSC_STATUS0` bit 16 awaited (10 ms); `RSCC_ACK` recorded; REQ 0 whatever the wait gave; REQ read back 0. A sleep that never comes stops it (reason "RSC sleep", 27), quarantined, before the TCMs.
  - After the wake, `RSC_STATUS0` is recorded too. The allow-list takes `RSCC_CONTROL_REQ` 0, 1 or 2.
  - KGY1 schema 2: the sleep's words take 0063's 22 unused words (`raw_after`), and its time `reserved64`; the size is unchanged (2,176 B). A console line `KEBAB GPUCYCLE: sleep`. The reader decodes both schemas.
- **Host model:** the RSC is now awake after boot, sleeps on REQ 1 (bit 16 after two reads) and acknowledges a wake only from sleep, as run 90 showed. Three new cases (the sleep never coming, a request already pending, an RSC already asleep); 31 in all, plus 0062's 16. All pass, also under ASan/UBSan and in 8 parallel runs.
- **Run 91** (kernel `72c2f44f…`, `kebab-p91cycle.img` `2e3606dd…`):
  - The boot chain passed 21/21; GPUMAP, GPUFENCE and GPUFAST gave the same results as in run 90.
  - **GPUCYCLE: `result=0`, phase done, not quarantined, 870 ms** (the power-off 613 ms with the hang's detection 508 ms; the power-on 21.8 ms; the final run 233 ms).
    - The power-off was run 89's and 90's: GX_GDSCR 0xf8222800 written 0xf8222801, "power-down complete" in 31 us, the clamp set.
    - **The RSC's sleep:** `RSC_STATUS0` 0x1000000, then 0x1010006 at the second poll (128 us), `RSCC_ACK` 0x1; REQ 0 read back 0; the status stayed 0x1010006.
    - The TCMs: 8,192 words written and read back, no mismatch, 8.5 ms. The interrupt owner re-armed it.
    - **The RSC's wake:** `RSCC_ACK` 0x3 at the second poll, `SEQ_BUSY` 0, REQ 0; `RSC_STATUS0` back to 0x1000000.
    - The CM3 released: `CM3_FW_INIT_RESULT` 0x100 after 16 polls (1.9 ms); `HFI_CTRL_STATUS` 1.
    - The five HFI messages (sequence 6..10) each answered for its own header with no error, 140–147 us each; the version 0x20010008.
    - OOB GPU_SET acknowledged at the second poll. GX up: GX_GDSCR 0xf8222800 (**the GMU cleared SW_COLLAPSE**), CFG 0x70400 ("power-up complete"), SPTPRAC 0. **The GMU had already removed the clamp** (`GX_DOMAIN_MISC` 0x3c0000) once the HFI messages were answered, before OOB GPU_SET.
    - The CP state as at stage 1's GPUCP (RBBM idle, SQE stopped, ring pointers 0, no fault, GBIF not halted); the SQE image unchanged. GPUCP's 143 stores; `RBBM_CLOCK_CNTL` 0x8aa8aa82; the SQE started.
    - `CP_ME_INIT`'s fence 20,022 at the first check; `CP_SET_SECURE_MODE` 0's fence in its slot at the first check.
    - The final run: 10,000 fences (20,023..30,022) all retired, 2,215 deliveries, no stray, the thread stopped cleanly. Latency 58.5 us per fence (GPUFAST's: 53); throughput about 70,000 fences/s.
    - The hang round's abandoned wait stayed dead once its word was written (110 polls).
  - The phone kept running, with no panic. The GPU is left running, not quarantined. Since then the console has sent only the capture.
- **Facts learned:**
  - With CX kept on, the GPU RSC must be put to sleep (Linux's `a6xx_rpmh_stop()`) before it can be woken again. Asleep, `RSC_STATUS0` reads 0x1010006; awake, 0x1000000. `RSCC_ACK` reads 0x1 while the sleep is requested and 0x3 once the wake is.
  - The GMU firmware, booted again from the CPU, removes the GX clamp and clears GX_GDSCR's SW_COLLAPSE itself: the CPU never has to undo its power-off on the way up.
  - A hung A650 can be brought back without a reboot: 0062's power-off, then the cold boot of the GMU and CP, in about 22 ms after the 613 ms power-off.
- **Still open:**
  - GPUCYCLE is a console proof. The driver does not yet run it by itself on a watchdog verdict, and a lost GPU's client objects are not freed (step 5's note).
  - RBBM's error interrupts are still masked.
  - The cycle runs once per boot; a second cycle in the same boot is untested.
- **Next:** stage 2's steps are all done. Asked for separately: recovery wired into the driver (a watchdog verdict runs the cycle, clients are told and freed), or stage 3's first piece.

**Step 8, design (2026-12-10; owner: "Wire recovery in"): 0064, recovery in the driver, and console GPURESET.**
- **Where it runs:** in the user client's core (`KebabNativeA650Client.h`), with the recovery itself in a new `KebabNativeA650Reset.h` after `KebabNativeA650Cycle.h`. It is switched on only by GPURESET; GPUCLIENT keeps step 5's behaviour (any verdict ends the GPU).
- **When:** the engine's thread stops at a verdict as before (the watchdog's hang, bank 1's fault, or any failed check) and wakes every waiter. The next core call that takes the verdict in (submit, wait, status, open, close, free, map) recovers under the core's lock, then carries on:
  1. the engine's thread joined and the SPI off;
  2. bank 1: GFSR must be 0. A fault in CB1's FSR is acknowledged by writing its own bits back (Linux's `arm_smmu_context_fault()`, 0061's rule: before anything else touches the GPU, since the gate refuses while a fault is pending), then FSR must read without fault bits. **A new SMMU store** (CB1 FSR, 0x9058), allow-listed for exactly that;
  3. the RBBM mask 0, the latch cleared, the GIC polled until nothing is pending or active; bank 1's TTBR0 read;
  4. 0062's power-off from where the CP stopped (no hang round), the CX side recorded and settled as GPUCYCLE does;
  5. the fence page read with the SQE halted and GX off: every fence up to it completed and stands; it must lie between the engine's retired and submitted fences, and lost work must belong to an installed client;
  6. 0063b's power-on, steps 1–13 (to the secure exit; no final run), with the installed client's table left in bank 1: its root entry 2 maps the ring, the SQE and the fence page as the kernel's table does, so the CP's own fetches and writes are the same;
  7. `CP_APRIV_CNTL` must read 0x6e again and bank 1's TTBR0 must be unchanged; `CP_ME_INIT`'s fence must be the core's next one, so fences stay monotonic; then the engine restarts from the ring word the power-on left and sleeping waiters are woken.
- **Who is blamed:** the core drains the CP before every table switch, so all work in flight belongs to the client whose table is installed.
  - Its fences after the one the fence page shows are lost. Its GetStatus `faults` goes up by one (the ABI: "a change means this client's context was lost").
  - Its context is lost: submissions and maps return `kIOReturnIOError`, and so do waits on its lost fences. Waits on fences that completed still succeed. It can still free its objects and close, and they are freed (they were kept for the boot after a loss in step 5).
  - Other clients lose nothing: a submission blocked behind the hung work (its table switch drains the CP) waits through the recovery and then runs.
- **Limits:** at most 4 recoveries per GPURESET run; each costs about 1.1 s (the 500 ms watchdog, 0.6 s off, 22 ms on). A recovery that fails ends the GPU for the boot as before (quarantined).
- **Console GPURESET (123):** once per boot, after GPUFAST; it excludes GPUGXOFF, GPURECOVER, GPUSPACE, GPUFAULT, GPUHANG, GPUCLIENT and GPUCYCLE. Loopback clients on the console thread, as GPUCLIENT:
  - B writes a word and waits (the baseline).
  - A writes a word (A1, waited), then one batch: `CP_WAIT_REG_MEM` on its own word that never matches (A2) and a write behind it (A3).
  - B submits B2, which needs a table switch, so it waits behind A2. The watchdog's verdict comes; **recovery 1**; B2 runs and B's wait succeeds.
  - A: A1's wait succeeds, A2's and A3's fail; A's faults 1, B's 0; A's next submission is refused; A3's word was never written. A frees its objects and closes: its table and objects are freed.
  - C (opened afterwards) copies from an address it has not mapped: bank 1's fault stops the CP. **Recovery 2**, with the FSR cleared. C's faults 1, B's 0.
  - B then runs 1,000 submissions, each writing its own word, all waited and checked. B and C close; everything is freed and the kernel's table is back.
  - At the end the engine stops and the interrupt closes; the GPU is left running, not quarantined.
- **Record:** capture source 58: the engine and client records (KGF1, KGC1) as GPUCLIENT's, then KGZ1 (each recovery's verdict, bank 1's fault registers, the guilty client, the fences lost, the times) and the last recovery's power-off and power-on details (KGX1, KGY1).
- **Host model:** GPUCLIENT's (a CP behind bank 1 with an ASID-tagged TLB) joined with GPUCYCLE's (the GMU, the RSC, GX power, HFI), so the real core, engine, power-off and power-on run together on real threads. Result: the script passes (recovery 1 lost A's 2 fences, recovery 2 acknowledged FSR TF and lost C's 1, B's 1,000 submissions all right, everything freed); a power-off that never collapses, a power-on whose OOB is never acknowledged, and an FSR that will not clear each end the GPU quarantined; a waiter asleep on a lost fence gets IOError and one on B's fence succeeds. Clean under ASan and UBSan and in 8 parallel runs; GPUCLIENT's own model still passes on the changed core.

**Step 8 done (2026-12-10, run 92; owner: "Yes, run it"): 0064, GPURESET. A hung or faulting GPU is recovered inside the driver: the guilty client is told, the others carry on.**
- **Build:** kernel 92 (no new warnings; 0059's `KUCZalloc` allocator-wrapper warning as before), `out/kebab-p92reset.img`, the payload's arguments, device tree and trust cache as run 91's (`build-records/payload-p92reset.json`). The boot's GPU chain passed its 21 steps; GPUMAP, GPUFENCE, GPUFAST as before; then GPURESET.
- **Result: `result=0`, phase done, two recoveries, nothing refused, not quarantined; 1.28 s in all.** Capture source 58 (6,904 B), the console's lines and the record agree.
  - **Recovery 1 (A's hang):** the watchdog's ETIMEDOUT at 508 ms; A's table installed (ASID 16). Fences submitted 20,013, retired 20,011; the fence page with GX off read 20,011, so A2 and A3 (20,012..20,013) were lost. FSR 0x400 (no fault), nothing written. Mask 0, `RBBM_INT_0_STATUS` 0. Stop 0.4 ms, power-off 101.7 ms (the 100 ms settle), power-on 18.0 ms, 120 ms in all. `CP_ME_INIT`'s fence 20,014, the secure exit's ring end 25, `CP_APRIV_CNTL` 0x6e, TTBR0 unchanged.
  - **B through it:** B2 (fence 20,015), submitted behind A's hang, waited 626 ms (the watchdog and the recovery) and then ran: its word written, its wait Success, B's faults 0.
  - **A told:** A1's wait Success and its word intact; A2's and A3's waits IOError; A's faults 1; a new submission and a new object IOError; A3's word never written, even after the CPU released A2's wait word. A freed its two objects and closed.
  - **Recovery 2 (C's fault):** C opened in A's old slot and copied from 0x20000000, which it has not mapped. The watchdog's check found bank 1's fault (EFAULT, 627 ms after the submission, as in step 4). **The first FSR store:** FSR 0x402 (TF), written 0x2, read back 0x400 (the format bits only); GFSR 0; FAR 0x20000000. Fence 20,017 lost (C2), nothing landed. Stop 0.4 ms, power-off 101.7 ms, power-on 19.4 ms, 122 ms in all; the RSC's sleep and wake, the TCMs (no mismatch), the CM3 (14 polls), the five HFI messages, OOB GPU_SET and the secure exit as in run 91. C's faults 1, B's 0.
  - **After:** B's 1,000 submissions in 22.5 ms, every word right, last fence 21,018; B and C closed. Spaces 3 opened and freed, objects 8 allocated and freed, none kept; the kernel's table back in bank 1. 1,046 calls, 52 logged, all as expected; 5 refused (A's and C's after their loss). The engine: 21,018 of 21,018 retired, no stray, 326 deliveries; the interrupt closed cleanly.
  - The phone kept running, with no panic. The GPU is left running, not quarantined. Since then the console has sent only the capture.
- **Facts learned:**
  - CB1's FSR is cleared by writing its fault bits back (the first FSR store on this phone); bit 10 (0x400) is the register's format field and stays set.
  - The power cycle repeats: two in one boot behave as run 91's single one. Without the hang round, the cycle takes about 120 ms, 100 of them the power-off's settle.
  - The secure exit (`CP_SET_SECURE_MODE` 0) and `CP_ME_INIT` work with a client's table in bank 1.
- **Still open:**
  - Recovery is switched on only for GPURESET's run. GPUCLIENT and anything else keep step 5's behaviour (a verdict ends the GPU for the boot); stage 3's client would switch it on.
  - A fault is found only by the watchdog's check (500 ms), not by an interrupt. RBBM's error interrupts are still masked.
  - At most 4 recoveries per run; nothing limits a client that keeps hanging the GPU across runs.
  - GPUCLIENT's host model has a timing check (`ring_waits` with a slow CP) that failed once under load, with and without 0064's core change; it passes on its own.
- **Next:** stage 2's steps are all done. Asked for separately: stage 3's first piece.

**Stage 3 plan (2026-12-10; owner: "Yes, plan stage 3"). Research only, no hardware, nothing downloaded.**

The goal: backboardd draws the interface with the GPU through Apple's own plug-in mechanism, with AMFI enforcing, Apple's trust caches unchanged and the sealed System volume untouched. Apps using Metal themselves come in stage 4.

Sources:
- **On the Mac, read only:**
  - the 20H392 root and OS cryptex images, and the dylibs already extracted from its shared cache (`work/dsc-20H392`);
  - the IPSW's kernelcache (the Sandbox kext's built-in profiles);
  - `UniXNU-fw` (fc0eb17, the tree our DarwinBoot comes from) and upstream `UniXNU` (f383c9f);
  - `UniXNU-kebab-4k` (4e939b8), which holds a copy of the AdrenoMetal source;
  - our kernel tree.
- **On the web** (pages read, nothing cloned): `lonzzi/UniXNU-houji` (99beb10).

**How 20H392 finds and uses a GPU driver (verified in Apple's binaries):**
- **Metal's discovery** (`MTLRegisterDevices`, once per process):
  - It matches `IOAcceleratorES` services. It reads only `MetalPluginName` and `MetalPluginClassName`.
  - It loads `/System/Library/Extensions/<name>.bundle` and takes that class (or the bundle's principal class). The class must subclass `_MTLDevice`.
  - There is no vendor, entitlement or signature check. A missing bundle means no device.
  - A loaded class that doesn't conform to `MTLDevice`/`MTLDeviceSPI` hits `MTLReleaseAssertionFailure`, which crashes the process (backboardd included).
- **backboardd's renderer:**
  - It tries `CAMetalContextCreate` first, then GLES, then the CPU renderer.
  - `new_metal_context` has **no vendor or GPU-family gate**. It loads QuartzCore's `default.metallib` (141 AIR functions, no GPU binaries); if that fails, it falls back.
  - Capability queries (`supportsFamily:`, tile shaders, raster order groups, memoryless targets, `supportsExtendedXR10Formats`…) only switch Apple-only paths on. A device that answers no stays off them.
  - QuartzCore also calls private device and queue methods (`commitAndWaitUntilSubmitted`, `newTextureWithDescriptor:iosurface:plane:`, `newLinearTextureWithDescriptor:…` and others), which the plug-in must supply.
  - `default.pipelinelib`'s precompiled pipelines are AGX binaries. With none for our device, Metal compiles at run time.
- **Frames:**
  - CA renders into IOSurfaces it creates and swaps them through IOMobileFramebuffer, as the CPU renderer does now.
  - The framebuffer format is 'BGRA', or 'b3a8' (10-bit) on a wide-colour display. Surface compression is off for chip IDs up to 0x8015 (ours).
  - `flush` waits only until a command buffer is submitted, not finished, so **the swap must wait for the GPU's writes**.
- **backboardd's limits:**
  - It is an ad hoc platform binary. AMFI refuses to map a non-platform file into it, so the plug-in and Turnip must be in a trust cache.
  - Its sandbox profile filters IOKit user clients by class name; `AGXDeviceUserClient` is on the list. **(Corrected 2026-12-10, step 0: it is not. The list has `AGXDevice` and `IOGPUDeviceUserClient`, and admits a client under a service named `IOGPU`; see "Stage 3 step 0".)**
  - Whether its rules also filter method selectors is **not yet decoded**. **(Step 0: they don't.)**
- **Other openers:** QuartzCore (`hint_agx_timing`) and RunningBoard match `AGXAccelerator` and open it with type 1, Apple's IOGPU interface. Both cope with a refusal.

**What the community ports do, and what we take:**
- **The userland:** AdrenoMetal (the Metal plug-in) + metal2vulkan (Metal shaders and calls onto Vulkan) + Turnip (Mesa's Adreno Vulkan driver) in one `NativeAdrenoMetal.bundle`.
  - **houji's iOS 16 build is the one that fits us:**
    - metal2vulkan 219f0136 plus a 21-file overlay;
    - Mesa 85fda3b3 with the Darwin KMD;
    - `_MTLDevice` accepted at iOS 16's 528 bytes (upstream insists on 17's 536);
    - its method 17 is the 128-IB SubmitBatch, as in our ABI (upstream's 17 is a priority call);
    - none of upstream's iPadOS 17 QuartzCore offsets.
  - **Its state:** "partly usable": a purple tint, garbled text, tearing (frames copied by the CPU without vblank) and heat (CPU 98 °C).
  - The diagnostic daemon `adrenoprobed` is not needed and is left out.
- **Trust:**
  - Upstream adds one unsigned trust module (constraint category 0) with the plug-in's and Turnip's cdhashes, next to Apple's modules byte for byte.
  - Our DarwinBoot already accepts that: its `ValidTrustCaches` checks only the format (version 2, at most 128 modules, sorted hashes).
  - Our kernel loads modules 0 and 1 as static trust caches. Later modules load as "engineering" trust caches, which only a DEVELOPMENT/DEBUG kernel accepts. The App cryptex's module 2 evidently loads (its daemons are refused only by their launch constraints), but this must be checked.
  - houji has no trust caches at all (its AMFI makes everything platform): not for us.
- **Getting the bundle under `/System/Library/Extensions`:**
  - Upstream's kernel writes the files into Data (`/private/var/ngpu`) before launchd, then bind-mounts that directory read-only with `MNT_UNION` over `/System/Library/Extensions`, so both layers show. DarwinBoot hands over the files as `kernel.macho.gpuaddon`.
  - Our kernel has bindfs, nullfs and union mounts configured, and mounts Data itself before launchd (`KEBAB DATA MOUNT`).
  - houji writes into its (unsealed) root: not for us.
- **The text fixups** (upstream's patching of signed QuartzCore and RenderBox pages):
  - Only one GPU case is documented: the same A650 on iPadOS 17 drew stripes with XR10 (10-bit) composition.
  - houji avoids it without patching Apple code: the device withholds `supportsExtendedXR10Formats`, and preferences turn the deep framebuffer and compression off.
  - We take houji's way, plus an sRGB display gamut in our device tree if 'b3a8' stripes. **No Apple code is patched in this plan.**
- **The sandbox:**
  - Upstream patches it (`NativeSandboxGrantProcess`). Without that, its iPadOS 17 profiles admit none of Turnip's selectors.
  - houji has none. So whether iOS 16's stock profile admits our tunnel is the plan's first unknown.

**The steps.** Each is a patch or tool, tested on the host where it can be, then a run; each run is asked for.
0. **Research, no hardware:**
   - decode backboardd's built-in sandbox rules for `AGXDeviceUserClient` (open, method numbers, properties) and for `/System/Library/Extensions`;
   - check our kernel's configuration accepts a fourth trust module and that its entries count as platform code;
   - read what AdrenoMetal does when it declines (no device, no crash), and its "self-test only" mode (upstream's `NativeAdrenoMetal.publish` marker);
   - check our device tree's display gamut and the framebuffer format CA uses now;
   - compare houji's ABI records byte for byte with our `kebab_gpu_abi.h`.

   **Done 2026-12-10: see "Stage 3 step 0" below. Nothing stops the plan; step 4 grows.**

   If the sandbox admits no selector the tunnel can use, the plan stops for the owner's decision (below).
1. **Toolchain and sources (downloads, each asked for with name, source and size):**
   - **Already on the Mac:** Xcode 27.2 (27B52) at `/Applications/Xcode.app` with the iOS 27.2 SDK, the Xcode houji builds with. `xcode-select` points at the Command Line Tools, so builds set `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` rather than changing the system setting. Homebrew's ninja 1.13.2, LLVM 23 (`llvm-as`) and Python 3.15 are there too.
   - **To download:** houji's pinned sources (its repository; metal2vulkan 219f0136; Mesa 85fda3b3); Rust (the version houji pins) with the `aarch64-apple-ios` target; meson; Mako and PyYAML; bison 3.8 (the system's is 2.3); glslang.

   Then build `NativeAdrenoMetal.bundle` for `arm64-apple-ios16.0`, ad hoc signed, with no daemon. The build, its cdhashes and hashes are recorded in `build-records/`; the binaries stay in gitignored `work/`.
2. **The owner trust module** (rule decision 1):
   - `tools/kebab-trust-bundle.py --owner` appends one module after Apple's unchanged three. It holds exactly the bundle's executable and Turnip's cdhashes, category 0.
   - A console command checks, read-only, that the kernel holds them as trusted.
   - No GPU involved.
3. **The overlay** (rule decision 2):
   - A maintenance boot stages the bundle on Data. **(2026-12-11, owner: on Preboot instead; see "Stage 3 step 3" below.)**
   - On each boot, the kernel checks every file (size, SHA-256, owner, mode) and bind-mounts the directory read-only with `MNT_UNION` over `/System/Library/Extensions` before launchd. A file that fails a check means no mount.
   - The same boot writes the CA preferences houji uses (deep framebuffer and compression off) for `mobile` and `root`. **(Dropped in step 3: the plug-in sets them itself in backboardd.)**
   - Test: Apple's bundles and ours both list through the mount. No GPU involved.
4. **The kernel's accelerator** (our own code; host models as for stage 2):
   - 0048's `KebabNoAccelerator` gives way to `AGXAccelerator : IOAcceleratorES`.
     - It publishes `MetalPluginName`/`MetalPluginClassName` only when a device-tree switch is on. Off, it is today's CPU renderer: the kill switch.
     - It answers open type 0x4147 only and refuses type 1 cleanly.
   - The user client's IOKit path, first used from userland here: `externalMethod`, write-combined `clientMemoryForType` maps, `clientClose`/`clientDied`.
   - Recovery switched on for real clients. More than 4 client spaces (backboardd plus every Metal process).
   - Imported IOSurfaces carry their last fence. The framebuffer's swap waits for it and makes the CPU's view of the surface coherent before its copy: the "swap before the GPU finished" problem, handled in our kernel.

   **Started 2026-12-11 (owner: "Yes, use IOGPU"): see "Stage 3 step 4" below. Split into 4a (the service), 4b (the core serving user clients) and 4c (the swap's wait).**
5. **First light in backboardd** (asked for):
   - First the plug-in's self-test mode: it loads, opens our client, Turnip initialises and submits, but no device is published, so CA stays on the CPU.
   - Then published: backboardd renders with Metal.
   - Watched: the console's client, submission, fault and recovery counts; the screen on the camera.
   - Expect houji's state at first. A crash loop is ended by the switch.
6. **Toward usable:**
   - the tint, garbled text and tearing (formats, the swap's wait, vblank);
   - shader priming (houji primes 138 metallibs) and its time;
   - MPS blurs on a non-Apple device;
   - heat and the GPU's clock (stage 4's DCVS);
   - which processes open the GPU and whether their profiles let them.

**Decisions for the owner:**
1. **The owner trust module:** only our own builds of the plug-in executable and Turnip, constraint category 0, after Apple's unchanged modules. This is option B's "narrow owner trust module".
2. **The overlay:** our kernel bind-mounts a checked, read-only directory from Data over `/System/Library/Extensions`. The sealed volume stays unchanged. **(2026-12-11, owner: from Preboot, not Data.)**
   - The alternative, a `MetalPluginName` with `../` in it (Metal doesn't sanitise it), needs no mount. But it depends on every client's sandbox reading a Data path, and on an Apple quirk. Not recommended.
3. **Our code inside Apple's processes:** any Metal plug-in, by design, runs in backboardd and in every process that uses Metal. That is Apple's own loading mechanism, not injection, but it is owner-built code in Apple processes.
4. **The downloads** in step 1, each asked for with its size. Xcode and the iOS SDK are already installed.
   **Decided 2026-12-11 (owner: "go for it", after run 102, in answer to these four):** 1, 2 and 3 as written above. 4 as written: each download is still asked for with its name, source and size before it is fetched. Item 5 is not part of the decision and stays over the line.
5. **Not in this plan; only if research forces it:**
   - a sandbox exception for backboardd's GPU calls (if its stock profile admits no usable selector);
   - QuartzCore text fixups (if the formats can't be avoided).

   Both are over the line by default.

**Size:** our part is roughly 2,000–3,000 lines (kernel accelerator and IOKit path, overlay, trust tooling, host models) plus build scripts. The userland itself is the community's.
- The feasibility study's 1–2 months to a GPU-drawn interface still stands.
- The unknowns that could stop it are the sandbox's method rules (step 0) and image faults that houji hasn't fixed without patching.

**Licences:** Mesa is MIT. metal2vulkan is GPL-2.0-or-later or LGPL-3.0-or-later; AdrenoMetal keeps its upstream terms. These are built for this phone only and not distributed. The repo keeps our scripts and patches, not their binaries.

**Code review of the driver (2026-12-10; owner: "Let's take a break and do a full code review", then "Yes, fix them"): 0065, kernel 93 built, not yet run on the phone.**

The review covered 0049–0064 (the kernel's GPU driver as it stands after stage 2). It found 5 bugs to fix before stage 3 lets real clients in, and 3 smaller points.
- **Fixed in 0065** (`tools/patch-kebab-gpu-review.py`, `local-changes/0065-kebab-gpu-review.patch`):
  1. **Imports had no CPU cache maintenance.** The caller maps an import (an IOSurface, any caller memory) cacheable; the GPU's map is not. The core now cleans and invalidates an import's pages before every submission of its space, and those mapped writable again when a wait of the space returns and when the import is freed.
  2. **The watchdog called any long job a hang.** It now reads the CP's position as Linux's `a6xx_progress()` does (CP_IB1/IB2 base and remaining size, the ROQ's counts, CP_RB_RPTR) at half the time and at the end. A move stretches the window by half the time, at most three times per retirement (Linux's `DRM_MSM_HANGCHECK_PROGRESS_RETRIES`). A job that stands still is still a hang at 500 ms. These are register reads only.
  3. **A missed interrupt was a verdict** (and, with recovery on, a power cycle that blamed the installed client). Where the core asks for it (GPURESET, and stage 3's client later), a fence found on the fence page at two idle ticks running is served as a delivery and counted. GPUFENCE, GPUFAST and GPUCLIENT keep the strict rule.
  4. **With recovery on, a failure that was not an engine verdict still lost the GPU.** A drain now waits as long as fences keep retiring and gives up only after 2 s without one. Any GPU error of a core step (the drain, the CP not idle for a switch, TTBR0, a TLB sync, a gate) becomes the verdict (`by` CORE, 3) and is recovered from. A switch that failed part-way leaves `kvg_space_ttbr0` and the installed space as bank 1 reads them, and the next submission switches again (this also settles the review's point about `kvg_space_ttbr0` being set before the switch was checked).
  5. **A client could pin all memory.** A space may now pin a quarter of `max_mem`, all spaces together half; past that, kIOReturnNoMemory.
- **Not changed (the smaller points):** at most 4 recoveries per run and nothing across runs (stage 3's client policy decides that); fences compared as 32-bit values (wraps after 4 billion submissions).
- **GPURESET grows (KGZ1 schema 2, 6,968 B; `tools/kebab-gpureset-read.py` reads schemas 1 and 2):** after B's 1,000 rounds, B's pin limit is lowered and a 32 KiB allocation must be refused; then B3, a job longer than the watchdog's time that keeps moving: four `CP_WAIT_REG_MEM`s, each behind 2,046 words of `CP_NOP`, that the CPU releases 200 ms apart. B3 first copies a word the CPU wrote into an import without cleaning it, and last writes a word into the import that the CPU had read into its cache while B3 ran. It must retire with no recovery, the CP's moves counted and both words right. The console adds a `long` line with B3 and the run's counts. The new GPU accesses beyond 0064's are the CP register reads above.
- **Host models:**
  - GPURESET's model, with a CPU cache model for imports and the CP's position registers: as on the phone; the ROQ's count jittering while A2 stands (the verdict comes later, still by the watchdog); B1's interrupt dropped (one late delivery, the run passes); the core never flushing (B3's words wrong, step 11 fails); a TLB sync stuck near the end (the core's own verdict, recovery 3, everything freed); the pin limits; the drain's 2 s rule. All pass on their own; 9 of 10 runs in parallel under load passed (the one failure is under "Still open").
  - GPUCLIENT's model against the fixed headers: all passed, 4 times in parallel.
- **Build:** kernel 93 (no errors; no new warnings in the changed code), `out/kebab-p93review.img`; the payload's arguments, device tree and trust cache as run 92's (`build-records/payload-p93review.json`).
- **Still open:**
  - GPURESET's "waiter" check (a helper thread racing the run) failed once in 10 parallel runs under load; it passed in the other 9 and on its own. It waits on a model counter, not on the driver.
  - Both models' sanitizer builds report leaks, the same before and after 0065: objects the core keeps on purpose once the GPU is lost.
- **Next:** run 93, below.

**Runs 93–98 (2026-12-10; owner: "Yes, run 93" to "Kernel 94 again"): GPURESET with 0065 passes. The "hangs" of runs 93 and 94 were most likely lost console output, not a GPU hang (run 98).**
- **Correction (run 98):** the console drops kernel output when its 16 KiB ring is full or another CPU is writing, and only the console thread empties the ring regularly. On kernels 93 and 94 that thread runs GPURESET itself, for 2.1 s, while iOS's start-up prints heavily; the ring fills and GPURESET's later lines, its end lines included, are lost. In runs 93 and 94 no command was sent after GPURESET (no FASTBOOT, no capture), so whether the console thread was stuck was never checked; the "hang" was read from missing lines. Run 98 (kernel 94, the same start-up timing) showed the same missing lines, and a capture then returned GPURESET's full record: passed. The owner's button restarts after runs 93 and 94 were most likely not needed. The run 93 and 94 entries below are kept as written at the time; their "hang" readings are wrong.
- **Rule from this:** when a command's end line doesn't come, check the console (a capture, or a harmless command) before calling it a hang.
- **Run 93** (kernel 93, `out/kebab-p93review.img`): the boot's GPU chain passed its 21 steps; GPUMAP, GPUFENCE and GPUFAST as before. GPURESET, sent at once (iOS was still starting), printed nothing for 3.5 hours. GPURESET prints only at its end, and the console's one thread both reads commands and runs them, so FASTBOOT was not read either. The owner reached fastboot with the buttons; run 92's kernel went back on boot_b.
- **0065b** (`tools/patch-kebab-gpu-trace.py`, `local-changes/0065b-kebab-gpu-trace.patch`): GPURESET prints `KEBAB GPURESET: trace; ...` lines as it goes (each logged core call, each part, each recovery's phases, the watchdog's looks at the CP and its verdicts, a core error, B3's submission and releases). Only during GPURESET; no other change.
- **Run 94** (kernel 94 = 0065 + 0065b, `out/kebab-p94trace.img`, `build-records/payload-p94trace.json`), GPURESET again right after the boot:
  - Recovery 1 (A's hang: the watchdog's two looks at the CP read the same, verdict at 500 ms), recovery 2 (C's fault), B's 1,000 rounds and the refused allocation past the lowered pin limit all as designed. B3 was submitted (8,230 dwords) and moving: IB1's remaining count 4,114, then 2,059, one move counted.
  - At 756 ms into B3, the watchdog's third look printed "cp read" but never "cp read done". Between the two lines the driver thread takes `kgf_lock` (a sleeping lock), runs the cheap gate (the GPU clock controller, the GMU, the SMMU) and reads the CP's registers; one of these never ended, and the trace can't tell which (corrected after run 95: at first read as a register read). The console thread never printed B3's last release either. A partial line "KEBAB GPU" was printed at the same moment, and the Wi-Fi interface (en0) attached. (After run 97: the console drops text when its 16 KiB ring is full or another CPU is writing (`kebab_usb_log()`, counted in `log_dropped`), and only the console thread's poll drains the ring regularly; while it ran GPURESET, text could be lost. The partial line is dropped text, not a CPU stopped mid-print, and lines after "cp read" may have been lost too.)
  - The rest of iOS kept starting. The owner's buttons again; run 92's kernel back on boot_b, its boot chain passed.
- **Facts learned:**
  - A GPU access (a register read, or the wait for `kgf_lock` behind one) can stop a thread for good, with no bus error and no panic.
  - The same reads, in the same CP state (waiting in `CP_WAIT_REG_MEM`), worked at 254 and 500 ms of the same job; something made the GPU's registers unreachable between 500 and 756 ms.
  - `GMU_PWR_COL_KEEPALIVE` was already 0 before run 92's recoveries, so it is not what changed.
  - A console command that never returns leaves the phone unreachable until the buttons.
- **Run 95** (owner: "Yes, run 95"; kernel 94 again): the boot's chain passed; GPURESET was sent only once iOS had settled (SpringBoard up, then two 30 s windows with the CPUs at their lowest clocks, 245 s after the chain). GPUMAP, GPUFENCE, GPUFAST as before.
  - **Result: `result=0`, phase done, two recoveries, nothing refused, not quarantined; 2.10 s in all.** Capture source 58 (6,968 B, KGZ1 schema 2) and the console agree; 61 calls logged, all as expected; no panic.
  - Recoveries 1 and 2 as in run 92 (127 and 124 ms; A's hang by the watchdog at 512 ms with the CP's two looks equal; C's fault, the FSR store cleared it). B2 through recovery 1 in 637 ms; the rounds in 23.1 ms, every word right.
  - **0065 on the phone:** the allocation past B's lowered pin limit refused (NoMemory, 1 refusal). B3 retired with no recovery after 803 ms, longer than the watchdog's 500 ms: its three looks at the CP saw IB1's remaining count 4,114, 2,059, then 5, two moves counted. The import's word the CPU wrote without cleaning reached the GPU (0xa65c0306), and the GPU's word reached the CPU after the wait (0xa65c0307), though the CPU had read the line into its cache while B3 ran (0 then). 3 import flushes, no late deliveries, no core verdicts. Spaces 3/3, objects 10 freed, none kept; the GPU left running.
  - The look at 756 ms that never returned in run 94 returned here.
- **Conclusion after run 95:** 0065's fixes work on the phone. The hang came only while iOS was starting.
- **0066** (`tools/patch-kebab-gpu-where.py`, `local-changes/0066-kebab-gpu-where.patch`, new `iokit/Kernel/arm/KebabNativeA650Where.h`):
  - The native driver's console commands (GPUIRQ to GPURESET) run on a thread of their own. The console thread goes on reading commands; while a GPU command runs, other commands that take the GPU's owners or send an RPMh vote are refused and a capture waits. FASTBOOT and REBOOT run as before, so a hung GPU command no longer needs the buttons (not yet tried with a hung command).
  - Each read of the GPU's registers (the GPU, its SMMU, the GMU and CX block, the GPU clock controller, the RSCC), each GCC read by the driver, each wait for `kgf_lock`, each cache flush and barrier records its site, offset, CPU and start in memory (three slots: the driver thread, other threads, interrupt context), and `kgf_lock`'s holder. The console thread checks every millisecond; an access not ended after 400 ms (and again at 5 s and 60 s) prints `KEBAB GPUSTALL: ...` lines with every slot, the lock's holder and four GCC registers the driver already reads (through a read-only map of GCC's page 0x171000; no GPU register is read for the report).
  - No change to what the driver does with the GPU. The host models pass (GPURESET's model, the client's); the Mac build adds no warnings.
- **Run 96** (owner: "Yes, run 96"; kernel 96 = 0065 + 0065b + 0066, `out/kebab-p96where.img`, `build-records/payload-p96where.json`): the boot's chain passed its 21 steps; GPUMAP, GPUFENCE, GPUFAST as before (now on the GPU command thread); GPURESET right after them, at the same point of iOS's start as runs 93 and 94 (before backboardd).
  - **Result: `result=0`, two recoveries, nothing refused; 2.12 s.** Capture source 58 agrees; 61 calls logged, all as expected; B3 retired after 805 ms with two CP moves and no recovery; 3 import flushes. No `KEBAB GPUSTALL` line, no `KEBAB CONSOLE` refusal, no panic.
  - Timing: GPURESET ended just before en0 attached (Wi-Fi). In run 94 the attach came during B3, at the stall. The kernel lines in both windows are otherwise the same kinds (AKS, process starts).
- **Run 97** (owner: "Yes, run 97"; kernel 96 again, fresh boot): GPURESET sent 1.2 s after configd opened the network stack (`MiniIONetworkStack: opened by configd`), by a host script that notes when each mark reaches the log, to the millisecond. configd's HKWLAN open and en0's attach came 1,897 ms into GPURESET, 395 ms into B3, between the watchdog's first and second looks; the looks at about 500 and 754 ms into B3 returned as usual.
  - **Result: `result=0`, two recoveries, nothing refused; 2.11 s.** B3 retired after 804 ms, two CP moves, no recovery; no `KEBAB GPUSTALL` line, no panic.
  - So en0's attach during B3 does not by itself stop a GPU access.
- **Run 98** (owner: "Kernel 94 again"; kernel 94, `out/kebab-p94trace.img`): the boot's chain passed; GPUMAP, GPUFENCE, GPUFAST as before; GPURESET at once after them, as in run 94.
  - The console showed what runs 93 and 94 showed: GPURESET's trace lines came in one burst 2.1 s after it was sent and stopped in part C (the watchdog's looks at C's fault, gate 5 as expected, up to 456 ms; runs 95 and 97 go on to 508 ms, the fault verdict and recovery 2). No end line within 150 s.
  - A capture of source 58 then worked, so the console thread was free: **`result=0`, two recoveries (515 and 1,150 ms into the run), the 1,000 rounds right, B3 retired after 803 ms with two CP moves, 61 calls logged, all as expected; 2.11 s.** The console had dropped 6,524 bytes of output by then (`log_drop` in the capture's summary).
  - FASTBOOT then went through at once; kernel 96 is back on boot_b and its boot chain passed.
- **Conclusion:** 0065 passes on the phone in every run checked (95, 96, 97, 98), right after the boot and once iOS has settled. No GPU hang has been seen. 0066 stays: with GPU commands off the console thread the ring keeps draining during them (runs 96 and 97 lost no GPURESET line), FASTBOOT stays reachable, and the stall report is a safety net if a real hang ever comes.
- **0067** (`local-changes/0067-kebab-console-lost.patch`, `tools/patch-kebab-console-lost.py`; kernel 97, `out/kebab-p97lost.img`, `build-records/payload-p97lost.json`): lost console output is marked where it was lost, and less is lost. Owner: "Yes, fix it".
  - The console's ring is 256 KiB (was 16 KiB), about 20 s of iOS's start-up output while the console thread is busy. The kernel's data grows by 240 KiB.
  - Output that is dropped is counted, and the next write with room first puts `KEBAB CONSOLE: N bytes of output lost here` into the ring, where the gap is. The notice is formatted without printf (the console's own output path).
  - A write that finds another CPU copying into the ring waits for it, at most 50 µs, instead of dropping at once; never for its own CPU. A write goes in whole or not at all.
  - Host test (the patched code extracted into a test with four writer threads, a reader at USB speed, and another "CPU" holding the ring 5 or 200 µs at a time; also under the thread sanitizer): no line torn, each writer's lines in order, and every byte either received or counted in a notice or still pending; a failed wait always lasted at least 50 µs; no sanitizer warning in the ring code.
- **Run 99** (kernel 97, fresh boot, no GPU command but the boot's own chain): the console was left closed for 4 minutes after the reboot, so the ring overflowed on purpose. When it was opened: the first 256 KiB of the boot, then `KEBAB CONSOLE: 664764 bytes of output lost here`, then live output. A test capture (source 1) read the kernel's drop count: 664,764, the same. The boot chain passed (21 steps), no panic.
  - Much of the boot's output is `ath11k (debug): ext irq 1022`, the Wi-Fi driver's debug lines (147 of the first 3,355 lines after the gap); 664 KB in 4 minutes.
- **Rule:** on kernel 97 and later, a console log with no `bytes of output lost here` line lost nothing after the USB console started (what is printed before it starts goes only to the crash ring, as before). A loss at the very end shows with the next output.

**Stage 3 step 0: the research (2026-12-10; owner: "Yes, start step 0"). Read only: no phone, nothing downloaded, no rule decision used.** Three research agents, each checked afterwards against the sources; their scripts and notes are in the session's scratch space, not the repo.

- **The sandbox: our client as it stands would be refused, but no selector is filtered.** Decoded from the donor kernelcache's Sandbox kext with our own decoder (its tables cross-checked: 192 operation names from the kext's own table, default actions as expected, the variable, state, profile-name and regex tables resolving to valid strings; checked again afterwards by rerunning its what-if script and reading the raw literal).
  - backboardd gets built-in profile "backboardd" (its `seatbelt-profiles` entitlement; entry 76 of 273, default deny) on top of the platform profile (default allow). It has no protobox entry.
  - Its `iokit-open-user-client` rule is an allow list: the client's class, or any class in its metaclass chain, must be one of the listed names (exact match), or the client or a service-plane ancestor must have a class named exactly `IOGPU` or `IOGraphicsAccelerator2` in its chain, or the process holds the `iokit-user-client-class` exception extension.
  - **Correction to the stage 3 plan:** the list has `AGXDevice`, `AGXSharedUserClient`, `AGXCommandQueue` and `IOGPUDeviceUserClient`, not `AGXDeviceUserClient`. Stock backboardd reaches Apple's `AGXDeviceUserClient` through its superclass `IOGPUDeviceUserClient` and its provider's `IOGPU`. Our client's chain (`AGXDeviceUserClient`→`IOUserClient`→…) and our provider match nothing, so the open is **denied** today. The open type (0x4147) is not looked at.
  - **No selector filter:** method filtering exists only as message-filter policies attached to an open rule; backboardd's rules attach none, nor does the platform profile. Only the BlastDoor profiles filter IOKit methods. So once the open is admitted, every selector of ours passes (1–17, the tunnel and the probe).
  - Property reads are allowed; **property sets are denied** for our class (backboardd's set rules name other classes). The userland must not depend on `IOConnectSetCFProperties` on our client.
  - Reading and mapping `/System/Library/Extensions/<bundle>`: allowed by backboardd's profile (`/System/Library/` prefix for read and map-executable); the platform profile's file rules don't deny it (three of its filters not fully labelled; stock `AGXMetalA11.bundle` loads from the same place). Code signing is AMFI's, not the sandbox's.
  - **The fix is ours to make, in step 4:** give our accelerator a class named exactly `IOGPU` in its chain (our prelinked kernel has no Apple IOGPU family, so the name is free), with the user client attached beneath it (the sandbox check runs after `newUserClient()` returns, `IOUserClient.cpp:4631`, so our `newUserClient()` must attach the client, as usual). No Apple code, entitlement or profile changes. Side effect to handle: Apple's code that matches `IOGPU` will find it and may open it with type 1; our client refuses type 1, as planned for `AGXAccelerator`. Alternatives, both worse: a user client superclass named `IOGPUDeviceUserClient` (our registration check requires `IOUserClient` as the direct superclass), or the exception extension (needs backboardd's signature or entitlements changed).
  - It fits Apple's stock policy by class name, the same kind of choice as naming the client `AGXDeviceUserClient` in stage 2; **the owner confirms it before step 4.**
- **A fourth trust module: our kernel accepts it, as an engineering trust cache.** Verified in our tree (`bsd/kern/kern_trustcache.c`):
  - every module after the first two loads as Engineering, accepted because our DEVELOPMENT config sets `TRUST_CACHE_INCLUDE_INTERNAL_CODE`; no count limit and no signature; the donor AMFI's `TrustCache.loadModule` does the load;
  - a module that fails only prints a line (a static one panics), and those early lines never reach the USB console. **Step 2 needs its own check** that the module loaded (e.g. AMFI's trust-cache query from a console command).
  - DarwinBoot checks more than the plan said: version 2, 4-byte aligned, exactly 24 + 24×n bytes, modules back to back, hash type 1–4, strictly ascending hashes, the file at most 16 MiB. The owner module needs its own UUID (a duplicate is refused: `kTCReturnDuplicate`).
  - Platform code: inferred yes. The kernel's lookup includes engineering trust caches (`kTCQueryTypeStatic`), and the platform flag comes from the donor AMFI's hook. Category 0 should impose no constraint (AMFI's tables give rules only to other categories; inferred).
  - Module 2 (the App cryptex's) is loaded today: indirect but strong evidence (its daemons' launch-constraint refusals in run 89 can only come from it).
- **The display: no change needed.** The boot ADT already says `artwork-display-gamut = "sRGB"` (since run 47; run 48 reset MobileGestalt's cache). QuartzCore picks the deep 'b3a8' framebuffer only when MobileGestalt reports P3, which it reads from that property. Every logged swap is 8-bit 'BGRA' at 1125×2436. Our swap path accepts only BGRA or w40a and would refuse a 'b3a8' surface, so a P3 ADT (such as the original `kernel.macho.adt`) must not be booted again. The panel's primaries are P3 and content isn't colour-managed onto it, as now.
- **AdrenoMetal (houji's build, 99beb10, read on GitHub): it declines cleanly, but has no self-test mode.**
  - With no service, a refused open, no admitted selector or a failed query, Turnip returns a Vulkan error, metal2vulkan returns an error (no `unwrap` outside tests; Rust panics caught at the C boundary), and the plug-in returns nil. The places that could abort are reachable only after a successful open, or by allocation failure. Inferred: iOS 16's Metal discovery accepts the nil (upstream relies on it too).
  - **A crash-loop risk after publishing:** the Metal frontend raises `doesNotRecognizeSelector:` for any `MTLDevice` method it lacks. If 20H392's QuartzCore calls one, backboardd crashes until the kill switch (step 4's device-tree switch) is turned off. Checking QuartzCore's calls against the frontend's methods is still to do (step 1, with the sources).
  - **Self-test mode:** upstream's, switched by a file `NativeAdrenoMetal.publish` beside the bundle (absent: test only, no device), opens type 0x4147, probes the selectors, runs Query, DeviceInfo, two allocations and maps, three `CP_MEM_WRITE` packets, a submit and a fence wait, checks the result, then a Turnip phase. **houji's build has dropped it** (it publishes at once). The smallest equivalent is upstream's ~30 lines put back in front of houji's start, in our build of the plug-in. Its report goes out as `IOServiceOpen` calls with types `0x4147xxxx` and a `SetMetadata` text on handle 1; our accelerator would have to count those opens, and our decoder records nothing it refuses, so step 4 decides how we see it.
  - houji also limits the plug-in to 13 named processes (a `NativeAdrenoMetal.clients` file), sets backboardd's `CAEnableDeepFramebuffer` and `CAEnableFramebufferCompression` off in-process, and after publishing sends about 2,200 marker opens every ~6 s: our accelerator must refuse those cheaply (today's stub logs only the first 16).
- **The ABI: identical.** All 21 records (every field's offset and size), the 17 method numbers, each method's input and output sizes, the tunnel magic, the probe and open type 0x4147, the flags and the limits match our `kebab_gpu_abi.h` exactly: a compiled check, 0 differences (houji's side transcribed from its `NativeAdrenoABI.h`, the same file in its userland and its kernel overlay). Compatible but different, inferred harmless: our map tokens (0x1000 + slot, opaque to the client), 16 KiB map rounding, 64-bit fences (the userland keeps 32 bits; fine below 2^32 submissions), and a full ring that blocks instead of returning busy (the userland retries on busy).
  - What houji's Turnip reads from us: `chip_id` (it becomes 650), the GMEM, VA and UBWC fields and `flags`. **To check in step 4:** our `gmem_base` of 0 against the GMEM range our kernel programs, since Turnip re-emits it.
- **What this changes in the plan:**
  - **Nothing stops it.** The open the sandbox refuses today is fixed in our own kernel (step 4), and no selector is filtered. No Apple code, profile or entitlement changes.
  - **Step 4 grows:** the accelerator becomes the only `IOAcceleratorES`, with a class named `IOGPU` in its chain and the user client attached beneath it; it creates `AGXDeviceUserClient` for type 0x4147 only; refuses and counts other types, including the `0x4147xxxx` markers, without flooding the log; publishes `MetalPluginName` = `NativeAdrenoMetal` and `MetalPluginClassName` = `NativeAdrenoMetalDevice` only when the device-tree switch is on; and leaves property sets unused.
  - **Step 1** (our build of houji's userland) adds upstream's self-test mode back, and the plug-in's process list is cut to backboardd (we have 4 client spaces; a fifth process gets a clean refusal anyway).
  - **Step 2** adds a check that the owner module loaded, since its load messages never reach the console.
  - The owner's four decisions are unchanged and still needed before steps 1–3.

**Stage 3 step 4: the kernel's accelerator (2026-12-11; owner: "Yes, use IOGPU").** Our own kernel code only; nothing downloaded, and no Apple code, profile or entitlement changed. Each part is a patch, tested on the host where it can be, then a run that is asked for.
- **The parts:**
  - **4a (0068): the service.** `AGXAccelerator`, a subclass of a class named `IOGPU`, itself an `IOAcceleratorES`, behind a device-tree switch; the plug-in names; the opens counted.
  - **4b: the core serves user clients.** After the boot chain, the kernel brings the engine and the core up as GPUFAST and GPURESET do, and keeps them running: recovery on, late deliveries served, more than 4 client spaces. `AGXAccelerator` creates `AGXDeviceUserClient` for type 0x4147, attached beneath itself, so the sandbox sees `IOGPU` above it. Tested in the kernel through the real IOKit objects (a console loopback that calls `newUserClient()` and `externalMethod()` as a process would), since no owner-built program can run on the phone yet. The console's GPU commands stay refused while the core serves.
  - **4c: the swap's wait.** An imported IOSurface carries the last fence that used it; the framebuffer's swap waits for it and makes the CPU's view coherent before its copy.
  - Checks carried from step 0: `gmem_base` 0 against the GMEM range our kernel programs (4b). **Checked 2026-12-11:** DeviceInfo reports `gmem_base` 0 and `gmem_bytes` 0x120000 (1.125 MiB), and nothing in our driver writes the UCHE GMEM range registers (0xe0b–0xe0e). Upstream Linux's msm driver also leaves them alone and reports base 0 for the A650 family, as far as I recall; step 1 confirms it against the source before Turnip relies on it.
  - **Found while starting 4b (2026-12-11), not foreseen by the plan: the GPU's access gate needs the RPMh lock held.** Every GPU register access goes through the cheap gate, `kebab_rpmh_gpu_cp_fast_check_locked()`, which refuses unless `kebab_rpmh_global_lock.busy` is set. GPUFENCE, GPUFAST and GPURESET take that flag for their whole run (`kebab_rpmh_gpu_cp_run()`, at most a few seconds), and the engine's thread works only inside it. The flag is not a waiting lock: while it is set, every RPMh vote is refused at once (`KEBAB_RPMH_ERR_TCS_STATE`). Each RPMh vote can also be sent only once per boot (`used_mask`). Today's votes after the boot are Wi-Fi's (sent before the GPU chain ends; the chain waits for them) and console experiments (MC0MAX/MC0BASE, the VRM and Wi-Fi PCIe commands). A core that serves for good therefore needs one of:
    1. **(Recommended) the serving core holds the flag for good**, from the end of the boot chain. The proven owner checks stay as they are; this is what GPURESET does, for longer. Cost: any RPMh vote later in that boot is refused (none is sent automatically today; the console's are already refused while a GPU command runs). A later feature that needs RPMh at run time (stage 4's clock or bandwidth votes) would go through the core, or the lock is reworked then.
    2. The flag taken for each burst of GPU work (a submission, an interrupt, a watchdog look) and released between: other votes are refused at random moments, since they do not wait, and every burst repeats the full owner check (92 µs).
    3. A GPU lock of its own, with RPMh votes made to wait: the largest change, to code proven over runs 75–99.
    **The owner chose 1 (2026-12-11: "Hold it for good").** 0069 does it.
- **0068** (`tools/patch-kebab-gpu-accel.py`, `local-changes/0068-kebab-gpu-accel.patch`; new `iokit/Kernel/arm/KebabGpuAccelOpens.h`): stage 3 step 4a.
  - `/chosen/hios-gpu-metal` (u32) picks the service the platform expert publishes:
    - 0 or absent: 0048's `KebabNoAccelerator`, unchanged. This is the kill switch: today's CPU renderer.
    - 1: `AGXAccelerator` : `IOGPU` : `IOAcceleratorES`, with no plug-in names.
    - 2: the same with `MetalPluginName` = `NativeAdrenoMetal` and `MetalPluginClassName` = `NativeAdrenoMetalDevice`. Metal then looks for `/System/Library/Extensions/NativeAdrenoMetal.bundle`; while it is missing, Metal finds no device, as now.
    - Any other value is taken as 0. If `AGXAccelerator` fails to start, 0048's service is published instead, so CoreAnimation's 30 s wait still ends.
  - No other class named `IOGPU` exists in the kernel, and no prelinked personality matches `IOGPU`, `AGXAccelerator` or `IOAcceleratorES` (checked in run 97's prelink info; the two catch-all `IOService` personalities match by name only).
  - **Opens:** type 0x4147 is refused with `kIOReturnNotReady` until 4b. Every other type is refused with `kIOReturnUnsupported`: Apple's type 1 (QuartzCore's `hint_agx_timing`, RunningBoard) and houji's `0x4147xxxx` markers.
  - **Every open is counted** under a spin lock, without allocating: the client's opens and their results; each other type (16 kept) with its first opener's name and pid; markers per code (64 codes kept), and the first and last 64 markers in order with pid and time. `AGXAccelerator` prints only its first 16 opens and the first open of each other type. Console `ACCEL?` (read-only, no GPU access) prints the record.
  - `AGXAccelerator` refuses `setProperties` (backboardd's profile denies property sets on it anyway).
  - **Host test** (`KebabGpuAccelOpens.h`, under AddressSanitizer and UBSan): the classification at the edges (0x4147, 0x41470000, 0x4147ffff, 0x00014147, 0x41480001), names cut to 16 characters, the type table full, 3,000 markers over 80 codes (the code table full, every marker counted once, the first and last 64 in order). Passes.
  - **Build:** kernel 98 = kernel 97 + 0068 (`kernel_sha256` `98daf8ab…`); no new warnings in the changed code. Images with run 99's arguments and trust caches: `out/kebab-p98accel0.img` (run 99's ADT, switch absent), `out/kebab-p98accel1.img` (switch 1) and `out/kebab-p98accel2.img` (switch 2), built from `kernel.macho-gpu-boot.adt` with `hios-gpu-metal` added by `tools/kebab-adt-chosen.py` (`build-records/payload-p98accel{0,1,2}.json`).
- **Run 100** (owner: "Yes, run 100"; `out/kebab-p98accel2.img`, switch 2, fresh boot; `logs/p100.log`): **passed.**
  - The boot chain passed its 21 steps (726 ms). No panic, no `bytes of output lost` line.
  - `ACCEL?` at 3 and 5.5 minutes: `AGXAccelerator`, names published, 3 opens, all refused: type 1 by backboardd (78.9 s after boot) and runningboardd, type 0x21 by aggregated (130 s). No 0x4147 open and no marker (nothing loads the plug-in yet).
  - backboardd kept its first process (pid 57, started 49.6 s after boot) through 5.5 minutes: no crash loop. The display's power requests (on, off, on, off: the auto-lock) and swaps went as in runs 95–98.
  - Not seen: whether Metal looked for the bundle (that would need the unified log).
  - The camera's host did not answer this time.
- **0069** (`tools/patch-kebab-gpu-serve.py`, `local-changes/0069-kebab-gpu-serve.patch`; new `iokit/Kernel/arm/KebabNativeA650Serve.h`): stage 3 step 4b, the core serves user clients for the rest of the boot.
  - **GPUSERVE** sets the user client's core up exactly as GPURESET does: the same checks of where GPUFAST left the CP, GPUFENCE's engine with the cheap gate, the watchdog at 500 ms, late interrupts served, recovery on (at most 4 per boot; after that the GPU is lost for the boot and every client is told). It runs no script and never stops. It takes the once flags of GPURESET, GPUCLIENT, GPUGXOFF and GPUCYCLE, so those console commands answer "already" afterwards.
  - **The RPMh lock** (option 1): `kebab_rpmh_gpu_cp_serve()` runs the same owner and CP checks as `kebab_rpmh_gpu_cp_run()` and keeps the busy flag when GPUSERVE succeeds. If GPUSERVE fails, it lets the flag go as before, and quarantines only if the GPU was touched.
  - **At boot:** after a chain that passed, when `/chosen/hios-gpu-metal` is 1 or 2 and `AGXAccelerator` was published (if it failed to start, 0068 publishes 0048's service and GPUSERVE is skipped, so the lock is not taken for nothing), the gpu-boot thread runs GPUMAP, GPUFENCE and GPUFAST (the console's wrappers, with their end lines), then GPUSERVE. The console's GPU commands are refused until this ends. New lines: `KEBAB GPUBOOT: serve step N NAME`, `KEBAB GPUSERVE: end`, and `KEBAB GPUSERVE: boot` (also printed by console GPUBOOT). With the switch at 0 or absent, nothing changes.
  - **The user client:** `AGXAccelerator`'s open of type 0x4147 now makes `AGXDeviceUserClient`, attached beneath the service (so the sandbox sees `IOGPU` above it) and started on a space of the core's. Before GPUSERVE the open answers `kIOReturnNotReady`; with no space free it answers `kIOReturnNoResources`. Every open first frees spaces whose last fence has retired, as a submission does. `ACCEL?` adds GPUSERVE's state and each recovery.
  - **WaitFence while serving** ends when its thread is aborted (the process killed), with `kIOReturnAborted`; a signal does not end it (`THREAD_INTERRUPTIBLE`). Everything else waits as before.
  - **Console `GPUUSER`** (125; a GPU command): the user client through its real IOKit objects, with the kernel as the task. It checks the service's class chain; that type 1 and a marker are refused; that type 0x4147 is made beneath the service. Then Query and DeviceInfo; two objects allocated and mapped, their memory through `clientMemoryForType()`; a `CP_MEM_WRITE` of a word from one into the other; Submit, WaitFence, the word, GetStatus (no faults). Then spaces are opened until the core refuses, all are closed (the first through `clientDied()`), and the space count must be back where it was. One line: `KEBAB GPUUSER: end; result=…`. Its opens show in `ACCEL?` as pid 0.
  - **Differs from the plan:** still 4 client spaces (more are deferred until a real process needs them). The 10 ms idle wake of the engine's thread stays while serving.
  - **Host tests:** on t66's GPURESET model, with the gates refusing unless the lock is held. GPUSERVE after GPUFAST; no GPU access in 300 ms idle; a write served; a hang recovered while serving (the waiter told after 688 ms, faults 1); a second process served after that; its waiter aborted (`kIOReturnAborted` within 1 ms of the abort, no recovery yet); its close takes in the next hang's verdict and recovers; the spaces run out at four; everything freed; the lock still held. Three processes open and a fourth killed while its job hangs: after the verdict, the next open gets the killed process's space (the unreviewed patch answered `kIOReturnNoResources` there). Refused cleanly after GPURESET (nothing mapped, lock untouched) and before GPUFAST (untouched, lock let go, maps given back). GPURESET's model and 0059's client stress model pass unchanged.
  - **Review** (an independent read of the patch, 2026-12-11). Fixed:
    - An open did not free spaces whose processes had closed before their last fence retired; only a submission, a release or a close did. The finding's worst case (all four spaces stuck for the boot) cannot happen, because a table switch drains the CP first, so only the installed client can hold unretired work. A narrower case could: three processes open and the fourth killed during its job's hang, then the next open refused until someone else submitted. The open now frees them first, and so does GPUUSER's count.
    - A failed GX map was not given back as GPURESET gives it back.
    - The boot step now checks that `AGXAccelerator` was published.
    - GPUUSER's step comments were one off, and the core's header still said it ran only inside GPUCLIENT.
  - Recorded, not changed: 0066's access recorder keeps one slot for every thread but the engine's. With several processes calling the core at once it keeps only the latest access. Per-thread records come before real clients do.
  - **Build:** kernel 99 = kernel 98 + 0069 (`kernel_sha256` `e51d1425…`). The only warning on a changed line is C89's "mixing declarations and code" in the new RPMh wrapper, which the wrapper it copies already has. Images with run 100's arguments, ADTs and trust caches: `out/kebab-p99serve0.img` (switch absent), `out/kebab-p99serve1.img` (switch 1) and `out/kebab-p99serve2.img` (switch 2) (`build-records/payload-p99serve{0,1,2}.json`).
  - **Still open:** whether Metal looked for the bundle (unified log); the QuartzCore `MTLDevice` selector check (step 1); the owner module's load check (step 2); per-thread access records; more than 4 spaces; 4c.
- **Run 101** (owner: "Yes, run 101"; `out/kebab-p99serve2.img`, switch 2, fresh boot; `logs/p101.log`): **passed.**
  - The flash first waited. With KDE remote desktop in exclusive mode the seat belongs to SDDM, so fastboot had no permission on the phone. The owner added `/etc/udev/rules.d/51-kebab-fastboot.rules` (18d1:d00d, group `uucp`). The console (`/dev/ttyACM*`, group `uucp`) was never affected.
  - **Boot:** the chain passed its 21 steps (280 ms). Then GPUMAP (4 ms), GPUFENCE (1.28 s), GPUFAST (0.43 s) and GPUSERVE (1.2 ms), all result 0: `GPUSERVE: boot; metal=2 agx=1 phase=2 passed=4 ... result=0 wifi=2 ms=1716`. No panic, no `bytes of output lost` line.
  - **`ACCEL?`** after 9.9 minutes of serving: Apple's 3 opens as in run 100 (type 1 twice by backboardd, type 0x21 by aggregated), all refused. The core: serving, no spaces, 20009 of 20009 fences retired, no recoveries, no verdict.
  - **`GPUUSER`: passed** (`result=0 failed_step=0`). The client was made beneath `AGXAccelerator`, and type 1 and the marker were refused. The GPU wrote `0xa69c0069` through the client's own command buffer (fence 20010, faults 0). Four spaces opened and the fifth was refused with `kIOReturnNoResources`. All closed, the first through `clientDied()`, and the spaces came back (0 before, 0 after).
  - **`ACCEL?` again:** 4 clients made, 1 refused, 1 test; no spaces; 20010 of 20010 retired; no recoveries; still serving.
  - backboardd kept its first process (pid 57) through 11 minutes: no crash loop. There were 16 swaps, and the display went on and off (the auto-lock) as in run 100. The camera's host did not answer.
  - This is the first time a user client of ours ran GPU work on the phone, and the GPU core stays up for the whole boot. Still not seen: an Apple process opening 0x4147 (nothing loads the plug-in yet).
- **0070** (`tools/patch-kebab-gpu-surface.py`, `local-changes/0070-kebab-gpu-surface.patch`; new `iokit/Kernel/arm/KebabNativeA650Surface.h`): stage 3 step 4c, the swap's wait. Owner: "Start 4c".
  - **The problem:** a process draws into an IOSurface by importing its pages into its GPU space and submitting work that writes them, and CoreAnimation swaps the surface without waiting for that work. Our swap is a CPU copy through the kernel's cacheable mapping, and the GPU writes memory past the CPU's caches. So a swap could copy a frame the GPU has not finished, or lines the CPU still caches from before.
  - **The core:** each import mapped writable carries `written` (its space's last submission, including one still to run when the import is mapped) and `seen` (the fence up to which the CPU's view is known to show what the GPU wrote). A client's own wait sets `seen`, since its flush already makes the view coherent. `kuc_dirty` counts the imports with written ≠ seen.
  - **The swap:** `present()` calls `kebab_gpu_surface_ready()` before it copies a buffer surface region that is not empty.
    - It returns at once while the core is not serving or nothing is dirty, without taking a lock, so today's swaps cost nothing.
    - The budget is 100 ms for the whole vsync tick (or the power-off drain), not per surface: each call gets what is left (`fGpuDeadline`).
    - Within it: it hashes the surface's 16 KiB pages and finds the latest `written` among the dirty imports with a page in it (every space's, and those released or kept). It waits for that fence, cleans and invalidates the surface's whole pages, and marks each import wholly inside the surface whose fence had retired before the flush. Nothing else is ever marked: once the GPU is lost, each swap of a surface with a dirty import flushes it.
    - No waiting while a verdict is pending or the GPU is lost (ENXIO), or after a wait of 40 ms or more ran out while no fence has retired since (EBUSY). If a lock can't be got in time it gives EAGAIN and does nothing. The core's lock is tried once only while a verdict is pending or the GPU is lost (a recovery holds it), and after a call that had 40 ms or more went without it, until a call gets it.
    - The copy always goes ahead: a frame may be shown before the GPU finished it, never lost. The hash and the flush are outside the budget: about 1 ms for a framebuffer-sized surface, to be measured on the phone.
  - **Differs from the plan:** "an imported IOSurface carries the last fence that used it" holds per space, not per surface. houji's submit record names only command buffers, and the ABI stays byte for byte, so every writable import of a space counts as written by each of its submissions. The cost: a swap of surface A can also wait for the same process's newer work into surface B, at most one frame of GPU time. If that shows in step 5, a refinement: take the latest fence when SwapEnd queues the swap and wait for no later one.
  - **Console `GPUSURF`** (126; a GPU command): through `AGXDeviceUserClient` with the kernel as the task. A framebuffer-sized surface buffer (1125×2436×4, made as `KebabSurface.cpp` makes them) is imported and mapped writable. The checks:
    - the GPU's word is in the CPU's view after the call: a CP_WAIT_REG_MEM holds the job while the CPU reads the line, and that stale value is printed, not checked (the line may leave the cache);
    - the call waits for a job held until a thread releases it 20 ms later;
    - another surface is left alone while the first is dirty;
    - a last call has nothing to do for the surface, before and after the close, and the space is back.
    The checks look at the test's own surface, not the global count, but the timing checks want a GPU no process draws on. The release thread holds its own reference to the command buffer's memory, and the surface is kept for the boot if the core may still pin it. `ACCEL?` prints `KEBAB GPUSURF: report; ...` after GPUSERVE's state.
  - **Host tests** (t69's GPUSERVE model with 0065's CPU cache model for imports): all pass. They cover the flush (the CPU's stale value until the call), the wait (30 ms), apart surfaces, a timeout then stuck (no second wait), a hang (ENXIO with the verdict pending, marked after the recovery), the core's lock busy (EAGAIN within the budget), an import half in a surface (flushed each time, never marked), one released before its fence, a process killed while dirty (counted out when freed), a surface too large for the hash, framebuffer-sized surfaces (an apart check against a whole import: 0.2–0.6 ms on the host), two surfaces in one space, the core's lock held long (100 ms once, then 5 µs), no budget left (no wait, not stuck), an import mapped while its space's job is still to run, the GPU lost with a job still to end, and lost between the flush and the mark. Each of the review's fixes, undone in a copy, fails its case. ASan and UBSan are clean. GPUSERVE's, GPURESET's and 0059's models pass unchanged.
  - **Review** (independent, read-only; nothing critical; the core's `kuc_dirty` accounting found right on every path). Fixed:
    - one vsync tick could block for seconds (100 ms for each of up to 32 copies, and every call waited again for a core lock held by a drain or a recovery): now one budget per tick, and the missed-lock rule above;
    - swaps that copy nothing waited and flushed: now skipped;
    - the lost shortcut marked imports the swap had not seen, and some lost paths leave the GPU running: removed;
    - an import mapped after a submission still to run was never marked written: now it is;
    - the flush missed the last page's tail past the length: now whole pages;
    - a fence older than 2^31 read as not retired: now retired;
    - GPUSURF: the surface freed while the core might pin it, the release thread able to outlive the command buffer, and checks on the global count: fixed as above;
    - the comments and the description now say what the code does.
  - **Build:** kernel 100 = kernel 99 + 0070 (`kernel_sha256` `573dc90d…`), with no warning on a 0070 line. Images with run 101's arguments, ADTs and trust caches: `out/kebab-p100surf0.img` (switch 0), `out/kebab-p100surf1.img` (1), `out/kebab-p100surf2.img` (2).
  - **Still open:** the swap's cost with Apple's processes drawing (run 102 measured the test's: hash 0.15–0.18 ms, flush 0.8 ms); a lock for the import lists that is never held across a drain, a recovery or a flush, if the tick budget shows; whether Metal looked for the bundle (unified log); the QuartzCore `MTLDevice` selector check (step 1); the owner module's load check (step 2); per-thread access records; more than 4 spaces; the SwapEnd fence refinement if swaps wait too long.
- **Run 102** (owner: "Yes, run 102"; `out/kebab-p100surf2.img`, switch 2, fresh boot; `logs/p102.log`): **passed.**
  - **Boot:** as in run 101. The chain passed its 21 steps (289 ms). Then GPUMAP, GPUFENCE (1.22 s), GPUFAST (0.42 s) and GPUSERVE, all result 0: `GPUSERVE: boot; metal=2 agx=1 phase=2 passed=4 ... result=0 wifi=2 ms=1665`. No panic, no lost console output.
  - **`ACCEL?`** a minute after the chain: Apple's opens as before (type 1 twice by backboardd, pid 57; type 0x21 by aggregated), all refused. The core: serving, 20009 of 20009 fences retired, no recoveries. The swap's hook had run 56 times, all on the fast path (`looked=0`): nothing draws on the GPU yet, so it cost nothing.
  - **`GPUSURF`: passed** (`result=0 failed_step=0`, all 15 checks), on a 1125×2436 surface buffer (10,977,280 bytes):
    - after the GPU's job had finished, the CPU still read the old word (`stale=0`) until the swap's flush; then it read `0xa69c0070`. The GPU's writes are not coherent with the CPU's cache, as designed for;
    - the call waited 21.1 ms for the job held 20 ms, then showed `0xa69c0071`;
    - the other surface was left alone (apart), and the first's third word `0xa69c0072` was seen;
    - each call marked its import (1,1,1), a last call had nothing to do, and after the close the space was back, nothing was dirty and nothing was kept; no faults.
    - Cost on the phone: the hash and scan of the framebuffer-sized surface 150–181 µs; its flush 0.71–0.84 ms (avg 0.79 ms).
  - **`ACCEL?` again:** 1 client made (the test's), 1 test, no spaces, 20012 of 20012 retired, no recoveries, still serving. The swap counts are the test's 6 calls (4 looked, 1 apart, 1 wait, 3 flushes, 3 marked, none busy or stuck).
  - backboardd kept pid 57; 16 swaps. The step-4c record is complete: a process's GPU writes will be in the CPU's view before a swap copies them. Step 5 (first light) needs an Apple process to draw through Metal, which still waits on the owner's stage 3 decisions.

**Stage 3 step 1: the toolchain and sources (2026-12-11; owner: "go for it" took the four decisions).** The downloads, worked out from houji's pinned files (read on the web, nothing fetched), each to be asked for with its source and size:
- **What houji pins** (`sources.lock.json` at 99beb10): Mesa `85fda3b3` (freedesktop's GitLab; houji names Chromium's mirror) with houji's Turnip patch and overlay; metal2vulkan `219f0136` (`steelbrain/metal2vulkan`) with houji's overlay; Rust 1.98.0 with the `aarch64-apple-ios` target (`docs/development.md`; the build calls `cargo +1.98.0`, which overrides metal2vulkan's own `rust-toolchain.toml` of 1.98.1).
- **Smaller than planned:**
  - metal2vulkan is 1.75 GB at that commit, 1.5 GB of it a validation corpus. The bridge's `Cargo.lock` uses only three of its crates (`metal2vulkan`, `-air`, `-runtime`, 54 MB unpacked), plus two `.ll` fixtures. A shallow, sparse fetch takes just those; houji's `prepare-sources.py` would `git archive` the whole tree, so our assembly does the same steps on the sparse checkout.
  - The two AIR inputs are LLVM text (`runtime_examples.ll`, `function_constant_interface.ll`) assembled with `llvm-as`. **Corrected 2026-12-11:** the second should have been `kernel_function_constant_gate_fold.ll`, the fixture the plug-in's check 9 needs (see run 106's follow-up), which Homebrew's LLVM 23 on the Mac has. Xcode 27.2's Metal Toolchain (not installed) is not needed.
- **Needed besides the plan's list:** Mesa turns on its BVH path for Turnip, which needs `glslangValidator` ≥ 12.2 (Homebrew's glslang 16.7.0, with spirv-tools and spirv-headers); Python 3.15 has no `distutils`, so Mesa needs `packaging` too.
- **The list:**
  1. houji's repository at 99beb10, GitHub, about 7 MB;
  2. metal2vulkan at 219f0136, GitHub, shallow and sparse: the three crates, the workspace's root files and the two fixtures, at most about 55 MB;
  3. Mesa at 85fda3b3, freedesktop's GitLab, a shallow fetch of that commit, about 60–80 MB (GitLab does not state it in advance);
  4. Rust 1.98.0 from static.rust-lang.org: rustup-init 11.4 MB, rustc 49.4 MB, cargo 8.9 MB, the macOS std 29.7 MB and the iOS std 28.7 MB, 128 MB in all, minimal profile;
  5. 34 crates from crates.io for the bridge (its `Cargo.lock`), about 5 MB;
  6. from PyPI: meson 1.12.1 (1.11 MB), Mako 1.4.3 and MarkupSafe 3.0.4, PyYAML 6.0.4 and packaging 26.4, 1.5 MB in all;
  7. from Homebrew: bison 3.8.2 (keg-only, so macOS's 2.3 stays as it is) and glslang 16.7.0 with spirv-tools and spirv-headers, about 10 MB.
- **Where they go** (on the Mac, nothing on the phone): sources in `~/kebab/work/src/`; Rust with `RUSTUP_HOME`/`CARGO_HOME` in `~/kebab/work/rust` and no change to the shell's profile; the Python packages in a venv in `~/kebab/work/venv-mesa`; Homebrew's in `/opt/homebrew`.
- **Fetched 2026-12-11 (owner: "Yes, fetch all 7"), about 290 MB in all, on the Mac only:**
  1. houji at 99beb10: `~/kebab/work/src/houji`, 6.0 MB.
  2. metal2vulkan at 219f0136: `~/kebab/work/src/metal2vulkan`, shallow, without blobs, then a sparse checkout of the three crates (14 MB fetched). The two fixtures are in `~/kebab/work/src/m2v-fixtures/` (13,300 and 24,939 bytes). Assembled as houji's `.deps/metal2vulkan` (55 MB, 1,988 files: the root files, the three crates and houji's overlay, which touches only those crates) by a script of ours, copying from the clean checkout at the pin rather than `git archive`. `git archive` in a partial clone reads objects outside the paths asked for, and with `GIT_NO_LAZY_FETCH` it refused instead of fetching the 1.5 GB.
  3. Mesa at 85fda3b3: `~/kebab/work/src/mesa`, 129 MB, more than the 60–80 MB estimated.
  4. Rust 1.98.0 (rustc 88d9e12ae) with the `aarch64-apple-ios` target, minimal profile: 128 MB fetched, 589 MB in `~/kebab/work/rust`. rustup-init's SHA-256 matched its published one. No shell profile changed.
  5. The bridge's 34 crates: `cargo fetch --locked`, 2.8 MB. Cargo took the sparse workspace.
  6. meson 1.12.1, Mako 1.4.3, MarkupSafe 3.0.4, PyYAML 6.0.4, packaging 26.4: wheels only, `--no-deps`, in `~/kebab/work/venv-mesa` (28 MB). `pip check` is clean.
  7. Homebrew (no auto-update, no other upgrades, no analytics): bison 3.8.2 (keg-only, not linked), glslang 16.6.0 (not 16.7.0: the local formula cache was not updated; Mesa needs ≥ 12.2), spirv-tools and spirv-headers 1.4.363.0, 21 MB installed. The dry run showed nothing else.

  Logs in `~/kebab/work/fetch-logs/`. Next in step 1: Turnip cross-built for iOS with houji's patch (meson with `--wrap-mode=nodownload`, so nothing more is fetched without asking), then the bridge and the plug-in (`build-metal.py`), with upstream's self-test mode put back and the process list cut to backboardd. Also the QuartzCore `MTLDevice` selector check.
- **Built 2026-12-11 (owner: "Yes, start the build"), on the Mac only.** Nothing downloaded: meson with `--wrap-mode=nodownload` and pkg-config off, cargo with `CARGO_NET_OFFLINE`. Nothing on the phone. Record: `build-records/stage3-userland-1.json`.
  1. **Mesa:** houji's `prepare-sources.py graphics/turnip` (its patch and overlay) into `~/kebab/work/build/turnip-src`. The Mesa checkout is unchanged.
  2. **Turnip:** `tools/kebab-build-turnip.py`.
     - It uses the cross file and meson options of houji's archived `build-adreno-turnip-ios16.py`: `-Dfreedreno-kmds=darwin`, `-Dplatforms=macos`, a release build.
     - The ABI header is houji's `graphics/include/NativeAdrenoABI.h`, the one matched to ours field by field.
     - Its identity is taken from the assembly's record, houji's patch and overlay and the ABI's hash, not from a Git diff.
     - The build took 687 steps with 3 warnings (`-undefined dynamic_lookup` is deprecated on iOS; a duplicate `-lz`).
     - The result: `libvulkan_freedreno.dylib`, 17,275,984 bytes, iOS 16.0 minimum, `vk_icdGetInstanceProcAddr` exported. Ad-hoc signed with 4 KiB pages; cdhash `e148c441…`.
  3. **AIR:** the two `.ll` fixtures, assembled with llvm-as 23.1.6 (8,384 and 12,768 bytes).
  4. **houji's plug-in, unchanged, built first as a reference** (not to be installed). The Rust bridge took 53 s; its 34 crates came from the cache.
     - It needed one change to build at all, **hj-0001**. houji's `build-metal.py` hashes every metal2vulkan crate against the lock's identity, and a sparse tree cannot reproduce that.
     - For our sparse assembly it takes the lock's identity as it stands. The assembly is marked by `.kebab-assembly.json`, must hold exactly the three crates, and must name the lock's revision.
     - The pin is held instead by `tools/kebab-assemble-m2v.sh`, which copies only from a clean checkout whose HEAD is the pin.
  5. **Ours, with hj-0002: the self-test mode.** Upstream UniXNU's 30 lines (from UniXNU 87c178a) go back in front of houji's start.
     - Without the file `NativeAdrenoMetal.publish` beside the bundle, the plug-in tests once per process, on its own thread, then returns nil:
       - the user test: open 0x4147, the selector probe, Query, DeviceInfo, two allocations and maps, three `CP_MEM_WRITE` packets (opcode 0x3d, valid on the A650), a submit and a fence wait, uncached and then write-combined;
       - Turnip's smoke test;
       - the bridge's self-test and frontend checks.
     - houji's A740 replay is not compiled in, since its `TurnipReplay.h` is absent.
     - `NativeAdrenoMetal.clients` lists only backboardd.
     - Nothing in the plug-in runs at load time (no constructors).
     - The bridge phase ends by trying houji's scanout service (open type 0x4148). Our accelerator refuses it, giving one "P0" line.
     - The plug-in is 24,943,952 bytes, cdhash `8154aa74…`. The bundle carries Turnip unchanged.
- **Checks on the Mac, against 20H392:**
  - **Imports** (`tools/kebab-check-imports.py`). It reads the dylibs extracted from the shared cache and follows re-exports.
    - All of the plug-in's 444 two-level imports exist, and all of Turnip's 256.
    - Turnip also has 5,571 flat-namespace lookups (from houji's `-undefined dynamic_lookup`). All are weak: Mesa's dispatch-table slots that Turnip doesn't implement, which bind to NULL.
  - **Device selectors** (`tools/kebab-check-device-selectors.py`, which reads the shared cache itself).
    - `_MTLDevice` is 528 bytes, which the frontend accepts (it wants 528 or 536; otherwise it returns no device).
    - Metal's `MTLDevice` and `MTLDeviceSPI` protocols declare 512 selectors. QuartzCore references 49 of them, and **all 49 are answered**:
      - 20 by houji's `NBDeviceMethods`;
      - 18 by the bridge's answers;
      - 11 by `_MTLDevice` and `NSObject` themselves. Among them is `newRenderPipelineStateWithTileDescriptor:options:reflection:error:`, used only when `supportsTileShaders` is yes; the runtime documents that answer as no on every device.
    - Core Image references 49, all answered. MPSImage references 7, all answered.
    - **MPSCore references 3 that nothing answers:** `heapBufferSizeAndAlignWithLength:options:`, `heapTextureSizeAndAlignWithDescriptor:` and `newBufferWithIOSurface:`.
      - This matters only once a device is published (step 5b).
      - Before then, find out whether MPSCore sends them to the device, and whether it asks `respondsToSelector:` first.
    - The check over-reports, since a selector a protocol names may be sent to other objects. It does not see selectors that no protocol declares.
- **Where things are:**
  - On the Mac, in `~/kebab/work/build/`: `turnip-src`, `turnip-out`, `air`, `metal-houji`, `metal-kebab`, and `houji`. `houji` is a git worktree at 99beb10 with hj-0001 and hj-0002 applied.
  - The repository keeps the patches, the tools and the record, but no binaries.
- **Next:**
  - Step 2: the trust tool's `--owner` module with the two cdhashes above, plus a check that it loaded.
  - Step 3: the overlay patch, and a maintenance boot to stage the bundle on Data. It is a new kind of hardware write, so it is asked for first.

**Stage 3 step 2: the owner trust module and its load check (2026-12-11; owner: "Yes, start step 2").** Built on the Mac; nothing on the phone yet.
- **The module** (`tools/kebab-trust-bundle.py --owner MACHO...`):
  - The tool computes each file's cdhash from its single CodeDirectory (thin arm64, SHA-256, ad hoc) and checks it against what codesign reports.
  - One version-2 module follows Apple's three. It holds 2 entries: the plug-in `8154aa74…` and Turnip `e148c441…`.
  - Each entry has hash type 2, flags 0 and constraint category 0, the form 219 of Apple's own entries take.
  - Its UUID (`57e41fc9…`) is derived from its entries and checked against the other modules' UUIDs.
  - The tool refuses a cdhash that Apple's modules already hold, or one given twice. Checked: a non-Mach-O file, a fat Mach-O, and the same file twice are all refused, with nothing written.
  - The result, `work/payload/kernel.macho-app-owner1.trustcache`: 68,588 B, `8ea79ace…`. Its modules hold 2,760 + 61 + 30 + 2 entries, at offsets 20 / 66,284 / 67,772 / 68,516. It passes the ValidTrustCaches port.
  - Without `--owner`, the tool still writes today's bundle byte for byte (`2d97b2a4…`).
  - Record: `build-records/trust-bundle-owner1.json`.
- **0071, the load check** (`tools/patch-kebab-trust-report.py`, `local-changes/0071-kebab-trust-report.patch`).
  - The loader now records what it did with each of the first 8 external modules: the type it loaded it as, and loaded, skipped or failed (with the TCReturn).
  - Console `TRUST?` (127, read-only, no GPU) prints AMFI's trust cache interface version, the runtime's settings and each module's record.
  - For each loaded module it then asks the runtime about the first and last cdhash, through `query_trust_cache()` as code signing does. It asks once with the static query (which includes engineering trust caches) and once with the query of all types.
  - Each answer names the module that answered, its type, and the entry's hash type, flags and category. An all-zero cdhash, which no module holds, is the control.
  - **Host test:** the code compiled against a fake runtime that searches the real four-module bundle (static modules first, then engineering). Five cases: all loaded; module 3 failing; engineering not allowed; no runtime; none attempted. All print as intended (Apple's entries found in their own modules, the control absent), clean under ASan and UBSan.
  - **Build:** kernel 101 = kernel 100 + 0071 (unmuted `a85ccce8…`). **(Found after run 104b: it was linked without the Wi-Fi driver, `ath11k.o`; see "Wi-Fi lost in runs 103–104b" below.)** No warning on a 0071 line. A missing prototype and a `%u` given an `int` were found in the first builds and fixed. The two files' compiles interleave in the log, so the last build changed only `kern_trustcache.c`, giving a clean list.
- **Run 103's image:** `out/kebab-p101trust2.img` (`629d5cfa…`).
  - Run 102's arguments, ADT (switch 2) and UEFI, with kernel 101 and the four-module bundle. Its payload differs from run 102's only in the kernel and the trust cache.
  - The boot image tool first rebuilt run 102's image byte for byte from its payload.
  - Record: `build-records/payload-p101trust2.json`.
- **Run 103** (owner: "Yes, run 103"; `out/kebab-p101trust2.img`, switch 2, fresh boot; `logs/p103.log`): **passed.**
  - **`TRUST?`:**
    - AMFI's trust cache interface is version 3. The runtime allows a second static trust cache and engineering ones. 4 modules are recorded.
    - Modules 0 and 1 loaded as static (2,760 and 61 entries), and modules 2 and 3 as engineering (30 and 2).
    - Both owner cdhashes (`8154aa74…` the plug-in, `e148c441…` Turnip) are answered by module 3 with the static query and with the query of all types: engineering, hash type 2, flags 0, category 0.
    - Each Apple module's first and last entries are answered by that module, with its own categories.
    - The control (all zero) is absent. The report matches the host test's line for line.
    - **Also settled:** module 2 (the App cryptex's) loads, as an engineering trust cache. Until now that was only inferred from run 89.
  - **The boot otherwise as run 102:**
    - The chain passed its 21 steps. Then GPUMAP, GPUFENCE, GPUFAST and GPUSERVE all returned 0 (`ms=1682`; run 102: 1665).
    - `ACCEL?`: the same first report as run 102. backboardd and runningboardd made type-1 opens, both refused. The core is serving, 20009 of 20009 fences retired, no recoveries. The swap hook ran twice, on the fast path.
    - No panic, no lost console output.
    - The chain took 702 ms (run 102: 289 ms), with the extra time in LOWDMARW, ZAPSTAGE, ZAPAUTH and GPURENDER. This is not new: across runs 86–103 the chain took either about 250–290 ms or about 700–730 ms, and most of runs 87–100 took the slow one.
  - **Missed at the time:** Wi-Fi did not start. The log says `THE DRIVER IS NOT BUILT IN` and has no join; kernel 101 was built without `ath11k.o`.
  - **Not shown:** whether AMFI treats the entries as platform code when the files run. That is step 5, once step 3 has put them under `/System/Library/Extensions`.
  - **Next:** step 3, the overlay. Its maintenance boot stages the bundle on Data, a new kind of hardware write, so it is asked for first.

**Stage 3 step 3: the overlay (2026-12-11; owner: "Yes, start step 3", and for its home "Preboot (Recommended)").** Built on the Mac and tested on the host; nothing on the phone yet.
- **Owner decision: the overlay lives on Preboot, not Data.** Every normal boot mounts Preboot read-only, so nothing can change the files between staging and use; Data is read-write on normal boots. The staging boot is the existing Preboot maintenance mode 6, as for the App cryptex (run 24a). This replaces "from Data" in the plan's step 3 and decision 2.
- **How the files reach the phone:** the bundle is 42 MB (13.3 MB compressed) and the 64 MiB boot payload is full. boot_b is 96 MiB and our image 74.2 MB, so the compressed files go into boot_b at 72 MiB (0x4800000), after our image. The bootloader loads only what the image's header names. The staging kernel reads them back, read-only.
- **The CA preferences write is dropped.** The plug-in sets `CAEnableDeepFramebuffer` and `CAEnableFramebufferCompression` to false itself, in backboardd, when it makes the device (`NativeAdrenoMetalPlugin.mm`). Whether CoreAnimation reads them after that point is a step 5 question.
- **Generations:** each version of the overlay is its own directory, `/private/preboot/.hios-gpu-<N>`. The ADT's manifest names the one that is checked and mounted. A new build, or the publish marker (step 5b), is a new generation, staged beside the old one. Staging over a file that has other bytes is refused.
- **0072** (`tools/patch-kebab-gpu-overlay.py`, `local-changes/0072-kebab-gpu-overlay.patch`; new `bsd/dev/kebab_gpu_overlay.c` and `kebab_gpu_overlay_format.h`, kept as `tools/kebab_gpu_overlay.c` and `tools/kebab_gpu_overlay_format.h`):
  - **The records** (`kebab_gpu_overlay_format.h`, no kernel dependencies):
    - The manifest, `/chosen/hios-gpu-overlay` ("KGPUOV01"): a generation (1–9999) and up to 32 entries, each a kind, mode, size, SHA-256 and path. Directories are 0755; files 0644 or 0755, at most 64 MiB each and 128 MiB in all. Path components use `[A-Za-z0-9._+-]`, never `.` or `..`; parents come before their contents; no path twice.
    - The stage record, `/chosen/hios-gpu-overlay-stage` ("KGPUST01"): the offset in boot_b, boot_b's size, the compressed and archive lengths, and the compressed bytes' SHA-256.
    - The archive ("KGPUAR01"): each entry's kind, mode, size and path, then its bytes, in the manifest's order.
  - **Every boot** (`kebab_gpu_overlay_prepare()`, in `load_init_program()` after the `/usr/lib` union, before launchd; logged, never fatal):
    - Only with the manifest. Preboot must be mounted read-only (APFS, not the root volume).
    - The directory and every entry must be on Preboot, of their kind, root:wheel, with their mode. Each file must have one link, its size and its SHA-256. Each directory must list exactly the manifest's names.
    - Then bindfs mounts the directory over `/System/Library/Extensions`: read-only, union, nosuid, nodev.
    - The result is checked through the mount: bindfs with those flags; its root is the checked directory; each entry looked up through the mount is the very file that was checked (backing vnode and file id); and Apple's `AGXMetalA11.bundle/Info.plist` still comes from the System volume.
    - A failed check before the mount means no mount. A failed check after it unmounts. An overlay that cannot be unmounted stops the boot (panic) before launchd.
    - Line: `KEBAB GPU OVERLAY: generation N, … : mounted; check … us, mount … us; … names listed`.
  - **Staging** (maintenance mode 6, only with the stage record):
    - It reads boot_b's first block (it must be an Android boot image header, and boot_b's size must match the record's), then the compressed bytes.
    - It checks their SHA-256, inflates them, and checks the archive against the manifest and every file against its SHA-256. Only then does it write.
    - It makes the directories and creates the files: `O_EXCL`, root:wheel, the manifest's mode, synced. A file already there with the same bytes is kept.
    - It runs the every-boot check on what is there. Mode 6 then flushes Preboot and the UFS device and ends with a deliberate panic: `KEBAB GPU OVERLAY: staged on Preboot, durable; no userland started (kebab 0072)`.
  - **`kebab_ufs_boot_b_read()`:** read-only. The GPT's header and table are CRC-checked as in the keymaster reader; only boot_b is read, in whole blocks. Unlike the keymaster and super readers, it never changes the mounted root's partition range (`su.first_block`, `su.nblocks`). Only `su.lun` and `su.device_blocks` change, under the lock, and are restored. TEST UNIT READY is retried on a unit attention first.
  - **Console `OVERLAY?`** (128, read-only, no GPU): the boot's record, then every entry and the control looked up through the mount again.
- **Seen in passing, not changed:** `kebab_ufs_strategy()` reads `su.nblocks` before it takes the lock, while the keymaster and super readers change it for the length of their reads. A root transfer that starts during a console `SUPERGET`, or during the keymaster read, could be bounds-checked against the wrong partition size. The new reader avoids this; the two old ones are as they were.
- **Host tools:**
  - `tools/kebab-gpu-overlay.py` writes the manifest, stage record and compressed archive. Mach-O files get 0755, others 0644. With `--trust-bundle-record` it requires the Mach-O files' cdhashes to be exactly the owner trust module's.
  - `tools/kebab-boot-tail.py` writes a boot image with the compressed archive at the offset. It refuses anything that does not fit boot_b.
  - **Generation 1** (`build-records/gpu-overlay-1.json`): `NativeAdrenoMetal.bundle` (Info.plist, the plug-in, `_CodeSignature/CodeResources`, Turnip) and `NativeAdrenoMetal.clients` ("backboardd"). There is no publish marker, so the plug-in will only run its self-test. 7 entries, 42,222,611 B of files. Manifest 640 B (`ef3889a9…`), stage record 64 B (`0a91f3c2…`), compressed archive 13,294,799 B (`a0fa62f3…`). Both cdhashes match the owner module.
- **Host test:** the kernel file compiled against a stand-in for the VFS (a scratch tree, with vnode identity, the mounts, bindfs and the union modelled) and fed the real generation 1 records, under ASan and UBSan. 578 checks pass.
  - **Format:** the real manifest, stage record and archive. Refused: bad headers, generations and counts, bad paths, missing or late parents, duplicates, modes, sizes, padding, truncation at every 7th byte, trailing bytes, 10 bad stage records and 10 changed or cut archives.
  - **Staging:** nothing without the stage record; refused with Preboot read-only, a corrupted blob, another boot_b size and no boot image header. Then staged (3 directories made, 5 files written, the check passes), and staged again (everything there already).
  - **Every boot:** refused with Preboot read-write; mounted; `OVERLAY?`; the target busy (already mounted); the mount failing; a mount without `MNT_UNION` (unmounted); the same with the unmount failing (the panic).
  - **Ten changes on Preboot, each refused at its own step, nothing mounted:** a changed byte (SHA-256), an extra name in a subdirectory and in the root (listing), a missing file (listing), a file's mode and a directory's (mode), another owner (owner), a second link (links), a symbolic link (lookup) and a file in place of a directory (type). Then mounted again once undone. Staging over a file with other bytes is refused; another generation finds nothing; a refused manifest mounts nothing.
  - No allocation and no vnode is left held after any case.
- **Build:** kernel 102 = kernel 101 + 0072 (unmuted `0a3d11a7…`, `out/prelink-run102-unmuted.bin`; prelink checks passed). Like kernel 101, it was linked without the Wi-Fi driver.
  - The five changed files compile in parallel and their warnings interleave, so they were compiled again one at a time (`logs/kernel-102w.log`).
  - No warning on any line 0072 adds to the four existing files, and none in the format header. In the new file, only the classes every kebab file gets from XNU's allocation macros, plus `-Wallocator-wrappers` on the zlib allocator, which is the same function as `app_zalloc()` in `kebab_app_cryptex.c`.
  - That second build did not reproduce the kernel byte for byte (`4fbd0e4f…` against `b2d547b0…`), so the images use the first build's, unmuted before it ran.
- **ADTs** (`build-records/adt-gpu-overlay1.json`), both from `kernel.macho-gpu-metal1.adt` (switch 1, `611b4304…`):
  - Staging: `kernel.macho-gpu-overlay1-stage.adt` (`d002f3ae…`). `hios-gpu-boot` and `hios-gpu-metal` are 0, so the GPU chain does not run, plus both records.
  - Normal: `kernel.macho-gpu-overlay1.adt` (`faf1eeab…`). Switch 1 plus the manifest. With switch 1, `AGXAccelerator` publishes no plug-in names, so nothing loads the plug-in yet.
- **Images:** 
  - **Staging:** `out/kebab-p102stage1.img` (`dcfab187…`, 88,793,088 B). Run 24a's arguments with a fresh `kebab_qsee_utc` (237 bytes), the staging ADT, kernel 102 and the owner bundle (`8ea79ace…`). That is a 74,199,040-byte boot image (`c99452cb…`) with the compressed archive at 0x4800000; the boot config differs from run 103's only in the arguments. Records: `build-records/payload-p102stage1.json`, `boot-tail-p102stage1.json`.
  - **Normal:** `out/kebab-p102overlay1.img` (`3760a926…`, 74,199,040 B). Run 103's 604-byte arguments and owner bundle, the normal ADT and kernel 102. Its boot config is identical to run 103's; the payload differs only in the kernel and the ADT. Record: `build-records/payload-p102overlay1.json`.
- **Next: runs 104a and 104b, asked for together.**
  - **104a, the staging boot (a new kind of write: our own files to Preboot).** Flash the staging image. Expect the three `KEBAB GPU OVERLAY STAGE:` lines ending in `PASS (7 names listed)`, then the deliberate panic. If boot_b is not where the reader expects, or anything fails a check, the boot panics with `kebab APFS probe failed: N` and nothing is written.
  - **104b, the normal boot.** Flash the normal image. Expect `KEBAB GPU OVERLAY: generation 1, … mounted`. Console `OVERLAY?` and `ACCEL?` only; no GPU command. The GPU chain and GPUSERVE run at boot as in run 103; switch 1 publishes no plug-in names, so nothing loads the plug-in.
  - **Then step 5** (switch 2, the plug-in's self-test in backboardd), a GPU step, asked for separately.
- **Run 104a** (owner: "Yes, run 104a and 104b"; `out/kebab-p102stage1.img`, 88,793,088 B flashed to boot_b; `logs/p104a.log`, 13:04): **passed.**
  - Preboot mounted read-write, and the earlier proof re-read passed. Then the cryptex mount directories (PASS).
  - LU4 answered TEST UNIT READY first time. The only unit attention was start-up's usual one on LUN 0.
  - boot_b read as 100,663,296 bytes (as the record says), with the boot image header seen. The compressed SHA-256 matched, and so did the archive against the manifest and every file's SHA-256.
  - `WRITTEN (0) under /private/preboot/.hios-gpu-1: directories 3 made, 0 there; files 5 written (42222611 bytes)`. The every-boot check of what was written: `PASS (7 names listed)`.
  - Durable flush filesystem=0 UFS=0, then the deliberate panic: `KEBAB GPU OVERLAY: staged on Preboot, durable; no userland started (kebab 0072)`.
- **Run 104b** (`out/kebab-p102overlay1.img`, switch 1; `logs/p104b.log`, 13:08): **passed.**
  - Just before launchd: `KEBAB GPU OVERLAY: generation 1, 7 entries, 42222611 bytes of files: mounted; check 728882 us, mount 2972 us; 7 names listed`.
  - **`OVERLAY?`:** the same report as the host test. `/System/Library/Extensions` is bindfs with flags 0x39 (read-only, nosuid, nodev, union), at the mount's root. All 7 entries are served by the overlay with their modes and sizes. Apple's `AGXMetalA11.bundle/Info.plist` still comes from the System volume.
  - **`ACCEL?`:** switch 1, `AGXAccelerator`, no plug-in names, no opens. With no names published, nothing tried to load the plug-in.
  - The rest of the boot is as run 103's: the chain passed its 21 steps (717 ms), then GPUSERVE returned 0 (`ms=1674`). No panic.
  - **Wi-Fi did not work, as in run 103** (owner: the toggle is on, no network is listed, and tapping it flips it straight back on). The Wi-Fi hardware lines are there, but so is `THE DRIVER IS NOT BUILT IN`.
  - **Cost:** the check reads and hashes 42 MB before launchd, which took 0.73 s on the phone. It reads with `IO_NOCACHE`, so the plug-in's later loads read the files again. Worth revisiting only if the start-up time matters.
- **Wi-Fi lost in runs 103–104b (found 2026-12-11 after run 104b; owner: "Wi-Fi is broken, indeed").**
  - **What the owner saw:** the toggle is on, no network is listed, and tapping it flips it straight back on.
  - **Not the overlay.** Runs 100–102 each show a join (the `ASSOCIATE_RESULT` answer) and about 350 scan lines. Runs 103 and 104b show no join, 2 scan lines and 10 fewer `KEBAB WIFI` lines. Both say `THE DRIVER IS NOT BUILT IN: this kernel was linked without ath11k.o`.
  - **Cause: my build commands.** The Wi-Fi driver is linked only through `XNU_EXTRA_LD_ARCHIVES` (line 938 above). Kernels 90–100 were built as `XNU_EXTRA_LD_ARCHIVES=$HOME/kebab/work/ath11k/out/ath11k.o bash rebuild.sh N`; kernels 101 and 102 were built without the variable. Kernel 100 has 805 `ath11k_` symbols; kernel 102 has none.
  - **Guard:** the Mac's `~/kebab/rebuild.sh` (not in the repo; the old copy is `work/rebuild.sh.before-k103`) now defaults `XNU_EXTRA_LD_ARCHIVES` to that object and refuses to start if a named link input is missing. After the link it fails the build (`BUILD_EXIT=2`) if `kernel.macho` has fewer than 100 `ath11k_` symbols, and otherwise logs `ATH11K_SYMBOLS=N`.
  - **Kernel 103** = kernel 102 relinked with the driver (`kebab_lx.c` touched to force the relink, as line 1155 says). Only `kebab_lx.o` recompiled; it has 805 `ath11k_` symbols; prelink checks passed; unmuted `d6920f03…` (`out/prelink-run103-unmuted.bin`).
  - **Image:** `out/kebab-p103overlay1.img` (`19165488…`), run 104b's image with kernel 103. Its boot config is identical; the payload differs only in the kernel. Record: `build-records/payload-p103overlay1.json`. The overlay on Preboot stays as staged; no new staging boot is needed.
- **Run 105** (owner: "Yes, run 105"; `out/kebab-p103overlay1.img`, kernel 103, switch 1; `logs/p105.log`, 13:15): **Wi-Fi works again; the overlay still mounts.**
  - The driver is back: no `NOT BUILT IN` line, all 63 `KEBAB WIFI` lines, and the radio answers wifid. The overlay mounted (check 0.72 s, 7 names listed). The chain passed its 21 steps (312 ms) and GPUSERVE returned 0. No panic.
  - **At first, no join:** wifid switched the radio off at boot (`sets 19 (POWER) … (power: off)`), then only asked for its power, with no scan. iOS had saved Wi-Fi as off, most likely from the owner's toggle taps during 104b, when there was no driver to answer. Run 102's wifid never set the power.
  - **Then wifid switched the radio on** (`power: on`), after the owner was asked to turn Wi-Fi on in Settings (the log can't say who did it). Then came 2 scan requests and a join request. The first access point let us go in the handshake (reason 6, after SAE had proved the passphrase on both sides), lx-0003's retry joined another (status 0), and wifid got its join answer at 13:26:47. No further access point events in the next minute.
**Stage 3 step 5a: the plug-in's self-test in backboardd (2026-12-11; owner: "Yes, start step 5").** Built; not yet run.
- **What runs:** switch 2, so `AGXAccelerator` publishes `MetalPluginName` = `NativeAdrenoMetal`, and Metal's own discovery in each process that asks for a device loads the plug-in from the overlay. `NativeAdrenoMetal.clients` names only backboardd, so every other process gets nil. Generation 1 has no `NativeAdrenoMetal.publish`, so in backboardd the plug-in tests once, on its own thread, and returns nil: no device is published and CoreAnimation stays on the CPU (hj-0002).
- **The test:** the user test (open 0x4147, the selector probe, Query, DeviceInfo, two allocations and maps, three `CP_MEM_WRITE` packets, a submit and a fence wait, uncached then write-combined); Turnip's smoke test (instance to device, a fill, then a compute and a render shader, each read back); then the bridge's self-test. Turnip-generated command streams run on our core for the first time.
- **How we read it:** the plug-in reports each stage as an open of type `0x4147xxxx`, which our accelerator refuses and counts. `ACCEL?` prints each code with its count and the first and last 64 in order. Codes: 1–3 the open path, `0x4f01` then the kern_return halves if the open failed, `0x1xxx` the admitted selectors, `0x2001`/`0x2000` the mailbox, `0x5000|n` the user test's verified words; `6001`–`600b` Turnip's stages, `61xx` compute and `62xx` render (`61fS`/`62fS` a failed step), `6fSS` then `6eRR` a setup failure. Its one-line summary goes through SetMetadata, which our core stores on the object but does not print, so the markers are the record. `ACCEL?` also gives the core's fences, faults and recoveries.
- **Also shown:** whether AMFI lets backboardd load the two owner-module files (a refusal means no plug-in opens at all), and whether backboardd's sandbox admits the reads and the open.
- **Image:** `out/kebab-p103overlay2.img` (`c5e18fd6…`), run 105's image with `kernel.macho-gpu-overlay1-metal2.adt` (`9c576569…`): from `kernel.macho-gpu-metal2.adt` plus the manifest, one byte different from run 105's ADT (the switch). Records: `build-records/payload-p103overlay2.json`, `adt-gpu-overlay1.json` (`normal_switch2`).
- **The kill switch:** if backboardd crash-loops, FASTBOOT from the console and flash run 105's `out/kebab-p103overlay1.img` (switch 1). A GPU hang is the core's: the 500 ms watchdog and at most 4 recoveries, then the GPU is lost for the boot and every client is told.
- **Run 106** (owner: "Yes, run 106"; `out/kebab-p103overlay2.img`, switch 2; `logs/p106.log`, 13:31): **passed. backboardd loaded the plug-in from the overlay, and every GPU stage of its self-test passed.**
  - **Boot:** the overlay mounted (check 0.72 s), the chain passed its 21 steps (254 ms), GPUSERVE returned 0 with `metal=2`. Wi-Fi joined with no power request from wifid this time. No panic.
  - **Loading:** `backboardd[57]` opened type 0x4147 at 65.05 s. So AMFI let it load the owner module's plug-in and Turnip, and its sandbox let it read the overlay and open our client. No other process opened 0x4147.
  - **The markers** (`ACCEL?` at 15 min; 177 markers, 7 clients made, none refused):
    - `1 2 3`: the open succeeded. `0x1100`: all 256 selectors admitted, none filtered.
    - `0x3001`–`0x3011`, then `0x3101`–`0x3111`: the user test's 17 steps passed uncached, then write-combined; `0x5004`: 4 words verified.
    - `0x6000`–`0x600b`, 65.07–68.96 s: Turnip's smoke test passed whole. The library loaded (3.3 s after the start), then the instance, device, fill (`600a` pattern right), compute (`6104` all words right) and render (`6204` image right), all destroyed. **The first Turnip-built command streams, compute and draw ran on our core.**
    - The bridge's line, decoded from its `0x7ffe` text stream: `M s0 c0 r0 i0 q141 k3/4 p13/8 F6 6609 specialized function: spe` (cut at 63 characters by the plug-in). The bridge's self-test passed (`0x65f0`): no compute, render or import errors. Of QuartzCore's library (141 functions), 3 of 7 kernels and 13 of 21 vertex/fragment pairs translated. The frontend checks failed (`0x66f1`): 6 failures, the first at check `0x6609`, about a specialized function (function constants). So the scanout stage did not run, and no type 0x4148 open was made.
    - The test ended at 84.85 s; the bridge's part took about 16 s.
  - **The core:** 20035 of 20035 fences retired, no faults, no recoveries, no verdict. One space is still held: the frontend's device, which the plug-in keeps for the scanout stage. GPUSURF: 209 swaps, none had dirty imports.
  - **backboardd** kept pid 57 for the whole run (no crash loop) and kept drawing on the CPU. The only other notable lines are thread-count watermarks of duetexpertd, suggestd and healthd.
  - **What the report lacks:**
    - The user test's summary goes through SetMetadata with handle 1. houji's driver records the text before it checks the handle; ours refuses the bad handle and records nothing.
    - The accelerator keeps the first and last 64 markers and the first 64 codes (of 96). The 49 in between, including Turnip's `T` line and the bridge's `0x65xx`/`0x66xx` progress, were lost.
  - **What it means:** our side (the open, the sandbox, the ABI, submission, fences, cache modes) works for a real Apple process with Turnip. What stands before publishing is the userland translation: the frontend's 6 failed checks and QuartzCore's 4 kernels and 8 pairs that don't translate. Published, QuartzCore would use those shaders.
- **Filling the gaps** (owner: "Fill the gaps first"):
  - **0073** (`tools/patch-kebab-gpu-text.py`, `local-changes/0073-kebab-gpu-text.patch`; on top of 0072): the plug-in's report lines in `ACCEL?`.
    - Text markers (`0x7fff` or `0x7ffe`, then `0x70cc` per character, at most 63) are decoded into lines instead of filling the code table and the trails. One cursor, as houji's driver keeps: a start ends the line being built, and a character joins it only from the same process. A stray character (another process's, or with no line being built) is kept as an ordinary marker, since the kern_return halves after `0x4f01` can be any value. A line ends at 63 characters or at the next start.
    - SetMetadata's text on a handle the connection doesn't hold (the user test's summary, on handle 1) is handed to the accelerator through a new optional `note` in the decoder's core table and kept as a line. The call is still refused, and a valid handle's metadata stays on its object as before.
    - The first 8 lines are kept, then the last 8 in a ring; characters outside printable ASCII become `?`. The code table keeps 128 codes, up from 64 (run 106 had more than 64 progress codes even without its text). `ACCEL?` prints a `text;` summary, each kept line with its kind, pid and times, and the line still being built.
    - **Host tests:** t59's decoder test, unchanged (with `kIOReturnAborted` defined), passes on the old and new decoders; its new section 7b checks that a text on handle 1 reaches the note, that 64 bytes pass whole, and that 65 bytes, a reserved field or a valid handle don't. A new recorder test replays run 106's markers, with its lost middle filled in: 82 progress markers, all codes kept, the Turnip and bridge lines exact. It also covers interleaving, strays, the 63-character end, empty lines, non-printable characters, notes and the rings at 1, 8, 9, 16, 17, 20 and 300 lines. t70's serve and surface tests pass with the new core headers.
    - **Build:** kernel 104 = kernel 103 + 0073 (`kernel_sha256` `83af4517…`, 805 `ath11k_` symbols). No warning on a changed line. Image `out/kebab-p104text2.img` (`9f64b7b2…`): run 106's, with kernel 104 (`build-records/payload-p104text2.json`).
  - **The 6 failed frontend checks are one check, and our mistake.** All 6 are check 9 (`0x6609`, function constants). For modes 0, 2 and 3, `newFunctionWithName:@"fcfold" constantValues:` returned nil, and each pipeline then failed for want of a function.
    - houji's `build-metal.py --function-constant-air` wants metal2vulkan's `kernel_function_constant_gate_fold.ll`, which defines `fcfold`. In step 1 we gave it `function_constant_interface.ll`, which defines no `fcfold`, and the runtime refuses a name its library lacks.
    - The plug-in's line could never show this: its error wraps the runtime's reason in three `specialized function:` prefixes, and the line stops at 63 characters.
    - The right fixture is in the pinned metal2vulkan (219f0136) at `crates/metal2vulkan-validation/fixtures/public/`: 6,374 bytes, blob `a10272f2…`. Our checkout is sparse and blobless, so getting it is a download (to be asked for).
    - Fixing it rebuilds the plug-in, since the fixture is built into it: a new cdhash, so the owner module's generation 2 and overlay generation 2, staged by a mode 6 run and then booted.
  - **QuartzCore's counts are by design.** The self-test compiles each of QuartzCore's functions generically, with no constant values, and houji's comment says the refusals (function constants, tile functions) are expected. QuartzCore gives the values when it draws. The names are printed only with `NMB_LIST`, to stderr, which backboardd doesn't keep. What publishing needs is the specialization path, which check 9 tests once it has the right fixture.
- **Generation 2: the plug-in with the right fixture** (owner: "Yes, fetch it"). Built on the Mac; nothing on the phone yet.
  - **The fetch:** `kernel_function_constant_gate_fold.ll` at metal2vulkan 219f0136, from raw.githubusercontent.com, into its own new directory `~/kebab/work/src/m2v-fixtures2/`. 6,374 bytes, git blob `a10272f2…`, the pinned tree's own; it defines `fcfold`. Assembled with llvm-as 23.1.6 to `build/air/kernel_function_constant_gate_fold.air`, 5,512 bytes (`f4d513b5…`).
  - **The plug-in:** houji's `build-metal.py` as in step 1, with only `--function-constant-air` changed; output `~/kebab/work/build/metal-kebab2`.
    - The worktree is still exactly 99beb10 plus hj-0001 and hj-0002. Offline (`CARGO_NET_OFFLINE`), nothing fetched.
    - Two starts failed before anything compiled. The ssh session needs `DEVELOPER_DIR` set to Xcode, for the iPhone SDK, and the project's `CARGO_HOME` and `RUSTUP_HOME` in `~/kebab/work/rust`.
    - The build record differs from step 1's only in the fixture's, the bridge archive's and the plug-in's hashes. Info.plist, Turnip, `_CodeSignature/CodeResources` and the clients file are byte-identical. The 444 imports are identical, the same 2 compiler warnings appear, and it is signed as before (ad hoc, 16 KiB pages).
    - The plug-in: 24,927,536 bytes, cdhash `fdf3e991…`. Record `build-records/metal-build-2.json`.
  - **Owner module generation 2:** `kebab-trust-bundle.py --app --owner` with the new plug-in and Turnip. Rebuilding generation 1 first gave `8ea79ace…` byte for byte.
    - `work/payload/kernel.macho-app-owner2.trustcache`: 68,588 B, `ff2ceaf0…`, entries `fdf3e991…` and `e148c441…`. It passes the ValidTrustCaches port.
    - It differs from generation 1 only inside the owner module (56 bytes, between offsets 68,520 and 68,583). Record `build-records/trust-bundle-owner2.json`.
  - **Overlay generation 2:** `kebab-gpu-overlay.py --generation 2 --trust-bundle-record`. The same 7 entries, with only the plug-in changed, and no `.publish`.
    - Manifest `19377394…` (640 B), stage record `a2a96d39…`, blob 13,291,257 B (`a3daa692…`).
    - On the phone it goes to `/private/preboot/.hios-gpu-2`. Generation 1 stays beside it, since a new build is a new directory. Record `build-records/gpu-overlay-2.json`.
  - **Images** (kernel 104; the ADTs made by `kebab-adt-chosen.py` as generation 1's were; `build-records/adt-gpu-overlay2.json`):
    - **107a, staging:** `out/kebab-p104g2stage.img` (`cbcffb74…`, 88,788,992 B): 104a's arguments with a fresh clock, the staging ADT `9db7d6d7…`, module 2, and the blob at 0x4800000. Records `payload-p104g2stage.json`, `boot-tail-p104g2stage.json`.
    - **107b, normal:** `out/kebab-p104g2.img` (`3b28a47b…`): run 107's image (kernel 104, switch 2) with the generation-2 ADT `14612843…` and module 2. Record `payload-p104g2.json`.
    - The kill switch: run 106's image (generation 1, which stays on Preboot) or run 105's (switch 1).
  - **Expected:** check 9 passes (`F0`). The bridge then tries houji's scanout service once (open type 0x4148). Our accelerator refuses it, the plug-in sends one `P0 e…` line and stops; it doesn't retry. No device is published.
- **Run 107a** (owner: "Yes, run 107a and 107b"; `out/kebab-p104g2stage.img`, 88,788,992 B flashed to boot_b; `logs/p107a.log`, 14:19): **passed.**
  - boot_b read as 100,663,296 bytes with the header seen. The compressed SHA-256 matched, and so did the archive against the manifest and every file's SHA-256.
  - `WRITTEN (0) under /private/preboot/.hios-gpu-2: directories 3 made, 0 there; files 5 written (42206195 bytes)`. The every-boot check of what was written: `PASS (7 names listed)`.
  - Durable flush filesystem=0 UFS=0, then the deliberate panic, and the panic loop answered FASTBOOT.
- **Run 107b** (`out/kebab-p104g2.img`, kernel 104, switch 2, generation 2; `logs/p107b.log`, 14:21): **passed. Every check of the plug-in's self-test passes, and 0073 delivered the whole report.**
  - **Boot:** generation 2 mounted (check 0.72 s; `OVERLAY?` shows the 24,927,536-byte plug-in from the overlay and Apple's control file from the System volume). The chain passed its 21 steps, and GPUSERVE returned 0 with `metal=2`. Wi-Fi joined. No panic; backboardd kept pid 57.
  - **`ACCEL?`** (at 1.7 minutes; 160 markers, 86 codes, none lost; 7 clients made, none refused):
    - The user test's summary (SetMetadata on handle 1): `backboard s34 e0 v4/4 t4eddf877 a256/0`. 34 steps, no error, 4 of 4 words right uncached and 4 of 4 write-combined, all 256 selectors admitted. Then `0x6fff`, its overall pass.
    - Turnip's line: `T s0 r0 v1024 c1024 g512/0`. The fill and the compute shader 1,024 of 1,024 words right, the triangle 512 pixels with 0 stray.
    - The bridge's line: `M s0 c0 r0 i0 q141 k3/4 p13/8 F0`. Its self-test passed (`0x65f0`), and so did **every frontend check (`0x66f0`), check 9's function constants included**. QuartzCore's generic counts are unchanged, as expected.
    - Then the scanout stage, as expected: one open of type 0x4148 at 91.8 s, refused, and the line `P0 ee00002c7` (kIOReturnUnsupported). Nothing followed, and no device is published.
    - The bridge's progress, now kept whole: `0x6501`–`0x6506`, `0x650f`, then the frontend's `0x6600`–`0x660b` and `0x660f`, 76.4–83.8 s.
  - **The core:** 20038 of 20038 fences retired, no faults, no recoveries, no verdict. One space is held (the frontend's device, kept by the plug-in).
  - **Timing:** the test ran from 68.9 s to 83.8 s. Turnip's instance and device took 1.8 s and 2.7 s, against 0.1 s and 0.3 s in run 106, while the rest took about as long. Not understood yet; possibly cold reads of Turnip's pages. To watch.
  - **What it means:** our side and the plug-in's whole test pass with Turnip on our core, including the function-constant specialization QuartzCore relies on. The next step is publishing the device to backboardd (step 5b), a GPU step to be asked for.

**Stage 3 step 5b: the device published to backboardd (2026-12-11; owner: "Yes, start 5b").** Built; not yet run.
- **What publishing does in the plug-in** (houji's published path, read as data):
  - In backboardd only (the clients file names no other process), `deviceForPort()` opens the device over Turnip and returns it to Metal's discovery, so CoreAnimation renders with Metal.
  - Before that it sets, in backboardd's own process: `CAEnableDeepFramebuffer`, `CAEnableFramebufferCompression` and `CAEnableIOSurfaceCompression` false, and `CA_DISABLE_FRAMEBUFFER_COMPRESSION=1`. This was already accepted in step 3, and our ADT's sRGB gamut keeps the deep framebuffer off regardless.
  - The shader cache goes in backboardd's `Library/Caches/com.apple.backboardd/m2v` (or the next writable candidate).
  - **Markers:** `0x6800` entered, `0x6801` Turnip found, `0x6Axx` what CoreAnimation will see (bit 1 deep-framebuffer preference set, bit 2 set false, bits 4 and 8 MobileGestalt's deep answer, bit 16 the compression capability, bit 32 not root), `0x681n` which cache directory served, `0x6802` device made, `0x6803` handed back. `0x68f1` means no Turnip and `0x68f2` no device; with `0x68f2` a `PUB no device:` line follows.
  - **Two threads:** a status line every 10 s (`PUB` formats, or `STn` pieces of the counters and the last two refusals), and the telemetry table resent every 6 s as markers (`0xC000|row`, then `0x8000|(a<<7)|b` per two characters, up to 48 rows): about 2,200 opens each time.
    - 0073 keeps the text lines (first 8, last 8). The telemetry fills the code table and the last trail once it starts, 5 s after the device; the first trail and the lines keep the progress. Decoding the table in the kernel is a later option.
  - Failures go out as text lines (`problem …`). No pipeline primer and no cache export: generation 3 has neither file. The exception helper relies on houji's kernel scanning a dying process's heap; ours doesn't, so it stays silent.
- **The kernel side:** unchanged (kernel 104). One process's limits: 256 page-table pages per space (about 500 MB of GPU mappings), 64 submissions in flight, 4 client spaces. Recovery is on (at most 4 per boot, then the GPU is lost for the boot). The swap's wait (0070) gets its first real imports. Only backboardd gets a device; every other process still gets none.
- **Overlay generation 3:** generation 2 plus an empty `NativeAdrenoMetal.publish` (0644, 0 bytes). The same plug-in and Turnip, so owner module 2 is unchanged. 8 entries, manifest 716 B (`ca6b3381…`), stage record `f6dd85ff…`, blob 13,291,265 B (`87101c6f…`). On the phone: `/private/preboot/.hios-gpu-3`. Record `build-records/gpu-overlay-3.json`.
  - **Host test:** 0072's test with generation 3's real files: 591 checks passed. Its three generation-1 assumptions were adapted (the fields and path, 3 children at the root, and 9 as the truncating count); the extra-root-file case now uses another name; and a new check confirms the publish entry and its size 0. Staged, rechecked (`PASS (8 names listed)`) and mounted.
- **Images** (kernel 104, owner module 2; ADTs `build-records/adt-gpu-overlay3.json`):
  - **108a, staging:** `out/kebab-p104g3stage.img` (`4d0910ff…`, 88,788,992 B): 107a's with the generation-3 staging ADT `4cadf918…` and a fresh clock. Records `payload-p104g3stage.json`, `boot-tail-p104g3stage.json`.
  - **108b, published:** `out/kebab-p104g3.img` (`6247a9bb…`): 107b's with the generation-3 ADT `23493100…`. Record `payload-p104g3.json`.
- **Watched in 108b:** backboardd's pid (a crash loop shows as new pids), the markers and lines above, the core's fences, faults and recoveries, and GPUSURF's waits. The console only reads: `ACCEL?` and `OVERLAY?`. The camera's host doesn't answer, so the screen is the owner's to look at.
- **The kill switch:** FASTBOOT from the console, then 107b's image `out/kebab-p104g2.img` (generation 2, not published, still on Preboot), or run 105's (switch 1).
- **Run 108a** (owner: "Yes, run 108a and 108b"; `out/kebab-p104g3stage.img` flashed to boot_b; `logs/p108a.log`, 14:27): **passed**, as in the host test.
  - The compressed SHA-256, the archive and every file's SHA-256 matched.
  - `WRITTEN (0) under /private/preboot/.hios-gpu-3: directories 3 made, 0 there; files 6 written (42206195 bytes)`, then `PASS (8 names listed)`, the durable flush (0/0) and the deliberate panic. FASTBOOT worked from the panic loop.
  - Generations 1 and 2 stay on Preboot as fallbacks.
- **Run 108b** (`out/kebab-p104g3.img`; `logs/p108b.log`, 14:29): **passed. backboardd renders through Metal on our GPU, and the lock screen shows correctly.**
  - **Boot:** generation 3 mounted (check 0.71 s; `OVERLAY?`: all 8 entries from the overlay, `NativeAdrenoMetal.publish` 0 bytes, Apple's control file from the System volume). The chain passed its 21 steps; GPUSERVE result 0, `metal=2`. Wi-Fi joined.
  - **The device:** `0x6800` at 70.9 s, Turnip found (`0x6801`), `0x6A3B`, the cache in `Library/Caches/com.apple.backboardd/m2v` (`0x6814`), device made (`0x6802`) at 74.2 s and handed back (`0x6803`).
    - `0x6A3B` (1+2+8+16+32): the deep-framebuffer preference set and false; MobileGestalt's deep answer present and false; the compression capability dictionary present; not root.
  - **The screen** (the camera, 14:32, `captures/p108b/`, gitignored): the lock screen with its blue wallpaper and the live clock (2:32), unchanged across six frames a second apart.
    - The coloured vertical lines across it are the panel's known hardware fault (the owner's earlier note: also on the fastboot screen), not the GPU's.
  - **CoreAnimation's work** (the plug-in's status line, kept whole by 0073):
    - At 94 s: 6 commits, all completed; 12 render passes, 6 of them full-screen (1125×2436); 17 pipelines; no texture refusals.
    - At 414 s: `c71/0 d71 p67 x114 R394 D2872 F131 M2676 C0 B9`. That is 71 commits with none failed and all completed, 67 pipelines, 394 passes, 2,872 draws, 131 full-screen passes, 9 blits and no compute. Textures: 48 over IOSurfaces, none refused; 8 formats (BGRA8, BGR5A1, R16Uint, R16Float, R32Float, RG32Float, R8, RGBA8).
    - The telemetry's commit rows, partly kept in the last trail: e.g. `K21 t=104.814s rp10 dr41 kpx8568 … ctc=36614us`. The GPU took 25–37 ms from commit to completion.
  - **The one problem kind (114 by 414 s):** `no-copy buffer refused: … Unsupported { feature: HostMemory, needs: NotRepresentable }`. `newBufferWithBytesNoCopy` asks to wrap the caller's memory, and the runtime can't import host memory on our kernel. What CoreAnimation does without those buffers is not known yet; the lock screen looks complete. This is the first gap to look at.
  - **The core:** at 7.5 minutes, 20152 of 20152 fences retired, no faults, no recoveries, nothing lost, no verdict. GPUSURF: 18 swaps waited for the GPU, no timeouts; the longest wait was 49 ms.
  - **The telemetry's cost:** 78,334 opens in 445 s (about 2,200 every 6 s, as predicted), all refused cheaply. They fill the code table (128 codes, 43,294 not kept) and the last trail. The first trail keeps the device's progress, and 0073 keeps the text lines (37 by 445 s).
  - **Health:** backboardd kept pid 57; no panic. `aggregated` opened type 0x21 once, as in run 107b.
  - **What it means:** stage 3's goal is reached. The display server composites with Metal on the A650 through Turnip and our kernel's user client, without patching Apple code. The phone stays up on 108b for the owner to try.
  - **The owner's test (14:38–14:40):** "It's like 0.5fps on the home screen. I tried to enter app library but it freezes for a bit the the screen started flickering when I touch it. Now I cannot scroll it anymore."
  - **What the phone showed** (`ACCEL?` at 14:40):
    - The status line at 644 s: `c187/1 d186 p87 x32156 R841 D10220 F375 M2676 C0 B54`. That is 187 commits, one failed, 186 completed.
    - The last commit was K187 at 558.2 s (14:38:15), ending after 1.7 ms. None followed, so the screen froze.
    - Since then every surface import is refused with `native-metal: surface import refused: no-copy buffer: DeviceLost`. That is 32,156 problems; surfaces `s50/953`, textures `x3295`.
    - **Our side saw nothing:** 20265 of 20265 fences retired, no faults, no recoveries, nothing lost, no verdict. GPUSURF shows 4 timeouts and 5 stuck among 1,384 calls, the longest wait 101 ms. backboardd kept pid 57; no panic.
  - **Why it can't be told yet:** houji's Turnip backend (`tu_knl_darwin.cc`, read as data) declares the device lost on any reply of ours other than success, `kIOReturnTimeout` or `kIOReturnBusy`.
    - Places that do this: a fence wait, a submit, the deferred CPU unmap, the lease release, BoFree, BoMap cleanup and the status check (a change in its `faults`). Also a job not retired 5 s after the ring was full.
    - Our core doesn't record what it refused. The runtime's reason goes to the telemetry table (`ERR0`–`ERR2`, `W`, `P0`), and we kept only a few dozen of its markers.
    - A suspect, not proved: since 0069, a fence wait that the caller's abort ends returns `kIOReturnAborted`, and this backend has no retry for it.
  - **The slowness** can't be told either: the table's `V`, `T`, `G`, `GPU`, `API` and `J` rows say where the time goes (pipeline making and the cache, commit to completion, the GPU's span, the waits).
- **0074 (`tools/patch-kebab-gpu-telemetry.py`): the telemetry table and the user client's refusals in `ACCEL?`.** Read only; no GPU access added.
  - **The table:** the plug-in's markers `0xc000|row` and `0x8000|(a<<7)|b` are decoded into the table instead of the code table and the trails. One table is kept being built and the last finished one. Row 0, a lower row or another process's row starts a new table; the one being built is finished if it began at row 0, otherwise dropped. Rows past 47 (e.g. a kern_return half `0xe000`) and pairs without a row of the same process stay ordinary markers. Rows over 90 characters are cut; non-printable characters become `?`.
  - **The refusals:** `AGXDeviceUserClient` records each refusal it returns, per method (the tunnel's or the selector) and result, with count, first pid and first/last time, the first 16 kinds kept. `clientMemoryForType()`'s refusal is method 0x100. Timeouts are only counted. The boot self-tests' deliberate refusals don't pass through this client.
  - **`ACCEL?` adds:** `refusals; …`, one `refusal; method= result= …` per kind, `table; marks= stray= cut= tables= dropped=`, then the finished table's rows (`row N: …`) and the building table's header.
  - **Host test** (`t74/rec`): houji's encoder reproduced; 42 checks. Two tables, finishing at the next row 0; strays (no table, `0xe000` after `0x4f01`, another process's pair, row 48); another process's table; a table from the middle dropped; a row going back; the 90-character cut and `?`; all 48 rows; 0073's lines interleaved; the refusals with timeouts, a full table and a kept kind counting on. 0073's test passes unchanged on the new header. The recorder is 17,136 bytes.
  - **Kernel 105** (`rebuild.sh 105`, 805 ath11k symbols; no new warnings in the three files). Unmuted prelink `1fea9833…`.
- **Run 109's image:** `out/kebab-p105g3.img` (`b52a4941…`). It is 108b's with kernel 105: the same generation-3 ADT, owner module 2 and arguments. Record `payload-p105g3.json`.
  - **The plan:** boot, read `ACCEL?` on the home screen; the owner opens the App Library as before; `ACCEL?` again after the freeze. Then the table and the refusal records say where frames go and what failed.
- **Run 109** (owner: "Yes, run 109"; `out/kebab-p105g3.img`; `logs/p109.log`, 14:53): **0074 works, and it caught the failure.**
  - **Boot:** generation 3 mounted, the chain passed its 21 steps, backboardd (pid 57) made its device. The table came whole (6 tables by 113 s, no strays, nothing cut). The code table now holds only the 6 progress codes. No panic.
  - **On the lock screen** (the finished table at 107 s):
    - The GPU took 16 ms a commit on average, 33 ms at most (`GPU timestamp-span`); 24 ms from commit to completion. That is 10 render passes, about 8.5 Mpx a commit.
    - Pipeline making took 3.4 s for 50 pipelines, the slowest 1.17 s (`T pipeline`); `V vkpipe` 1.18 s, the slowest 0.49 s. The shader cache hit 49 times and missed 52: the first boot with it empty.
    - `TU mode=sysmem flags=sysmem,nocb`.
    - One refusal kind: `BoImport` (method 16), `kIOReturnError`, 15 times. The runtime's warning: `BoImport failed: 0xe00002bc (VK_ERROR_INVALID_EXTERNAL_HANDLE)`. These are the no-copy buffers, refused cleanly; not the failure.
  - **The owner's test:** "I swiped up on the lock screen and it freezes after moving like 20px".
  - **What the refusal records show:**
    - At 176.109 s a `BoMap` (method 3) was refused with `kIOReturnBadArgument`.
    - At 176.110 s a fence wait (method 6) came back `kIOReturnAborted`: backboardd 57 was dying.
    - A new backboardd (pid 312, a new exec) sent the plug-in's lines from 186.9 s and opened its device (clients 4, made 4).
    - Our core saw no fault, no recovery, nothing lost.
  - **The cause:** the two sides' rules about when a freed GPU address can be used again differ.
    - houji's Turnip (`tu_knl_darwin.cc`, read as data) keeps a finished object until every job submitted before it has retired, then calls `BoFree`. On success it gives the address back to its allocator at once (`darwin_free_iova`), and the next object may be mapped there.
    - Our decoder hands a freed object to the core with the connection's newest fence (`KGDRelease`). The core clears its entries only once that fence retires (`KUCReap`). During an animation there is always newer work in flight, so the next map over the address finds a leaf in use: `EEXIST`, which is `kIOReturnBadArgument`.
    - Turnip's map failure frees the object and returns out-of-device-memory. backboardd died with it here; in run 108b the device was lost instead (likely the same start).
    - The boot self-test relies on the deferred free: GPUCLIENT's step 15 frees an object while a job that reads it still runs. So the fix belongs in the map, not the free.
  - **The relaunched backboardd (312):** its pipelines came from the cache, 39 of them in 41 ms in total, the slowest 2 ms. The GPU took 10 ms a commit on average (29 ms at most). The first boot's compile stalls are mostly a one-time cost.
- **0075 (`tools/patch-kebab-gpu-iova-reuse.py`): a freed address can be mapped again at once.**
  - `KUCMapOp` first reaps what has retired. If released objects of the same space still hold part of the range, it waits for the newest of their fences (`KUCDrainSeq`, under `kuc_lock` as `KUCRoom` waits for ring space), reaps, checks the engine's verdict and the space again, and maps.
  - Still held after that is `EEXIST` as before. A live object's range is refused as before, without a wait.
  - GPUSERVE's report adds `map_waits`, `map_held` and `map_wait_us_max`.
  - **Host tests** (`t75/host`):
    - `test_reuse`, 6 cases on the GPU model: reuse while a newer job is held (waits 40 ms, then maps the new pages); a live object refused at once; a free after retirement mapped at once; part of a range; another space's freed object (no wait), then that space's own reuse (waits); the GPU lost (refused at once, no hang).
    - **Built against the tree before 0075, case 1 fails exactly as on the phone:** `map r=0xe00002c2` at once, the freed object still held.
    - The serve, surface and reset tests (GPUCLIENT's script with step 15 among them) pass unchanged.
  - **Kernel 106** (`rebuild.sh 106`; no new warnings in the two files). Unmuted prelink `dbd1222b…`.
- **Run 110's image:** `out/kebab-p106g3.img` (`601b07a7…`): 109's with kernel 106. Record `payload-p106g3.json`. The shader cache from runs 108b and 109 stays in backboardd's `Library/Caches`.
  - **The plan:** the owner swipes up, uses the home screen and opens the App Library. `ACCEL?` every 30 s: the refusals, `map_waits` and the table's timings.
- **Run 110** (owner: "Yes, run 110"; `out/kebab-p106g3.img`; `logs/p110.log`, 15:18): **0075 works; the next limit showed.**
  - **Boot:** generation 3 mounted, the chain passed its 21 steps, backboardd (57) made its device at 73 s. Pipelines came from the cache at first: 17 in 392 ms, the slowest 57 ms.
  - **0075:** five maps waited for released objects, none was still held after (`map_waits=5 map_held=0`). There were no more `BoMap` bad-argument refusals: the swipe-up went through. (The longest wait was lost: the console interleaves GPUSERVE's line with GPUSURF's.)
  - **The owner:** "It's when I scroll down the nitification panel".
  - **What failed:** at 127.3 s four `BoMap` refusals with `kIOReturnNoResources` (ENOSPC). backboardd 57 died and was relaunched (pid 301, its device open at 134 s).
    - For a map, ENOSPC can only mean the space's table pages ran out. A space had 64 chunks of 16 KiB, 256 table pages: 3 for the kernel's block, 1 second-level table, 252 third-level tables of 2 MiB each. That is about 500 MiB of the 2,032 MiB window the decoder gives the runtime.
    - Table pages are never given back while a space lives, so the limit is on the highest addresses ever used. Turnip allocates lowest-first (`util_vma_heap`, `alloc_high` false), but freed holes are not always the right size, and the panel's surfaces are large.
    - What was really mapped at the time is not known: the plug-in's `J surface cache` row counts flushes (316 MB flushed by 114.6 s), not what is mapped; 3 of 6 surface imports were still live at 114.6 s.
  - **backboardd 301 afterwards:** the GPU 17 ms a commit on average (50 ms at most), commit-to-complete 23 ms; pipelines 50 in 421 ms, the slowest 136 ms. No fault, no recovery. `BoImport` of no-copy buffers still refused cleanly (270 by 457 s).
  - backboardd 57's first table (114.6 s) had one pipeline of 4,015 ms: a shader the cache had not seen.
- **0076 (`tools/patch-kebab-gpu-table-cover.py`): a space's tables cover the whole window.**
  - `KUC_CHUNKS` is computed from the window: 3 + 2 + 1,016 = 1,021 table pages, 256 chunks (checked by a `static_assert`). Still made only as needed: at most about 4 MiB a space.
  - With up to 256 chunks, the lookup's search of them costs: on the host model a 2 MiB map at the top of a full window took 800 µs, against 23 µs low. `KUCLeaf` now tries the last table it found at each level first: 15 µs at the top, 13 µs low. Every caller holds `kuc_lock`; the space's memset at open and close clears the hint.
  - GPUSERVE's report adds `tables_peak`, `leaves` (4 KiB pages mapped now in all spaces) and `leaves_peak`.
  - **Host tests** (`t76/host`):
    - `test_cover`: one page in each of the window's 1,016 blocks: all mapped, 1,021 table pages; the GPU writes through the first and the last block's tables with no fault; the leaves counted back to the start after the frees; a new space after a close makes its tables again.
    - **Built against the tree before 0076, the 253rd block fails with `0xe00002be`, the phone's code.**
    - `test_reuse` (0075), serve, surface and reset (GPUCLIENT's script) pass unchanged.
  - **Kernel 107** (`rebuild.sh 107`; no new warnings in the two files). Unmuted prelink `b6b7b4a7…`.
- **Run 111's image:** `out/kebab-p107g3.img` (`c4b37535…`): 110's with kernel 107. Record `payload-p107g3.json`.
  - **The plan:** the owner swipes up, scrolls the notification panel, uses the home screen and the App Library. `ACCEL?` every 30 s: the refusals, `tables_peak` and `leaves` against what the runtime does.
- **Run 111** (owner: "Yes, run 111"; `out/kebab-p107g3.img`; `logs/p111.log`, 15:29): **0076 works; no crash; the screen flickers.**
  - **Boot:** generation 3 mounted, 21 steps passed, backboardd (57) made its device at 70 s.
  - **0076:** backboardd 57 kept its process through the whole test: no refusal of a map, no fault, no recovery; 3,479 commits in 474 s. The only refusals are the no-copy `BoImport`s (762, cleanly).
  - **Not seen:** 0075's longest wait and 0076's `tables_peak` and `leaves`. The kernel's printf cuts a line at 255 bytes, and they were at the end of GPUSERVE's report line.
  - **The owner:** "Now the colors looks right. App library, home search icon, notification panel. But there are casual flickering when I scroll between home screen and app library/widget page."
  - **What the pictures show** (camera clip `captures/p111/clip1.mp4`; the owner's own 27 s video from 15:37:54, kept on the owner's machine):
    - On the widget page, one frame showed the home screen instead, and the next a mix of the two.
    - Moving between pages, single frames of the wallpaper alone, with no icons or widgets. While the owner scrolled the App Library, the wallpaper alone for about 2.5 s.
  - **The cause: the swap copied surfaces the GPU had not finished.**
    - The swap's wait (0070) had 100 ms a vsync tick, and the copy goes ahead whatever it returns. The GPU took 27 ms a commit on average (138 ms at most); commits queued, and commit-to-complete took 60 ms on average, 827 ms at most. The wait is for the process's newest submission, so the queue behind the frame counts too.
    - `GPUSURF` over the run: 3,447 calls, 233 timeouts (the longest wait 101.7 ms), 245 stuck (no wait after a timeout), 26 without the core's lock. In the 60 s around the owner's video: 50 timeouts, 38 stuck, 6 without the lock. The idle intervals had none.
    - The GPU draws the wallpaper's pass first and the icons and materials after, so a copy in between shows the wallpaper alone; a copy before the frame's first pass shows the frame drawn into that buffer before.
    - houji's runtime can report a command buffer scheduled while its batch is held in a group (`schedule_held`), but a batch naming a wrapped image takes the group to the kernel in its own call. So the kernel knows the frame's last work by the time the swap comes, and a longer wait is enough. A snapshot of the fence at swap time would not be: the held batches before it may not be in the kernel yet.
  - **Speed:** about 10 swaps a second shown while the owner moved (300 to 540 calls each 30 s). The GPU is the limit: 27 ms a commit in sysmem mode. Pipelines: 126 in 5.2 s, the slowest 800 ms; the cache hit 82 times and missed 149, and wrote 23.
- **0077 (`tools/patch-kebab-gpu-swap-wait.py`): a swap copies a surface only once the GPU has finished it.**
  - `KEBAB_FB_GPU_WAIT_MS` is 1 s, not 100 ms. A hang still ends the wait at once (the engine's verdict, ENXIO), and after a wait that ran out the next ones do not wait while no fence retires. The vsync tick copies the queued swaps outside the swap queue's lock, so a longer wait does not hold it.
  - While the GPU is behind, the display shows the last finished frame for longer instead of an unfinished one, and CoreAnimation is told of fewer vsyncs.
  - GPUSERVE's report ends at `reason`; `KEBAB GPUSERVE: maps; waits= held= wait_us_max= tables_peak= leaves= leaves_peak=` is a line of its own (88 bytes in the host test; the report line 219).
  - **Host tests** (`t77/host`): serve, surface and reset pass. The framebuffer file is not in the host model; its change is the constant and the comment.
  - **Kernel 108** (`rebuild.sh 108`; the framebuffer file's warnings are a subset of kernel 100's, its last compile). Unmuted prelink `07867d5e…`.
- **Run 112's image:** `out/kebab-p108g3.img` (`80a48e2f…`): 111's with kernel 108. Record `payload-p108g3.json`.
  - **The plan:** the owner moves between the home screen, the widget page and the App Library as in the video. `ACCEL?` every 30 s: `GPUSURF`'s timeouts and stuck should stay at 0, and the maps line shows `tables_peak` and `leaves`.
  - **Next, for speed (not started):** the GPU's clock and bus votes. Run 111's 27 ms a commit for the home screen is slow for an A650; what level the GMU runs the GPU and the DDR at is not yet known. Changing it is a new kind of hardware write: to be asked first.
- **Run 112** (owner: "Yes, run 112"; `out/kebab-p108g3.img`; `logs/p112.log`, 15:45): **0077 works: no frame copied unfinished. Two issues left.**
  - **0077:** `GPUSURF` 1,567 calls, 1,109 waits, 0 timeouts, 0 stuck, 0 without the lock; the longest wait 296 ms. No panic, no fault, backboardd 57 throughout.
  - **The maps line works** (0076's counts): on the lock screen 260 MiB mapped and 170 table pages; with use 524, 636, 938, 1,140 MiB, the peak 1,204 MiB and 633 table pages; idle after, 1,041 MiB. So run 110's limit of 256 table pages was real use, not spread addresses. It levels off when idle and gave some back: most likely CoreAnimation's caches. To watch: the window is 2,032 MiB. 0075's map waits: 30, none held, the longest 208 ms.
  - **The owner:** "The only easily visible issue I see for now is this. And the FPS is still low, like lower than CPU render". The video (15:49:27, kept on the owner's machine): pulling the cover sheet down over the home screen, the sheet is black while it moves; its buttons are drawn, the home screen under it is right, and once down the lock screen's wallpaper and clock are right.
  - **The black sheet, most likely:** the runtime's imports that fail. `BoImport` is refused with `kIOReturnError` (478 by 225 s), and the plug-in refuses no-copy buffers it cannot import (`no-copy buffer refused`). `kIOReturnError` is `EFAULT` from `KUCMemImport`; `KG_PA_LIMIT` is 64 GiB, so it is `prepare(kIODirectionInOut)` failing. Read-only memory (a file mapped read-only, an image's data) cannot be wired for writing. To confirm with a count of the reason before changing anything.
  - **Speed:** about 10 swaps a second while moving. Commit 1638, one render pass with 2 draws over 2.68 Mpx, took the GPU 18.6 ms: about 140 Mpx/s, some 1.6 GB/s if it reads a full-screen texture and writes the screen. An A650 should be 20 to 50 times faster.
    - The GMU's tables (`KebabGmuHfiInitTables.h`, sent at boot): the performance table has one GPU level, 305 MHz (`0x4a768` kHz; the chip goes to 587 MHz), and the GMU's 200 MHz. The bandwidth table has 3 levels besides off (DDR, shared NoC and the ACV bit); the start vote (`GX_BW_PERF_VOTE`) asks GPU level 1 and bandwidth level 3.
    - The clock explains about 2x. The rest is the memory path: the DDR votes the CPUs make keep DDR near 1,353 MHz (run notes above), so the suspects are the GPU's own path: the SMMU's walks with 4 KiB pages and no prefetch (Qualcomm's drivers set the GPU context bank's ACTLR for prefetch), or GPU bus and cache settings.
    - Finding which needs GPU measurements on the phone (a timed copy over a small and a large buffer, the GPU's cycle counter), and the fixes are new kinds of hardware writes (more GMU performance levels, which set the GPU's rail voltage through RPMh; the SMMU's ACTLR). Both to be asked first.
  - The owner, asked whether to measure first: "Yes, measure it".
- **0078 (`tools/patch-kebab-gpu-speed.py`): console `GPUSPEED`, and why imports fail.**
  - **`GPUSPEED`** (command 129, a GPU command on the console's GPU thread like `GPUSURF`, refused while the boot chain runs). A client through `AGXDeviceUserClient` with the kernel as the task. It writes no GPU register; its command buffers read registers and copy memory, as Turnip's do.
    - **The clock:** `RBBM_PERFCTR_CP_0` (the CP's init list sets `RBBM_PERFCTR_CNTL` 1 and `CP_PERFCTR_CP_SEL_0` 0, `PERF_CP_ALWAYS_COUNT`: every CP cycle) against `CP_ALWAYS_ON_COUNTER` (19.2 MHz), read by `CP_REG_TO_MEM` (64-bit) at each pass's start and end. `CP_PROTECT` lets a command buffer read all four registers (0x400 and 0x980 are protected from writes only; 0x500 and 0x8d0 not at all).
    - **Copies:** a pass is 64 `CP_MEMCPY` of 16 KiB (1 MiB), then `CP_WAIT_MEM_WRITES`. Three hot passes (one 16 KiB pair, past the cold range, so 8 GPU pages that stay in the SMMU's TLB), four cold (a new 1 MiB pair each: 512 pages never touched), one hot again. Each pass is its own submission, waited for. The cold passes run only after hot ones under 50 ms (by the GPU's clock or the CPU's), so they stay far inside the watchdog's 500 ms.
    - **Round trips:** an empty submission (one `CP_MEM_WRITE`) from the call to its fence, 16 back to back and 8 each after 100 ms idle. Every word is checked.
    - Prints `KEBAB GPUSPEED: trips;` (min, median and max µs, and `landed`), `clock;` (`cntl`, `sel`, the first pass's cycles and ticks, kHz a pass), `copy;` (µs and MB/s a pass), `walls;` (the CPU's µs a pass, `skipped`) and `end;`.
  - **Imports:** `KUCMemImport` counts a missing descriptor, a failed `prepare(kIODirectionInOut)` with its last `IOReturn`, and of those the ones whose pages prepare for the device's reads alone (read-only memory; that prepare is completed at once and the import still fails), and a page out of reach. `KUCImportOp` counts failures before the pages with their last errno. `ACCEL?` prints `KEBAB GPUSERVE: imports; early= early_errno= nodesc= unprepared= prepare_rc= readonly= badpa=` after the maps line. No change in what an import does.
  - **Host test** (`t78/host/test_speed.cpp`): the model's CP now runs `CP_REG_TO_MEM`, `CP_MEMCPY` and `CP_WAIT_MEM_WRITES`, with `CP_PROTECT` taken from the init list. The passes copy what they say, read only readable registers, and give back the model's clock at 305, 19.2 and 587 MHz; the cold passes walk their 512 pages. It caught a pass being 409 words, not 401 (the kernel's buffer would have overflowed). Serve, surface, reset, reuse and cover pass on the changed model.
  - **Kernel 109** (`rebuild.sh 109`; `ATH11K_SYMBOLS=805`). `kebab_usb.c`'s warnings are kernel 98's, kind for kind and count for count; the other touched files' are kernel 108's; `KebabNativeA650Speed.h` has none. Unmuted prelink `f8318e6a…`.
- **Run 113's image:** `out/kebab-p109g3.img` (`a0eab57c…`): 112's with kernel 109 (the same kernel arguments, ADT and trust cache). Record `payload-p109g3.json`.
  - **The plan:** boot to the home screen and leave the phone untouched. Then `GPUSPEED` once (about 3 s; the GPU command asked for), then `ACCEL?` for the imports line. Then the owner pulls the cover sheet down a few times, and `ACCEL?` again: the counts should grow with the black sheet.
  - **What it decides:** a clock well below 305 MHz points at the GMU's level; about 305 MHz makes more GMU levels a 2x at most. Cold passes much slower than hot ones point at the SMMU's walks (ACTLR prefetch, larger pages). Long idle round trips point at the GPU's power-up. Each fix is still asked for first.
- **Run 113** (owner: "Yes, run 113"; `out/kebab-p109g3.img`; `logs/p113.log`): **the GPU runs at 305 MHz, the SMMU's walks cost the CP nothing measurable, and every refused import is read-only memory.** No panic, no fault, backboardd 57 throughout; the GPU boot chain passed 21 steps.
  - **`GPUSPEED`** (60 s after backboardd opened, the phone untouched): `result=0`, 8 passes, no fault, the space back (1, 1).
    - **Clock:** 304,995 to 305,008 kHz in every pass (`cntl=0x1 sel=0`; a hot pass 608,475 cycles over 38,304 ticks). The GMU runs the GPU at the level we send. The chip's 587 MHz would give 1.9x at most.
    - **Copies:** hot 525 to 527 MB/s (1,986 to 1,995 µs a 1 MiB pass), cold 564 to 569 MB/s (1,840 to 1,857 µs), hot again 535. The cold passes, each 512 pages the GPU had not touched, were no slower: the walks cost the CP nothing measurable (the hot passes copy over the same 16 KiB back to back and likely wait on their own writes). `CP_MEMCPY` itself is slow, 2.3 cycles a dword, so it says nothing about what the render units can reach.
    - **Round trips:** back to back 78, 82 and 698 µs (min, median, max); after 100 ms idle 213, 235 and 350 µs. All 24 words landed. Submitting costs nothing next to an 18.6 ms frame.
    - **So:** neither the clock (beyond 1.9x), the SMMU nor the submission path explains run 112's 140 Mpx/s. The time is in the rendering itself. Finding where needs the render units measured while backboardd draws (the GPU's performance counters: busy, shader, texture, cache and bus counts), which means writing their select registers: a new kind of GPU write, to be asked first.
  - **Imports:** after boot, 9 refused, all `unprepared` with `prepare_rc=0x2` (`KERN_PROTECTION_FAILURE`) and all `readonly` (the same pages prepare for the device's reads). After the owner pulled the cover sheet down about 5 times: 96, every one read-only, matching the 96 `BoImport` refusals (method 16, `kIOReturnError`, from 81 s to 191 s). No other kind of failure.
    - **So the black sheet is read-only memory** (most likely image data mapped read-only) that the plug-in cannot import.
    - **The fix, not started:** import such memory for the GPU's reads only (prepare for `kIODirectionOut`) and map it read-only even when the map asks for writing. houji's Turnip maps every host import read-write (`tu_knl_darwin.cc`, `permissions = 3u`). The GPU must never write memory its process cannot write; a GPU write there would fault instead. Software only, in our kernel; to be asked first as decided.
  - **The rest:** `GPUSURF` 431 calls, 317 waits, 0 timeouts, 0 stuck, the longest wait 175 ms. Maps: 3 waits, none held, the longest 125 ms; 486 table pages at most, 899 MiB mapped at most.
  - **A lead for speed (CPU side):** every submission cleans and invalidates every mapped import's pages (0065), writable or not: `flushes` went from 747 to 46,817 between the two reports. With several full-screen surfaces imported, that is tens of MiB of cache maintenance per submission under the core's lock. Not measured yet.
  - The owner: "Yes, build 0079".
- **0079 (`tools/patch-kebab-gpu-readonly-import.py`): memory a process may only read is imported for the GPU's reads.**
  - `KUCMemImport`: when `prepare(kIODirectionInOut)` fails and `prepare(kIODirectionOut)` works, the import is kept, marked `read_only`; `KUCMemFree` completes it the same way. Memory that prepares for neither is refused as before.
  - `KUCMapOp`: a map of a read-only import asking for writing is made read-only (the leaf's AP bit) and counted. Turnip maps every host import read-write, and the GPU must never write memory its process cannot write; a GPU write there faults.
  - Nothing else changes for such an object: its pages are cleaned before each submission like every mapped import's; as an import not mapped writable it is never counted as written, so the swap's wait, the flushes after waits and the flush at free pass it by.
  - `ACCEL?`'s imports line: `readonly` now counts the read-only imports kept, and `ro_maps=` the maps made read-only.
  - **Host test** (`t79/host/test_ro.cpp`; the model's import takes memory marked read-only or unpreparable): a read-only import is kept and every leaf read-only after Turnip's read-write map; a normal import still maps writable; unpreparable memory is refused with `kIOReturnError`; what the CPU wrote after the import reaches the GPU (a `CP_MEMCPY` from it); it is never counted as written; freed without a flush. Speed, serve, surface, reset, reuse and cover pass.
  - **Kernel 110** (`rebuild.sh 110`; `ATH11K_SYMBOLS=805`; the touched files' warnings are kernel 109's). Unmuted prelink `32393176…`.
- **Run 114's image:** `out/kebab-p110g3.img` (`63022c1c…`): 113's with kernel 110. Record `payload-p110g3.json`.
  - **The plan:** the owner pulls the cover sheet down over the home screen as in run 112's video. It should no longer be black. `ACCEL?` after: `readonly` and `ro_maps` grow, `BoImport` refusals stay at 0, and no GPU fault.
- **Run 114** (owner: "Yes, run 114"; `out/kebab-p110g3.img`; `logs/p114.log`): **0079 deadlocks backboardd. The owner: "Still black, and it freezes now".**
  - **The kernel's side looked right:** 136 read-only imports kept, 136 maps made read-only, no `BoImport` refusal, no GPU fault or recovery, every submission retired.
  - **But backboardd stopped:** 20,034 submissions by 53 s, 20,169 by 398 s and still 20,169 at 437 s; `GPUSURF` calls stuck at 109. The GPU had nothing to do.
  - **`BBOARD?`** (the read-only thread report): of backboardd's 23 threads, one (1520) waits uninterruptibly in the kernel; the rest are idle. Its frames, symbolized against kernel 110: `mach_vm_deallocate` → `vm_map_remove_guard` → `vm_object_deallocate` → `vnode_pager_last_unmap` → `vnode_put` → `vnode_reclaim_internal` → `vclean` → `ubc_destroy_named` → `vm_object_destroy` → `vm_object_paging_wait` (`lck_rw_sleep`).
  - **The cause:** backboardd unmapped the last mapping of a file whose vnode was being reclaimed (most likely a deleted or temporary file holding image data). Destroying the file's VM object waits for its paging activity to end. A read-only import's prepared memory descriptor holds an I/O UPL on those pages, which counts as paging activity, and only freeing the import ends it. The import is freed by backboardd itself, which is the thread now waiting: a deadlock. 0078 never held such a prepare past the import call, so run 113 had no freeze.
  - **So pinning file pages for as long as an import lives is not safe.** The fix: copy memory a process may only read instead of pinning it. Prepare it for the device's reads, copy its bytes into memory of the core's own, complete at once, and map the copy read-only. The GPU reads a snapshot taken at import, which the process cannot change through its own mapping. No file page stays wired. To be asked first. The phone is left frozen on run 114 until then.
  - **Then the watchdog:** `panic(cpu 3 …): userspace watchdog timeout: no successful checkins from SpringBoard in 180 seconds`, the deadlock's consequence. The kernel held at its panic loop (FASTBOOT/REBOOT), so it did not boot run 114 again.
  - The owner: "Yes, build 0080".
- **0080 (`tools/patch-kebab-gpu-readonly-copy.py`): memory a process may only read is copied at the import, not kept pinned.**
  - `KUCMemImport`: when `prepare(kIODirectionInOut)` fails, `KUCMemCopyIn` takes over. It allocates memory of the core's own first (`KUCMemWire`, `KUCMemAlloc` without the zeroing), then prepares the task's pages for the device's reads, copies the object's bytes (`readBytes`, through the kernel's cacheable view of the pages, so it sees what the CPU last wrote), and completes the task's descriptor at once. The core then zeroes the copy's tail, cleans the copy to the point of coherency and releases the task's descriptor. No page of the task's stays wired past the import call.
  - **The copy:** still an import (no CPU map of it) and read-only (every map read-only, 0079). It is no longer cleaned before each submission: no CPU writes it once made. It is freed as an allocation is.
  - **Refused as before:** memory that does not prepare for the device's reads, or a copy without memory or short.
  - **The GPU reads a snapshot taken at the import.** The process cannot change memory it may only read through its own mapping. Another process writing a shared mapping of it could, and the GPU would not see that change. If some layer stops updating in run 115, that is the first suspect.
  - `ACCEL?`'s imports line: `readonly` now counts the copies made, `ro_failed` the read-only imports refused, `ro_kib` the KiB copied, `ro_us_max` the longest import of one (allocation, prepare, copy, clean).
  - **Still possible:** a writable import holds its pages wired for its life, as before 0079. A process unmapping a deleted file's last mapping while such an import lives would deadlock the same way. Not seen in any run: the writable imports so far are surfaces.
  - **Host test** (`t80/host/test_ro.cpp`; the model's import copies memory marked read-only):
    - a read-only import is a copy of the core's own: none of the caller's pages kept, its bytes the caller's, every leaf read-only and pointing at the copy;
    - an object starting 4 KiB into a page is copied from its own first byte;
    - the GPU reads the bytes as they were at the import, not the CPU's later change;
    - the submission and the wait flush only the writable import. With the copy flushed again, the test fails (checked);
    - never counted as written; freed without a flush; a normal import still the caller's pages, writable;
    - unpreparable memory and a copy without memory are both refused, counted, with nothing left.
    - Speed, serve, surface, reset, reuse and cover pass.
  - **Kernel 111** (`rebuild.sh 111`; `ATH11K_SYMBOLS=805`; the GPU files' warnings are kernel 110's). Unmuted prelink `fd065af1…`.
- **Run 115's image:** `out/kebab-p111g3.img` (`25db8098…`): 114's with kernel 111. Record `payload-p111g3.json`; kernel arguments, ADT and trust cache are 114's.
  - **The plan:** the owner pulls the cover sheet down over the home screen as in run 112's video and uses the phone a little. It should not freeze, and the sheet should no longer be black. `ACCEL?` after: `readonly` and `ro_kib` grow, `ro_failed` 0, `BoImport` refusals 0, no GPU fault. `ro_us_max` says what a copy costs.
- **Run 115** (owner: "Yes, run 115"; `out/kebab-p111g3.img`; `logs/p115.log`): **no freeze, but the owner: "Still black".**
  - **The copies work:** at 124 s, 165 read-only imports copied (`ro_failed=0`, `BoImport` refusals 0), 140,768 KiB in all (853 KiB on average), every map read-only. No GPU fault, recovery or panic. `BBOARD?`: no backboardd thread waits uninterruptibly (run 114's had).
  - **One copy took 353 ms** (`ro_us_max=353132`; the first two took at most 127 µs). That is under the core's lock, so the GPU's queue waited as long. Most likely the prepare paged a file in from storage; the counter does not split the phases.
  - **Flushes:** 346 submissions between 54 s and 124 s, 55,493 flushes: about 160 writable imports cleaned per submission. The copies are not among them.
  - **So the refused imports were not the black sheet's cause,** or not its only one. What run 113 showed is that the refusals came with the sheet; it never showed that they made it black. What the 165 read-only imports are is not known: a file's pages (run 114's deadlock was one), or memory another process writes and backboardd only reads. If the latter, a copy taken at the import can be blank and stay so (the snapshot risk above), and 0079's pinned imports would have been black for another reason.
  - **The next diagnostic (to be asked):** for each read-only import, what backs it in backboardd's map: the region's user tag, whether a file backs it, its share mode, the most it may ever be mapped as, and whether the copy came out all zeros (by 4 KiB page). The copy's phases are timed apart. Read-only kernel queries of backboardd's map; nothing printed but counts per kind.
  - The owner: "Yes, build 0081".
- **0081 (`tools/patch-kebab-gpu-readonly-kinds.py`): what backs the read-only imports, and whether their copies are blank.** A diagnostic; nothing else changes.
  - **The kind:** for each read-only import copied, the region holding its first byte in the task's map, by `mach_vm_region_recurse` with the short info. The short query walks no pages: it read-locks the map and briefly takes the top object's lock, as `prepare` already does under the core's lock. A kind is the region's user tag (`VM_MEMORY_*`, the allocator's kind), whether a pager outside the VM backs it (a file), its share mode, its protection and maximum protection, and its depth in submaps.
  - **What is counted:**
    - up to 8 kinds told apart; the rest as `other`, a failed query as `unknown`, an object past its region's end as `spans`;
    - per kind: imports, KiB, 4 KiB pages, pages all zeros, copies all zeros (`blank`), and `again` (an address and size among the last 32 read-only imports: the same memory imported anew);
    - the copy's phases timed apart (allocation, prepare, copy), and a copy's life from its import to its free.
  - Nothing printed but counts and kinds, no address. `ACCEL?` adds a `ro;` line and one `ro kind N;` line per kind.
  - **Host test** (`t81/host/test_ro.cpp`; the model's tasks have regions):
    - two kinds told apart; refused imports not counted;
    - a blank copy, and one with a zero page;
    - the same memory imported again;
    - an object past its region's end, and one in no region;
    - eight kinds, then `other`;
    - a copy's life (30 ms);
    - the report's lines under 255 bytes.
    - 0080's checks, speed, serve, surface, reset, reuse and cover pass.
  - **Kernel 112** (`rebuild.sh 112`; `ATH11K_SYMBOLS=805`; the GPU files' warnings are kernel 111's; `mach_vm_region_recurse` and `get_task_map` link). Unmuted prelink `aa44d2d7…`.
- **Run 116's image:** `out/kebab-p112g3.img` (`2cd7b1a9…`): 115's with kernel 112. Record `payload-p112g3.json`; kernel arguments, ADT and trust cache are 115's.
  - **The plan:** the owner pulls the cover sheet down a few times as before, then `ACCEL?`.
  - **How to read the result:**
    - **Mostly files** (`file=1`, copies not blank): the sheet's black comes from elsewhere, most likely the blur behind it.
    - **Shared memory** (`share` 4 or 5, a write-capable maximum protection) **with blank copies:** the snapshot is the black, and the copy must follow the writer.
    - `again` and the lifetimes say whether backboardd re-imports the same memory (a snapshot then stays fresh) or keeps one import for long.
- **Run 116** (owner: "Yes, run 116", then "Done" after the cover-sheet pulls; `out/kebab-p112g3.img`; `logs/p116.log`): **the black is the snapshot.**
  - **At 95 s:** 60 read-only imports, all copied, all freed since. No `BoImport` refusal, no fault, no panic. 5 kinds, all user tag 51 (`VM_MEMORY_LAYERKIT`, Core Animation), all read-only with read-only maximum protection, none in a submap:

    | kind | file | share mode | imports | KiB | 4 KiB pages | zero pages | blank copies | again |
    |---|---|---|---|---|---|---|---|---|
    | 0 | no | 7 shared aliased | 1 | 192 | 48 | 2 | 0 | 0 |
    | 1 | no | 5 true shared | 23 | 58,272 | 14,568 | **14,421** | **10** | 2 |
    | 2 | yes | 4 shared | 3 | 8,064 | 2,016 | 3 | 0 | 0 |
    | 3 | yes | 7 shared aliased | 2 | 192 | 48 | 2 | 0 | 0 |
    | 4 | yes | 5 true shared | 31 | 3,056 | 764 | 49 | 0 | 0 |

  - **Kind 1 is the cover sheet's black.** It is most of the bytes (58 of 70 MiB) and is Core Animation memory shared with another process (true shared, not a file), which backboardd may only read. Its copies were 99 % zero pages at the import, 10 of 23 entirely blank. Most likely another process (SpringBoard) draws into that memory after backboardd imports it, and the snapshot keeps the zeros. A copy lived 14.8 s on average, 20.7 s at most; the same memory was imported again only twice. So the GPU drew zeros, transparent black, for as long as each import lived.
  - **The file-backed kinds (2–4) had their content** (few zero pages). For those a snapshot is right, and copying is what avoids run 114's deadlock.
  - **Phases:** allocation 2.2 ms at most, copy 3.4 ms at most, prepare **247 ms** at most. The slow part is the task's pages being brought in, not the copy.
  - **Why pinning is safe for kind 1 but not for files.** An I/O wiring holds its object's activity count for its whole life only when the object is I/O-tracked (`UPL_TRACKED_BY_OBJECT`: `object->io_tracking`, set for vnode objects on mounts with I/O scheduling). That count is what run 114's `vm_object_destroy` waited for. An internal object's wiring holds it only during the request. The region query's `external_pager` is set if any object in the region's shadow chain is external, so `file=0` means no file's pages can be wired.
  - **Next (0082, to be asked):** read-only memory that no file backs (`file=0`) is pinned for the device's reads and read live, as 0079 did: cleaned before each submission, every map read-only. Memory a file backs, or whose region query fails, is copied as 0080 does.
  - The owner: "Yes, build 0082".
- **0082 (`tools/patch-kebab-gpu-readonly-pin.py`): read-only memory no file backs is pinned and read live; a file's is still copied.**
  - **`KUCMemImport`:** when `prepare(kIODirectionInOut)` fails, the region query (0081) decides.
    - The region known, no file in its shadow chain, the object within it: the task's pages are prepared for the device's reads and kept (`ro_pinned`), as 0079 did.
    - A file's pages, an unknown region, or an object running past its region: copied, as 0080 does.
  - **A pinned import:** cleaned and invalidated before each submission like every mapped import (so the GPU sees what the other process last wrote), every map read-only, completed for the device's reads when freed. It is not flushed after waits or at its free: the GPU never writes it.
  - **`ACCEL?`:** the `ro;` line adds `pinned=` and `pinned_kib=`, each kind's line `pinned=`. A pinned import's pages are not read by the core, so `zero_pages` and `blank` count copies alone. `prep_us_max` covers the pins' prepares too.
  - **Host test** (`t82/host/test_ro.cpp`; the model pins memory no file backs as a writable import's, the caller's pages):
    - memory no file backs, 4 KiB into a page: pinned, the caller's pages, every leaf read-only;
    - what the CPU writes after the import reaches the GPU, while a file's copy keeps its bytes from the import;
    - the submission flushes the writable and the pinned import, the wait only the writable one, never a copy. With the pinned import left out of the submission's flush, the test fails on both counts (checked);
    - a pinned import is freed without a flush, its pages let go;
    - unpreparable memory no file backs is refused, counted, nothing left;
    - no memory for a file's copy: refused;
    - memory no file backs running past its region: copied, not pinned;
    - again, kinds, `other`, `unknown`, life: as 0081.
    - Speed, serve, surface, reset, reuse and cover pass.
  - **Kernel 113** (`rebuild.sh 113`; `ATH11K_SYMBOLS=805`; the GPU files' warnings are kernel 112's). Unmuted prelink `8c54ea1f…`.
- **Run 117's image:** `out/kebab-p113g3.img` (`6aa2ad78…`): 116's with kernel 113. Record `payload-p113g3.json`; kernel arguments, ADT and trust cache are 116's.
  - **The plan:** the owner pulls the cover sheet down a few times as before and uses the phone a little. The sheet should show its content and nothing should freeze.
  - **`ACCEL?` after:** `pinned` covers the Core Animation shared kinds; the file kinds are still copied; `ro_failed` 0, `BoImport` refusals 0, no GPU fault. `BBOARD?` shows no thread waiting uninterruptibly.
- **Run 117** (owner: "Yes, run 117"; `out/kebab-p113g3.img`; `logs/p117.log`): **0082 works as designed, and the owner: "Still black".**
  - **At 110 s:** 62 read-only imports, none refused, no fault, no panic. `BBOARD?`: no backboardd thread waits uninterruptibly.
    - 25 pinned and read live (87 MiB): kind 1, Core Animation true-shared memory, and kind 0.
    - 37 copied (14 MiB): the three file-backed kinds.
  - **One pin's prepare took 1.55 s** (`prep_us_max=1547544`), under the core's lock, so the GPU's queue waited as long: a visible stall. The copies' prepares in run 116 took 247 ms at most. Why a prepare of a few MiB takes that long is not known (pages in the compressor, or busy while the other process writes them, are guesses). Moving the prepare out of the core's lock would at least stop it stalling the queue.
  - **So the read-only imports are not the black sheet**, whether refused (113), pinned (114), copied (115, 116) or pinned live (117). Run 116's zero pages were most likely real content: large Core Animation layers that are mostly transparent.
  - **What run 112's video says** (above): the sheet is black only while it moves. Its buttons are drawn, the home screen under it is right, and once it is down the lock screen's wallpaper and clock are right. So the content is there; what fails is something drawn only during the transition. That is most likely the material or blur the sheet shows as it moves (iOS 16 blurs the wallpaper in and out), which the CPU renderer skips and which backboardd now draws through the Metal plug-in.
  - **Kept:** 0082. Reading shared memory live is right whatever the black is: a snapshot would freeze any layer another process redraws.
  - **Next, to be asked:** pull run 117's unified log over the console (`tools/kebab-log-pull.py`; the phone is on the home network) and count the GPU userland's messages during the pulls, by format string only: the plug-in's refusals, metal2vulkan's unsupported features, Turnip's errors. That shows which Metal feature the transition needs and does not get.
- **Run 117's unified log** (owner: "Yes, pull the log"; `logs/p117archive`, on the Mac `~/kebab/logs/p117.logarchive`, both gitignored): **the GPU userland reports no error during the pulls.**
  - **Pulled over the console:** Persist `010e`–`010f`, Special `011d`–`011e`, timesync, `version.plist`, that boot's shared-cache strings and the four small format-string files of backboardd's own images (75 MB of log in all). The 20H392 shared cache's strings came from run 66's archive. 841,366 events, 17:26:00 (boot) to 17:28:56; `PROC?` named the pids. The owner's pulls are the touch lines at 17:27:12–17:27:18.
  - **The plug-in in backboardd logged 11 lines, all at start:** six `no device answer` (capability queries it does not count as problems), the ASTC copy check (`PASS … sampling not qualified`) and four `raw linear texture ready` (its cap). Nothing from it, metal2vulkan or Turnip during the pulls.
  - **The plug-in's own status rows** (sent to our kernel every 10 s; the last one after the pulls):
    - no refused texture, surface, pipeline or command buffer (no `ERR` or `SR` rows, `tex x0`, surfaces 11 made and 0 refused, `vkpipe failed=0`);
    - 240 commits, 79 pipelines, 1,478 render passes, 19,925 draws, no compute;
    - texture formats made: 80, 43, 23, 25, 55, 105 and 10 (BGRA8, BGR5A1, R16Uint, R16Float, R32Float, RG32Float, R8);
    - **metal2vulkan's warnings went from 24 to 106 over the pulls.** Only the last one's text is kept: `VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT_EXT`. That is Turnip refusing a linear image laid out at the caller's row pitch, so the texture over that memory becomes a shadow: an optimal image that metal2vulkan fills from the buffer before each command buffer that uses it (`shadow.rs`). What the other 105 warnings say is not kept.
  - **Elsewhere, nothing that explains black:**
    - SpringBoard's `Rejecting value: %s For key: %s` (72, in bursts of 14 at each pull) is `CAObject initWithCoder:` turning down a stored null for `contents` (67) and `colorSpace` (5) while it decodes an archived layer tree. It keeps the default. Harmless, and not the GPU.
    - backboardd: one `timed out fence` (17:26:42), three `swap_end returned error`, two QuartzCore faults at start. None during the pulls.
    - runningboardd's one IOGPU fault: it cannot open the accelerator (only backboardd may).
  - **So the black is drawn without any error.** The one thing that grows with the pulls is metal2vulkan's warnings, which make textures over shared memory into shadows. The sheet's wallpaper while it moves is most likely such a texture (an image in shared memory, a format such as BGR5A1). Whether the shadow is what comes out black is not known yet.
  - **Next, to be asked:** a diagnostic build of our plug-in (hj-0003) that keeps metal2vulkan's distinct warnings with their counts, and counts textures by format and by how they are made (in place, shadow, surface), all in its status rows. That needs overlay generation 4, owner module 3 (the plug-in's new cdhash) and a new image. No GPU command is added.
- **hj-0003: the plug-in reports its warnings and texture paths** (owner: "Yes, build hj-0003"; `local-changes/hj-0003-plugin-warning-kinds-texture-paths.patch`, 259 lines). Built on the Mac; nothing on the phone yet.
  - **The bridge** (`bridge/NativeMetalObjects.rs`, `.h`):
    - Each warning the runtime's sink receives is also kept by kind: its code (VUID or notice code) and its text with each number as `#` (a run of digits, with any hex digits, `x` or `.` after it). Six kinds at most, in the order first seen, each with its count and its first message (code, then 160 characters); later kinds are counted together. `nmb_warning_kind()`, `nmb_warning_kinds_other()`.
    - `nmb_device_texture_paths()`: 32 of the runtime's own work counts (`Device::work_counts`): textures in place (host, dma-buf, fresh pages, pitched); shadows (all, zeroed, over fresh pages); dma-buf images and fallbacks; host-page shadows by cause (13 causes, pitch among them); the in-place checks; shadow copies and texels copied in, back, and from host pages. `work_counts()` first lowers what open render encoders logged, which the runtime's own lowering thread would do anyway; it runs from the status thread every 6 s, so it may move some lowering earlier.
  - **The frontend** (`NativeBridgeMetalFrontend.mm`): a tally of textures over the caller's memory by how they were made and their pixel format (`b` over a buffer, `s` a surface's plane imported whole, `p` a two-plane surface's plane, `l` linear, `r` raw linear over the caller's bytes, which is how Core Animation's shared images come, `a` ASTC over them), made and refused, ten kinds at most.
  - **New status rows**, after `W`: `WK0`–`WK5` (count and first message), `TP` (in place, shadows, dma-buf, other warning kinds), `TS` (shadow causes), `TC` (checks and copies), `TF` (the tally's six largest kinds). The table holds 48 rows, so the per-commit timing rows at its end (`K`, `E`) mostly drop off.
  - **Host tests:** the warning-kind code compiled alone with a stand-in message (numbers grouped, one kind for two sizes, six kinds kept, the seventh counted apart, 160-character cut). The tally and its row under ASan and UBSan (sorting, made/refused, the 10-kind cap, the row under 90 characters). Both pass.
  - **The plug-in:** houji's `build-metal.py` as for generation 2, output `~/kebab/work/build/metal-kebab3`; offline, nothing fetched. The worktree is 99beb10 plus hj-0001, hj-0002 and hj-0003.
    - The build record differs from generation 2's only in the bridge archive's and the plug-in's hashes. The same 2 warnings (the table's format lambda, and `-lobjc` twice), the same 450 imports. Info.plist, Turnip, `_CodeSignature/CodeResources` and the clients file are byte-identical.
    - 24,944,160 bytes, cdhash `5bb3ff5e…`, SHA-256 `e10ebb92…`. Record `build-records/metal-build-3.json`.
  - **Owner module generation 3:** `kebab-trust-bundle.py --app --owner` with the new plug-in and Turnip; rebuilding generation 2 first gave `ff2ceaf0…` byte for byte. `work/payload/kernel.macho-app-owner3.trustcache`: 68,588 B, `e7224863…`, entries `5bb3ff5e…` and `e148c441…`. It passes the ValidTrustCaches port and differs from generation 2 only inside the owner module (56 bytes). Record `build-records/trust-bundle-owner3.json`.
  - **Overlay generation 4:** `kebab-gpu-overlay.py --publish --generation 4 --trust-bundle-record`. Generation 3's 8 entries with only the plug-in changed. Manifest 716 B (`e38f7ceb…`), stage record 64 B (`285d65db…`), blob 13,296,038 B (`eb286f5b…`). On the phone: `/private/preboot/.hios-gpu-4`; generations 1–3 stay beside it. Record `build-records/gpu-overlay-4.json`.
    - **Host test:** 0072's test adapted to generation 4's real files (the fields and path, 3 children at the root with the empty publish file, 9 as the truncating count, another name for the extra root file, generation 5 as the other generation): 591 checks passed. Staged, rechecked (`PASS (8 names listed)`) and mounted.
  - **ADTs** (`build-records/adt-gpu-overlay4.json`), made as generation 3's from the same inputs; each differs from generation 3's only in the overlay records: staging `97890a03…`, normal (switch 2) `870cb314…`.
  - **Images** (kernel 113, owner module 3):
    - **118a, staging:** `out/kebab-p113g4stage.img` (`c2659fb4…`, 88,797,184 B): run 108a's arguments with a fresh clock, the generation-4 staging ADT, and the blob at 0x4800000. Records `payload-p113g4stage.json`, `boot-tail-p113g4stage.json`.
    - **118b, normal:** `out/kebab-p113g4.img` (`b2c7f523…`): run 117's image with the generation-4 ADT and owner module 3; the same kernel and arguments. Record `payload-p113g4.json`.
    - The kill switch: run 117's image `out/kebab-p113g3.img` (generation 3 stays on Preboot).
  - **The plan (118a then 118b):** 118a writes generation 4 to Preboot and ends in its deliberate panic (`WRITTEN … PASS (8 names listed)`). 118b mounts it (`OVERLAY?`), backboardd makes its device, and after the boot `ACCEL?` for a baseline. Then the owner pulls the cover sheet down a few times, and `ACCEL?` again: the `WK` rows say what the warnings are, `TP`/`TS` whether textures over shared memory became shadows and why, and `TF` which paths and formats the textures came by. No GPU command beyond what backboardd does itself.
- **Run 118a** (owner: "Yes, run 118a and 118b"; `out/kebab-p113g4stage.img` flashed to boot_b; `logs/p118a.log`): **passed.** boot_b read as 100,663,296 bytes with the header seen; the compressed SHA-256, the archive and every file matched. `WRITTEN (0) under /private/preboot/.hios-gpu-4: directories 3 made, 0 there; files 6 written (42222819 bytes)`, then `PASS (8 names listed)`, the durable flush (filesystem 0, UFS 0) and the deliberate panic. (Run 117's console had stopped with the last session; a console reattached to it to send FASTBOOT, `logs/p117c.log`.)
- **Run 118b** (`out/kebab-p113g4.img`; `logs/p118b.log`): **the owner: "Looks normal this time".** The cover sheet is drawn while it moves, for the first time.
  - **Boot:** generation 4 mounted (check 0.72 s, 8 names listed); the chain passed its 21 steps; backboardd (57) made its device. No fault, no recovery, no panic.
  - **The new rows work.** But the six warning slots were filled at start by six one-time degrade notices (float tininess, the driver's pipeline cache, an ASTC texture shadowed, unknown private properties, filtered mipmaps, denormals), so every later warning only counts in `wk+` (95 after the pulls) and the last one's text: `VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT_EXT` again. Warnings by then: 101, as many as run 117's 106.
  - **Textures, before the pulls → after them (177 s):**
    - in place 2 → 60 (10 of them pitched); shadows 11 → 93;
    - shadow causes after: driver refused the pitch 74, render target 8, placement 6, none of the others;
    - shadow copies 55 → 8,546; texels copied in 2.74 G, of which 1.76 G from host pages; copied back 21.9 M; the in-place checks: none run, 3 recalled;
    - by path and format after: linear over a buffer `A8Unorm` 78, `RGBA8Unorm` 30, `RGBA16Float` 15, `BGRA8Unorm` 11, `RG8Unorm` 5; surfaces `BGRA8Unorm` 8; 4 more. No raw linear texture. So Core Animation's images come as linear textures over no-copy buffers, and most of them are shadows the driver's row pitch forces.
  - **Read-only imports:** 53 (17 pinned, 58 MiB; 36 file-backed copied), none refused. The slowest prepare: 363 ms.
  - **A speed lead, whatever the black was:** every command buffer that uses a shadow copies it in whole, since host pages carry no log of their writes. 2.74 G texels in about two minutes is some 20 M texels (about 80 MB) a second of copying for textures that could be read in place if the rows lay at a pitch Turnip takes.
  - **Why is it normal now?** hj-0003 changes no path a texture takes, and the warnings and shadows are as in run 117. The one behaviour it adds: every 6 s the status thread calls `Device::work_counts()`, which first lowers what open render encoders logged (`DeferredEncoders::lower_all`: drains each slot on the calling thread, then settles the commits). Either that unsticks work the cover sheet waits for, or the black does not happen on every boot.
  - **Next, to be asked:** run 119 = run 117's image (generation 3, the plug-in without hj-0003; generation 3 is still on Preboot), the owner pulls the sheet; then run 120 = run 118b's image again, the same. Black then normal says it is the plug-in change; anything else says the black comes and goes. No build either way.
- **Runs 119 and 120: the black comes and goes between boots** (owner: "Yes, run 119 and 120"). No build; each image flashed to boot_b as before.
  - **Run 119** (run 117's image `out/kebab-p113g3.img`, generation 3, the plug-in without hj-0003; `logs/p119.log`): the owner: **"Black"**. Generation 3 mounted, 21 steps passed, backboardd (57) made its device. After the pulls (160 s): 270 commits, 20,284 submissions all retired, no fault, no recovery, no panic; 123 warnings, the last the layout refusal; 64 read-only imports, none refused.
  - **Run 120** (run 118b's image again, `out/kebab-p113g4.img`; `logs/p120.log`): the owner: **"Black"**. The same image that was normal in 118b. Generation 4 mounted, the same boot; no fault, no recovery, no panic.
  - **So hj-0003 is not the fix**: of the boots with the GPU path, 118b alone was normal. The black depends on something that differs from boot to boot.
  - **118b (normal) against 120 (black), the same image, after the pulls:**

    | | 118b normal | 120 black |
    |---|---|---|
    | commits | 245 | 145 |
    | textures in place (pitched) | 60 (10) | 59 (10) |
    | shadows | 93 | 102 |
    | shadow causes: pitch / render target / placement | 74 / 8 / 6 | 85 / 8 / 4 |
    | shadow copies; texels in; back | 8,546; 2.74 G; 21,924,000 | 6,055; 1.94 G; 21,924,000 |
    | linear `A8Unorm` / `RGBA8Unorm` / `RGBA16Float` / `BGRA8Unorm` / `RG8Unorm`; surfaces `BGRA8Unorm` | 78 / 30 / 15 / 11 / 5; 8 | 85 / 30 / 16 / 11 / 5; 8 |
    | warnings past the six slots | 95 | 106 |
    | pipelines made; longest | 77; 1.30 s | 78; 1.52 s |
    | read-only imports (file-backed copied, pinned) | 53 (36, 17) | 53 (36, 17) |

    The texture paths, formats, causes and imports are alike, the copies back to the caller's memory equal to the texel. **These counts do not tell a black boot from a normal one.**
  - **A lead that does vary with timing: draws metal2vulkan records as nothing.** Under its default `PipelineWaitPolicy::Bounded` a draw whose pipeline is still being made 4.5 s after its command buffer's commit records as nothing (`render/pending.rs`), as does one whose making failed; counted (`WorkCounts::draws_dropped_still_making`, `draws_dropped_unmade`) and announced as a warning (`draw-dropped-still-making`). A draw whose own pipeline is not made yet may also draw with its key's general form meanwhile (`residual_form_draws`), and a later color group skips a draw that writes none of its colors (`color_group_draws_skipped`). Pipelines here take up to 1.5 s each, 1.9 to 6.4 s in all, on the device's pool. hj-0003 reads none of these counts, and its warning slots were full before any pull, so a `draw-dropped-still-making` warning would only have counted in `wk+`.
  - **Next, to be asked:** hj-0004, the same kind of diagnostic build (no GPU command): the dropped-draw, general-form, skipped-draw and pool-busy counts in a row; the warning slots keep only warnings after backboardd's first commit (the one-time device notices are counted apart), so each pull's warning kinds are named. Overlay generation 5, owner module 4. Then the owner pulls the sheet on a black boot.
- **hj-0004: the plug-in counts dropped and skipped draws, and ranks its warnings** (owner: "Yes, build hj-0004"; `local-changes/hj-0004-plugin-draw-paths-ranked-warnings.patch`, 192 lines, on top of hj-0003). Built on the Mac.
  - **The bridge:** `nmb_device_draw_paths()`, 24 more of the runtime's work counts, read as `nmb_device_texture_paths()` is:
    - `DD`: draws dropped with their pipeline unmade (`du`) or still being made at their command buffer's bound (`ds`), dispatches dropped so (`xs`), state creations left making (`cl`), draws that handed their making to the pool (`po`), general-form draws (`rd`) and makings (`rm`), the pool busy now (`pb`), creation pipelines made (`cm`) and drawn (`cd`);
    - `DS`: color-group passes (`cgp`) and the draws a later group skipped (`cgs`), untouched passes skipped (`ut`), stand-ins made for textures over detached bytes, which read zero (`si`), stale detached reaches (`sd`), texel shadows dropped (`tsd`), command buffers with an unlisted sampler (`us`);
    - `DC`: shadow copies in over host pages that a dirty-page log gated (`dg`), copied whole (`dw`) or skipped as no page changed (`dsk`); copied host buffers made (`chm`) and refused (`chr`), bytes copied into them (`cin`) and not compared as the log said unwritten (`csk`).
    - Of these, `ds`/`du`/`xs` are the lead from runs 119 and 120; `si`, `dsk` and `csk` are the other ways the runtime may leave a texture's texels zero or as they were, so they are read too.
  - **Warning kinds:** 32 kept (was 6), read back most counted first; of kinds counted alike, the one first seen latest first. So the device's one-time notices (one each) fall to the end instead of filling the slots. This replaces the plan's "only after backboardd's first commit": the one-time notices come at the first pipeline states and textures, after the first commit too. Five `WK` rows; `TP`'s `wk` field gives the kinds kept and those past 32.
  - **The table:** the `W`/`Wb` rows (the last warning alone) go, and the hj rows move after the problem rows (`F`, `SR`, `ERR`, `P0`), so a render problem's rows are never cut for them. Without a problem the table ends: `F`, `P0`, `WK0`–`WK4`, `TP`, `TS`, `TC`, `DD`, `DS`, `DC`, `TF` (48 rows; the static `Q` legend and the commit timing rows drop off).
  - **Host test:** the ranking compiled alone with a stand-in message: six one-time notices then a recurring kind (40, its sizes grouped) and a rarer one (3); the recurring kind ranks first, the rarer second, a later one-time kind before the earlier notices; 32 kinds kept, the 7 past them counted apart; a kept kind still counts once the list is full; the 160-character cut. Passes.
  - **The plug-in:** `build-metal.py` as for hj-0003, output `~/kebab/work/build/metal-kebab4`; offline. The build record differs from hj-0003's only in the bridge archive's and the plug-in's hashes; the same 2 warnings, the same 450 imports; Info.plist, Turnip, `_CodeSignature/CodeResources` and the clients file byte-identical. 24,960,720 bytes, cdhash `1ed09d25…`, SHA-256 `6bdda9bf…`. Record `build-records/metal-build-4.json`.
  - **Owner module generation 4:** rebuilding generation 3 first gave it byte for byte. `work/payload/kernel.macho-app-owner4.trustcache`: 68,588 B, `c0b08871…`, entries `1ed09d25…` and `e148c441…`; it passes the ValidTrustCaches port and differs from generation 3 only inside the owner module (36 bytes). Record `build-records/trust-bundle-owner4.json`.
  - **Overlay generation 5:** generation 4's 8 entries with only the plug-in changed; files 42,239,379 B; manifest 716 B (`e9123167…`), stage record 64 B (`ee5eb065…`), blob 13,297,952 B (`8c6b5865…`). On the phone: `/private/preboot/.hios-gpu-5`; generations 1–4 stay beside it. Record `build-records/gpu-overlay-5.json`.
    - **Host test:** 0072's test, rebuilt from this session's record of it (the scratchpad had been cleared) and adapted as for generation 4, with generation 5's real files: 591 checks passed; staged, rechecked (`PASS (8 names listed)`) and mounted.
  - **ADTs** (`build-records/adt-gpu-overlay5.json`), as generation 4's, each differing from them only in the overlay records: staging `12917bee…`, normal (switch 2) `474650ec…`.
  - **Images** (kernel 113, owner module 4):
    - **121a, staging:** `out/kebab-p113g5stage.img` (`01b12c40…`, 88,797,184 B): run 118a's arguments with a fresh clock. Records `payload-p113g5stage.json`, `boot-tail-p113g5stage.json`.
    - **121b, normal:** `out/kebab-p113g5.img` (`83f66f9a…`): run 118b's image with the generation-5 ADT and owner module 4; the same kernel and arguments. Record `payload-p113g5.json`.
    - The kill switch: run 118b's image `out/kebab-p113g4.img` (generation 4 stays on Preboot).
  - **The plan:** the owner left with leave to run what is planned ("you're allowed to build and run all things that's in plan"). 121a stages generation 5; 121b boots it and `ACCEL?` reads the new rows after the boot. The pulls wait for the owner: the phone stays in 121b, and `ACCEL?` is read again once the owner has pulled the sheet. No GPU command beyond what backboardd does itself.
- **Run 121a** (`out/kebab-p113g5stage.img`; `logs/p121a.log`): **passed.** boot_b read whole with the header seen; the compressed SHA-256, the archive and every file matched; `WRITTEN (0) under /private/preboot/.hios-gpu-5: directories 3 made, 0 there; files 6 written (42239379 bytes)`, `PASS (8 names listed)`, the durable flush (0, 0), the deliberate panic.
- **Run 121b** (`out/kebab-p113g5.img`; `logs/p121b.log`): generation 5 mounted (8 names listed), the chain's 21 steps passed, backboardd (57) made its device. No fault, no recovery, no panic. The phone waits in this boot for the owner's pulls.
  - **The new rows after the boot, before any pull** (22 commits): no draw or dispatch dropped (`du0 ds0 xs0`), no creation left making, one draw pooled, no general-form draw; 47 creation pipelines made, 31 drawn. No color-group pass, 4 untouched passes skipped, no stand-in, no dropped texel shadow; no dirty-page log (`dg0`) and no copied host buffer. Textures: 8 in place (2 pitched), 14 shadows (pitch 6, render target 5).
  - **The warning ranking works:** 25 kinds kept, none past them. First, with 6: Turnip's own `tu_image.cc:769` returning `VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT_EXT`; the rest are one-time notices.
  - **Why Turnip refuses the rows** (Mesa's source as fetched for the Turnip build, read as data): an image with an explicit layout fails where `fdl6_layout_image()` does (`tu_image.cc:769`). For a linear image the pitch must be a multiple of 64 bytes (`pitchalign` 0 + 6), and 128 bytes for 8-byte pixels (`RGBA16Float`); the offset is taken as given. So a texture whose rows Core Animation laid at another pitch (a 1080-pixel `RGBA8Unorm` row is 4320 bytes, a multiple of 32 but not of 64) becomes a shadow, copied in whole before each command buffer: no dirty-page log is offered (`dg0`), so every copy is whole. This is the speed lead; it does not by itself explain the black, which runs 118b and 120 show with the same shadows.
- **While the owner is away** (owner: "can you work on other things now?"; the phone stays in 121b, untouched):
  - **The normal boot against the black ones, every row:** 118b's status table after its pulls against 117's, 119's and 120's. The upstream rows (pipelines, library and function times, commit-to-complete, GPU and host spans, draws, waits, QoS, residency, the surface cache, no-copy buffers, maps, the buffer pool, `vkpipe` and the cache) differ by the number of commits and pulls, not by kind. The `N` row's `surface a/b` (`11/11`, `9/9`, `8/8`, `5/9`) is surfaces released against made when the table is read (`gSurfaceImportsReleased`/`Made`), so it moves with timing, not with the black. Nothing in the counts sets 118b apart: what decides it must be read during the pulls (hj-0004's `DD`/`DS`/`DC`).
  - **Read-only memory stays ruled out:** pinned read-only imports are cleaned before every submission like writable ones (0082 widened the flush loop to `ro_pinned`), and copied ones (0080) were never all zero (`blank=0` in every run since 0081).
  - **Turnip's GMEM:** the plug-in forces `TU_DEBUG=sysmem,nocb` (houji's `NativeTurnipPolicy.h`). houji keeps a comparison build that lets Turnip pick GMEM per pass (`--turnip-render-mode autotune`, AdrenoMetal 461a8421's default); houji's own notes (read as data) record no felt improvement on their device in that comparison and a BGRA8 GMEM colour issue in UniXNU's guide. Not a clear lever; the measured ones stay the GPU's clock (305 MHz of 587, run 113) and the render units' counters, both new kinds of hardware writes to be asked first.
  - **The overlay host test is now in the repo** (`tools/host-tests/gpu-overlay/`: the stand-in VFS `kshim.c`/`.h`, `test.c`, `build.sh N FILE_BYTES`). It had lived in the scratchpad, which was cleared this session; this copy was rebuilt from the session's record of 0072's test and its later fixes, with the generation and its byte count as parameters. Generation 5 and generation 4: 591 checks each; a byte count one off fails exactly the one check.
- **Speed, researched offline** (owner: "can you do some research or later items that doesn't require me to operate the phone?"; the phone stays in 121b, untouched):
  - **Where a command buffer's time goes** (the status tables already read; means per command buffer):

    | run | command buffers | GPU timestamp span | host submit span | commit to complete |
    |---|---|---|---|---|
    | 113 | 283 | 33.0 ms | 3.8 ms | 59.3 ms |
    | 117 | 240 | 49.5 ms | 8.0 ms | 90.3 ms |
    | 118b | 245 | 46.5 ms | 8.1 ms | 85.9 ms |
    | 119 | 270 | 47.8 ms | 7.8 ms | 89.5 ms |
    | 120 | 145 | 59.8 ms | 8.2 ms | 113.0 ms |

    The GPU's own time is 5 to 8 times the host's. The per-submission flushes (0065: every mapped import cleaned and invalidated, under the core's lock in the submit call) sit inside the host span, so they cost at most about 8 ms a command buffer; the rest of commit-to-complete is waiting behind earlier command buffers (Turnip's Darwin backend waits on the CPU before each submission, `tu_knl_darwin.cc`, so the GPU idles while the host submits). **The GPU's clock is the bigger lever; the flushes come after.** Fewer flushes would need the kernel to know what a submission reads, and Turnip's submission passes only command buffers, no buffer list.
  - **The GPU's clock, designed (not built, numbered when it is; first called 0083, then 0084; more GMU levels are a new kind of hardware write, to be asked):**
    - **The phone's levels** (its own Android device tree, `work/kebab-android-boot_a.dtb`, `gpu-opp-table_v2`): 305, 400, 441.6, 490, 525, 587 and 670 MHz at RPMh levels 64, 128, 144, 192, 224, 256 and 320. KGSL's speed bin 0 stops at 587 MHz, bin 1 adds 670; the bin's fuse (QFPROM `0x19b`, bits 5–7) is not read, and 587 MHz is in both. Android starts at 305 MHz (`initial-pwrlevel`) and enables ACD on every level; we send no ACD, as for 305 MHz now.
    - **The phone's ARC tables:** the donor's GMU init (0459, `KebabGmuHfiInitMetadataCheck()`) reads the command DB at every boot and refuses to send anything unless `gfx.lvl`, `cx.lvl` and `mx.lvl` equal fixed arrays. `GMUINIT result=0` in every boot, so the phone has exactly these: `gfx.lvl` 0, 48, 64, 128, 144, 192, 224, 256, 320, 384, 416; `mx.lvl` 0, 16, 128, 192, 224, 256, 320, 384, 416.
    - **The votes**, as Linux's `a6xx_gmu_rpmh_arc_votes_init()` makes them (level << 16, the first `mx.lvl` index at or above the level << 8, the first `gfx.lvl` index at or above it). This gives back both words we send now: 305 MHz `0x00400202`, and the GMU's 200 MHz `0x00400202` from `cx.lvl`/`mx.lvl`. The new ones: 400 MHz `0x00800203`, 441.6 `0x00900304`, 490 `0x00c00305`, 525 `0x00e00406`, **587 `0x01000507`**.
    - **The change:** `KHIPERF` lists the off level and 305–587 MHz (7 GPU levels; the GMU's 2 unchanged). The start vote (`KHIDCVS`, `GX_BW_PERF_VOTE`) asks the level a boot argument names (`kebab_gpu_level`, 1–6; absent, level 1 = 305 MHz, as now). Both senders must use the same words: stage 1's init (`KebabGmuHfiInitCore.h`) and 0063's power cycle (`kgy_messages`). No hash or check covers the words (`KHITable()` checks only the queue table).
    - **Bandwidth stays at level 3,** already the table's top: `MC0` y = 2,609, about 440 MHz by 0035's formula, below the 1,353 MHz DDR sits at anyway. So the GPU's own bandwidth vote limits nothing. If the GPU turns out bound by memory, `MC0MAX` (2,092 MHz, an existing console command) is the lever.
    - **What it does on the phone:** the GMU votes the GPU's rail from level 64 (LOW_SVS) to 256 (NOM) through RPMh, the path it uses now, and sets the GPU's clock itself. Our thermal guard (0021) reads the CPUs' sensors only, so a first run at 587 MHz is short and watched with `CPU?` (read-only); `GPUSPEED` (a GPU command) confirms the clock.
    - **Expected:** at most 1.9x on the GPU's own time, if its clock bounds it: run 120's 60 ms would become about 31 ms. The render units' counters would say whether it is the clock or memory; they stay a separate ask.
- **Run 121b after the pulls** (owner: **"Normal"**). The first console stopped at its 12-hour limit with the phone still up; a second one took over (`logs/p121b2.log`). `ACCEL?` 17.6 hours after the boot: 349 commits, no fault, no recovery, no GPU loss, no surface wait timed out.
  - **hj-0004's rows on a normal boot:** `DD du0 ds0 xs0 cl0 po1 rd0 rm0 pb0 cm86 cd71`, `DS cgp0 cgs0 ut4 si0 sd0 tsd0 us0`, `DC dg0 dw0 dsk0 chm0 chr0 cin0 csk0`. No draw or dispatch dropped, no general-form draw, no skipped draw, no stand-in, no skipped copy: the same as after the boot, with only the creation pipelines grown (47 → 86 made, 31 → 71 drawn).
  - **Warnings:** 28 kinds kept, none past them; first Turnip's pitch refusal (`tu_image.cc:769`, 177 times), then one-time notices. Textures: 122 in place (25 pitched), 275 shadows (pitch 177, render target 50, placement 43).
  - **Pipelines do not tell the boots apart either:** the longest pipeline was 184 ms here, against 1,330 ms in 118b (normal) and 660, 1,308 and 2,814 ms in 117, 119 and 120 (black).
  - **So far:** a normal boot drops and skips nothing, as expected. Whether a black boot does is still open: the black came in 3 of the 5 boots of this kind (117, 119, 120 black; 118b, 121b normal). **Next:** boot the same image again until a black boot, then `ACCEL?` after the pulls.
- **Run 122** (owner: "Yes, run 122"; run 121b's image again, `out/kebab-p113g5.img` reflashed to boot_b; `logs/p122.log`): the owner: **"This is also a normal run"**. Generation 5 mounted (8 names listed), the chain's 21 steps passed, backboardd (57) made its device. No fault, no recovery, no panic, no surface wait timed out.
  - **After the pulls** (146 s, 429 commits): `DD du0 ds0 xs0 cl0 po1 rd0 rm0 pb0 cm85 cd70`, `DS cgp0 cgs0 ut4 si0 sd0 tsd0 us0`, `DC` all 0: again nothing dropped, skipped or stood in. Longest pipeline 944 ms. GPU span 34.2 ms, host span 6.5 ms, commit to complete 63.0 ms (means).
  - **The tally by plug-in:** generation 3 (before hj-0003): 117 and 119 black. Generation 4 (hj-0003): 118b normal, 120 black. Generation 5 (hj-0004): 121b and 122 normal. hj-0003 and hj-0004 change only what the plug-in counts and reports, so this is most likely chance (two normals in a row at about even odds is 1 in 4), but not ruled out.
- **Run 123** (owner: "Yes, run 123"; the same image reflashed; `logs/p123.log`): the owner: **"Black"**, the first black boot under hj-0004. Generation 5 mounted, the chain's 21 steps passed, backboardd (57) made its device; no fault, no recovery, no panic, no surface wait timed out.
  - **After the pulls** (148 s, 195 commits): `DD du0 ds0 xs0 cl0 po1 rd0 rm0 pb0 cm74 cd61`, `DS cgp0 cgs0 ut4 si0 sd0 tsd0 us0`, `DC` all 0. **The black is drawn with no draw dropped, none drawn with a general form, none skipped, no stand-in and no copy skipped.** The lead from runs 119 and 120 is ruled out.
  - **What does set the black boots apart: they are slower.** Every boot since 0082, after the pulls:

    | run | sheet | pipelines made (`V vkpipe`): total; longest | pipeline states (`T pipeline`): total | GPU span, mean | commit to complete, mean |
    |---|---|---|---|---|---|
    | 117 | black | 2,840 ms; 645 ms | 4,990 ms | 49.5 ms | 90.3 ms |
    | 119 | black | 4,268 ms; 1,257 ms | 7,090 ms | 47.8 ms | 89.5 ms |
    | 120 | black | 6,416 ms; 1,518 ms | 9,476 ms | 59.8 ms | 113.0 ms |
    | 123 | black | 7,626 ms; 2,333 ms | 10,195 ms | 57.1 ms | 104.8 ms |
    | 118b | normal | 1,910 ms; 1,297 ms | 4,195 ms | 46.5 ms | 85.9 ms |
    | 121b | normal | 1,467 ms; 141 ms (pulls 17 h after the boot) | 3,275 ms | 33.0 ms | 58.8 ms |
    | 122 | normal | 1,030 ms; 133 ms | 3,723 ms | 34.2 ms | 63.0 ms |

    The pipeline totals split cleanly (normal at most 1.9 s and 4.2 s, black at least 2.8 s and 5.0 s); the GPU span and commit-to-complete split too, but 118b sits close to the black ones. The pipelines' count is alike (74–86), and so are the shader cache's hits and misses (`V cache`), the CPU clocks (`CPUFREQ` 30 s lines, run 122 against 123) and the shared Core Animation memory (kind 1: 118b has 120's and 123's 16 imports and 58,048 KiB).
  - **Cause or effect is open.** A slow first pull may make something time out and leave the sheet's image black; or a black boot may take another render path that makes heavier pipelines and longer GPU work. The counts cannot tell which. Runs 122 (normal) and 123 (black) are back-to-back boots of the same image with pulls at the same time after the boot, so their unified logs, compared format string by format string over the pulls, are the next thing to read.
- **The unified logs of runs 122 (normal) and 123 (black)** (owner: "Yes, pull the logs"; pulled in run 123 over the console: Persist `011e`–`011f` and Special `012f`–`0130` for 122, Persist `0120`–`0121` and Special `0131`–`0132` for 123, timesync and `version.plist`, 36 MB as sent; the shared cache's strings and backboardd's format-string files reused from run 117's archive. `logs/p122archive`, `logs/p123archive`, on the Mac `~/kebab/logs/p122.logarchive` and `p123.logarchive`, all gitignored). 850,418 and 1,117,223 events. Compared with run 117's (black) as well. Only format strings, process and subsystem names, counts and gesture positions were read.
  - **The pulls:** backboardd's touch lines put them at 53–78 s after the log's first event in 122 and 82–106 s in 123, three bursts in each. The gestures were the same: every pull-down began at the top edge (y 24–39 pt) and every dismissal at the bottom edge (y 785–800 pt), at similar speeds.
  - **At first it looked as if SpringBoard took the bottom-edge swipe back up differently on the black boots** (lines in the pull window; three lines per gesture):

    | | 117 (black) | 122 (normal) | 123 (black) |
    |---|---|---|---|
    | `Present gesture` (pull-down) | 15 | 15 | 12 |
    | `Dismiss gesture` | 15 | 0 | 12 |
    | `Dismiss Addendum gesture` | 0 | 15 | 0 |
    | `_dismissGestureChangedWithGestureRecognizer gestureProgress` | 111 | 22 | 118 |
    | icon animation completion groups | 22 | 1 | 20 |

    `Dismiss gesture` is the home-gesture system's (`SBHomeGesturePanGestureRecognizer`, `SBHomeGestureDismissableCoverSheetViewController`): the sheet follows the finger and the icons animate in. `Dismiss Addendum gesture` is a plain bottom-edge pan (`SBScreenEdgePanGestureRecognizer`) that flings the sheet away (20H392's SpringBoard.framework, from the shared cache extracted on the Mac earlier, read as data).
  - **Refuted with three more boots** (owner, on run 123 15 minutes after the boot: **"Still black"**; the logs of 118b, 119 and 120 were still on the phone: Persist `0110`–`0115`, pulled the same way, `logs/p118barchive`, `p119archive`, `p120archive`). Gestures begun over each whole log:

    | boot | sheet | pull-downs | `Dismiss gesture` | `Dismiss Addendum gesture` |
    |---|---|---|---|---|
    | 117 | black | 5 | 5 | 0 |
    | 119 | black | 6 | 6 | 0 |
    | 120 | black | 5 | 3 | 3 |
    | 123 | black | 7 | 8 | 0 |
    | 118b | normal | 5 | 3 | 2 |
    | 122 | normal | 5 | 0 | 5 |

    Both recognizers come on a black boot (120) and on a normal one (118b), so the recognizer does not decide the black. On run 123 the late pulls (15 minutes after the boot) were black like the early ones: **the black holds for the whole boot.**
  - **Across all six boots, two lines are in every black boot and in no normal one** (by subsystem and format string over the whole log, and again by error-like message text). Both come at boot, before any pull:
    - **SpringBoard did not take messages for over a second at 43–48 s:** an Accessibility client's 1 s send to `AXSpringBoardServer` timed out (`0x10004003`, a Mach send timeout), once or twice.
    - **FrontBoard ignored a late registration** (`Ignoring invalid source registration for <pid>`) from SpringBoard's copy of the lock screen's wallpaper extension (WallpaperKit `CollectionsPoster`), 1–3 s after that copy was ended.
    - The only other such entry is a launchd label carrying one Metal compiler client's pid (170); 60 to 80 processes are such clients each boot, and the service's use is alike (124 to 165 lines a boot).
  - **The wallpaper extension, followed on all six boots** (FrontBoard's lines for SpringBoard's copies and their `PosterKit` scenes; scene identifiers compared only within a boot, not printed):
    - Every boot starts SpringBoard's copy at 41–54 s, and FrontBoard ends the first one at its 5 s launch limit. On the black boots it had connected late (after 4.2–4.8 s) and was ended 0.2–1.2 s later (`workspace client connection invalidated`, in 117 `process exited`). On 122 it never connected (`launch failed`). 118b had both: a first copy that never connected, then a second ended 0.4 s after connecting, as on the black boots, but with no late registration after it. The next copy always lives.
    - On every boot the poster scene that lives on is the one SpringBoard switches on and off during the pulls (432 to 1,030 activity changes from the first pull-down, black and normal alike). So the wallpaper scene is alive on the black boots.
    - **Reading:** the two lines show a slower boot around 45–60 s on the black boots (SpringBoard stalled, the extension's copy ended in a later state), which fits their slower pipelines and GPU spans. They do not show what decides the black.
  - **Not different:** the start of a pull-down (its first 60 SpringBoard, BackBoard and PaperBoard lines, in the same order; the rest not compared); the lock state (`Now all the way locked`/`unlocked` 6/6/5, each pull-down locks and each dismissal unlocks); the processes FrontBoard starts during the pulls (widgets and daemons, different each time).
  - **Found on the way, not the black:** a CoreTelephony client (no modem here) retries its connection to its server in a loop after every boot: `Sending selectors to server`, `Updating selectors failed`, `Synchronous remote object proxy returned error`, all `NSCocoaErrorDomain` 4099. 10,600 times between 20 and 60 s in 122, 12,900 in 117, 42,100 between 20 and 100 s in 123 (up to about 800 a second). 117's pulls came after it ended as 122's did, so it does not decide the black; it is boot-time CPU and log load to remove later.
- **Also ruled out on run 123 (black):**
  - **The memory clock:** `DDR?` (read-only) shows what every boot shows, 1,555 MHz for the first 275 ms and no other level left since (so DDR sits at 1,353 MHz), and the same bandwidth: A55 memcpy 3,853 and read 5,237 MB/s, A77 memcpy 9,682 and read 18,661 MB/s (baseline 3,738 / 5,221 / 9,359 / 18,881).
  - **The file-backed copies** (kinds 2–4): the same imports and the same few zero pages on black and normal boots (in the 31–32-import kind of 3–6 MB: 28, 42, 39 and 50 black; 35, 37 and 50 normal). The pinned shared memory (kind 1) has the same imports and sizes too (118b normal: 16 imports, 58,048 KiB, as 120 and 123 black).
- **Where that leaves the black:** it is decided per boot, holds for the whole boot, is drawn with nothing dropped, and comes with slower pipeline making and GPU work. Run 116 found the sheet's memory (kind 1, shared from another process) 99 % zero when imported; 0082 pins it and reads it live. **Nothing checks whether those pinned pages still hold zeros when the GPU reads them**: `zero_pages` is counted only for copies. If they do on black boots, the other process's drawing lands in other pages than ours; if not, the black is made on the GPU side.
  - **Next:** a read-only kernel check of those pages (0083 below), then one black and one normal boot.
- **0083 (`tools/patch-kebab-gpu-readonly-live.py`, `local-changes/0083-kebab-gpu-readonly-live.patch`; owner: "Yes, build it"): the pinned read-only imports' pages, looked at by the CPU.** Read-only: no register, no GPU command; only the core's own counts change.
  - **How:** a pinned import has no kernel mapping of its own. Each of its `pa[]` pages (the 4 KiB pages the GPU reads, which 0065's flush cleans by physical address) is read through the kernel's physical-address map (`phystokv`), only when `pmap_valid_address` says it is managed memory; otherwise it is counted as `unseen` and not as zero. A page is zero when all its 512 words are; the first word that is not ends its look. This is what the CPUs see: the other process's last writes, which the flush before each submission pushes out for the GPU.
  - **When:**
    - at the pin, right after its pages are found: per kind `pin_zero`;
    - at the free, while still pinned: per kind `freed`, `freed_pages`, `freed_zero` and `freed_blank` (all zeros), and the last 32 one by one;
    - at each `ACCEL?`: the pinned imports alive now, under the core's lock, tried for up to 200 ms so the report never waits on a stuck core (`scanned=0` if not had). Per kind `now`, `now_pages`, `now_zero`, `now_blank`, and the first 24 one by one.
  - **New `ACCEL?` lines:** `ro live; scanned= alive= unseen= freed_logged=`; per kind with pinned imports, `ro kind N pinned; pin_zero= freed= freed_pages= freed_zero= freed_blank= now= now_pages= now_zero= now_blank=`; `ro now I; kind= kib= age_ms= pages= zero_pin= zero_now=`; `ro freed I; kind= kib= life_ms= pages= zero_pin= zero_free=`. Kind numbers follow the order a boot met them, so compare kinds by their `ro kind` line (file 0, share 5 is the shared memory), not by number.
  - **Cost:** a zero page is read whole, a page with content only up to its first nonzero word. An `ACCEL?` reads at most the pinned imports alive at the time (all of a boot's together came to 57–335 MiB so far), a few milliseconds under the core's lock; an import or a free, its own pages.
  - **Host test** (`tools/host-tests/gpu-readonly-live/`: `extract.py` lifts the patched header's own functions, `test.cpp` runs them against stand-in physical memory, clock and lock under ASan and UBSan; `build.sh CLIENT_H SERVE_H`). The full GPU host model of 0078–0082 (`tNN/host`) was lost with the scratchpad, so this test covers 0083's functions alone. All pass:
    - at the pin: zero pages counted (a page whose only data is its last word is not zero), the kind's `pin_zero` and the import's kind set; 0082's `zero_pages` and `blank` still count copies alone;
    - a page outside managed memory: `unseen`, not zero;
    - the scan after the other process writes: per-kind `now`, `now_zero` and `now_blank`, an import's age, a copy and an unprepared import left out, the lock let go;
    - the free: its pages looked at again, per-kind `freed…` counts, a blank import counted, a copy's life counted with no pinned entry;
    - the freed log after 42 entries: the last 32, oldest first;
    - the lock held elsewhere: the scan gives up after 200 ms with nothing filled;
    - the report's lines print; the longest is at most 225 bytes even with 10-digit counts (the kernel's printf cuts at 255).
  - **Kernel 114** (`rebuild.sh 114`; `ATH11K_SYMBOLS=805`; 943 warnings, the same as kernel 113's). Unmuted prelink `5744eb7f…`.
- **Run 124's image:** `out/kebab-p114g5.img` (`a2aa8c9b…`, 74,199,040 B): 121b's with kernel 114. The ADT (`474650ec…`, generation 5), the owner module 4 trust cache (`c0b08871…`), the kernel arguments and the firmware (fw10) are 121b's. Record `payload-p114g5.json`.
  - **The recipe, checked first:** 121b's boot image rebuilt from its own payload is `83f66f9a…` again, byte for byte. Its payload rebuilt from the same inputs differs only in 7 bytes of FAT directory timestamps; the files are the same.
- **Run 124** (owner: "Yes, run 124"; `out/kebab-p114g5.img`; `logs/p124.log`): **black** (owner). Generation 5 mounted, the chain's 21 steps passed, no fault, no recovery, no panic.
  - **Like the other black boots:** `T pipeline` 83, 9,172 ms in all, 2,249 ms at most; `V vkpipe` 5,302 ms; GPU span 42.9 ms on average; nothing dropped (DD/DS/DC 0 but `po1`).
  - **The check:** every page readable (`unseen=0`), the lock had at once.
    - **At 2 minutes, before the pulls:** 5 pinned imports, all small (8 to 48 pages), nearly all their pages with content.
    - **After the pulls:** kind 1 (Core Animation's shared memory, file 0, share 5) had 19 pinned imports, 14,548 pages, **14,409 zero when pinned and 14,409 zero when freed**: not one page gained content in their lives. 10 are entirely blank from pin to free: two sets of five, 1,760, 5,040, 6,032, 6,880 and 9,072 KiB, each living 12.5–16.2 s. The small ones (8–32 pages) had content and kept it.
    - So on a black boot the cover sheet's big buffers, the pages the GPU reads, stay all zeros for their whole lives (run 116's copies, 99 % zero and 10 of 23 blank, showed the same at the import alone).
  - **Open:** whether a normal boot's buffers of these sizes hold the picture. If they do, the drawing reaches our pages only on normal boots; if they are blank there too, these buffers are not what goes black.
- **Run 125** (owner: "Yes, run 125"; run 124's image again, `boot_b` not reflashed, only rebooted; `logs/p125.log`): **"Normal"** (owner). Generation 5 mounted, the chain's 21 steps passed, no fault, no recovery, no panic.
  - **The same blank buffers on the normal boot:** kind 1 had 32 pinned imports, 21,808 pages, 21,629 zero when pinned and 21,629 when freed. 15 were blank from pin to free, in the same sizes as run 124's (1,760, 5,040, 6,032, 6,880 and 9,072 KiB; three sets, one living only 1.1–1.7 s). The small ones had content, as on 124.
  - **So these buffers are blank on both kinds of boot** and are not what goes black. Whatever fills them (if anything) is not the CPU through these pages, on any boot. 0083's lead is closed.
  - **The slowness does not decide it either:** this normal boot was as slow as the black ones. `T pipeline` 80, 7,627 ms in all, 2,717 ms at most (the slowest pipeline yet); `V vkpipe` 2,437 ms; GPU span 46.4 ms on average; commit-to-complete 85.2 ms. Black 124 had a shorter GPU span (42.9 ms) and commit-to-complete (77.8 ms). With 124 and 125 added, no timing row splits black from normal.
  - **Every `ACCEL?` row, 124 (black) against 125 (normal), both after the pulls:** the differences scale with the work done (240 against 296 commits): draws, passes, the surface cache, buffer reuse, pipeline counts, texture formats (`TF`) alike. The plug-in's surface imports stood at 13 made, 13 released on 124 and 12 made, 8 released on 125 (`N … surface`, with `SU` the same): one reading each, after different pulls, so not yet a difference.
- **Where that leaves the black (after 125):** decided per boot, holds for the whole boot, nothing dropped, timing no guide, and the read-only shared memory (the only memory checked so far) looks the same on both kinds of boot. Not yet looked at: **the writable imports**, among them the IOSurfaces the plug-in imports for textures (`F tex … s13`), which 0083 does not cover. A surface the GPU only reads (a wallpaper or a snapshot drawn by another process) that is blank on black boots alone would be the next lead.
- **0084 (`tools/patch-kebab-gpu-import-live.py`, `local-changes/0084-kebab-gpu-import-live.patch`; owner: "Yes, build it"): every pinned import's pages, looked at by the CPU, by writable or not and region kind.** On top of 0083, and read-only like it: no register, no GPU command; only the core's own counts change.
  - **Which imports:** every one whose own pages are pinned: the writable ones (the IOSurfaces the plug-in imports for textures, its other buffers) and 0082's pinned read-only ones. 0080's copies return before it and are left out.
  - **Kind:** writable or not, with the region holding it in the task's map by 0081's short query (user tag, a file behind it, share mode, protection, submap depth). A pinned read-only one reuses the query already made; a writable one is queried once, at the pin. Up to 12 kinds in the order a boot meets them; the rest, and imports whose query found no region, go to a 13th catch-all (`w=2`, with `other=` and `unknown=` saying which).
  - **When**, as 0083 does it (the 4 KiB pages the GPU reads, through the physical-address map, managed memory only):
    - at the pin: per kind `imports`, `kib`, `pages`, `pin_zero`;
    - at the free, still pinned, a writable one right after 0065's flush (what the GPU wrote is in the CPU's view): per kind `freed`, `freed_pages`, `freed_zero`, `freed_blank`, and `freed_wr`, those a submission mapped writable (0070's `written`: the GPU could write them, not proof it did). Imports of 1 MiB or more, the last 32 one by one;
    - at each `ACCEL?`, under the core's lock tried for up to 200 ms: the noted imports alive now, per kind `now`, `now_pages`, `now_zero`, `now_blank`, `now_wr`; those of 1 MiB or more, the first 24 one by one, and how many there are. For a writable one still in use this is the CPU's view: what the GPU wrote since its last flush may not be in it.
  - **New `ACCEL?` lines:** `im; scanned= kinds= other= unknown= alive= alive_big= freed_big_logged=`; per kind, `im kind N; w= tag= file= share= prot=cur/max depth= imports= kib= pages= pin_zero=` and `im kind N life; freed= freed_pages= freed_zero= freed_blank= freed_wr= now= now_pages= now_zero= now_blank= now_wr=`; `im now I; kind= kib= age_ms= pages= zero_pin= zero_now= wr=`; `im freed I; kind= kib= life_ms= pages= zero_pin= zero_free= wr=`. The longest is at most 241 bytes with the largest counts (the kernel's printf cuts at 255).
  - **Cost:** one short region query per writable import, under the core's lock, as 0081 already does for read-only ones; each import's pages read at the pin and the free, a zero page whole, a page with content up to its first nonzero word; an `ACCEL?` reads every noted import alive at the time.
  - **Host test** (`tools/host-tests/gpu-import-live/`: `extract.py`, `test.cpp`, `build.sh CLIENT_H SERVE_H`; the patched headers' own functions, 0083's included, against stand-in physical memory, clock, lock and region query, under ASan and UBSan). All pass:
    - a writable import: queried once, its kind made, zero pages counted; a read-only pinned one: 0083's kind and counts, 0084's kind from the same query (no second);
    - the same tag writable again: the same kind; read-only with that tag: a kind of its own;
    - no region: the catch-all, `unknown`; a 13th kind: the catch-all, `other`;
    - the scan: per kind `now`, `now_zero`, `now_blank`, `now_wr`; a big import with its age, zero pages at the pin and now, `wr`;
    - the free: what the GPU wrote since the scan counted, `freed_wr`; a small one counted but not logged; a read-only one counted by 0083 and 0084 both;
    - the freed log after 41 big entries: the last 32, oldest first;
    - the lock held elsewhere: the scan gives up after 200 ms with nothing filled;
    - the report's lines print.
  - **Kernel 115** (`rebuild.sh 115`; `ATH11K_SYMBOLS=805`; 943 warnings, the same as kernel 114's, none new). Unmuted prelink `6cff5923…`.
- **Run 126's image:** `out/kebab-p115g5.img` (`f11829e8…`, 74,199,040 B): run 124's with kernel 115; ADT, trust cache, kernel arguments and firmware unchanged. Record `payload-p115g5.json`, which differs from 124's only in the payload's and the kernel's hashes.
- **Run 126** (owner: "Yes, run 126": the new image, booted until a black boot and a normal boot, each with the same pulls and `ACCEL?` after them; `out/kebab-p115g5.img` flashed to `boot_b`; `logs/p126.log`): the owner: **"It's darker but not entirely black, so neither."** A third look, between the two. Generation 5 mounted, the chain's 21 steps passed, no fault, no recovery, no panic.
  - **0084 works:** every page readable, the lock had at once, 6 kinds. A camera frame after the pulls (`captures/p126/`, gitignored) shows the screen already asleep, so no picture of the darker sheet.
  - **Before the pulls** (`ACCEL?` about a minute after boot): 5 imports alive. Kind 0 is writable IOKit memory (tag 21, share 5): two 10,976 KiB imports, the size of a 1125 × 2436 surface of 4-byte pixels with rows of 1,152 (11,225,088 B, rounded up to 16 KiB pages). Two earlier ones were blank when pinned and had content in all but 3 pages when freed, 1.4–1.7 s later, mapped writable by a submission: the GPU filled them. The other 3 pages are the slack past the picture's end.
  - **After the pulls:** 58 imports alive, 6 kinds.
    - **Kind 0 (writable IOKit, 12 imports, as many as the plug-in's surface imports `N … surface 8/12`):** 10 full-screen ones and 2 of 96 KiB. Every full-screen one has content in all but those 3 pages, at the free and now; 6 came blank and the GPU filled them, 4 came with content (likely a surface used again from a pool). All 12 were mapped writable by a submission, so `wr` does not tell a surface the GPU draws into from one it only reads.
    - **Kind 2 (read-only Core Animation shared memory, tag 51, share 5; 0083's kind 1):** 16 imports; the same five sizes as on runs 124 and 125 (1,760 to 9,072 KiB), all zeros, alive 63 s at the time.
    - **Writable Core Animation memory** (tag 51, share 5, 52 imports; and share 2, 16 imports) and **writable malloc memory** (tag 3, share 2, 46 imports): small (4 to 16 KiB on average), a third to three quarters of their pages zero, **none blank**.
    - **So no writable import is blank on this boot.** It is the first boot with 0084, and not a black one; the black comparison is still to come.
  - **A limit found:** an opaque black pixel is `0xFF000000`, not zero. The zero-page test cannot tell a black picture from any other; only an empty (transparent) one.
  - **Timings:** `T pipeline` 85, 12,602 ms in all, 2,815 ms at most (the slowest yet); `V vkpipe` 6,793 ms; GPU span 39.1 ms on average; 551 commits. Nothing dropped (`po1`).
  - **Two counts checked across runs 116–126 and dropped:**
    - **the plug-in's surface imports still held at the last `ACCEL?`:** 4 on normal 125 and darker 126, but 0 on normal 122 and 4 on black 123;
    - **the slowest read-only pin** (this boot 509 ms): 1.48 s on normal 122, 1.5 ms on black 123, 279 ms on black 124, 1.7 ms on normal 125.
  - **The owner's video** (13:30:56, 12 s, kept on the owner's machine; frames in gitignored `captures/p126/video/`): three pulls down and back up.
    - **While the sheet moves it is dark navy**, with its flashlight and camera buttons drawn; the home screen under it is right. **Once down, the lock screen is right:** the bright blue wallpaper and the clock (1:30).
    - **Measured** (the median colour of the screen's blue pixels in bands of 120 rows, the panel's stripes left out; camera values, not linear light): the moving sheet 15–24 / 48–65 / 104–127 (R/G/B), the wallpaper at rest in the same rows 2–10 / 125–133 / 217–224, the home screen's wallpaper below the sheet in the same frame 34–54 / 119–136 / 219–224. Its hue is the wallpaper's, at about 40 % (green) and 50 % (blue) of it in camera values: the wallpaper under something dark, or a dark copy of it.
  - **Set against run 112's black boot** (the owner's video of 2026-12-11 15:49:27, measured the same way): while pulled down the sheet is 27 / 41 / 51, about the level of the phone's black bezel (35 / 50 / 58 nearby). But in the one frame where the dismiss begins (5.25 s) it is 10–40 / 55–81 / 107–127: **the same dark navy as run 126's**. Half a second later it is black again.
  - **So the moving sheet has (at least) two looks, the same on both kinds of boot: black, and this dark navy.** Run 126 shows the navy throughout the move; run 112 shows black, with the navy for a single frame at the dismiss. What a normal boot shows while the sheet moves is not on record (run 118b's "normal" came without a picture): whether it is this navy, or the bright wallpaper as at rest.
  - **What that suggests (not checked):** the moving sheet is drawn from something other than the live lock screen, which is right at rest on every boot. Something chosen or made once a boot would fit "decided per boot, holds for the whole boot": a copy of the lock screen's picture (a snapshot), or a layer showing another's content, made empty (black), dark (navy) or right. In iOS 16 the lock screen's wallpaper is a poster drawn by PosterBoard's extension in its own process; a snapshot taken early, while the poster is not yet drawn or still dimmed, would look like this. The zero-page test cannot see it: a black or navy snapshot is all content.
- **Run 126b** (owner: "Yes, reboot"; run 126's image, rebooted through fastboot, no reflash; `logs/p126b.log`): the owner: **"dark in the first few pulls, then black"**. Generation 5 mounted, the chain's 21 steps passed, no fault, no recovery, no panic.
  - **The look changed within one boot**, dark navy first and black after. So it is not fixed for a boot: it can go from navy to black, and once black it has stayed black (run 123's late pulls). "Decided per boot" was the black taking hold early.
  - **`ACCEL?` before the pulls:** like run 126's; one full-screen surface that came drawn had not yet been mapped writable by a submission (`wr=0`), so `wr` does vary.
  - **`ACCEL?` after the pulls:** the display had been powered off just before (`FB POWER: request=0` from backboardd), so no import was alive. What the boot's imports did:
    - **Kind 0 (writable IOKit, full-screen): 9 imports, all freed; 8 filled, one freed blank.** It came blank, lived 16 ms, was mapped writable by a submission, and was still all zeros when freed: a full-screen surface the GPU was given to draw into and left empty. Run 126 (navy throughout) had none.
    - The big read-only Core Animation buffers: blank, as always. The rest: content, none blank.
  - **The scaler's transfers, the same on every boot from 122 to 126b** (`KEBAB SCALER: transfer`, all `result=0x0`): a full-screen 1125 × 2436 BGRA surface of SpringBoard's to 282 × 609, that to 94 × 203, twice in a boot; and once a full-screen one to 787 × 1705. A 94 × 203 picture stretched over the screen is a heavy blur, and the moving sheet's navy is that even.
  - **The scaler waits for nothing.** It is our CPU stand-in for `AppleM2ScalerCSCDriver` (0031, 0032; `iokit/Kernel/arm/KebabSoftwareScaler.cpp`). `transform()` maps both surfaces into the kernel and copies at once, with only a memory barrier: no wait for GPU work still drawing the source, no cache invalidate of what the GPU wrote. This is the gap 0077 closed for the screen copy, which then showed frames the GPU had not finished.
  - **The lead:** the moving sheet is drawn from SpringBoard's downscaled copy of a full-screen picture (most likely the lock screen's), made through the scaler. If the scaler reads the picture before the GPU's drawing of it is in the CPU's view, the copy is black (nothing yet) or dark (partly drawn), and it stays until SpringBoard makes the next one. That fits all of it: black, navy or right per copy; the same copy for the whole boot unless it is remade; and a slow GPU (as on black boots) making the race easier to lose. Run 126b's empty 16 ms surface may be part of the same story.
- **0085 (`tools/patch-kebab-scaler-colour.py`, `local-changes/0085-kebab-scaler-colour.patch`; owner: "Yes, build it"): what the CPU scaler reads and writes, as coarse colours.** Read-only: our own scaler's logging, no GPU command, no register; the copy itself is unchanged.
  - **Where:** a new header, `iokit/Kernel/arm/KebabScalerColour.h`, included once by `KebabSoftwareScaler.cpp`; the scaler's `start()` sets up a lock and a thread call; `transform()` looks before and after its copy. One new function in the GPU core (`KebabNativeA650Surface.h`): `kebab_gpu_dirty_now()`, the count of imports whose GPU writes the CPU's view may not show yet (`kuc_dirty`, read without a lock).
  - **Per transfer, a new line** `KEBAB SCALER COLOUR: n= src=ID WxH bgra=B,G,R,A zero= black= dst=ID WxH bgra=… zero= black= samples=S/D dirty=`: the source as the copy read it and the destination as it wrote it. The colour is the mean of B, G, R and A over a grid of up to 64 × 64 pixels spread evenly over the whole image; `zero` and `black` are per mille of the samples all zero (empty) and opaque black. BGRA only (another format: no samples). Both images' extents are checked by the scaler before.
  - **The source looked at again 100 ms and 1 s after the copy** (`KEBAB SCALER LATER: n= src= after_ms= mapped= bgra=… zero= black= samples= dirty= dropped=`), from a thread call holding its own reference to the surface (its memory lives until the last reference goes) and a mapping of its own. At most 16 looks pending; more are dropped and counted.
    - **How to read it:** the copy brought the source's lines into the CPU's caches, so a later look shows the GPU's drawing only once something has cleaned and invalidated them (the GPU core does when its import is freed). Bright later where the copy was black proves the race; still black later does not rule it out.
  - **The fix if it shows:** the scaler calls `kebab_gpu_surface_ready()` on its source before it copies, as the framebuffer's swap does since 0077 (wait for the GPU's last write to the surface's pages, then clean and invalidate them).
  - **Host test** (`tools/host-tests/scaler-colour/`: `test.cpp` and `build.sh ARM_DIR`; the patched tree's own header, with stand-ins for the kernel's calls, under ASan and UBSan). All pass:
    - colours of a full-screen 1125 × 2436 image (rows of 4,608 bytes, the padding never sampled): empty, opaque black, the wallpaper's blue, half empty and half blue (500 per mille zero, means halved); a 94 × 203 image at an offset (64 × 64 samples); a 40 × 30 one (every pixel once, one empty: 999 per mille black); a 1 × 1 one; a format other than BGRA (no samples);
    - the log line with the largest values: 213 bytes (the console's cut is 255);
    - later looks: none before the set-up; two per transfer, the surface referenced twice more and let go after each look; the thread call armed for the earliest pending, armed again after each run and after a run with nothing due; a surface that cannot be mapped (`mapped=0`); 20 looks with 16 slots, 4 dropped and counted, every slot free at the end.
  - **Kernel 116** (`rebuild.sh 116`; `ATH11K_SYMBOLS=805`). 1,859 warnings against 943: the scaler file was compiled again for the first time since these counts were kept, and brings its system headers' `-Wreserved-identifier` (1,705 in all) and its own old ones (the metaclass macros, an old `%x` given an `IOReturn`). None from the new header or the new lines. Unmuted prelink `500695ce…`.
- **Run 127's image:** `out/kebab-p116g5.img` (`8fe9f926…`, 74,199,040 B): run 126's with kernel 116; ADT, trust cache, kernel arguments and firmware unchanged. Record `payload-p116g5.json`, which differs from 126's only in the payload's and the kernel's hashes.
- **Run 127** (owner: "Yes, run 127"; `out/kebab-p116g5.img` flashed to `boot_b`; `logs/p127.log`): **"Black"** (owner). Generation 5 mounted, the chain's 21 steps passed, no fault, no recovery, no panic. 0085's lines work.
  - **SpringBoard's three copies, all within a minute of the boot, none during the pulls:**
    - **n=1:** its full-screen surface 13 to 282 × 609 (then that to 94 × 203): **the source empty**, every sample zero, at the copy and still 100 ms and 1 s later; `dirty=0` throughout.
    - **n=3:** surface 63 to 282 × 609 (and on to 94 × 203): **empty** too, at the copy (`dirty=1`), 100 ms and 1 s later (`dirty=0`).
    - **n=5:** surface 105 to 787 × 1705: content, a dark grey (B/G/R/A 37/36/47/255, 4.8 % of samples opaque black), the same later.
  - **So the copies for the blurred backdrop were made from pictures nobody had drawn**, and stayed undrawn: not a copy made a moment too early, as 0085 set out to test. (The 282 × 609 → 94 × 203 copies' own `COLOUR` lines did not reach the console; their `LATER` lines did, empty.)
  - **`ACCEL?` after the pulls (display off by then):** kind 0, writable full-screen IOKit surfaces: 8 imports, **one freed blank after 70 ms**, mapped writable by a submission: a full-screen surface the GPU was given to draw into and left empty, as on run 126b (16 ms). Run 126 (navy throughout) had none.
  - **When the snapshots were taken, against the wallpaper's drawing** (line numbers in each boot's log; `KEBAB SURF: CollectionsPoster create` marks the wallpaper extension making its surfaces, once a boot, after the display's second power-on):
    - **127 (black):** surface 13 made at 7869 and copied at 7896, **before the extension's first surface (7961)**; surface 63 made at 8190 and copied at 8244, **while the extension was still making them** (to 8224).
    - **126 (navy throughout):** all three snapshots (8954, 9165, 10629) **after the extension had made its surfaces** (7702–7826).
    - **126b (navy, then black):** the first snapshot (7749) before the extension's surfaces (7908–7973), the second (8618) after. **This does not fit** if the sheet shows the latest snapshot: it would be black first, then navy. Not explained yet.
  - **The picture so far:** SpringBoard renders a full-screen picture (through backboardd's GPU, it seems: the blank full-screen import) and shrinks it to 282 × 609 and 94 × 203 for the moving sheet's blurred backdrop. Rendered before the wallpaper has drawn anything, it is empty, and the sheet is black. A slow GPU (pipelines of up to 2.8 s at first use) delays the wallpaper's first frame and makes this more likely, which fits the black boots being the slower ones more often than not.
- **Run 127, woken and pulled again** (the owner: **"Still black"**): the display came on (`FB POWER: request=1`), the owner touched and pulled, the display went off again. **No new snapshot:** no scaler copy, no new SpringBoard surface. Waking does not make SpringBoard take one.
  - **Every boot takes its three full-screen snapshots in its first minutes and never again** (log lines of the three copies, then of the display's power-ons):
    - 122 (normal): 9292, 9522, 11560; power-ons 4909, 7431, 9322
    - 123 (black, still black hours later): 7847, 8111, 9802; power-ons 5609, 6703, and one at line 1,994,352 with no copy after it
    - 124 (black): 8750, 11341, 13187; 125 (normal): 8604, 9734, 10124; 126 (navy): 8959, 9217, 10658; 126b (navy, then black): 7800, 8634, 10246; 127 (black): 7897, 8245, 9172
  - **So the black is fixed by what those first snapshots catch**, which fits "decided per boot, holds for the whole boot". Whether they catch the wallpaper is a race in the first minutes: on 124 (black) the first copy came 17 lines after the wallpaper extension's last new surface, on 122 (normal) 8 lines after. Log lines are not time, and making a surface is not drawing it, so the console cannot settle the race.
- **The unified logs of runs 126 (navy) and 127 (black)** (owner: "Yes, pull the logs"; pulled in run 127 over the console with `LOGGET`: Persist `0127`, `0128`, Special `0138`, `0139` for 126; Persist `012b`, `012c`, Special `013c`, `013d` for 127; timesync and the two boots' own shared-cache string files; 11 files, about 2.5 minutes, every CRC good. The big shared-cache strings, `version.plist` and the format-string folders reused from run 123's archive. `logs/p126archive`, `logs/p127archive`, on the Mac `~/kebab/logs/p126.logarchive`, `p127.logarchive`, all gitignored). 1,185,495 and 989,205 events. Read with runs 120, 122 and 123's (already on the Mac). Only format strings, process ids, library names, counts and times were read. Scratch scripts: `snaptime.py`, `pbui.py`, `lives.py`, `before.py`, `death.py`.
  - **Our kernel's `KEBAB` lines are in the unified log, with times.** So the console's line order can be read as time. The two 282 × 609 → 94 × 203 `COLOUR` lines the console lost in run 127 are there: both empty.
  - **What the snapshot is:** SpringBoard's PaperBoardUI logs `[%@] Snapshotting poster...` twice a boot, each time 0.1–0.3 s before a 1125 × 2436 scaler copy. It is **SpringBoard's snapshot of the wallpaper (the "poster")**, shrunk to 282 × 609 and 94 × 203 for the moving sheet. The third copy (to 787 × 1705) is an app snapshot (`FBSSceneSnapshotRequestTypePerform`), not related.
  - **The wallpaper extension starts twice in every boot.** CollectionsPoster's first instance ends after 4–5 s while still loading its collections (no error logged, no crash report). SpringBoard starts a new one as it finishes its own launch (`didFinishLaunching`), invalidates the old poster scene, and connects the new one. The new instance makes its surfaces (43–52 `KEBAB SURF: CollectionsPoster create`) within about 1.3 s.
  - **The extension only draws inside a render session** (PosterKit's `Extending render session for reason: %@`). The first one starts when the display powers on or at the first touch.
  - **Per boot** (seconds from the log's first event):

    | Run | Sheet | Poster surfaces made | Poster snapshots | First render session | Display power-ons |
    |---|---|---|---|---|---|
    | 120 | black | 54.32–55.60 | 53.29, 55.71 | 105.07 (first touch) | 28.76, 39.30 |
    | 123 | black | 55.59–56.83 | 54.86, 56.94 | 86.82 (first touch) | 32.17, 41.58 |
    | 127 | black | 56.26–57.28 | 55.39, 57.25 | 111.00 (first touch) | 29.87, 41.10 |
    | 122 | normal | 50.52–51.30 | 51.35, **56.23** | **52.83** (display on 52.78) | 25.63, 36.98, 52.78 |
    | 126 | navy | 64.64–65.62 | **77.96, 79.60** | **74.56** (display on 74.52) | 30.36, 40.90, 74.52 |

  - **The rule in all five:** **black when SpringBoard's last poster snapshot is taken as the new extension finishes making its surfaces, before it has drawn.** The snapshot comes 0.1 s after the last surface, or 30 ms before it. No render session starts until the first touch 30–55 s later, and the snapshot is never taken again. **Not black when the display came on after the extension was set up**: a render session started at once, and the last snapshot came 3.4 s into it (122 and 126 alike). 122 also had a snapshot at the burst (51.35), but its second, after the display-on, replaced it. In 126 the display was off through the extension's start, so no snapshot came until the owner woke the phone and pulled.
  - **So what makes a boot black is when the display is woken**, against a 0.1 s race SpringBoard loses here whenever the display is on through the restart. It is not the GPU dropping work. Run 124 fits too (console order: both poster snapshots while the display was off, after the extension's surfaces, before any power-on). Run 126b's order (navy, then black) is still unexplained; its logs (Persist `0129`, `012a`, Special `013a`, `013b`) are still on the phone.
  - **On a real iPhone X** the extension would have its first frame drawn long before SpringBoard looks. Here the first instance needs more than 5 s to load, and the second has drawn nothing 0.1 s after its surfaces. That slowness is the root; SpringBoard's single snapshot makes it last the whole boot.
- **Run 127, appearance switched** (the owner switched Light ↔ Dark and pulled: **"Still black"**). The display came on, 11 touches, off, on again. **No scaler copy at all**, so SpringBoard took no new poster snapshot: an appearance switch does not make it look again. (`KEBAB SURF` creates can't show either way: they stop after the first 64 a boot.)
- **Run 127, a different wallpaper** (the owner chose a dynamic one, then pulled: **"now it's gray in the middle"**, not black). **SpringBoard took four new poster snapshots** (scaler copies n=8, 10, 12, 14, each 1125 × 2436 to 282 × 609, and on to 94 × 203), plus two app snapshots (n=6, 7, to 787 × 1705, with content at the copy).
  - **Every new poster snapshot was empty when the scaler copied it** (every sample zero) **and had content 100 ms or 1 s later**:

    | Copy | At the copy (`dirty`) | 100 ms later | 1 s later |
    |---|---|---|---|
    | n=8 | empty (38) | (line lost) | blue, opaque (B/G/R 188/112/18) |
    | n=10 | empty (42) | blue, opaque (188/112/18) | the same |
    | n=12 | empty (95) | near black, opaque | the same |
    | n=14 | empty (43) | (line lost) | dark, opaque (13/22/25) |

    The 282 × 609 and 94 × 203 copies stay empty: they were made from the empty source.
  - **So here the GPU drew the snapshot after our scaler had copied it: a race, in our code.** On Apple's hardware the scaler waits for the GPU's writes to a surface; our CPU stand-in (`KebabSoftwareScaler.cpp`, 0031/0032) copies at once. Its writes do reach the GPU (an import's pages are cleaned before every submission), but nothing waits for the GPU's writes to the source, and nothing invalidates the CPU's cached view of them. The framebuffer's swap has done both since 0077 (`kebab_gpu_surface_ready()`).
  - **The boot-time black is still the other thing**: those sources stayed empty 1 s later with `dirty=0`, and the GPU import freed blank. A wait would not have filled them. Two causes then: the race after a wallpaper change (ours, fixable), and the early snapshot at boot (the extension's slow first frame).
- **0086 (`tools/patch-kebab-scaler-wait.py`, `local-changes/0086-kebab-scaler-wait.patch`; owner: "Yes, build it"): the CPU scaler waits for the GPU's writes to its source before it copies.** No GPU command and no register: it only waits on fences of work already submitted, and cleans and invalidates the source's pages, as the framebuffer's swap has since 0077.
  - **Where:** a new header, `iokit/Kernel/arm/KebabScalerWait.h`, included once by `KebabSoftwareScaler.cpp` after 0085's. In `transform()`, before the colour of the source and the copy: `kebab_gpu_surface_ready(s->memory, the scaler's kernel mapping of the source, its length, 200 ms, &note)`. Whatever it returns, the copy is made: a copy may come before the GPU finished, never refused. The flush goes through the scaler's read-only mapping (DC CIVAC needs only read permission).
  - **`struct kebab_gpu_surface_note`** moves from `KebabNativeA650Surface.h` to a new header, `KebabGpuSurfaceNote.h`, which both include; nothing else in the GPU core changes.
  - **Per transfer, a new line before its `COLOUR` line**, with the same number: `KEBAB SCALER WAIT: n= src= result= dirty=before,after looked= busy= imports= apart= fence= waited=W,USus stuck= flushed=F,USus marked= all=`. `result` 0, or ETIMEDOUT 60, ENXIO 6, EBUSY 16, EAGAIN 35; `imports` the dirty imports looked at, `apart` a flag, 1 when none of them has a page in the source (corrected after run 128: not a count), `fence=0` none had one (nothing to wait for). The `COLOUR` line's `dirty=` is now the count after the wait. The `LATER` looks stay: content later where the copy was empty now means the render was not yet submitted when SpringBoard called the scaler.
  - **Host test** (`tools/host-tests/scaler-wait/`: `test.cpp` and `build.sh ARM_DIR`; the patched tree's own headers, stand-ins for the kernel's calls, under ASan and UBSan). All pass: the wait gets the surface's memory, the mapping's address and length, and 200 ms; the count read once before and once after; the note kept, a timed-out wait's error kept as a number, nothing of an earlier note left when the answer does not fill it; the line with every count at 10 digits is 240 bytes (the kernel's printf cuts at 255).
  - **Kernel 117** (`rebuild.sh 117`; `ATH11K_SYMBOLS=805`, prelink and loader check passed). 1,853 warnings, none from the new code.
- **Run 128's image:** `out/kebab-p117g5.img` (`0bf4d020…`, 74,199,040 B): run 127's with kernel 117 (prelink unmuted `94dc598c…`); ADT, trust cache, kernel arguments and firmware unchanged. Record `payload-p117g5.json`.
- **Run 128** (owner: "Yes, run 128"; `out/kebab-p117g5.img` flashed to `boot_b`; `logs/p128.log`): **"The phone freezes"** (owner): **backboardd crashed** during the pulls, and the UI was restarted. Generation 5 mounted, the chain's 21 steps passed, GPUSERVE up; `ACCEL?` clean (no fault, nothing lost, no recovery; pipelines 58, 3.3 s in all, the slowest 1.27 s; no full-screen import freed blank this time).
  - **The boot's poster snapshot had content** (copy n=1: opaque, very dark, B/G/R 0/1/1, 47 % of samples pure black): the dynamic wallpaper the owner chose at the end of run 127, its first frame. 0086's wait found no GPU work pending on it (`fence=0`); the `LATER` looks the same.
  - **One more poster snapshot later, during use (n=4): 0086 waited and the copy has content.** `fence=21920 waited=1,1853us flushed=1,713us`, then the source and both copies dark (15/13/20, opaque). (`dirty` went 81 → 0 across that wait: not explained.)
  - **The crash** (about 100 touches into use, right after a swipe up from the bottom edge): `KEBAB RUNTIME EXIT: name=backboardd pid=57 signal=11 … exception=1 code=0x1 subcode=0x112b60000`: a bad access at a **page-aligned address**, as when a read runs just past the end of a mapping. Frames 0–2 in one image near `0x106…`, 3–9 in another near `0x104…`, 10–11 in the shared cache (a dispatch queue's worker). backboardd's own image is at `0x1005d4000`, so frames 0–9 are in images loaded later: the GPU plug-in's (houji's plug-in, metal2vulkan, Turnip). **No GPU-side line before it**: no refusal, fault, recovery or failed map in the 1,500 console lines before.
  - Not runs 109 and 110's crash: those were null reads (`subcode=0`) after Turnip's maps were refused.
  - **After it:** RunningBoard killed SpringBoard (backboardd gone), a new backboardd (pid 536) started and drives the display; the phone answers the power key. The owner saw this as a freeze.
  - **Cause or coincidence open:** the first backboardd crash since run 110, on the first boot with both 0086 and the dynamic wallpaper. 0086 runs in SpringBoard's call to the scaler, and changes only the kernel's waiting and cache upkeep; it touches nothing mapped in backboardd. A new kind of wallpaper takes new paths in backboardd's renderer. The console cannot say which image or function faulted: it prints the frames' addresses but not the images they belong to.
- **Run 128's unified log** (owner: "Yes, pull the logs"; pulled over the console: Persist `012e`, `012f`, Special `0140`–`0142`, timesync and the boot's own shared-cache strings; 7 files, every CRC good; `logs/p128archive`, on the Mac `~/kebab/logs/p128.logarchive`, gitignored). 1,123,361 events; the crash at 293.9 s after the log's first event. Format strings, counts and times only. Scratch script `lastwords.py`.
  - **backboardd's last messages:** touch and backlight lines, and **CoreAnimation's `nil buffer from memory: [b:%08lx o:%04lx l:%06zx], w:%u h:%u bpr:%zu bpi:%zu`, three times within 3 ms, 1.87 s before the crash.** CoreAnimation asked Metal for a buffer over a block of memory and got none. **Never logged in runs 120, 122, 123, 126 or 127.**
  - **`ACCEL?` after the crash names the refusals** (`KEBAB ACCEL: refusal`, kernel milliseconds since boot, both first from pid 57):
    - **`BoImport` (method 16), `kIOReturnNoResources`, 3 times at 342,110–342,113 ms**: the three nil buffers.
    - **`BoAlloc` (method 2), `kIOReturnNoResources`, 6 times at 332,178–343,981 ms.** The last is 1.87 s after the imports: **the crash came at the sixth refused allocation**, and the refusals began 11.8 s before it.
  - **What refuses with `kIOReturnNoResources`:** on `BoAlloc`, only the decoder's handle table (`KGDSlot()`, `KebabGpuAbiDecoder.h`): it doubles from 64 up to `KGD_HANDLES_MAX` = **4,096 live objects a connection**, and returns none once full. The allocator's own failures are `ENOMEM` (`kIOReturnNoMemory`, the pin limits included), `EFAULT` or `EIO`; tables cover the whole window since 0076. So **backboardd's connection most likely held 4,096 live objects**: GPU objects created faster than they were freed.
  - **GPU memory mapped** (`maps; leaves`, 4 KiB pages): 112,992 (441 MiB) at the first `ACCEL?` (138 s of serving), **a peak of 380,264 (1.45 GiB) before the crash**; 86,808 (339 MiB) for the new backboardd 5 minutes after. Consistent with objects piling up in backboardd 57.
  - **The crash is then the plug-in stack failing on a refused allocation**, as in runs 109 and 110 (refused maps then). Turnip and metal2vulkan return the failure up; something reads past a buffer it did not get.
  - **0086 is very likely not the cause:** it makes no GPU objects and touches nothing in backboardd. The dynamic wallpaper, new this boot, keeps backboardd drawing new frames, so a leak shows within minutes; with still wallpapers earlier boots ran for hours.
- **0087 (`tools/patch-kebab-gpu-census.py`, `local-changes/0087-kebab-gpu-census.patch`; owner: "Yes, build it"): each process's GPU objects counted, and a crash's addresses named by their mappings.** Counts and log lines only: no GPU command, no register, no change to what any call returns.
  - **The decoder's counts** (`KebabGpuAbiDecoder.h`, `struct KGDCount` in each connection, under its lock): objects made, refused by the core, freed (BoFree), by kind (allocations, imports); held now and their bytes, with peaks; bytes made over the connection's life; and `KGDSlot()`'s refusals, at the cap (`full`) or with a table that could not grow (`grow_failed`).
  - **The census** (new header `KebabGpuCensus.h`): the counts, plus the objects held now by kind, size class (up to 16 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB, 16 MiB, 64 MiB, more), mapped or CPU-mapped, and the three commonest exact sizes. It is taken under the connection's lock and sorted after (heapsort: no allocation). Five lines, the longest 232 bytes:
    - `KEBAB GPUSERVE: conn N WHY; pid= name= age_s= state= live= peak= cap= full= grow_failed= calls= refused=`
    - `conn N objects; allocs= live= refused= imports= live= refused= frees= released= mapped=A,I cpu=`
    - `conn N kib; alloc= peak= made= import= peak= made=`
    - `conn N sizes; a=… i=…` (eight counts each)
    - `conn N top; a=KIBkxCOUNT,… of DISTINCT i=… of DISTINCT`
  - **When it prints** (`KebabGpuUserClient.h`): the user client keeps 8 records, one per connection, with the opener's pid and name. A closed connection's census stays until its record is wanted for a newer one.
    - Console `ACCEL?` prints every record after GPUSERVE's lines (`open` or `closed`), with a `conns; records= open= unrecorded= max=` line.
    - A connection prints its own census when its peak reaches 512, 1,024, 2,048, 3,072 and 4,096 objects (`peak`), at its first refusal for a full table (`full`), and at its close, before its objects go back (`closed`). So a climb and a crash record themselves, with no `ACCEL?` needed.
    - Lock order: the records' lock, then a connection's. The decoder never takes the records' lock.
  - **Crash lines** (`bsd/kern/kern_exit.c`, the selected daemons' first exit):
    - Each `KEBAB RUNTIME PC` line adds the mapping the PC falls in (`in=1`), or the next one above it: `region=start+size off= tag= prot=cur/max sub= file=`.
    - `file` is the last path component of the file behind the mapping, with any run of 12 or more hex digits and dashes shown as `*`; `sub=1` is the shared region.
    - A bad access adds two `KEBAB RUNTIME FAULT: pid= addr=` lines: the mapping of the byte below the fault address (`below`) and of the address itself (`at`). Run 128's page-aligned address would have shown whether it was the end of a surface's mapping.
    - The calls are the ones `proc_pidregionpathinfo()` makes (`fill_procregioninfo()`, `vnode_getwithvid()`, `vn_getpath()`); the exiting process's map is still whole at `proc_prepareexit()`.
  - **Host test** (`tools/host-tests/gpu-census/`: `test.cpp` and `build.sh XNU_TREE`; the patched tree's decoder and census over a model core, and `kebab_runtime_file()` lifted out of `kern_exit.c`, under ASan and UBSan). All pass:
    - Real calls: 19 allocations of four sizes and 6 imports of two, some mapped, one CPU-mapped, three freed, one freed twice (refused, not counted).
    - Every count, size class and commonest size is as expected; each of the five lines matches its expected text.
    - The close brings every count held back to zero; a closed connection's census holds nothing.
    - A full table: 4,096 objects, then two allocations and an import refused as `full=3`, none as the core's; one freed makes room.
    - The core's refusals are counted apart from a full table; a table that could not grow counts `grow_failed`.
    - The sort is checked against `std::sort` 400 times (up to 4,096 words); the commonest sizes are checked against a reference.
    - The five lines with every number at its largest: 232 bytes at most.
    - File names: the last component kept, UUIDs and long hex runs masked, unprintable bytes shown as `?`, cut at 39 characters, nothing written past the buffer.
  - **Kernel 118** (`rebuild.sh 118`; `ATH11K_SYMBOLS=805`, prelink and loader check passed): the Mac's patched files are byte for byte the host-tested ones. 1,907 warnings against 1,853, all from `kern_exit.c` being compiled again (its existing macros, and the existing `RUNTIME EXIT` line's `cs=0x%x` given a 64-bit value); none from the new code but C99-compatibility notes.
- **Run 129's image:** `out/kebab-p118g5.img` (`26dae048…`, 74,199,040 B): run 128's with kernel 118 (prelink unmuted `58071940…`); ADT, trust cache, kernel arguments and firmware unchanged. Record `payload-p118g5.json`.
- **Run 129** (owner: "Yes, run 129"; `out/kebab-p118g5.img` flashed to `boot_b`; `logs/p129.log`; `ACCEL?` every 3 minutes from the console): **backboardd leaked GPU allocations until its table was full, then crashed: "freezes"** (owner). Generation 5 mounted, the chain's 21 steps passed, GPUSERVE up as in run 128.
  - **The climb** (backboardd 57's second connection; its first, opened at device creation, closes empty after 3 calls in every boot). Live objects by the connection's age:

    | age | live | allocations made / held | imports made / held |
    |---|---|---|---|
    | 8 s | 36 | 34 / 34 | 2 / 2 |
    | 42 s | 512 | | |
    | 65 s | 1,024 | | |
    | 202 s | 1,132 (peak 1,177) | | |
    | 284 s | 2,048 | | |
    | 382 s | 2,728 (peak 2,925) | 2,766 / 2,726 | 2,665 / 2 |
    | 570 s | 3,072 | 3,034 / 2,819 | 3,828 / 253 |
    | 577 s | 4,096 | 4,052 / 3,835 | 3,847 / 261 |

  - **It is allocations (BoAlloc) that are not freed:** 4,052 made, 217 freed. Imports come and go (3,847 made, 261 held). Every allocation held was GPU-mapped and CPU-mapped.
  - **What was held at 4,096:** 1.41 GiB of allocations. By size: 2,637 of 16 KiB, 419 of 512 KiB, 347 of 256 KiB (15 exact sizes; by class 2,637 up to 16 KiB, 300 up to 64 KiB, 431 up to 256 KiB, 446 up to 1 MiB, 2, 2, 17 between 16 and 64 MiB).
    - 16 KiB is Turnip's first block for a command stream (4,096 dwords), and its streams grow by doubling, so the 256 and 512 KiB ones fit grown streams. The likeliest leak is command buffers, or their streams, that are never freed or reset.
  - **Not a steady leak but bursts:** between 382 and 570 s, the 16 KiB objects went from 1,790 to 1,771 while the 512 KiB ones rose. **From 570 to 577 s, about 1,000 allocations in 7 seconds** (866 of them 16 KiB), after several quick swipes mid-screen and a swipe up from the bottom edge.
  - **The crash, at the first refusals for a full table** (`full=1`, then 2 at the close): `KEBAB RUNTIME EXIT: name=backboardd pid=57 signal=11 … exception=1 code=0x1 subcode=0x0`, **a read through a null pointer** (no FAULT lines: address 0). The new crash lines named every frame's file; looked up with `atos` in our builds (generation 5 carries `metal-kebab4`, the hj-0004 plug-in, SHA-256 `6bdda9bf…`; Turnip's frames in its unstripped build-directory copy, the same build by its build ID):
    - 0–2, `libvulkan_freedreno.dylib` (Turnip): `tu_emit_subpass_begin<A6XX>+0x360` ← `tu_CmdBeginRenderPass2<A6XX>+0x53c` ← `vk_common_CmdBeginRenderPass+0x40`.
    - 3–9, `NativeAdrenoMetal`: `metal2vulkan_runtime::render::pass_steps::PassSteps::begin` (pass_steps.rs:225) ← `RenderLowering::end_pass` (render.rs:5318, 5331, through `EncoderCore::command`) ← `RenderLowering::end_encoding` (render.rs:3900) ← `RenderCommandEncoder::end` (deferral.rs:851) / `end_encoding` (render.rs:10833) ← `nmb_encoder_end` ← `-[NBEncoder endEncoding]`.
    - 10–11: the shared region (dispatch).
    - Turnip, beginning a render pass for a deferred encoder's end, could not grow its command stream and wrote through a null stream pointer: it does not survive an allocation refused mid-recording.
    - **Run 128 crashed on the same path:** its frames 6–9 sit at the same offsets in the plug-in (`+0x416700`, `+0x446794`, `+0x51808`, `+0x1ea14` from a base of `0x1045c0000`).
  - Then RunningBoard killed SpringBoard (`backboardd respawn`) and backboardd came back as pid 759.
  - **The gray after a wallpaper change** (owner, before the freeze: "changed to a color one, gray for the first few pulls then normal after that"): every scaler copy after the change had content (the new colour, `bgra=254,171,115`, in both the 282 × 609 and the 94 × 203 copies). SpringBoard made the new backdrop only after the first pulls, so those showed the old one. Its snapshot came late; no empty copy this time.
- **The leak, found in the sources** (owner: "Yes, look for it"; read-only, the tree the plug-in is built from, `~/kebab/work/src/houji/.deps/metal2vulkan`, and houji's Turnip in `~/kebab/work/src/mesa`). **It is the runtime's spare command pools: a high-water mark that never goes down.**
  - **metal2vulkan never releases a command pool while the device lives** (`metal2vulkan-runtime/src/spares.rs`, its module notes and `Spares::give_command_pool`, "Never released here"):
    - a Metal command buffer takes a spare pool of its queue family, or makes one where none is free;
    - when it completes, or is dropped, it gives the pool back with every Vulkan command buffer the pool ever made (`CommandPool::made`), and they are reused at the next take by their begin's implicit reset;
    - giving back also makes the pool a secondary command buffer if it has none (`stock`), and a primary may be begun ahead (`begin_ahead`).
  - So the device keeps as many pools as Metal command buffers were ever uncompleted at once (up to 64 a queue, `queue.rs`; the bridge gives every queue 64, `newCommandQueueWithMaxCommandBufferCount:` ignores its count). Each pool keeps as many Vulkan command buffers as its busiest user needed.
  - The notes say why: it used to release a pool given back past 8 spares, or one that had made more than 64 command buffers. That was removed because `vkDestroyCommandPool` on NVIDIA's driver 615.71.09 sometimes never returned. That doesn't apply to Turnip.
  - **Turnip turns each kept command buffer into kept memory objects** (`tu_cmd_buffer.cc`, `tu_cs.cc`):
    - each command buffer has up to seven command streams, starting at 4,096 dwords (16 KiB), or 2,048 for the tile-store and sub streams;
    - a stream that fills takes a new block twice the size;
    - a reset keeps each stream's last, largest block (`tu_cs_reset`).

    So a kept command buffer holds a 16 KiB block per stream it has used, or a 256 or 512 KiB one once grown. That is run 129's census: 2,637 of 16 KiB, then 32 KiB to 1 MiB in falling numbers.
  - **Why the bursts:** a heavy stretch (swipes, many passes a frame, the GPU behind) keeps more command buffers uncompleted at once, and uses more Vulkan command buffers in each. That makes new pools and grows the old ones, and none of it is given back. Run 129's 1,000 allocations in 7 s came after quick swipes.
  - **Not the cause:**
    - houji's BO cache (`tu_knl_darwin.cc`, the plug-in's `BO reuse` row): 3,700 BOs put back, 3,404 reused, 187 evicted, 109 cached (28.5 MB), so it keeps little;
    - the descriptor pools: bounded already, 256 spares and 2^18 descriptors.
  - **The 1.06 GiB is something else:** the 17 objects between 16 and 64 MiB are the runtime's own memory blocks (`memory.rs`, `BLOCK_BYTES` 64 MiB), what its live buffers and textures are placed in. Few objects but most of the bytes; a separate question for later.
- **hj-0005: the spare command pools bounded again** (owner: "Yes, build hj-0005"; `local-changes/hj-0005-spare-command-pool-bound.patch`, 176 lines). Built on the Mac; nothing on the phone yet.
  - **Where:** metal2vulkan-runtime's `spares.rs` (and its tests) only, in a copy of the assembly, `~/kebab/work/build/m2v-hj0005`. The assembly in houji's `.deps` is untouched; the copy's `.kebab-assembly.json` names the patch.
  - **The change:** `Spares::give_command_pool` releases a pool given back instead of keeping it (`release_in_section`, as the descriptor pools past their bounds already are):
    - where 8 spares of its queue family are kept already (`COMMAND_POOLS`);
    - or where it made more than 32 command buffers, of both levels, a primary begun ahead counted (`COMMAND_BUFFERS`; the checks are `keeps` and `room_for`).
  - **Details:**
    - A pool that will be released is not stocked with a secondary first.
    - The room is checked again under the spares' lock once the pool is stocked, so threads giving back at once keep no more than 8.
    - A pool taken out to begin a primary ahead comes back unbounded, as before.
    - The release runs on the thread that completed the command buffer, at the unchanged call sites (under the command buffer's own state lock, with no lock of the spares held). Nothing of the pool is pending there. A command buffer of it still recording may be freed with it: Vulkan asks only that none is pending.
    - The comment at the call site ("never released on this thread") is in a file from houji's overlay and is left as it is; the module notes in `spares.rs` say what changed.
  - **Host test** (`tools/host-tests/hj-0005-spares/`): the patched `spares.rs` compiled alone against stand-ins. `descriptor_arena.rs`'s `SetNeeds` and `Room` are lifted from the tree; the stand-in device records what is made, reset and released.
    - It runs the runtime's own 9 spares tests, the new bound test among them.
    - It adds 4 tests through `give_command_pool` itself:
      - the 9th spare of a family is released and not stocked; another family's is kept; there is room again after a take;
      - a pool past 32 is released with room left;
      - an unsettled pool is kept and reset by its taker;
      - 8 threads giving back 4,000 pools keep at most 8, and none is released twice.
    - Results: 13 pass, no warnings, offline with Rust 1.98.0.
    - The runtime's own test build was not run: it needs `metal2vulkan-devtools`, which the sparse assembly lacks, and fetching it is a download.
  - **An unasked download, undone:**
    - A first `cargo test` in the runtime copy made rustup install Rust 1.98.1, 455 MB from Rust's server. The tree's `rust-toolchain.toml` pins that version, and `CARGO_NET_OFFLINE` does not stop rustup.
    - The owner chose to delete it ("Delete it, continue"); `rustup toolchain uninstall` left 1.98.0 as it was.
    - Every cargo call now names `+1.98.0` and sets `RUSTUP_AUTO_INSTALL=0`.
  - **The plug-in:** `build-metal.py` as for hj-0004, with `--runtime ~/kebab/work/build/m2v-hj0005`; output `~/kebab/work/build/metal-kebab5`; offline, and no toolchain installed.
    - The build record differs from hj-0004's only in the runtime archive's hash (`f230a7d0…`) and the plug-in's.
    - The same 2 warnings and the same 444 imports (the lists are identical).
    - Info.plist, Turnip, `_CodeSignature/CodeResources` and the clients file are byte-identical.
    - The dSYM has the new `room_for` and one more `keeps`.
    - 24,943,760 bytes, cdhash `7890257a…`, SHA-256 `950be57d…`. Record `build-records/metal-build-5.json`.
    - Its `runtime_id` is still the lock's (hj-0001's sparse path); the archive hash is what tells the two runtimes apart.
  - **Owner module generation 5:** rebuilding generation 4 first gave it byte for byte. `work/payload/kernel.macho-app-owner5.trustcache`: 68,588 B, `d95194de…`, entries `7890257a…` and `e148c441…`. It passes the ValidTrustCaches port and differs from generation 4 only inside the owner module (34 bytes). Record `build-records/trust-bundle-owner5.json`.
  - **Overlay generation 6:** generation 5's 8 entries with only the plug-in changed. Files 42,222,419 B; manifest 716 B (`9a1d16e0…`), stage record 64 B (`f8431720…`), blob 13,296,648 B (`84be6f09…`). On the phone: `/private/preboot/.hios-gpu-6`; generations 1–5 stay beside it. Record `build-records/gpu-overlay-6.json`.
    - **Host test:** 0072's test as for generation 5, with generation 6's real files: 591 checks passed; staged, rechecked (`PASS (8 names listed)`) and mounted.
  - **ADTs** (`build-records/adt-gpu-overlay6.json`), made as generation 5's from the same inputs. Each differs from generation 5's only inside the overlay records (71 and 35 bytes): staging `03bdad29…`, normal (switch 2) `a3135745…`.
  - **Images** (kernel 118, owner module 5):
    - **130a, staging:** `out/kebab-p118g6stage.img` (`69cbc99f…`, 88,797,184 B): run 121a's arguments with a fresh clock, on kernel 118. Records `payload-p118g6stage.json`, `boot-tail-p118g6stage.json`.
    - **130b, normal:** `out/kebab-p118g6.img` (`b46c4a66…`, 74,199,040 B): run 129's image with the generation-6 ADT and owner module 5; the same kernel and arguments. Record `payload-p118g6.json`.
    - The kill switch: run 129's image `out/kebab-p118g5.img` (generation 5 stays on Preboot).
- **Runs 130a and 130b** (owner: "Yes, run 130").
  - 130a stages generation 6 and panics deliberately; 130b boots it.
  - `ACCEL?` after the boot and every 3 minutes; it prints each connection's census (`conn N open` lines). The monitor watches the `peak`/`full`/`closed` lines, crashes and panics.
  - The owner uses the phone as in run 129: pulls, quick swipes, the wallpaper.
  - **Pass:** backboardd's live objects stay far under 4,096 and fall back after bursts (run 129: 1,132 at 202 s, 2,728 at 382 s, full at 577 s), with no RUNTIME EXIT.
  - The plug-in's `commit-to-complete` against run 129's (mean 68 ms) tells whether making pools anew costs anything visible.
  - Turnip's crash on a refused allocation mid-recording (`tu_emit_subpass_begin`) is a second, smaller fix: with the bound it should not be reached.
  - **Later, the root of the boot-time black:** a faster first frame from the wallpaper extension. On a real iPhone X it would have drawn long before SpringBoard looks; here its first instance needs more than 5 s and the second draws nothing until a render session. The levers are the ones already listed for the low FPS: the GPU clock (asked first) and the first-use pipeline time.
- **Run 130a** (`out/kebab-p118g6stage.img`; `logs/p130a.log`): **passed.** boot_b read whole with the header seen; the compressed SHA-256, the archive and every file matched; `WRITTEN (0) under /private/preboot/.hios-gpu-6: directories 3 made, 0 there; files 6 written (42222419 bytes)`, `PASS (8 names listed)`, the durable flush (0, 0), the deliberate panic.
- **Run 130b** (`out/kebab-p118g6.img`; `logs/p130b.log`; `ACCEL?` every 3 minutes): **the leak is gone.** Generation 6 mounted (8 names listed), the chain's 21 steps passed, GPUSERVE up. The owner used the phone, the wallpaper gallery among it.
  - **backboardd's live objects** (pid 57, conn 1), against run 129's at about the same age:

    | Age | Run 130b | Run 129 |
    |---|---|---|
    | 40 s | 225 (peak 385) | 512 |
    | 225 s | 226 | about 1,132 (202 s) |
    | 344 s | 1,024 (a burst) | about 2,048 (284 s) |
    | 405 s | 864 (peak 1,106) | 2,728 (382 s) |
    | 585 s | 392 | 4,096 at 577 s, then the crash |

    The count now falls back after a burst. No RUNTIME EXIT of any process, no fault, no panic; the table never full.
  - **What it costs:** pools made anew go through houji's BO cache. In about 10 minutes, 59,287 BO requests: 44,273 reused, 15,014 new, 14,634 evicted (run 129, 577 s: 6,334, 3,404, 2,930 and 187). Commit-to-complete averaged 110 ms (run 129: 68 ms), but the GPU's own span averaged 30 ms (36 ms) and the host's submit span 8.0 ms (6.1 ms). The workloads differ (the gallery's pipelines: up to 904 ms each), so the two runs don't settle whether the remaking costs anything visible. A bound of 16 spares a family would halve the remaking if it does.
  - **The owner:** "a lot of included wallpaper/theme sets are not rendering correctly, and the freeze mostly come from here if I try to use one of them"; the gallery's photo shows Weather's previews drawn, Astronomy's and Emoji's gray or empty. "I'd like to mitigate the speed and optimization issues first … Unless these are related I'd like to move on for now."
    - **Most likely not related to the speed:** only backboardd may use the GPU (`NativeAdrenoMetal.clients`), and only backboardd opened the accelerator this boot. The posters are drawn by their own extension processes. Astronomy's is a rendered 3D scene, which needs a Metal device those processes don't get; Emoji's empty preview may have another cause. To be checked when the wallpapers come up again: what those processes ask of Metal, and whether to list them as clients.
- **The speed: where the time goes** (run 130b's table, about 10 minutes):
  - The GPU's own time is the largest part of each command buffer: 30 ms on average, 242 ms at most (`GPU timestamp-span`). The host's submit is 8 ms; the rest of commit-to-complete (110 ms) is command buffers waiting behind earlier ones. Turnip's Darwin backend waits on the CPU before each submission, so the GPU also idles while the host submits (runs 113–120's finding).
  - First-use pipeline making stalls the screen that needs it: 184 pipelines in 3.7 s, the slowest 904 ms (`T pipeline`); the driver's part 1.6 s, the slowest 669 ms (`V vkpipe`). The shader cache hit 122 times and missed 141, and wrote nothing this boot (`wr0`; run 129 wrote 11).
  - The draw recording on backboardd's thread: 150,573 draws in 48 s of wall time (0.32 ms each).
- **0088, the GPU's clock** (`tools/patch-kebab-gpu-clock.py`, `local-changes/0088-kebab-gpu-clock.patch`, 119 lines; owner: "Yes, build 0088"). Built on the Mac; nothing on the phone yet.
  - **The change**, as designed above (first called 0083, then 0084), with one difference: the device tree picks the level, not a boot argument. Run 130b's arguments take 604 of the 607 bytes xnu-8796 keeps (`BOOT_LINE_LENGTH` 608), so ` kebab_gpu_level=6` (18 bytes) does not fit, and `kebab-payload.py` refuses a line that long.
    - `KHIPERF` lists 7 GPU levels: off, 305, 400, 441.6, 490, 525 and 587 MHz. The votes run from `0x00400202` to `0x01000507`, with no ACD. The GMU's 2 levels are unchanged, and levels 0 and 1 have the same words as before.
    - The start vote asks the level that `/chosen/hios-gpu-level` names (u32, 1–6). If the property is absent, too short or out of range, it asks level 1 (305 MHz), as before. `KHIDcvs(level)` is `KHIDCVS` with the level in word 2.
    - Both senders use it: the init (`KebabGmuHfiInitialize()`, through the context's new `gpu_level`, which the init owner sets) and 0063's power cycle (`KGYSend()`).
    - `KEBAB GMUINIT: end` adds `; gpu_level=N; gpu_khz=K`.
  - **Host test** (`tools/host-tests/gpu-clock/`): the patched headers compiled under ASan/UBSan, 66 checks, all pass.
    - Each level's vote is recomputed as Linux's `a6xx_gmu_rpmh_arc_votes_init()` makes it, from the command DB levels lifted out of `KebabGmuHfiInitMetadataCheck()`.
    - It also checks the table's layout and `KHIDcvs()` for levels 0–11 and a huge value.
    - The property is read through stand-in device-tree calls (with xnu's `kSuccess` = 1). Cases: absent, no `/chosen`, 3 or 0 bytes, 0, 7, huge, 2, 3 and 6, and an 8-byte property.
    - A wrong 587 MHz vote fails it, and so does a dropped size check.
  - **Fixed on the way:** three of the five files have CRLF line endings, and the script's first version wrote them back as LF (a 602-line patch). The script now keeps each file's line endings. The tree was restored from its copies and patched again.
  - **Kernel 120.** Kernel 119 was the boot-argument version; it was built and then set aside.
    - `ATH11K_SYMBOLS=805`, `BUILD_EXIT=0`, `PRELINK_EXIT=0`; no warning on a changed line.
    - The new table is in the kernel 3 times (once per file that includes it) and the old one is gone. The 7-row start-vote table is there twice, and `hios-gpu-level` once.
    - Unmuted prelink `1d897440…`.
  - **ADT:** `work/payload/kernel.macho-gpu-overlay6-metal2-level6.adt` (`6678e0e2…`, 4,058,172 B). It is run 130b's normal ADT (`a3135745…`) plus `hios-gpu-level` = 6 (4 bytes, `work/gpu-overlay/u32-6.bin`). Record `build-records/adt-gpu-level6.json`.
  - **Image:** `out/kebab-p120g6l6.img` (`a9524714…`, 74,199,040 B). It is run 130b's image with kernel 120 and this ADT. The arguments, owner module 5 and trust caches are unchanged: the payload records differ only in the kernel and the ADT. Record `payload-p120g6l6.json`. Generation 6 stays on Preboot, so no staging run is needed.
  - **Kill switch:** run 130b's image, `out/kebab-p118g6.img`.
- **Next, to be asked: run 131, the 587 MHz image** (a GPU step; more GMU levels are a new kind of hardware write).
  - At 587 MHz the clock is 1.92 times today's. If the clock bounds the GPU, run 130b's 30 ms of GPU time per command buffer would become about 16 ms.
  - **Watch:**
    - `KEBAB GMUINIT: end; … gpu_level=6; gpu_khz=587000` and the chain's 21 steps;
    - GPU faults, hangs and recoveries;
    - `ACCEL?`'s `GPU timestamp-span` against run 130b's;
    - heat: `CPU?` (read-only) and the owner's hand. Our thermal guard reads only the CPUs' sensors. Android also runs this level, with ACD; Linux runs it without.
  - `GPUSPEED` (a GPU command, asked separately) would confirm the clock.
  - **Then the shader cache:** why the misses are not written back, so a screen's first-use pipelines cost once rather than every boot.
  - **After those:** Turnip's wait before each submission (`tu_knl_darwin.cc`), so the host submits while the GPU runs; then the per-submission flushes (0065).
- **Run 131** (owner: "Yes, run 131"; `out/kebab-p120g6l6.img` on boot_b; `logs/p131.log`; `ACCEL?` and `CPU?` every 3 minutes): **the GMU runs the GPU at 587 MHz.**
  - `KEBAB GMUINIT: end; result=0; phase=4; cached=0; gpu_level=6; gpu_khz=587000`: the GMU accepted the 7-level table and the level-6 vote. Generation 6 mounted (8 names listed); the chain's 21 steps passed; backboardd (57) drew through the GPU.
  - No GPU fault, recovery or loss, no RUNTIME EXIT, no panic (GPUSERVE: `recoveries=0,0 lost=0`).
  - **The owner: "The speed is almost on par with the CPU render."**
  - **The numbers at 380 s** (3,693 command buffers), against run 130b's whole run (3,905):

    | | Run 130b, 305 MHz | Run 131, 587 MHz |
    |---|---|---|
    | GPU span per command buffer, mean / max | 29.0 / 242 ms | 21.6 / 119 ms |
    | Commit to complete, mean | 89.7 ms | 45.6 ms |
    | Host submit, mean | 6.8 ms | 5.6 ms |
    | GPU time per draw | 493 µs | 412 µs (307 µs at 156 s) |

    The workloads differ, so the factor is loose. The GPU's own time fell by 1.2–1.6 times, less than the clock's 1.92: part of it does not scale with the GPU's core clock (memory, at 1,353 MHz DDR, is the first suspect). Waiting behind earlier command buffers fell more: commit-to-complete halved.
  - **Heat:** `CPU?` read 40–51 °C across TSENS0 with the CPUs busy at full speed, then 34–38 °C (run 130b idle: 30–33 °C). The guard did not act.
  - **The owner, with a photo of the app switcher:** "I do see some purple tint when an app is pushed to the left on the app switcher. And the safari tabs background is also purple now." In the photo, the card to the left (an App Store purchase sheet) is tinted purple; the Files and Settings cards beside it look normal. (The vertical green and magenta lines are the panel's own fault, as before.)
    - **Most likely not the clock:** houji's own desktop on this stack was rated with "a purple tint" and "purple shadows" before we used it (see the related-projects notes), and both places are dimmed or blurred layers, not ordinary content. A clock fault would more likely show as random corruption, faults or hangs, and there are none.
    - **Settled by run 132: not the clock.** At 305 MHz the same places are purple.
  - Run 131's last readings (555 s): unchanged since 380 s (the phone idle), no fault; sensors 31–34 °C, the Wi-Fi chip 32 °C.
- **Run 132** (owner: "Yes, compare at 305"; run 130b's image `out/kebab-p118g6.img` on boot_b again, kernel 118, 305 MHz; `logs/p132.log`): generation 6 mounted, the chain's 21 steps passed, backboardd drew (65 command buffers by 285 s, no fault).
  - **The owner: "Purple there too":** the app switcher's card pushed left and Safari's tab background are purple at 305 MHz as well. So the tint is a rendering fault of the stack (houji's "purple shadows"), not 0088's clock, and 587 MHz stays.
  - **The purple tint joins the wallpapers** as rendering faults to look at after the speed. Both places are layers iOS dims or blurs; which Core Animation filter or blend comes out purple is the first question.
- **Run 133** (owner: "Yes, 587 and cache"; run 131's image `out/kebab-p120g6l6.img` back on boot_b as the image to use; `logs/p133.log`): `gpu_level=6; gpu_khz=587000`, generation 6 mounted, the chain's 21 steps passed.
- **The shader cache, read** (metal2vulkan-runtime's `shader_cache/`, the plug-in's `V` rows; no GPU command):
  - **The misses are not meant to be written.** Each render state is first looked up as a whole pipeline (`Sources::render`), which misses: that whole artifact is stored only where relinking it would translate (`linked_render`). Its stages' translated functions are then found by key (`found_function`, the hits) and linked again, so nothing new is stored and `wr` (translations handed over) stays 0. Run 132: 101 pipelines, 101 misses.
    - So the translation is already spared on a warm boot. What a boot still pays is the linking and the driver's compile (`V vkpipe`).
  - **The driver's part should be spared too, and mostly is not.** The runtime keeps the driver's `VkPipelineCache` data as records, one per family of makings (`driver.rs`): written when a making added to the data, loaded at the family's first making. Turnip lists `VK_EXT_pipeline_creation_feedback`, so the runtime also counts the pipelines the driver says it found.
  - **Each boot's first reading** (mostly the lock and home screens):

    | Run | Pipelines | `T pipeline` total, slowest | `V vkpipe` total, slowest |
    |---|---|---|---|
    | 127 | 82 | 4,808 ms, 1,290 | 3,172 ms, 1,093 |
    | 128 | 58 | 3,299 ms, 1,267 | 1,795 ms, 1,206 |
    | 129 | 14 (66 by the crash) | 293 ms, 72 (375 ms, 36) | 69 ms, 14 (79 ms, 2) |
    | 130b | 52 | 2,225 ms, 904 | 1,210 ms, 669 |
    | 131 | 158 | 3,865 ms, 898 | 1,157 ms, 103 |
    | 132 | 73 | 2,062 ms, 303 | 873 ms, 285 |

    Only run 129 was warm: about 1 ms a making in the driver and 6 ms a pipeline. Every other boot compiles in the driver again, even screens the previous boot made (132 after 131). The stalls the owner feels (300 ms to 1.3 s for one pipeline) are these compiles.
    - **Corrected by runs 134b and 135 (hj-0006, below): the driver does not compile again.** Every record loads and comes back unchanged, and the stalls stay. Run 129's first reading came before backboardd's first commit (`S c0`), with nothing else running.
  - **Ruled out:**
    - Lost writes at reboot: every `FASTBOOT` ran `VFS_SYNC + SYNCHRONIZE CACHE ok` (runs 128–132). The cache thread writes each entry as it is queued, not at the device's drop.
    - hj-0005's `release_in_section`: it enters the exit guard as an ordinary section and marks nothing as exiting, which would stop the driver records' saves.
    - The one-time `driver-pipeline-cache-kept` notice (run 118b): it says Turnip keeps its own cache beside the records (no `VK_KHR_pipeline_binary`), a performance note, not a failure.
  - **Not known:** whether the records are saved, refused (`driver_data_truncated`, `driver_data_mismatched`), loaded (`driver_loads`), or loaded and not used (`driver_pipeline_misses`). The runtime counts all of it (`ShaderCacheStatistics`), but the plug-in's row shows only `hit`, `miss` and `wr`. A record's name includes Turnip's `pipelineCacheUUID`, so a UUID that changes between boots would also explain it.
- **hj-0006: the plug-in shows the shader cache's layers** (owner: "Yes, build hj-0006"; `local-changes/hj-0006-plugin-cache-layers.patch`, 117 lines, on top of hj-0004; the runtime is hj-0005's copy, unchanged). Built on the Mac; nothing on the phone yet.
  - **Turnip's UUID, read without the runtime:** Turnip was built without `TU_BUILD_ID_OVERRIDE`, and Apple's linker has no `--build-id`. So on Darwin `tu_device_get_cache_uuid()` hashes the library's `st_mtime` (`disk_cache_get_function_identifier()` → `disk_cache_get_function_timestamp()`: `dladdr`, `stat`, a `uint32_t`), with the chip id, flags and `uche_trap_base`. The plug-in reads that mtime the same way, from a symbol of Turnip's (`tu_darwin_bo_cache_stats`), once at device open. The runtime does not expose `pipelineCacheUUID`, and this needs no runtime change.
  - **The bridge:** `nmb_device_cache_detail()` gives what `nmb_device_shader_cache_stats()` leaves out: function, compute and render hits and misses, writes queued and written on the thread, bytes written, queue hits, and makings whose loaded driver record held them.
  - **The rows** (the table keeps its 48 rows):
    - Row 17, the fixed "HOST transfer counts unavailable" text, becomes `VD ld fd h m sv un tr mm tm b`: driver records loaded, makings found in a loaded record, pipelines the driver reported found and compiled, records saved, reads unchanged, refused as truncated or mismatched, Turnip's mtime (hex; `tm-` if not read), and KiB written.
    - `V cache` keeps `hit miss wr` and adds `f c r` (hits/misses by kind), `q t` (writes queued, on the thread), `wf rj rf ev qh`, then the warnings (`| w`); `msg i` (always 0) goes.
  - **Row check** (`tools/host-tests/hj-0006-rows/check.py`, the patched file's own format strings, cut at 90 characters): run 130b-like values fit whole (58 and 81 characters). A day's values cut only the warning count, and seven-digit values cut more.
  - **The plug-in:** `build-metal.py` as for hj-0005, output `~/kebab/work/build/metal-kebab6`; offline, Rust 1.98.0 only, and no toolchain installed.
    - The build record differs only in the plug-in's and the runtime archive's hashes (the archive holds the bridge).
    - The same 3 compiler warnings (the one fixed-string row moved) and the same 444 imports (`dladdr` and `stat` already imported).
    - Info.plist, Turnip, `_CodeSignature/CodeResources` and the clients file are byte-identical.
    - 24,943,808 bytes, cdhash `dc91baf1…`, SHA-256 `24ca2bd8…`. Record `build-records/metal-build-6.json`.
  - **Owner module generation 6:** rebuilding generation 5 first gave it byte for byte. `work/payload/kernel.macho-app-owner6.trustcache`: 68,588 B, `dcc0879f…`, entries `dc91baf1…` and `e148c441…`. It passes the ValidTrustCaches port and differs from generation 5 only inside the owner module (36 bytes). Record `build-records/trust-bundle-owner6.json`.
  - **Overlay generation 7:** generation 6's 8 entries with only the plug-in changed. Files 42,222,467 B; manifest 716 B (`342fd271…`), stage record 64 B (`38b900f9…`), blob 13,296,982 B (`e550111c…`). On the phone: `/private/preboot/.hios-gpu-7`; generations 1–6 stay beside it. Record `build-records/gpu-overlay-7.json`.
    - **Host test:** 0072's test with generation 7's real files: 591 checks passed; staged, rechecked (`PASS (8 names listed)`) and mounted.
  - **ADTs** (`build-records/adt-gpu-overlay7.json`), made as generation 6's: staging `81e1bb91…` (70 bytes from generation 6's), normal (switch 2) `d2ae4aee…`, and normal with `hios-gpu-level` = 6 `3ff5bbe4…` (34 bytes from run 133's).
  - **Images** (kernel 120, owner module 6):
    - **134a, staging:** `out/kebab-p120g7stage.img` (`d9a40945…`, 88,797,184 B): run 130a's arguments with a fresh clock. Records `payload-p120g7stage.json`, `boot-tail-p120g7stage.json`.
    - **134b, normal:** `out/kebab-p120g7l6.img` (`89a6ac6a…`, 74,199,040 B): run 133's image with the generation-7 ADT and owner module 6; the same kernel and arguments. Record `payload-p120g7l6.json`.
    - The kill switch: run 133's image `out/kebab-p120g6l6.img` (generation 6 stays on Preboot).
- **Run 133, the end** (`logs/p133.log`): at 897 s, 104 commits, 80 pipeline states in 4,916 ms (slowest 1,339), 85 driver makings in 2,539 ms (slowest 1,292); no GPU fault.
  - **One SpringBoard crash** at its launch, the first of its kind (run 119's was a SIGSEGV elsewhere): SIGBUS, a jump to `0x1e1d71e50`, the shared cache's writable data (tag 35, not executable).
  - Symbolized with `/tmp/dsc_sym.py` on the Mac against the mounted OS cryptex (slide 0). LaunchServices' `-[_LSLocalizedStringRecord stringValueWithPreferredLocalizations:]` ← `-[LSBundleRecord(LocalizedName) localizedName]` ← FrontBoardServices' `-[FBSBundleInfo _initWithBundleProxy:…]`, in `-[FBSApplicationLibrary _load]`'s `dispatch_apply`.
  - So a bad method or function pointer while SpringBoard loads its app list on several threads; nothing of the GPU path. SpringBoard relaunched by itself.
- **Run 134a** (owner: "Yes, run 134"; `out/kebab-p120g7stage.img`, `logs/p134a.log`): generation 7 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-7` (6 files, 42,222,467 bytes), the every-boot check `PASS (8 names listed)`, then the deliberate panic (`staged on Preboot, durable`).
- **Run 134b** (`out/kebab-p120g7l6.img`, `logs/p134b.log`): `gpu_level=6; gpu_khz=587000`, generation 7 mounted (check 717 ms). No GPU fault over 694 s of the owner's use, run 133's screens and new ones.
  - **First reading** (backboardd at 184 s): `VD ld114 fd0 h0 m0 sv0 un114 tr0 mm0 tm0000002b b0k`; `V cache hit89 miss96 wr0 f89/0 c0/0 r0/96`. 96 states in 3,512 ms (slowest 307), 101 driver makings in 1,635 ms (slowest 249).
  - **At the end:** `VD ld174 fd0 h0 m0 sv4 un174 tr0 mm0 tm0000002b b48k`; `V cache hit138 miss177 wr4 f138/4 r0/173 q26 wf0`. 219 states in 5,289 ms, 180 driver makings in 2,067 ms. The new screens' 4 new functions and 4 new driver records, written with no failure.
  - **mediaserverd aborted once** (signal 6): an uncaught exception in a dispatch block (`std::terminate` ← `_dispatch_client_callout`); the thrower is past the 12 frames kept.
- **Run 135** (the same image booted again, no flash; `logs/p135.log`): the same clock and mount, no GPU fault, the owner on the same screens.
  - **First reading** (backboardd at 169 s): `VD ld80 fd0 sv0 un80 tm0000002b b0k`. 61 states in 4,759 ms (slowest 1,034), 64 driver makings in 1,495 ms (slowest 417), every function from the cache (`f61/0`).
  - **At the end** (450 s): `VD ld161 fd0 sv0 un161 tm0000002b b0k`, `V cache hit128 miss152 wr0 f128/0 r0/152 wf0`. 207 states in 5,998 ms, 158 driver makings in 1,748 ms.
  - **mediaserverd aborted again**, the same 12 frames, just after the WebKit GPU process made surfaces (Safari). Generation 7's boots only, but mediaserverd is not a client of the plug-in (`NativeAdrenoMetal.clients` is `backboardd`); a page with media is the likelier common cause. Not followed further.
- **What hj-0006 showed:**
  - **Turnip's ID is stable.** `tm` is `0x2b` on both boots: the overlay's files keep the mtime the staging wrote, 43 s after the epoch, so Mesa's `pipelineCacheUUID` is the same each boot. Generation 6's Turnip had the same, since 134b, the first boot of generation 7, already loaded 114 records. A generation staged at another second would cost one boot of compiles.
  - **The driver is not compiling again.** Every record loads, and its data reads back byte-identical after the making (`un` = `ld`, `sv` only for makings that had no record). Turnip adds every shader it compiles to the cache it is handed (`tu_pipeline.cc` 2051, `tu_pipeline_cache_insert`), so unchanged data means it found them. The one other way, a loaded entry failing to load and recompiling to the same bytes, needs `tu_shader_deserialize` to fail, which it does only on an allocation or upload failure.
  - **Why `fd`, `h` and `m` stay 0:** render pipelines are linked from two library parts, each made through its own record. The runtime chains no creation feedback to library parts, and the plug-in's device does not enable `VK_EXT_pipeline_creation_feedback`. Linking without link-time optimization compiles nothing (`tu_pipeline.cc` 4541: "Compile and upload shaders unless a library has already done that").
  - **The writes work:** 4 records and 4 functions written in 134b, no write failure, none truncated or mismatched.
  - **So the time is elsewhere.** A warm boot still spends about 6 s on pipeline states (slowest about 1 s) and 1.5–2 s on driver makings (slowest 250–420 ms), with every record loaded.
    - **`T pipeline`** times `nmb_render_pipeline_new_with_options`. Every boot misses the whole render pipeline by design and relinks its stages' functions on the program's thread (`Sources::linked_render`: the linked artifact is stored only where relinking would translate, a trade measured on a Mac). The state's creation also makes its predicted key's `VkPipeline` (`creation_render_pipelines_made`).
    - **`V vkpipe`** is the creation log's whole making: loading the two parts' records (`vkCreatePipelineCache`, where Mesa imports and uploads every shader in the data), the parts, the link, keeping.
    - The runtime counts what would split these (`render_pipeline_create_nanos`, the time inside the driver; `shader_cache_read_nanos`; `pipelines_linked`; `creation_render_pipelines_made`), and the creation log's lines carry each making's `parts:` (each library part `made, record loaded` or `missed`, or another caller's, then `link`). The bridge exposes none of these, and the plug-in reads only each line's total.
    - The plug-in's own primer (`PrimeShaders.h`) needs a prime list, and this build has none, so its `PR` rows stay 0. The runtime's warm pass (`DeviceOptions::pipeline_records`, `Device::warm`) is not used by the plug-in.
  - The image in use is now 134b's, `out/kebab-p120g7l6.img`.
- **hj-0007: the plug-in shows where pipeline time goes** (owner: "Yes, build hj-0007"; `local-changes/hj-0007-plugin-pipeline-time.patch`, 262 lines, on top of hj-0006; the runtime is hj-0005's copy, unchanged). Built on the Mac; nothing on the phone yet.
  - **The bridge:**
    - `nmb_device_pipeline_time()` reads the runtime's work counts: `render_pipeline_create_nanos` and `compute_pipeline_create_nanos` (the time inside the driver's `vkCreate*Pipelines`, `device/compiles.rs`), `shader_cache_read_nanos`, `_write_nanos` and `_off_thread_nanos`, `variant_pipelines_made`, `pipelines_linked`, `creation_render_pipelines_made` (the predicted keys a state's creation hands to the pool) and `functions_translated`. The runtime's own test `tests/creation_split.rs` splits a creation with these.
    - `observe_message` already timed each `metal2vulkan-pipeline-creation` line; it now also sums the line's `; parts: ` split by kind, in microseconds: a shader library part made from its record, one made with no record, another caller's part, a part without shaders, the link, a whole pipeline, the turns, the rest. Counts, totals and longests, and the slowest making's split in short names.
  - **The rows** (the table keeps its 48; the primer's two `PR` rows and `ASYNC` read 0 on every boot without a prime list):
    - Row 1 `VT drv cdrv rd wr off var lk pred tr`: driver, cache read, write and cache-thread times in ms; variants made, linked, predicted; functions translated.
    - Row 2 `VP L M O I K W T R`: the parts as count/total ms(/longest ms): `L` a shader part from its record, `M` with none, `O` another caller's, `I` a part without shaders, `K` the link, `W` a whole pipeline; `T` turns and `R` the rest, total ms.
    - Row 4 `VS <ms>ms <parts>`: the slowest making and its parts of 1 ms or more (`pr`/`fs`/`vi`/`fo` with `+` from its record, `-` none, `~` another caller's; `k` link, `P` whole pipeline, `c`, `rc`, `t`, `i`, `kp`).
  - **Host tests** (`tools/host-tests/hj-0007-parts/`):
    - `build.sh` copies the patched bridge's marked block and runs `test.rs` under rustc's test harness. 6 tests, on lines in the runtime's own format (its `split_text` test line, a linked making with every part, whole pipelines, MoltenVK's trailing split, broken and empty splits, every part name the runtime writes): all pass, 20 runs in a row.
    - Five mutations all fail it: a wrong slot, no stop at the split's end, every part in the slowest's text, every making as the slowest, a longest summed.
    - `check_rows.py`: run 135-like values fit whole (56, 66 and 28 characters); a day's `VP` loses the last digits of `R`.
  - **The plug-in:** `metal-kebab7`, offline, Rust 1.98.0 only. Only the plug-in's and the runtime archive's hashes differ from build 6. The same 3 warnings (the example instance now `VT unavailable`), the same 444 imports, the three functions exported. Info.plist, Turnip, CodeResources and the clients file unchanged. 24,960,464 bytes, cdhash `655ba5d6…`, SHA-256 `8acff8aa…`. Record `build-records/metal-build-7.json`.
  - **Owner module generation 7:** generation 6 rebuilt byte for byte first. `work/payload/kernel.macho-app-owner7.trustcache`: 68,588 B, `dd0e2025…`, entries `655ba5d6…` and `e148c441…`, ValidTrustCaches port passed, 36 bytes from generation 6, all in the owner module. Record `build-records/trust-bundle-owner7.json`.
  - **Overlay generation 8:** generation 7's 8 entries with only the plug-in changed. Files 42,239,123 B; manifest `7ab569aa…`, stage record `920a9550…`, blob 13,301,245 B (`05877ec5…`). On the phone `/private/preboot/.hios-gpu-8`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-8.json`.
    - **Turnip's mtime:** staging sets no file times (`kebab_gpu_overlay.c`), so the copy of Turnip gets the kernel's clock when it is written, before the clock is set: 43 s for generation 7, and generation 6's must have been the same, since 134b loaded its records. A staging at another second gives Turnip a new `pipelineCacheUUID`, and the first boot of generation 8 then compiles in the driver. Run 137 is the warm case either way.
  - **ADTs** (`build-records/adt-gpu-overlay8.json`), as generation 7's: staging `eb814afd…`, normal (switch 2) `655a786a…`, with `hios-gpu-level` = 6 `7ac5db68…`.
  - **Images** (kernel 120, owner module 7):
    - **136a, staging:** `out/kebab-p120g8stage.img` (`68735851…`, 88,801,280 B), run 134a's arguments with a fresh clock. Records `payload-p120g8stage.json`, `boot-tail-p120g8stage.json`.
    - **136b and 137, normal:** `out/kebab-p120g8l6.img` (`c7fee626…`, 74,199,040 B), 134b's image with the generation-8 ADT and owner module 7. Record `payload-p120g8l6.json`.
    - The kill switch: `out/kebab-p120g7l6.img` (generation 7 stays on Preboot).
- **Run 136a** (owner: "Yes, run 136"; `out/kebab-p120g8stage.img`, `logs/p136a.log`): generation 8 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-8` (6 files, 42,239,123 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Runs 136b and 137** (`out/kebab-p120g8l6.img` booted twice, no flash between; `logs/p136b.log`, `logs/p137.log`): `gpu_level=6; gpu_khz=587000`, generation 8 mounted. No GPU fault in either; the owner on the same screens each time.
  - **Turnip's mtime is `0x2b` again** (`VD tm0000002b`), so the driver records kept their names: every record loaded read back unchanged (`ld` = `un`) in both boots. One making in 136b had no record and saved one (`M1`, `sv1`); none in 137.
  - **The readings** (first at about 170 s of backboardd, last at the owner's end):

    | Run | States: `T pipeline` | Makings: `V vkpipe` | `VT` driver (`drv`) | `VT` cache reads (`rd`) | `VT` cache thread (`off`) | `VP` parts from records (`L`) | `VP` link (`K`) | Slowest making (`VS`) |
    |---|---|---|---|---|---|---|---|---|
    | 136b first | 64 in 3,035 ms (max 1,351) | 67 in 2,069 ms | 12 ms | 2,828 ms | 9,097 ms | 82 in 2,044 ms (max 1,327) | 67 in 4 ms | 1,327 ms, `fs+1327` |
    | 136b end (497 s) | 232 in 4,689 ms | 187 in 2,432 ms | 48 ms | 3,826 ms | 9,110 ms | 185 in 2,342 ms | 187 in 16 ms | the same |
    | 137 first | 65 in 2,776 ms (max 411) | 68 in 1,284 ms | 11 ms | 2,507 ms | 6,977 ms | 83 in 1,259 ms (max 382) | 68 in 5 ms | 385 ms, `pr+382 fs+3` |
    | 137 end (505 s) | 203 in 4,210 ms | 167 in 1,518 ms | 26 ms | 3,550 ms | 6,977 ms | 170 in 1,451 ms | 167 in 13 ms | the same |

    No making had no record (`M` 0 or 1), none was a whole pipeline (`W0`), and no part waited on another caller (`O` n/0 ms); turns 0 ms. Compute pipelines' driver time (`cdrv`) 5–9 ms.
  - **mediaserverd aborted once in each boot** (signal 6, the same stack as in 134b and 135): four boots of generations 7 and 8 in a row now. Not a client of the plug-in. Still not followed.
- **What hj-0007 showed: the pipeline time is the disk, not the GPU.**
  - **The driver is not the cost.** Its whole time inside `vkCreateGraphicsPipelines` (`device/compiles.rs` times each call, library parts and links included) is 11–48 ms per boot. The links are 4–16 ms of it.
  - **The shader cache's file reads are.** 2.5–2.8 s of reads on the asking threads by 170 s, 3.6–3.8 s by the end. A shader part made from its record (`L`) is the record's read, the driver cache made from it and the part's driver call; with the driver's share this small, it is mostly the read. About 9–11 ms each by 170 s beside one slow part (1,327 ms in 136b, 382 ms in 137), about 2–3 ms each after.
  - **The scan:** at device creation the cache thread surveys the whole directory, every build's entries, to keep it under its cap (`Store::sweep`): 7.0–9.1 s of I/O at the same time as the boot's reads.
  - **The state creations** (`T pipeline`, 2.8–3.0 s by 170 s) read too: each stage's `holds_function` stat, each function's entry, the reflection and the variant record. What `rd` does not hold of them is the runtime's CPU work, relinking included. The slowest state in each boot (1,351 ms, 411 ms) is about the slowest making (1,327 ms, 385 ms), so a creation likely waits for its predicted pipeline at times.
  - **Why reads are this slow: the kernel's UFS driver** (`bsd/dev/kebab_ufs.c`, from the boot bring-up). It issues "polled SCSI commands, one at a time": slot 0 only, under one global mutex (`kebab_ufs_lock`), with the calling thread busy-polling the doorbell (`delay(1)`) until the command completes. `kebab_ufs_strategy` runs each buffer's I/O inline on the thread that issued it, through a 1 MiB bounce buffer, with cache maintenance around each command.
    - So every read and write of every process waits in one line, the thread with the lock spins a CPU core until its command completes, and nothing overlaps. The scan, the record reads, the access-time updates (a cache hit `touch`es its entry) and the rest of iOS's boot I/O queue behind each other.
    - It likely slows more than pipelines (app launches, anything that reads files). Nothing measures it yet.
- **0089, the storage counters** (`tools/patch-kebab-ufs-stats.py`, `local-changes/0089-kebab-ufs-stats.patch`, 592 lines; owner: "Yes, build 0089"). A read-only diagnostic. Built on the Mac; nothing on the phone yet.
  - **What the reading found besides the UFS driver:** APFS reaches userdata through `KebabBlockStorageDevice.cpp` (`ufsmedia=1`), not `kebab_ufs_strategy()`.
    - Each APFS request runs on the asking thread, under the bridge's own lock (`fLock`) for the whole request, in 64 KiB chunks through `kebab_ufs_raw_read()`/`_raw_write()`. Each byte is copied twice (the UFS bounce buffer, then the bridge's).
    - With `kebab_cpx_xts=1` (set), a protected file's blocks are decrypted or encrypted in software, AES-XTS one 16-byte block per `aes_encrypt()`/`aes_decrypt()` call (`kebab_xts128_crypt()`, `bsd/kern/kebab_file_keys.c`).
    - The cryptex disk images (SystemOS, AppOS: the shared cache, Safari) are file-backed media: one worker thread each, which reads the image file through APFS on userdata again.
  - **The counters** (`bsd/dev/kebab_ufs_stats.h`, copied from `tools/kebab_ufs_stats.h`): relaxed atomics only, so nothing waits on them and the report takes no lock. Times are `mach_absolute_time()` ticks, converted when printed.
    - `kebab_ufs.c`: `ufs_scsi()` becomes a wrapper around the old body (`ufs_scsi_inner()`) and counts every command by kind (read, write, sync, other): bytes, the device's time from the doorbell to completion, the whole call's time (set-up, cache maintenance, polling, checks), failures, and read sizes (4, 16, 64, 256 KiB and more). `ufs_lock()` takes `kebab_ufs_lock` (all 13 places in the file) and counts the acquisitions that had to wait, and how long. The Bluetooth firmware reader takes the lock itself; its commands are still counted.
    - The bridge: each APFS request's time in the call (lock wait included), its wait for `fLock`, its XTS time and its UFS time; each cryptex file request's wait in the queue and the worker's read.
  - **Console `UFS?`** (command 130, read-only): 12 lines `KEBAB UFSSTAT: …`: the time since the first command, the device's busy time and share, commands and failures; each kind; read sizes; the lock; APFS reads and writes; the bridge lock, XTS and UFS time; the SystemOS and AppOS files.
  - **Host test** (`tools/host-tests/ufs-stats/`): 144 checks under ASan and UBSan, then again under TSan: each kind and size edge, uncompleted and failed commands, the first tick, the lock, APFS and file requests (a slot past AppOS changes nothing), the snapshot, every report line with a 1 µs tick and with the phone's 19.2 MHz timebase, figures past 2^64/1000 ticks, every field at its largest, buffers of 0 to 11 bytes, and 8 threads × 200,000 updates. The header also compiles as C++. All 11 mutations fail it. A day's worst figures make 134-character lines. Apple clang `-Weverything` finds nothing in the header, in C or C++.
  - **Kernel 121** (`rebuild.sh 121`; `ATH11K_SYMBOLS=805`, `BUILD_EXIT=0`, `PRELINK_EXIT=0`, the storage ABI audit passed). The three changed files compiled again; 1,759 warnings, none on an added line. `kernel.macho` `3cb46bee…`, prelink `50cc8fa2…`, unmuted `d05b97ac…`.
  - **Image:** `out/kebab-p121g8l6.img` (`02553b8d…`, 74,199,040 B): run 137's image with kernel 121. The payload records differ only in the kernel. Record `build-records/payload-p121g8l6.json`. Generation 8 stays on Preboot, so no staging run.
  - **Kill switch:** `out/kebab-p120g8l6.img`.
- **Run 138** (owner: "Yes, run 138"; `out/kebab-p121g8l6.img`, `logs/p138.log`): `gpu_level=6; gpu_khz=587000`, generation 8 mounted, Turnip `tm0000002b`. No GPU fault. mediaserverd aborted once again (signal 6), a fifth boot in a row. The one failed UFS command is the boot's first TEST UNIT READY (NOT READY, 2/04/02), which the driver answers with START STOP UNIT as always.
  - **`UFS?`** (first at 200 s after the first command, last at 496 s, the owner on the same screens as 136b and 137):

    | | 200 s | 496 s |
    |---|---|---|
    | Device busy | 12,523 ms (6.2 %) | 15,337 ms (3.0 %) |
    | Reads | 71,184 commands, 2,156 MiB; device 11,194 ms (longest 7.1 ms) | 83,268, 2,539 MiB; 12,903 ms |
    | Writes | 18,236, 305 MiB; 1,022 ms (longest 31.9 ms) | 25,553, 493 MiB; 2,068 ms |
    | Syncs | 584; 306 ms | 697; 365 ms |
    | Read sizes (4 / 16 / 64 KiB) | 16,649 / 23,125 / 31,410 | 19,409 / 26,803 / 37,056 |
    | `kebab_ufs_lock` | 90,008 taken, 12 waits, 1 ms | 109,522, 12, 1 ms |
    | APFS reads in the call | 55,236 requests, 607,565 ms (longest 4.48 s) | 63,796, 645,689 ms |
    | APFS writes in the call | 16,011, 153,619 ms (longest 3.57 s) | 21,739, 182,916 ms |
    | Bridge lock waits | 684,338 ms (longest 4.48 s) | 714,231 ms |
    | XTS | 24,190 requests, 562 MiB, 61,630 ms | 32,368, 857 MiB, 95,687 ms |
    | UFS calls from the bridge | 13,768 ms | 16,907 ms |
    | SystemOS file | 12,291 requests, 1,222 MiB; queued 646,901 ms (longest 987 ms); read 43,090 ms | 13,245, 1,345 MiB; 647,068 ms; 46,238 ms |
    | AppOS file | 84 requests; read 114 ms | the same |

    Times on many threads are added up, so a figure can pass the run's length: 684 s of bridge-lock waits in 200 s means about 3.4 threads waiting on average.
  - **`ACCEL?`** as in 137: `T pipeline` 64 in 2,568 ms by 172 s (222 in 4,633 ms at the end), `VT rd2270` (3,570), `drv12` (51), `V vkpipe` 69 in 977 ms.
- **What 0089 showed: the bridge's software XTS is the storage bottleneck, not the UFS device or its driver.**
  - **The device is idle 94–97 % of the time.** A 64 KiB read takes about 0.2 ms at the device. The UFS lock waited 12 times in 109,522.
  - **The APFS bridge holds its one lock for each request** (`KebabBlockStorageDevice::doAsyncReadWrite()`), and while held: XTS 95.7 s of the 114 s held (84 %), UFS 16.9 s (15 %), copies the rest. Every other APFS request waits: 714 s of waits, single reads up to 4.5 s. The system cryptex's worker queues behind it (647 s queued, a request up to 1 s).
  - **XTS runs at about 9 MiB/s** (562 MiB in 61.6 s, then 295 MiB in 34 s). `kebab_xts128_crypt()` calls `aes_encrypt()`/`aes_decrypt()` once per 16-byte block, and each call is a one-block CBC through BearSSL's constant-time `aes_ct` (`libkern/crypto/corecrypto_aes.c`, `kebab_aes_ct*.c`): about 1.7 µs a block. The A77/A55 cores have the ARMv8 AES instructions, which run AES at about a byte a cycle.
  - **Most of the contention is at boot:** 684 s of the 714 s of waits came in the first 200 s, when the shared cache, the apps and the shader cache are read.
- **0090 built (kernel 122): XTS on the CPU's AES instructions.** `local-changes/0090-kebab-xts-ce.patch`, from `tools/patch-kebab-xts-ce.py`.
  - **`osfmk/arm64/kebab_xts_ce.s`** (copied from `tools/kebab_xts_ce.s`) runs AES-128 on `AESE`/`AESMC`, or `AESD`/`AESIMC` to decrypt.
    - The 11 round keys stay in v16–v26 for a whole 4 KiB unit. The tweak is doubled in general registers.
    - The functions are leaf functions: no stack, and only caller-saved registers (v0, v1, v16–v26, x0–x10). They zero the keys and the tweak in the registers before returning.
    - xnu saves every q register on each exception taken in the kernel (`SPILL_REGISTERS`), so an interrupt in the middle is safe.
    - Blocks run one at a time. Interleaving could add 2–3× more, but it isn't needed while the gain over software is this large.
  - **`bsd/kern/kebab_xts_ce.h`** (copied from `tools/kebab_xts_ce.h`) holds:
    - the FIPS-197 key expansion, with SubWord done by `AESE`, so no table is indexed by a key byte;
    - the decryption keys, made with `AESIMC`;
    - XTS over whole units, done exactly as the software loop does it;
    - `kxc_check()`.
  - **`kebab_xts128_crypt()` now chooses the path.**
    - The old code stays as `kebab_xts128_soft()`, with the same argument checks. They are now in `kfk_xts_args()`, which agreed with the old condition on 20 million argument sets.
    - The choice is made once, on the first call that may block (`kfk_context()`).
    - It stays in software if boot-arg `kebab_xts_ce=0` is set or `ID_AA64ISAR0_EL1` shows no AES.
    - Otherwise it uses the instructions only if they match the software path in 24 cases and give the kernel's own XTS known answer (SHA-256 `e4419c20…`). The cases cover encrypt and decrypt, separate buffers and in place, unit numbers 0, 2^32−1, 2^63 and the last two possible, and one or two units.
    - Calls made while the check runs use software.
    - One line reports the choice: `KEBAB XTS: AES instructions (…; check N us)` or `KEBAB XTS: software (reason)`.
  - **Host test `tools/host-tests/xts-ce/`** runs on the Mac, which has the AES instructions itself:
    - FIPS-197 A.1 and C.1;
    - SubWord and InvMixColumns on their own;
    - 2,000 random keys, compared with CommonCrypto's AES both ways;
    - the kernel's known answer;
    - 3,000 random cases (1–4 units, unit numbers at the edges), compared with the software loop over CommonCrypto's AES, both ways and in place;
    - 200 vectors from OpenSSL's XTS (`vectors.py`, through Python's cryptography);
    - `kxc_check()` against software paths that refuse, swap the key halves or flip one bit. It names the failing case.
    - Results: 22,421 checks under ASan/UBSan, and 16 of 16 mutants caught. The assembly builds with the kernel's own flags and for iOS arm64/arm64e. On the Mac it runs at about 10 GiB/s with sanitizers on. On the phone's cores, expect hundreds of MiB/s or more, against 9 MiB/s now.
  - **Build:** kernel 122: kernel.macho `d78159ce…`, prelink `7a330520…`, unmuted `7154de64…`. The assembly assembles without warnings. The 7 warnings on added C lines all come from inside xnu's `kalloc_data`/`kfree_data` macros, the same ones the selftest's existing calls give. Image `out/kebab-p122g8l6.img` (`f3ee04c8…`, 74,199,040 B) has the same ADT, trust cache and kernel args as p121 (`build-records/payload-p122g8l6.json`). Kill switch: `out/kebab-p121g8l6.img`.
- **Run 139** (owner: "Yes, run 139"; `out/kebab-p122g8l6.img`, `logs/p139.log`):
  - `KEBAB XTS: AES instructions (ID_AA64ISAR0_EL1 AES=2; 24 cases and the known answer agree; check 42591 us)`. Generation 8 was mounted.
  - No panic, GPU fault, UFS error or file error.
  - **No process exited, so mediaserverd did not abort.** This is the first boot in six without that abort.
  - The one failed UFS command is again the boot's TEST UNIT READY.
  - Nobody used the phone. The camera shows the lock screen, idle, with its clock (`captures/p139/screen-idle.jpg`).
  - **`UFS?`**, next to run 138's reading at a similar point of the boot. 139's first reading came earlier (159 s after the first command, against 200 s), but by then it had read about as much.

    | | 138 at 200 s | 139 at 159 s | 139 at 718 s (idle) |
    |---|---|---|---|
    | Device busy | 12,523 ms (6.2 %) | 11,893 ms (7.4 %) | 13,333 ms (1.8 %) |
    | Reads | 71,184 commands, 2,156 MiB | 67,884, 2,075 MiB | 72,491, 2,200 MiB |
    | Writes | 18,236, 305 MiB | 12,613, 265 MiB | 19,942, 367 MiB |
    | APFS reads in the call | 55,236 requests, 607,565 ms (longest 4.48 s) | 52,630, 31,121 ms (longest 114 ms) | 56,415, 32,306 ms |
    | APFS writes in the call | 16,011, 153,619 ms (longest 3.57 s) | 10,345, 2,742 ms (longest 54 ms) | 16,916, 3,628 ms |
    | Bridge lock waits | 684,338 ms (longest 4.48 s) | 19,062 ms (longest 114 ms) | 19,407 ms |
    | XTS | 562 MiB, 61,630 ms | 527 MiB, 507 ms | 643 MiB, 671 ms |
    | UFS calls from the bridge | 13,768 ms | 13,184 ms | 14,592 ms |
    | SystemOS file | queued 646,901 ms (longest 987 ms); read 43,090 ms | queued 145,539 ms (longest 66 ms); read 11,738 ms | 145,557 ms; 12,168 ms |
    | `kebab_ufs_lock` | 12 waits, 1 ms | 13 waits, 1 ms | the same |

  - **`ACCEL?`** at 159 s, against 138's at 172 s:
    - `T pipeline`: 65 in 549 ms (longest 38 ms), against 64 in 2,568 ms;
    - the shader cache's reads `VT rd`: 287 ms, against 2,270;
    - `V vkpipe`: 70 in 124 ms, against 69 in 977 ms;
    - `drv`: 13, against 12.
  - At the end, with the phone idle: 75 pipelines in 614 ms and 110 GPU submissions. Run 138 had 2,623 submissions because the owner was using the phone, so its end reading can't be compared with this one.
  - **In use** (owner: "Done, go on"). The owner used the phone as in 138, then `UFS?` and `ACCEL?` were read at 1,683 s after the first command:

    | | 138 at 496 s (in use) | 139 at 1,683 s (in use) |
    |---|---|---|
    | `T pipeline` | 222 in 4,633 ms (longest 635 ms) | 221 in 1,539 ms (longest 77 ms) |
    | Shader cache reads `VT rd`; driver `drv` | 3,570 ms; 51 ms | 708 ms; 26 ms |
    | APFS reads in the call | 63,796 requests, 645,689 ms | 62,908, 34,432 ms |
    | APFS writes in the call | 21,739, 182,916 ms | 22,542, 5,534 ms |
    | Bridge lock waits | 714,231 ms | 20,094 ms (687 ms of them after the idle reading) |
    | XTS | 857 MiB, 95,687 ms | 896 MiB, 930 ms |
    | SystemOS file queue | 647,068 ms | 145,617 ms |
    | GPU submissions | 2,623 | 2,174 |
    | Mean commit-to-complete / GPU span / host submit | 79.3 / 20.2 / 9.3 ms | 85.8 / 22.0 / 7.7 ms |

    - No panic, GPU fault, file error or process exit.
    - backboardd's connection reached 1,022 objects at a capacity of 1,024 (the table grows to 4,096), with `full=0` and `grow_failed=0`.
- **What 0090 showed: at boot, storage is no longer the bottleneck.**
  - **XTS runs at about 1 GiB/s** (527 MiB in 0.51 s), about 110 times the software's 9 MiB/s. The instructions matched the software in all 24 cases and in the known answer, and the boot had no file error.
  - **The bridge lock no longer stalls the boot.**
    - Waits fell from 684 s to 19 s, and the longest from 4.5 s to 0.11 s.
    - APFS reads spent 31 s in the call, against 608 s.
  - **The bridge now holds its lock mostly for the UFS calls** (about 13 s by 159 s) and its copies. The device is busy 7.4 % of the time.
  - **The SystemOS file queue** (146 s summed, longest 66 ms) is its one worker thread reading one request at a time.
  - **The pipelines, the first cost the user sees, are 4.7 times faster** (549 ms against 2,568 ms for the same 64–65), and the shader cache's reads are 8 times faster.
  - **mediaserverd's abort may have been caused by the slow storage.** It aborted (signal 6) in five boots in a row and not in this one. One boot is not proof.
  - The console log has no time stamps, so we haven't measured how much sooner the boot reaches the lock screen.
  - **In use, storage barely waits any more.** The bridge lock waited 0.7 s in all over the whole session of use. The pipelines took a third of 138's time, and the slowest took 77 ms instead of 635 ms.
  - **The GPU's submission latency did not change and is now the largest cost in use.** A command buffer takes 86 ms on average from commit to completion, of which the GPU runs 22 ms and the host's submit 8 ms. The rest is waiting behind earlier command buffers. Turnip's Darwin backend also waits on the CPU before each submission (runs 113–120 and 130).
- **The submission path, traced (2026-12-12, owner: "GPU submission path … can you take it on your own"; nothing on the phone).**
  - **The runtime:** metal2vulkan submits each batch on its own (its grouping needs a driver fact that Turnip lacks). Its completion waiter waits on the queue's timeline in 100 ms slices.
  - **Turnip:** timelines are emulated, so Mesa submits in the caller's thread (`DEFERRED`). Before each submission, `darwin_queue_submit` waits on the CPU for every fence it waits on, in 1 ms kernel slices.
  - **The kernel did most of the waiting.** Run 139's GPUSERVE counts: between the boot reading and the reading in use, 2,075 submissions made 3,986,972 import flushes, about 1,900 a submission.
    - Each submission cleans and invalidates every import of its space mapped writable or pinned (0065, 0082).
    - Each wait that returns does it again for every import mapped writable (0065's `KUCWaitFlush`), though nothing may have retired since the last time.
    - Both run under `kuc_lock`, so a long flush also holds back other submissions and waits.
    - A frame waits several times: Turnip before its submission, the runtime's completion waiter, and polls.
    - In use, backboardd's writable imports were IOSurfaces of about 6 MB each (274 over the session); the framebuffer swap's flush of one 11 MB surface takes about 0.8 ms (GPUSURF's `flush_us_avg=795`). One pass over all of them is tens of MB of cache maintenance.
- **0091 built (kernel 123): the imports' cache flushes, timed and fewer.** `local-changes/0091-kebab-gpu-flush-skip.patch`, from `tools/patch-kebab-gpu-flush-skip.py`. Kernel only; no GPU command or register changes.
  - **Each import remembers its last whole flush:** `kgf_retired` as read just before the flush began, and `kuc_next_fence` then. Both sides count, since both clean and invalidate to the point of coherency.
  - **A wait's flush of an import is skipped when `kgf_retired` still reads that value** and fewer than 2^31 fences were issued since.
    - Then no fence has retired since that flush began. Everything the GPU wrote that is now due was already complete then, so that flush brought it into the CPU's view.
    - `kgf_retired` only moves forward (the fence interrupt stores a value between retired and submitted). The 2^31 bound stops a 32-bit wrap from matching.
    - `KUCSeen()` still runs for a skipped import. Its meaning (0070: `seen` is set when a flush began after `written` had retired) holds, since the skipped import's flush began at the same `kgf_retired`.
  - **The submission side is unchanged.** The kernel doesn't track CPU writes, so each submission still cleans.
  - **Off switch:** `/chosen` `hios-gpu-flush-skip`, a 32-bit word read at each run's start; 0 turns the skip off. Absent, on.
  - **Counted**, and printed by console `ACCEL?` in three lines (`KEBAB GPUSERVE: flush submit;`, `flush wait;`, `waits;`):
    - each side's passes, imports flushed, bytes, time in the flushes and the longest pass, time to get `kuc_lock` and the longest;
    - the submission's time holding the lock and waiting for the ring's room;
    - the wait side's skipped imports;
    - the fence waits' calls, polls, returns, time-outs, other errors and time blocked.
  - **Host test `tools/host-tests/gpu-flush-skip/`:**
    - It lifts the patched code out of the headers and runs it against a model that keeps each import's submissions and the retired count each real flush began with.
    - After every wait it checks what must hold, as before 0091: each writable import's retired submissions had all retired before a flush of it began. It also checks 0070's `seen` and `kuc_dirty`.
    - It runs a frame's pattern step by step, the 2^31 bound, unmapped imports and closing spaces, and 12 random runs of 20,000 steps, half across the 32-bit fence wrap and half with the skip off.
    - With the skip on, it skipped about 5 of every 6 wait-side flushes. With it off, every wait flushed every writable import, as before.
    - A skip that allowed one retirement is caught. The report's lines fit the kernel's 255 bytes with 16-digit counts.
  - **Build:** kernel 123: kernel.macho `3ea2cded…`, prelink `18472632…`, unmuted `92ae44b3…`. No diagnostics on added lines (the GPU unit recompiled from its compile record; 16 diagnostics, all on old lines).
    - `out/kebab-p123g8l6.img` (`7e0e0dcb…`, 74,199,040 B): same ADT, trust cache and kernel args as p122 (`build-records/payload-p123g8l6.json`).
    - `out/kebab-p123g8l6ns.img` (`95123ef4…`): the same with the skip off, ADT `kernel.macho-gpu-overlay8-metal2-level6-noskip.adt` (`c8679ebc…`, `build-records/adt-gpu-flush-noskip.json`). It is also the kill switch with the same kernel; `out/kebab-p122g8l6.img` is the one without 0091.
- **Runs 140 and 141** (owner: "can you take it on your own"; kernel 123, nobody using the phone: each boot sat at the lock screen and was read twice with `UFS?` and `ACCEL?`):
  - Run 140: `out/kebab-p123g8l6.img`, skip on, `logs/p140.log`. Run 141: `out/kebab-p123g8l6ns.img`, the same kernel with the skip off, `logs/p141.log`.
  - Both mounted generation 8, checked XTS (`AES instructions`), and showed the lock screen as in run 139 (`captures/p140/`, `captures/p141/`). No panic, GPU fault or process exit.

    | | Run 139 (kernel 122) | Run 141 (skip off) | Run 140 (skip on) |
    |---|---|---|---|
    | First reading, s of serving | 161 | 168 | 166 |
    | Command buffers | 52 | 95 | 124 |
    | Commit-to-complete, mean / longest | 117.0 / 693 ms | 84.7 / 792 ms | **26.9 / 84 ms** |
    | GPU span / host submit span, mean | 13.2 / 7.1 ms | 14.1 / 9.0 ms | 13.4 / 4.8 ms |
    | Import flushes | 70,494 | 73,143 | 7,835 |
    | Second reading, s of serving | 720 | 763 | 787 |
    | Command buffers | 110 | 174 | 147 |
    | Commit-to-complete, mean / longest | 118.0 / 693 ms | 183.6 / 792 ms | **28.8 / 84 ms** |
    | GPU span / host submit span, mean | 14.1 / 7.1 ms | 15.7 / 9.2 ms | 14.0 / 5.1 ms |
    | Import flushes | 187,008 | 483,314 | 9,736 |
    | Wait side, by the second reading | | 476,857 imports flushed: 439 GiB in 25.9 s | 4,582 flushed (5.9 GiB, 0.46 s), 204,002 skipped |
    | Submission side, by the second reading | | 179 passes: 7.1 GiB in 0.55 s | 156 passes: 6.4 GiB in 0.49 s |

- **What 0091 showed: the waits' flushes were most of the queueing.**
  - **With the skip, a command buffer completes 4 to 6 times sooner at boot** (27–29 ms against 85–184 ms on average), and the slowest in 84 ms instead of 693–792 ms. The GPU's own time is unchanged (13–16 ms).
  - **The skip removed 98 % of the wait side's flushes** (204,002 of 208,584 by 787 s).
  - **Without it, the wait side cleaned and invalidated 439 GiB in 763 s,** at about 17 GiB/s for 25.9 s, all under `kuc_lock`. Each wait that returned flushed about 35 imports, though nothing had retired since the last wait.
  - **What remains per command buffer at boot,** under the lock:
    - one submission-side pass: about 3.1 ms for 31 imports and 42 MiB;
    - about one wait-side pass after each retirement, about 2.9 ms.
  - **In use these passes grow with the imports.** In run 139's use, backboardd's writable imports were about 20 IOSurfaces of 6 MB at a time, plus pinned read-only ones. The skip still removes the repeated waits there, but each remaining pass covers all of them.
  - **The waits themselves:** by 787 s in run 140, 9,368 calls (7,645 of them polls with no time), 5,995 returned, 3,373 timed out (Turnip's 1 ms slices), 1.9 s blocked in all.
  - **Not yet measured in use:** nothing in the console can drive the UI, so this needs the owner's use.
- **Run 142** (`out/kebab-p123g8l6.img`, skip on, `logs/p142.log`) was booted for the owner's use and left running with its console.
  - At 159 s of serving it repeated run 140: 126 command buffers at 25.2 ms mean (longest 70 ms), GPU span 12.9 ms, 85,094 wait-side flushes skipped and 4,259 done. No panic, GPU fault or process exit.
  - **It served 12 hours idle at the lock screen without a fault.** The console stopped at its 12-hour limit (09:03 on 2026-12-13). The phone was still up, so the console was reopened into `logs/p142b.log` for the owner's use, and `UFS?` and `ACCEL?` were read at 43,188 s:
    - 2,323 command buffers, all 22,338 submissions retired, no recoveries, losses or late fences. The watchdog was still beating.
    - Commit-to-complete 32.7 ms mean, longest 80 ms. The GPU span was 17.3 ms mean (longest 33 ms), host submit span 4.3 ms.
    - Without the 126 boot command buffers: 33.1 ms mean, of which GPU 17.6 ms. So the rise from boot is mostly the GPU's own time, not the kernel's queueing.
    - Submission side: 2,329 passes, 84,297 imports, 77.2 GiB in 6.86 s. That is 2.9 ms per pass, longest 10.8 ms.
    - Wait side: 85,588 imports flushed (76.7 GiB in 6.04 s, about 2.6 ms per command buffer), 9,762,310 skipped (99.1 %). Lock waits there totalled 0.49 s, longest 9.5 ms.
    - Waits: 326,737 calls, 292,436 of them polls; 278,288 returned, 48,449 timed out, 38.2 s blocked in all.
    - Storage was steady: one failed UFS command in 214,778, the same one at boot as in runs 139–141 (`command 0x00`, line 185).
  - **In use** (owner: "Done, go on"). The owner used the phone as in run 139, then `UFS?` and `ACCEL?` were read at 52,858 s. The figures below are this reading less the 12-hour idle one. The 9,670 s between them also hold idle time: at the idle rate, about 500 of the 3,450 command buffers.

    | | Run 139 in use (kernel 122) | Run 142 in use (kernel 123, skip on) |
    |---|---|---|
    | Command buffers / submissions | 2,174 submissions | 3,450 / 3,498 |
    | Mean commit-to-complete / GPU span / host submit | 85.8 / 22.0 / 7.7 ms | **37.6** / 20.9 / 4.9 ms |
    | Commit-to-complete less the GPU span | 63.8 ms | **16.7 ms** |
    | Import flushes a submission | about 1,900 | **286** |
    | `T pipeline` since boot | 221 in 1,539 ms (longest 77 ms) | 236 in 1,530 ms (longest 44 ms) |

    - The longest command buffer took 422 ms, and the longest GPU span 178 ms (33 ms when idle). The console's counts can't say which frame they were.
    - Submission side: 3,498 passes, 534,862 imports (153 a pass), 161.3 GiB in 12.68 s. That is 3.6 ms a pass (47 MiB), longest 11.1 ms. Waiting for `kuc_lock` took 0.48 s in all (longest 11.7 ms).
    - Wait side: 463,981 imports flushed (146.1 GiB in 11.56 s, 3.4 ms a command buffer), 7,684,099 skipped (94.3 %). Lock waits there totalled 1.69 s (longest 10.3 ms).
    - Waits: 206,944 calls, 154,180 of them polls; 92,642 returned, 114,302 timed out, 58.1 s blocked.
    - All 25,836 submissions retired, with no recoveries, losses, late fences or GPU fault.
    - backboardd's connection reached 1,024 objects at a capacity of 1,024 (it grows to 4,096), with `full=0` and `grow_failed=0`. Its `refused=161,408` counts every call that returned an error (`KGDCall`), the fence waits' timeouts included; run 139 showed the same.
    - **mediaserverd aborted (signal 6) during the use** (`logs/p142b.log` line 81,208). It did so in the five boots before 0090, and not in run 139. With storage now fast, the slow storage is a less likely cause. It is not a GPU client.
  - **What it showed: in use, a command buffer completes 2.3 times sooner** (37.6 ms against 85.8 ms on average). The waiting behind earlier ones fell from 64 ms to 17 ms a command buffer.
    - The gain is smaller than at boot because the GPU's own 21 ms (at 587 MHz, the top clock) is now more than half of it.
    - The two flush passes now cost about 7 ms a command buffer under the lock: 3.6 ms before the submission, 3.4 ms after the retirement. In use each pass covers about 150 imports, against 31 at boot.
- **The import flushes' options, researched (2026-12-13, owner: "Yes, research"; source reading only, no phone step).**
  - **Why both flushes are needed now:** GPUVM programs bank 1 with MAIR0 = 0x44 and MAIR1 = 0 (`KVGProgram` in `KebabA650GpuVmCore.h`). So every GPU mapping, imports included, is Normal non-cacheable (index 0) and inner shareable (`KGAttrs`). The CPU maps the surfaces write-back. The kernel therefore cleans before the GPU reads and invalidates before the CPU reads.
  - **Mainline Linux treats the A650 as IO-coherent** (torvalds/linux, master):
    - `adreno/a6xx_catalog.c`: the A650 entry (0x06050002) carries `ADRENO_QUIRK_HAS_CACHED_COHERENT`. `adreno_device.c` sets `priv->has_cached_coherent` from it.
    - `msm_gem.c`: a `MSM_BO_CACHED_COHERENT` buffer is mapped with `IOMMU_CACHE` and gets no cache maintenance. Turnip on msm then offers host-cached, host-coherent memory (`tu_knl_drm_msm.cc`).
    - `iommu/io-pgtable-arm.c`: `IOMMU_CACHE` gives MAIR index 1 (0xff, write-back, read- and write-allocate) and inner shareable; without it, index 0 (0x44).
    - `arch/arm64/boot/dts/qcom/sm8250.dtsi`: the GPU's SMMU (`adreno_smmu`, 0x3da0000, the one we program) is `dma-coherent`.
    - No GPU register for coherency was found in `a6xx_gpu.c`.
  - **Downstream KGSL** (LineageOS's sm8250 kernel) has the mechanism (`KGSL_MEMFLAGS_IOCOHERENT` maps with `IOMMU_CACHE`). What turns on `KGSL_MMU_IO_COHERENT` was not found, and kona's GPU DT has no property for it. That is neither for nor against.
  - **The rest of our bank already matches Linux.**
    - CBAR 0x1f300 is stage 1 with stage 2 bypassed as write-back, non-shareable. That is the value Linux's arm-smmu writes for a stage-1 bank.
    - The GPU stream's S2CR is 1: translate through bank 1, with no attribute overrides.
    - So the page-table entries' attributes decide.
  - **What coherent imports would take (0092, to be asked):**
    - In GPUVM, MAIR0 0x44 → 0xff44. Index 1 becomes write-back; index 0 stays as it is for the kernel's own memory. This is a new value in a register already written: a new kind of SMMU write.
    - Writable and pinned imports' entries with AttrIndx 1, in `KUCMap`. These are page-table memory, not registers.
    - No flush for those imports on either side. 0091's skip stays for the fallback.
    - **A self-test before trusting it, at the start of serving:**
      1. The CPU leaves dirty lines in one test page and clean cached lines in another.
      2. The GPU copies the first page into the second (CP_MEM_TO_MEM).
      3. The CPU reads without invalidating.
      - A stale value in either direction turns coherency off for that boot, and the flushes stay.
      - This is a new GPU command stream, so it is asked with the rest.
      - Reading the SMMU's ID0 (coherent table walks) would add evidence.
    - A kill switch in the ADT (`hios-gpu-coherent` = 0), and 0091's host test extended.
  - **What it would save in use:** both passes, about 7 ms a command buffer under `kuc_lock`, and 24 s of CPU over run 142's use. Commit-to-complete would fall from 37.6 ms toward 30 ms. The GPU's own 21 ms remains.
  - **If coherency doesn't hold:** wrong data shows as stale pixels, and the GPU, SMMU and memory take no harm. The self-test is there so that it falls back instead.
  - **The other two options, weighed and set aside:**
    - **The VM's modified bits** would help only the submission side. On arm64, XNU tracks modification by write-protecting the page, so clearing the bit makes the next CPU write to each page fault. The VM's own dirty state would also have to be carried into `vm_page`. That is a change to XNU's VM for half the gain.
    - **Imports named per submission:** Turnip on msm sends its whole buffer list with every submission and tracks no per-command-buffer use. metal2vulkan knows its resources, but they would need a path through Turnip and the ABI. One missed import gives stale data. That is three projects for about the same gain.
  - **Later, once imports are coherent:** the kernel's own buffers could be CPU-cached as well. houji's ABI already reserves `NativeAdrenoDeviceCachedCoherent` ("unused until IO-coherent BO memory exists"), which Turnip's Darwin backend turns into `has_cached_coherent_memory`.
- **0092 built (kernel 124): coherent imports** (owner: "Yes, build 0092"). `local-changes/0092-kebab-gpu-coherent.patch`, from `tools/patch-kebab-gpu-coherent.py`. Nothing has run on the phone.
  - **GPUVM:** bank 1's MAIR0 is 0xff44 (`KVGProgram`). Index 1 is write-back, read- and write-allocate; index 0 stays 0x44, so the kernel's own memory and every mapping not marked coherent are as before. `KVGProgram` refuses any other value.
  - **The switch:** `/chosen` `hios-gpu-coherent`, a 32-bit word read when GPUVM attaches. 0 keeps MAIR0 at 0x44, and no import is ever coherent: kernel 123's behaviour. Absent, on.
  - **Coherent imports:** `KUCMap` marks an import coherent when it is writable or pinned (not a copy, 0080) and coherency is on. Its entries get AttrIndx 1, and it is never cleaned or invalidated: not before a submission, not after a wait, not when freed. Each skip is counted. `KUCSeen()` still runs, so 0070's `seen` and `kuc_dirty` keep their meaning. Imports not coherent are flushed as in 0091.
  - **The self-test, once, on the boot thread right after serving begins** (`kebab_gpu_coherent_probe()`):
    - Coherency starts off for the boot. The probe opens a space of the kernel's own, and only imports in that space may be coherent while it runs.
    - It imports 16 KiB of kernel memory (cleaned when allocated, then never again) and maps it writable. It checks the import is marked coherent and its leaf entry has AttrIndx 1.
    - The CPU writes a word into each of 32 source lines (left dirty in its caches) and reads 32 target and 32 destination lines (zero; now clean in its caches).
    - One submission: for each line, CP_MEM_TO_MEM copies the source word into the target, and CP_MEM_WRITE writes a word into the destination. The GPU's read must see the CPU's dirty line, and its writes must reach the CPU's view of lines the CPU holds.
    - After the fence (1 s limit), the CPU reads the 64 words without any flush. It also checks that both sides counted the import's flush as not made.
    - All 64 right: coherency on for the boot (state 2), for every process. Anything else: off (state 0), and every import is flushed as before. The step that failed and its value are kept.
    - For the record, the targets and destinations are then cleaned and read again: what reached memory.
    - The memory stays the probe's for the boot, so nothing else can be given lines it left in a cache.
    - This is a new GPU command stream (two packet kinds, one submission) and a new MAIR0 value; the owner approved both with the build. Running it is asked separately.
  - **Printed:** at boot `KEBAB GPUSERVE: coherent probe; result= state= asked= mair0= step= why= bo= attrs= copied= written= mem_copied= mem_written= us=`; console `ACCEL?` adds `KEBAB GPUSERVE: coherent; state= maps= submit_skipped= wait_skipped= free_skipped= probe= step= copied= written=`.
  - **What it doesn't test:** the probe uses the command processor's memory path. Shaders reach memory through UCHE and CCU, which it doesn't exercise. For those, the evidence is mainline Linux's (the same chip, mapped the same way) and the screen in the run.
  - **Host test `tools/host-tests/gpu-coherent/`** (0091's, extended; it lifts the patched code from the headers):
    - Which imports are coherent in each state: off, the probe's space only, on. Copies and owned buffers never are; pinned ones are.
    - The leaf attributes: index 1 when coherent, otherwise exactly 0091's.
    - 0091's frame, unchanged with coherency off. A frame with coherent, non-coherent, pinned and copied imports: coherent ones are never flushed, `seen` follows the retired fences, `kuc_dirty` stays right, and a freed coherent import isn't flushed.
    - 12 random runs of 20,000 steps, every other import coherent, half across the 32-bit fence wrap and half with 0091's skip off: after every wait, each import not coherent still meets 0091's rule.
    - The report's four lines fit the kernel's 255 bytes with 16-digit counts.
    - Three mutants are caught: copies made coherent, the wait side skipping imports that are not coherent, and coherent imports still flushed before a submission.
  - **Build:** kernel 124: kernel.macho `fb7c029f…`, prelink `7a800ebf…`, unmuted `0f00587b…`. The patched headers on the Mac are byte for byte the ones the host test ran. No diagnostics on added lines in either unit that includes them (the GPU unit: 16, the framebuffer unit: 87, all on old lines).
    - `out/kebab-p124g8l6.img` (`f617b860…`, 74,199,040 B): same ADT, trust cache and kernel args as p123 (`build-records/payload-p124g8l6.json`).
    - `out/kebab-p124g8l6nc.img` (`a598f286…`): the same with `hios-gpu-coherent` = 0, ADT `kernel.macho-gpu-overlay8-metal2-level6-nocoherent.adt` (`26ce0bda…`, `build-records/adt-gpu-nocoherent.json`). It is the kill switch with the same kernel; `out/kebab-p123g8l6.img` is the one without 0092.
- **Run 143** (owner: "Yes, run 143"; `out/kebab-p124g8l6.img`, kernel 124, `logs/p143.log`). Overlay generation 8 mounted and XTS checked as in run 142.
  - **The probe passed:** `result=0 state=2 asked=1 mair0=0xff44 step=0 bo=1 attrs=0xf67 copied=32 written=32 mem_copied=32 mem_written=32 us=1586`. The leaf's AttrIndx is 1 (0xf67), and all 64 words were right in the CPU's view without a flush, and in memory. Coherency was on for the boot, 1.6 ms after serving began.
  - **First reading, at 181 s of serving** (`UFS?`, `ACCEL?`):

    | | Run 140 (kernel 123, 166 s) | Run 142 (kernel 123, 159 s) | Run 143 (kernel 124, 181 s) |
    |---|---|---|---|
    | Command buffers | 124 | 126 | 104 |
    | Commit-to-complete, mean / longest | 26.9 / 84 ms | 25.2 / 70 ms | **22.2** / 117 ms |
    | GPU span / host submit span, mean | 13.4 / 4.8 ms | 12.9 / 4.4 ms | 13.2 / **1.1** ms |
    | Commit-to-complete less the GPU span | 13.5 ms | 12.3 ms | **9.0 ms** |
    | Import flushes | 7,835 | 8,758 (11.0 GiB in 0.82 s) | **0** |

    - `KEBAB GPUSERVE: coherent; state=2 maps=346 submit_skipped=3122 wait_skipped=87577 free_skipped=250`. Both flush lines show 0 imports and 0 bytes: 113 submission passes and 2,457 wait passes found nothing to flush.
    - All 20,122 submissions retired, with no recoveries, losses, late fences or GPU fault. No panic or process exit.
    - Waits: 4,879 calls, 3,728 of them polls; 2,457 returned, 2,422 timed out, 1.24 s blocked in all.
    - Storage as before: one failed UFS command in 84,587, the same one at boot (`command 0x00`, line 185).
    - The longest command buffer took 117 ms (runs 140 and 142: 84 and 70 ms). It is one value in 104, at boot; the use will show whether it recurs.
  - **The screen was not seen yet.** The power key was pressed at line 10,154 (`KEBAB KEYS: power PRESSED`), and backboardd turned the display off at line 10,192 by the same path as every display-off in runs 140 and 142. So the camera's frame (`captures/p143/`) shows the panel asleep. Runs 139–142 stayed lit at the lock screen until used.
  - **In use** (owner: "Done, go on", given in place of "Screen looks wrong"). The owner used the phone for about 5 minutes and put it to sleep with the power key. Then `UFS?` and `ACCEL?` were read at 487 s of serving. The figures below are this reading less the boot one: 305 s and 3,054 command buffers, about 10 a second. That use was much busier than run 142's, which also held idle time.

    | | Run 142 in use (kernel 123) | Run 143 in use (kernel 124, coherent) |
    |---|---|---|
    | Command buffers / submissions | 3,450 / 3,498 | 3,054 / 3,093 |
    | Mean commit-to-complete / GPU span / host submit | 37.6 / 20.9 / 4.9 ms | **38.2** / 22.0 / **0.9** ms |
    | Commit-to-complete less the GPU span | 16.7 ms | **16.2 ms** |
    | Import flushes | 998,843 (307 GiB in 24.2 s) | **0** |
    | Submission-side pass / wait-side pass | 3.6 ms / about 3.4 ms a command buffer | **49 µs / 10 µs** |
    | Waiting for `kuc_lock`, wait side | 1.69 s (longest 10.3 ms) | 45 ms (longest 30 ms) |

    - 1,913 imports were mapped coherent. 447,263 submission-side flushes (145 a submission), 3,706,089 wait-side flushes and 1,636 flushes at free were skipped.
    - The longest command buffer took 281 ms, and the longest GPU span 195 ms (run 142: 422 and 178 ms).
    - Waits: 143,345 calls, 89,430 of them polls; 34,044 returned, 109,301 timed out (Turnip's 1 ms slices), 59.7 s blocked in all.
    - All 23,215 submissions retired, with no recoveries, losses, late fences or GPU fault.
    - backboardd's connection reached 1,001 objects at a capacity of 1,024, with `full=0` and `grow_failed=0`.
    - **mediaserverd aborted (signal 6) during the use** (line 19,141), as in run 142. It is not a GPU client.
    - The framebuffer swap still flushes its surface (0092 leaves it alone): 31 flushes in 58 calls, 838 µs each.
- **What 0092 showed: the flushes were not what kept a command buffer waiting in use.**
  - **The kernel's side is now small.** A submission's pass takes 49 µs, and its hold on the lock 0.2 ms. The host submit span fell from 4.9 to 0.9 ms. About 24 s of CPU cache maintenance under the lock, over a use like run 142's, is gone.
  - **At boot, a command buffer completes about 3 ms sooner** (22.2 ms against 25.2–26.9).
  - **In use, commit-to-complete did not change** (38.2 ms against 37.6). The 16 ms beyond the GPU's own time is still there, so the flushes ran while command buffers were waiting for something else.
  - **What is left, per command buffer in use:** the GPU's own 22 ms, and 16 ms more. The likely parts of the 16 ms are:
    - waiting behind earlier command buffers on the GPU (at 22 ms each, a second one committed with the first waits about 22 ms);
    - Turnip's CPU wait before each submission, in 1 ms slices (109,301 time-outs in 305 s).
    - The console's counts can't yet separate them.
  - **The GPU span rose from 20.9 to 22.0 ms in use**, but not at boot (13.2 against 12.9–13.4). The two uses were different, so this doesn't show whether the GPU's snooped reads cost time.
  - **The screen:** the owner reported nothing wrong, so the shaders' paths look coherent as well as the command processor's. 0092 stays on.
- **0093 built (kernel 125): where a command buffer's time goes, kernel side** (owner: "Yes, build 0093"). `local-changes/0093-kebab-gpu-times.patch`, from `tools/patch-kebab-gpu-times.py`. Counts only: no GPU command, register or command-stream change. Nothing has run on the phone.
  - **Each fence's two times, kept by sequence (the last 256):**
    - put on the ring: in `KGFSubmitWords`, under `kgf_lock`, just before the CP's write pointer moves;
    - retired: the GPU interrupt handler's time of the delivery that retired it (`KGFService`), stored before `kgf_retired` moves, so a waiter that sees the fence retired finds its time.
  - **At each retirement** (`KEBAB GPUTIME: ring;` and `run;`):
    - The first fence a delivery retires either **queued** behind the one before it (it was put on the ring before that one retired; queue = from its submission to that retirement) or found the GPU waiting for it (**bubble** = from that retirement to its submission; over 50 ms counts as **idle**).
    - It then **ran** until its own retirement.
    - Other fences retired by the same delivery are counted **together**: their own ends aren't known, so the time the driver saw them is kept as their end.
    - **Deliver** is the driver thread's time from the interrupt to the retirement.
  - **Waits that returned** (`waits;`): called before the fence retired, the wait was **woken** (wake = from the retirement to its return). Called after, it found the fence **done** (late = from the retirement to the call; over 50 ms, **stale**).
  - **Submissions** (`submits;`), against the same thread's last wait that returned since its last submission. Each space keeps its last four threads' waits.
    - **Host** is the time from that wait's return to this submission's call.
    - If that wait was woken by its fence's retirement, the submission was **gated** by it: **detect** is from the retirement to the wait's return. **On_prev** counts those whose fence was the one just before.
    - **None** counts submissions with no such wait on their thread.
  - **What it should show:** queue against bubble says whether command buffers wait for the GPU or the GPU waits for them. Gated, detect and host say how much of a bubble is Turnip's CPU wait and the host's turnaround. Run against the GPU span (`ACCEL?` row 13) says how much of a fence's time is the GPU's own.
  - **Host test `tools/host-tests/gpu-times/`:**
    - It lifts 0093's code from the patched headers and checks that each call sits where it should: the submission's time before the write pointer moves, the retirement's before `kgf_retired` moves, the reset with each run, the wait's record under `kuc_lock`.
    - Hand-worked timings: an idle GPU, bubbles, a queued fence, two fences in one delivery, a fence put on the ring before the one before it was seen; woken, late, stale and unknown waits; submissions gated on the fence before, on an older one, after a wait that found its fence done, and with none.
    - A space's thread slots, the 32-bit sequence wrap, and a delivery of 1,000 fences (the oldest 744 counted unknown).
    - 8 random runs of 4,000 submissions on an in-order GPU, a quarter of them short enough to retire together, half across the wrap, against a reference written apart from the code.
    - The four report lines fit the kernel's 255 bytes with 16-digit counts.
    - Five mutants are caught: a first fence's end taken when seen, the unknown count dropped, a fifth thread not replacing the oldest slot, a wait used by two submissions, and a queue boundary moved by 1 µs.
  - **Build:** kernel 125: kernel.macho `594887b2…`, prelink `19e1689a…`, unmuted `bb9a87aa…`. The patched headers on the Mac are byte for byte the ones the host test ran. No diagnostics on added lines in either unit (16 and 87, all on old lines).
    - `out/kebab-p125g8l6.img` (`09ad9a7c…`, 74,199,040 B): same ADT, trust cache and kernel args as p124 (`build-records/payload-p125g8l6.json`). 0092's coherent imports are in it. `out/kebab-p124g8l6.img` is the one without 0093.
- **Run 144** (owner: "Yes, run 144"; `out/kebab-p125g8l6.img`, kernel 125, `logs/p144.log`). Overlay generation 8 mounted and XTS checked. The coherency probe passed as in run 143 (`result=0 state=2`, 64 of 64, 1.7 ms). The power key was pressed before the reading (line 13,093), so the display was off.
  - **First reading, at 163 s of serving:** 153 command buffers, commit-to-complete 22.9 ms mean (run 143: 22.2), GPU span 13.9 ms, host submit span 1.7 ms. All 20,169 submissions retired; no fault, panic or process exit. No import flushed.
  - **The GPUTIME lines, 160 fences:**
    - **Run:** 2,131 ms in all, 13.3 ms a fence (longest 36 ms). That is the GPU span (13.9 ms), so a fence's run is the GPU's own time.
    - **Queued:** 11 fences, 143 ms in all (longest 21 ms): 0.9 ms a fence. At boot, command buffers rarely wait behind each other.
    - **Bubbles:** 65, 1,093 ms in all (16.8 ms each, longest 50 ms). **Idle** (over 50 ms): 84. The GPU mostly waits for work at the lock screen.
    - **Delivery:** the driver thread took 0.14 ms on average from the interrupt to the retirement (longest 0.37 ms). No fence retired together with another.
  - **Waits that returned: 5,738.**
    - 116 were woken by the retirement, 0.16 ms after it on average (longest 0.39 ms).
    - 5,563 found the fence already done, on average **5.4 ms after its retirement** (longest 48 ms); 59 more over 50 ms after. These are polls (7,810 of the 9,604 calls had no time-out).
  - **Submissions: 160.** None was gated by a blocking wait on its own thread. 39 came after a wait that found its fence done (71 ms in all from that wait's return); 121 had no wait on their thread.
  - **What the boot reading says:**
    - The kernel's own steps are quick: the driver retires a fence 0.14 ms after the interrupt, and a blocked waiter wakes 0.16 ms after that.
    - **The fences are found late.** Most completions are found by polls that come about 5 ms after the retirement. A blocking wait would see them at once.
    - Turnip's CPU wait before a submission did not hold any back at boot.
    - The use will show whether this holds under load, where run 143 had 16 ms beyond the GPU's time.
  - **In use** (owner: "Done, go on"). `UFS?` and `ACCEL?` were read at 346 s of serving. The figures are this reading less the boot one: 184 s, 2,571 command buffers (14 a second, busier than run 143's 10), 2,606 fences, about 60 draws a command buffer.

    | Per command buffer, in use | Run 143 (kernel 124) | Run 144 (kernel 125) |
    |---|---|---|
    | Commit-to-complete / GPU span / host submit | 38.2 / 22.0 / 0.9 ms | 37.1 / 20.3 / 1.0 ms |
    | Commit-to-complete less the GPU span | 16.2 ms | 16.8 ms |

    - **Run:** 20.1 ms a fence (longest 135 ms), the GPU span again.
    - **Queued:** 904 fences (35 %), 32.7 ms each on average (longest 179 ms). That is **11.3 ms a fence**.
    - **Bubbles:** 1,502, 13.1 ms each (19.7 s in all). **Idle:** 146. **Together:** 54.
    - **The kernel's own steps:** delivery 0.14 ms; a blocked waiter woken 0.15 ms after the retirement (2,000 of them, longest 0.48 ms).
    - **Waits that returned: 29,257.** 26,227 found their fence already done, on average **9.5 ms after it retired** (longest 50 ms); 1,030 more over 50 ms after. 86,629 of the 128,846 calls were polls.
    - **Submissions:** none gated by a blocking wait on its own thread; 180 after a wait that found its fence done; 2,426 with no wait on their thread.
    - The GPU ran 52.3 s of the 183.6 s (28 %), in bursts.
    - All 22,775 submissions retired; no recovery, loss or GPU fault. backboardd's connection reached 1,245 objects (it grew to 2,048) with `full=0`.
    - **mediaserverd aborted (signal 6) again** (line 17,464), as in runs 142 and 143. It is not a GPU client.
- **What 0093 showed: in use, a command buffer waits mostly for the GPU.**
  - **Of the 16.8 ms beyond the GPU's own time, about 11.3 ms is queueing behind earlier command buffers.** A third of the fences arrive while the GPU is still running earlier work, and wait 33 ms on average: about one and a half command buffers ahead. The GPU is busy only 28 % of the time, but in bursts.
  - **Turnip's CPU wait before a submission held none back** (gated 0, at boot and in use). The GPU-side wait that was to replace it would gain nothing; it is dropped.
  - **The kernel's own steps are fast:** 0.14 ms from the interrupt to the retirement, 0.15 ms more to wake a blocked waiter.
  - **The remaining 5 ms or so** is before the kernel (commit to submission, about 1 ms) and after it: completions are mostly found by polls, 9.5 ms after the retirement on average. How many of those polls stand between a retirement and its completion handler isn't known from the kernel's side.
  - **So the lever is the GPU's own time:** 20 ms a command buffer of about 60 draws, in Turnip's sysmem mode (`TU_DEBUG=sysmem,nocb`, forced by our plug-in, as houji's), at the top clock (587 MHz). Shorter GPU work also shortens the queue behind it.
- **Where the GPU's 20 ms goes, researched from source** (owner: "Yes, research"; no phone step; the phone stays in run 144). Turnip with houji's overlay (`~/kebab/work/build/turnip-src`), metal2vulkan as built (`m2v-hj0005`), houji's plug-in (`build/houji`), all read as data.
  - **What a command buffer draws** (`ACCEL?` row 0, run 144's use less its boot): 7.5 render passes, 2.2 of them full-screen, 60 draws, 0.5 blits, no compute. Passes are up to 2.75 M pixels, the iPhone X's 1125 x 2436.
  - **Every draw in a colour pass flushes per overlap.**
    - metal2vulkan makes every colour pass a framebuffer-fetch pass on a device with `rasterizationOrderColorAttachmentAccess` (`render_pass.rs:1799`, `framebuffer_fetch.rs:112`), which Turnip offers (`tu_device.cc:817`).
    - So every pipeline in it carries `RASTERIZATION_ORDER_ATTACHMENT_ACCESS` (`pipeline/graphics.rs:1048`), whether or not its shader reads the attachment. Turnip also counts the pass a feedback loop.
    - In sysmem mode Turnip then sets `GRAS_SC_CNTL.single_prim_mode = FLUSH_PER_OVERLAP_AND_OVERWRITE` for each draw (`tu_pipeline.cc:3787`). Only A7xx GPUs skip this (`has_coherent_ubwc_flag_caches`, `freedreno_devices.py:788` in `a7xx_base`).
    - Overlapping primitives are then drawn one after another, each written through. A compositor stacks overlapping layers, so this is plausibly a large share of the 20 ms. Not measured.
    - houji's device is an A7xx, so their "autotune felt no different" need not hold here.
  - **Textures re-copied on the GPU for every command buffer.**
    - metal2vulkan answers `minimumLinearTextureAlignmentForPixelFormat:` with 16 bytes, Apple's value (`capabilities.rs:350`). Turnip takes a linear image only at a 64-byte pitch (128 for 8-byte pixels; run 120's finding).
    - So rows laid at Apple's alignment are refused (`tu_image.cc:769`, `WK0` 897 times) and become shadows. In run 144: 1,331 shadows, 897 for the pitch, 203 as render targets, 194 for placement.
    - Each shadow is copied in whole by GPU commands in the command buffer (`encoder.rs:1580`; no dirty-page log is offered, `dg0`). In use that is **21 copies and 5.0 M texels per command buffer**, about two full screens. *(Run 145 and the research after it: of these, about 1 M texels a command buffer were the pitch-refused textures over host pages; the rest are IOSurface shadows, copied in again by every command buffer.)*
    - A rough fit of the GPU span over the readings of runs 135–144 (all at 587 MHz) gives 1.3–2.4 ms per million texels: 6–12 ms of the 20 ms. The inputs move together, so this is a pointer, not a measurement.
  - **Ruled out or small:**
    - `nocb` does nothing on the A650: it is read only on A7xx.
    - houji's Turnip overlay adds no flush or wait to the command stream (`flushall`/`syncdraw` unset).
    - Per pass: a clear is a blit plus a cache flush and a WFI; the end-of-pass barrier is a flush and a WFI. Both are small at 7.5 passes.
  - **GMEM** (Turnip's tiles in on-chip memory, instead of sysmem):
    - Autotune would send every metal2vulkan colour pass to GMEM, because of the flush above (`tu_autotune.cc:1769`). There draws flush only per overlap, and blending and clears stay on-chip.
    - ~~It needs the kernel to program the UCHE GMEM range~~ **Corrected 2026-12-13:** it doesn't. Linux leaves the UCHE GMEM range unwritten on the A650 family and reports `gmem_base` 0, as we do (see "Research, source only: GMEM" below).
    - houji's BGRA8 GMEM colour note has no detail in their tree. It is the riskiest lever.
  - **UBWC:** on for Turnip's own optimal images; never for IOSurfaces (imported linear).
    - ~~Nothing programs `RB_NC_MODE_CNTL`, `TPL1_NC_MODE_CNTL` or `SP_NC_MODE_CNTL`~~ **Corrected 2026-12-13:** our init table writes all three (`0x8e08` = 0x816, `0xb604` = 6, `0xae02` = 0x26, `KebabA650CpRegisters.h`); whether the values match Linux's `a6xx_set_ubwc_config` for the A650 is not checked. Turnip lays UBWC images out for a highest bank bit of 16.
    - A lead for the rendering faults (the purple tint), not for speed. Set aside, as the owner asked.
  - **The polls, traced** (`tu_knl_darwin.cc`, Mesa's `vk_sync_timeline.c`, metal2vulkan's `completion.rs`):
    - Most of the "already done" waits are Turnip reaping freed buffers (`darwin_reap_locked`) and Mesa's timeline clean-ups (`vk_sync_timeline_gc_locked`), not the completion path. So their 9.5 ms average is not how late completions are seen.
    - **Completions are seen by one waiter thread a queue** (`metal2vulkan-queue-wait-N`). It blocks in 1 ms kernel waits on the front of the queue's timeline. A completion is seen late only when the waiter arms after the retirement, for example while it runs the previous turn's handlers.
    - Two busy loops: Mesa's ANY wait over emulated timelines spins with no sleep (`vk_sync.c:411`), used by metal2vulkan's scheduler for up to 100 ms (`scheduler/mod.rs:1036`). Turnip's ANY wait polls with `usleep(200)`.
    - Turnip's 1 ms slices could be longer: our decoder drops the connection lock before it waits (`KebabGpuAbiDecoder.h:586`), and the kernel's wait holds no lock while it sleeps.
  - **What this means:** the GPU's own time is the lever (it also sets the queueing), and two causes in it are each plausibly several ms: the per-overlap flush and the shadow copies. The completion path costs a few ms at most.
- **hj-0009 built: the plug-in answers Turnip's linear pitch** (owner: "Yes, build hj-0009"; `local-changes/hj-0009-plugin-turnip-linear-alignment.patch`, 133 lines, on top of hj-0007; the runtime is hj-0005's copy, unchanged). Built on the Mac; nothing on the phone yet.
  - **The rule** (Mesa's `fd6_layout.c`, read as data): a linear image whose layout the caller gives is refused unless its pitch is a multiple of 64 bytes for a texel of up to 4 bytes, 128 for 8 and 256 for 16 (another size as its next power of two).
  - **The bridge** (`NativeMetalObjects.rs`):
    - `minimumLinearTextureAlignmentForPixelFormat:` answers the runtime's 16 bytes raised to that pitch for the format's texel. The texel is the Vulkan format's block that the runtime holds a texture over a buffer in (`metal2vulkan::metal::format::byte_format`). `A8Unorm`'s first candidate is a 1-byte format either way.
    - The device's alignment counts, which name no format (`deviceLinearTextureAlignmentBytes`, `linearTextureAlignmentBytes`, `iosurfaceTextureAlignmentBytes`, `iosurfaceReadOnlyTextureAlignmentBytes`, and the bridge's own `deviceLinearReadOnlyTextureAlignmentBytes`), answer 128. That covers texels up to 8 bytes (`RGBA16Float`).
    - Which of these Core Animation reads is not known, so all of them change.
  - **The frontend** counts how often each is asked: `LA f d l s r o` at the end of the `DC` row (`f` per format, then the five counts in that order). A function-local static, not `std::call_once`, so the imports stay those of build 7.
  - **Host test** (`tools/host-tests/hj-0009-align/`): `build.sh` copies the patched bridge's marked block and runs `test.rs` against `fd6_layout.c`'s rule written out. Four tests pass: known sizes; for texels of 1 to 32 bytes and widths up to 4,096, rows at the answer are taken and half of it is refused for some width; run 120's 1080-pixel rows and the 1125-pixel ones; the counts. Six mutants all fail it.
  - **The plug-in:** `metal-kebab8`, offline, Rust 1.98.0 only. Only the plug-in's and the runtime archive's hashes differ from build 7. The same 3 warnings, the same 444 imports and 7,240 exports. Info.plist, Turnip, CodeResources and the clients file unchanged. 24,960,480 bytes, cdhash `987fe2ed…`, SHA-256 `719c6912…`. Record `build-records/metal-build-8.json`.
  - **Owner module generation 8:** generation 7 rebuilt byte for byte first. `work/payload/kernel.macho-app-owner8.trustcache`: 68,588 B, `10950b7b…`, entries `987fe2ed…` and `e148c441…`, ValidTrustCaches port passed, 36 bytes from generation 7, all in the owner module; Apple's three modules unchanged. Record `build-records/trust-bundle-owner8.json`.
  - **Overlay generation 9:** generation 8's 8 entries with only the plug-in changed. Files 42,239,139 B; manifest `faf0cfa1…`, stage record `7d5324ac…`, blob 13,301,161 B (`9ec96b2a…`). On the phone `/private/preboot/.hios-gpu-9`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-9.json`.
  - **ADTs** (`build-records/adt-gpu-overlay9.json`), from generation 8's inputs: staging `2f244df1…`, normal (switch 2) `7b30ba5c…`, with `hios-gpu-level` = 6 `124325b8…`.
  - **Images** (kernel 125, owner module 8):
    - **145a, staging:** `out/kebab-p125g9stage.img` (`8caef2c2…`, 88,801,280 B): run 136a's arguments with a fresh clock. Records `payload-p125g9stage.json`, `boot-tail-p125g9stage.json`.
    - **145b, normal:** `out/kebab-p125g9l6.img` (`d3348d9b…`, 74,199,040 B): run 144's image with the generation-9 ADT and owner module 8; the same kernel and arguments. Record `payload-p125g9l6.json`.
    - The kill switch: run 144's image `out/kebab-p125g8l6.img` (generation 8 stays on Preboot).
- **Run 145a** (owner: "Yes, run 145"; `out/kebab-p125g9stage.img`, `logs/p145a.log`): generation 9 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-9` (6 files, 42,239,139 bytes), `PASS (8 names listed)`, then the deliberate panic. The GENI `ADT/backend resource contract rejected` line is in every staging boot (134a, 136a).
- **Run 145b** (`out/kebab-p125g9l6.img`, kernel 125, `logs/p145b.log`): generation 9 mounted (8 names listed), the coherency probe passed (`result=0 state=2`, 1.6 ms). No fault, panic, recovery or process exit by 202 s. The power key was pressed twice (lines 8,392 and 9,480); the display was on at the readings.
  - **What hj-0009 aimed at worked:**
    - **No pitch refusal** (`TS pi0`; run 144 at boot: 177). Shadows 107 (run 144 at boot: 295): 53 render targets, 51 placement.
    - **Core Animation reads Apple's private `deviceLinearReadOnlyTextureAlignmentBytes`** (`LA o344`). Also `iosurfaceReadOnlyTextureAlignmentBytes` twice (`r2`); never the per-format query or the other counts.
    - Textures in place 292, 128 of them pitched (run 144: 212, 86).
  - **Unexpected: the idle lock screen is composited about 49 times a second.**
    - 5,111 command buffers by 158 s, and 2,160 more in the next 44 s. Run 144 made 153 by 163 s, with the display on for most of its boot.
    - Each one is the same: 1 full-screen pass of about 9 draws, 7.3 ms of GPU time, commit-to-complete 8.5 ms.
    - Two full-screen surfaces go through the surface cache (11.2 MB each, 1125 x 2436 x 4), and 3 shadow copies bring in one full screen of texels (2.74 M). Nothing is copied back.
    - The GPU ran 55.7 s of the first 202 s (28 %). Only 64 gaps over 50 ms since serving began, so it ran from the start, not from the power presses.
    - **The home bar moves constantly** (owner: "the nav bar is also moving constantly"). So the frames are real: something animates without end. A 6 s camera clip at 10 frames a second (`captures/p145b/idle-clip.mp4`) was too coarse to see the thin bar; the rest of the screen holds still. The lock screen looks as in run 139 (`captures/p139/screen-idle.jpg`).
    - **No earlier boot did this.** Command buffers a second at the first reading: 0.1 to 1 in most runs from 120 to 144 (run 144: 0.9), 7 to 9 in runs 128, 131 and 134b; **32 in run 145b**, and 49 between its two readings.
    - Only the plug-in's answers changed (same kernel, same Turnip), so they most likely set this off. How the alignment of Core Animation's read-only linear textures leads to an endless home-bar animation is not known. One guess, not checked: the bar's colour follows the brightness behind it, which Core Animation measures from the rendered frame; a wrong measurement each frame could keep the bar changing.
  - **The kernel's own steps** at boot: queued 87 of 5,557 fences; run 7.4 ms a fence; a blocked waiter woken 0.09 ms after retirement (5,082 of them).
  - `UFS?`: 96,356 commands, 1 failed (the usual command `0x00`).
  - **In use** (owner: "Used it."). `UFS?` and `ACCEL?` read at 1,988 s of serving, less the 202 s reading: 1,786 s, 34,513 command buffers (19 a second), with the home bar's frames mixed in, so the figures per command buffer do not compare with run 144's.
    - Per command buffer: commit-to-complete 10.8 ms, GPU span 8.5 ms, host submit 0.45 ms; 1.8 passes, 15 draws, 1.15 full-screen. Queued 4.8 % of fences, 0.9 ms a fence. The GPU ran 16 % of the time.
    - Per full-screen pass: GPU 7.4 ms (run 144's use: 9.4), texels copied in 2.54 M (run 144: 2.33 M).
    - **Texels first copied in over host pages: 0.013 M a command buffer** (run 144's use: 0.96 M). Pitch refusals 0; shadows 479 (188 render targets, 260 placement).
    - Core Animation asked `deviceLinearReadOnlyTextureAlignmentBytes` 2,059 times, `iosurfaceReadOnlyTextureAlignmentBytes` 3 times, nothing else.
    - All 61,945 submissions retired; no recovery, loss or GPU fault; no stand-in or stale read (`si0 sd0`). **mediaserverd aborted (signal 6) again** (line 30,843), as in runs 142–144.
    - **The owner: "app library has the background black again".** The App Library's background is drawn black, as the sheet's wallpaper was in runs 117–120, again without any error counted.
    - The new camera placement (owner: `FOCUS=550 QP=23`) shows the Home Screen sharp and normal (`captures/p145b/after-use.jpg`).
  - **What the copy counters say** (metal2vulkan's `work_counts.rs` and `shadow.rs`, read as data; first recorded here wrongly as "copied once each", put right by the research below):
    - `TC hin` counts each encoder's first copy of a shadow over host pages ("each encoder's first copy in"), and a command buffer's first encoder always copies a shadow in again. So the pitch-refused textures were copied in every command buffer that used them: 0.96 M texels a command buffer in run 144's use, 0.013 M with hj-0009.
    - The rest (about 4 M texels a command buffer in run 144's use, 2.5 M a full-screen pass in 145) are first copies of IOSurface shadows (`Backing::Surface`), which `TC` does not show apart. Two full-screen surfaces go through the surface cache in every frame.
    - Those shadows are made as render targets (`rt`, 188) or for placement (`pl`, 260), not for the pitch.
  - **What 145 showed:**
    - hj-0009 did what it was built for: no pitch refusal, and the copies over host pages fell from 0.96 M to 0.013 M texels a command buffer, about a fifth of run 144's copies.
    - **It also brought two faults:** the home bar animates without end, and the App Library's background is black. Both are Core Animation's material effects: the bar's colour follows the brightness behind it, and the App Library's background is a blur of the wallpaper. Both read textures that hj-0009 now lets Turnip read in place, perhaps the 8-byte `RGBA16Float` ones (507 kinds over buffers) that the counts' 128 admits. Not checked.
    - So hj-0009 costs more than it gains as it is.
- **Run 146: back to generation 8** (owner: "Yes, back to 8"; `out/kebab-p125g8l6.img`, run 144's image, `logs/p146.log`). Generation 8 mounted (8 names listed, check 0.73 s), the coherency probe passed (1.7 ms).
  - At 154 s of serving: **49 command buffers (0.3 a second, run 145b: 32)**, the GPU busy 0.67 s in all. Pitch refusals are back (`pi27`), as before hj-0009.
  - All 20,065 submissions retired; no fault, recovery or process exit.
  - The lock screen on camera is as in run 144 (`captures/p146/screen.jpg`).
  - So the endless frames came with hj-0009's answers, not with anything else on the phone. Generation 9 stays on Preboot, unused.
- **Research, source only: the per-frame surface copies and hj-0009's black** (owner: "Yes" to the research; two read-only passes over metal2vulkan, the plug-in and Turnip, the key points checked in source).
  - **Why the full-screen surfaces are copied in every frame:**
    - The plug-in imports each IOSurface as a no-copy host buffer and makes a new runtime texture, so a new shadow, at every `newTextureWithDescriptor:iosurface:plane:`; only the import is cached (`NativeBridgeMetalFrontend.mm:1667-1685`).
    - metal2vulkan never trusts a shadow from one command buffer to the next: the first encoder of each command buffer that uses it copies it in again, so the CPU's writes since the last commit are seen (`shadow.rs:10-23`, checked). Nothing reads the IOSurface's seed (only the old `OfflineMetalFrontend.mm`, checked).
    - Why they are shadows: `rt` is any usage that includes render target, and usage 0 ("unknown") counts as every usage (`in_place.rs:254-256`, `texture_descriptor.rs:602-611`). `pl` is a copied host buffer, or `placed()` failing: offset, size (Turnip pads rows to 4) or memory type.
    - **Levers, smallest first:**
      1. Print two counts the runtime already keeps: `shadow_texels_first_copied_in_large_surfaces_stood_earlier` (the same texture copied again) against `..._unstood` (a new texture each frame).
      2. A seed-gated copy through the runtime's existing dirty-page hook (`HostMemory::with_dirty_pages`, `host_memory.rs:385`): copy only when the surface's seed moved. Correct only if every writer bumps the seed. CPU writers that lock and unlock do; GPU writes through this plug-in do not, unless it locks and unlocks a surface after a command buffer that wrote it.
      3. Cache the plug-in's texture per surface and descriptor, if new textures dominate.
      4. In place: owner-level policy work for render targets.
    - **On the CPU too:** `flushSurfaces` cleans each surface's whole allocation at commit and again at completion (`.mm:404-420`): about 45 MB of cache maintenance a command buffer for two full-screen surfaces. The same seed could skip it.
    - Merges of render-target shadows are not counted as copies back, so "nothing copied back" does not rule out a keep-and-merge each frame.
  - **hj-0009's black:**
    - Not a layout or memory mismatch: the in-place path builds the Vulkan image as Turnip wants, its pitch honoured exactly and its alignment, base and size checked before use (`in_place_image.rs`, `fd6_layout.c`). "Read-only" means only sampled and picks no memory path; read-only memory is our kernel's (0080, 0082).
    - **Most likely, not checked:** the newly in-place textures lost the ordering their shadow copy gave them. They are sampled while the GPU writes the same bytes (a render target or a blit), now relying on Core Animation's fences and Turnip's cache flushes, where before the copy in was the runtime's own transfer. A race fits both the home bar that keeps changing and black reads.
    - To decide: an A/B keeping hj-0009 with the plug-in's `host_page_textures = Shadow` policy (one line, `NativeMetalObjects.rs:168`), and a count of in-place images whose bytes the GPU also writes.
    - Also: `requiredLinearTextureBytesPerRowForDescriptor:` and the texture-layout path still lay rows at 16 bytes (`NativeMetalObjects.rs:932-945`), against hj-0009's 128.
- **0094 built (kernel 126): `GPUPERF`, the GPU's performance counters** (owner: "can you try something more technical like measure the IPC on the GPU? For the screen to run at 120Hz (which the hardware should), the end-to-end time should sit below 8.3ms"). `local-changes/0094-kebab-gpu-perf.patch`, from `tools/patch-kebab-gpu-perf.py` and `tools/KebabNativeA650Perf.h`. Nothing has run on the phone.
  - **Already there:** the init list sets `RBBM_PERFCTR_CNTL` 1 and `CP_PERFCTR_CP_SEL_0` 0, every GPU cycle (`GPUSPEED` read it in run 113). The GPU runs at 587 MHz (level 6) in these images.
  - **`GPUPERF`** (console command 131, a GPU command on the console's GPU thread like `GPUSPEED`, refused while the boot chain runs):
    - The first in a boot **arms 69 counters in 7 blocks**: one command buffer waits for the GPU to idle (`CP_WAIT_FOR_IDLE`), writes the 69 select registers (one `CP_TYPE4` packet a block) and waits again. Turnip's performance queries and Mesa's `fdperf` write them this way; `fdperf` warns that writing them by MMIO while the GPU works "will end in tears". `CP_PROTECT` covers none of them (checked against the driver's table). Not touched: `CP_PERFCTR_CP_SEL_0` (the cycle counter) and `SP_PERFCTR_SP_SEL_0` (Mesa reserves it). Turnip already sets the shader counters' stage mask to every stage. Nothing else is written.
    - Every `GPUPERF` reads the 69 counters, the cycle counter and the 19.2 MHz always-on counter with `CP_REG_TO_MEM`, and the selects back. Later readings print each count's growth since the arming. A changed select (a recovery's reset, another writer) marks the reading stale, and the next `GPUPERF` arms again.
  - **What it measures** (countables from Mesa's `a6xx_perfcntrs.xml`):
    - **IPC:** the shader processors' instructions (vertex and fragment, and the fragment ones by kind: full and half ALU, EFU, texture, varyings) per SP busy cycle; ALU and EFU working cycles; waves; instruction-cache misses.
    - **Where the shaders wait:** SP stalls on the texture units, the render backend, UCHE and VPC.
    - **Texture:** TP busy, UCHE stalls, latency, L1 requests and misses, pixels, filter work.
    - **Render backend:** RB busy, CCU stalls, colour reads and writes (a read per pixel written means blending, or the per-overlap flush making the colour cache reload), 3D pixels, and 2D (blit) cycles and pixels: the shadow copies.
    - **Colour cache and memory:** CCU blocks, hits and partial reads; UCHE busy, memory read beats, latency, RAM reads and writes.
    - **Command processor:** busy while the rest of the GPU idles, cache flushes, the two wait-for-idle stalls; the GPU busy and the draw-call, UCHE and bus interfaces busy (RBBM).
  - **Host test `tools/host-tests/gpu-perf/`:**
    - The 69 countables against Mesa's names (a table generated from `a6xx_perfcntrs.xml`); the select and counter registers against Mesa's `a6xx.xml`, typed in the test apart from the header.
    - The words on a CP model: exactly the 69 selects written, between two waits for idle; a reading writes nothing, and every count lands where the reading takes it; the packet headers' parity.
    - The lines fit the kernel's 255 bytes even with 20-digit counts.
    - Five mutants caught: `SP_SEL_0` written, the UCHE selects one register low, counters read 32-bit apart, a wrong countable, the second wait for idle dropped.
  - **Build:** kernel 126 (`rebuild.sh 126`; `ATH11K_SYMBOLS=805`, prelink and storage checks passed): `kernel.macho` `07744601…`, prelink `be2f4014…`, unmuted `f9e43c42…`. No warning on an added line (1,398 in all, from recompiling `kebab_usb.c` and its headers). The tree's header is byte for byte the host-tested one.
  - `out/kebab-p126g8l6.img` (`a5ec1897…`, 74,199,040 B): run 144's image (generation 8, its ADT, owner module 7, the same kernel args) with kernel 126 (`build-records/payload-p126g8l6.json`).
- **Run 147: `GPUPERF` on the phone** (owner: "Yes, run 147"; `out/kebab-p126g8l6.img`, kernel 126, `logs/p147.log`). Generation 8 mounted, the coherency probe passed, the GPU boot chain passed. No fault, recovery or panic; all 22,707 submissions retired. mediaserverd aborted (signal 6) once, as in runs 142–145.
  - **Arming** (2 minutes after the boot chain, at the lock screen): `sel_ok=69/69`, `cntl=0x1 sel0=0`, 398 words, no fault, the space back. The counters' first values are large (the cycle counter about 1.4 × 10^19): most likely the counter memory is not cleared at power-on. Only growth is used.
  - **Clock:** 586,999 kHz over 72 s and over 497 s. The GPU runs at the 587 MHz we set.
  - **Idle minute** (72 s at the lock screen): the GPU busy 35 ms in all. The 2D engine was alive 78 % of that, and the memory interfaces busy 94 %.
  - **In use** (owner: "Done, go on"; 425 s, 2,562 command buffers, against the idle reading and the `ACCEL?` beside it):
    - **The counters agree with the plug-in:** GPU busy (RBBM `STATUS_MASKED`) 21.70 ms a command buffer, the plug-in's GPU span 21.70 ms. Commit to complete 37.9 ms; 6.6 passes (2.2 full-screen), 62 draws.
    - **The 2D engine is alive 18.4 ms of the 21.7 (85 %).** It moved 16.3 M pixels a command buffer (6 screens) at 1.5 pixels a cycle, while the memory interfaces were busy 92 % of the GPU's busy time. 3D drawing wrote 10.8 M pixels (3.9 screens) in the RB's remaining 5.4 ms, at 3.4 pixels a cycle.
    - **What the 2D engine does:** the shadow copies are 4.85 M of the 16.3 M texels a command buffer (`TC`; 1.02 M of them over host pages). The rest is most likely Turnip's clears: in sysmem mode every render-pass clear is a 2D blit over the attachment (`tu_clear_blit.cc` `clear_sysmem_attachment`, `r2d_ops`), and there are 6.6 passes a command buffer, 2.2 of them full-screen. Not yet split by counters.
    - **The shaders are not the limit.** Instructions per SP busy cycle: 0.89 (vertex and fragment, the counters summing about four units, SP busy 4.1 × GPU busy). ALU working only 11 % of SP busy; stalled on UCHE 39 %. 4.3 fragment instructions a 3D pixel: Core Animation's shaders are short. The SP counts as busy during blits (the 2D engine reads its source through the TP), so these shares include them.
    - **Texture and memory:** TP L1 misses 62 %; TP stalled on UCHE 25 %. UCHE's memory latency 220 cycles; arbiter stalls 13 % of UCHE busy.
    - **The per-overlap flush is small:** colour reads 0.23 M against 3.39 M writes a command buffer (7 %), CCU hits 80 %, RB stalled on the CCU 8 % of GPU busy. CP busy while the rest idles 0.25 %, wait-for-idle stalls 3.6 %, 14 cache flushes a command buffer.
  - **What it means for 120 Hz** (owner: the end-to-end time should sit below 8.3 ms):
    - Without the 2D work, a command buffer's GPU time would be about 3.3 ms; the queueing behind earlier GPU work (961 of 2,698 fences queued) would shrink with it.
    - So the levers are the blits, not the shaders: the clears (GMEM, where clears stay on-chip) and the shadow copies (the seed-gated copy).
- **0095 built (kernel 127): `GPUPERF` splits the 2D engine's pixels into copies and clears** (owner: "Yes, both", to this and the GMEM research). `local-changes/0095-kebab-gpu-perf-split.patch`, from `tools/patch-kebab-gpu-perf-split.py` over 0094's header.
  - **The idea:** a copy reads its source through TP and the CCU; a clear reads nothing. So the source pixels TP fetched for the 2D engine, against the 2D engine's pixels written, give the copies' share.
  - **Six countables swapped** (Mesa's `a6xx_perfcntrs.xml`), for counters that told little in run 147:
    - TP `LATENCY_CYCLES`, `LATENCY_TRANS`, `STARVE_CYCLES_SP` → `2D_OUTPUT_PIXELS`, `2D_OUTPUT_PIXELS_POINT`, `2D_OUTPUT_PIXELS_BILINEAR` (`LATENCY_TRANS` read 0, and the other two grew faster than the clock).
    - RB `STARVE_CYCLES_SP` → `2D_STARVE_CYCLES_SRC` (it read 0): the 2D engine waiting for its source.
    - CCU `STALL_CYCLES_RB_COLOR_RETURN`, `PARTIAL_BLOCK_READ` → `2D_RD_REQ`, `2D_WR_REQ` (1 % and 0.3 % of their block counts).
    - The same 69 select registers, written the same way, in the same command buffer; only the values and the lines' keys change. No new kind of register write.
  - **Host test** (`tools/host-tests/gpu-perf/`, now with 0095's countables against Mesa's names): passed, the five mutants caught, the longest line 214 bytes.
  - **Build:** kernel 127 (`rebuild.sh 127`; `ATH11K_SYMBOLS=805`, prelink and storage checks passed): `kernel.macho` `eb241520…`, prelink `aa51930d…`, unmuted `c3de3394…`. No warning from the header. The tree's header is byte for byte the host-tested one (`0d9fc11c…`).
  - `out/kebab-p127g8l6.img` (`c9714620…`, 74,199,040 B): run 147's image with kernel 127 (`build-records/payload-p127g8l6.json`; only the kernel and payload hashes differ from 126's).
  - **Run 148, to be asked:** boot it, arm at the lock screen, the owner uses the phone as in run 144, then `GPUPERF` and `ACCEL?`. Copies' share of the 2D pixels = TP's 2D output pixels / RB's 2D pixels; the rest are clears (or fills). `2D_RD_REQ` against `2D_WR_REQ` gives the same from the colour cache's side.
- **Research, source only: GMEM on our stack** (owner: "Yes, both"; a helper read Turnip, houji, our tree and Linux 7.3's and 5.10's msm on this PC; the UCHE, autotune and policy claims checked by hand). Nothing built or run.
  - **The kernel needs nothing new.** Linux writes `UCHE_GMEM_RANGE_MIN/MAX` only outside the A650 family (`a6xx_gpu.c:1279-1290`, `adreno_is_a650_family` = 6xx gen 3 and 4) and reports `MSM_PARAM_GMEM_BASE` 0 from gen 3 on (`adreno_gpu.c:384-389`). Our DeviceInfo sends base 0 and 0x120000; Turnip uses the base only in descriptors that read GMEM and never writes `0xe0b`–`0xe0e`. Our UCHE writes (`0xe05`–`0xe0a`) match Linux's, and none of the registers GMEM rendering adds falls in our `CP_PROTECT` ranges (ours equal Linux's `a650_protect_regs`).
  - **The colour cache:** in GMEM mode a 48 KiB colour cache at 0x114000, the tiles below it (`tu_cmd_buffer.cc:622-688`, `fd6_gmem_cache.h`).
  - **How the plug-in picks:** `NativeTurnipPolicy.h` sets `TU_DEBUG=sysmem,nocb`, or `nocb` when built with `--turnip-render-mode autotune`. `nocb` does nothing on the A650 (A7xx only). With autotune, every pass whose pipeline flushes per overlap goes to GMEM (`tu_autotune.cc:1769`): all metal2vulkan colour passes with a draw. Passes that sample their own attachment (feedback loops) stay sysmem. Forcing `gmem` would also send clear-only passes to GMEM, which load and store the whole area: worse.
  - **GMEM still flushes per overlap,** but on-chip.
  - **houji's BGRA8 note:** only a pointer to UniXNU's web guide (not on disk, not fetched). houji's GPU is an A750, with other CCU and GMEM paths; their autotune run reported no change. BGRA8 in GMEM on an A650 is Linux's ordinary case. Unknown; to be checked by eye.
  - **Risks, highest first:**
    1. Hardware binning, a GPU path new to us: a full-screen BGRA8 pass is 10–12 tiles, so binning turns on. A visibility-stream overflow is caught and the buffer grown on the next command buffer (most likely a wrong frame, not a hang). `TU_DEBUG=nobin` avoids it.
    2. The BGRA8 question.
    3. Clears outside render passes stay 2D blits; how many of the clear pixels are in-pass is not known.
    4. metal2vulkan's "dont-care" degrade: its Load answer, and the pass after a reach clear, would read the whole area into GMEM, which sysmem never did.
    5. Each switch between GMEM and sysmem cache layouts costs a flush and a wait for idle.
  - **The smallest experiment:** a plug-in build with `--turnip-render-mode autotune` and `NativeTurnipPolicy.h`'s flags `nocb,nobin`; no kernel change. Compare with runs 147 and 148: GPU busy and span per command buffer, RB 2D pixels and alive cycles, TP's 2D pixels (copies should stay), colour reads and writes, UCHE, faults; colours and black areas on screen. Then without `nobin`.
- **Run 148: 0095's split of the 2D engine's pixels** (owner: "Yes, run 148"; `out/kebab-p127g8l6.img`, kernel 127, `logs/p148.log`). Generation 8 mounted, the coherency probe and the GPU boot chain passed. No fault, recovery, panic or process exit; all 22,092 submissions retired. Normal lock screen.
  - **Arming** at the lock screen: `sel_ok=69/69` with the six new countables, no fault.
  - **In use** (owner: "Done, go on"; 158 s, 1,826 command buffers, against a 68 s idle reading): GPU busy 25.6 ms a command buffer (the plug-in's span 25.1), commit to complete 40.2 ms; 7.7 passes (2.3 full-screen), 72 draws. The 2D engine alive 80 % of GPU busy (20.6 ms), 18.4 M pixels a command buffer at 1.5 a cycle.
  - **Copies: 11.4 M of the 18.4 M pixels (62 %)** fetched a source through TP, all point-sampled (bilinear 1.8 k): 1:1 copies, 4.2 screens a command buffer.
    - The runtime's shadow copies in are 5.2 M of them (`TC`; 1.1 M over host pages); copies back 0.1 M.
    - **6.1 M copied pixels a command buffer are not accounted for yet.** Candidates: Core Animation's blit encoders (0.65 a command buffer), Turnip's own copies, the runtime's other copies (first moves, the render-pass split degrade).
  - **Clears (no source): 7.0 M pixels a command buffer (2.5 screens).**
  - **Time, split by pixels** (a copy reads and writes, a clear only writes, so copies likely cost more than this): copies about 12.7 ms, clears about 7.8 ms of the 20.6.
  - **CCU's `2D_RD_REQ` and `2D_WR_REQ` move together** (4,905,232,050 against 4,905,206,472): they don't separate copies from clears here. RB's `2D_STARVE_CYCLES_SRC` read 0, as its `STARVE_CYCLES_SP` did in run 147: RB's starve counters stay 0 on this GPU.
  - The rest as in run 147: IPC 0.79, the ALU working 10 % of SP busy, SP stalled on UCHE 40 %; memory interfaces 93 % busy; colour reads 6 % of writes.
  - **What it means:**
    - GMEM can remove at most the in-pass clears, under 7.8 ms of a command buffer's 25.6 (and fewer, for clears outside passes); it would add loads where passes load.
    - The copies are the larger part: the shadow copies (about 5.8 ms at this rate, the seed-gated copy's target) and the 6.1 M not yet accounted for.
    - So the next step is counting, not changing: which copies and clears these are.
- **hj-0010 built: counts of the 2D engine's work, by the code that records it** (owner: "Yes, counting build"; `local-changes/hj-0010-runtime-2d-counts.patch`, 757 lines, and `local-changes/hj-0010-plugin-2d-counts.patch`, 144 lines; written by a helper to my spec, then reviewed). Counts only: no Vulkan command, argument or order changes. Nothing on the phone yet.
  - **Base:** hj-0007's plug-in (generation 8's, the one in use) and hj-0005's runtime. hj-0009 was taken out of houji's worktree (`patch -R`, clean), since its answers brought the endless home bar and the black App Library.
  - **The runtime** (`~/kebab/work/build/m2v-hj0010`, a copy of `m2v-hj0005`):
    - Its copy sites (each place in the runtime that records a copy through the device's functions, by source line; already kept, never printed) now also sum the **2D engine's units, as Turnip records each command**: a buffer copy's blocks of one size for the whole call (16, 4 or 1 bytes, `tu_CmdCopyBuffer2`), a copy's texels, a fill's 4-byte words, a blit's destination texels.
    - Same-signature wrappers count **fills, colour and depth/stencil image clears and blits** in the same sites (an image clear's call gives no extent, so it is counted as calls, no units). 48 sites, from 32; calls past them counted as dropped.
    - **Render-pass clears:** the attachments a pass clears as its first instance begins (a colour loaded `Clear`, the depth/stencil attachment where either aspect is), with the render area's pixels. Only the first instance clears (`load_at`); in an execution run as several, its first run alone.
    - Not counted: calls on a bare `ash::Device` (the five clears in `texture/first_move.rs`, the mipmap blit in `mipmap.rs`); layers and multiview in the pass clears.
  - **The plug-in** prints three rows in place of three of the five warning-kind rows (the kernel keeps 48):
    - `CT u…k d… n… pc… pp…k ls…k se…k un…k`: all sites' units, dropped calls, sites used; pass clears and their pixels; texels first copied into large surfaces' shadows, of surfaces that stood earlier and never stood (lever 1 above).
    - `CS` and `CS2`: the sites, most units first, as `file:line` + the command's letter (B copy buffer, I buffer to image, O image to buffer, C copy image, F fill, K colour clear, D depth/stencil clear, L blit) + `:units k/calls`.
  - **Host test** (`tools/host-tests/hj-0010-units/`): the unit functions lifted from the patched `device/functions.rs` with the patch's 6 tests and 6 of the test's own (Turnip's block at its edges, a flipped blit, `REMAINING_ARRAY_LAYERS`): 12 passed; four mutants caught. The first run let an 8-byte-block mutant through, which the added cases now catch. The runtime and the bridge also passed `cargo check` (host target) in scratch crates; the frontend `clang++ -fsyntax-only` with the iOS SDK.
  - **The plug-in:** `metal-kebab9`, offline, Rust 1.98.0 only. Against build 7 only the plug-in's and the runtime archive's hashes differ; the same 3 warnings, the same 444 imports, 7,242 exports (the two new functions). Info.plist, Turnip, CodeResources and the clients file unchanged. 24,994,080 B, cdhash `2e993b37…`, SHA-256 `d612e4d0…`. Record `build-records/metal-build-9.json`.
  - **Owner module generation 9:** generation 8 rebuilt byte for byte first. `work/payload/kernel.macho-app-owner9.trustcache`: 68,588 B, `384d8518…`, ValidTrustCaches port passed, 36 bytes from generation 8, all in the owner module; Apple's three modules unchanged. Record `build-records/trust-bundle-owner9.json`.
  - **Overlay generation 10:** generation 8's 8 entries with only the plug-in changed. Files 42,272,739 B; manifest `1afc5dd1…`, stage record `e86b8058…`, blob 13,321,209 B (`528f8a31…`). On the phone `/private/preboot/.hios-gpu-10`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-10.json`.
  - **ADTs** (`build-records/adt-gpu-overlay10.json`), from generation 9's inputs: staging `3fc8edeb…`, normal (switch 2) `ceac2d6a…`, with `hios-gpu-level` = 6 `10283289…`.
  - **Images** (kernel 127, owner module 9):
    - **149a, staging:** `out/kebab-p127g10stage.img` (`b0cfae48…`, 88,821,760 B): run 145a's arguments with a fresh clock. Records `payload-p127g10stage.json`, `boot-tail-p127g10stage.json`.
    - **149b, normal:** `out/kebab-p127g10l6.img` (`e3ca7640…`, 74,199,040 B): run 148's image with the generation-10 ADT and owner module 9; the same kernel and arguments. Record `payload-p127g10l6.json`.
    - The kill switch: run 148's image `out/kebab-p127g8l6.img` (generation 8 stays on Preboot).
  - **Run 149, to be asked:** 149a stages generation 10 (then the deliberate panic); 149b boots it, arms `GPUPERF` at the lock screen, the owner uses the phone as in run 144, then `GPUPERF` and `ACCEL?`. Checks: `CT`'s units against TP's 2D pixels (the copies) plus the fills; the pass clears' pixels against RB's 2D pixels less TP's (the clears); `CS` names the copies.
- **Run 149a** (owner: "Yes, run 149"; `out/kebab-p127g10stage.img`, `logs/p149a.log`): generation 10 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-10` (6 files, 42,272,739 bytes), `PASS (8 names listed)`, then the deliberate panic; back to fastboot by the console.
- **Run 149b: where every 2D pixel comes from** (`out/kebab-p127g10l6.img`, kernel 127, generation 10, `logs/p149b.log`). Generation 10 mounted, the coherency probe and the GPU boot chain passed; no fault, recovery or panic; all 22,933 submissions retired; mediaserverd aborted once (as in runs 142–147). Normal lock screen. `GPUPERF` armed 69/69.
  - **The new rows read back:** `CT`, `CS` and `CS2` print; 8 sites, no dropped calls. Three of the five warning rows gave way (two warning kinds are shown).
  - **The counts agree with the GPU.** Over the owner's use (309 s, 2,776 command buffers, against a 77 s idle reading):
    - The runtime's copy units: 9.22 M a command buffer, against TP's 2D source pixels 9.13 M (101 %).
    - Copies plus the render-pass clears: 14.49 M, against the RB's 2D pixels 14.43 M (100.4 %). Nothing else is left: image clears outside passes are too few to see.
    - In the idle minute: 16.92 M units against 16.92 M source pixels.
  - **Where the 2D engine's pixels come from** (per command buffer, in use; GPU busy 17.6 ms, the 2D engine alive 15.8 ms of it, 90 %):

    | Source | Pixels | Share | Time, by pixels |
    |---|---|---|---|
    | Render-pass clears at a pass's first instance (7.8 attachments, 0.67 M each) | 5.28 M | 37 % | 5.8 ms |
    | Shadow copies in, `shadow.rs:1907` (14.6 calls, 317 k each) | 4.62 M | 32 % | 5.1 ms |
    | Shadow merge copies out, `shadow_merge.rs:839` (1.8 calls, 2.5 M each: about a screen) | 4.52 M | 31 % | 5.0 ms |
    | Copies back, `shadow.rs:1915` | 0.07 M | 0.5 % | 0.1 ms |

  - **The unexplained copies of run 148 are the shadow merges.** `shadow_merge.rs:839` copies a shadowed texture's texels into a scratch buffer, the *kept* part before the commands and the *changed* part after them. A compute kernel then writes into the buffer only the words the commands changed, so another writer's bytes survive. A plain copy back would be one copy, and the module's *fetched* variant has no *changed* copy at all. These are about one screen each, most likely Core Animation's render targets over IOSurfaces. Why they merge rather than copy back is not yet read.
  - **The shadow copies in:** 2.80 M a command buffer are first copies into large surfaces' shadows, and 2.75 M of those (98 %) are of surfaces that stood earlier. If their bytes did not change since, the seed-gated copy would skip them; the count doesn't say whether they changed.
  - **The clears:** 7.8 attachments a command buffer, of 0.67 M pixels each on average (not full-screen). In GMEM they would stay on chip.
  - GPU busy per command buffer varies with the use: 21.7 ms (147), 25.6 (148), 17.6 (149); the shares are what compare.
- **What it means for 120 Hz:** three levers of about a third each, all in the runtime or Turnip, none in the shaders:
  1. GMEM for the clears (a plug-in policy build, researched above).
  2. The merges: why a merge and not a copy back or the fetched merge (research, source only).
  3. The shadow copies in: whether the surfaces changed (the seed-gated copy).
- **hj-0011 built: the GMEM experiment** (owner: "Yes, both", to this and the research on the merges; `local-changes/hj-0011-plugin-gmem-nobin.patch`, 38 lines, on hj-0010's houji). Changes what the GPU runs; nothing on the phone yet.
  - **The change:** houji's comparison build, `build-metal.py --turnip-render-mode autotune`, with `NativeTurnipPolicy.h`'s flags for it `nocb,nobin` (houji's: `nocb`). So `TU_DEBUG=nocb,nobin`: no `sysmem`, so Turnip picks per pass (`use_sysmem_rendering`, `tu_cmd_buffer.cc:1384`).
    - A pass whose pipelines flush per overlap goes to GMEM (`tu_autotune.cc:1769`, `rp.sysmem_single_prim_mode`): our colour passes with a draw, as researched above.
    - `nobin` makes `binning_useful` false (`tu_util.cc:513`), so no visibility stream: each tile replays the pass's draws. It also keeps the "too many tiles, no binning" rule from sending passes back to sysmem.
    - Unchanged: passes that sample their own attachment (feedback loops) stay sysmem; clears outside passes and every copy stay 2D blits; hj-0010's counts and rows stay.
    - houji's build record and its policy check (`checks/build-inputs.py`) say `nocb,nobin`. The policy check compiled and run by hand for both modes on the Mac: passes; with the old flags it fails, as wanted.
  - **The plug-in:** `metal-kebab10`, offline, Rust 1.98.0 only. Against build 9 only the plug-in's hash and the policy record differ (the runtime archive is the same); the same 3 warnings, 444 imports, 7,242 exports; the plug-in holds `nocb,nobin` and `autotune` and no longer `sysmem,nocb`. Info.plist, Turnip, CodeResources and the clients file unchanged. 24,994,080 B, cdhash `e4404d49…`, SHA-256 `59ebfd64…`. Record `build-records/metal-build-10.json`.
  - **Owner module generation 10:** generation 9 rebuilt byte for byte first. `work/payload/kernel.macho-app-owner10.trustcache`: 68,588 B, `0df5546c…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner10.json`.
  - **Overlay generation 11:** generation 10's 8 entries with only the plug-in changed. Files 42,272,739 B; manifest `7eb7b3d4…`, stage record `6f1d88db…`, blob 13,321,188 B (`329e77d6…`). On the phone `/private/preboot/.hios-gpu-11`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-11.json`.
  - **ADTs** (`build-records/adt-gpu-overlay11.json`): staging `925a8478…`, normal (switch 2) `7e4fdc43…`, with `hios-gpu-level` = 6 `675dc590…`.
  - **Images** (kernel 127, owner module 10):
    - **150a, staging:** `out/kebab-p127g11stage.img` (`13ae25dc…`, 88,821,760 B): run 149a's arguments with a fresh clock. Records `payload-p127g11stage.json`, `boot-tail-p127g11stage.json`.
    - **150b, normal:** `out/kebab-p127g11l6.img` (`583f7992…`, 74,199,040 B): run 149b's image with the generation-11 ADT and owner module 10; the same kernel and arguments. Record `payload-p127g11l6.json`.
    - The kill switch: run 149's image `out/kebab-p127g10l6.img` (generation 10 stays on Preboot).
  - **Run 150, to be asked:** 150a stages generation 11 (then the deliberate panic); 150b boots it. `ACCEL?` row 9 should read `TU mode=autotune flags=nocb,nobin`. A photo at the lock screen, `GPUPERF` armed there; the owner uses the phone as in run 149, then `GPUPERF` and `ACCEL?`.
    - **Compare with run 149:** GPU busy and the 2D engine's alive cycles per command buffer; the RB's 2D pixels against `CT`'s copy units plus `pp` (the clears that left the 2D engine); the colour cache's reads and writes; RAM traffic; recoveries and faults.
    - **On screen:** colours, black areas or wrong frames, which GMEM's loads and stores could bring (BGRA8, the dont-care degrade).
    - Then, if it is faster and right, the same without `nobin`.
- **Research, source only: the shadow merges and copies in** (owner: "Yes, both"; a helper read the runtime and the plug-in on the Mac. Checked by hand: `Backing::of`, `merges_back`, the two calls of `record_out`, `unorm_read`, the dispatch facts' table, the plug-in's `HostMemory::new`). Nothing built or run.
  - **Every IOSurface texture's shadow merges back.** `Backing::of` (`shadow.rs:288-299`) answers `Surface` for any texture over an IOSurface plane, before its storage mode. `merges_back` (`shadow.rs:834-838`) merges every backing but a tracked private buffer's, because another writer (the CPU through `IOSurfaceLock`, another process or queue) may write the bytes while the command buffer runs, and Metal keeps those writes. No policy or driver fact changes this. The exception: a command that replaces every texel takes a plain copy back.
  - **The copies at `shadow_merge.rs:839` are most likely the keeps alone.** `record_out` copies a shadow's texels out for the *kept* part (`record_keep`, line 947) and for the *changed* part only when the merge does not fetch (line 1001). A cut merge over `BGRA8Unorm` or `RGBA8Unorm` of one level and slice fetches the changed texels through a unorm view (`unorm_read`, line 1099; `with_unorm_view`). So for Core Animation's BGRA8 targets line 839 is one copy of the area per merge, before the encoder's first write: 1.8 a command buffer, each about a screen (the passes' areas are not bounded by scissors). The format is from run 118's notes, not re-checked; the runtime's own counters (`shadow_texels_kept`, `shadow_merges_fetched`, the keeps by kind) would settle it but the plug-in prints none of them.
  - **A plain copy back would move the same pixels** on the 2D engine as a fetched keep, would only drop the merge kernel, and would lose another writer's bytes. Not worth it.
  - **The shadow copies in** (`shadow.rs:1907`): the ungated copy at an encoder's first use of a texture, unless an earlier encoder of the same command buffer carried the image; about once per texture per command buffer. *Stood earlier* (`shadow.rs:3013`) means the same texture object's shadow held the truth at the end of an earlier command buffer: the objects persist across frames, so caching textures in the plug-in would not help. Metal needs the copy, because the CPU may have written the surface since.
  - **Nothing tells the runtime the bytes are unchanged.** Nothing reads the IOSurface seed. The runtime's gate is the dirty-page log (`HostMemory::with_dirty_pages`, `host_memory.rs:341-390`), which turns on only when the consumer passes a `DirtyPages` source; the plug-in's no-copy import calls `HostMemory::new(base)` (`NativeMetalObjects.rs:1071`) without one. So the `DC dg dw dsk` rows read 0 by design.
  - **Turnip has no row for the dispatch facts.** `ShadowCopyBackDispatchFaster` and `ShadowCopyInDispatchFaster` hold only on Intel's Mesa driver (`driver_facts.rs:2137-2148`); with them, the copy in and the keep of a merged target become one compute dispatch and the merge fetches through a word view: off the 2D engine, onto the shaders (idle today), same bytes.
  - **Options, ranked:**
    - Merges (4.5 M): (1) print the runtime's merge counters (counting only) to confirm keeps-only and fetched; (2) Turnip rows for the two dispatch facts (a two-row runtime table change), as an A/B: the cost moves to the shaders, which measured no gain on AMD; (3) render targets in place: removes all of it but carries hj-0009's black-screen risk.
    - Copies in (4.6 M): (1) a `DirtyPages` source on surface imports, driven by the IOSurface seed and the runtime's own writes (plug-in only; the runtime's hook exists), up to the 2.75 M stood-earlier texels. Risk: a writer that does not bump the seed leaves a stale image (old or black frames), including GPU writes from other processes through our plug-in unless it locks and unlocks the surface after them. (2) The dispatch facts above also take the merged targets' copies in off the 2D engine.
- **Run 150a** (owner: "Yes, run 150"; `out/kebab-p127g11stage.img`, `logs/p150a.log`): generation 11 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-11` (6 files, 42,272,739 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 150b: GMEM takes the clears off the 2D engine, but the GPU is no faster** (`out/kebab-p127g11l6.img`, kernel 127, generation 11, `logs/p150b.log`). Generation 11 mounted, `TU mode=autotune flags=nocb,nobin`. No fault, recovery or panic; all 23,287 submissions retired; mediaserverd aborted once, as before. The lock screen looked as in run 149 (`captures/p150/lock.jpg`); the owner reported nothing wrong on screen.
  - **In use** (owner: "Done."; 253 s, 3,114 command buffers, against a 61 s idle reading; per command buffer, run 149 for comparison):

    | | Run 149 (sysmem) | Run 150 (GMEM) |
    |---|---|---|
    | Passes, full-screen, draws | 5.4, 1.8, 47 | 7.1, 2.1, 57 |
    | GPU busy (plug-in's span) | 17.6 ms (17.6) | 21.1 ms (21.1) |
    | 2D engine alive | 15.8 ms | 15.7 ms |
    | 2D copies (TP) | 9.13 M px | 10.48 M px |
    | 2D clears (RB less TP) | 5.30 M px | 0.05 M px |
    | Pass clears counted by the runtime | 5.28 M px | 6.20 M px |
    | GPU busy outside the 2D engine | 1.8 ms | 5.4 ms |
    | Outside the 2D engine, per 3D pixel | 0.15 cycles | 0.32 cycles |

  - **Every render-pass clear left the 2D engine** (0.05 M left of the 6.2 M the runtime counted); the idle minute shows the same (12.0 M to 1.1 M, the rest clears outside passes).
  - **But clears were cheap pixels.** Fitted over the two runs' use, the 2D engine spends 0.88 cycles a copied pixel and 0.24 a cleared one (the idle minutes: 0.77 and 0.13). So in run 149 the clears were about 2.2 ms of the 2D engine's 15.8 ms, and **the copies 13.7 ms: 78 % of GPU busy**. Run 149's "a third each, by pixels" overstated the clears.
  - **GMEM's own cost ate the gain:** the work outside the 2D engine doubled per 3D pixel (tile loads and stores, each tile replaying its draws without binning). Run 150's use was heavier (more passes, draws and copies); at run 149's per-pixel costs it would have taken about 20.7 ms in sysmem against 21.1 ms measured: no gain, within the fit's error. Binning (dropping `nobin`) could cut the replay but not the loads and stores, and the clears it can save are worth about 2 ms at most. **GMEM is parked;** the next builds go back to sysmem.
  - **The lever is the copies:** the shadow copies in (`shadow.rs:1907`) and the merges' keeps (`shadow_merge.rs:839`), at about 1.1 pixels a cycle, 4–7 times a clear's cost.
- **Found in passing: the first touch after every boot is lifted at once** (owner: "my first swipe on the lockscreen in a fresh boot has never worked").
  - In runs 147–150 alike, the HID event of the first touch after boot carries two children with contact ID 0: the finger (`touch=1 range=1`) and a second one with `touch=0 range=0` at (0,0): a lift in the same event (`KEBAB HID EDGE: event=1`, logged by `KebabHIDInput.cpp`). The next event, 7 ms later, starts the finger again. No later event has it.
  - **The likely cause:** our touch report (`bsd/dev/kebab_hid_reports.h`) describes 10 finger collections and sends unused ones as zeros, so their contact ID is 0 too; only the contact-count field says one is used. On the first report, iOS's HID parser makes a child of one empty slot as well. Not yet checked against IOHIDFamily's source.
  - **Fix candidates (a kernel change):** give unused slots an ID no finger uses, or send their in-range/tip values so the parser drops them; to be chosen after reading how IOHIDFamily picks the transducers of a report.
- **hj-0012 built: the copy dispatch A/B** (owner: "Copy dispatch A/B"; `local-changes/hj-0012-runtime-turnip-dispatch-facts.patch`, 36 lines, and `local-changes/hj-0012-plugin-dispatch-row.patch`, 56 lines; on hj-0010, in sysmem). Changes what the GPU runs; nothing on the phone yet.
  - **The runtime** (`~/kebab/work/build/m2v-hj0012`, a copy of `m2v-hj0010`): the measured-facts table (`driver_facts.rs`, `MEASURED`) gets two rows for Turnip (`MESA_TURNIP`, vendor 0x5143, any GPU), marked as an A/B, not a measurement:
    - `ShadowCopyBackDispatchFaster`: a shadow's copy back is a compute dispatch, and so is a merge's keep into its scratch; the merge fetches the changed texels through the shadow's integer view (`shadow_copy_back.rs`).
    - `ShadowCopyInDispatchFaster`: a merged texture's copy in and its keep are one dispatch that reads the buffer once and stores both (`shadow_copy_in.rs`). Other copies in (textures only read) stay 2D copies.
    - Both read the same bytes and write the same bytes as the copies (the runtime's docs). Intel's driver had both; AMD's measured no gain.
    - **On the A650 the shadows also change form:** Turnip makes an image with storage usage without UBWC before A7xx (`tu_image.cc:377`, `supports_uav_ubwc`), and a BGRA8 image whose listed views include `R8G8B8A8_UINT` (no swap) linear (`format_list_has_swaps`). So the A/B measures the dispatches together with linear, uncompressed shadows.
  - **The plug-in:** the `DC` row (dirty-page and copied-host-buffer counts, 0 by design) becomes `DX cb ci kd mf mp kt ki`: copies back, copies in with keeps, and keeps recorded as dispatches; merges fetched; merge dispatches planned; texels kept (thousands); merges kept in images. `mf` and `kt` also settle the research's open point (keeps alone or two copies per merge).
  - **Plug-in 11:** `metal-kebab11`, sysmem (`sysmem,nocb`), offline, Rust 1.98.0 only. Against build 9 only the plug-in's and the runtime archive's hashes differ; the same 3 warnings, 444 imports, 7,242 exports. Info.plist, Turnip, CodeResources and the clients file unchanged. 24,994,112 B, cdhash `5a40a3bb…`, SHA-256 `43e33484…`. Record `build-records/metal-build-11.json`. No host test: the change is two table rows and seven counter words; the `DX` row shows on the phone whether the rows took.
  - **Owner module generation 11:** generation 10 rebuilt byte for byte first. 68,588 B, `f0d2eaa3…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner11.json`.
  - **Overlay generation 12:** only the plug-in changed. Files 42,272,771 B; manifest `c94ff796…`, stage record `a3fbddc9…`, blob 13,320,788 B (`ef1f5cfa…`). On the phone `/private/preboot/.hios-gpu-12`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-12.json`.
  - **ADTs** (`build-records/adt-gpu-overlay12.json`): staging `2ed7f39f…`, normal (switch 2) `d68c3422…`, with `hios-gpu-level` = 6 `b08b9114…`.
  - **Images** (kernel 127, owner module 11):
    - **151a, staging:** `out/kebab-p127g12stage.img` (`d7bf1201…`, 88,821,760 B). Records `payload-p127g12stage.json`, `boot-tail-p127g12stage.json`.
    - **151b, normal:** `out/kebab-p127g12l6.img` (`e092492c…`, 74,199,040 B): run 149b's image with the generation-12 ADT and owner module 11. Record `payload-p127g12l6.json`.
    - The kill switch: run 149's image `out/kebab-p127g10l6.img` (generation 10 stays on Preboot).
  - **Run 151, to be asked:** as run 150: stage, boot, a photo and `ACCEL?` at the lock screen (`DX` above 0 shows the rows took), `GPUPERF` armed there, the owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **Compare with run 149** (sysmem, the same counting): TP's 2D pixels and the 2D engine's alive cycles (should fall by the keeps and the merged copies in); SP and TP busy (the dispatches); GPU busy and span per command buffer; RAM traffic (linear shadows); the copy sites' units against the dispatched counts.
    - **On screen:** colours, black areas or stale frames, since the shadows change form.
- **Run 151a** (owner: "Yes, run 151"; `out/kebab-p127g12stage.img`, `logs/p151a.log`): generation 12 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-12` (6 files, 42,272,771 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 151b: the copy dispatches are much slower than the 2D engine** (`out/kebab-p127g12l6.img`, kernel 127, generation 12, `logs/p151b.log`). Generation 12 mounted, sysmem. No fault, recovery or panic; all 22,525 submissions retired; mediaserverd aborted once, as before. The lock screen looked right (`captures/p151/lock.jpg`); the owner reported nothing wrong on screen.
  - **The rows took:** `DX cb ci kd` above 0 at the lock screen; the merges' copies (`shadow_merge.rs:839`) and the copies back (`shadow.rs:1915`) left the copy sites.
  - **Settled:** every merge was already fetched (`mf` = `mp` = `kd`, `ki` 0), so the copies at `shadow_merge.rs:839` in runs 149–150 were the keeps alone, one copy per merge.
  - **In use** (owner: "Done, go on"; 714 s, 2,410 command buffers; per command buffer, run 149 for comparison):

    | | Run 149 (2D copies) | Run 151 (dispatches) |
    |---|---|---|
    | Passes, full-screen, draws | 5.4, 1.8, 47 | 9.6, 2.6, 63 |
    | GPU busy (plug-in's span) | 17.6 ms (17.6) | 30.5 ms (30.5) |
    | Commit to complete | 31.7 ms | 51.3 ms |
    | 2D engine alive | 15.8 ms | 8.9 ms |
    | GPU busy outside the 2D engine | 1.8 ms | 21.6 ms |
    | 2D copies (TP) | 9.1 M px | 2.6 M px |
    | Shader busy (per unit) / stalled on UCHE | 17.7 / 7.1 ms | 39.6 / 15.4 ms |
    | CP waiting for idle | 0.7 ms | 5.5 ms |
    | RAM reads / writes (requests) | 13.0 M / 7.0 M | 19.4 M / 16.4 M |

  - Run 151's use was heavier (more passes and draws; 6.3 M texels kept and about 0.9 merged copies in a command buffer). At run 149's and 150's per-pixel costs, the same work with 2D copies would take about 22.5 ms; it took 30.5 ms. **The dispatches cost about 8 ms more a command buffer**, beyond moving the copies: the shaders wait on memory (UCHE stalls doubled), RAM writes more than doubled (linear, uncompressed shadows, the scratch written by the dispatch), and the CP waits for idle around the dispatches eight times as long.
  - **Verdict: the two facts stay off Turnip,** as on AMD. The next builds go back to hj-0010's runtime. The `DX` row stays useful with it (`mf`, `mp`, `kt`).
  - **What it says about the 2D engine:** it copies at about 1.1 pixels (4.5 bytes) a cycle, 2.6 GB/s at 587 MHz, far below the memory's bandwidth, and its TP waits on UCHE most of the time. Why a copy runs that slowly is the open question: the copies' memory (host pages and IOSurfaces, their GPU mapping attributes and caching), UBWC on the shadows, or Turnip's 2D path for these copies.
- **Looked at, read only: `alpersamur3/asoft-hosted`** (owner's pointer, 2026-12-13; read through `gh api`, nothing downloaded or built). iOS 27 hosted as a program on Android's Linux kernel (OneiOS's engine, a different design from ours), with OneiOS's 13 Turnip patches for houji-style Darwin backends (`metal/turnip-series`). None touches the 2D engine's copies; for the A650 nothing applies now:
  - The sysmem primitive-mode and sysmem clear-coherency patches are for the A750 (`has_coherent_ubwc_flag_caches`, `has_generic_clear`, A7xx). A data point from them: on the A750, `FLUSH_PER_OVERLAP_AND_OVERWRITE` made backboardd's GPU time 3.5 times longer. On the A650 Turnip needs it in sysmem for UBWC (`tu_pipeline.cc:3786`), and our 3D work is 1.8 ms a command buffer, so not our limit now.
  - The submission split guards against A7xx concurrent binning (a BV thread); the A650 has none, and we run `nocb`.
  - Two GMEM patches (mutable-format swap, dynamic feedback loops in GMEM): GMEM is parked here (run 150).
- **Research, source and counters only: why the copies are slow** (owner: "Research copy speed"; Turnip, the runtime, the plug-in, our kernel and Linux 7.3's msm on this PC read as data; runs 149–151's readings fitted again). Nothing built or run.
  - **The copies in are the costly pixels.** Fitted exactly over the three uses (the 2D engine's cycles against each kind's pixels): a copy from host memory into an image costs 1.26 cycles a pixel, an image-to-image keep 0.46, a clear 0.26. So in run 149's use the copies in took about 9.9 ms of the 17.6 ms, the keeps 3.5 ms and the clears 2.3 ms.
    - A fit over all six readings with four kinds is less sure, since the readings move together. It puts the IOSurface copies at 1.7 cycles a pixel and the copies over host pages at 1.0.
  - **Turnip's row-by-row path is not the main cost.**
    - On A6xx Turnip copies a buffer into an image one row per blit when the source's address or pitch is not a multiple of 64 bytes (`tu_clear_blit.cc:2843`).
    - That path certainly runs for the pitch-refused textures over host pages: 0.78 M pixels a command buffer in run 149's use, 17 % of the copies in.
    - The full-screen surfaces' flushed size, 11,239,424 bytes (343 × 32 KiB), fits a 4,608-byte row, which is a multiple of 64. It does not fit 4,500 or 4,544. The fit also makes the surface copies the dearer ones.
  - **What sets a copy in apart from a keep** (each a candidate; the counters can't separate them):
    - The source is linear and uncompressed. A keep reads a UBWC image.
    - The source is the surface's own pages, mapped coherent (snooped) since 0092. This is the weakest candidate: 0092 left the boot command buffers' GPU span unchanged (13.2 ms against 12.9–13.4), though each of them copies a full screen in.
    - The GPU uses 4 KiB pages with non-cacheable table walks: bank 1's TCR is 0x00802020 (IRGN0 and ORGN0 0). A full-screen source spans 2,744 pages. Linux walks this SMMU coherently (`dma-coherent`).
    - **The GPU has no system cache.** Linux 7.3 activates the GPU's two LLCC slices on the A650 (`a6xx_llc_activate`, `a6xx_gpu.c:1969`: `LLCC_GPU` and `LLCC_GPUHTW`). It also writes the GPU's slice ID into `GBIF_SCACHE_CNTL1` (0x3c02); with an MMU-500, the XBL programs the walker's. Our kernel never activates a slice and never writes 0x3c01 or 0x3c02.
    - UCHE's mean read latency is 182–225 cycles (310–380 ns). It is highest in the readings with the most copies in.
  - **The copies in are mostly re-copies.**
    - 98 % of the texels first copied into large surfaces' shadows are for shadows that stood earlier (`CT` `se` 2.75 M of `ls` 2.80 M a command buffer in run 149's use).
    - The runtime copies a standing shadow in again at each command buffer's first encoder, to catch the CPU's writes since (`shadow.rs:10-23`).
    - Its `DirtyPages` hook (`dirty_pages.rs`) lets a source name the pages changed since a stamp. It already reports the runtime's own merges by writer, so a shadow is not copied again for its own writes.
    - The plug-in gives no source (`HostMemory::new`).
  - **Levers, by size and cost:**
    1. **A seed-driven `DirtyPages` source for IOSurface imports** (plug-in only; no new kind of GPU command):
       - If the seed is unchanged, no page changed except those the runtime reports. If the seed moved, the whole surface changed.
       - The plug-in bumps a surface's seed (lock and unlock) after a command buffer's merges into it complete, so other processes see them. It keeps its own bumps apart.
       - Gain: up to 6–8 ms a command buffer at run 149's use (2.75 M pixels at 1.26–1.7 cycles).
       - Risk: a writer that does not bump the seed gives stale pixels, never a fault.
       - Counters: copies skipped and taken, seeds moved, own bumps.
    2. **The system cache for the GPU** (kernel: activate the two slices through the LLCC controller and write `GBIF_SCACHE_CNTL1`). It helps every GPU memory access, not only the copies. These are new kinds of hardware writes (the LLCC controller), so research comes first: what the XBL leaves set, and SM8250's slice table.
    3. **Cacheable table walks** (bank 1's TCR): a new value in a register already written.
    4. **Render IOSurfaces in place** (no copy in, keep or merge): the largest gain, about 13 of the 17.6 ms in run 149. But the runtime shadows render targets by design (`in_place.rs:27-31`), so this is a policy question for the owner.

- **hj-0013 built: the seed-driven `DirtyPages` source** (owner: "Yes, build hj-0013"; `local-changes/hj-0013-plugin-surface-seed.patch`, 506 lines; plug-in only, on hj-0010's runtime `m2v-hj0010`, in sysmem). No new kind of GPU command: the runtime copies fewer bytes with the copies it already makes. Nothing on the phone yet.
  - **The source** (`bridge/NativeSurfaceSeed.rs`, new): one log per surface import, keyed as the frontend keys its imports (IOSurface ID, pointer, length), because the runtime keeps the first log an import came with. The log retains the surface. Pages of 64 KiB.
    - Since a stamp, a page counts as changed if the surface's seed was seen moved, if the runtime reported a write to it, if it is unwatched, or if its watch began after the stamp.
    - The runtime's reports (`wrote`, `wrote_as`: at commit and at completion) stamp the pages and then bump the seed (`IOSurfaceLock` and `IOSurfaceUnlock`, options 0), so other processes see the GPU's writes.
    - A bump that takes the seed from the last value seen to that value plus one is the log's own. Any other move counts as another writer's: the whole surface.
    - `changed_except` leaves out a writer's own writes, unless another writer wrote the page since. So a shadow that merges back skips its next copy in.
    - `wait` answers at once.
  - **Glue** (`bridge/NativeMetalObjects.rs`, `.h`): `nmb_buffer_new_no_copy_surface` (the import with its log; `no_copy` passes the log to `HostMemory::with_dirty_pages`) and `nmb_surface_seed_counts`. The frontend's `surfaceBuffer` imports through it.
  - **Rows:**
    - `DC dg dw dsk bw bc sa wu`: copies in gated, whole, skipped; the MiB they would have moved whole and the MiB they moved; stamps asked; waits unanswered. The copied-host-buffer words (0 by design) give way.
    - `SL n mv own oth fl rf t mx` takes `CS2`'s place: logs made, seeds seen moved, the logs' own bumps, bumps that met another writer's move, bumps that left the seed, bumps refused, time bumping (ms) and the longest (µs).
  - **Host test** (`tools/host-tests/hj-0013-seed/`): the log's own source against `DirtyStamp` and `DirtyPages` lifted from the runtime's `dirty_pages.rs`, with a fake seed. 16 cases passed; 8 mutants, each caught.
  - **Plug-in 12:** `metal-kebab12`, sysmem (`sysmem,nocb`), offline, Rust 1.98.0 only.
    - Against build 9 only the plug-in's hash and the runtime archive's (`libnative_metal_bridge.a`, which holds the bridge's Rust) differ.
    - The same 3 warnings. Imports 445: `IOSurfaceGetSeed` is new (the lock, unlock, retain and release were imported already). Exports 7,244: the two new functions.
    - Info.plist, Turnip, CodeResources and the clients file unchanged. 24,994,320 B, cdhash `537b7a43…`, SHA-256 `aa3b948a…`. Record `build-records/metal-build-12.json`.
  - **Owner module generation 12:** generation 11 rebuilt byte for byte first. 68,588 B, `11a5a2a9…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner12.json`.
  - **Overlay generation 13:** only the plug-in changed. Files 42,272,979 B; manifest `68125acc…`, stage record `147f4154…`, blob 13,321,308 B (`199c32fc…`). On the phone `/private/preboot/.hios-gpu-13`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-13.json`.
  - **ADTs** (`build-records/adt-gpu-overlay13.json`): staging `23ced856…`, normal (switch 2) `0aa4f34b…`, with `hios-gpu-level` = 6 `65b6c47a…`.
  - **Images** (kernel 127, owner module 12):
    - **152a, staging:** `out/kebab-p127g13stage.img` (`f38bff98…`, 88,821,760 B). Records `payload-p127g13stage.json`, `boot-tail-p127g13stage.json`.
    - **152b, normal:** `out/kebab-p127g13l6.img` (`d29472bb…`, 74,199,040 B): run 151b's image with the generation-13 ADT and owner module 12.
    - The kill switch: run 149's image `out/kebab-p127g10l6.img` (generation 10).
  - **Run 152, to be asked:** as run 151: stage, boot, a photo and `ACCEL?` at the lock screen, `GPUPERF` armed there, `GPUPERF` and `ACCEL?` after 60 s idle, the owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **The rows:** `SL n` above 0 shows the logs are made; `dsk` and `bc` against `bw` show what the gate saves; `oth` and `fl` show whether IOSurface's seed moves as assumed; `t` and `mx` time the locks.
    - **Compare with run 149** (sysmem, the same runtime): the 2D engine's alive cycles and TP's 2D pixels, GPU busy and span per command buffer, RAM reads.
    - **Watch for:** stale pixels (a writer that does not move the seed), and command buffers a second at idle (if the bumps make other processes draw again).
- **Run 152a** (owner: "Yes, run 152"; `out/kebab-p127g13stage.img`, `logs/p152a.log`): generation 13 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-13` (6 files, 42,272,979 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 152b: the seed gate works, but the surface copies were cheaper than the research said** (`out/kebab-p127g13l6.img`, kernel 127, generation 13, `logs/p152b.log`). Generation 13 mounted, sysmem. No fault, recovery or panic; all 22,984 submissions retired; mediaserverd aborted once, as before. The lock screen looked right (`captures/p152/lock.jpg`); the owner used the phone and reported nothing wrong on screen.
  - **The gate** (the use window, 2,794 command buffers in 269 s):
    - 3,642 gated copies in: 3,367 skipped (92 %), 275 whole, none in row bands. 2,402 MiB moved of the 34,040 MiB the copies would have moved (7 %).
    - The seed logs (358 made): 2 outside moves seen, 11,416 own bumps, none that met another writer's move, none flat, none refused. The locks took 137 ms in all (0.05 ms a command buffer), 1.27 ms at most. No unanswered waits.
    - Idle once boot settled: 2 command buffers a minute (the clock), as in run 149, and their copies in were all skipped. So the bumps make no echo frames.
  - **Copies back are gone, by design.** 0 for the whole run, where runs 149–151 copied back 126–170 M texels by the lock screen. The runtime's rule for logged pages ("Overwrites over logged pages", `shadow.rs`): a command that replaces every texel takes a gated copy in, a keep and a merge instead of a plain copy back, and the merge stores only the words the command changed.
  - **Per command buffer, against run 149 (sysmem, lighter use) and run 150 (GMEM, use of the same weight):**

    | | Run 149 | Run 150 | Run 152 |
    |---|---|---|---|
    | Passes / draws | 5.39 / 46.9 | 7.13 / 56.6 | 6.45 / 57.1 |
    | 3D pixels | 7.13 M | 9.77 M | 10.00 M |
    | GPU busy (span) | 17.61 ms (17.60) | 21.07 ms (21.06) | 18.44 ms (18.07) |
    | 2D engine alive | 15.83 ms | 15.70 ms | 13.76 ms |
    | Outside the 2D engine | 1.77 ms | 5.37 ms | 4.68 ms |
    | Surface copies in | 3.85 M px | 4.40 M px | 0.23 M px |
    | Host-page copies in | 0.78 M px | 1.00 M px | 1.08 M px |
    | Keeps / clears (2D) | 4.43 / 5.30 M px | 5.01 / 0.05 M px | 4.68 / 6.05 M px |
    | RAM reads / writes | 13.0 / 7.0 M | 14.9 / 8.2 M | 12.5 / 6.3 M |

    - The surface copies in fell by 3.6 M pixels a command buffer, and TP's 2D pixels by 3.15 M (9.13 to 5.98). The 2D engine's time fell by 2.1 ms, though this use cleared more and copied more from host pages. GPU busy: 0.8 ms above run 149's lighter use, 2.6 ms below run 150's use of the same weight. Commit to complete 32.4 ms (run 149: 31.7).
  - **Why the gain is smaller than the research's 6–8 ms:**
    - With the keeps and the clears at the research's costs (0.46 and 0.26 cycles a pixel), runs 149, 150 and 152 fit the surface copies at about 0.7 cycles a pixel and the host-page copies at about 3.9. Residuals are 0.13 M cycles or less, but the keeps' and clears' costs come from a fit that took every copy in as one kind, so this is an estimate.
    - So the surface copies cost about as much as keeps, and the costly copies in are the ones over host pages: the pitch-refused textures that Turnip copies one row per blit (`tu_clear_blit.cc:2843`). In run 152's use that is about 1.1 M pixels and some 7 ms a command buffer, now the 2D engine's largest part.
    - Those are first copies (`hre` 0: no copy again from host pages), so a dirty-page gate cannot skip them.
  - **A new notice, once:** `host-deallocator-delayed` (Precision): a released surface's deallocator ran when the last command buffer reaching its pages let go, later than Metal's would. Not a fault.
- **Research, source and counters only: the host-page copies in** (owner: "Yes, research them"; Turnip, freedreno's layout code, the runtime, the plug-in, and QuartzCore's code from the extracted 20H392 shared cache read as data; run 152's counters). Nothing built or run.
  - **What they are:** textures over host pages that the runtime cannot alias in place, so it makes them shadows. By run 152's end: 1,022 such textures in place (224 of them at an explicit pitch) and 996 made shadows: 781 refused for their pitch (`TS pi`), 215 for their placement (`TS pl`).
    - The 781 match the top warning, Turnip's `tu_image.cc:769` (`VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT`), 781 times.
    - They are standing shadows copied in again at each encoder's first use: 13.6 copies a command buffer in run 152's use, about 80 k pixels each, 1.08 M pixels in all.
  - **Why they are refused:** freedreno's layout (`fd6_layout.c`) gives a linear image a 64-byte pitch alignment for texels of 4 bytes or less (128 for 8, 256 for 16) and a 64-byte base alignment (`base_align`). The runtime, as Metal on Apple GPUs, takes 16 for both (`LINEAR_ALIGNMENT`).
    - The A6xx descriptor's pitch field is in bytes, and its 64-byte minimum is for mip levels (`a6xx_descriptors.xml`, `TEX_CONST_2`); freedreno's comment ties its 64 to GMEM stores. So 64 for a sampled, single-level image may be freedreno's choice rather than the sampler's, but that is unmeasured.
  - **Why their copies are costly:** on A6xx Turnip copies a buffer into an image one row per blit when the source's address or pitch is not a multiple of 64 bytes (`tu_clear_blit.cc:2843`), each row a full 2D blit with its own setup. Every refused texture is such a source. Run 152's fit put them at about 3.9 cycles a pixel, some 7 ms a command buffer.
  - **Where the 16 comes from:** we tell Apple's code 16.
    - The plug-in answers `deviceLinearReadOnlyTextureAlignmentBytes`, `deviceLinearTextureAlignmentBytes`, `linearTextureAlignmentBytes` and the IOSurface ones with the runtime's 16 (`private_properties.rs`), and `minimumLinearTextureAlignmentForPixelFormat:` with 16 for every format (`capabilities.rs`).
    - **QuartzCore uses it** (`CA::OGL::MetalContext::copy_image_to_texture`): it wraps a `CA::Render::Image`'s memory with `newBufferWithBytesNoCopy:` and `newLinearTextureWithDescriptor:offset:bytesPerRow:bytesPerImage:` only when two fields of the image (offsets 0x58 and 0x98, most likely its data address and its row bytes) are multiples of `deviceLinearReadOnlyTextureAlignmentBytes`.
    - Otherwise it returns false, and its caller (`update_image`) makes an ordinary texture (`newTextureWithDescriptor:`) and fills it once with `replaceRegion:mipmapLevel:slice:withBytes:bytesPerRow:bytesPerImage:`.
    - QuartzCore also rounds a row to `minimumLinearTextureAlignmentForPixelFormat:` where it lays out memory of its own (after `deallocate_vm_region`), and reads `iosurfaceReadOnlyTextureAlignmentBytes` when it makes its Metal context.
    - In the runtime a `Shared` texture is an image of its own that `replaceRegion:` fills by a host copy or the staging queue (`texture.rs`): no shadow, so no copy in again at each encoder.
  - **Levers:**
    1. **Answer Turnip's real alignment** (plug-in only; no new kind of GPU command): 64 for `deviceLinearReadOnlyTextureAlignmentBytes`, `deviceLinearTextureAlignmentBytes` and `linearTextureAlignmentBytes`, and freedreno's per-format value for `minimumLinearTextureAlignmentForPixelFormat:` (64 up to 4-byte texels, 128 for 8, 256 for 16). The IOSurface answers stay 16 (surfaces are shadowed anyway, and their rows are 64-aligned).
       - Then CA wraps only images Turnip can alias in place, and uploads the others once. That removes the 996 shadows' copies in, about 1.1 M pixels and roughly 7 ms a command buffer by the fit, for one upload per image.
       - Risk: more CPU for the uploads (each image once) and a texture's memory beside the image's. Counters: the answers given, `replaceRegion:` calls and bytes, and `TS pi`, `TS pl` and `hin`, which should fall to about 0.
    2. **Turnip, one blit where only the start is off:** when the pitch is a multiple of 64 and the address is not, align the address down and shift every row by the same x offset in one blit (Turnip already does that per row). A command-stream change, so asked first; it would matter only for what lever 1 leaves.
    3. **Turnip, a smaller explicit pitch for sampled linear images:** would make the refused textures in place with no copy at all, but whether the A650's sampler reads a 16-byte pitch correctly is a hardware question to measure first.

- **hj-0014 built: the plug-in answers Turnip's linear alignment** (owner: "Yes, build hj-0014"; `local-changes/hj-0014-plugin-linear-alignment.patch`, 216 lines; plug-in only, on hj-0013, so with the seed gate, hj-0010's runtime and sysmem). No new kind of GPU command: QuartzCore takes its own other path for images that miss the alignment. Nothing on the phone yet.
  - **The answers** (`bridge/NativeLinearAlignment.rs`, new): freedreno's rule for a linear image at an explicit layout (`fd6_layout.c`): a 64-byte base; a pitch of 64 bytes for texels of 1, 2 or 4 bytes, 128 for 8, 256 for 16, and the next power of two's for others; never below the runtime's own answer.
    - `deviceLinearReadOnlyTextureAlignmentBytes`, `deviceLinearTextureAlignmentBytes` and `linearTextureAlignmentBytes`: 64 (4-byte texels, CA's images).
    - `minimumLinearTextureAlignmentForPixelFormat:` and `requiredLinearTextureBytesPerRowForDescriptor:` (`nmb_device_linear_bytes_per_row`): the format's.
    - The IOSurface answers stay 16.
    - houji's scanout presenter also reads the per-format answer, but it runs only after the old bridge-phase self-test, whose marks (0x65f0, 0x66f0) run 152b never showed.
  - **Counts:** the `SL` row gets `la` and `lf` (device-wide and per-format answers given) and `rr` and `rb` (`replaceRegion:` calls the runtime took, and their MiB). `nmb_linear_alignment_counts` is new.
  - **Host test** (`tools/host-tests/hj-0014-alignment/`): the module's own source against freedreno's rule, as read from Turnip's tree, and its counts. 5 cases passed; 7 mutants, each caught.
  - **Plug-in 13:** `metal-kebab13`, sysmem (`sysmem,nocb`), offline, Rust 1.98.0 only.
    - Against build 12 only the plug-in's and the runtime archive's hashes differ. The same 3 warnings; imports 445, unchanged; exports 7,245, with the one new function.
    - Info.plist, Turnip, CodeResources and the clients file unchanged. 24,994,400 B, cdhash `e38610eb…`, SHA-256 `ff4def2b…`. Record `build-records/metal-build-13.json`.
  - **Owner module generation 13:** generation 12 rebuilt byte for byte first. 68,588 B, `3550b6d7…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner13.json`.
  - **Overlay generation 14:** only the plug-in changed. Files 42,273,059 B; manifest `2c96da0a…`, stage record `8f706d30…`, blob 13,321,328 B (`b2ad6793…`). On the phone `/private/preboot/.hios-gpu-14`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-14.json`.
  - **ADTs** (`build-records/adt-gpu-overlay14.json`): staging `2c3f0c6a…`, normal (switch 2) `9032a6e2…`, with `hios-gpu-level` = 6 `ea14d789…`.
  - **Images** (kernel 127, owner module 13):
    - **153a, staging:** `out/kebab-p127g14stage.img` (`9be33dc4…`, 88,821,760 B). Records `payload-p127g14stage.json`, `boot-tail-p127g14stage.json`.
    - **153b, normal:** `out/kebab-p127g14l6.img` (`5b8c132e…`, 74,199,040 B): run 152b's image with the generation-14 ADT and owner module 13. Record `payload-p127g14l6.json`.
    - The kill switch: run 152's image `out/kebab-p127g13l6.img` (generation 13), or run 149's `out/kebab-p127g10l6.img` (generation 10).
  - **Run 153, to be asked:** as run 152: stage, boot, a photo and `ACCEL?` at the lock screen, `GPUPERF` armed there, `GPUPERF` and `ACCEL?` after 60 s idle, the owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **The rows:** `SL la` above 0 shows CA asked; `rr` and `rb` show what it uploaded instead; `TS pi` and `pl` and `TC hin` should fall to about 0, `TP ip` stay.
    - **Compare with run 152** (the same runtime and gate): the 2D engine's alive cycles, TP's 2D pixels, GPU busy and span per command buffer, RAM reads.
    - **Watch for:** images missing or wrong (icons, text, pictures), and slower scrolling or app launches if the uploads cost much CPU.
- **Run 153a** (owner: "Yes, run 153"; `out/kebab-p127g14stage.img`, `logs/p153a.log`): generation 14 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-14` (6 files, 42,273,059 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 153b: the alignment answer removes the per-row host-page copies, but GPU busy per command buffer did not fall** (`out/kebab-p127g14l6.img`, kernel 127, generation 14, `logs/p153b.log`). Generation 14 mounted, sysmem. No fault, recovery or panic; all 22,563 submissions retired; mediaserverd aborted once, as in runs 149–152. The lock screen looked as in run 152 (`captures/p153/lock.jpg`); the owner used the phone and mentioned nothing wrong on screen.
  - **What hj-0014 changed** (the use window: 2,403 command buffers in 150 s, against run 152's 2,794 in 269 s):
    - QuartzCore asked the device-wide alignment 3 times (`la`), and the per-format answer was never asked (`lf` 0). It uploaded 534 images in the window (`rr`; 720 since boot, 602 MiB): about 2.2 MB a second of CPU copies.
    - Pitch refusals (`TS pi`): 615 → 3. Shadows made (`TP sh`): 1,038 → 354. Linear wraps (`TF`): A8 894 → 361, BGRA8 254 → 138 since boot. `TS pl` (refused offsets or layouts other than the pitch) stayed: 166 → 138.
    - Host-page copies in: 13.6 → 1.3 a command buffer, 1.08 → 0.29 M pixels.
  - **Per command buffer, against run 152:**

    | | Run 152 | Run 153 |
    |---|---|---|
    | Passes / draws | 6.45 / 57.1 | 6.58 / 56.2 |
    | 3D pixels | 10.00 M | 10.61 M |
    | GPU busy (span) | 18.44 ms (18.07) | 18.69 ms (18.68) |
    | 2D engine alive | 13.76 ms | 9.58 ms |
    | Outside the 2D engine | 4.68 ms | 9.11 ms |
    | RB busy | 18.73 ms | 15.60 ms |
    | SP busy / 4 | 19.72 ms | 22.25 ms |
    | Host-page / surface copies in | 1.08 / 0.23 M px | 0.29 / 0.22 M px |
    | Keeps / clears (2D) | 4.78 / 6.05 M px | 5.23 / 6.03 M px |
    | RAM reads / writes | 12.5 / 6.3 M | 14.0 / 7.2 M |
    | Commit to complete | 32.4 ms | 36.2 ms |

    - The 2D engine's time fell by 4.2 ms, as the fit predicted (0.79 M fewer host-page pixels at about 3.9 cycles each, less the extra keeps). The render backend's busy time fell by 3.1 ms.
    - But the GPU stayed busy as long: the time outside the 2D engine doubled. About 3 ms a command buffer the GPU was busy with the render backend idle, where in run 152 there was none. The shaders were busier (SP +13 %, stalls on UCHE +1 ms) for 6 % more 3D pixels and the same draws.
    - This use was denser: 16 command buffers a second against 10.4, and 39 % of them waited behind another on the ring (run 152: 34 %, 24.8 → 28.7 ms each). So part of the change may be the use, not the build. Across the sysmem runs 149, 152 and 153 the 2D engine's time fell 15.8 → 13.8 → 9.6 ms while GPU busy stayed at 17.6 → 18.4 → 18.7. That points to something else setting the command buffer's length; the 2D engine's time no longer predicts it.
  - **Verdict:** kept. It does what it was built for (the per-row copies are gone, at a small CPU cost, with nothing wrong on screen), but it does not shorten the GPU's time per command buffer. What fills the time outside the 2D engine is the next question.
- **Research: what sets the GPU's time per command buffer** (owner: "Yes, research it"; from the logs of runs 147–153, Mesa's register and counter files, and the runtime; nothing run on the phone but the read-only `DDR?`).
  - **The GPU's time follows its L2 traffic, whatever the work.** In all 14 counted windows (runs 147–153, idle and use, sysmem, GMEM in run 150, compute copies in run 151), the GPU spends 0.44–0.57 cycles per L2 data access (UCHE countables 38 and 39, `RAM_READ_REQ` and `RAM_WRITE_REQ`, our `ram_rd` and `ram_wr`). The L2 is busy 78–90 % of the GPU's busy time.
    - The texture units starve on the L2 for about 80 % of their busy time (`STARVE_CYCLES_UCHE` against `BUSY_CYCLES`), and the shaders stall on it for about 39 % of theirs.
    - Use windows fit GPU busy = 0.485 cycles × L2 accesses + 0.11 × the 2D engine's alive cycles, within 7 %. The 2D engine is not a separate stage: its source comes through the texture unit and its writes go through the CCU, so its time is mostly L2 traffic too. That is why its share stopped predicting the total.
    - At the idle lock screen (the same content every boot), all 7 runs land at 0.443–0.456 cycles per access and 19.5–20.7 M busy cycles a minute: a clean control.
  - **What hj-0014 really saved:** cycles per access fell from 0.574 (run 152) to 0.519 (run 153), the per-row blits' overhead. That is 1.8–2.0 ms a command buffer (about 10 %) at either run's traffic. Run 153's use made 12 % more L2 accesses a command buffer (more 3D pixels and texels), which hid the gain.
  - **Where the accesses come from** (use windows, a rough fit): about 0.9 per 3D pixel and 0.9 per texel. Run 153 made 21 M a command buffer.
  - **DRAM reads are not the wall.** By Mesa's formulas (`fd_pps_a8xx.cc`: a VBIF beat is 32 bytes, an L2 request 64), DRAM reads are about 36 MB a command buffer, 1.9 GB/s while busy, and the texture unit's L2 hit rate is 98 %. Writes are not counted: the GBIF write beats are not among our 69 counters. DDR sits at 1,353 MHz, as on every boot (`DDR?` on run 153b: 1,555 MHz for the first 275 ms, nothing left since).
  - **Texture layouts:** the runtime's own images (the new uploads, the shadows) are tiled (`image_plan.rs`: OPTIMAL). Textures over surfaces and buffers are linear, in place (a linear DRM modifier). The texture unit misses its L1 on 64–67 % of cache-line requests in every run.
  - **What it means for 8.3 ms:** about 20 M accesses at 0.5 cycles is 10 M cycles, 17 ms at 587 MHz. Halving it takes both fewer accesses and cheaper ones.
  - **Levers:**
    1. **Cheaper accesses.** Is the L2 waiting on DRAM, or at its own limit? Test: `MC0MAX` (0035's one-shot DDR vote, 2,092 MHz, +55 %) on the running phone, with an idle window at the lock screen against the control above. If cycles per access fall, the DDR vote while the GPU works and the GPU's system cache (LLCC) are the levers. If not, the L2 is at its own limit, and only the GPU's clock speeds it (670 MHz, +14 %, not in our table; a new kind of write).
    2. **Fewer accesses:** texels from linear surfaces (L1 misses two-thirds of the time); RGBA16F layers at 8 bytes a pixel (373 linear RGBA16F wraps by the end of run 153's use: why CA picks them is not yet read); the 2D engine's keeps and clears (11.5 M pixels a command buffer).
- **Run 153b, the DDR test (owner: "Yes, test DDR"; the same boot, `logs/p153b.log`): the vote was refused, by design.** The display had gone dark after the use; the owner woke it and left the lock screen lit. One idle minute was read, `MC0MAX` sent, and another minute read.
  - **`MC0MAX` → `ERR_TCS_STATE, phase IDLE, CMD_STATUS 0x00000000 (ISSUED 0, COMPL 0)`.** Since 0069 the GPU's serving core holds the RPMh lock for good (the owner's choice of 2026-12-11, "Hold it for good"), so every RPMh vote after the boot is refused at once. The proposal missed this. Nothing was sent: `MC0?` still shows both slots `not sent`, and DDR stayed at 1,353 MHz. To test DDR, the vote has to go out in the boot chain before the core takes the lock (as Wi-Fi's do), or through the core.
  - **The woken lock screen redraws all the time.** After a boot the lock screen draws almost nothing (19.5–20.7 M busy cycles a minute, in every run). After a wake by the power key it drew about 47 command buffers a second and held the GPU 30 % busy, from the wake until the test ended about 8 minutes later. While the display was dark the GPU was idle. What animates is not yet read.
    - **One frame:** 6.4 ms of GPU time, 97 % of it the 2D engine. That is a full-screen clear (2.83 M pixels) and a full-screen keep (2.82 M pixels, one `shadow_m` keep a frame) around 0.48 M 3D pixels: one pass, about 9 draws.
    - **A steady control:** the two minutes agree within 0.5 % (18.2 and 18.3 s busy, 0.440 cycles per L2 access both). That is a better A/B workload than the owner's use, and it needs no one at the phone once woken.
  - **Why every frame keeps a full screen:** CA composites into a surface over host pages, and the runtime makes every texture over host pages that is rendered into a shadow (`in_place.rs`, `ShadowCause::RenderTarget`, `TS rt`). The reason given: an image bound to host pages starts `UNDEFINED` (`VUID-VkImageCreateInfo-pNext-01443`), and its layout moves and a render pass's loads and stores may read and write every byte bound to it, bytes beside the texels included. metal2vulkan's own in-place rule (its source cites its owner's ruling of 2026-10-26, "In place, trusting the driver", with the device's own check, `in_place_check.rs`; not a ruling of ours) covers textures that are only sampled. So each frame renders into a shadow, and hj-0013's rule for logged pages keeps the shadow and merges it back.
  - **The lever this shows:** render targets over host pages in place, where the device's check shows Turnip's passes (layout move, clears, loads, stores, draws in sysmem) leaving every byte beside the texels alone. That would drop the keep, the merge and the surface copies in. The estimate is about 3 ms of a woken lock-screen frame's 6.4, and the keeps' 5.2 M pixels a command buffer in run 153's use (about 4 ms). It widens the runtime's rule in our port, so whether to take its residual risk is our owner's to decide after the research.
- **Research: render targets over host pages in place (owner: "Yes, research it")** (the runtime `m2v-hj0010`, Turnip's source, runs 153b's logs; nothing run on the phone).
  - **Today, per woken lock-screen frame** (one render target, reused: no shadow made while it redraws):
    - a gated copy in, skipped every time (3,460 of 3,460, `DC`);
    - the keep: the shadow's texels copied out into the merge's scratch (`shadow_merge.rs` `record_out`, the `CS` row's `shadow_m:839O`), 2.74 M pixels, one full screen;
    - the pass: a full-screen clear (2.83 M pixels on the 2D engine) and about 9 draws (0.48 M pixels);
    - the merge: one dispatch that reads the shadow's texels in place, the kept words and the surface's words, and writes back the words the pass changed (`record_merge`). That is most of the frame's 6.6 M texels beyond the draws';
    - the seed log moved twice (`SL own`).
  - **In use** (run 153): 190 render-target shadows made in 150 s, nearly each with a seed log; keeps of 5.23 M pixels a command buffer.
  - **Why it is a shadow:** `in_place.rs` takes a texture over host pages in place only if its declared usage has none of `RenderTarget`, `ShaderWrite`, `ShaderAtomic`. Its reason: an image bound to host pages starts `UNDEFINED` (`VUID-VkImageCreateInfo-pNext-01443`), and its layout moves and a render pass's loads and stores may read and write every byte bound to it. Those are the bytes between rows and after the image, which Metal keeps for the CPU at every moment. The rule's in-place exception rests on metal2vulkan's check (`in_place_check.rs`): per memory class, a CPU thread writes the complement of a pattern over texels, row gaps and bytes after the image while the device makes the image's first move, and every byte must then read what the CPU wrote. It covers the first move only, of images with no attachment usage. In-place images today have no attachment usage (`texture/in_place_image.rs`); a pass into one renders through an attachment stand-in.
  - **What Turnip writes for such an image in sysmem** (Turnip's source in our build; a helper's reading, its load-bearing lines checked):
    - **The first move** (`UNDEFINED` → `GENERAL`): a CCU clean and invalidate, nothing per image. The linear modifier forces linear tiles with no UBWC; LRZ is for depth only.
    - **Loads and stores:** `LOAD`, `DONT_CARE` and `STORE` emit nothing in sysmem. A `CLEAR` is a 2D-engine clear of exactly the render area (`clear_sysmem_attachment`, `r2d_coords`), with no tile alignment.
    - **Draws, `vkCmdClearAttachments`, clears, blits and copies into it** write exact rectangles (the window scissor is the framebuffer's size; the copy's align-down to 64 is on its source).
    - **Supported:** the linear modifier offers the linear tiling features, color attachment included (`tu_formats.cc:411`), one level and one layer, at a 64-byte base and pitch (128 for RGBA16F; `tu_image.cc:769` refuses others).
    - **What the code cannot show:** every one of these writes goes through the CCU, whose lines are 64 bytes. Mesa notes that the L2 (UCHE) tracks dirty bytes, but says nothing of the kind for the CCU (`tu_clear_blit.cc:2410`). Rows start on a 64-byte line, so each row's last line mixes texels and padding (at 1125 × 4 bytes in a 4,544-byte pitch: 20 bytes of texels, 44 of padding). If the CCU reads that line and writes it back whole, a CPU write to that padding between the GPU's write and the CCU's clean is lost. Lines that are wholly padding, and bytes before or after the image, share no line with texels.
    - **GMEM is out for these images:** its store writes whole 16×4 blocks into the padding and up to 3 rows past the image (`tu_clear_blit.cc:6008`, "it will write into padding space"). Our Turnip runs sysmem (`TU_DEBUG=sysmem`; `nocb` does nothing on A6xx).
    - **Aside, the placement refusals:** freedreno rounds a linear image's last level up to 4 rows (`fd6_layout.c:288`), so Turnip's image can need up to 3 rows past the buffer's end. That is likely why 138 textures in run 153's use were still refused for placement (`TS pl`, "its image takes N bytes, past the room"); the refusal's reason is not logged, so it is not confirmed.
  - **The design (hj-0015; built, below):**
    1. **The check, widened** (`in_place_check.rs`, a new version, so no recorded verdict is reused): the same CPU writer over texels, row gaps and bytes after, while the device runs, on an image with color-attachment usage: its first move; a pass that clears and stores; a pass that loads, draws under a scissor and stores; `vkCmdClearAttachments` over part of it; a clear and a copy into it outside a pass. Shapes whose rows end inside a 64-byte line (1125 × 4 bytes in a 4,544-byte pitch; odd widths at 8 and 16 bytes). Bytes beside the texels must read exactly what the CPU wrote; texels may read either writer's value where both wrote. Static sentinels cannot catch a CCU line written back whole, so the CPU thread keeps changing each row's last-line padding while the passes run (counters, each update kept) and fails the class on any update lost or undone. Its own verdict per class, kept as today's.
    2. **The rule:** a render target over host pages in place where that verdict passed, its image made with color-attachment usage (and transfer, for clears). Shader writes and atomics stay shadows. Only where the device renders in sysmem. No seed log, keep or merge for it; the visibility rule stays as for sampled textures (CPU writes before the batch's submission reach it; the plug-in's per-submission cache maintenance stays).
    3. **Counts:** render targets taken in place, refused by verdict, and by pitch or placement (Turnip's 64-byte base and pitch for linear images); the `TS rt` count should fall to about 0.
  - **Expected:** the woken lock-screen frame loses its keep and merge, about half its 2D pixels and most of its extra texels: about 6.4 → 2.5–3.5 ms. In use, the keeps' 5.2 M pixels a command buffer and their merges: about 4 ms a command buffer, roughly. The per-frame full-screen clear stays (about half a lock-screen frame); GMEM, which would clear on chip, is out for these images (above), so in-place render targets also need the device to render in sysmem.
  - **The risk to decide:** the check samples the device's behaviour. If the CCU writes back whole lines, the check should fail and the render targets stay shadows. If it passes, a race it missed stays possible: a whole line's write-back undoing a CPU write to a row's last-line padding. Metal promises those bytes; in practice they are IOSurface row padding and bytes past a surface, which nothing writes. Today's merge has a known gap of the same kind (another writer's write between its copy and its copy back is undone).
- **hj-0015 built: render targets over host pages in place, where the device's check of rendering passes** (owner: "Yes, build hj-0015"; `local-changes/hj-0015-runtime-render-in-place.patch`, 2,139 lines, and `local-changes/hj-0015-plugin-render-in-place.patch`, 139 lines; on hj-0014, so with the seed gate, the alignment answer and sysmem). It goes past metal2vulkan's owner's 2026-10-26 ruling (the first move alone), by our owner's decision. New GPU work on the phone: the check's passes into host pages, then the product's passes rendering straight into CA's surfaces. Nothing on the phone yet.
  - **The rule** (`in_place.rs`, `in_place_rendering`): a texture over host pages whose usage has `RenderTarget` is in place only if all of these hold:
    - the device renders in place (a new device option, `in_place_render_targets`, off by default);
    - its usage has no shader write or atomic;
    - its class passed the first-move check and the new check of rendering.
    - Otherwise it is a shadow, with one of three new causes (the render check pending, failed or unchecked), counted under `TS rt` as before. Textures over device buffers are unchanged: a render target never becomes a device copy.
  - **The check of rendering** (`in_place_check/render.rs`, new): on the first-move check's thread, after it, for each memory class whose first move passed.
    - **Shapes:** 8, 3 rounds each, whose rows end inside a 64-byte line where they can: R8 61×37, RG8 45×29, BGRA8 100×50, RGBA16F 33×17, RGBA32F 21×9 and RGBA16F 1125×64 at padded pitches, BGRA8 64×16 packed, and the composite surface's BGRA8 1125×2436 at 4,544 bytes.
    - **The device,** 16 times a round, on a color-attachment image over the class's pages:
      - a pass that clears and stores, with a blended draw on the last 3 columns, a full draw, and `vkCmdClearAttachments` on the last column and on a band of rows;
      - a pass that loads, draws in a render area offset from the corner, and clears the area's last column;
      - where the image has transfer usage, `vkCmdClearColorImage` and an image-to-image copy into its own last column.
      - The check's own pipelines (a full-screen triangle and a flat colour, SPIR-V checked by `spirv-val`), recorded with bare Vulkan calls, so the product's counts don't see them.
    - **The CPU, meanwhile:** the first-move check's writer over every byte but the texels and the counted bytes (row gaps, bytes after the image). A second thread counts: for each row whose texels end inside a 64-byte line, the byte after the texels and the line's last byte. It reads each one, checks it against what it last wrote, and writes it one higher, again and again. A line the device reads in and writes back whole undoes a count, which the thread sees at once, or the compare after the round does.
    - **The verdict:** any byte beside the texels changed fails the class, with a note (`<class> render: <where> byte <column> of row <row> read <value> not <value> <during|after>; …`). The verdicts are kept in the shader cache as a record kind of their own (`render into`, version 1).
    - **Different from the design:** a record kind of its own, not a new version of the first move's, so the first-move verdicts stay valid and are still recalled. Refusals by verdict count under `TS rt`; refusals by pitch or placement stay in `TS pi` and `pl`, for every texture.
  - **The plug-in:** the bridge sets `in_place_render_targets` while Turnip's `TU_DEBUG` holds `sysmem` (or `all`), read as Mesa's `parse_debug_string` reads it. `NativeTurnipPolicy.h` sets `sysmem,nocb` in `deviceForPort` before either path opens the device; GMEM would write into the padding. `TP` gets `rti` (render targets in place), `TC` gets `rc` (checks of rendering run/passed/failed/unchecked/recalled), and `P0` shows a failed class's note in place of the last problem (`nmb_device_render_check_note`, new). `NMB_TEXTURE_PATHS` 32 → 38.
  - **Host test** (`tools/host-tests/hj-0015-render-in-place/`):
    - The runtime's in-place tests in a copy of the sparse tree: 15 passed, 7 of them new. They cover the rule's table over usages, verdicts and the device switch; the record kinds; the counted bytes; a stand-in cache that writes a line back whole (seen) and one that writes texels alone (not seen); the compare; and the note.
    - 6 mutants, each caught. The plug-in's reading of `TU_DEBUG`: 1 test passed. `cargo check` through houji's bridge: 0 warnings.
  - **Plug-in 14:** `metal-kebab14`, on the runtime `m2v-hj0015` (hj-0010's with the patch), sysmem (`sysmem,nocb`), offline, Rust 1.98.0 only.
    - Against build 13 only the plug-in's and the runtime archive's hashes differ. The same 3 warnings; imports 445, unchanged; exports 7,252 (one new C function, 6 more Rust symbols).
    - Info.plist, Turnip, CodeResources and the clients file unchanged. 25,078,944 B, cdhash `1dc64b2f…`, SHA-256 `e471ca39…`. Record `build-records/metal-build-14.json`.
  - **Owner module generation 14:** generation 13 rebuilt byte for byte first. 68,588 B, `fd3ec6cd…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner14.json`.
  - **Overlay generation 15:** only the plug-in changed. Files 42,357,603 B; manifest `dc04b266…`, stage record `af707008…`, blob 13,337,997 B (`e02f039b…`). On the phone `/private/preboot/.hios-gpu-15`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-15.json`.
  - **ADTs** (`build-records/adt-gpu-overlay15.json`): staging `97e1bea8…`, normal (switch 2) `afa8891d…`, with `hios-gpu-level` = 6 `e819af27…`.
  - **Images** (kernel 127, owner module 14):
    - **154a, staging:** `out/kebab-p127g15stage.img` (`04b96aa0…`, 88,838,144 B). Records `payload-p127g15stage.json`, `boot-tail-p127g15stage.json`.
    - **154b, normal:** `out/kebab-p127g15l6.img` (`b95657fe…`, 74,199,040 B): run 153b's image with the generation-15 ADT and owner module 14. Record `payload-p127g15l6.json`.
    - The kill switch: run 153's image `out/kebab-p127g14l6.img` (generation 14 stays on Preboot).
  - **Run 154, to be asked (two normal boots):**
    - **154a:** stage, as run 153a.
    - **154b, the first boot:** the check runs when the first render target asks, soon after backboardd starts. Textures made before its verdict stay shadows, so this boot shows the verdict, not the speed. `ACCEL?` at the lock screen: `TC rc` with one check per class, or a failed class and its note in `P0`. A photo of the lock screen.
    - **154c, a reboot into the same image,** only if a class passed: its verdict recalled (`rc`'s last field), `TP rti` above 0 and `TS rt` near 0. A photo; `GPUPERF` armed at the lock screen, `GPUPERF` and `ACCEL?` after 60 s idle, the owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **Compare with run 153:** the woken lock-screen frame (6.4 ms, expected 2.5–3.5), the keeps (`CS`'s `shadow_m:839O`) and merges, the 2D engine's pixels, GPU busy and span per command buffer.
    - **Watch for:** stale or torn frames, wrong colours, and stray pixels at the right edge of the screen or of layers (the rows' padding).
- **Run 154a** (owner: "Yes, run 154"; `out/kebab-p127g15stage.img`, `logs/p154a.log`): generation 15 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-15` (6 files, 42,357,603 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 154b: the check of rendering failed: Turnip writes a row's last 64-byte line back whole** (`out/kebab-p127g15l6.img`, kernel 127, generation 15, `logs/p154b.log`). Generation 15 mounted, sysmem (`TU mode=sysmem flags=sysmem,nocb`). No fault or panic; all 20,076 submissions retired by the first `ACCEL?`. The lock screen looked as in run 153 (`captures/p154/lock-b.jpg`).
  - **The verdicts:** `TC rc3/0/2/1/0`: three classes checked; Pointer and Fresh pages failed; dma-buf pages unchecked (their first move has no pass recorded: `chk` recalled 3). `TP rti0`: no render target in place. `TS rt6`: they stayed shadows, as in hj-0014.
  - **What it saw** (`P0`): `Pointer render: beside a row's end byte 61 of row 24 read 0xda not 0xdb during; R8Unorm…`. That is the first shape (R8 61×37, rows 256 bytes apart), the first byte after a row's texels, in the line that holds the row's last texels. The counting thread had written `0xdb` there; while the device ran, the byte went back to `0xda`, its value before. So a line the device read in was written back whole, after the CPU's write. That is the race the design named, seen on the first shape. The check stops a class at its first failure, so which of its operations did it (the blended draw, the plain draws, `vkCmdClearAttachments`, the 2D engine's clears and copies) is not known.
  - **What it means:** hj-0015's rule takes no render target in place on this device: rendering in place would lose CPU writes to a row's padding made while the GPU draws. The failed verdicts are kept in the shader cache, so later boots recall them and run no check. With them, hj-0015 is hj-0014 plus the check's code. The second boot and the `GPUPERF` window, planned only if a class passed, were not run.
  - **What would decide the lever:** which operation writes the line back whole. If only the 2D engine's clears (a pass's `CLEAR` in sysmem) or copies do, the runtime could clear an in-place render target with a draw instead (on the A650, `vkCmdClearAttachments` is a 3D draw). If the draws do (blending reads the destination's line in), there is no workaround in the runtime; only the owner's acceptance of the race for IOSurfaces, whose row padding nothing writes in practice, would remain.
- **hj-0016 built: the check of rendering, one operation at a time** (owner: "Yes, diagnose it"; `local-changes/hj-0016-runtime-render-ops.patch`, 780 lines, and `local-changes/hj-0016-plugin-render-ops.patch`, 69 lines; on hj-0015). A diagnosis only: a class still passes only where every operation did, so the product renders as in hj-0015 (and hj-0014) whatever it finds. Nothing on the phone yet.
  - **The check** (`in_place_check/render.rs`): each operation alone, each over every shape's 3 rounds until one fails; the other operations still run. Each round records its operation 16 times, each time after a global barrier, on a fresh image over the class's pages, while the CPU's writer and counting thread run as in hj-0015. The operations, by their letters:
    - `n`, the control: an empty pass that loads and stores (Turnip emits nothing for it in sysmem: only the image's first move and the barriers);
    - `c`: a pass's clear (in sysmem a 2D-engine clear of the render area);
    - `d`, `e`: an opaque draw over the whole image, and over its last 3 columns;
    - `b`, `f`: a blended draw (it reads the destination) over the whole image, and over its last 3 columns;
    - `a`: `vkCmdClearAttachments` on the last column and a band of rows (a 3D draw on the A650);
    - `i`, `y`: `vkCmdClearColorImage`, and `vkCmdCopyImage` of the first column into the last (the 2D engine).
  - **What it notes:** a line per class, `<class> render ops: n+c-r0…`: per operation `+` kept, `?` not made, or `-`, where the first changed byte lay (`r` beside a row's end, `g` between rows, `a` after the image; upper case where only the compare after the round found it) and the shape's index. Then a full note for each failing operation.
  - **Its version is 2,** so run 154's verdicts are not recalled and the check runs again on the first boot.
  - **The plug-in:** `P0` shows the classes' lines as `P:n+c-r0… F:…` (the class's first letter), two classes in at most 77 characters. The kernel's table holds 48 rows, all in use, so no row was added.
  - **Host test** (`tools/host-tests/hj-0016-render-ops/`): the runtime's in-place tests, 19 passed (4 new: the notes, the places and their letters, the summary, the verdict from the operations, what each operation needs). 10 mutants, each caught. The plug-in's two lifted functions (`TU_DEBUG`, the `P0` line): 2 tests passed. `cargo check` through houji's bridge: 0 warnings.
  - **Plug-in 15:** `metal-kebab15`, on the runtime `m2v-hj0016`. Against build 14 only the plug-in's and the runtime archive's hashes differ; the same 3 warnings; imports 445 and C exports unchanged. 25,095,584 B, cdhash `0cb00620…`, SHA-256 `cbceff91…`. Record `build-records/metal-build-15.json`.
  - **Owner module generation 15:** generation 14 rebuilt byte for byte first. 68,588 B, `673c2bb6…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner15.json`.
  - **Overlay generation 16:** only the plug-in changed. Files 42,374,243 B; manifest `89c72174…`, stage record `6545c1e5…`, blob 13,343,931 B (`9d50e913…`). On the phone `/private/preboot/.hios-gpu-16`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-16.json`.
  - **ADTs** (`build-records/adt-gpu-overlay16.json`): staging `09100de5…`, normal (switch 2) `d95e30f6…`, with `hios-gpu-level` = 6 `1b040bb4…`.
  - **Images** (kernel 127, owner module 15):
    - **155a, staging:** `out/kebab-p127g16stage.img` (`d2e86e83…`, 88,842,240 B). Records `payload-p127g16stage.json`, `boot-tail-p127g16stage.json`.
    - **155b, normal:** `out/kebab-p127g16l6.img` (`f61e6675…`, 74,199,040 B): run 154b's image with the generation-16 ADT and owner module 15. Record `payload-p127g16l6.json`.
    - The kill switch: run 154's image `out/kebab-p127g15l6.img`, or run 153's `out/kebab-p127g14l6.img`.
  - **Run 155, to be asked (one normal boot):** 155a stages. 155b boots; the check runs soon after backboardd starts, taking longer than run 154's (up to 9 times the rounds), on its own thread. `ACCEL?` at the lock screen, once `TC rc` shows the checks done: `P0` gives each class's operations. A photo of the lock screen. Nothing else to measure: the product is unchanged.
    - **Reading it:** `n` must keep (else the fault is in the check or the first move, not the operations). If `c` (and `i`, `y`) fail and the draws keep, a pass's clear could become a draw for in-place render targets. If the blended draws fail, CA's composition cannot render in place without accepting the race.
- **Run 155a** (owner: "Yes, run 155"; `out/kebab-p127g16stage.img`, `logs/p155a.log`): generation 16 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-16` (6 files, 42,374,243 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 155b: only blended draws write a row's last line back whole** (`out/kebab-p127g16l6.img`, kernel 127, generation 16, `logs/p155b.log`). Generation 16 mounted, sysmem. No fault or panic; all 20,452 submissions retired by the first `ACCEL?`, which also found the check done (`TC rc3/0/2/1/0`, within about 80 s of the reboot). The lock screen looked as in run 154 (`captures/p155/lock-b.jpg`).
  - **`P0`:** `P:n+c+d+e+b-r0f-r0a+i+y+ F:n+c+d+e+b-r0f-r0a+i+y+`. Pointer and Fresh pages alike:
    - **kept every byte:** the control (`n`), a pass's clear (`c`), opaque draws over the whole image and over its last columns (`d`, `e`), `vkCmdClearAttachments` (`a`), `vkCmdClearColorImage` (`i`) and `vkCmdCopyImage` (`y`), each over all 8 shapes, 3 rounds of 16;
    - **changed a byte:** the blended draws, over the whole image (`b`) and over its last 3 columns (`f`): beside a row's end, seen by the counting thread while the device ran, on the first shape (R8 61×37).
  - **What it shows:** a blend reads its destination's 64-byte line into the colour cache and writes the whole line back, the padding beside the row's last texels included, as it read it. Writes that read nothing (the 2D engine's clears and copies, opaque draws, attachment clears) write their own bytes alone.
  - **What it means for the lever:** Core Animation's composition blends, so its render targets in place would race with any CPU write to the bytes after each row's last texels in that row's last line (at 1125 BGRA8 texels in a 4,544-byte pitch: 44 bytes a row), while a blended draw runs. Rows start on a 64-byte line, so such a line never holds another row's or another object's bytes. Whether a blend also touches bytes elsewhere (between rows, after the image) is not known: each operation stopped at its first change.
  - **No workaround in the runtime short of not blending in place:** the only other way found would render each pass twice (the image less its last line's columns in place, and those columns into a small shadow copied back by the 2D engine), too large a change for the gain.
- **hj-0017 built: render targets in place over Pointer pages, the blend's race accepted** (owner: "Accept it, narrowly", 2026-12-14; `local-changes/hj-0017-runtime-render-race.patch`, 533 lines, on hj-0016; the plug-in is unchanged). Nothing on the phone yet.
  - **The rule** (`in_place_check/render.rs`'s `tolerates`): over Pointer pages (no-copy buffers' host pages: Core Animation's surfaces), and there alone, the blended draws (`b`, `f`) may change the bytes after a row's texels in the 64-byte line that holds its last ones. Any other change still fails the class: by another operation, in another place (between rows, after the image), or over another class (Fresh, dma-buf).
  - **How the check applies it:** for those two operations, the counting thread counts a changed byte and goes on from the value it read, instead of failing. The compare after the round passes over changes beside rows' ends (including bytes the writer had not reached) and fails on any other. An operation whose only changes were accepted shows `~` in the summary and passes; the count is noted (`Pointer render b: N changes beside rows' ends, accepted`).
  - **What it also finds out:** the blends now run past their first change beside a row's end, so a blend that touches bytes between rows or after the image shows as `-g` or `-a` and fails the class.
  - **What the owner accepts:** a CPU write to the bytes beside a row's end of a render target in place over Pointer pages can be lost when a blend into it runs at the same time. Metal promises those bytes to the CPU. For the lock screen's surface (1125 BGRA8 texels in a 4,544-byte pitch) that is 44 bytes a row. Nothing known writes or reads them.
  - **Fresh pages stay strict:** their blends fail as in run 155, so render targets over the runtime's own fresh pages stay shadows.
  - **Its version is 3,** so run 155's verdicts are not recalled and the check runs again on the first boot. A test pins the version.
  - **Host test** (`tools/host-tests/hj-0017-render-race/`): the runtime's in-place tests, 23 passed (4 new: which class and operations may change row ends; the counting thread passing over a line written back whole only where tolerant; the compare passing over row ends alone, before and after the writer reached them; `~` and its verdict). 14 mutants, each caught. A first run's new test did not compile, and every mutant then counted as caught; the script now stops before the mutants when the unmutated tests fail. The plug-in's `P0` line with a `~`: 2 passed.
  - **Plug-in 16:** `metal-kebab16`, on the runtime `m2v-hj0017`. Against build 15 only the plug-in's and the runtime archive's hashes differ; the same 3 warnings; imports 445 and C exports unchanged. 25,111,968 B, cdhash `0886e6ea…`, SHA-256 `b8a782bf…`. Record `build-records/metal-build-16.json`.
  - **Owner module generation 16:** generation 15 rebuilt byte for byte first. 68,588 B, `ed60c33e…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner16.json`.
  - **Overlay generation 17:** only the plug-in changed. Files 42,390,627 B; manifest `ca1b607d…`, stage record `5c949137…`, blob 13,363,630 B (`348b4340…`). On the phone `/private/preboot/.hios-gpu-17`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-17.json`.
  - **ADTs** (`build-records/adt-gpu-overlay17.json`): staging `a15fb323…`, normal (switch 2) `075be5f9…`, with `hios-gpu-level` = 6 `42eef51b…`.
  - **Images** (kernel 127, owner module 16):
    - **156a, staging:** `out/kebab-p127g17stage.img` (`e563e30c…`, 88,862,720 B). Records `payload-p127g17stage.json`, `boot-tail-p127g17stage.json`.
    - **156b, normal:** `out/kebab-p127g17l6.img` (`da35683c…`, 74,199,040 B): run 155b's image with the generation-17 ADT and owner module 16. Record `payload-p127g17l6.json`.
    - The kill switch: run 155's image `out/kebab-p127g16l6.img` (render targets as shadows), or run 153's `out/kebab-p127g14l6.img`.
  - **Run 156, to be asked (two normal boots):**
    - **156a:** stage, as run 155a.
    - **156b, the first boot:** the check runs again. `ACCEL?` at the lock screen once `TC rc` shows it done: `P0` should read `P:n+c+d+e+b~f~a+i+y+` (Pointer passes) and Fresh fail on `b` and `f` as in run 155. A photo.
    - **156c, a reboot into the same image,** only if Pointer passed: its verdict recalled, `TP rti` above 0 and `TS rt` near 0. A photo; `GPUPERF` armed at the lock screen, `GPUPERF` and `ACCEL?` after 60 s idle, the owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **Compare with run 153:** the woken lock-screen frame (6.4 ms, expected 2.5–3.5), the keeps (`CS`'s `shadow_m:839O`) and merges, the 2D engine's pixels, GPU busy and span per command buffer.
    - **Watch for:** stale or torn frames, wrong colours, and stray pixels at the right edge of the screen or of layers.
- **Run 156a** (owner: "Yes, run 156"; `out/kebab-p127g17stage.img`, `logs/p156a.log`): generation 17 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-17` (6 files, 42,390,627 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 156b: Pointer pages pass with the race accepted** (`out/kebab-p127g17l6.img`, kernel 127, generation 17, `logs/p156b.log`). Generation 17 mounted, sysmem. No fault or panic; all 20,501 submissions retired. The check was done by the second `ACCEL?` (`TC rc3/1/1/1/0`: Pointer passed, Fresh failed, dma-buf unchecked).
  - **`P0`:** `P:n+c+d+e+b~f~a+i+y+ F:n+c+d+e+b-r0f-r0a+i+y+`. Over Pointer pages the blends changed bytes beside rows' ends only: none between rows or after the image, over every shape's 3 rounds. Fresh pages failed on the blends as in run 155.
  - Render targets made after the verdict were already in place (`TP rti4`; `TS rt2` made before it). The lock screen looked right (`captures/p156/lock-b.jpg`).
- **Run 156c: render targets in place; the woken lock-screen frame falls from 6.4 to 0.43 ms of GPU time** (a reboot into the same image, `logs/p156c.log`). The three verdicts recalled (`rc0/0/0/0/3`); no fault, recovery or panic; all 34,560 submissions retired; mediaserverd aborted once, as in runs 149–155. Photo `captures/p156/lock-c.jpg`: right, with no stray pixels at the right edge. The owner used the phone and saw nothing wrong on screen.
  - **Render targets:** 268 in place by the end of the use (`TP rti268`), none made a shadow (`TS rt0`). Six `shadow_m` keeps in all since the boot (`CS shadow_m:839O:6682k/6`, of other textures), where run 153's woken lock screen kept one every frame.
  - **After the boot, idle at the lock screen:** 2 command buffers and 4.8 M busy cycles in a minute (19.5–20.7 M in earlier runs).
  - **The woken lock screen** (the owner pressed the power key; two minutes, agreeing within 0.1 %): 46.8 command buffers a second, as in run 153. GPU 2.0 % busy (about 30 %).

    | Per frame | Run 153 | Run 156 |
    |---|---|---|
    | GPU busy (timestamp span) | 6.40 ms | 0.43 ms (0.43) |
    | 2D engine alive | 6.18 ms | 0.60 ms |
    | 2D pixels | 5.64 M | 2.84 M |
    | Texture-unit 2D pixels (the keep) | 2.82 M | 316 |
    | 3D pixels | 0.48 M | 0.49 M |
    | L2 accesses | 8.55 M | 0.16 M |
    | Shader busy cycles (summed over units); stalled on L2 | 15.1 M; 6.8 M | 0.46 M; 35 |

    The keep is gone, and it was most of the frame: a shader reading the shadow's 2.8 M pixels from host pages, waiting on L2. The full-screen clear stays (2.84 M 2D pixels) and costs little alone. The estimate (2.5–3.5 ms) counted the clear as half the frame; it was not.
  - **In use** (the owner, 167 s): 5,849 command buffers (35.1 a second), GPU 14.9 % busy.

    | Per command buffer | Run 153 | Run 156 |
    |---|---|---|
    | Draws | 56.2 | 45.7 |
    | 3D pixels | 10.61 M | 8.39 M |
    | GPU busy (timestamp span) | 18.69 ms (18.68) | 4.26 ms (4.28) |
    | 2D engine alive | 9.58 ms | 2.04 ms |
    | Commit to complete | | 7.13 ms |

    The use was lighter (about 80 % of run 153's draws and 3D pixels), but GPU time per million 3D pixels fell from 1.76 to 0.51 ms: about 3.5 times less. On average a command buffer's GPU time (4.3 ms) and its commit to complete (7.1 ms) now fit in 120 Hz's 8.3 ms.
  - **RB busy is left out:** it read more than GPU busy in both windows (1.04 against 0.43 ms a frame; 11.17 against 4.26 in use), where in run 153 it read less. The GPU's timestamps agree with RBBM's busy count, so that is the one compared.
  - **What remains of the 2D work in use:** the host-page copies into other textures' shadows (`CS shadow:1907I`, 836 MB in 4,778 copies since boot; `TS pl227`, `pi12`) and the pass clears.
- **Research: the 2D work left after hj-0017 (owner: "Yes, research it")** (run 156c's counters, Turnip's source, the runtime `m2v-hj0017`; nothing run on the phone).
  - **It is the passes' clears.** Per command buffer in run 156c's use, the 2D engine wrote 7.03 M pixels: 6.04 M of them clears of attachments as a pass began (9.3 attachments, `CT pc`/`pp`), 0.29 M copies into large surfaces' shadows (`CT ls`), 0.05 M through the texture unit. The woken lock screen clears one full screen a frame (2.77 M pixels) and nothing else. The clears are as large as in run 153 (6.03 M pixels a command buffer); with the keeps gone they are now half the GPU's time in use (2.04 of 4.26 ms) and most of a lock-screen frame.
  - **A clear is bound by memory.** The 2D engine writes a clear in 64-byte requests (`CCU 2D_WR_REQ`: one per 16 pixels). At the woken lock screen it wrote 11.4 MB a frame in 0.60 ms: about 19 GB/s, near the 21.6 GB/s that DDR gives at the 1,353 MHz it runs at (LPDDR4X, 64 bits wide). A 3D clear would write the same bytes, so Turnip's choice of engine does not matter; only fewer bytes or a faster DDR do.
  - **How Turnip clears** (`tu_clear_blit.cc`, `clear_sysmem_attachment`): in sysmem a `LOAD_OP_CLEAR` is a 2D-engine clear of the whole render area, then a colour-cache clean and invalidate and a wait for idle, a drain per cleared attachment. `LOAD_OP_LOAD` and `DONT_CARE` record nothing.
  - **Where the clears come from** (`clear_reach.rs`, `render.rs`): Core Animation's `Clear` loads, and its `DontCare` loads that the runtime turns into clears. Measured on Apple GPUs, a `DontCare` load of a stored attachment leaves zero in every tile a draw touches, so the runtime clears them to zero (over every tile, or those its draws' viewports and scissors reach), where Metal's contract leaves them undefined. Run 156c announced it once (`dont-care-load-tiles`, colour attachment 0), so Core Animation does load `DontCare` in passes that draw. No counter splits the 6.04 M pixels between the two.
  - **The lever:** on this device, a `DontCare` load could keep the texels (a `Load`, which in sysmem records nothing), as a GPU that is not tile-based does (Metal on Macs with AMD or Intel GPUs, where Core Animation also runs). Each such clear, its drain and its bytes would go. The risk: Metal promises nothing for those texels, but if Core Animation (on iOS, only ever on Apple GPUs) relies on the zeroed tiles, stale pixels would show where it blends into a pass's target without covering it first. That goes past the runtime's rule (Apple's measured answer), so it is the owner's call.
  - **What it could give:** unknown until counted. If the lock screen's clear is a `DontCare`, its frame would fall from 0.43 ms to about 0.1; in use, up to about 1.75 ms a command buffer if every clear were.
  - **A proposed hj-0018:** count the first-instance clears by origin (a `Clear` load, a `DontCare` given Metal's answer; attachments and pixels), shown in an `ACCEL?` row, and a device option of our port that gives a `DontCare` color load of a stored attachment a `Load`, set by the plug-in where Turnip renders to memory. Run 157 would compare with run 156: the woken lock screen and a use, the counts showing how many clears went, and the owner looking for stale pixels.
  - **The rest, for later:** the DDR vote in the boot chain (the clears and everything else bound by memory); 3D work (about 2.2 ms a command buffer in use: 8.4 M pixels, 46 draws); and commit to complete (7.1 ms against 4.3 ms of GPU time: about 2.9 ms of the host's scheduling and waits a command buffer).
- **hj-0018 built: a `DontCare` color load keeps its texels; the clears counted by origin** (owner: "Yes, build hj-0018", 2026-12-14; `local-changes/hj-0018-runtime-dont-care-keeps.patch`, 460 lines, on hj-0017; `local-changes/hj-0018-plugin-dont-care-keeps.patch`, 80 lines). Nothing on the phone yet.
  - **The rule** (`render_pass.rs`'s `keeps_dont_care`, applied as the pass's descriptor is laid out): on a device with the new option `DeviceOptions::dont_care_loads_keep` (off by default), a color attachment's `DontCare` load is taken as a `Load` when:
    - the pass stores the attachment (`Store`, `StoreAndMultisampleResolve`; an `Unknown` store is the encoder's to decide later, and is not taken);
    - its texture renders straight into its own image: not memoryless, not a two-plane YCbCr texture, not a buffer's bytes, not a shadow. So render targets in place over host pages are taken, and shadows keep the zero clear.
    - Depth and stencil are not touched.
  - **What it changes:** in sysmem Turnip records nothing for a `Load`, so each such pass loses a 2D-engine clear of its render area, the colour-cache clean and invalidate, and the wait for idle. The pass sees what the attachment held, as on a GPU that does not render in tiles. An attachment the encoder later renders through a stand-in (`attachment_stand_in.rs`) is copied in where it was cleared: right, but more work.
  - **The risk the owner took:** Metal leaves those texels undefined; Apple's GPUs zero the tiles a draw touches, and the runtime did the same by a clear (`clear_reach.rs`). If Core Animation relies on the zeroed tiles, stale pixels show where it blends into a pass's target without covering it first.
  - **The counts** (`WorkCounts`), once a pass, as its encoder ends:
    - `dont_care_colors_kept` and `dont_care_kept_pixels`: the attachments whose `DontCare` load was taken as a `Load`, and their passes' render areas (each layer's).
    - `dont_care_colors_cleared` and `dont_care_cleared_pixels`: a `DontCare` load given Metal's answer, a clear to zero, in a pass that draws or clears another attachment: over the render area, or the tiles its draws reach, each clipped to the render area.
  - **The plug-in** sets the option where it sets `in_place_render_targets` (Turnip's `TU_DEBUG` holds `sysmem`). The draw path words grow from 24 to 28. `ACCEL?`'s `DS` row gains `dk<attachments>/<pixels>M` (kept) and `dz<attachments>/<pixels>M` (cleared to zero), pixels in millions. They join that row because the kernel's table holds 48 rows and run 156 used all 48. `CT pc`/`pp` still count every first-instance clear, so `pc` less `dz` is the `Clear` loads' share.
  - **Host test** (`tools/host-tests/hj-0018-dont-care-keeps/`): the runtime's `render_pass` and `clear_reach` tests, 16 passed (2 new: which loads are kept; the reached tiles' pixels clipped to the render area; 1 widened: a descriptor without a texture keeps its `DontCare`). 9 mutants, each caught. The plug-in's 28 words agree across the header, the bridge and the `DS` row, which stays within 90 characters with its earlier counts at 3 digits and the new ones at 7. That check failed first with the pixels in thousands (119 characters), so they are in millions now.
  - **Plug-in 17:** `metal-kebab17`, on the runtime `m2v-hj0018`. Against build 16 only the plug-in's and the runtime archive's hashes differ; the same 3 warnings; imports 445 and C exports unchanged. 25,111,968 B, cdhash `9b77cd5c…`, SHA-256 `59f51e8f…`. Record `build-records/metal-build-17.json`.
  - **Owner module generation 17:** generation 16 rebuilt byte for byte first. 68,588 B, `c1355f8d…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner17.json`.
  - **Overlay generation 18:** only the plug-in changed. Files 42,390,627 B; manifest `889bb078…`, stage record `9d5de37b…`, blob 13,354,793 B (`d4f35963…`). On the phone `/private/preboot/.hios-gpu-18`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-18.json`.
  - **ADTs** (`build-records/adt-gpu-overlay18.json`): staging `c18a5c2f…`, normal (switch 2) `d1646c67…`, with `hios-gpu-level` = 6 `3dc94f76…`.
  - **Images** (kernel 127, owner module 17):
    - **157a, staging:** `out/kebab-p127g18stage.img` (`f3245813…`, 88,854,528 B). Records `payload-p127g18stage.json`, `boot-tail-p127g18stage.json`.
    - **157b, normal:** `out/kebab-p127g18l6.img` (`9df0a90d…`, 74,199,040 B): run 156b's image with the generation-18 ADT and owner module 17; the same kernel and arguments. Record `payload-p127g18l6.json`.
    - The kill switch: run 156's image `out/kebab-p127g17l6.img` (`DontCare` loads cleared), or run 155's `out/kebab-p127g16l6.img` (render targets as shadows).
  - **Run 157, to be asked:**
    - **157a:** stage, as run 156a.
    - **157b, normal:** the checks of rendering answered or recalled, Pointer passing as in run 156 (`TC rc`, `P0`). At the woken lock screen (the owner presses the power key) a photo, then `GPUPERF` armed, and `GPUPERF` and `ACCEL?` after 60 s. The owner uses the phone, then `GPUPERF` and `ACCEL?`.
    - **Compare with run 156c:** the woken lock-screen frame (0.43 ms of GPU time; about 0.1 if its clear was a `DontCare`), the first-instance clears per command buffer (`CT pc`/`pp`: 9.3 attachments, 6.04 M pixels in use), `DS dk`/`dz`, GPU busy and the 2D engine's time per command buffer.
    - **Watch for:** stale pixels, such as a layer's earlier content showing through, trails behind moving or fading layers, or wrong backgrounds. The kill switch above undoes it.
- **Run 157a** (owner: "Yes, run 157"; `out/kebab-p127g18stage.img`, `logs/p157a.log`): generation 18 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-18` (6 files, 42,390,627 bytes), `PASS (8 names listed)`, then the deliberate panic.
- **Run 157b: `DontCare` loads keep their texels, but nearly every clear left is a `Clear` load** (`out/kebab-p127g18l6.img`, kernel 127, generation 18, `logs/p157b.log`). Generation 18 mounted, sysmem. The three verdicts recalled (`rc0/0/0/0/3`), render targets in place. No fault, recovery or panic; all 35,879 submissions retired; mediaserverd aborted once, as in runs 149–156. Photo `captures/p157/lock-b.jpg`: right. The owner used the phone and saw nothing wrong.
  - **The counts (`DS dk`/`dz`):** 272 `DontCare` color loads kept before the wake (14 M pixels, about 51 k each: small layers), none at the woken lock screen, and 1,694 more in the use (53 M pixels, about 31 k each). None was cleared to zero anywhere (`dz0/0M`): every stored `DontCare` color load the passes made was kept.
  - **The woken lock screen** (two minutes after the owner's power key, 46.5 frames a second): 0.44 and 0.43 ms of GPU time a frame (156c: 0.43). Its clear is one full screen a frame (2.75–2.82 M pixels) from a `Clear` load, which hj-0018 leaves alone.
  - **Use** (210.8 s, 7,494 command buffers; 156c: 166.7 s, 5,849), per command buffer, with run 156c's in brackets:
    - GPU busy 3.95 ms (4.26); the 2D engine 2.03 ms (2.04); commit to complete 5.82 ms (7.13).
    - First-instance clears 8.55 attachments and 5.92 M pixels (9.31, 6.04).
    - Kept `DontCare` loads 0.23 attachments and 7.1 k pixels: about 0.1 % of the clears' pixels.
    - 3D 7.7 M pixels (8.4): a lighter use, which explains the lower GPU busy.
  - **What it means:** the clears left are Core Animation's own `Clear` loads, which Metal requires. Run 156's research guessed that some of the 6 M pixels were the runtime's answer to `DontCare` loads; the counts show almost none were. hj-0018 stays (nothing seen wrong, a few clears and drains fewer) but gives no measurable gain. The kill switch stays run 156's image `out/kebab-p127g17l6.img`.
- **Research: a DDR vote at boot (owner: "Yes, research it")** (0035, 0050, 0051, 0060 and 0069's patches, PLAN's run 52 and run 153b; nothing run on the phone).
  - **Why:** the clears left are bound by memory. At the woken lock screen the 2D engine writes about 19 GB/s, near the 21.6 GB/s that DDR gives at the 1,353 MHz it sits at with no vote. 0035's `MC0MAX` (2,092 MHz, peak about 33.5 GB/s, +55 %) was acknowledged on run 52, and the AOP moved DDR as computed. Since 0069 the GPU's serving core holds the RPMh lock for good, so run 153b's vote was refused. The vote must go out before the core takes the lock.
  - **Where it fits:** the `gpu-boot` thread (`KebabGpuBoot.h`). It waits until Wi-Fi's boot votes are over, runs the 21-step chain, then `KGBServe()` runs GPUMAP, GPUFENCE, GPUFAST and GPUSERVE, which takes the lock. While it runs, the console's GPU and RPMh commands are refused. So in `KGBServe()`, after its checks (chain passed, Wi-Fi's votes over, AGXAccelerator published) and before GPUMAP, nothing else uses the RPMh channel. One call of 0035's `kebab_rpmh_ddr_command()` sends the vote there, through the same gate (`kebab_vrm_write`, on in the current arguments), encoder, allow-list and one-shot slot as the console's `MC0MAX`.
  - **The GPU's checks allow it:** GPUPOWER's CX/MX vote checks TCS1 cmd0 for "the last command this owner sent (touch, Wi-Fi or DDR)" (0050's own comment): any exact table command whose one-shot bit is set, which 0035's votes are. Sent after the chain, the vote is not even seen there: the chain runs as proven, and GPUSERVE and the recovery read only the GPU's own RSC, not TCS1.
  - **The GPU's own vote does not get in the way:** the GMU votes `MC0` through the GPU's RSC at bandwidth level 3 (about 440 MHz), and the AOP takes the highest vote, so the CPU side's vote sets DDR.
  - **What it could give** (an estimate; the test measures it): if the 2D engine's clears follow DDR's peak, the woken lock-screen frame would fall from 0.43 ms to about 0.3, and in use the 2D engine's 2.0 ms a command buffer to about 1.4. Accesses through the L2 may also cost less (run 153b's question). If the clears do not speed up, the limit is elsewhere (the memory NoC's `SH0`, not voted; or the 2D engine itself).
  - **What it costs:** DDR stays at its top level for the rest of the boot. The lock keeps any later vote, `MC0BASE` included, from bringing it down. DDR never enters a low-power mode under our kernel anyway (run 51), but the higher clock draws more power and adds some heat. The thermal guard (0021) watches the CPUs only. A vote that fails is reported, and the GPU still serves. A send that leaves the channel stuck would stop GPUSERVE, so that boot would have no GPU; reflashing run 157's image puts it back.
  - **A proposed 0080** (a kernel change, so kernel 128; built as 0096, since 0080 was taken):
    - The ADT's `/chosen/hios-ddr-boot`: 1 sends `MC0MAX`, 2 `MC0BASE`, 0 or absent nothing (the default).
    - One line, `KEBAB GPUBOOT: ddr vote ...` with the send's result. `MC0?` (read-only) shows the slot used, and `DDR?` (read-only) shows the AOP's record of DDR leaving 1,353 MHz.
    - The host model of the `gpu-boot` thread checks that the vote goes out only with the property, only after a chain that passed and before GPUMAP, and that a failed vote does not stop serving.
    - The overlay stays generation 18 (no stage run). Two normal images on kernel 128 and owner module 17: the vote on (`hios-ddr-boot` 1) and off (0, the control).
  - **Run 158 would be:** each image booted, the woken lock screen measured for two minutes as in run 157 (the steady A/B), then a use, and `DDR?` and `MC0?` read. The first new kind of step is the vote at boot; the write itself is run 52's.
  - **Later, if it pays:** `MC0BASE` (1,555 MHz) for less power. Or votes that follow the GPU's work (the GMU's bandwidth table given DDR levels, as Android's KGSL does), so DDR rises only while the GPU runs.

- **0096 built (kernel 128): the DDR vote at boot** (owner: "Yes, build 0080"; that number was taken, so it is 0096). `local-changes/0096-kebab-ddr-boot.patch`, from `tools/patch-kebab-ddr-boot.py` over `KebabGpuBoot.h` as 0069 and 0092 left it.
  - **What it does:** `/chosen/hios-ddr-boot` 1 sends `MC0MAX`, 2 `MC0BASE`; 0, absent or any other value sends nothing. `KGBServe()` sends it once, after its checks and before GPUMAP, through 0035's `kebab_rpmh_ddr_command()`: the `kebab_vrm_write` gate, the allow-list, its one-shot slot and its own `KEBAB DDR VOTE:` lines. A new line, `KEBAB GPUBOOT: ddr vote MC0MAX; property=1 result=R us=N`, and the `KEBAB GPUSERVE: boot;` line ends with `ddr=PROPERTY/RESULT`. A failed vote never stops the serve steps.
  - **Found while building: GPUPOWER votes through the same TCS1.** Its CX/MX votes use TCS1 cmd0 (offsets 0xfb0–0xfdc: the TCS block at 0xd00, stride 0x2a0), then put back cmd0's message, address, data and control. No boot so far has sent one of our votes after GPUPOWER (in the logs, only run 153b's, refused at the lock before it read TCS1). This matters because the send's preflight marks the lock dead if TCS1's ENABLE, WAIT, trigger or cmd0's ISSUED/COMPL are set. A dead lock fails every later GPU access check (`kebab_rpmh_gpu_cp_fast_check_locked()`), so that boot would have no GPU. But GPUPOWER's own after-check passes only in exactly the state the preflight wants: cmd0's status 0, and every other one of TCS1's 676 words as it was before its votes (ENABLE and WAIT 0, the trigger clear, as our own sends leave them). It passed in every boot. `used_mask` (the vote adds `MC0MAX`'s bit) is read only by GPUPOWER's check, which since 0050 accepts more bits than it expects, and which has run by then.
  - **Host test** (`tools/host-tests/ddr-boot/`): `KGBDdrWhich()`, `KGBDdrBoot()`, `KGBServe()` and `KGBServeLine()` lifted from the patched header, with stub serve steps, properties and vote; 23 checks under AddressSanitizer and UBSan. 1 sends `MC0MAX` and 2 `MC0BASE`, once, before GPUMAP; 0, 3 and 0xffffffff nothing; nothing where the serve steps are skipped (a failed chain, Wi-Fi still voting, no AGXAccelerator, `hios-gpu-metal` not 1 or 2); a failed vote still serves; a failed step still stops. All 9 mutants caught. The tree's header is byte for byte the host-tested one (`f05e38b8…`).
  - **Build:** kernel 128 (`rebuild.sh 128`; `ATH11K_SYMBOLS=805`, prelink, loader and storage checks passed): `kernel.macho` `65d6738f…`, prelink `03b05b82…`, unmuted `5bae9e54…`.
  - **Images** (kernel 128, owner module 17, run 157's 604-byte arguments; generation 18 is already on Preboot, so no stage run; `build-records/payload-p128g18l6d1.json`, `payload-p128g18l6d0.json`, `adt-ddr-boot.json`). Run 157's normal tree with `hios-ddr-boot` added; the two trees differ in that one byte:
    - `out/kebab-p128g18l6d1.img` (`91ffc621…`, 74,199,040 B): `hios-ddr-boot` 1, the vote.
    - `out/kebab-p128g18l6d0.img` (`6ae6a98d…`, 74,199,040 B): `hios-ddr-boot` 0, the control.
  - **Run 158's plan (to be asked):** a console log as in run 157. The first new kind of step is sending the vote at boot; the write itself is run 52's.
    1. **158a, the control:** flash d0, boot. Expect `ddr=0/0` and no `ddr vote` line, the GPU serving as in run 157. The owner wakes the phone; two minutes of the woken lock screen with `GPUPERF` before and after, as in run 157b; `DDR?` and `MC0?` (read-only).
    2. **158b, the vote:** flash d1, boot. Expect `KEBAB DDR VOTE: send MC0MAX -> OK`, `ddr vote MC0MAX; property=1 result=0`, then GPUSERVE passing and `ddr=1/0`. The same two minutes, `DDR?` (the AOP's record of DDR leaving 1,353 MHz) and `MC0?`, then a use.
    3. **Compare** the 2D engine's and the GPU's busy time a frame between the two. Stop and report on a refused or failed vote, a GPU that does not serve (reflash d0 or run 157's image), a fault, recovery or panic.
- **Run 158a: the control** (owner: "Yes, run 158"; `out/kebab-p128g18l6d0.img`, kernel 128, `hios-ddr-boot` 0, `logs/p158a.log`). Generation 18 mounted, the GPU chain passed (21 steps), GPUSERVE serving, `ddr=0/0` and no `ddr vote` line. Render checks `rc0/0/0/0/3`, sysmem. No fault, recovery or panic; all 26,597 submissions retired. Photo `captures/p158/lock-a.jpg`: right.
  - **The woken lock screen** (two minutes after the owner's power key): 0.44 and 0.43 ms of GPU time a frame, as run 157b (0.44, 0.43). Kernel 128 without the vote behaves as kernel 127.
  - **`DDR?`:** only the boot's 275 ms at 1,555 MHz recorded, so DDR sat at 1,353 MHz. At idle the A77 copies 9,099 and reads 17,006 MB/s.
- **Run 158b: the DDR vote at boot works; it takes 13 % off the lock screen's GPU time, but the clears are not bound by memory** (`out/kebab-p128g18l6d1.img`, `hios-ddr-boot` 1, `logs/p158b.log`).
  - **The vote:** `KEBAB DDR VOTE: send MC0MAX -> OK, phase COMPLETE, CMD_STATUS 0x00010101`, `KEBAB GPUBOOT: ddr vote MC0MAX; property=1 result=0 us=877`. Then GPUSERVE passed (`ddr=1/0`): the chain's TCS1 state was clean, as 0096's build reasoned.
  - **DDR moved:** `DDR?` shows 1,353 MHz left once after 42,551 ms (the vote went out at about 42.9 s), and `MC0?` the slot used. At idle the A77 copies 12,534 and reads 21,238 MB/s, as run 52 at 2,092 MHz (12,634, 21,301). A first reading just after boot was low (13,446 read), the same noise run 52 saw.
  - **Otherwise as before:** render checks `rc0/0/0/0/3`, no fault, recovery or panic, all 37,167 submissions retired, mediaserverd aborted once (as in runs 149–157). Photo `captures/p158/lock-b.jpg`: right. The owner used the phone.
  - **The woken lock screen** (two minutes, against 158a's; the work is the same within 2 %, by the pixel, instruction and fetch counts):
    - GPU time a frame 0.37 and 0.38 ms (0.44, 0.43): −13 %.
    - The L2's read latency 204 cycles a miss (329): −38 %. TP stalled on the L2 −67 %, the L2's arbiter stalls −57 %, RB stalled on the CCU −57 %, shader waves −35 %, TP busy −25 %.
    - **The 2D engine did not speed up:** alive 0.58–0.59 ms a frame (0.59–0.60), −1.6 %, the same as its work. It writes about 8 pixels a GPU clock either way, so at the lock screen its clears run at its own rate (8 px × 4 B × 587 MHz ≈ 18.8 GB/s), not at DDR's. The research's "near DDR's 21.6 GB/s" was a coincidence.
  - **Use** (216.7 s, 8,394 command buffers; run 157b's in brackets, a different use): per command buffer GPU busy 3.72 ms (3.95) with 24 % more 3D pixels (9.53 M, 7.71); L2 latency 300 cycles a miss (417); the 2D engine 6.68 pixels a cycle (5.86), since copies read their sources; commit to complete 5.75 ms (5.82).
  - **What it means:** DDR's clock is a real but modest lever. It speeds memory reads (textures, copies' sources), not the clears, and it hardly moves commit to complete: most of a frame's 5.8 ms is not the GPU waiting on memory. The vote stays on for now (the phone runs on its cable; DDR at its top level costs power and some heat, not watched by the thermal guard). Kill switch: `out/kebab-p128g18l6d0.img`.
- **Research: what Android and Linux set up for this GPU that we do not** (the owner's idea, "Yes, research it"; nothing run on the phone). The owner asked whether testing on Android, which runs smoothly on this phone, would show the real issue.
  - **Why not boot Android itself:**
    - Android (Nameless AOSP 14) is still on slot A, but `userdata` is now the iOS APFS volume. Android must format it to boot, which wipes the iOS install.
    - It would not be the same test. Android's compositor hands most layers to the display hardware's overlay planes, so its GPU often does no composition, and it uses Qualcomm's own driver, not Turnip.
    - So its setup is read from its device tree (`work/kebab-android-boot_a.dtb`: 18 trees; this phone's is project 19805, kona v2.1, the one the live tree names) and from upstream Linux 7.0.14's `drm/msm` and `llcc-qcom.c` (the Wi-Fi work's tarball on the Mac, extracted read-only to `/tmp/kebab-lx-gpu`).
  - **DDR: done.** Android's bus table (`qcom,gpu-bus-table-ddr7`, 12 steps up to about 2,092 MHz) ties DDR to the GPU's clock. On speed bin 0, at 587 MHz it asks for the top step (case 11), at 525–441.6 MHz 1,555 MHz, at 305 MHz 440 MHz. 0096's boot vote now gives what Android gives at our 587 MHz.
  - **UBWC: already set up as Linux does; no cheap lever.**
    - Android's GPU node has `ubwc-mode` 4, `highest-bank-bit` 16 and `min-access-length` 32, and upstream's `sm8250_data` has UBWC 4.0, bank bit 16, swizzle levels 2 and 3, macrotile on.
    - Our start-up register table (`KebabA650CpRegisters.h`) writes the same: `RB_NC_MODE_CNTL` 0x816, `TPL1_NC_MODE_CNTL` 0x6, `SP_NC_MODE_CNTL` 0x26, `UCHE_MODE_CNTL` 0x00600000, all bank bit 16.
    - Turnip (`tu_image.cc`) compresses every optimal-tiled image it can, and metal2vulkan makes its own and private images optimal.
    - What stays uncompressed is Core Animation's IOSurfaces (the render targets in place and their clears). They must stay linear because the CPU and our display path read them. Android's buffers are compressed because its display engine reads UBWC.
  - **The system cache (LLCC): not on, and the strongest lever left.**
    - SM8250's LLCC (`cache-controller@9200000`, broadcast `0x9600000`; upstream's `sm8250_data`) has the GPU's own slices:
      - slice 12, 1 MB, with write caching (`LLCC_GPU`);
      - slice 11, 1 MB, for its page-table walks (`LLCC_GPUHTW`);
      - and the CPUs' slice 1, 3 MB, which Linux switches on at start-up (`activate_on_init`).
    - Nothing in our kernel touches the LLCC (no `llcc` anywhere in the tree) or the GPU's cache-ID register.
    - Linux's GPU driver (`a6xx_llc_activate()`) switches both GPU slices on and, since this GPU's SMMU is an MMU-500 (`qcom,qsmmu-v500`), writes the GPU's slice ID into `GBIF_SCACHE_CNTL1` (bits 0–24, five 5-bit fields); the boot firmware programs the walker's. It also makes the GPU's page-table walks outer write-back (`IO_PGTABLE_QUIRK_ARM_OUTER_WBWA`) so they can hit the cache. Ours are non-cacheable (bank 1's TCR `0x00802020`, run 153's research), so every GPU TLB miss walks DDR, over 4 KiB pages (2,744 for a full-screen surface).
    - **Why it should matter:** run 158 showed the GPU waits on memory latency. 38 % less latency took 13 % off the lock screen's GPU time and two thirds off the stalls on memory. An on-chip cache cuts latency for whatever it holds: walks, layers and atlases re-read within a frame, and the next pass's reads of what the last one wrote, if they fit in 1 MB. Full-screen surfaces (11 MB) stream past it, so the clears would not gain. How much the rest gains is not known until measured.
    - **Unknown, and read first:** whether the boot firmware (XBL, or the UEFI before our kernel) left any slice on, and whether the CPUs have their 3 MB slice. If not, the CPU side (Core Animation's commits) misses it too.
  - **The GPU's clock:** we run 587 MHz, speed bin 0's top. Bin 1 adds 670 MHz (+14 %), and the phone's bin fuse (QFPROM `0x19b`, bits 5–7) has never been read. Since the GPU waits on memory, a faster clock would give less than 14 %. Android also enables ACD on every level, which is about voltage margins, not speed.
  - **Bigger GPU pages:** Android's KGSL takes GPU memory from 64 KiB and 1 MiB page pools, and we map 4 KiB pages. Fewer pages mean fewer walks, but iOS's IOSurfaces are scattered 16 KiB pages anyway. Later, and less if the walks are cached.
  - **Not the GPU at all:** in run 158b's use, commit to complete was 5.75 ms against 3.72 ms of GPU time a command buffer. About 2 ms is outside the GPU (Turnip's Darwin backend waits on the CPU before each submission; the flushes; run 120's research). Android's driver does not tell us anything about that.
  - **Proposed next, in two asks:**
    1. **Read-only first (a kernel change, kernel 129):**
       - `LLCC?`: each slice's status (`LLCC_TRP_STATUSn`) and configuration (`LLCC_TRP_ATTR0/1_CFGn`) through the cache controller's registers; nothing written.
       - The speed-bin fuse's 3 bits, and nothing else from QFPROM.
       - `GBIF_SCACHE_CNTL1` read by the serving core with its report.
       - Reads of two blocks not read before, so they are asked.
    2. **Then, if the slices are off:** switching on the GPU's two slices and writing its slice ID, as Linux does. These are new kinds of hardware writes to a cache the whole chip shares, so they are asked separately with the exact writes. A mistake would most likely hang or panic that boot; reflashing an earlier image recovers it.
- **0097 built (kernel 129): `LLCC?`, the system cache and the speed bin, read-only** (owner: "Yes, build it"). `local-changes/0097-kebab-llcc-report.patch`: `tools/kebab_llcc.c` added as `osfmk/kern/kebab_llcc.c` by `tools/patch-kebab-llcc-report.py`, console 132.
  - **What it reads** (only when sent; nothing written, no lock taken, as `DDR?` and `UFS?`):
    - The cache's version (broadcast `0x09600000` + 0x30000) and bank count (bank 0 `0x09200000` + 0x3000c, bits 31:28).
    - For each of the 16 slices in Linux's `sm8250_data`, through the broadcast block as Linux's activation reads them: status (`4 + n × 4 KiB`: bit 0 active, bit 1 deactivated) and the two slice-table words (`0x21000 + 8n`: ways; `+4`: mode, fixed size, priority, capacity in lines a bank). Printed with Linux's size for each.
    - The GPU's speed bin: one word of QFPROM's corrected block (`0x00784000` + 0x198); only byte 0x19b's bits 7:5 are printed, with Android's top clock for that bin (0: 587 MHz; 1 and 2: 670; 3: 525). **If it reads 3, we have been running the GPU above its bin** (587 against 525 MHz).
    - Every read is one 32-bit load, of an aligned offset inside its mapping (`kl_offset_ok()`); others are refused and counted.
    - Left out of the research's list: the GPU's `GBIF_SCACHE_CNTL1`. Nothing of ours writes it, it matters only once slices are on, and reading it while the core serves would mean a GPU access.
  - **Risk:** the cache controller and QFPROM have not been read before. Linux reads the same status, version and bank words, and its fuse driver reads QFPROM's corrected block. If a read aborts, that is a panic, recovered through `FASTBOOT` as in run 50.
  - **Host test** (`tools/host-tests/llcc-report/`): `kl_report()` on a fake register file, 20 checks under AddressSanitizer and UBSan: exactly the expected reads, all inside the guard; the decoding; the bin and its table; the fuse word never printed; the guard's edges. All 12 mutants caught. The tree's file is the host-tested one.
  - **Build:** kernel 129 (`rebuild.sh 129`; `ATH11K_SYMBOLS=805`, prelink, loader and storage checks passed; no warning at a line of `kebab_llcc.c`): `kernel.macho` `29b24462…`, prelink `6a5d75b8…`, unmuted `9b681b91…`.
  - **Image:** `out/kebab-p129g18l6d1.img` (`eaffe5cc…`, 74,199,040 B): run 158b's (the vote on, owner module 17, the same arguments) with kernel 129 (`build-records/payload-p129g18l6d1.json`).
  - **Run 159's plan (to be asked):** flash it, boot, check that the vote and GPUSERVE pass as in 158b, then send `LLCC?` once. Nothing else is needed from the owner.
- **Run 159: the system cache is entirely off, and the speed bin is 0 (587 MHz, the clock we run)** (owner: "Yes, run 159"; `out/kebab-p129g18l6d1.img`, kernel 129, `logs/p159.log`).
  - **Boot as in 158b:** the vote at boot (`result=0`, 880 µs), generation 18 mounted, the GPU chain passed (21 steps), GPUSERVE serving with `ddr=1/0`, render checks `rc0/0/0/0/3`. No fault, recovery or panic.
  - **`LLCC?`, sent once:** no reads refused, no abort.
    - Version `0x02000000` (2.0.0.0, the `qcom,llcc-v2` of Android's tree), 4 banks (`status0 0x404004c1`).
    - **All 16 slices: status `0x2` (deactivated), both slice-table words 0.** No slice has been programmed or switched on: not the GPU's (12), not its page-table walks' (11), not even the CPUs' (1), which Linux switches on at start. Nothing on this phone uses the 3 MiB system cache. The boot firmware leaves it to the kernel; Linux's `llcc-qcom.c` programs every slice's table entry at probe.
  - **Speed bin 0:** Android's table for it tops at 587 MHz, the clock we already run. 670 MHz is for bins 1 and 2 only, so there is no clock left to gain, and we have not been running the GPU above its bin.
  - **So:** of the levers the Android/Linux research found, only the system cache is left. Switching slices on is a new kind of hardware write: the cache controller's slice table and activation registers, and on the GPU side `GBIF_SCACHE_CNTL1` (the GPU's slice IDs). To be researched exactly as Linux does it for SM8250 (`sm8250_data`'s values, the order, what v2.0 needs beyond v1), then asked.
- **Research: switching on the GPU's system-cache slices, as Android does on this phone** (owner: "Yes, research it"). Sources:
  - Android's own kernel for this phone, read online and not saved: LineageOS `android_kernel_oneplus_sm8250`, branch `lineage-21`. Files: `llcc-kona.c`, `llcc-slice.c`, `adreno_a6xx.c`, `adreno_llc.h`, `adreno.c`, `kgsl_iommu.c`, `arm-smmu.c`, `io-pgtable-arm.c`, `io-pgtable.h`, `iommu.h`, `a6xx_reg.h`.
  - Upstream Linux 7.0.14: `llcc-qcom.c` and `a6xx_gpu.c`.
  - Android's device tree: `dt00`.
  - **The cache (Android's `llcc-kona.c` table = upstream's `sm8250_data`):**
    - Android's tree has `qcom,llcc-v2` and `cap-based-alloc-and-pwr-collapse`. With 4 banks, a slice's capacity in ATTR1 is KiB × 1024 / 4 / 64 lines.
    - GPU slice 12: ATTR1 `0x10000010` (4,096 lines a bank, priority 1, not fixed size), ATTR0 `0x0fff0000` (bonus ways 0xfff). Write-SCID on and retained on power collapse.
    - GPU page-table-walk slice 11: ATTR1 `0x10000018` (fixed size), ATTR0 `0x0fff0000`; retained.
    - Android also switches on three slices at boot: CPUSS 1 (3 MiB: ATTR1 `0x30000018`), MMUHWT 13 and WRCACHE 31.
  - **Android's write order** (all through the broadcast block):
    1. For each slice: ATTR1 (`0x21004 + 8n`), then ATTR0 (`0x21000 + 8n`).
    2. Global registers: `WRSC_EN` (0x21f20) gets bit 12 set. `SCID_DIS_CAP_ALLOC` (0x21f00) gets 0 bits. `PCB_ACT` (0x21f04) gets the retain bits.
    3. To activate a slice: `ACT_CTRLn` (`n × 4 KiB`) 3, then 2, then poll `STATUSn` until bit 1 (deactivated) clears, for at most 100 µs. Deactivate is 5, then 4, polling bit 0.
  - **The GPU's side** (this GPU's SMMU is `qcom,qsmmu-v500`, so Android takes its MMU-500 path):
    - Each time the GPU starts, after `a6xx_start` and before its interrupts and ring buffer, Android activates both slices and writes the GPU slice's ID into `GBIF_SCACHE_CNTL1` (0x3c02). It does a read-modify-write of bits 24:0, five 5-bit fields of 12: `0x00c6318c`.
    - The walker's slice ID comes from a NoC override that the boot firmware (XBL) sets. There is no GPU-side cacheability override on this path; Android's comment says attributes are "used as configured through SMMU pagetable entries".
    - `adreno_stop` deactivates both slices.
  - **What makes the cache take GPU data: the page tables.** Android sets the GPU domains' `LLC_NWA` attribute. With it:
    - Every GPU mapping's leaf gets AttrIndx 4: MAIR1's `0xe4`, outer write-back without write-allocate, inner non-cacheable. Leaf shareability is outer (SH 2).
    - The walker's TCR gets SH0 non-shareable, IRGN0 non-cacheable, ORGN0 write-back. The comment in `io-pgtable.h` explains SH0: page tables "cached in a system cache" need non-shareable on this SMMU.
    - Upstream Linux does only the walker part (the outer-WBWA quirk); its data leaves stay non-cacheable.
  - **Ours today:** GPU SMMU bank 1 has TCR `0x00802020` (walks non-cacheable, outer shareable), MAIR0 `0x44`/`0xff44`, MAIR1 0. Every leaf comes from `KGAttrs()`: AttrIndx 0 (`0x44`, non-cacheable), SH inner. 0092's coherent imports use AttrIndx 1 (`0xff`). ACTLR is already Android's `0x32b`. The GPU start table (`KCPHwPostClock`, run on every start, recover and cycle) writes GBIF's `0x3c03`–`0x3c06` but never `0x3c02`. Nothing writes the cache controller.
  - **Coherence:** the system cache sits on the memory side; every master's DDR traffic passes through it. So outer-cacheable GPU leaves leave the CPU's cache maintenance as it is, and the display and DMA still see the same data. Android runs every GPU buffer this way, the display's included.
  - **What it may give:**
    - The surfaces are about 10 MiB each, much larger than the 1 MiB data slice, and `0xe4` does not allocate on writes. So the clears and copies themselves gain little.
    - The likely gain is the page-table walks. We map 4 KiB pages, so a full-screen surface needs about 2,500 walks, each now going to DDR (run 158: an L2 miss costs 204–300 cycles). Slice 11 keeps the tables in the system cache.
    - The CPUs' slice (1, 3 MiB) could help the CPU-side commit time (about 2 ms a frame outside the GPU).
    - It is measurable with the GPU's counters, as in runs 157 and 158.
- **Proposed 0098 (to be asked): the system cache for the GPU, behind `/chosen/hios-llcc`.**
  - **0:** nothing written (the image as now).
  - **1:** the GPU's two slices, in four parts:
    1. In the boot chain, before the GPU starts (where 0096's vote is), read and print the three global registers and slices 11 and 12's status and table words.
    2. Program slices 11 and 12 as Android does. Set `WRSC_EN` bit 12 and `PCB_ACT` bits 11 and 12, and clear their `SCID_DIS_CAP_ALLOC` bits, each as a read-modify-write. Activate both, with the 100 µs poll. Read everything back.
    3. On every GPU start, recover and cycle: a read-modify-write of `GBIF_SCACHE_CNTL1` bits 24:0 to `0x00c6318c`, read back.
    4. In SMMU bank 1: MAIR1 `0xe4`; TCR `0x00800c20` (SH0 non-shareable, ORGN0 write-back). Non-coherent leaves become AttrIndx 4 with SH outer. Coherent imports stay at AttrIndx 1.
  - **2:** level 1, plus Android's boot-time slices (1, 13, 31), programmed and activated the same way.
  - The slices stay on for the whole boot, because the GPU core holds for good. Nothing about the cache outlives a reboot.
  - **New kinds of hardware writes:** the cache controller's slice table, global and activation registers (a system block every master uses); GPU register `0x3c02`; new values in bank 1's MAIR1 and TCR; a new leaf memory type.
  - **Failure modes:**
    - An activation that does not finish within 100 µs: reported, and the GPU's part is skipped.
    - Wrong attributes: GPU faults or wrong pixels, which the render checks and the overlay catch.
    - A hung memory system: a panic or a watchdog reset, then a reboot.
    - Each failure is recovered by `FASTBOOT` or a reboot, and `out/kebab-p129g18l6d1.img` stays as the fallback.
  - **Runs:** a host test as for 0096 and 0097; one kernel; three ADTs (0, 1, 2); each run asked for. Measured as in run 158: the woken lock screen (`GPUPERF`), a use, `LLCC?` after it.
- **0098 built: the system cache for the GPU, at boot, behind `/chosen/hios-llcc`** (owner: "Yes, build 0098"; `tools/kebab_llcc_boot.c`, `tools/patch-kebab-llcc-gpu.py`, `local-changes/0098-kebab-llcc-gpu.patch`).
  - **The cache controller** (`kebab_llcc_boot()`, on the `gpu-boot` thread before the GPU chain, so before GPUVM and GPUCP; once a boot):
    - First it checks that the cache is as run 159 read it: version `0x02000000`, 4 banks, and each of the level's slices deactivated (status `0x2`) with both table words 0. Anything else and it writes nothing.
    - Then Android's order, through the broadcast block: each slice's ATTR1 and ATTR0 (the values in the research), each read back; `SCID_DIS_CAP_ALLOC`, `PCB_ACT` and `WRSC_EN` as read-modify-writes of the level's own bits only, read back; then each slice's activation (3, then 2), polling its status until bit 1 clears, 100 polls of 1 µs at most.
    - Level 1: slices 11 and 12. Level 2: also 1, 13 and 31. Any other value: nothing.
    - Every store goes through `kb_write_ok()`: only broadcast-block offsets; only the level's table words with exactly their values, the three global words, and 3 or 2 to the level's slices' activation registers. Anything else is refused and counted, not written. Reads are single 32-bit loads inside the two mappings.
    - The slices are never deactivated (the GPU core holds for good). Nothing about the cache outlives a reboot.
  - **The GPU's side**, only if the cache part passed with nothing refused (`kebab_llcc_gpu_level`):
    - **GPUVM:** SMMU bank 1's MAIR0 index 0 becomes `0xe4` (outer write-back without write-allocate, inner non-cacheable) and its TCR `0x00800c20` (walks non-shareable, inner non-cacheable, outer write-back), where they were `0x44` and `0x00802020`. Both are read back.
    - **GPUCP:** at the first CP start, after the hardware table and before the SQE and ring, `GBIF_SCACHE_CNTL1` (0x3c02) gets bits 24:0 = `0x00c6318c` (slice 12 in all five fields), its other bits kept, read back. The native adapter's exact store sequence gains that one store (149 in all), and 0x3c02 joins its read list.
    - Logs: `KEBAB LLCC BOOT:` lines (before, each slice, after); `KEBAB GPUCP: system cache; GBIF_SCACHE_CNTL1 … before, slice IDs …`; the GPUSERVE boot line ends `llcc=<property>/<GPU level>`.
  - **Two changes from the proposal**, both found while reading the code:
    - **The leaves keep AttrIndx 0; bank 1's index 0 changes instead.** `KGAttrs()` makes the leaves for bank 0 (the first attach, the GMU) too, so a new leaf index would change bank 0's mappings as well. With index 0 changed in bank 1 only, every GPU-VM leaf except 0092's coherent imports (index 1, `0xff`, unchanged) becomes `0xe4`, as Android's do. The leaves stay inner-shareable where Android's are outer-shareable. Both are inner non-cacheable and the system cache sits on the memory side, so this should not matter; if it does, the render checks and the overlay show it.
    - **0x3c02 is written at boot only, not on a GPU cycle or recovery.** The cycle path's register table is pinned by a size check and is not changed here. After a `GPUCYCLE` or a recovery, the GPU's data goes without its slice ID until the next boot. The slices stay on, and the walks keep slice 11, whose ID comes from the boot firmware.
  - **Host test** (`tools/host-tests/llcc-gpu/`), under AddressSanitizer and UBSan:
    - `kb_setup()` on a model of the cache controller, 37 checks: the exact words and their order at levels 1 and 2; others' global bits kept; no write at all for a cache of another version or bank count, a slice not as the boot left it, or level 0 or 3; a word that does not stick or an activation that never finishes stops it before any further activation; an activation that clears bit 1 without setting bit 0 counts as done, as Android's poll does; the lines.
    - The patched CP start run on a model GPU, 9 checks, where every store must be the one the adapter's patched `KCPNativeExpectedWrite()` expects next. Off: the same 148 stores as the unpatched adapter. On: 149, the extra one being 0x3c02 just after the hardware table. A value that does not stick stops it.
    - All 18 mutants caught. The tree's files are the host-tested ones.
  - **Build:** kernel 130 (`rebuild.sh 130`; `ATH11K_SYMBOLS=805`, prelink, loader and storage checks passed; no warning at a line of the files 0098 touches): `kernel.macho` `381c7fd8…`, prelink `fa313340…`, unmuted `5968123b…`.
  - **Images** (run 158b's: the DDR vote on, owner module 17, the same 604-byte arguments; kernel 130; `build-records/payload-p130g18l6d1c{0,1,2}.json`, trees in `build-records/adt-llcc.json`), 74,199,040 B each:
    - `out/kebab-p130g18l6d1c0.img` (`9baf7c02…`): `hios-llcc` 0, the control.
    - `out/kebab-p130g18l6d1c1.img` (`95b3f2d6…`): 1, the GPU's slices and its side.
    - `out/kebab-p130g18l6d1c2.img` (`a60a4cb9…`): 2, also slices 1, 13 and 31.
  - **New kinds of hardware writes:** the cache controller's slice table, global and activation registers; GPU register 0x3c02; new values in bank 1's MAIR0 and TCR.
  - **Run 160's plan (to be asked):** three boots, in order c0, c1, c2, each flashed to `boot_b`.
    - Each: check the `LLCC BOOT`, `GPUCP` and GPUSERVE lines and the render checks; `LLCC?` once (the slices on, or still off at c0); the woken lock screen's `GPUPERF` two minutes after the power key, as in run 158; a use, from the owner.
    - c2 only if c1 ran cleanly.
    - Stop on any GPU fault, wrong pixels or a hang. Fallback: `out/kebab-p129g18l6d1.img` (run 159's).
- **Run 160: the system cache works; it takes 9 % off the lock screen's GPU time, but the owner's uses show no gain** (owner: "Yes, run 160"; kernel 130; `logs/p160a.log`, `logs/p160b.log`, `logs/p160c.log`; photos `captures/p160/`).
  - **All three ran cleanly:** generation 18 mounted, the GPU chain passed (21 steps), the vote at boot sent, render checks `rc0/0/0/0/3`, no fault, recovery or panic, every submission retired (160a 39,128, 160b 46,519, 160c 39,770), mediaserverd aborted once each (as in runs 149–159). The photos are right. The owner saw no wrong pixels.
  - **160a, level 0** (`out/kebab-p130g18l6d1c0.img`): `llcc=0/0`, no cache line, the CP start's 148 stores as before, MAIR0 `0xff44`. `LLCC?`: all 16 slices still off. As run 158b.
  - **160b, level 1** (`…c1.img`):
    - `KEBAB LLCC BOOT`: slices 11 and 12 from `0x2` to `0x1` with no poll needed; the table words read back as Android's.
    - **The global words were not 0:** `SCID_DIS_CAP_ALLOC` `0xffffffff`, `PCB_ACT` `0xffffdfff`, `WRSC_EN` `0x1800` before (run 159 did not read them; these look like reset values). After, as Android's per-slice updates leave them: `0xffffe7ff`, `0xffffdfff`, `0x1000`. `WRSC_EN` bit 11 was cleared, since slice 11 does not write-SCID; Android's update does the same.
    - `GBIF_SCACHE_CNTL1` `0x0` before, `0x00c6318c` written and read back. The coherent probe passed with MAIR0 `0xffe4`. GPUSERVE `llcc=1/1`.
    - `LLCC?` after the use: slices 11 and 12 active with their table entries. Their status words' bits 31:16 are no longer 0 (`0x09ff`, `0x26ff`; later reads differ). Linux does not read those bits; recorded raw.
  - **160c, level 2** (`…c2.img`): also slices 1, 13 and 31, each active with no poll; after, `0x7fffc7fd`, `0x7fffdfff`, `0x1000`, as computed. GPUSERVE `llcc=2/2`. `LLCC?` after the use: 5 of 16 active, the CPUs' and the walkers' (13) slices with non-zero upper status bits too.
  - **The woken lock screen** (two minutes after the owner's power key; the same work in every window within 2 %, by the 3D and texture pixel counts, except 160b's second window, which drew 44 % more 3D pixels and is left out):

    | | L0 (160a) | L1 (160b) | L2 (160c) |
    |---|---|---|---|
    | GPU time a command buffer | 0.38, 0.38 ms | 0.35 ms | 0.35, 0.35 ms |
    | GPU busy cycles | 225 k, 223 k | 204 k | 204 k, 203 k |
    | L2 latency a miss | 207, 206 cycles | 77 | 95, 83 |
    | TP stalled on the L2 | 42 k, 41 k | 5.3 k | 5.7 k, 4.9 k |
    | L2 arbiter stalls | 30 k, 30 k | 7.1 k | 6.5 k, 6.5 k |
    | commit to complete | 1.62, 1.47 ms | 1.26 ms | 1.11, 1.31 ms |

    - So the GPU's misses at the lock screen mostly hit the system cache: −60 % in latency, −9 % in GPU cycles, about −20 % in commit to complete. The 2D engine's time did not move (`rb.alive2d` 348–352 k cycles in every window), so its clears stay the floor.
    - Level 2 adds nothing measurable here over level 1.
  - **The owner's uses** (one each, different and uncontrolled; 350, 494 and 293 s):
    - Per command buffer: GPU busy 2.89, 1.87 and 3.06 ms with 7.16, 4.53 and 7.45 M 3D pixels; commit to complete 4.61, 3.42 and 4.66 ms. The part outside the GPU (commit to complete minus the GPU's span) is 1.72, 1.55 and 1.60 ms: the same.
    - Per unit of work no gain shows: GPU busy a 3D pixel 0.237, 0.243, 0.241 cycles; a texture pixel 0.467, 0.406, 0.448. L2 latency a miss went 271, 306, 344 cycles, and TP's stalls on the L2 a texture pixel 0.151, 0.191, 0.249, the opposite of the lock screen. The uses' mixes differ (the L2's reads a command buffer 0.61, 0.45, 0.79 M), and runs 157b and 158b's uses had 417 and 300, so this may be the mix; it may also be that a 1 MiB slice cannot hold a use's 10 MiB surfaces, and a miss in the cache costs a lookup on the way to DDR. A controlled, repeatable workload would tell them apart; the uses cannot.
    - The owner: at level 0 "some pages definitely load faster" (level 0 is run 159's setup, so that is not the cache); at level 1 "the wallpaper selection page loads faster for sure, but the rest of the system feels just like the control run".
  - **So:** the cache is on and safe at both levels, and it speeds what fits in it (the lock screen). It is not the lever for the uses' GPU time. The phone is left on level 2 (`out/kebab-p130g18l6d1c2.img`).
  - **Decision** (owner: "Keep level 2"): later images build on level 2 (`hios-llcc` 2, Android's own set of slices) with the DDR vote on, i.e. on `work/payload/kernel.macho-gpu-overlay18-metal2-level6-ddr1-llcc2.adt`. Kill switch: level 0's tree, or run 159's image.
- **Research: where a frame's time goes on its way to the screen** (owner: "Yes, research it"; read-only: the display driver's source, the plug-in's source, run 160's logs, and one `FBCHECK` on 160c's boot).
  - **What the owner feels:** in run 160's uses, frames that change at least a quarter of the panel came every 21–27 ms (median of the 2 s windows), the slow ones (95th percentile) every 53–76 ms, and 9–16 % of gaps were over 50 ms: about 37–47 frames a second with visible stutter. The GPU was busy 7–13 % of the time. So the GPU is no longer what sets the frame rate.
  - **The display path** (`KebabFramebuffer.cpp`):
    - A 60 Hz tick (`vsyncFired`: a 16.67 ms timer, or the display's ping-pong-done interrupt when one is seen; presents never exceeded 60 a second) tells Core Animation of the vsync, then copies every queued swap to the panel and completes them.
    - Before each copy it waits for the GPU to finish the surface (`kebab_gpu_surface_ready`) and puts it in the CPU's view. `GPUSURF`: only about 10 % of presents had to wait (2,000 of 18,934 calls on 160c), at most 26 ms; the cache flush averages 0.6 ms.
    - The copy is the CPU's: a table-mapped scale to 1080×2400, one 32-bit load and store a pixel, only the changed region. In the uses its median window averaged 3.8 ms (160b's mostly small changes 0.5 ms), at most 32–66 ms.
    - **Core Animation does not block on it.** `FBCHECK` (160c, whole boot): `SwapWait` returned at once 36,101 times and waited 7 times; 7,506 no-block calls were told "busy" (the buffer still queued for the next tick). 1,190 swaps were queued behind another (at most 3), none lost.
  - **The plug-in's CPU time** (`ACCEL?` rows 12–18, per command buffer in the uses; `NativeBridgeMetalFrontend.mm` times the Metal calls with wall clocks):

    | ms a command buffer | 160a | 160b | 160c |
    |---|---|---|---|
    | draws | 43 | 27 | 36 |
    | in the draw calls (`nmb_render_draw`: metal2vulkan and Turnip's recording) | 5.0 | 3.5 | 3.9 |
    | the same, per draw | 117 µs | 128 µs | 109 µs |
    | encoder end, pass, commit | 2.1 | 1.5 | 1.6 |
    | waiting for scheduling | 0.8 | 0.8 | 0.7 |
    | GPU, commit to complete | 4.6 | 3.4 | 4.7 |

    - At the lock screen the draws cost 139–171 µs each (9–11 a command buffer).
    - So encoding a frame costs the CPU 5–7 ms in our plug-in alone, more than the GPU's work, before Core Animation's own work (not timed). With the GPU's 3.4–4.7 ms after it, a frame needs about 9–12 ms plus Core Animation's own before the next tick; many miss it and wait a whole tick more, which is the 21–27 ms median and the 50 ms gaps.
    - The wall clock includes waits: the slowest single draw took 23 ms. How much of the 110–130 µs is the CPU working, and in which functions, is not known.
  - **The CPUs:**
    - In the uses the A77s averaged 1.2–1.9 GHz in the busy 30 s windows (at the top 25–60 % and 8–42 % of the time, the governor changing them 200–300 times a window) and sat at 710/844 MHz in quiet ones.
    - The touch boost (0036) is off at boot, and the scheduler still fills the A55s first (`lsb_first`; the A77 preference, 0033, is off).
    - Both were tried in runs 49 and 53, when the CPU drew every frame (about 70 ms a frame): 6–12 % more frames, too little to feel, so they were left off "to be tried again once frames are much cheaper". Frames are now about three times cheaper, and the CPU's share is the plug-in's encoding.
    - Both switch at run time from the console (`BOOSTON`/`BOOSTOFF`, `SCHEDA77`/`SCHEDALL`/`SCHEDOFF`, `BOOST?`, `SCHED?`): no build and no flash.
  - **The plug-in already has a sampler for this:** `NativeMetalCpuProfile.h` (from AdrenoMetal, diagnostic builds only, `HOUJI_GPU_CPU_PROFILE=1`). It samples the render thread every 10 ms for 90 s: the phase (draw, pass, end, commit, wait), whether the thread was running or waiting, and its program counter and six frames, into `cpu-profile.log` in the plug-in's cache directory. Never used here.
  - **Proposals, in order (each to be asked):**
    1. **Run 161, no build:** on the running image (level 2), the boost and the A77 preference (mode 1) off and on, by console, each for the same 15 s home-page swipe as runs 49 and 53, twice, alternating. Measured by `FB PACE` (the gaps), `ACCEL?` (the cost of a draw) and `GPUPERF`. Then left on or off by the result.
    2. **A diagnostic plug-in build with the sampler** (a new overlay generation), to find what a draw spends its 110–130 µs on. A fix in metal2vulkan or Turnip follows from what it shows.
    3. **Later:** the display's copy on the GPU, or the display's own vsync, once the tick itself is what frames miss.
- **Run 161: the touch boost and the A77 preference, again, now that frames are cheap: 20 % more frames while swiping, every tick at the median, but not felt** (owner: "Yes, run 161"; no build, no flash: 160c's boot, level 2, by console; `logs/p160c.log` from line 35156; script `run161.sh` in the session's scratch).
  - **The test:** one continuous home-page swipe by the owner, about 80 s from the first swipe; the script switched both off, on, off, on (`BOOSTOFF`+`SCHEDOFF`, `BOOSTON`+`SCHEDA77`, mode 1: priority 46 and up, which holds backboardd's busy threads at 54–55), 20 s each, blind to the owner. Marks (`GPUPERF`, `ACCEL?`) at each switch.
  - **Result** (medians of the 2 s windows; 9–10 windows a segment):

    | | off (1st) | on (2nd) | off (3rd) | on (4th) |
    |---|---|---|---|---|
    | big frames a 2 s window | 79–87 | 97–112 | 77–89 | 90–105 |
    | gap between big frames, p50 | 19 ms | 16 ms | 20 ms | 16 ms |
    | gap p95 | 48 ms | 39 ms | 44 ms | 41 ms |
    | gaps over 50 ms | 39 of 837 | 30 of 1,031 | 33 of 829 | 34 of 890 |
    | CPU clocks (A55/A77/prime, median window) | 1804/2419/844 | 1804/2419/2841 | 1804/1420/844 | 1804/2419/2841 |
    | draws a command buffer | 89 | 99 | 98 | 99 |
    | plug-in CPU a draw | 86 µs | 59 µs | 78 µs | 59 µs |
    | encoding a command buffer (draws, end, pass, commit) | 9.6 ms | 7.3 ms | 9.6 ms | 7.2 ms |
    | GPU, commit to complete | 5.4 ms | 5.7 ms | 5.8 ms | 5.7 ms |

    - With both on, the median big frame came at every 60 Hz tick in all 19 windows. The draw's cost fell by about a quarter, as the clocks rose (the prime core from 844 to 2,841 MHz).
    - The long stalls did not go: a gap over 100 ms appeared in most windows either way (up to 204 ms). Something besides the frame's own work causes them; not yet known.
    - 2 boosts held the top for 40.3 s in all. Hottest sensor 56.1 °C; no fault, recovery or panic. Both switches are off again.
  - **The owner:** "I can't tell much of a difference" (watching less closely later in the test).
  - **What it means:** while swiping, a command buffer has 90–100 draws, so even at 59 µs a draw the plug-in's encoding takes 7 ms of a 16.7 ms tick, more than the GPU. The clocks help in proportion; the draw path's own cost is the lever. The 100–200 ms stalls are a separate problem.
  - **Decision** (owner: "Keep them on"): later images boot with both on. The base image is now `out/kebab-p130g18l6d1c2b.img` (`d2aadc8e…`, 74,199,040 B; `build-records/payload-p130g18l6d1c2b.json`): 160c's (kernel 130, level 2, the DDR vote, owner module 17, the same 604-byte arguments) with `/chosen/hios-touch-boost` 1 and `/chosen/hios-sched-a77` 1 added to its tree (`kernel.macho-gpu-overlay18-metal2-level6-ddr1-llcc2-boost.adt`, `0de1c6c4…`, `build-records/adt-llcc2-boost.json`). Not flashed yet; the phone runs 160c with both off. Kill switch: `BOOSTOFF` and `SCHEDOFF` on the console, or 160c's image.
- **Plan: where a draw's time goes, by the plug-in's own CPU sampler** (owner: "Yes, plan it"; read-only so far).
  - **The sampler as it is** (`NativeMetalCpuProfile.h`, compiled in only by `build-metal.py --gpu-cpu-profile`, which also asks for `--gpu-stage-trace`; that trace also needs `HOUJI_GPU_TRACE=1` at run time, which nothing sets, so it stays off):
    - In backboardd only, it takes the first thread named `com.apple.coreanimation…` that opens a command buffer. Every 10 ms a thread of its own suspends it, reads its state (running or waiting), its program counter, return address and six frames up the frame-pointer chain, and resumes it. Each sample carries the phase the plug-in was in (gap, encoding, pass, draw, end, bind, commit, wait).
    - It writes them to `cpu-profile.log` in the plug-in's cache directory: tab-separated lines, each address once with its image and offset in that image (`A`), then the samples (`S`).
    - Limits: 90 s from the first sample, 4 MiB, 6 min after the device opens. So as it is, it would cover only the boot.
  - **Two gaps, and the changes for them:**
    1. **The window.** hj-0019 (diagnostic builds only): 600 s from the first sample, 16 MiB, 15 min after the device opens. The swipe then has to start within about 8 min of boot. About 170 B a sample: 10 min is about 10 MB.
    2. **The file can't leave the phone.** houji sends its files out through its own kernel's export, which ours doesn't have, and `LOGGET` reads only `/private/var/db/diagnostics/` and `uuidtext/`. Which cache directory backboardd's plug-in uses isn't logged either. It runs as mobile (marker `0x6a3b`, bit 5), so it may be the Darwin per-user cache or the plug-in's `/private/var/mobile/Library/Caches/m2v-houji-backboardd` fallback.
       - **hj-0019** adds a telemetry row `PF` with the sample count, the draw-phase samples, the bytes written, whether the window is over, and the directory. The kernel's table is full (48 rows since run 156), so:
       - **0099 (kernel):** the table grows to 64 rows (`KGA_TABLE_ROWS`; the plug-in's sender cap with it, in hj-0019). `LOGGET` also takes a file named exactly `cpu-profile.log` whose directory is named `m2v` or `m2v-houji-backboardd`, under `/private/var/`: a regular file, not a link, no `..`. It still refuses until a network is joined, and it still masks the network's name and the phone's addresses.
  - **Reading it on the Mac:**
    - The plug-in's offsets resolve against plug-in 18's `NativeAdrenoMetal.dSYM`, including Rust's inlined frames.
    - Turnip's resolve against its unstripped build, `turnip-out/build/src/freedreno/vulkan/libvulkan_freedreno.dylib`. Its code is the same as the shipped copy (the same `__TEXT`, checked); only the install name and the signature differ.
    - Apple's libraries show by their exported names (system calls, locks, `malloc`, `objc_msgSend`).
    - A script of ours (not houji's analyzer) picks the swipe by the density of draw-phase samples. It then gives, for the draw phase: running against waiting; time by image (plug-in, Turnip, kernel calls, allocator, Objective-C); and the top functions by their own time and including their callees.
    - About 26–47 draw-phase samples come each second of swiping, so 2 min gives 3,000–5,600: enough to rank functions down to about 1 %.
  - **What it costs:** the render thread is paused briefly 100 times a second, so that run's frame rate is not comparable with the others; it is a diagnostic boot only.
  - **The build, to be asked:**
    - hj-0019 with a host test: houji's `checks/gpu-cpu-profile.py`, which runs the real suspend/read/resume on the Mac, plus the window's and the `PF` row's limits.
    - Plug-in 18 (diagnostic) on the runtime `m2v-hj0018`, otherwise as plug-in 17.
    - 0099 with a host test of `LOGGET`'s path rule and mutants; kernel 131.
    - Owner module generation 18, overlay generation 19.
    - Two images:
      - a staging image;
      - a diagnostic image: kernel 131, generation 19, level 6, the DDR vote, system cache level 2, the boost and the A77 preference.
    - Generation 18 stays on Preboot, so going back is flashing `out/kebab-p130g18l6d1c2b.img`.
  - **Run 162, to be asked:**
    - **162a:** stage generation 19.
    - **162b:** boot the diagnostic image. At the lock screen, `ACCEL?` shows `PF` counting; if it shows no samples, the thread name didn't match, and the run stops there.
    - The owner unlocks and swipes the home pages for about 2 min, then opens an app or two.
    - After the window ends, the file is pulled with `LOGGET` on the home network.
    - Then the phone goes back to `p130g18l6d1c2b`.
  - **What follows from it:** a change in metal2vulkan's draw path or in Turnip, aimed at what the profile shows, each asked first. AdrenoMetal also moved encoding off the compositor thread (its 0dd1516, about 61 → 67 frames/s in its own test, noted in houji's `docs/performance.md`); that is for after the cost of a draw is known.
- **hj-0019 and 0099 built: the sampler, and its file over the console** (owner: "Yes, build it", 2026-12-14). Nothing on the phone yet.
  - **hj-0019** (`local-changes/hj-0019-plugin-cpu-profile.patch`, 175 lines; houji's worktree, on hj-0018). In the sampler's header (diagnostic builds only):
    - The window is 600 s of samples from the first, 16 MiB, and 15 min after the device opens. The header line carries the window.
    - Progress for the telemetry: the writer's state (0 off, 1 the file open and no thread yet, 2 sampling, 3 the window over, 4 the file full, 5 a suspend or resume failed, 6 no render thread before the deadline, 7 no file), the samples written, those in the draw phase, those of them running, and the bytes.
    - The telemetry gains `PF st<state> n<samples> d<draw> dr<running> b<kB>k` and `PD0`..`PD3` (the folder, in pieces of 80), after row 47 and before the commit rows. The sender keeps 64 rows.
  - **Host test** (`tools/host-tests/hj-0019-cpu-profile/`, on the Mac):
    - houji's own check (`checks/gpu-cpu-profile.py`: the real suspend, read and resume, and its analyzer) passed.
    - Five scenarios ran the writer on a real host thread named as backboardd's: a 400 ms window (31 samples, 14 in the draw phase, all running; the counts equal the file's lines; the folder rebuilt from three `PD` rows), no render thread, a full file, no folder, and a build without the sampler.
    - ASan and UBSan were clean. 12 mutants, each caught.
  - **0099** (`tools/patch-kebab-profile-pull.py`, `local-changes/0099-kebab-profile-pull.patch`, 68 lines):
    - `KGA_TABLE_ROWS` is 64.
    - `LOGGET` also takes a path under `/private/var/` ending in `/m2v/cpu-profile.log` or `/m2v-houji-backboardd/cpu-profile.log`. The rules before it stand.
  - **0099's host test** (`tools/host-tests/profile-pull/`, gcc with ASan and UBSan, on the patched files):
    - 30 requests passed: the two folders as before, the sampler's file, near misses (`xm2v`, `m2vx`, `.logx`, `pipelines.log`, outside `/private/var/`, `..`, `//`), and the 159/160-character limit.
    - A 64-row table of 90-character rows was kept whole, and a 65th row was a stray.
    - 10 mutants, each caught.
  - **Kernel 131** (0099 on kernel 130): `kernel.macho` `6874f314…`, prelink `a9636933…`, unmuted `cfd0cc1e…`. No warning on the new lines; `kebab_log_pull.c`'s old warnings show because it was compiled again.
  - **Plug-in 18:** `metal-kebab18`, on the runtime `m2v-hj0018`, `--gpu-stage-trace --gpu-cpu-profile`. The stage trace also needs `HOUJI_GPU_TRACE=1` at run time, which nothing sets.
    - Against plug-in 17, only the two diagnostic switches and the plug-in's hash differ: the same runtime archive and Turnip, the same 2 warnings, exports 7,253.
    - Imports 446: `pthread_getname_np` is new.
    - 25,112,048 B, cdhash `5165711f…`, SHA-256 `d2f298e4…`; its `NativeAdrenoMetal.dSYM` is kept on the Mac for reading the samples. Record `build-records/metal-build-18.json`.
  - **Owner module generation 18:** generation 17 rebuilt byte for byte first. 68,588 B, `e50957d3…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner18.json`.
  - **Overlay generation 19:** only the plug-in changed. Files 42,390,707 B; manifest `5f0f7928…`, stage record `b5d3eb32…`, blob 13,361,465 B (`b65cfc9d…`). On the phone `/private/preboot/.hios-gpu-19`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-19.json`.
  - **ADTs** (`build-records/adt-gpu-overlay19.json`):
    - staging `ca11f762…`, from `kernel.macho-gpu-metal1.adt`, as generation 18's;
    - diagnostic `8ae358aa…`: run 161's base tree (`…-llcc2-boost.adt`) with only `hios-gpu-overlay` replaced (34 bytes differ).
  - **Images** (kernel 131, owner module 18):
    - **162a, staging:** `out/kebab-p131g19stage.img` (`f9e7b994…`, 88,862,720 B): run 157a's arguments with the clock refreshed. Records `payload-p131g19stage.json`, `boot-tail-p131g19stage.json`.
    - **162b, diagnostic:** `out/kebab-p131g19l6d1c2b.img` (`b0732b4b…`, 74,199,040 B): `p130g18l6d1c2b` with kernel 131, owner module 18 and generation 19, and the same 604-byte arguments. Level 6, the DDR vote, system cache level 2, the boost and the A77 preference. Record `payload-p131g19l6d1c2b.json`.
    - Back after the run: `out/kebab-p130g18l6d1c2b.img` (generation 18 stays on Preboot).
  - `tools/kebab-log-pull.py` writes the sampler's file as `OUT/cpu-profile.log`.
  - **Run 162, to be asked:**
    - **162a:** stage generation 19, as run 157a.
    - **162b, diagnostic:** check that generation 19 is mounted and `ACCEL?`'s `PF` row shows `st2` with samples rising at the lock screen. If it shows `st1` or `st6`, the render thread was not found, and the run stops there.
    - The owner unlocks, swipes the home pages for about 2 min, then opens an app or two, all within about 8 min of boot.
    - After `PF` shows `st3`, `LOGGET` the file named by the `PD` rows, on the home network.
    - Read it on the Mac, then flash `p130g18l6d1c2b` back.
- **Run 162: where the render thread's time goes, by the plug-in's sampler: metal2vulkan's own work for each draw, spread over many small steps** (owner: "Yes, run 162", 2026-12-14; `logs/p162a.log`, `logs/p162b.log`, then `logs/p162c.log` on `p130g18l6d1c2b`).
  - **162a:** generation 19 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-19` (6 files, 42,390,707 B), `PASS (8 names listed)`, then the deliberate panic.
  - **162b:**
    - Generation 19 mounted (check 405 ms). The GPU came up as in 160c: system cache level 2, the DDR vote, the boost and the A77 preference on. No fault, recovery or panic.
    - At the lock screen, `PF st2 n6455 d32`: the render thread was found. `PD0` named `/var/mobile/Library/Caches/com.apple.backboardd/m2v`, the per-user cache (the first of the two folders), and `LOGGET` took it as `/private/var/…`.
    - The owner swiped the home pages (about 115–195 s into the samples), then used an app or two (195–245 s). After it, `PF st2 n20319 d2226 dr2206 b2579k`.
  - **The pull:** at 17:20, while the sampler was still in its window (`st2`). The owner was done, and every line up to then was whole, so I didn't wait 6 more minutes for `st3`.
    - `LOGGET`: 2,841,603 B, 29,601 lines, CRC matched, nothing masked.
    - 22,106 samples over 270 s, 12.2 ms apart (the 10 ms period plus the sampler's own time). Each paused the thread for 160–200 µs.
  - **The analysis** (`tools/analyze-kebab-cpu-profile.py`, new). It lists the plug-in's and Turnip's offsets; the Mac names them with plug-in 18's dSYM and Turnip's unstripped build; then it prints the tables, with Rust names demangled by binutils' `c++filt`. Below is the steady swipe, samples 9,882–16,033 (75 s).
    - **The thread was running 55 % of the time.** "Running" is in Mach's sense: on a core or ready for one. Of that running time:
      - the draw calls: 46 %;
      - outside the plug-in (Core Animation's own work): 27 %;
      - inside an encoder between calls: 14 % (half of it QuartzCore's code; `setRenderPipelineState` is the plug-in's largest part);
      - the encoders' ends: 6 %;
      - pass starts, binds and commits: 3 %, 3 % and 2 %;
      - waits: under 1 %.
    - **65 % of the running samples have a plug-in or Turnip frame**; Turnip alone has 7 %. The other 35 % is Apple's code.
    - **Inside a draw** (1,565 samples):
      - The plug-in's own code is 76 %, Turnip 8 %, `malloc` 5 % (8 % counting the frames above the leaf), `memmove` 4 %, locks 2 %.
      - No function has more than 10 % of a draw's own time. `RenderLowering::draw_resident` has 9.5 %, binding instantiation 3 %, `settle_draw` 2 %. Then come many of about 1 % each: binding, resource tracking, shapes, host aliases and argument tables.
      - With their callees: `settle_draw` 13 % (shapes and pipeline state), `Recording::record` 10.5 %, `bind::graphics::instantiate` 8 %, `EncoderCore::note_reaching` 6 %. Turnip's `tu_CmdBindPipeline` and `tu6_draw_common` have 3 % each.
    - **The `ACCEL` counters agree.** Between the two `ACCEL?` reads: 546,180 draws in 26.5 s of draw calls, so 49 µs a draw (the sampler's pauses included), and 84 draws a command buffer.
    - **The stalls:**
      - Runs of 6 or more running samples in a row (73 ms or more) came 65 times in 75 s. The longest was 35 samples (about 430 ms) at 194 s.
      - Their mix is the same as the short runs': draws 44 %, Core Animation 28 %. There is no shader compile, lock wait or long system call in them.
      - So within the sampler's 12 ms resolution, the stalls are frames' own work piling up back to back, not something else blocking the thread.
    - **App use** (195–245 s): the thread was running 42 % of the time, and the plug-in has a frame in 60 % of those samples.
    - mediaserverd exited with signal 6 once, as on every boot since 157b.
  - **What it means:** the plug-in's own work for each draw in metal2vulkan sets the frame rate. Turnip is under a tenth of it, and there is no single hot spot. The cost is spread over state settling, recording, binding and tracking, all redone for every draw. Halving the draw calls' cost would take about a fifth off the render thread's busy time.
  - **Back:** the phone runs `p130g18l6d1c2b` again (`d2aadc8e…`): generation 18 mounted, the boost and the A77 preference on, no fault. Generation 19 stays on Preboot, unused.
  - **Next, to be asked:** read metal2vulkan's draw path (`draw_resident`, `settle_draw`, `Recording::record`, binding instantiation) for work redone when nothing changed since the last draw, and plan a change from it. AdrenoMetal's move of encoding off the compositor thread is the other lever. It is larger, and it comes after.
- **Research: metal2vulkan's draw path against run 162's samples** (owner: "Yes, research it", 2026-12-14; read-only: the runtime `m2v-hj0018` on the Mac, and run 162's file, each sample's frames named to their source lines by `atos -i`).
  - **The path:**
    - `RenderCommandEncoder::draw_indexed_primitives` → `logged` → `RenderLowering::draw_indexed` → `draw` → `draw_resident` (`render.rs` 7183–9665, one function of about 2,500 lines).
    - `logged` only adds the call to the encoder's log, which a later re-encoding replays, so it is cheap.
  - **Where a draw's time goes, by `draw_resident`'s call sites** (share of the swipe's draw samples, callees included as far as the 8 frames reach):

    | Call | Share | What it does |
    |---|---|---|
    | `settle_draw` | 13.1 % | `refresh_bind_state` 5.6 %; the bind shape 4.2 %, most of it the pipeline's `kept_shape` search, 3.6 % |
    | `Recording::record` | 10.5 % | binds the pipeline, pushes the descriptors, records the draw |
    | `instantiate_draw_into` | 8.5 % | the plan's bind commands for this draw |
    | `note_reaching` | 5.4 % | the encoder's resource tracking |
    | `bind_into` | 3.3 % | descriptor writes |
    | `kept.draw` (inline splits) | 2.4 % | |
    | `command_uses_into` | 2.3 % | the draw's resource uses |
    | code with no line | 14 % | moves, drops and allocator calls, none over 1 % |
  - **What every step pays** (share of draw samples with such a frame):
    - B-tree map code: 15.5 %. Each stage's bind table is a B-tree map, walked to compare shapes (`is_shape`), to keep and refresh tables, to list uses, and in the shadows' and tracking's sets.
    - `malloc`: 7.6 %.
    - Locks: 4.8 % (the host aliases' 1.2 %, the usage shadows' 0.7 %, and others).
    - `memmove`: 3.1 %, a third of it in Turnip's `tu_CmdBindPipeline`.
    - A deque searched entry by entry (`kept_shape`, `last_made`): 4.2 %.
  - **Each step already has a path for "as before":**
    - table stamps, so a draw reads only the slots that changed;
    - the kept shape, then the pipeline's settled shapes;
    - the bind memo;
    - "noted as before" in the tracking;
    - the pipeline and the pushed descriptors bound only when they differ.
  - **The unknown:** whether those paths hit for Core Animation's draws. The samples show each step running, but a hit still pays its comparison. metal2vulkan counts the hits and misses (`WorkCounts`: `draw_shapes_made`, `_found` and `_reused`, `draws_settled`, `stage_tables_read` and `_read_in_part`, `commands_noted_as_before`, `bind_views_worked_out`, `argument_samplers_taken`, `draw_states_recorded`, `set_zero_writes_pushed`), but the plug-in doesn't send them (hj-0004's draw-paths row sends others).
  - **AdrenoMetal's encoding thread** (its `0dd1516`) is not in houji. houji's note gives it about 61 → 67 frames/s in upstream's own swipe test, and says the sampler came first to decide how much of it to take. Our code is 65 % of the render thread's busy time, so that thread could take most of it. It would be a download from GitHub (asked first) and a larger port.
  - **Proposed:**
    1. **hj-0020:** send those counters as a telemetry row `DM`. Nothing that runs changes, because the counters already count; it goes in the normal plug-in, without the sampler.
    2. **Run 163:** the normal image with it, the same swipe. Divided by the draws, the row shows which "as before" paths miss.
    3. **Then the change:**
       - if the paths miss, find what changes between Core Animation's draws, and make them hit;
       - if they hit, make the hits cheaper, for example a stamp in place of a whole comparison of B-tree maps.
- **Plan: hj-0020, metal2vulkan's "as before" counters on the console, and run 163** (owner: "Yes, plan it", 2026-12-14; read-only so far).
  - **A model for the change, found while planning:** compute dispatches already have a whole-dispatch memo (`compute::DispatchMemo`, counted as `dispatches_settled_as_before`). A dispatch with the same pipeline state, table and residency as the last one takes that dispatch's bind state, variant, plan, commands and pipelines. Draws have no such memo: every draw goes through each step above, hit or miss. If run 163 shows draws repeating their last draw's state, a draw memo on that model is the candidate change.
  - **hj-0020** (the plug-in only; the runtime stays `m2v-hj0018`):
    - **Bridge:** `nmb_device_draw_memo(device, out)` fills `NMB_DRAW_MEMO` = 14 words from `Device::work_counts()`, as hj-0004's `nmb_device_draw_paths` does. `work_counts()` first lowers any deferred render encoders, as the five rows' calls before it already do every table.
    - **Two rows**, after `TF` (row 47) and before the sampler's and the commit rows:
      - `DM sm sf su st gl tr tp`, what a draw settles: `draw_shapes_made`, `draw_shapes_found`, `draw_shapes_reused` (the settings memo), `draws_settled`, `graphics_pipelines_looked_up`, `stage_tables_read`, `stage_tables_read_in_part`.
      - `DN as bv nl ar na rs pw`, what a draw binds, notes and records: `argument_samplers_taken`, `bind_views_worked_out`, `no_copy_lies_read` (each takes a lock), `argument_tables_retained`, `commands_noted_as_before`, `draw_states_recorded`, `set_zero_writes_pushed`.
      - 79 characters each with 8-digit values, under the 90.
    - **What follows from the counts:** the kept shapes are the draws less those made and found; the settles kept are the draws less those settled. Row 0's `D` (draws) is the denominator, read in the same table.
    - **Room:** rows 48–49, so the image takes kernel 131 (64 rows; kernel 130 keeps 48 and would count them as strays). A normal build then sends 61 rows; a diagnostic build with the sampler as well loses only some of the last commit rows.
  - **Host test** (`tools/host-tests/hj-0020-draw-memo/`, on the Mac, as hj-0018's second part):
    - the header's `NMB_DRAW_MEMO`, the words the bridge slices and fills, and the words the two rows read all agree;
    - every field the bridge copies is in the runtime's `WorkCounts`, and each word is read once;
    - each row fits 90 characters at 8 digits;
    - mutants: a word dropped, two swapped, a word read twice, the count changed. Each must be caught.
  - **The build, to be asked:**
    - **Plug-in 19:** the normal plug-in (without `--gpu-stage-trace` or `--gpu-cpu-profile`) on hj-0019's worktree with hj-0020. Against plug-in 17, the last normal one, only these differ: hj-0020's files, and hj-0019's sender cap of 64 rows (its sampler compiled out). Expected: imports as 17's, exports one more.
    - **Owner module generation 19; overlay generation 20.** Generation 18 stays on Preboot. Preboot shares the container's free space with Data, so another 42 MB is fine.
    - **Kernel 131,** as built for run 162.
    - **Two images:**
      - a staging image, as 162a's;
      - `p131g20l6d1c2b`: `p130g18l6d1c2b` with kernel 131, owner module 19 and generation 20, and the same 604-byte arguments. That is level 6, the DDR vote, system cache level 2, the boost and the A77 preference.
  - **Run 163, to be asked:**
    - **163a:** stage generation 20.
    - **163b:**
      1. Boot the new image and check that `DM` and `DN` are in the table.
      2. `ACCEL?` at the lock screen.
      3. The owner unlocks and swipes the home pages steadily for about 80 s, then stops: `ACCEL?`.
      4. The owner opens an app or two: `ACCEL?`.
      5. No file to pull, so any network is fine.
    - **Read:** for each part (the swipe, then the apps), each counter's change divided by the draws in it. `FB PACE` during the swipe also gives run 161's "on" numbers again, without the sampler.
    - **Then:** if nothing is wrong, the image stays as the base (it differs from `p130g18l6d1c2b` only by kernel 131 and the two rows). Otherwise `p130g18l6d1c2b` goes back.
  - **What decides the change:**
    - Many shapes made or found, or settles, means the kept shape is lost between draws: find what reshapes it.
    - Many full table reads means the stamps don't hold: find which call changes the tables.
    - Few of each, with most draws noted as before, means the steps hit and the cost is their comparisons. Then the candidate is a draw memo on `DispatchMemo`'s model.
    - Each change after that is asked first.
- **hj-0020 built: the draw counters on the console** (owner: "Yes, build it", 2026-12-14). Nothing on the phone yet.
  - **hj-0020** (`local-changes/hj-0020-plugin-draw-memo.patch`, 84 lines; houji's worktree, on hj-0019):
    - The header declares `NMB_DRAW_MEMO` = 14 and `nmb_device_draw_memo`.
    - The bridge fills the 14 words from `Device::work_counts()` in the planned order.
    - The frontend sends `DM sm sf su st gl tr tp` and `DN as bv nl ar na rs pw` after `TF`, when there is a device and the memo is filled.
  - **Host test** (`tools/host-tests/hj-0020-draw-memo/check.py`, on the Mac, on the patched files and the runtime's `work_counts.rs`):
    - The header's count, the bridge's slice and its 14 fields (in order) agree. Each field is a public `u64` of `WorkCounts` that `work_counts()` fills.
    - Each row reads its 7 words once, in order; every word is read once.
    - Each row is 86 characters at 9 digits.
    - The rows come after `TF` and before the sampler's and the commit rows.
    - 12 mutants, each caught: a word dropped, two swapped, a field not counted, the header's count, the slice, a word read twice, two reads swapped, a field without a value, a row too wide, rows without the device check, a field the runtime lacks, a field `work_counts()` leaves out.
  - **Plug-in 19:** `metal-kebab19`, the normal build (no `--gpu-stage-trace` or `--gpu-cpu-profile`) on the runtime `m2v-hj0018`.
    - Against plug-in 17, the last normal one: the same imports (445), the same Turnip, the same 2 warnings. Exports 7,254: `_nmb_device_draw_memo` is new.
    - The `DM` and `DN` formats are in it, and none of the sampler's strings.
    - The bridge's archive (`libnative_metal_bridge.a`, which `runtime_archive_sha256` records) differs, as the bridge's code changed.
    - 25,112,032 B, cdhash `e138ac8b…`, SHA-256 `c14f480a…`. Record `build-records/metal-build-19.json`.
  - **Owner module generation 19:** generation 18 rebuilt byte for byte first. 68,588 B, `79988f86…`, ValidTrustCaches port passed; Apple's three modules unchanged. Record `build-records/trust-bundle-owner19.json`.
  - **Overlay generation 20:** only the plug-in changed. Files 42,390,691 B; manifest `54d9f5f7…`, stage record `6780f08a…`, blob 13,356,724 B (`03c3213a…`). On the phone `/private/preboot/.hios-gpu-20`. 0072's host test on its real files: 591 passed. Record `build-records/gpu-overlay-20.json`.
  - **ADTs** (`build-records/adt-gpu-overlay20.json`):
    - staging `aeae6e26…`, from `kernel.macho-gpu-metal1.adt`, as generation 19's;
    - normal `2a868a5a…`: run 161's base tree with only `hios-gpu-overlay` replaced (34 bytes differ).
  - **Images** (kernel 131 as built for run 162, unmuted prelink `cfd0cc1e…`; owner module 19):
    - **163a, staging:** `out/kebab-p131g20stage.img` (`b7902836…`, 88,854,528 B): 162a's arguments with the clock refreshed. Records `payload-p131g20stage.json`, `boot-tail-p131g20stage.json`.
    - **163b, normal:** `out/kebab-p131g20l6d1c2b.img` (`09136ab5…`, 74,199,040 B): `p130g18l6d1c2b`'s arguments (the same 604 bytes) with kernel 131, owner module 19 and generation 20. Level 6, the DDR vote, system cache level 2, the boost and the A77 preference. Record `payload-p131g20l6d1c2b.json`.
    - Back if needed: `out/kebab-p130g18l6d1c2b.img` (generation 18 stays on Preboot).
  - **Run 163, to be asked:** as planned above: stage generation 20, boot `p131g20l6d1c2b`, `ACCEL?` at the lock screen, after about 80 s of steady swiping, and after an app or two.
- **Run 163: the draw counters while swiping: the memos that can hit do, but Core Animation's draws change their bindings almost every time** (owner: "Yes, run 163", 2026-12-14; `logs/p163a.log`, `logs/p163b.log`).
  - **163a:** generation 20 checked against its manifest, `WRITTEN (0)` under `/private/preboot/.hios-gpu-20` (6 files, 42,390,691 B), `PASS (8 names listed)`, then the deliberate panic.
  - **163b:**
    - Generation 20 mounted (check 630 ms). The GPU came up as before: system cache level 2, the DDR vote, the boost and the A77 preference on. No fault, recovery or panic.
    - `DM` and `DN` were rows 48 and 49.
    - `ACCEL?` went every 6 s by a script (33 tables from 137 s to 332 s of uptime). The owner swiped the home pages from about 217 s to 295 s, then used an app or two.
  - **Per draw** (each counter's change over the part, divided by its draws):

    | | boot to lock screen | swipe | apps |
    |---|---|---|---|
    | draws | 5,784 | 421,662 (79 s) | 133,984 (36 s) |
    | command buffers a second; draws each | – ; 50 | 55.1; 97 | 44.0; 84 |
    | bind shape kept / found by search / made | 0.67 / 0.30 / 0.03 | 0.59 / 0.39 / 0.02 | 0.60 / 0.38 / 0.02 |
    | variant and plan settled again (`st`) | 0.03 | 0.02 | 0.02 |
    | settings and draw state reused (`su`) | 0.29 | 0.51 | 0.40 |
    | pipelines looked up (`gl`) | 0.01 | 0.00 | 0.00 |
    | stage tables read: whole / in part | 1.79 / 0.95 | 1.40 / 1.20 | 1.56 / 1.12 |
    | views worked out (`bv`), samplers listed (`as`) | 0.08, 0.00 | 0.01, 0.00 | 0.02, 0.00 |
    | no-copy pages looked at, each under a lock (`nl`) | 1.02 | 0.79 | 0.84 |
    | argument tables retained (`ar`) | 0.60 | 0.78 | 0.74 |
    | noted as before (`na`) | 0 | 0 | 0 |
    | state commands recorded (`rs`) | 7.6 | 5.4 | 5.9 |
    | set 0 writes pushed (`pw`) | 2.6 | 2.6 | 2.7 |
  - **The frames while swiping** (`FB PACE`, 39 windows of 2 s): a median of 105 big frames a window (42–115), gap p50 16 ms and p95 40 ms. 85 of 3,866 gaps were over 50 ms and 13 over 100 ms (the longest 759 ms). Clocks at their tops (1,804/2,419/2,841 MHz). This is run 161's "on" again (97–112 frames, 16 and 39–41 ms).
  - **What it means:**
    - **What hits already:** the settled variants and plans (98 %), the pipelines (all), the views (99 %) and the sampler listings (all).
    - **What only half hits:** the kept bind shape holds for 59 % of draws. 39 % find theirs by the search that run 162 put at 3.6 % of a draw's time. The settings memo holds for about half.
    - **What misses every draw:** Core Animation changes a draw's buffers or textures between draws almost every time. A draw reads 2.6 of its tables again (1.4 whole), notes its uses afresh (none as before, of 421,662), records 5.4 state commands and pushes 2.6 descriptor writes.
    - **So a whole-draw memo on `DispatchMemo`'s model would almost never hit:** its condition, an unchanged table, fails for nearly every draw. The draw's cost is mostly real work for bindings that did change, done through general structures (B-tree maps, allocations, a lock for each no-copy look).
  - **Levers left:**
    1. **Cheaper steps for changed bindings,** in metal2vulkan: why 1.4 tables a draw are read whole rather than in part; the 39 % shape searches; the locks. Each is a few per cent of a draw. Together perhaps a tenth to a fifth of the draw's time, so 5–10 % of the render thread's: less than run 161's boost, which the owner could not feel.
    2. **AdrenoMetal's encoding thread** (its `0dd1516`): it moves the plug-in's encoding, 65 % of the render thread's busy time (run 162), to a thread of its own, beside Core Animation's work. That is the one lever large enough to be felt. It needs AdrenoMetal's commit read from GitHub (asked first) and a port into houji's plug-in.
  - **The image:** nothing went wrong, so `p131g20l6d1c2b` (`09136ab5…`) stays as the base image, as planned. It differs from `p130g18l6d1c2b` only by kernel 131 and the two rows. Kill switch: flash `out/kebab-p130g18l6d1c2b.img` (generation 18 stays on Preboot).
- **Research: AdrenoMetal's encoding thread, for houji's plug-in** (owner: "Yes, research it", 2026-12-14; read-only). Sources: 9 commit records and 3 commit lists of `UniXNU/AdrenoMetal` from GitHub's API (12 JSON files, 0.8 MB, kept in the session's scratch, read as data), and the frontend in houji's worktree on the Mac. houji has none of it: its checkout is one commit, and its own notes (`docs/device-tests.md`, r288) say their samples could not yet justify turning the thread on.
  - **What `0dd1516` is:** the last of three commits on 27 Oct, all in `NativeBridgeMetalFrontend.mm`.
    - **`1353601e` (+109 −58):** the runtime's half of each encoder call becomes a block. That covers binds, draws, a pass's end, an encoder's making, events and the commit's submission (a new `-submit`). The blocks run in call order on a queue of the process's own; the caller records the call and goes on. Blocks take values by copy (C arrays as `std::array`, `setBytes:` copied) and objects strongly. What reads a command buffer's state back first waits for the queue (`encodeDrain`): the waits, the status, the error, the GPU times, a resource's in-flight check. Until submitted, the status answers "committed".
    - **`6c7b0a08` (+55 −11):** one thread of its own (a mutex, two condition variables, a deque of batches). The caller hands over its batch at 64 calls, at an encoder's end, at a commit and before a wait. A dispatch queue had woken a pool thread for each call; GFXBench's Driver Overhead 2 drew 16 % fewer frames on 60 % more CPU.
    - **`0dd1516` (+11 −7):** on by default in the render server only. Their numbers: a home-screen drag ran about 10 % more frames (61 → 67 fps) on as many cycles a frame, and the display thread was busy 34 % of the time instead of 90 %. Driver Overhead 2 with the thread drew 12 % fewer frames on 40 % more CPU a frame, so other processes go without it.
  - **AdrenoMetal's later fixes:**
    - **`f3f63b66` (2 Nov), to take:** the thread takes the scheduling policy and priority of the first Core Animation thread that makes a command buffer. As a timeshare user-interactive thread, its priority decayed from 47 to 37 under its own load, and slow calls waited runnable behind other work.
    - **Not needed for a first version:** the later rewrite (a lock-free queue and owner-donating waits, M4.7) and the runtime workers' priorities (`68c8ea37`, `2e4d5192`).
    - **To check in the port (`545f65bf`):** a caller may hold a command buffer's `@synchronized` monitor while it waits. So no block the thread runs may take a lock a caller can hold. houji's blocks would take none: `refuse` sets an atomic property, and the commit's half takes no monitor.
  - **houji's frontend against it:** the same design, as both come from one frontend, but houji's has drifted. 18 of `1353601e`'s 26 hunks apply at offsets, and 8 fail: houji has no dump diagnostics or tessellation, and has its own residency calls, timings and profiler scopes. So it is a port by hand, not a patch:
    - About 40 runtime call sites on the encoder side go into blocks: binds, draws, blits, compute, residency, barriers, fences, events, an encoder's making and end. The commit splits into commit and submit; the surface flush before submission moves to the thread with it.
    - Drains before `waitUntilCompleted`, `waitUntilScheduled` and `waitForResource`. `status`, `error` and the GPU times answer as AdrenoMetal's do.
    - **houji's own parts:**
      - `declareResource` counts failures from its call's result, so the count moves into the block.
      - The per-command-buffer timings (draw, pass, end) would then time only the recording. They stay as such, and the thread's own time gets a new row.
    - **Already safe:**
      - The bridge's last error is per thread (`thread_local!`), so a block's check reads its own call's error.
      - hj-0013's surface seed log counts any seed move as every page changed. A later look is only more careful.
    - **The thread:** `6c7b0a08`'s batching with `f3f63b66`'s priority, in backboardd only (`getprogname()`, as the surface-use count already does).
  - **The size: hj-0021, about 250–300 lines in the frontend,** and a row `ET`: batches, calls, the thread's busy time, drains and their waits, the deepest queue.
    - **Host test, static:** every encoder-side runtime call sits in a block, and every read-back path drains.
    - **Host test, the queue alone:** compiled on the Mac and run under stress, it checks that order is kept, a drain waits for everything, and a batch goes at 64. With mutants.
  - **The expected gain, from runs 162 and 163:**
    - The render thread runs 55 % of the swipe, and the plug-in or Turnip is in 65 % of those samples.
    - Split, Core Animation's own part (about a third) stays on the thread, and the runtime's goes to another A77. A busy frame's CPU path becomes about the longer of the two: roughly 60–65 % of now, in the bursts that make the long gaps.
    - The swipe makes 105 of 120 possible frames a 2 s window, so the most there is to gain is about 14 %; AdrenoMetal saw 10 %. Most of it would show as fewer stalls (run 163's swipe: 85 gaps over 50 ms, 13 over 100 ms).
    - It is the one lever left that the owner might feel.
  - **Risks:**
    - A read-back path missed would answer before its calls ran; the static test lists them.
    - A deadlock, if a block took a lock a waiting caller holds; none does.
    - The thread at a decayed priority; the adoption prevents it.
    - More CPU in all: the blocks (about 50,000 a second while swiping) and two A77s busy.
    - Kill switch: the previous image (generation 20 stays on Preboot).
  - **The steps, each asked:**
    1. Build hj-0021: plug-in 20, owner module 20, overlay generation 21, a staging image and a normal image.
    2. Run 164 as run 163: stage, then the swipe and an app or two, `ACCEL?` every 6 s. Compare `FB PACE` and the new `ET` row with run 163.
- **Next, to be asked (speed):**
  - **The three thirds of the 2D work (run 149):**
    - GMEM (run 150): every pass clear left the 2D engine, but GMEM's loads, stores and replays cost as much; no gain. Parked.
    - **The copies are 78 % of GPU busy** (run 150's per-pixel costs): the shadow copies in and the merges' keeps. Moving them to compute dispatches (hj-0012, run 151) was much slower: off.
    - **The seed gate (hj-0013, run 152)** skips 92 % of the surface copies in, but they cost only about 0.7 cycles a pixel: the 2D engine's time fell by about 2 ms a command buffer, not 6–8. Kept.
    - **Next:** the host-page copies in (researched above): QuartzCore wraps an image's memory as a linear texture when it meets the alignment we report (16), but Turnip needs 64, so those textures become shadows copied in one row per blit, about 7 ms a command buffer. hj-0014 (run 153): the plug-in answers Turnip's alignment (64), so CA uploads such images once instead. The per-row copies are gone and the 2D engine's time fell by 4.2 ms a command buffer, but GPU busy did not fall: the time outside the 2D engine doubled. Kept. Researched after it: the GPU's time follows its L2 traffic (about 0.5 cycles an access, whatever the work), so hj-0014 saved about 2 ms a command buffer, hidden by a heavier use. The DDR vote's test at the lock screen was refused by design (the GPU core holds the RPMh lock since 0069); it needs the vote sent in the boot chain. The woken lock screen redraws about 47 times a second, each frame a full-screen keep, because render targets over host pages are always shadows. Researched: render targets over host pages in place, with metal2vulkan's check widened to passes and a CPU writer on the rows' padding. hj-0015 built; run 154: the check failed (the device writes a row's last 64-byte line back whole), so render targets stay shadows. Next for this lever: which of the check's operations writes the line back: hj-0016 (run 155): only blended draws write the line back. The owner accepted that race on the rows' padding, narrowly: hj-0017 (run 156): render targets over Pointer pages in place; the woken lock-screen frame fell from 6.4 to 0.43 ms of GPU time, and a command buffer in use from 18.7 to 4.3 ms. Researched after it: the 2D work left is the passes' clears (6 M pixels a command buffer, bound by memory), some of them the runtime's answer to Core Animation's `DontCare` loads; hj-0018 (run 157): a `DontCare` color load keeps its texels, with nothing seen wrong, but such loads were only 0.23 attachments and 7 k pixels a command buffer: the clears left are Core Animation's own `Clear` loads (8.5 attachments, 5.9 M pixels a command buffer in use; one full screen a lock-screen frame). Kept, no measurable gain. Then a DDR vote at boot (0096, run 158): the lock screen's GPU time −13 % and memory latency −38 %, but the clears run at the 2D engine's own rate (8 px a clock), and commit to complete hardly moved. Kept on. Then the owner's idea, what Android and Linux set up for this GPU (researched below run 158): DDR now matches, UBWC is already set up, and the system cache (LLCC) is not on. Then `LLCC?` and the speed-bin fuse (0097, run 159): the whole system cache is off (all 16 slices deactivated, none programmed), and the speed bin is 0, whose top is the 587 MHz we run. Researched after it (below run 159): Android switches on the GPU's slices 12 and 11, writes the slice ID into `GBIF_SCACHE_CNTL1`, and maps every GPU buffer outer write-back (`0xe4`) with cached page-table walks. 0098 does the same behind `/chosen/hios-llcc` (0 off, 1 the GPU's slices, 2 plus Android's boot-time slices); built (kernel 130, below the research). Run 160: the cache works, all three levels ran cleanly, and it takes 9 % off the woken lock screen's GPU time and a fifth off its commit to complete (the L2's misses 60 % faster); in the owner's uses no gain shows by the counters, though the owner found the wallpaper page faster. Level 2 kept. Then researched where a frame's time goes (below run 160): the GPU is no longer the limit; the CPU is (about 5–7 ms a frame in the plug-in's encoding, 110–130 µs a draw, on cores the governor keeps at 1.2–1.9 GHz). Run 161 (the touch boost and the A77 preference by console, on the running image): with both on, big frames came every tick (16 ms against 19–20) and a draw cost 59 µs against 78–86, about 20 % more frames while swiping; the owner felt no clear difference; kept on (`out/kebab-p130g18l6d1c2b.img`). Then planned the sampler build (below run 161): hj-0019 and kernel 0099, a diagnostic image, and run 162 that pulls the sampler's file with `LOGGET`. Built (below the plan): plug-in 18 with the sampler, kernel 131, owner module 18, overlay generation 19, a staging and a diagnostic image. Run 162 (the sampler, while swiping): the render thread runs 55 % of the time, two thirds of that in our code and almost half in the draw calls. A draw's cost is metal2vulkan's own work, spread over many small steps (Turnip under a tenth), and the stalls are frames' own work back to back. Back on `p130g18l6d1c2b`. Researched after it (below run 162): the draw's cost is spread over steps that each have an "as before" path (table stamps, kept shapes, the bind memo, "noted as before"), paying B-tree walks, allocations and locks; whether those paths hit is counted by metal2vulkan but not sent. Planned (below the research): hj-0020 sends 14 of those counters as two rows (`DM`, `DN`) in the normal plug-in, on kernel 131's 64-row table; run 163 reads them per draw while swiping. Compute dispatches already have a whole-dispatch memo (`DispatchMemo`), the model for a draw memo if draws repeat. Built (below the plan): plug-in 19 with hj-0020, owner module 19, overlay generation 20, a staging image and `p131g20l6d1c2b`. Run 163 (the counters while swiping): the memos that can hit do (settles 98 %, pipelines and views all), but Core Animation changes a draw's bindings almost every time (2.6 tables read again a draw, no draw noted as before), so a whole-draw memo would not hit; what is left in the draw path is a few per cent each. The swipe ran as run 161's "on". `p131g20l6d1c2b` is the base image now. Researched AdrenoMetal's encoding thread (`0dd1516` and its two parents, plus `f3f63b66`'s priority fix): houji's frontend has the same design but has drifted, so a port by hand, hj-0021, about 250–300 lines with a new `ET` row. Expected: the render thread's busy bursts shorten to about 60–65 %, at most about 14 % more frames, mostly fewer stalls. Next, to be asked: plan hj-0021.
  - **GMEM (Turnip's tiles in on-chip memory):** researched (below). No kernel change; a plug-in build with Turnip's autotune and `nobin`, asked first, after run 148 says how much of the 2D work is clears.
  - **The surface copies:** lever 1 above first (two counts the runtime keeps, printed by the plug-in; a plug-in build), then the seed-gated copy.
  - **hj-0009's black:** the A/B with host-page textures shadowed.
  - **A Turnip overlay change: no per-overlap flush for a draw whose fragment shader reads no attachment.** The fetching draws keep it.
    - The shader's own "reads an input attachment" fact is to be found before the design.
    - A change of one register value per draw in the command stream, with a correctness risk for fetching draws, so it is asked first. An A/B run against hj-0009's.
  - Later: the completion waiter's arming (metal2vulkan); Turnip's 1 ms slices and the busy ANY waits.
  - hj-0008: move the shader cache's scan later (5.2 s in 138).
  - Host time stamps on the console log, so boots can be timed. This is a tool change, not a phone step.
  - The bridge's lock and its host copies are no longer worth doing for now (not the GPU's shadow copies above).
- **Next: step 5**, the first light in backboardd: switch 2, so `AGXAccelerator` publishes the plug-in's names and backboardd loads it from the overlay, running only its self-test (generation 1 has no publish marker). This is a GPU step, asked for separately. It also shows whether AMFI treats the two files as platform code when they run.

## Research: battery level and Bluetooth (2026-12-08, read-only)

Sources: our device tree (`work/wifi-research/kebab-live.dts`), the fork's `docs/BLUETOOTH-*-20261031.md` and kernel tree, and the OnePlus 8 port's `docs/subsystems/power.md` and `bluetooth.md` (fetched read-only; its `HKBattery.cpp`, `instantnoodle_battery.c`, `hk_bt.c` aren't in our checkout).

**Battery (worth doing next after CPU clocks: days, read-only hardware, visible result).**
- **Hardware on the 8T:** a TI **bq27541** fuel gauge at I2C 0x55 on QUPv3 **SE16** (`i2c@888000`, 100 kHz). The same bus has the Warp fast-charge MCU (`rk826` 0x0a), a charge-pump divider (`da9313` 0x68) and an `hl6111r` (0x25); the charger is pm8150b's SMB5. The OnePlus 8 has the same gauge on the same bus.
- **Kernel:** I2C reads of the gauge's standard registers (state of charge, voltage, average current, temperature, flags, remaining and full capacity) through the fork's GENI I2C code (used for touch on SE13), plus charger status (cable present, charge state) read over SPMI. Reads only; no charger writes at first.
- **iOS:** an `IOPMPowerSource` stand-in with the properties powerd reads (current and maximum capacity, charging, external power, voltage, amperage, temperature), as the port's `HKBattery.cpp` does. The port reports level, charging and the status-bar percentage this way.
- **Later and riskier:** an empty-battery shutdown (the port's: 0 % or under 3,300 mV three times in 15 s), and charger input limits (the port's never ran on a wall charger). OnePlus Warp charging stays out of scope.

**Bluetooth (much bigger, and the iOS side is doubtful on this route).**
- **Hardware:** the QCA6390's Bluetooth half is on the SE6 UART (0x998000, GPIO16–19), with `BT_EN` on GPIO21 and `SW_CTRL` on GPIO124. It shares rails with Wi-Fi (S6A 950 mV, S5A 1.9 V, S8C 1.35 V, which our milestone 1 already votes) and adds `ldoa16` (3.024 V) of its own. The firmware is in the phone's own Bluetooth partition (`htbtfw20.tlv`, `htnv20.bin`).
- **What exists:** the fork verified the SE6 clock, an internal UART loopback, the rails from the board data and the firmware files, then deferred Bluetooth (2026-10-31: no ROM read, no firmware download, no HCI). The OnePlus 8 port has a full kernel side: power, UART, Linux btqca's TLV/NVM download (759 + 24 segments), Qualcomm in-band sleep, and an H4 serial socket.
- **The blocker:** stock `bluetoothd` assumes an Apple/Broadcom controller. The port got pairing, BLE and A2DP to streaming only by changing `bluetoothd`'s launch environment (`BT_HCI_TRANSPORT`) and **injecting code** that edits its private HCI init table (five failures: optional command 0x0c5b, Broadcom vendor commands, multi-advertising, a mixed LE command family). Audio stayed silent there. With real AMFI and a sealed System volume we can do neither. The only kernel-side alternative is answering Broadcom vendor commands in the transport, which fabricates controller behaviour; the fork rejected that.
- **Verdict:** the kernel side is weeks; whether iOS can use the result without injection is open. Not before the battery.

## Working rules from the projects

- Change one thing per flash, and keep the image hash, boot arguments and full log for every boot.
- Never send the GPU authentication command (`ZAPAUTH`) twice in one boot.
- **iOS's own log lines name other people's networks.** A CoreWiFi line carries a network's plain name before ` - ssid=` and the name as hex after it. Never print whole wifid/CoreWiFi lines: pull out the fields you need (an error's text, an `rssi=`, a message type).
- Don't bypass a failing check (keybag, watchdog, code signing) to get further. Both projects found that a bypass hides the next real problem.
- Watch the phone while it runs. There's no battery or heat management yet.
- **Owner, 2026-12-07: the phone holds nothing of value; wiping userdata (or re-creating the iOS 16 install) is allowed when a step needs it.** Keep the IMEI/calibration partition backups in `backup-kebab-20261206/` regardless; never write to modem, persist, EFS or other calibration partitions.

---

## Appendix: the iPadOS 17 route and related projects

**If you later want Wi-Fi or GPU drawing:** this iOS 16 route uses GFander's own drivers, and those features aren't coming to it. The other ports on this chip run on upstream [UniXNU](https://github.com/UniXNU/UniXNU) with iPadOS 17.7.11. There, [rui12366B/UniXNU-gts7xlwifi](https://github.com/rui12366B/UniXNU-gts7xlwifi) (Galaxy Tab S7+, same chip, same QCA6390 Wi-Fi chip) reports GPU drawing, Wi-Fi, Bluetooth, audio and battery, all self-reported. Moving the 8T to that route is a new port, not a continuation of this one; [yecw/UniXNU-kebab-4k](https://github.com/yecw/UniXNU-kebab-4k) has started it.

### GPU research (2026-12-07)

**Why the UI looks wrong without a GPU.** backboardd's render server tries Metal, then OpenGL ES, then software (`CA::WindowServer::EAGLServer::renderer()`, per the HakiOS notes below). We run the software path (`-cf`). Third-party notes say that path skips blur effects; iosvm saw black screens where "the backdrop target held only its clear colour" and white bands from material fills with no path (https://github.com/lshan99q/iosvm/pull/5). That matches our App Library and Today view. Reduce Transparency only partly helps (vibrancy is still wrong); Dark Mode looks best.

**Where our fork stands (read-only review of `~/kebab/UniXNU-kebab`):**
- Hardware bring-up, all in our kernel (76 `a650` symbols, console commands GPUPOWER … GPURENDER in `bsd/dev/kebab_usb.c`): GPU power and clocks, GMU firmware boot and HFI, GPU SMMU, GX power, command processor, ZAP shader authentication and secure-mode exit (via secure-world PAS calls), and one 2D offscreen render of two 32×32 targets (0609). GPU interrupts never ran.
- **Not reproducible on our boot setup:** GPURENDER needs ZAPAUTH + ZAPEXIT, which need ZAPSTAGE, which needs LOWDMA*. LOWDMA needs an owner manifest with `adt-without-owner-manifest` and `firmware-prefix` components (ours is empty), a `kebab-pas-dma-policy` ADT property, a special low-memory DarwinBoot (loader 83cb2b16…), and four firmware blobs in `/chosen` (`kebab-gmu-firmware`, `kebab-gpu-sqe-firmware`, `kebab-gpu-zap-metadata`, `kebab-gpu-zap-load`) that no repo script generates. Each step may run only once per boot. The fork warns a secure-world call may never return.
- **Missing entirely:** a kernel GPU user client (NativeAdreno v2 is unreleased, `CONFIG_XNU_NATIVE_ADRENO=n`), any Metal driver (upstream AdrenoMetal targets iOS 17; iOS 16's `_MTLDevice` is 528 bytes vs the 536 it needs), the shader path (AIR → SPIR-V → NIR → ir3), IOSurface import and CoreAnimation hookup. The fork's own early estimate for Metal via Turnip: "person-years". Its later notes say the next candidate is "21H461 + official Adreno650 (alioth/gts)".

**Prior art (web):**
- **HakiOS** (https://github.com/oosexgang/hakios-xnu-kernel): iOS 16.5 userland on a POCO X5 Pro with an Adreno 642L, the same a6xx generation as our A650. Its kernel exposes Linux msm-DRM ioctls through an IOKit user client, so stock Mesa drivers work. Three paths: CoreAnimation's GLES renderer on Mesa freedreno behind a 3,685-line EAGLContext shim (default); its own Metal driver (PM4 + Mesa ir3, 100–104 fps page swipes); and UniXNU AdrenoMetal + metal2vulkan + Turnip ported to Darwin with an `adrenometal-ios16.patch` (50–57 fps). Repo created 2026-10-22; window server on Metal on the phone by 2026-11-04; five people named. All self-reported; not checked by us.
- **Upstream UniXNU** (https://unixnu.com/porting/gpu): Metal → AdrenoMetal → metal2vulkan → Turnip → Darwin KMD → Adreno740, for iOS 17 / 27 only; verified on sheng (A740). The Galaxy Tab S7+ port (same SM8250, see above) reports GPU drawing on iPadOS 17.
- **Scale:** Asahi's Apple-GPU driver took about two years with 2–4 people, including reverse-engineering the GPU (not needed for Adreno, which Mesa already supports).
- CoreAnimation's GLES renderer lacks shaders for about half of CA's functions, including blur pieces, so GLES gives speed but not correct blurs; the Metal renderer has them all. iOS 16 QuartzCore ships no `default.metallib` (HakiOS used a later system's, a provenance question).

**Routes, cheapest-to-working first (assessment):**
1. **Switch to the iPadOS 17 route** (upstream UniXNU, like the Tab S7+ and alioth ports): GPU, Wi-Fi, Bluetooth and audio already reported working on this chip. A new port with a new userdata; `yecw/UniXNU-kebab-4k` has started it. Weeks, mostly adapting known-good drivers.
2. **Stay on iOS 16 and follow HakiOS:** port its msm-DRM-style kernel GPU interface to A650 (reusing our fork's power/GMU/ZAP code, after solving the LOWDMA/ZAP preconditions), build Mesa for Darwin, then either the GLES shim (faster UI, blurs still wrong) or the AdrenoMetal/Turnip path (correct blurs). Months for a hobby project, even with their code.
3. **Our fork's own NativeAdreno/AdrenoMetal plan on iOS 16:** person-years by its own estimate; not recommended.

**Seen 2026-12-07 (owner's pointer): [atomsprout/vphone-windows](https://github.com/atomsprout/vphone-windows)** (MIT). It runs an iOS 27 virtual iPhone in QEMU TCG on Windows. Its GPU path is paravirtual: Apple's `apple-gfx` guest driver (taken from cloudOS) feeds a host-side Metal-to-Vulkan layer (reims-vgpu, metal2vulkan). On bare-metal SM8250 there is no host side, so it doesn't drop in. At most its Metal-to-Vulkan translator could be a reference if we ever run Mesa/Turnip under route 2. Its README says nothing about Wi-Fi or activation. Only the README was read.

### GPU feasibility under this route's rules (2026-12-08)

The question (owner): would GPU rendering fix the display bands properly, and is it within reach? The bands, the wrong blurs and the grey app-switcher snapshots (fixed since without a GPU, see Phase 8) all come from CoreAnimation's CPU renderer (Phase 8 notes), which a Metal renderer would replace. The rules in force: real AMFI, only Apple's trust caches ("no cdhash is added or rewritten", `tools/kebab-trust-bundle.py`), an unmodified System volume, no code injected into Apple's processes.

Sources:
- Read-only on the Mac: the 20H392 root and OS-cryptex images mounted at `/tmp/rootfs20H392` and `/tmp/cryptex20H392`, and the upstream UniXNU checkout (`f383c9f`).
- On the web, by a research agent (pages read, nothing cloned): HakiOS branch `main` (the iOS 16.5 line), UniXNU's docs and patches, `yecw/UniXNU-kebab-4k`, `rui12366B/UniXNU-gts7xlwifi` and the Adreno650 forks.

**How iOS 16.7.16 loads a GPU driver (our image):**
- **Metal's `MTLRegisterDevices`** matches `IOAcceleratorES` services. It reads their `MetalPluginName` and loads `/System/Library/Extensions/<name>.bundle`, then the class named by `MetalPluginClassName`.
  - Our kernel would publish that service, so the name is ours to choose, but the folder is fixed on the System volume.
  - OpenGL ES offers no way round this: it is `AppleMetalGLRenderer.bundle`, running on Metal.
- **backboardd** (the render server) is an Apple platform binary: ad hoc, trusted through the trust cache, sandboxed, with no library-validation exemption. Any GPU driver it loads must therefore be platform-trusted code too.
- **QuartzCore 16.7.16 ships `default.metallib`** with 141 AIR functions (`air64-apple-ios16.7.0`). HakiOS on 16.5 had only a pipeline library and had to build a metallib from a later OS; we would not.

**How every port with a GPU UI does it:**

| Port | OS | How the GPU driver gets into backboardd | Code signing |
|---|---|---|---|
| HakiOS / OnePlus 8 | iOS 16.5 | Kernel-forced `DYLD_INSERT_LIBRARIES`; GLES by swapping EAGLContext methods; Metal through a `MetalPluginName` bundle symlinked into a rebuilt, unsealed system image | AMFI replaced by an allow-all stand-in; own code unsigned |
| UniXNU (Tab S7+, alioth, the 8 Pro) | iPadOS 17 | `MetalPluginName=NativeAdrenoMetal`. A kernel patch union-mounts `/private/var/ngpu/addons` (Data) over `/System/Library/Extensions`. The accelerator is named `AGXAccelerator` so Apple's sandbox profiles accept it, plus a sandbox-grant patch. | Apple's AMFI kept, but with an owner trust module (the plug-in's, Turnip's and adrenoprobed's cdhashes) added to Apple's caches; `no-lc=1` (launch constraints off) for some daemons; `text_fixups` patching signed QuartzCore pages (the Tab S7+ has 12) |

- The Tab S7+ has log evidence (backboardd, SpringBoard and others open the GPU client, with 0 refusals). Rotation resets the SoC.
- None of them loads its own GPU driver with only Apple's trust caches and an unchanged `/System`.

**The 8T on iPadOS 17** (`yecw/UniXNU-kebab-4k`, last commit 2026-12-06):
- SpringBoard is exec'd, and the display hardware starts and paints test bands, but no client opens the display: no UI on screen yet.
- The GPU has never been tried there (`CONFIG_XNU_NATIVE_ADRENO=n`). No touch, Wi-Fi or battery.
- It runs with an owner trust cache, `no-lc=1`, an unsealed root and a shared-cache signature-check bypass.
- Switching would still erase our install (see the evaluation below).

**Verdict:**
1. **Under the current rules, a GPU is not possible on this route, however much kernel work goes in.** Metal only loads from the sealed System volume, and backboardd only maps Apple-trusted code.
2. **With UniXNU's model it becomes possible on iOS 16.7.16.** That means an owner trust module with only our own GPU code (the Metal plug-in, Turnip), an overlay or link for the bundle under `/System/Library/Extensions`, and the accelerator named so that Apple's sandbox accepts it. AMFI stays on and no Apple code is patched. The work:
   - **Kernel:** an A650 driver in our 16K-page fork (the fork's GPU bring-up isn't reproducible here: the LOWDMA/ZAP prerequisites; the donors are the 4K-page UniXNU Adreno650 and HakiOS's `hk_adreno.c`).
   - **Userland:** Turnip plus AdrenoMetal for 16.7.16 (HakiOS's `adrenometal-ios16.patch` shows AdrenoMetal builds against the 16.5 SDK).
   - **Size:** months, as the earlier estimate said: the window server on the GPU in roughly 1–2, Metal for all apps in 2–4.
   - **Open risk:** whether QuartzCore needs patching for a non-Apple device's display formats, as the Tab S7+'s text fixups suggest. That would be patching Apple's code: over the line.
3. **iPadOS 17 is no shortcut today:** the 8T has no UI there yet, and no GPU has been tried on it.

**Decision for the owner:**
- **A:** keep the rules and accept the CPU renderer's limits.
- **B:** allow a narrow owner trust module for our own GPU code and start a GPU project. The kernel driver needs no rule change and could come first; the rule change matters only when the userland driver loads.
- **C:** revisit the iPadOS 17 route once the 8T shows UI there.
- **Owner, 2026-12-09: "B, kernel first"** (after Safari's fixes, with nothing new on the other ports since 2026-12-06). See Phase 10.

**Second opinion (owner, 2026-12-08): Gemini deep research, "OnePlus 8T UniXNU GPU Acceleration" (PDF, 18 pages, written without our progress)**, checked against sources:
- **Its route is UniXNU's:** AdrenoMetal → metal2vulkan → Turnip → a built-in Adreno650 kernel driver. Trust comes through `--owner-trust-cache` (Apple's caches plus an owner module with the plug-in and Turnip cdhashes), `--gpu-addon` (union-mounted over `/System/Library/Extensions` from Data) and `zzw-native-adreno-sandbox-grant`.
  - It calls this "strict AMFI" because AMFI keeps enforcing. It is our option B: AMFI enforcing over a trust cache that includes owner-built code.
- **It assumes UniXNU's 4K-page toolchain** (`./unixnu build payload`, the `native-4k-*` patches, DarwinBoot staging). Ours is the GFander fork's 16K-page kernel and boot images, so those steps would have to be ported, not run.
- **It counts the fork's GPU milestone 0609** (command execution, ZAP authentication, an offscreen render) as available. It doesn't know those prerequisites (LOWDMA, firmware blobs in `/chosen`, a special DarwinBoot) are not reproducible on our boot setup.
- **New, and verified (pages read 2026-12-08): `lonzzi/UniXNU-houji`**
  - Xiaomi 14, SM8650 / Adreno 750, **iOS 16.7.16 20H392 with the iPhone X d22ap userspace, as ours**, XNU 8796.141.3, Mu-Silicium → DarwinBoot.
  - It runs AdrenoMetal + metal2vulkan + Turnip for the desktop, rated "partly usable": real command submission, GPU write-back and desktop rendering, but frame drops, purple shadows, text anomalies, swipe tearing and heat (CPU near 98 °C).
  - **Measurements:** submit-to-complete 17.9–28.2 ms means (not frame times; no FPS claimed).
  - **iOS 16 work:** metal2vulkan 219f0136, a 138-metallib prime list (preheat incomplete in its logs), AdrenoMetal patches 0011/0013/0015/0021, and 406/248 non-optional imports checked.
  - **How it installs:** it writes the Metal plug-in and Turnip **into the system volume itself**, the differing blocks only. Its signing approach isn't stated.
  - **This corrects the verdict above:** an iOS 16 (20H392) AdrenoMetal build exists and partly works. The iOS-side ABI risk is smaller than written; the trust/installation rule and the kernel driver remain.
- **Not verified:** Dracen-W/MaliMetal's 20H392 `_MTLDevice` size guard, and commit 9ddfaf2.
- **Useful pitfalls from it:**
  - The 8T's `a650_sqe.fw` v93 caused trouble with newer drivers (a postmarketOS log). The ZAP must be the 8T's own signed `a650_zap.mbn` (PAS 13).
  - The Tab S7+ resets the SoC on rotation.
  - There's no DPU scanout yet on SM8250 ports, so frames still go through a framebuffer copy, as ours do.

**Gemini "Phase 10: Adreno 650 Gate 1 without LOWDMA" (owner, 2026-12-08), checked read-only against the fork's source:**
- **The goal contradicts itself.** It wants to run the fork's existing chain (GPUPOWER → ZAPSTAGE → ZAPAUTH → ZAPEXIT → GPURENDER) "without LOWDMA" and with the owner manifest frozen. But the existing code can't run that way:
  - `KebabNativeA650ZapStage.h` refuses unless the LOWDMA NC receipt (flags 15, 260 pages checked) and RAM receipt exist.
  - GPURENDER's gate needs ZAPAUTH plus the secure exit.
- **LOWDMA is not a kernel allocator; it consumes the loader's claim.** `KebabLowDmaConsumerCore.h` requires all of these:
  - a claim the loader writes into the boot-args page;
  - the loader's memory map (`KEBMMAP1` at boot-args +0x300);
  - the loader binding `83cb2b16…`;
  - a 72-byte `kebab-pas-dma-policy`;
  - an owner manifest containing `adt-without-owner-manifest` and `firmware-prefix`, whose SHA-384 matches `boot-manifest-hash`.

  DarwinBoot `8544957` writes none of this, and our manifest is empty. Adding the components means changing the manifest, which the proposal itself forbids.
- **Why low memory.** The PAS 13 resource check in `KebabNativeA650ZapAuth.h` has two rules:
  - The 1 MiB zap image (1 MiB-aligned) and the 16 KiB metadata must lie entirely below 4 GiB.
  - The other 15 GPU ranges must lie between 0x200000000 and 0x1000000000.

  Our kernel window starts at 0x200004000, so XNU owns nothing below 4 GiB except the boot framebuffer block at 0x9c000000. Android reserves an 8 KiB zap region at `0x8e21a000` (`pil_gpu_region`, no-map, PAS id 13). It is the natural fixed carve-out, but it doesn't fit the fork's 1 MiB image rule.
- **Firmware.** `/chosen` needs:
  - SQE firmware of exactly 31,964 bytes;
  - GMU firmware;
  - zap metadata (6,860 B) and load (1,676 B), both pinned by SHA-256.

  We have none of them, and the backup has no vendor image. Getting them means reading `vendor_a` from the phone or downloading OxygenOS (needs the owner's OK). If the 8T's files don't match the pins, the pins change too.
- **Interrupts.** From the Android DT: `kgsl_3d0` is SPI 300 (INTID 332); GMU HFI and GMU are SPIs 304/305 (INTIDs 336/337).
  - Our kernel has no SPI dispatch for its own drivers; Wi-Fi also polls GICD pending bits (milestone 5).
  - The render step requires `RBBM_INT_0_MASK == 0` as a pass condition. For a one-shot 32×32 render, polling is enough; interrupts only matter for a real driver.
- **What "without LOWDMA" would really take:**
  - a new low-memory source: a DarwinBoot change that allocates and hands over the two regions, or a fixed carve-out checked against UEFI's map;
  - a simpler kernel consumer without the fork's owner-measurement gate (removing that gate is the owner's call);
  - changed range checks in ZAPSTAGE/ZAPAUTH;
  - the firmware.

  Then comes a never-tested secure-world call, one try per boot. A bad range assignment can hang the phone or reset it from the secure world; recovery is a forced reboot, and no partition is written. Roughly weeks of hobby time.
- **What it would buy: nothing visible.** CoreAnimation stays on the CPU renderer, so the bands, blurs and switcher haze stay, until a Metal plug-in loads. That needs option B. The one-shot bring-up is also not the kernel driver option B needs (user client, buffer and VM management, fences with interrupts).
- **Verdict:** not possible as written. Possible with new loader and kernel code, but only worth doing as the first step of option B, not on its own.

### iPadOS 17 route evaluation (2026-12-07)

Sources: read-only review of `~/kebab/UniXNU` (upstream, f383c9f, 2026-12-04) and `~/kebab/UniXNU-kebab-4k` (yecw, 4e939b8, 2026-12-06) on the Mac, plus the public SM8250 port repos. "Claim" = README prose; "evidence" = committed logs or images.

**Upstream UniXNU:** targets iPadOS 17.7.11 (21H461) with an iPad7,1/J120AP identity; the iPadOS 26/27 profiles need PAC (arm64e), which the SM8250's cores don't have, so 17.7.11 is the ceiling. Upstream warns its maintained drivers are on the 27 profile. Only sheng (SM8550) is officially maintained; every SM8250 device is community. No releases; rolling main with commits most days.
- **GPU:** the only upstream kernel GPU driver is Adreno740 (SM8550). The Adreno 650 driver everyone uses is a community fork: UniXNU/Adreno740 → xVanTuring/Adreno650 (A6xx support, 2026-10-22) → FFT-infra/Adreno650, with GMU code from the pipa (Xiaomi Pad 6) port; userspace is AdrenoMetal → metal2vulkan → Turnip with local patches. "Official Adreno650" does not exist.
- **Wi-Fi:** the upstream catalog has only Ath12kWifi (WCN7850 class). QCA6390 needs Linux ath11k, ported by individual devices on top of Ath12kWifi's mac80211/MHI/QMI runtime plus a WifiNet bridge to wifid.
- **No upstream** audio, battery/charging, CPU frequency, Synaptics/I2C touch, or DSI panel driver for SM8250.

**SM8250 ports (state as of 2026-12-07):**
| Port | GPU | Wi-Fi | Evidence |
|---|---|---|---|
| Galaxy Tab S7+ (rui12366B/UniXNU-gts7xlwifi, last push 2026-11-11) | Metal UI claimed; rotation resets the SoC | Joins WPA2 and loads pages (claim); its own record says only "implemented" | Text log excerpts only, no images |
| Redmi K40 alioth (FFT-infra/UniXNU-alioth, 2026-11-20) | GPU desktop, widgets blank, SpringBoard loses its Metal device at times | None: QCA6390 resets during firmware load | Logs + one PNG |
| OnePlus 8 Pro (ye3912, iPadOS 17, 2026-11-12) | Desktop with Metal, slow, backboardd watchdog fires | Not done | Owner confirmation + logs; snapshot, not reproducible |
| Mi 10 umi, Mi 10 Ultra cas | None | None | Hello screen / no root |
| **OnePlus 8T: yecw/UniXNU-kebab-4k** | Probe reached CP, then switched off | Planned | Reaches SpringBoard exec; **panel dark, no touch, 1 CPU core, Data in RAM only** |

**What switching would cost:** the iPadOS 17 root image is flashed at the start of userdata, so **our iOS 16 install would be erased**; keeping both needs a manual GPT split and both kernels re-pointed. New one-time setup: 21H461 IPSW, owner key pair and root policies, owner trust cache, a Data seed with skip-setup, A650 and QCA6390 firmware. The 8T iPadOS 17 port is behind our iOS 16 state, and what it lacks (S3908 touch, RPMh touch rails, DCS 51 panel brightness) is exactly what this route already solved. GPU and Wi-Fi would still have to be pulled from tablet forks with known instability.

**Verdict: not worth switching now.** It trades a working home screen for a dark panel, and GPU/Wi-Fi are not ready-made there. Revisit if yecw's 8T port lights the panel and a phone port shows evidenced Wi-Fi.

**Stronger lead found during this check (unverified):** HackiOS (iOS 16.5, a different XNU tree from UniXNU) ports for the **OnePlus 8** (https://github.com/Evsio0n/instantnoodle-xnu, status 2026-11-17) and **OnePlus 8 Pro** (https://github.com/dekefake/hackios-op8pro) claim QCA6390 Wi-Fi with Safari (ath11k on a Linux-compatibility layer) and, on the OnePlus 8, Metal over Turnip system-wide (Wi-Fi firmware crashes on resume). The 8 Pro README has phone photos. The OnePlus 8 is the 8T's closest sibling (same SoC, same Wi-Fi chip, same PMIC family; panel, touch and charger differ). Evaluating that port is the logical next step: either moving the 8T onto it, or bringing its GPU and Wi-Fi pieces into our iOS 16 kernel.

### HackiOS OnePlus 8 evaluation (2026-12-07)

Sources: GitHub API/raw reads of https://github.com/Evsio0n/instantnoodle-xnu (OnePlus 8), https://github.com/dekefake/hackios-op8pro (8 Pro) and https://github.com/oosexgang/hakios-xnu-kernel (branch `main`, the iOS 16 line), plus the owner's blog https://shan.ink/posts/oneplus8-ios-feature-status/. Nothing cloned or run.

**Evidence is weak.** Neither OnePlus repo commits device logs, photos or videos; their 25 images are byte-identical copies of upstream HakiOS's POCO X5 Pro/QEMU shots. Evidence is run IDs, summaries of private logs and owner quotes.

**OnePlus 8 claims ("Daily 2026-11-15", iOS 16.5 20F66, iPhone X identity):** boots from flash with a menu and rollback; 90 Hz through its own MDP driver; touch and keys; Metal over Mesa Turnip for the whole UI (54 fps median, 87 best, ~10% late frames; the owner found the GLES path faster); QCA6390 Wi-Fi via Linux ath11k with WPA2/3, DHCP, Safari, 5 GHz browsing owner-confirmed; Bluetooth controller; even cellular data, SMS and VoLTE. Bugs: the compositor leaks ~2.5 GB in 12 minutes, system sleep is off (Wi-Fi firmware crashes on resume), 87–95 °C heat, no GPS, A2DP silent. Setup is bypassed by hooking SpringBoard; App Store/Apple ID/push blocked. The 8 Pro repo has no userland code (it points at an empty repo).

**How it's built (differs fundamentally from ours):** xnu-8796.121.2 on Apple's BCM2837 config, **4K pages**, no kernelcache and no Apple kexts: own GIC/PSCI, MiniIOSurface/MiniIOMobileFramebuffer/MiniAppleKeyStore, **AMFI and Sandbox stubbed**, own read-only APFS, and `/private/var` as an **unencrypted HFS+** volume on userdata (keychain "protects nothing"). GPU: its own A650 bring-up (`hk_adreno.c`, 4.8k lines, with `kona` branches) and an IOKit user client speaking Linux msm-DRM ioctls (`HKGPU.cpp`, 1.6k lines) for Mesa; GLES via an EAGLContext shim and Metal via a plugin, both injected into backboardd with DYLD_INSERT_LIBRARIES at hard-coded 16.5 shared-cache addresses. Wi-Fi: unmodified Linux ath11k compiled against FreeBSD LinuxKPI plus its own `lx` layer (mac80211 replacement, in-kernel WPA supplicant), its own MHI host, `instantnoodle_wifi.c` for PCIe0 rails/clocks/PHY, and `en0` with Apple80211 ioctls answered in the kernel. Licences: APSL-2.0 + MIT; ath11k BSD-3-Clause-Clear; metal2vulkan GPL/LGPL.

**Reproducibility:** one-person repo (8 commits, 2026-11-04 → 11-17, an unanswered issue); "clean public build not requalified"; Turnip built by hand; the cellular kernel needs objects from the author's private container. Upstream HakiOS has since moved to Darwin 26/27 with no SM8250 files.

**8 vs 8T hardware:** same SoC, Wi-Fi chip, touch bus and pins (SE13, gpio36/37, reset 38, irq 39, l1c/l13a), same bq27541 fuel gauge on SE16. Different: touch chip (8: Samsung S6SY761 at 0x48; 8T: Synaptics S3908 at 0x4B, which our kernel already drives) and panel (8T: amb655x with DSC at 120 Hz behind a Pixelworks Iris 5; closer to the 8 Pro's DSC code). The OnePlus 8's UEFI is itself built from Mu-Silicium's kebabPkg.

**Options for the 8T:**
1. **Move onto the OnePlus 8 port.** Their reviewer's estimate: home screen in 1–3 weeks, GPU/Wi-Fi parity in another 1–3. Costs: erases userdata (their root and HFS+ `/private/var` go there), gives up real AMFI/Sandbox/data protection and 16.7.16 for 16.5, and builds on an unreproducible one-person fork with a memory leak and no sleep.
2. **Transplant into our kernel.** Wi-Fi first (the most self-contained): PCIe0 power/PHY from `instantnoodle_wifi.c`, their MHI host, ath11k on LinuxKPI, `en0` + Apple80211; about 1–2 months, with a 16K-page audit of LinuxKPI's DMA/page code. GPU after: their kept-on layer (rings, fences, per-client page tables, recovery) and msm-DRM user client on top of our A650 bring-up, Mesa for Darwin, a Metal or GLES front end retargeted to 20H392 under real AMFI/Sandbox, and a DPU path so frames don't go through the CPU copy; window server on GPU in roughly 1–2 months, Metal for all apps 2–4.

**Assessment:** neither is a quick win. Option 1 gets features fastest but discards this route's whole point (stock 16.7.16 with real security and encrypted Data) and the working install. Option 2 keeps it and is the coherent next big project, Wi-Fi first, with the OnePlus 8 sources as the donor.

### Related kebab and SM8250 work

| Project | Device and route | State (self-reported) |
|---|---|---|
| [GFander/UniXNU-kebab](https://github.com/GFander/UniXNU-kebab) | 8T, iOS 16, own drivers | Home screen, touch, offscreen GPU test; inactive since Nov 5 |
| [yecw/UniXNU-kebab](https://github.com/yecw/UniXNU-kebab) `csfix-local`, [-ios16](https://github.com/yecw/UniXNU-kebab-ios16), [-4k](https://github.com/yecw/UniXNU-kebab-4k), [uefi-kebab](https://github.com/yecw/uefi-kebab) | 8T, iOS 16 and iPadOS 17 | iOS 16: Setup screen, touch, keys (Dec 5). iPadOS 17: early bring-up. |
| [chizuki67889/UniXNU-kebab](https://github.com/chizuki67889/UniXNU-kebab) | 8T KB2000 12+256, iPadOS 17 | Firmware and menu work; kernel reaches `bsd_init` (Nov). Useful device facts: UART, panel, touch addresses, live-DTB requirement. |
| oianmol ([issue #17](https://github.com/GFander/UniXNU-kebab/issues/17)) | 8T KB2001, GFander's iOS 16 tree | Storage setup through nonce root; stopped at the shared-cache stage. No public repo found. |
| [zhangp996/UniXNU-instantnoodlep-ios167](https://github.com/zhangp996/UniXNU-instantnoodlep-ios167) | OnePlus 8 Pro (SM8250), iOS 16.7.16 20H392 | SpringBoard processes run, but no visible desktop yet (Dec 3) |
| [reAAAq/UniXNU-umi](https://github.com/reAAAq/UniXNU-umi) | Mi 10 (SM8250), iPadOS 17 | Hello screen, UFS, persistent Data, CPU display |
| [ddwaiwf/unixnu-cas-bringup](https://github.com/ddwaiwf/unixnu-cas-bringup) | Mi 10 Ultra (SM8250) | Full build pipeline write-up with 12 pitfalls |
