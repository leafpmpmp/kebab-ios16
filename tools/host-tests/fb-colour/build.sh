#!/bin/bash
# kebab 0100 host test: bash build.sh PATCHED_TREE WORKDIR (WORKDIR empty or absent). gcc with ASan and UBSan.
#  1. test.c against the patched tree's KebabFramebufferColour.h: synthetic panels read row by row through a
#     wider pitch, as the kernel reads the panel.
#  2. Mutants of the header, each of which must fail test.c.
#  3. check.py: FBCOLOR?'s wiring in kebab_usb.c and KebabFramebuffer.cpp, with its own mutants.
set -u
TREE="$1"; W="$2"; HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
H="$TREE/iokit/Kernel/arm/KebabFramebufferColour.h"
[ -f "$H" ] || { echo "no header in the tree"; exit 1; }
build() {  # build DIR: test.c against DIR/KebabFramebufferColour.h
	gcc -std=c11 -Wall -Wextra -Werror -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
	    -I "$1" -o "$1/test" "$HERE/test.c" 2>"$1/cc.log" && "$1/test" > "$1/run.log" 2>&1
}
mkdir "$W/real" && cp "$H" "$W/real/"
build "$W/real"; ok=$?; tail -n 1 "$W/real/run.log" 2>/dev/null; [ $ok -eq 0 ] || { cat "$W/real/cc.log"; echo "the real header fails"; exit 1; }
fails=0; n=0
mutant() {  # name, text, replacement (the text must occur exactly once)
	n=$((n + 1)); d="$W/m$n"; mkdir "$d"
	python3 -I -c "import sys;p,a,b=sys.argv[1:4];t=open(p).read();assert t.count(a)==1,a;open(sys.argv[4],'w').write(t.replace(a,b))" \
	    "$H" "$2" "$3" "$d/KebabFramebufferColour.h" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
	if build "$d"; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
mutant "spread one less" 'if (hi - lo <= KFC_SPREAD) {' 'if (hi - lo < KFC_SPREAD) {'
mutant "bins of 64" '(r + g + b) / 3u >> 5' '(r + g + b) / 3u >> 6'
mutant "r-g reversed" '(int64_t)r - (int64_t)g' '(int64_t)g - (int64_t)r'
mutant "red and blue swapped" 'uint32_t b = w & 0xffu, g = (w >> 8) & 0xffu, r = (w >> 16) & 0xffu;' 'uint32_t r = w & 0xffu, g = (w >> 8) & 0xffu, b = (w >> 16) & 0xffu;'
mutant "exact inverted" 'st->exact[bin] += hi == lo;' 'st->exact[bin] += hi != lo;'
mutant "columns by height" '(uint64_t)x * KFC_COLS / width' '(uint64_t)x * KFC_COLS / height'
mutant "every row" 'if (y % KFC_STEP != 0 || width == 0 || y >= height) {' 'if (width == 0 || y >= height) {'
mutant "every column" 'x += KFC_STEP)' 'x += 1)'
mutant "white any channel" 'st->white += (r & g & b) == 0xffu;' 'st->white += (r | g | b) == 0xffu;'
mutant "mean truncated" 'return s >= 0 ? (s + d / 2) / d : -((-s + d / 2) / d);' 'return s / d;'
mutant "cell mean truncated" '(uint32_t)((c[channel] + c[3] / 2) / c[3])' '(uint32_t)(c[channel] / c[3])'
mutant "rows by width" '(uint64_t)y * KFC_ROWS / height' '(uint64_t)y * KFC_ROWS / width'
mutant "black any channel" 'st->black += (r | g | b) == 0;' 'st->black += (r & g & b) == 0;'
echo "$n header mutants run"
python3 -I "$HERE/check.py" "$TREE" || fails=1
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
