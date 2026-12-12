#!/bin/bash
# Host test of kebab 0085 (tools/patch-kebab-scaler-colour.py): the scaler's colour of an image, its log line, and
# the later looks (queue, thread call, references, dropping), from the patched tree's own KebabScalerColour.h,
# with stand-ins for the kernel's calls, under ASan and UBSan.
# Usage, in an empty directory, with the arm directory of a tree patched through 0085:
#   bash <repo>/tools/host-tests/scaler-colour/build.sh XNU_TREE/iokit/Kernel/arm
set -u
[ $# -eq 1 ] || { echo "usage: build.sh ARM_DIR" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
mkdir -p src && cp "$1/KebabScalerColour.h" "$1/KebabScalerCore.h" "$1/KebabPixelFormat.h" src/ || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-variable -Wno-unused-parameter -Wno-misleading-indentation -Isrc \
    -o ksc-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./ksc-test
