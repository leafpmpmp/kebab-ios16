#!/bin/bash
# kebab hj-0028 host test: the ASTC check (houji's NativeAstcBlocks.rs, NativeAstcCheck.rs, astc_read.ll and the frontend's
# wiring), as patched.
#   1. blocks_host.rs (rustc, no GPU): hand-made blocks, one per rule; Apple's decoder's answers for make-blocks.py's
#      22,388 blocks (apple-answers.bin, from apple-blocks.m on an Apple M5 Max): the classifier must call a block the
#      error colour exactly where Apple decodes it to opaque magenta (HDR endpoints and HDR void-extent blocks counted, not
#      judged: Apple's GPUs decode the HDR profile, the phone's the LDR one); the statistics. Then mutants of the classifier.
#   2. astc_check_host.rs through the runtime on lavapipe, with the kernel assembled by llvm-as: the kernel's grids, the
#      startup check's read at the three sizes, a snapshot's check. Then mutants of NativeAstcCheck.rs.
#   3. check.py: the wiring through the frontend, the bridge's header and module, the kernel and the build script, and
#      its mutants.
#
# bash test.sh HOUJI_TREE WS WORKDIR
#   HOUJI_TREE  houji after hj-0028
#   WS          a metal2vulkan workspace (the phone's runtime, m2v-hj0023) whose runtime crate lists the example
#               astc_check_host (this directory's astc_check_host.rs, as examples/astc_check_host.rs), which includes
#               examples/astc_check/NativeAstcCheck.rs. On this PC, a copy of the Mac's m2v-hj0023 crates whose runtime
#               crate's macOS-only dev-dependencies (block2, objc2) are dropped: the offline vendor folder lacks them, and
#               the library does not use them.
#   WORKDIR     empty or absent
# Needs lavapipe (vulkan-swrast), llvm-as and rustc; cargo runs offline.
set -u
TREE="$1"; WS="$2"; W="$3"
HERE="$(cd "$(dirname "$0")" && pwd)"
BRIDGE="$TREE/graphics/metal/AdrenoMetal/bridge"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
LVP=/usr/share/vulkan/icd.d/lvp_icd.json
[ -f "$LVP" ] || { echo "no lavapipe"; exit 1; }
cmp -s "$HERE/astc_check_host.rs" "$WS/crates/metal2vulkan-runtime/examples/astc_check_host.rs" || { echo "the workspace's astc_check_host.rs is not this one"; exit 1; }
python3 -I "$HERE/make-blocks.py" "$W/blocks.bin" > /dev/null
[ "$(sha256sum "$W/blocks.bin" | cut -c1-16)" = ab9b963c67786600 ] || { echo "the blocks are not the ones Apple answered"; exit 1; }
missed=0

# mutant FILE NAME OLD NEW OUT: OUT is FILE with OLD (once) replaced by NEW
mutate() {
  python3 -I - "$1" "$5" "$3" "$4" <<'PY'
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
}

# 1. The classifier.
blocks() {  # blocks NAME FILE: build blocks_host over FILE, run it; prints its last line
  mkdir -p "$W/$1" && cp "$HERE/blocks_host.rs" "$W/$1/" && cp "$2" "$W/$1/NativeAstcBlocks.rs"
  rustc --edition 2021 -O "$W/$1/blocks_host.rs" -o "$W/$1/blocks_host" > "$W/$1.build.log" 2>&1 || { echo "build failed"; return; }
  "$W/$1/blocks_host" "$W/blocks.bin" "$HERE/apple-answers.bin" > "$W/$1.log" 2>&1
  grep '^astc blocks host: ' "$W/$1.log" | tail -n 1
}
real=$(blocks blocks-real "$BRIDGE/NativeAstcBlocks.rs")
echo "blocks: $real"
case "$real" in "astc blocks host: "*" checks passed") ;; *) grep '^FAIL' "$W/blocks-real.log" | head; echo "FAIL: the classifier"; exit 1;; esac
grep '^apple:' "$W/blocks-real.log"
bmutant() {  # bmutant NAME OLD NEW
  mutate "$BRIDGE/NativeAstcBlocks.rs" "$1" "$2" "$3" "$W/bm-$1.rs" || { echo "  mutant $1: not applied"; missed=1; return; }
  local out; out=$(blocks "bm-$1" "$W/bm-$1.rs")
  case "$out" in
    *" checks FAILED") echo "  mutant $1: caught ($(grep -m1 '^FAIL' "$W/bm-$1.log" | cut -c1-90))";;
    *) echo "  mutant $1: NOT caught ($out)"; missed=1;;
  esac
}
bmutant void-marker 'if mode & 0x1ff == 0x1fc {' 'if mode & 0xff == 0xfc {'
bmutant reserved-bits 'if bits(block, 10, 2) != 3 {' 'if bits(block, 10, 2) == 0 {'
bmutant extent-ends '(s0 >= s1 || t0 >= t1)' '(s0 > s1 || t0 > t1)'
bmutant hdr-bit 'if mode & 0x200 != 0 { Class::VoidHdr }' 'if mode & 0x400 != 0 { Class::VoidHdr }'
bmutant grid-case-1 '1 => (columns, rows) = (b + 8, a + 2),' '1 => (columns, rows) = (b + 2, a + 2),'
bmutant grid-rows 'if columns > 4 || rows > 4 || weights > 64 {' 'if columns > 4 || weights > 64 {'
bmutant weight-bits-floor '(24..=96)' '(16..=96)'
bmutant dual-four 'if dual && partitions == 4 {' 'if dual && partitions == 5 {'
bmutant cem-high-bits 'let extra = 3 * partitions - 4;' 'let extra = 3 * partitions - 3;'
bmutant cem-m-bits '((all >> (2 + partitions + 2 * i)) & 3)' '((all >> (2 + partitions + i)) & 3)'
bmutant values-18 'if values > 18 {' 'if values > 24 {'
bmutant colour-bits-floor 'sequence_bits(values, 4) >' 'sequence_bits(values, 1) >'
bmutant trits '(8 * count + 4) / 5' '(8 * count) / 5'
bmutant hdr-modes '2 | 3 | 7 | 11 | 14 | 15' '2 | 3 | 7 | 11 | 14'
bmutant dual-plane-bits $'if dual {\n        below -= 2;' $'if dual {\n        below -= 0;'
bmutant void-rounding '(v * 255 + 32767) / 65535' '(v * 255) / 65535'
bmutant signature-margin 'r >= g + 10 && b >= g + 10' 'r >= g + 9 && b >= g + 9'
bmutant differ-first 'out.differ_first = out.differ_first.min(y as u64);' 'out.differ_first = y as u64;'
bmutant srgb-ignored 'let want = if srgb {' 'let want = if false && srgb {'
bmutant magenta-alpha 'c == [255, 0, 255, 255]' 'c == [255, 0, 255, 0]'

