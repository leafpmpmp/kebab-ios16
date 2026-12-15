#!/bin/bash
# kebab hj-0029 host test, run on the Mac: NativeSourceTrace.h's region and stack readers by mac_region_test.cc, built
# plain and with the address and undefined-behaviour sanitizers; then mutants of the readers, each of which must make a
# check fail. Prints no path but masked ones.
#
# bash mac-test.sh HEADER WORKDIR
set -u
H="$1"; W="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
U=$(uuidgen)
mkdir -p "$W/$U" && dd if=/dev/zero of="$W/$U/region.bin" bs=16384 count=4 2>/dev/null
mask() { sed -e "s|/Users/[^/ ]*|~|g" -e "s|/var/folders/[^ ]*|/var/folders/…|g" -e "s|/private/var/folders/[^ ]*|/var/folders/…|g"; }
run() {  # run NAME DIR FLAGS
  xcrun clang++ -std=c++17 -O1 -g -Wall -Wextra -Werror $3 -I"$2" "$HERE/mac_region_test.cc" -o "$W/$1.bin" > "$W/$1.build.log" 2>&1 \
    || { echo "build failed"; return; }
  "$W/$1.bin" "$W/$U/region.bin" > "$W/$1.run.log" 2>&1
  grep '^source trace region: ' "$W/$1.run.log" | tail -n 1 || echo "crash"
}
mkdir -p "$W/real" && cp "$H" "$W/real/NativeSourceTrace.h"
for flags in "" "-fsanitize=address,undefined -fno-sanitize-recover=all"; do
  out=$(run real "$W/real" "$flags")
  echo "real (${flags:-plain}): $out" | cut -c1-60
  case "$out" in "source trace region: "*" checks passed") ;; *) grep '^FAIL' "$W/real.run.log" | mask; echo "FAIL: the real readers failed"; exit 1;; esac
done
missed=0
mutant() {  # mutant NAME OLD NEW
  mkdir -p "$W/m-$1"
  python3 -I - "$H" "$W/m-$1/NativeSourceTrace.h" "$2" "$3" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  local out; out=$(run "m-$1" "$W/m-$1" "")
  case "$out" in
    *" checks FAILED") echo "  mutant $1: caught ($(grep -m1 '^FAIL' "$W/m-$1.run.log" | cut -c1-70 | mask))";;
    *) echo "  mutant $1: NOT caught ($out)"; missed=1;;
  esac
}
mutant no-submap '      depth = d + 1;' '      return r;'
mutant region-above '    if (at > (mach_vm_address_t)(uintptr_t)p || (mach_vm_address_t)(uintptr_t)p - at >= size) return r;' '    (void)size;'
mutant tag-dropped '    r.tag = info.user_tag;' '    r.tag = 0;'
mutant share-as-private '    r.share = info.share_mode;' '    r.share = SM_PRIVATE;'
mutant refs-dropped '    r.refs = info.ref_count;' '    r.refs = 1;'
mutant offset-from-zero '(unsigned long long)((uint64_t)(uintptr_t)p - r.start)' '(unsigned long long)((uint64_t)(uintptr_t)p)'
mutant path-unmasked '  return "file=" + maskPath(path);' '  return "file=" + std::string(path);'
mutant path-for-anonymous '  if (!region(p).external) return "";' ''
mutant file-mark-always '(r.external ? " file=+" : " file=-")' '" file=-"'
mutant path-in-region '(r.external ? " file=+" : " file=-")' '(r.external ? [&] {char b[1025] = {}; proc_regionfilename(getpid(), (uint64_t)(uintptr_t)p, b, 1024); return std::string(" file=") + b;}() : std::string(" file=-"))'
mutant own-frame-kept '  for (int i = 1; i < n; i++)   // frame 0' '  for (int i = 0; i < n; i++)   // frame 0'
mutant full-path-name '    name = name ? name + 1 : info.dli_fname;' '    name = info.dli_fname;'
mutant top-bits-kept '  address &= ((uintptr_t)1 << 47) - 1;' ''
mutant offset-absolute '(unsigned long long)(address - (uintptr_t)info.dli_fbase)' '(unsigned long long)address'
[ $missed = 0 ] && echo "PASS: every mutant caught" || { echo "FAIL: a mutant was missed"; exit 1; }
