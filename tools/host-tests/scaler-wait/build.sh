#!/bin/bash
# Host test of kebab 0086 (tools/patch-kebab-scaler-wait.py): what the scaler hands the GPU core's wait, what it
# keeps of the answer, and its log line, from the patched tree's own KebabScalerWait.h and KebabGpuSurfaceNote.h,
# with stand-ins for the kernel's calls, under ASan and UBSan.
# Usage, in an empty directory, with the arm directory of a tree patched through 0086:
#   bash <repo>/tools/host-tests/scaler-wait/build.sh XNU_TREE/iokit/Kernel/arm
set -u
[ $# -eq 1 ] || { echo "usage: build.sh ARM_DIR" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
mkdir -p src && cp "$1/KebabScalerWait.h" "$1/KebabGpuSurfaceNote.h" src/ || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Isrc -o ksw-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./ksw-test
