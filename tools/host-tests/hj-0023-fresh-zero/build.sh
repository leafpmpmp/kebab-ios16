#!/bin/bash
# Host test of kebab hj-0023 (local-changes/hj-0023-runtime-fresh-zero.patch on hj-0018's runtime, and
# local-changes/hj-0023-plugin-fresh-zero.patch).
#  1. The runtime's tests of the rule and the option: a new texture takes Metal's fresh pattern only where a level is
#     compressed and the device does not read zero (texture/heap_tiled.rs's takes_fresh_pattern); the option is off by
#     default and a device made for one setting is never the other's (device/create.rs's same_options). In a copy of the
#     sparse runtime tree made a workspace, as hj-0018's host test makes it. Then mutants of the patched sources, each of
#     which must fail them.
#  2. check.py: the option's wiring through the runtime and the plug-in, and the ACCEL? INIT row, with its own mutants.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0023-fresh-zero/build.sh <m2v-hj0023 tree> <houji>/graphics/metal/AdrenoMetal
# Offline; Rust 1.98.0 only: RUSTUP_AUTO_INSTALL=0 and +1.98.0 on every call.
set -u
[ $# -eq 2 ] || { echo "usage: build.sh RUNTIME_TREE ADRENO_METAL_DIR" >&2; exit 2; }
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
here=$(pwd)
[ -z "$(ls -A "$here")" ] || { echo "run in an empty directory" >&2; exit 2; }
cp -Rp "$1" ws || exit 2
mkdir -p ws/crates/metal2vulkan-devtools/src
printf '[package]\nname = "metal2vulkan-devtools"\nversion = "0.0.0"\nedition = "2021"\npublish = false\n' > ws/crates/metal2vulkan-devtools/Cargo.toml
printf '//! A stand-in for the tests that assemble LLVM: none of these does.\npub fn llvm_assemble<P: AsRef<std::path::Path>>(_ll: P) -> Result<Vec<u8>, String> { Err("no llvm-as here".into()) }\npub fn llvm_assemble_text(_ll: &str) -> Result<Vec<u8>, String> { Err("no llvm-as here".into()) }\n' > ws/crates/metal2vulkan-devtools/src/lib.rs
python3 -I - ws <<'PY' || exit 2
import sys
root = sys.argv[1]
p = root + '/Cargo.toml'; t = open(p).read()
for m in ('    "crates/metal2vulkan-conformance",\n', '    "crates/metal2vulkan-validation",\n'):
    assert t.count(m) == 1, m; t = t.replace(m, '')
open(p, 'w').write(t)
p = root + '/crates/metal2vulkan-runtime/Cargo.toml'; t = open(p).read()
a = '[target.\'cfg(target_os = "macos")\'.dev-dependencies]\nblock2 = "0.6"\nobjc2 = "0.6"\nobjc2-foundation = "0.3"\nobjc2-metal = "0.3"\n'
assert t.count(a) == 1; open(p, 'w').write(t.replace(a, ''))
PY
lock="$2/../../bridge/Cargo.lock"
[ -f "$lock" ] && cp "$lock" ws/Cargo.lock
run() { (cd ws && cargo +1.98.0 test -p metal2vulkan-runtime --offline --target-dir "$here/target" --lib -- \
    tests::heap_tiled:: device::create::kebab_hj0023 --test-threads=4 2>&1); }
echo "hj-0023 runtime tests:"; run > unmutated.log; ok=$?; grep -E "^test result|error(\[|:)" unmutated.log | head -n 5
grep -qE "a_device_whose_new_textures_read_zero_takes_no_pattern \.\.\. ok" unmutated.log \
    && grep -qE "fresh_textures_read_zero_is_off_by_default_and_tells_devices_apart \.\.\. ok" unmutated.log \
    && grep -qE "fresh_patterns_clear_colors_write_their_texels \.\.\. ok" unmutated.log || ok=1
[ $ok -eq 0 ] || { echo "the unmutated tests fail (or hj-0023's did not run): no mutant run"; exit 1; }
src=ws/crates/metal2vulkan-runtime/src
cp $src/texture/heap_tiled.rs heap_tiled.rs.orig; cp $src/device/create.rs create.rs.orig
fails=0
mutant() {  # name, file, text, its replacement (the text must occur exactly once)
    cp heap_tiled.rs.orig $src/texture/heap_tiled.rs; cp create.rs.orig $src/device/create.rs
    python3 -I -c "import sys;p,a,b=sys.argv[1:4];t=open(p).read();assert t.count(a)==1,a;open(p,'w').write(t.replace(a,b))" "$src/$2" "$3" "$4" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
    if run >/dev/null; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
rule='    levels != 0 && !reads_zero
}'
mutant "the device's zero ignored" texture/heap_tiled.rs "$rule" '    levels != 0
}'
mutant "the levels ignored" texture/heap_tiled.rs "$rule" '    !reads_zero
}'
mutant "the rule inverted" texture/heap_tiled.rs "$rule" '    levels != 0 && reads_zero
}'
mutant "groups not told apart" device/create.rs "        && *fresh_textures_read_zero == b.fresh_textures_read_zero
" ""
cp heap_tiled.rs.orig $src/texture/heap_tiled.rs; cp create.rs.orig $src/device/create.rs
# 2. The wiring.
echo "hj-0023 wiring:"
python3 -I "$(dirname "$0")/check.py" "$1" "$2" || fails=1
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