# 2. The check through the runtime on lavapipe.
llvm-as -o "$W/astc_read.air" "$BRIDGE/astc_read.ll" || { echo "FAIL: llvm-as"; exit 1; }
DEST="$WS/crates/metal2vulkan-runtime/examples/astc_check"
mkdir -p "$DEST" && cp "$BRIDGE/NativeAstcBlocks.rs" "$DEST/"
host() {  # host NAME FILE: build the host example over FILE (NativeAstcCheck.rs) and run it; prints its last line
  cp "$2" "$DEST/NativeAstcCheck.rs"
  (cd "$WS" && RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true NMB_ASTC_READ_AIR="$W/astc_read.air" cargo build --release --offline -q \
     -p metal2vulkan-runtime --example astc_check_host) > "$W/$1.build.log" 2>&1 || { echo "build failed"; return; }
  VK_DRIVER_FILES=$LVP timeout 600 "$WS/target/release/examples/astc_check_host" > "$W/$1.log" 2>&1
  # its summary line (the runtime may announce the process's exit after it)
  grep '^astc check host: ' "$W/$1.log" | tail -n 1
}
real=$(host host-real "$BRIDGE/NativeAstcCheck.rs")
echo "host: $real"
case "$real" in "astc check host: "*" checks passed") ;; *) grep '^FAIL' "$W/host-real.log" | head; echo "FAIL: the check on lavapipe"; exit 1;; esac
grep '^start \|^snapshot:' "$W/host-real.log"
hmutant() {  # hmutant NAME OLD NEW
  mutate "$BRIDGE/NativeAstcCheck.rs" "$1" "$2" "$3" "$W/hm-$1.rs" || { echo "  mutant $1: not applied"; missed=1; return; }
  local out; out=$(host "hm-$1" "$W/hm-$1.rs")
  case "$out" in
    *" checks FAILED") echo "  mutant $1: caught ($(grep -m1 '^FAIL' "$W/hm-$1.log" | cut -c1-90))";;
    *) echo "  mutant $1: NOT caught ($out)"; missed=1;;
  esac
}
hmutant centre-step 'origin: [2, 2], step: [4, 4]' 'origin: [2, 2], step: [4, 3]'
hmutant last-block-row 'let last_row = (rows - 1) * 4;' 'let last_row = (rows - 2) * 4;'
hmutant copy-rows 'back, 0, packed, packed * rows,' 'back, 0, packed + 16, packed * rows,'
hmutant zero-colour-order 'u32::from_be_bytes(texel(' 'u32::from_le_bytes(texel('
hmutant size-not-checked 'if width.div_ceil(4) != across || height.div_ceil(4) != rows || row' 'if row'
hmutant grid-swapped 'Size::new(u64::from(g.size[0]), u64::from(g.size[1]), 1)' 'Size::new(u64::from(g.size[1]), u64::from(g.size[0]), 1)'
hmutant srgb-always 'let srgb = texture.pixel_format() == PixelFormat::ASTC4x4SRGB;' 'let srgb = true;'
hmutant texel-channels '[blocks::code(t[4 * i]), blocks::code(t[4 * i + 1]),' '[blocks::code(t[4 * i + 1]), blocks::code(t[4 * i]),'
cp "$BRIDGE/NativeAstcCheck.rs" "$DEST/NativeAstcCheck.rs"

# 3. The wiring.
python3 -I "$HERE/check.py" "$TREE" > "$W/check.log" 2>&1 || missed=1
sed -n '1p;$p' "$W/check.log"
[ $missed -eq 0 ] && echo "PASS" || { echo "FAIL"; exit 1; }
