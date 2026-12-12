#!/bin/bash
# Host test of kebab 0089's storage counters (tools/kebab_ufs_stats.h, which tools/patch-kebab-ufs-stats.py
# copies to bsd/dev/): each kind of command and its size bucket, the lock, APFS and cryptex file requests,
# the snapshot, every report line (with a 1 us tick and with the phone's 19.2 MHz timebase), the largest
# figures and short buffers, and 8 threads at once. Under ASan and UBSan, then again under TSan; the header
# must also compile as C++ (KebabBlockStorageDevice.cpp includes it). Then each mutation in MUTANTS is
# applied to a copy of the header and must fail the test.
# Usage, in an empty directory:  bash <repo>/tools/host-tests/ufs-stats/build.sh [HEADER]
set -u
H=$(cd "$(dirname "$0")" && pwd)
HEADER=${1:-$H/../../kebab_ufs_stats.h}
mkdir -p src mut || exit 1
cp "$HEADER" src/kebab_ufs_stats.h || exit 1
cp "$H/test.c" test.c || exit 1
FLAGS="-std=gnu11 -O1 -g -Wall -Wextra -Werror -Wconversion -Wsign-conversion -Wshadow -Wno-format-truncation -pthread -include stdint.h -include stdbool.h -include stddef.h"
cc $FLAGS -fsanitize=address,undefined -fno-sanitize-recover=undefined -Isrc -o stats-test test.c || exit 1
./stats-test || exit 1
cc $FLAGS -fsanitize=thread -Isrc -o stats-tsan test.c || exit 1
./stats-tsan > /dev/null || exit 1
printf '#include <cstdint>\n#include <cstddef>\n#include <cstdio>\nextern "C" {\n#include "kebab_ufs_stats.h"\n}\nint main() { kus_note_lock(&kebab_ufs_counters, true, 1); return 0; }\n' > cxx.cc
c++ -std=gnu++17 -fsyntax-only -Wall -Wextra -Werror -Isrc cxx.cc || exit 1
echo "C++: compiles"
# Each mutation: the header's text, then what replaces it.
MUTANTS=(
  'bytes <= (4u << 10) ? 0'                 'bytes < (4u << 10) ? 0'
  'op == 0x35 ? KUS_SYNC'                   'op == 0x35 ? KUS_OTHER'
  '	if (completed) {'                       '	if (1) {'
  '&s->media[write ? 1 : 0]'                '&s->media[write ? 0 : 1]'
  'if (slot >= KUS_FILES)'                  'if (slot > KUS_FILES)'
  '	if (xts) {'                             '	if (1) {'
  'i < sizeof(*s) / sizeof(uint64_t); i++'  'i + 1 < sizeof(*s) / sizeof(uint64_t); i++'
  'while (value > seen &&'                  'while (value < seen &&'
  'begin ? begin : 1, false'                'begin, false'
  '(uint64_t)((unsigned __int128)busy * 1000 / span)' '(busy * 1000 / span)'
  'kus_add(&s->lock_wait, 0, ticks);'       'kus_add(&s->lock_wait, 0, ticks); kus_add(&s->lock_wait, 0, 0);'
)
caught=0; total=0
for ((i = 0; i < ${#MUTANTS[@]}; i += 2)); do
  total=$((total + 1))
  python3 -I - src/kebab_ufs_stats.h mut/kebab_ufs_stats.h "${MUTANTS[i]}" "${MUTANTS[i+1]}" <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
assert t.count(sys.argv[3]) == 1, 'mutation site not found once: ' + sys.argv[3]
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  if cc $FLAGS -Wno-error -w -fsanitize=address,undefined -fno-sanitize-recover=undefined -Imut -o mut-test test.c 2>/dev/null &&
     timeout 60 ./mut-test > /dev/null 2>&1; then
    echo "MUTANT SURVIVED: ${MUTANTS[i]} -> ${MUTANTS[i+1]}"
  else
    caught=$((caught + 1))
  fi
done
echo "mutants caught: $caught of $total"
[ "$caught" -eq "$total" ]
