#!/bin/bash
# kebab-mk-ath11k.sh -- milestone 3, step 2: build Linux's ath11k for our kernel, as one object.
#
# Adapted from the OnePlus 8 HackiOS port's tools/mk-ath11k.sh (Evsio0n/instantnoodle-xnu 7ae24f5,
# APSL-2.0) for the Mac Studio's tools: Apple clang and ld, shasum, bsdtar, Apple's patch, xcrun's
# llvm-nm. The same three parts meet:
#
#   Linux's ath11k   drivers/net/wireless/ath/ath11k of Linux 7.0.14, unmodified (BSD-3-Clause-Clear;
#                    ath/spectral_common.h is ISC). Every file's licence is checked, not assumed.
#   FreeBSD LinuxKPI the headers FreeBSD 15.1-RELEASE compiles Linux drivers with, and the kernel
#                    headers under them (BSD-2-Clause), with the donor's 8 patches.
#   the donor's lx   wifi/lx (APSL-2.0): headers LinuxKPI lacks and the runtime underneath (locks,
#                    work, memory, firmware, PCI, its MHI host, the 802.11 station), written on the
#                    ~40 lx_os_* calls of the kernel's hk_lx.h and Linux's QMI helpers (hk_qmi.h).
#
# Layout (on the Mac, ~/kebab/work/ath11k = $B):
#   linux-7.0.14.tar.xz, freebsd-15.1-src.txz   the two archives (owner-approved download, 2026-12-07)
#   donor/lx/                                   the donor's wifi/lx, as copied (never edited)
#   lx-patches/*.patch                          ours to it (the repository's local-changes/lx-*.patch)
#   lx/src/                                     the donor's runtime with ours applied: what is built
#   donor/kernel-abi/hk_{lx,qmi,sta}.h          the kernel interface the object is built against
#   src/ath11k, src/spectral_common.h           the driver, untouched
#   freebsd/sys/                                FreeBSD's, patched
#   out/ath11k.o  out/stubs.txt  out/undefined.txt  out/ld.err
#
# Not built (as the donor): debugfs, spectral, thermal, wow, testmode, coredump, ahb and the rest;
# what the built files call there becomes a stub that logs its name and answers 0 (out/stubs.txt).
#
# usage: kebab-mk-ath11k.sh [fetch]     ("fetch": stop once the sources are unpacked and checked)
set -e
export PATH=/opt/homebrew/bin:$PATH
B=${B:-$HOME/kebab/work/ath11k}
VERSION=7.0.14
SHA256=de9999b784d2293f00d39c62d8f92a08ab8a54bc4e80ffd250a0c09cb07a0f98
FREEBSD=15.1
FREEBSD_SHA256=cf5762da53fd52e1eaf0f9ceee9bf58cbe314c821031d0d9ffa76823185a89e1
ATH=drivers/net/wireless/ath
W=$B/donor/lx
ABI=$B/donor/kernel-abi
cd "$B"

sha() { shasum -a 256 "$1" | cut -d' ' -f1; }

