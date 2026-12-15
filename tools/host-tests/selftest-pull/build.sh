#!/bin/bash
# kebab 0102 host test (0101's, with the self-test output's name): bash build.sh PATCHED_TREE WORKDIR (WORKDIR empty or absent). gcc, ASan/UBSan.
# Takes kebab_log_pull.c's request parser and path rule, and KebabGpuAccelOpens.h, from the patched tree;
# then mutants of each, each of which must fail.
set -u
TREE="$1"; W="$2"; HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
cut_pull() {  # cut_pull kebab_log_pull.c OUT
  python3 -I - "$1" "$2" <<'PY'
import sys
t = open(sys.argv[1]).read()
def between(a, b):
    i = t.index(a); j = t.index(b, i)
    return t[i:j]
out = '#define PATH_MOST 160u\n'
assert t.count('#define PATH_MOST       160u') == 1
out += between('static const char *const roots[]', '/* ---- what is said ---- */')
out += between('/* ---- the request ---- */', '/* ---- the listing ---- */')
open(sys.argv[2], 'w').write(out)
PY
}
run() {  # run DIR: builds and runs the test against DIR/pull.inc and DIR/KebabGpuAccelOpens.h
  gcc -std=c11 -O1 -g -Wall -Werror -Wno-unused-function -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I "$1" "$HERE/test.c" -o "$1/test" > "$1/build.log" 2>&1 || { echo "  build failed: $(head -n 3 "$1/build.log")"; return 1; }
  "$1/test" > "$1/run.log" 2>&1
}
mkdir -p "$W/real"
cut_pull "$TREE/bsd/dev/kebab_log_pull.c" "$W/real/pull.inc"
cp "$TREE/iokit/Kernel/arm/KebabGpuAccelOpens.h" "$W/real/"
if run "$W/real"; then tail -n 1 "$W/real/run.log"; else echo "FAIL"; cat "$W/real/build.log" "$W/real/run.log" | head -n 30; exit 1; fi
missed=0
mutant() {  # mutant NAME FILE OLD NEW
  local d="$W/m-$1"
  mkdir -p "$d" && cp "$W/real/pull.inc" "$W/real/KebabGpuAccelOpens.h" "$d/"
  python3 -I - "$d/$2" "$3" "$4" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[2]) != 1:
    raise SystemExit(1)
open(sys.argv[1], 'w').write(t.replace(sys.argv[2], sys.argv[3]))
PY
  if run "$d"; then echo "  mutant $1: NOT caught"; missed=1; else echo "  mutant $1: caught"; fi
}
mutant end-slash pull.inc '"/m2v/cpu-profile.log", ' '"m2v/cpu-profile.log", '
mutant shared-slash pull.inc 'length >= under - 1 + n' 'length >= under + n'
mutant no-prefix pull.inc 'if (length <= under || memcmp(path, profile_under, under) != 0) {' 'if (length <= under) {'
mutant or-not-and pull.inc 'if (!under && !profile_path(path, path_length)) {' 'if (!under || !profile_path(path, path_length)) {'
mutant only-roots pull.inc 'if (!under && !profile_path(path, path_length)) {' 'if (!under) {'
mutant end-name pull.inc '"/m2v-houji-backboardd/cpu-profile.log",' '"/m2v-houji-backboardd/cpu-profile.lo",'
mutant end-offset pull.inc 'memcmp(path + length - n, profile_ends[e], n)' 'memcmp(path + length - n - 1, profile_ends[e], n)'
mutant one-end pull.inc 'for (unsigned e = 0; e < sizeof(profile_ends) / sizeof(profile_ends[0]); e++) {' 'for (unsigned e = 0; e < 1; e++) {'
mutant two-ends pull.inc 'for (unsigned e = 0; e < sizeof(profile_ends) / sizeof(profile_ends[0]); e++) {' 'for (unsigned e = 0; e < 2; e++) {'
mutant pipelines-slash pull.inc '"/m2v/pipelines.log", ' '"m2v/pipelines.log", '
mutant pipelines-name pull.inc '"/m2v-houji-backboardd/pipelines.log",' '"/m2v-houji-backboardd/pipelines.lo",'
mutant pipelines-dropped pull.inc '"/m2v/pipelines.log", "/m2v-houji-backboardd/pipelines.log",' ''
mutant sampler-dropped pull.inc '{ "/m2v/cpu-profile.log", "/m2v-houji-backboardd/cpu-profile.log",' '{'
mutant selftest-slash pull.inc '"/m2v/selftest.bin", ' '"m2v/selftest.bin", '
mutant selftest-name pull.inc '"/m2v-houji-backboardd/selftest.bin" }' '"/m2v-houji-backboardd/selftest.bi" }'
mutant selftest-dropped pull.inc '"/m2v/selftest.bin", "/m2v-houji-backboardd/selftest.bin" }' '"/m2v/selftest.bin" }'
mutant selftest-misspelt pull.inc '"/m2v/selftest.bin", ' '"/m2v/self-test.bin", '
mutant four-ends pull.inc 'for (unsigned e = 0; e < sizeof(profile_ends) / sizeof(profile_ends[0]); e++) {' 'for (unsigned e = 0; e < 4; e++) {'
mutant rows-48 KebabGpuAccelOpens.h 'KGA_TABLE_ROWS = 64,' 'KGA_TABLE_ROWS = 48,'
mutant rows-63 KebabGpuAccelOpens.h 'if (row >= KGA_TABLE_ROWS) {' 'if (row >= KGA_TABLE_ROWS - 1) {'
[ $missed = 0 ] && echo "mutants: all caught" || { echo "FAIL mutants"; exit 1; }
