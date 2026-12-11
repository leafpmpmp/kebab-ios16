#!/bin/bash
# Host test of kebab 0072's overlay staging and mount (tools/kebab_gpu_overlay.c) against a stand-in VFS, under ASan and UBSan.
# Usage, in an empty directory holding the generation's hios-gpu-overlay-N.bin, hios-gpu-overlay-stage-N.bin and gpu-overlay-N.zlib:
#   bash <repo>/tools/host-tests/gpu-overlay/build.sh N FILE_BYTES     (FILE_BYTES: gpu-overlay-N.json's file_bytes)
#   mkdir run && ./kgo-test hios-gpu-overlay-N.bin hios-gpu-overlay-stage-N.bin gpu-overlay-N.zlib "$PWD/run" > test.log
# Generations 3 to 5 have 8 entries with an empty NativeAdrenoMetal.publish (591 checks).
set -u
[ $# -eq 2 ] || { echo "usage: build.sh GENERATION FILE_BYTES" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
T=$(cd "$H/../.." && pwd)
CF="-std=gnu11 -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-omit-frame-pointer -Wall -Wextra -Werror"
rm -rf stubs overlay.o kshim.o test.o kgo-test
for h in kern/clock.h kern/kalloc.h libkern/crypto/sha2.h libkern/libkern.h libkern/zlib.h mach/mach_time.h pexpert/device_tree.h \
    pexpert/pexpert.h sys/dirent.h sys/errno.h sys/fcntl.h sys/mount_internal.h sys/namei.h sys/param.h sys/proc_internal.h \
    sys/systm.h sys/uio.h sys/vnode_internal.h; do
    mkdir -p "stubs/$(dirname "$h")" && echo '#include "kshim.h"' > "stubs/$h"
done
gcc $CF -Wno-format -Wno-deprecated-declarations -DKEBAB -Istubs -I"$H" -c "$T/kebab_gpu_overlay.c" -o overlay.o || exit 1
gcc $CF -Wno-format-truncation -c "$H/kshim.c" -o kshim.o || exit 1
gcc $CF -Wno-format-truncation -Wno-deprecated-declarations -DKGO_TEST_GENERATION="$1" -DKGO_TEST_FILE_BYTES="$2" -I"$T" -I"$H" \
    -c "$H/test.c" -o test.o || exit 1
gcc -fsanitize=address,undefined overlay.o kshim.o test.o -lz -lcrypto -o kgo-test || exit 1
echo BUILT
