#!/bin/bash
# kebab hj-0007 host test: copies the patched NativeMetalObjects.rs's "kebab hj-0007 parts" block to parts.rs here and runs test.rs
# with rustc's test harness.
# usage, in an empty directory: bash <repo>/tools/host-tests/hj-0007-parts/build.sh <houji>/graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.rs
set -eu
[ $# -eq 1 ] || { echo "usage: build.sh NativeMetalObjects.rs" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
awk '/^\/\/ kebab hj-0007 parts: begin$/{on=1} on{print} /^\/\/ kebab hj-0007 parts: end$/{on=0}' "$1" > parts.rs
grep -q 'kebab hj-0007 parts: end' parts.rs || { echo "no hj-0007 parts block in $1" >&2; exit 1; }
cp "$H/test.rs" test.rs
rustc --edition 2024 --test -C debug-assertions -C overflow-checks -o parts-test test.rs
./parts-test
