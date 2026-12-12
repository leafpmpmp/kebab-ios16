#!/bin/bash
# Host test of kebab 0083 (tools/patch-kebab-gpu-readonly-live.py): the pinned read-only imports' pages looked at when
# pinned, when freed and at ACCEL?. The patched header's own functions, lifted out by extract.py, run against stand-in
# physical memory, clock and lock, under ASan and UBSan.
# Usage, in an empty directory, with the two headers of a tree patched through 0083:
#   bash <repo>/tools/host-tests/gpu-readonly-live/build.sh KebabNativeA650Client.h KebabNativeA650Serve.h
# On a tree patched through 0084 use tools/host-tests/gpu-import-live, which exercises 0083's functions as well.
set -u
[ $# -eq 2 ] || { echo "usage: build.sh CLIENT_H SERVE_H" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
python3 -I "$H/extract.py" "$1" "$2" extracted.inc || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-variable -o kro-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kro-test
