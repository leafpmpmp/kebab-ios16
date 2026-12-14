#!/bin/bash
# Host test of kebab hj-0017 (local-changes/hj-0017-runtime-render-race.patch, on hj-0016's; the plug-in is unchanged).
#  1. The runtime's own in-place tests (src/tests/in_place.rs and in_place_check/render.rs: hj-0015's and hj-0016's, and
#     hj-0017's accepted race: only blends over Pointer pages may change bytes beside rows' ends; the counting thread and the
#     compare pass those over where tolerant and nothing else; a `~` in the summary, which passes), in a copy of the sparse
#     runtime tree made a workspace: a stand-in for the LLVM helper crate the sparse tree leaves out (no in-place test
#     assembles LLVM), the members it lacks dropped, its macOS-only dev-dependencies dropped. Then mutants of the patched
#     sources, each of which must fail them.
#  2. The plug-in's reading of Turnip's TU_DEBUG flags (turnip_renders_to_memory) and its P0 line from the runtime's report
#     (render_check_note), lifted from the bridge as they are, with a summary that holds `~`.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0017-render-race/build.sh <m2v-hj0017 tree> <houji>/graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.rs
# Offline; Rust 1.98.0 only: RUSTUP_AUTO_INSTALL=0 and +1.98.0 on every call.
set -u
[ $# -eq 2 ] || { echo "usage: build.sh RUNTIME_TREE NATIVE_METAL_OBJECTS_RS" >&2; exit 2; }
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
here=$(pwd)
[ -z "$(ls -A "$here")" ] || { echo "run in an empty directory" >&2; exit 2; }
cp -Rp "$1" ws || exit 2
mkdir -p ws/crates/metal2vulkan-devtools/src
printf '[package]\nname = "metal2vulkan-devtools"\nversion = "0.0.0"\nedition = "2021"\npublish = false\n' > ws/crates/metal2vulkan-devtools/Cargo.toml
printf '//! A stand-in for the tests that assemble LLVM: no in-place test does.\npub fn llvm_assemble<P: AsRef<std::path::Path>>(_ll: P) -> Result<Vec<u8>, String> { Err("no llvm-as here".into()) }\npub fn llvm_assemble_text(_ll: &str) -> Result<Vec<u8>, String> { Err("no llvm-as here".into()) }\n' > ws/crates/metal2vulkan-devtools/src/lib.rs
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
lock=$(dirname "$2")/../../../bridge/Cargo.lock
[ -f "$lock" ] && cp "$lock" ws/Cargo.lock
run() { (cd ws && cargo +1.98.0 test -p metal2vulkan-runtime --offline --target-dir "$here/target" --lib in_place -- --test-threads=4 2>&1); }
echo "hj-0017 runtime in-place tests:"; run > unmutated.log; ok=$?; grep -E "^test result|error(\[|:)" unmutated.log | head -n 5
[ $ok -eq 0 ] || { echo "the unmutated tests fail: no mutant run"; exit 1; }
src=ws/crates/metal2vulkan-runtime/src
cp $src/in_place.rs in_place.rs.orig; cp $src/in_place_check/render.rs render.rs.orig
fails=0
mutant() {  # name, file, text, its replacement (the text must occur exactly once)
    cp in_place.rs.orig $src/in_place.rs; cp render.rs.orig $src/in_place_check/render.rs
    python3 -I -c "import sys;p,a,b=sys.argv[1:4];t=open(p).read();assert t.count(a)==1,a;open(p,'w').write(t.replace(a,b))" "$src/$2" "$3" "$4" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
    if run >/dev/null; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
mutant "render verdict ignored" in_place.rs "    match render_verdict(class) {" "    match Verdict::Passed {"
mutant "no bytes counted" in_place_check/render.rs "    if end == 0 || texels >= shape.bytes_per_row {" "    if end == 0 || texels >= shape.bytes_per_row || true {"
mutant "padding compared as texels" in_place_check/render.rs "        && offset % shape.bytes_per_row < shape.width * shape.texel" "        && offset % shape.bytes_per_row < shape.bytes_per_row"
mutant "a changed operation passes" in_place_check/render.rs "        (true, _, _) => Verdict::Failed," "        (true, _, _) => Verdict::Passed,"
mutant "the summary hides a change" in_place_check/render.rs "                line.push('-');" "                line.push('+');"
mutant "every class tolerated" in_place_check/render.rs "    class == PagesClass::Pointer && matches!(op, Op::Blend | Op::BlendEdge)" "    matches!(op, Op::Blend | Op::BlendEdge)"
mutant "every operation tolerated" in_place_check/render.rs "    class == PagesClass::Pointer && matches!(op, Op::Blend | Op::BlendEdge)" "    class == PagesClass::Pointer"
mutant "the counter tolerates when strict" in_place_check/render.rs "                if !tolerant {" "                if false {"
mutant "the counter never tolerates" in_place_check/render.rs "                if !tolerant {" "                if true {"
mutant "the compare passes gaps" in_place_check/render.rs "    let passed = |offset: u64| tolerant && Place::of(shape, offset) == Place::RowEnd;" "    let passed = |offset: u64| tolerant && Place::of(shape, offset) != Place::Texel;"
mutant "the compare tolerates when strict" in_place_check/render.rs "    let passed = |offset: u64| tolerant && Place::of(shape, offset) == Place::RowEnd;" "    let passed = |offset: u64| Place::of(shape, offset) == Place::RowEnd;"
mutant "unreached row ends not passed over" in_place_check/render.rs "        for offset in (first + texels..first + line_end).filter(|_| tolerant) {" "        for offset in (first + texels..first + line_end).filter(|_| false) {"
mutant "accepted changes shown as kept" in_place_check/render.rs "            OpResult::Tolerated => line.push('~')," "            OpResult::Tolerated => line.push('+'),"
mutant "render record of version 2 recalled" in_place.rs "pub(crate) const RENDER_CHECK_VERSION: u32 = 3;" "pub(crate) const RENDER_CHECK_VERSION: u32 = 2;"
cp in_place.rs.orig $src/in_place.rs; cp render.rs.orig $src/in_place_check/render.rs
# 2. The plug-in's reading of TU_DEBUG and its P0 line, lifted from the bridge as they are.
mkdir -p flags/src
printf '[package]\nname = "kebab-hj0017-flags"\nversion = "0.0.0"\nedition = "2024"\npublish = false\n[workspace]\n' > flags/Cargo.toml
python3 -I - "$2" flags/src/lib.rs <<'PY' || exit 2
import sys, re
t = open(sys.argv[1]).read()
m = re.search(r'\nfn turnip_renders_to_memory\(flags: Option<&str>\) -> bool \{\n.*?\n\}\n', t, re.S)
assert m, 'turnip_renders_to_memory not found'
n = re.search(r'\nfn render_check_note\(report: &\[String\]\) -> Option<String> \{\n.*?\n\}\n', t, re.S)
assert n, 'render_check_note not found'
open(sys.argv[2], 'w').write(m.group(0) + n.group(0) + '''
#[test]
fn p0_shows_each_class_s_operations_else_the_first_change() {
    let lines = |l: &[&str]| l.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    let report = lines(&[
        "Pointer: Passed",
        "Pointer rendering: Failed",
        "Pointer render ops: n+c+d+e+b~f~a+i+y+",
        "Pointer render b: 812 changes beside rows' ends, accepted",
        "Fresh render ops: n+c+d+e+b-r0f-r0a+i+y+",
        "Fresh render b: beside a row's end byte 61 of row 24 read 0xda not 0xdb during; R8Unorm",
    ]);
    assert_eq!(
        render_check_note(&report).as_deref(),
        Some("P:n+c+d+e+b~f~a+i+y+ F:n+c+d+e+b-r0f-r0a+i+y+")
    );
    let old = lines(&["Pointer: Passed", "Pointer rendering: Failed", "Pointer render: beside a row's end byte 61"]);
    assert_eq!(render_check_note(&old).as_deref(), Some("Pointer render: beside a row's end byte 61"));
    assert_eq!(render_check_note(&lines(&["Pointer: Passed", "Pointer rendering: Passed"])), None);
}

#[test]
fn sysmem_alone_renders_to_memory() {
    assert!(turnip_renders_to_memory(Some("sysmem,nocb")));
    assert!(turnip_renders_to_memory(Some("nocb sysmem")));
    assert!(turnip_renders_to_memory(Some("nocb\\nsysmem")));
    assert!(turnip_renders_to_memory(Some("all")));
    assert!(!turnip_renders_to_memory(Some("nocb,nobin")));
    assert!(!turnip_renders_to_memory(Some("gmem")));
    assert!(!turnip_renders_to_memory(Some("nosysmem,sysmemx")));
    assert!(!turnip_renders_to_memory(Some("")));
    assert!(!turnip_renders_to_memory(None));
}
''')
PY
echo "hj-0017 plug-in TU_DEBUG reading and P0 line:"; (cd flags && cargo +1.98.0 test --offline -q --target-dir "$here/target-flags" 2>&1 | grep -E "^test result|error(\[|:)" | head -n 3)
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
