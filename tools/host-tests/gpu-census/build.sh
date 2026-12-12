#!/bin/bash
# Host test of kebab 0087 (tools/patch-kebab-gpu-census.py): the decoder's per-connection counts through real
# calls on a model core (allocations, imports, frees, a full table, the core's refusals, a table not grown, the
# close), the census (sizes, commonest sizes, the sort) and its five lines' lengths, and the crash lines' file
# names (kebab_runtime_file(), lifted out of kern_exit.c), under ASan and UBSan.
# Usage, in an empty directory, with a tree patched through 0087:
#   bash <repo>/tools/host-tests/gpu-census/build.sh XNU_TREE
set -u
[ $# -eq 1 ] || { echo "usage: build.sh XNU_TREE" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
T=$1
mkdir -p src/kern || exit 1
cp "$T/iokit/Kernel/arm/KebabGpuAbiDecoder.h" "$T/iokit/Kernel/arm/KebabGpuCensus.h" src/ || exit 1
cp "$T/osfmk/kern/kebab_gpu_abi.h" src/kern/ || exit 1
python3 -I - "$T/bsd/kern/kern_exit.c" src/runtime_file.inc <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
a = 'static void\nkebab_runtime_file('
assert t.count(a) == 1, a
i = t.index(a)
j = t.index('\n}\n', i) + 3
open(sys.argv[2], 'w').write(t[i:j])
PY
cp "$H/test.cpp" test.cpp
g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-parameter -Wno-missing-field-initializers -Isrc -o kgc-test test.cpp || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kgc-test
