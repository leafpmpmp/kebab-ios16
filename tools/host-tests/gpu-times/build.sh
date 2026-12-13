#!/bin/bash
# Host test of kebab 0093 (tools/patch-kebab-gpu-times.py): each fence's queue, bubble and run from its submission
# and retirement times, the waits' wake and late times, the submissions' detect and host times, and the report's
# lines. The patched headers' own code, lifted out by extract.py (which also checks its calls are in place), runs
# against hand-worked timings and a model of an in-order GPU, under ASan and UBSan.
# Usage, in an empty directory, with the three headers of a tree patched through 0093:
#   bash <repo>/tools/host-tests/gpu-times/build.sh KebabNativeA650Fence.h KebabNativeA650Client.h KebabNativeA650Serve.h
set -u
[ $# -eq 3 ] || { echo "usage: build.sh FENCE_H CLIENT_H SERVE_H" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
python3 -I "$H/extract.py" "$1" "$2" "$3" . || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-variable -o kgt-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kgt-test
