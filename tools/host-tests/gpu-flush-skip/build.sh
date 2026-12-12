#!/bin/bash
# Host test of kebab 0091 (tools/patch-kebab-gpu-flush-skip.py): the wait side's flush of an import skipped when
# no fence retired since its last whole flush began, and the flushes' and waits' counts. The patched headers' own
# code, lifted out by extract.py, runs against a model of the GPU's writes and the CPU's cache, under ASan and UBSan.
# Usage, in an empty directory, with the two headers of a tree patched through 0091:
#   bash <repo>/tools/host-tests/gpu-flush-skip/build.sh KebabNativeA650Client.h KebabNativeA650Serve.h
set -u
[ $# -eq 2 ] || { echo "usage: build.sh CLIENT_H SERVE_H" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
python3 -I "$H/extract.py" "$1" "$2" . || exit 1
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-variable -o kfs-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kfs-test
