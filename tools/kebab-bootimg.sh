#!/bin/bash
# Assemble a kebab boot_b image the way the fork's working 16 KiB images were laid out:
#
#   Android boot header v2, 4096-byte pages
#   kernel = BootShim (FD_SIZE 0x4600000) + SILICIUM_UEFI.fd, with the FAT payload
#            spliced into the FD's raw payload region at offset 0x300000
#   dtb    = the phone's own live device tree (ABL only hands over the framebuffer with it)
#
# The fork's images were 74,199,040 bytes with a 787,199-byte DTB; this layout gives the same.
#
# usage: kebab-bootimg.sh <SILICIUM_UEFI.fd> <payload.img> <live.dtb> <out.img>
set -euo pipefail
FD=$1 PAYLOAD=$2 DTB=$3 OUT=$4
UEFI=${UNIXNU_UEFI:-$HOME/kebab/Mu-Silicium}
PACK=${PACK_BOOTIMG:-$HOME/kebab/UniXNU-kebab-4k/scripts/pack-bootimg.sh}
[ ! -e "$OUT" ] || { echo "$OUT exists; refusing to overwrite" >&2; exit 1; }

FD_SIZE=$(stat -f %z "$FD" 2>/dev/null || stat -c %s "$FD")
PAYLOAD_SIZE=$(stat -f %z "$PAYLOAD" 2>/dev/null || stat -c %s "$PAYLOAD")
[ "$FD_SIZE" -eq $((0x4600000)) ] || { echo "FD is $FD_SIZE bytes, expected 0x4600000" >&2; exit 1; }
[ "$PAYLOAD_SIZE" -le $((0x4300000)) ] || { echo "payload larger than the 0x4300000 region" >&2; exit 1; }

WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cp "$FD" "$WORK/fd.bin"
# Clear the whole payload region, then write the FAT at its start (conv=notrunc keeps the size).
dd if=/dev/zero of="$WORK/fd.bin" bs=4096 seek=$((0x300000 / 4096)) count=$((0x4300000 / 4096)) conv=notrunc 2>/dev/null
dd if="$PAYLOAD" of="$WORK/fd.bin" bs=4096 seek=$((0x300000 / 4096)) conv=notrunc 2>/dev/null
[ "$(stat -f %z "$WORK/fd.bin" 2>/dev/null || stat -c %s "$WORK/fd.bin")" -eq $((0x4600000)) ]

# pack-bootimg.sh (UniXNU-kebab-4k) compiles BootShim.S with FD_SIZE = the FD size and runs
# mkbootimg.py; it looks for mkbootimg under $UNIXNU/Resources/Scripts, which is Mu-Silicium here.
UNIXNU="$UEFI" UNIXNU_UEFI="$UEFI" sh "$PACK" "$WORK/fd.bin" "$DTB" "$OUT"
