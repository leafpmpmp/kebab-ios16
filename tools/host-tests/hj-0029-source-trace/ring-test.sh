#!/bin/bash
# kebab hj-0029 host test: NativeSourceTrace.h's plain C++ by ring_test.cc, built with the address and undefined-behaviour
# sanitizers and again with the thread sanitizer; then mutants of the header, each of which must make a check (or a
# sanitizer) fail.
#
# bash ring-test.sh HEADER WORKDIR
#   HEADER   the patched graphics/metal/AdrenoMetal/NativeSourceTrace.h
#   WORKDIR  empty or absent
set -u
H="$1"; W="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }

# run NAME DIR SAN: build ring_test.cc over DIR/NativeSourceTrace.h with SAN (asan or tsan) and run it; prints its last line
run() {
  local flags
  case "$3" in asan) flags="-fsanitize=address,undefined -fno-sanitize-recover=all";; tsan) flags="-fsanitize=thread";; esac
  g++ -std=c++17 -O1 -g -Wall -Wextra -Werror $flags -I"$2" "$HERE/ring_test.cc" -o "$W/$1.bin" -lpthread > "$W/$1.build.log" 2>&1 \
    || { echo "build failed"; return; }
  TSAN_OPTIONS=halt_on_error=1 timeout 300 "$W/$1.bin" > "$W/$1.run.log" 2>&1
  local status=$?
  if [ $status = 0 ]; then grep '^source trace ring: ' "$W/$1.run.log" | tail -n 1
  elif grep -q 'checks FAILED' "$W/$1.run.log"; then grep '^source trace ring: ' "$W/$1.run.log" | tail -n 1
  else echo "sanitizer or crash: exit $status"; fi
}
mkdir -p "$W/real" && cp "$H" "$W/real/NativeSourceTrace.h"
for san in asan tsan; do
  out=$(run "real-$san" "$W/real" $san)
  echo "real ($san): $out"
  case "$out" in "source trace ring: "*" checks passed") ;; *) grep '^FAIL' "$W/real-$san.run.log"; echo "FAIL: the real header failed"; exit 1;; esac
done

missed=0
mutant() {  # mutant NAME SAN OLD NEW: a check or the sanitizer must fail
  mkdir -p "$W/m-$1"
  python3 -I - "$H" "$W/m-$1/NativeSourceTrace.h" "$3" "$4" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  local out; out=$(run "m-$1" "$W/m-$1" "$2")
  case "$out" in
    *" checks FAILED") echo "  mutant $1: caught ($(grep -m1 '^FAIL' "$W/m-$1.run.log" | cut -c1-80))";;
    "sanitizer or crash"*) echo "  mutant $1: caught ($out)";;
    *) echo "  mutant $1: NOT caught ($out)"; missed=1;;
  esac
}
mutant watched-swapped asan 'kWatchedWidth = 846, kWatchedHeight = 1827' 'kWatchedWidth = 1827, kWatchedHeight = 846'
mutant uuid-kept asan '    if (uuidAt(s, i)) {' '    if (false && uuidAt(s, i)) {'
mutant hex-15 asan 'if (digits >= 16) {' 'if (digits >= 15) {'
mutant container-kept asan 'if (s.compare(0, n, c[0]) == 0) {' 'if (false) {'
mutant space-kept asan '(c > 0x20 && c < 0x7f)' '(c >= 0x20 && c < 0x7f)'
mutant long-path asan 'if (out.size() > 240)' 'if (out.size() > 2400)'
mutant sampled-twice asan '      if (e->sample[i].object == t.object) return;' '      if (false) return;'
mutant sampled-past-8 asan 'if (e->sampled < 8)' 'if (e->sampled < 9)'
mutant copies-past-2 asan 'if (e->copies < 2) {' 'if (e->copies < 3) {'
mutant more-unmarked asan '      e->moreSampled = 1;' '      e->moreSampled = 0;'
mutant overwritten-fed asan 'return e.seq == seq ? &e : nullptr;' 'return &e;'
mutant written-again asan '      e.written = true;' '      (void)e.written;'
mutant span-from asan 'if (e.us < from || e.us > to) continue;' 'if (e.us < from / 2 || e.us > to) continue;'
mutant limit-plus-one asan 'if (lines.size() >= limit) {' 'if (lines.size() > limit) {'
mutant span-wraps asan 'now > kSpanUs ? now - kSpanUs : 0' 'now - kSpanUs'
mutant dumps-uncapped asan 'if (dumps_ >= kMaxDumps || lines_ >= kMaxLines) {' 'if (lines_ >= kMaxLines) {'
mutant lines-uncapped asan 'kMaxLines - lines_,' 'kMaxLines,'
mutant traced-unmarked asan '  if (e.traced) s += " traced";' ''
mutant unlocked-begin tsan '    std::lock_guard<std::mutex> lock(lock_);
    const uint64_t seq = next_++;' '    const uint64_t seq = next_++;'
mutant unlocked-sampled tsan '    std::lock_guard<std::mutex> lock(lock_);
    Entry *e = at(seq);
    if (!e) return;
    for' '    Entry *e = at(seq);
    if (!e) return;
    for'
[ $missed = 0 ] && echo "PASS: every mutant caught" || { echo "FAIL: a mutant was missed"; exit 1; }
