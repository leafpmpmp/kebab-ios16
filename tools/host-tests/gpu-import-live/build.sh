#!/bin/bash
# Host test of kebab 0084 (tools/patch-kebab-gpu-import-live.py) and 0083 under it: every pinned import's pages, by
# writable or not and region kind, looked at when pinned, when freed and at ACCEL?. The patched header's own
# functions, lifted out by extract.py, run against stand-in physical memory, clock, lock and region query, under
# ASan and UBSan. (tools/host-tests/gpu-readonly-live runs on a tree patched through 0083 only.)
# Usage, in an empty directory, with the two headers of a tree patched through 0084:
#   bash <repo>/tools/host-tests/gpu-import-live/build.sh KebabNativeA650Client.h KebabNativeA650Serve.h
set -u
[ $# -eq 2 ] || { echo "usage: build.sh CLIENT_H SERVE_H" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
python3 -I "$H/extract.py" "$1" "$2" . || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-variable -o kim-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kim-test
