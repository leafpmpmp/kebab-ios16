#!/bin/bash
# Host test of kebab 0094 and 0095 (tools/patch-kebab-gpu-perf.py, tools/patch-kebab-gpu-perf-split.py): GPUPERF's words on a CP model, its reading and lines,
# under ASan and UBSan, then four mutants of the header, each of which must fail.
# Usage, in an empty directory:
#   bash <repo>/tools/host-tests/gpu-perf/build.sh KebabNativeA650Perf.h KebabA650CpCore.h MESA_COUNTABLES_INC
# KebabNativeA650Perf.h from a tree patched through 0095 (tools/KebabNativeA650Perf.h is 0094's; 0095 edits it); KebabA650CpCore.h from the same tree (osfmk/kern);
# MESA_COUNTABLES_INC generated from Mesa's a6xx_perfcntrs.xml (each countable's name and value, see test.cpp).
set -u
[ $# -eq 3 ] || { echo "usage: build.sh PERF_H CPCORE_H MESA_COUNTABLES_INC" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
cp "$1" KebabNativeA650Perf.h.orig
cp "$3" mesa_countables.inc
cp "$H/test.cpp" test.cpp
# The CP's packet headers, lifted as they are
python3 -I - "$2" > cp.inc <<'EOF' || exit 1
import re, sys
t = open(sys.argv[1]).read()
out = []
for name in ('KCPOdd', 'KCPType4', 'KCPType7'):
    m = re.search(r'static inline uint32_t ' + name + r'\(uint32_t[^\n]*\n\{[^\n]*\}\n', t)
    assert m, name
    out.append(m.group(0))
print('#include <cstdint>\n' + ''.join(out))
EOF
build() {
    g++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
        -Wno-unused-function -Wno-unused-variable -I. -o kpf-test test.cpp
}
cp KebabNativeA650Perf.h.orig KebabNativeA650Perf.h
build || exit 1
ASAN_OPTIONS=detect_leaks=0 ./kpf-test || exit 1
# Mutants: each must build and fail
mutant() {
    local what=$1 from=$2 to=$3
    python3 -I - KebabNativeA650Perf.h.orig KebabNativeA650Perf.h "$from" "$to" <<'EOF' || exit 1
import sys
t = open(sys.argv[1]).read()
assert t.count(sys.argv[3]) == 1, sys.argv[3]
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
EOF
    build || { echo "mutant '$what' did not build" >&2; exit 1; }
    if ASAN_OPTIONS=detect_leaks=0 ./kpf-test > mutant.out 2>&1; then
        echo "mutant '$what' was NOT caught" >&2
        exit 1
    fi
    echo "mutant '$what' caught"
}
mutant "SP_SEL_0 written" '{"sp", 0xae10, 0x04a6, 1, 23}' '{"sp", 0xae10, 0x04a6, 0, 23}'
mutant "UCHE selects one low" '{"uche", 0x0e1c, 0x0476, 0, 12}' '{"uche", 0x0e1b, 0x0476, 0, 12}'
mutant "counters read 32-bit apart" 'kpf_groups[g].ctr + 2 * (kpf_groups[g].first + k)' 'kpf_groups[g].ctr + (kpf_groups[g].first + k)'
mutant "TP's L1 misses as requests" '{3, 7, "l1_miss"}' '{3, 6, "l1_miss"}'
mutant "no second wait for idle" '    w[n++] = KCPType7(KPF_OP_WAIT_FOR_IDLE, 0);
    return n;' '    return n;'
cp KebabNativeA650Perf.h.orig KebabNativeA650Perf.h
echo "gpu-perf host test and mutants: done"
