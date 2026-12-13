#!/bin/bash
# Host test of kebab hj-0010 (local-changes/hj-0010-runtime-2d-counts.patch): the 2D engine's units the runtime's device
# functions count for each command (device/functions.rs), lifted from the patched file as they are, with its `mod units` tests,
# with this test's own cases (host_cases.rs), then four mutants of them, each of which must fail.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0010-units/build.sh <m2v-hj0010>/crates/metal2vulkan-runtime/src/device/functions.rs
# Needs ash 0.38 in the offline cargo registry (CARGO_HOME). Rust 1.98.0 only: RUSTUP_AUTO_INSTALL=0 and +1.98.0 on every call.
set -u
[ $# -eq 1 ] || { echo "usage: build.sh FUNCTIONS_RS" >&2; exit 2; }
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
H=$(cd "$(dirname "$0")" && pwd)
python3 -I - "$1" "$H/host_cases.rs" <<'PY'
import sys
src = open(sys.argv[1]).read()
def cut(start, end):
    a = src.index(start); b = src.index(end, a)
    return src[a:b]
lib = ['#![allow(dead_code)]\nuse ash::vk;\n\n']
lib.append(cut('/// The bytes past which a `vkCmdCopyBuffer` region', '/// A device\'s functions as the runtime records'))
lib.append(src[src.index('#[cfg(test)]\nmod units {'):])
lib.append(open(sys.argv[2]).read())
open('lib.rs', 'w').write(''.join(lib))
open('Cargo.toml', 'w').write('[package]\nname = "kebab-hj0010-units"\nversion = "0.0.0"\nedition = "2021"\npublish = false\n'
    '[workspace]\n[lib]\npath = "lib.rs"\n[dependencies]\nash = { version = "=0.38.0", default-features = false, features = ["std"] }\n')
PY
cp "$H/Cargo.lock" Cargo.lock
cp lib.rs lib.rs.orig
run() { cargo +1.98.0 test --offline -q 2>&1 | grep -E "^test result|error(\[|:)" | head -n 3; }
echo "hj-0010 units:"; run
fails=0
mutant() {  # name, python expression replacing one text exactly once
    cp lib.rs.orig lib.rs
    python3 -I -c "import sys;t=open('lib.rs').read();a,b=sys.argv[1],sys.argv[2];assert t.count(a)==1,a;open('lib.rs','w').write(t.replace(a,b))" "$2" "$3"
    if cargo +1.98.0 test --offline -q >/dev/null 2>&1; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
mutant "8-byte blocks" "alignment % 16 == 0" "alignment % 8 == 0"
mutant "a block per region" "block.min(own)" "block.max(own)"
mutant "whole-size fills as words" "vk::WHOLE_SIZE => 0," "vk::WHOLE_SIZE => size / 4,"
mutant "copies of one layer" "let texels = texels(region.extent, region.src_subresource.layer_count);" "let texels = texels(region.extent, 1);"
cp lib.rs.orig lib.rs
[ $fails -eq 0 ] && echo "hj-0010 units host test and mutants: done" || { echo "hj-0010 units: a mutant survived"; exit 1; }
