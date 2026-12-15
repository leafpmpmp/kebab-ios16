#!/bin/bash
# kebab hj-0027 host test: our MTLTextureLayout's ASTC block copy against Metal's own answers.
#   1. layout_check.cc (gcc, ASan, UBSan) runs apple-answers.txt's 36 cases through the patched BlockTextureMemory.h: the
#      blocks copied must match Apple's block for block, and the journal's verdict for the old rules (blockRefusal(...,
#      true)) must match what the old header did, case by case.
#   2. Mutants of the patched header, each of which must make layout_check fail.
#   3. check.py: the trace's wiring through the plug-in (frontend, layout, build script), and its mutants.
#   apple-answers.txt is apple-probe.sh's output on an Apple GPU (macOS Metal has the same layout SPI as iOS).
#
# bash test.sh OLD NEW WORKDIR
#   OLD, NEW   houji trees before and after hj-0027
#   WORKDIR    empty or absent
set -u
OLD="$1/graphics/metal/AdrenoMetal"; NEW="$2/graphics/metal/AdrenoMetal"; NEWTREE="$2"; W="$3"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
FLAGS=(-std=c++17 -O1 -g -Wall -Wextra -Wno-misleading-indentation -Werror -fsanitize=address,undefined -fno-sanitize-recover=all)

# build NAME DIR: layout_check over DIR's headers (the old header always OLD's)
build() {
  g++ "${FLAGS[@]}" -I"$2" -DOLD_BLOCK_HEADER="\"$OLD/BlockTextureMemory.h\"" "$HERE/layout_check.cc" "$HERE/old_layout.cc" \
      -o "$W/$1" > "$W/$1.build.log" 2>&1
}
build real "$NEW" || { cat "$W/real.build.log"; echo "FAIL: build"; exit 1; }
"$W/real" "$HERE/apple-answers.txt" > "$W/real.log" 2>&1
last=$(tail -n 1 "$W/real.log")
echo "real: $last"
[ "$last" = "PASS 36 cases" ] || { grep FAIL "$W/real.log"; exit 1; }
# The case that splits the two snapshot sizes, under the old rules.
grep -q '^846 1827 image-floor .* now=ok before=image$' "$W/real.log" &&
grep -q '^1125 2436 image-floor .* now=ok before=ok$' "$W/real.log" || { echo "FAIL: image-floor verdicts"; exit 1; }

# Mutants: name, old text, new text (each must occur once in NEW/BlockTextureMemory.h).
MUTANTS=(
  "bytes per image looked at"    "copy(l.blocks,texture,linear,offset,row,0,"   "copy(l.blocks,texture,linear,offset,row,image,"
  "block count rounded down"     ",r.width/l.bw+(r.width%l.bw!=0),r.height"      ",r.width/l.bw,r.height"
  "origin rounded up"            "const Region blocks={r.x/l.bw,"               "const Region blocks={(r.x+l.bw-1)/l.bw,"
  "last block refused"           "bw>across-bx)return"                          "bw>=across-bx)return"
  "old rules without the image"  "if(last>linearImage)return \"image\";"        ""
  "old rules take rounded width" "if(r.width>l.width-r.x || "                   "if("
  "old rules take any origin"    "if(r.x%l.bw || r.y%l.bh || "                  "if("
)
missed=0; n=0
for ((i=0; i<${#MUTANTS[@]}; i+=3)); do
  name=${MUTANTS[i]}; n=$((n+1)); d="$W/mutant$n"; mkdir -p "$d"
  cp "$NEW/LinearTextureMemory.h" "$d/"
  python3 -I - "$NEW/BlockTextureMemory.h" "$d/BlockTextureMemory.h" "${MUTANTS[i+1]}" "${MUTANTS[i+2]}" <<'PY' || { echo "FAIL: mutant '$name' does not apply"; exit 1; }
import sys
src, dst, old, new = sys.argv[1:]
s = open(src).read()
if s.count(old) != 1: sys.exit(1)
open(dst, 'w').write(s.replace(old, new))
PY
  if build "mutant$n" "$d" && "$W/mutant$n" "$HERE/apple-answers.txt" > "$W/mutant$n.log" 2>&1; then
    echo "MISSED: $name"; missed=$((missed+1))
  else
    echo "caught: $name"
  fi
done
echo "$((n-missed)) of $n mutants caught"
[ $missed -eq 0 ] || exit 1
python3 -I "$HERE/check.py" "$NEWTREE" > "$W/check.log" 2>&1 || { cat "$W/check.log"; echo "FAIL: check.py"; exit 1; }
head -n 1 "$W/check.log"; tail -n 1 "$W/check.log"
echo "hj-0027 host test PASS"
