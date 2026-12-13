#!/bin/bash
# kebab hj-0009 host test: copies the patched NativeMetalObjects.rs's "kebab hj-0009 begin: linear alignment" block to align.rs here
# and runs test.rs with rustc's test harness. RUSTC names the compiler (on the Mac: "rustc +1.98.0" with RUSTUP_AUTO_INSTALL=0).
# usage, in an empty directory: bash <repo>/tools/host-tests/hj-0009-align/build.sh <houji>/graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.rs
set -eu
[ $# -eq 1 ] || { echo "usage: build.sh NativeMetalObjects.rs" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
awk '/^\/\/ kebab hj-0009 begin: linear alignment$/{on=1} on{print} /^\/\/ kebab hj-0009 end$/{on=0}' "$1" > align.rs
grep -q '^// kebab hj-0009 end$' align.rs || { echo "no hj-0009 block in $1" >&2; exit 1; }
cp "$H/test.rs" test.rs
${RUSTC:-rustc} --edition 2024 --test -C debug-assertions -C overflow-checks -o align-test test.rs
./align-test