# --- Linux's ath11k
if [ "$(cat src/.release 2>/dev/null)" != "$VERSION $SHA256" ]; then
	[ "$(sha linux-$VERSION.tar.xz)" = "$SHA256" ] || { echo "linux-$VERSION.tar.xz: SHA-256 differs" >&2; exit 1; }
	rm -rf src unpacked
	mkdir unpacked
	tar xJf linux-$VERSION.tar.xz -C unpacked --strip-components=1 linux-$VERSION/$ATH/ath11k \
		linux-$VERSION/$ATH/spectral_common.h
	for f in unpacked/$ATH/ath11k/*.[ch] unpacked/$ATH/spectral_common.h; do
		case "$(head -6 "$f")" in
		*"SPDX-License-Identifier: BSD-3-Clause-Clear"*) ;;
		*"Permission to use, copy, modify, and/or distribute this software"*) ;;      # (ISC, spelt out)
		*) echo "kebab-mk-ath11k.sh: $f does not carry the licence expected" >&2; exit 1 ;;
		esac
	done
	mkdir src
	mv unpacked/$ATH/ath11k src/ath11k
	mv unpacked/$ATH/spectral_common.h src/
	rm -rf unpacked
	echo "$VERSION $SHA256" > src/.release
fi

# --- FreeBSD's LinuxKPI and the kernel headers under it, with the donor's patches
FSYS="compat/linuxkpi sys arm64/include net net80211 netinet netinet6 vm kern tools libkern ddb
	security fs/pseudofs crypto opencrypto geom bsm isa cam rpc xdr x86/include ofed/include
	dev/pci dev/ofw dev/fdt dev/acpica dev/usb dev/iicbus dev/backlight
	contrib/ck/include contrib/dev/acpica/include contrib/libnv"
PATCHES=$(cat "$W"/patches/*.patch 2>/dev/null | shasum -a 256 | cut -d' ' -f1)
if [ "$(cat freebsd/.release 2>/dev/null)" != "$FREEBSD $FREEBSD_SHA256 $PATCHES" ]; then
	[ "$(sha freebsd-$FREEBSD-src.txz)" = "$FREEBSD_SHA256" ] || { echo "freebsd-$FREEBSD-src.txz: SHA-256 differs" >&2; exit 1; }
	rm -rf freebsd gen obj
	mkdir freebsd
	tar xJf freebsd-$FREEBSD-src.txz -C freebsd --strip-components=2 usr/src/COPYRIGHT \
		$(for d in $FSYS; do echo usr/src/sys/$d; done)
	for p in "$W"/patches/*.patch; do
		[ -f "$p" ] && patch -s -N -d freebsd -p1 < "$p"
	done
	find freebsd -name '*.orig' -delete
	if find freebsd -name '*.rej' | grep -q .; then echo "kebab-mk-ath11k.sh: a patch did not apply" >&2; exit 1; fi
	echo "$FREEBSD $FREEBSD_SHA256 $PATCHES" > freebsd/.release
fi
S=$B/freebsd/sys

# --- the donor's runtime, with our changes to it (kebab: the join and loss fixes, lx-0001); made
# afresh, and its objects with it, when the donor's files or the patches change
LXPATCHES=$(cat "$W"/src/* lx-patches/*.patch 2>/dev/null | shasum -a 256 | cut -d' ' -f1)
if [ "$(cat lx/.release 2>/dev/null)" != "$LXPATCHES" ]; then
	rm -rf lx obj/lx_*
	mkdir lx
	cp -R "$W"/src lx/src
	for p in lx-patches/*.patch; do
		[ -f "$p" ] && { patch -s -N -d lx -p1 < "$p" || { echo "kebab-mk-ath11k.sh: $p did not apply" >&2; exit 1; }; }
	done
	find lx -name '*.orig' -delete
	if find lx -name '*.rej' | grep -q .; then echo "kebab-mk-ath11k.sh: a patch to the runtime did not apply" >&2; exit 1; fi
	echo "$LXPATCHES" > lx/.release
fi
L=$B/lx/src
[ "$1" = fetch ] && { echo "kebab-mk-ath11k.sh: sources ready: $B/src/ath11k, $S, $L"; exit 0; }

# --- what FreeBSD's build would generate: its device framework's interfaces, empty option headers
if [ ! -d gen ]; then
	mkdir gen
	(
		cd gen
		ln -s $S/arm64/include machine
		for m in kern/device_if.m kern/bus_if.m dev/pci/pci_if.m dev/pci/pci_iov_if.m dev/pci/pcib_if.m \
			dev/iicbus/iicbus_if.m dev/iicbus/iicbb_if.m dev/backlight/backlight_if.m dev/usb/usb_if.m \
			dev/ofw/ofw_bus_if.m; do
			awk -f $S/tools/makeobjops.awk $S/$m -h
		done
		for o in h p q; do awk -f $S/tools/vnode_if.awk $S/kern/vnode_if.src -$o; done
		for o in $(grep -rhoE "opt_[a-z0-9_]+\.h" $S | sort -u) lkpi_iic_if.h; do : > $o; done
		printf '#define INET 1\n#define INET6 1\n' > opt_inet.h
		printf '#define INET6 1\n' > opt_inet6.h
		printf '#define SMP 1\n' > opt_global.h
	)
fi

# --- compile: the driver's files that are built, and the donor's runtime
DRIVER="core hal qmi ce hw fw htc wmi mac reg peer dp dp_rx dp_tx hal_rx hal_tx dbring p2p pci pcic mhi"
CC="clang -target arm64-apple-ios16.5"
CFLAGS="-mkernel -mgeneral-regs-only -fno-builtin -fno-common -ffreestanding -fno-strict-aliasing
	-funsigned-char -nostdinc -std=gnu17 -O2 -g -w
	-D__FreeBSD__=15 -D_KERNEL -DKLD_MODULE -DHAVE_KERNEL_OPTION_HEADERS -include opt_global.h
	-I$W/include -Igen -I$S -I$S/contrib/ck/include
	-I$S/compat/linuxkpi/common/include -I$S/compat/linuxkpi/dummy/include
	-include $S/compat/linuxkpi/common/include/linux/kconfig.h -DLINUXKPI_VERSION=70000"
DFLAGS="-Isrc/ath11k -Isrc -include $W/include/lx_prelude.h -DCONFIG_ATH11K_AHB -DCONFIG_ATH11K_DEBUG
	-DKBUILD_MODNAME=\"ath11k\" -DLX_REDWOOD_LX_H=\"$ABI/hk_lx.h\" -DLX_REDWOOD_QMI_H=\"$ABI/hk_qmi.h\""
mkdir -p obj out
rm -f obj/*.err
compile() {
	local src=$1 obj=$2
	shift 2
	if [ -f "$obj" ] && [ -f "$obj.d" ] && [ -z "$(find $(sed -e 's/^[^:]*://' -e 's/\\$//' "$obj.d") "$0" -newer "$obj" 2>/dev/null | head -1)" ]; then
		return
	fi
	$CC $CFLAGS "$@" -MMD -MF "$obj.d" -c "$src" -o "$obj" 2> "$obj.err" || rm -f "$obj"
}
for f in $DRIVER; do compile src/ath11k/$f.c obj/ath11k_$f.o $DFLAGS & done
for f in "$L"/*.c; do [ -f "$f" ] && compile "$f" obj/lx_$(basename "$f" .c).o $DFLAGS -I$L & done
wait
bad=
for f in obj/*.err; do
	[ -s "$f" ] && [ ! -f "${f%.err}" ] && { echo "--- $(basename "$f" .o.err)"; grep -m6 -A3 "error:" "$f"; bad=1; }
done
[ -z "$bad" ] || exit 1
OBJECTS=$(for f in $DRIVER; do echo obj/ath11k_$f.o; done; for f in "$L"/*.c; do echo obj/lx_$(basename "$f" .c).o; done)

# --- one object; what it still wants is the kernel's (lx_os_*, qmi_*, a few C library names), a stub, or an error
KERNEL="memcmp memcpy memmove memset strcmp strncmp strlen strchr strrchr strlcpy strlcat bzero
	snprintf vsnprintf __stack_chk_fail __stack_chk_guard"
ld -r -arch arm64 $OBJECTS -o out/all.o 2> out/ld.err || { cat out/ld.err; exit 1; }
xcrun llvm-nm -u --format=just-symbols out/all.o | sed 's/^_//' | sort > out/undefined.txt
: > out/stubs.txt
: > out/stubs.s
missing=
for s in $(cat out/undefined.txt); do
	case " $(echo $KERNEL) " in *" $s "*) continue ;; esac
	case $s in
	lx_os_*|qmi_*|hk_qmi_*|section\$*) continue ;;
	ath11k_*|__ath11k_*) ;;
	*) echo "kebab-mk-ath11k.sh: nothing defines $s" >&2; missing=1; continue ;;
	esac
	echo $s >> out/stubs.txt
	printf '\t.globl _%s\n_%s:\n\tadrp x0, 1f@PAGE\n\tadd x0, x0, 1f@PAGEOFF\n\tb _lx_stub\n\t.cstring\n1:\t.asciz "%s"\n\t.text\n\t.p2align 2\n' \
		$s $s $s >> out/stubs.s
done
[ -z "$missing" ] || exit 1
$CC -c out/stubs.s -o out/stubs.o
printf '_lx_diagnostic\n_lx_prepare\n_lx_start\n_lx_stop\n_lx_transmit\n_lx_suspend\n_lx_resume\n_lx_station_lose\n' > out/exported.txt
ld -r -arch arm64 -exported_symbols_list out/exported.txt out/all.o out/stubs.o -o out/ath11k.o 2> out/ld.err ||
	{ cat out/ld.err; exit 1; }
rm -f out/all.o
echo "kebab-mk-ath11k.sh: out/ath11k.o: $(size out/ath11k.o | awk 'NR == 2 { print $1 + $2 + $3 }') bytes of code and data" \
	"from $(echo $DRIVER | wc -w | tr -d ' ') driver files; $(wc -l < out/stubs.txt | tr -d ' ') stubs (out/stubs.txt);" \
	"asks the kernel for $(xcrun llvm-nm -u --format=just-symbols out/ath11k.o | grep -vc 'section\$') names"
