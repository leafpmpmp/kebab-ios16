#!/bin/bash
# Host test of kebab hj-0018 (local-changes/hj-0018-runtime-dont-care-keeps.patch on hj-0017's, and
# local-changes/hj-0018-plugin-dont-care-keeps.patch).
#  1. The runtime's render_pass and clear_reach tests: a color attachment's DontCare load is taken as a Load only on a device
#     that keeps such loads (DeviceOptions::dont_care_loads_keep), only where the pass stores it, only for a texture that
#     renders straight into its own image, and a descriptor with no texture keeps its DontCare; the pixels of the tiles a
#     pass's draws reach, each clipped to the render area (the count of zero-cleared pixels). In a copy of the sparse runtime
#     tree made a workspace, as hj-0017's host test makes it. Then mutants of the patched sources, each of which must fail them.
#  2. The plug-in's draw path words: the header's NMB_DRAW_PATHS, the words the bridge copies and fills, and the words the
#     ACCEL? DS row reads all agree; the row (the kernel's 48 rows are all taken, so the counts join it) within its 90
#     characters with its earlier counts at 3 digits and the new ones at 7.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0018-dont-care-keeps/build.sh <m2v-hj0018 tree> <houji>/graphics/metal/AdrenoMetal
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
run() { (cd ws && cargo +1.98.0 test -p metal2vulkan-runtime --offline --target-dir "$here/target" --lib -- render_pass::tests clear_reach::tests --test-threads=4 2>&1); }
echo "hj-0018 runtime render_pass and clear_reach tests:"; run > unmutated.log; ok=$?; grep -E "^test result|error(\[|:)" unmutated.log | head -n 5
grep -qE "only_a_stored_direct_dont_care_load_is_kept_and_only_where_asked \.\.\. ok" unmutated.log \
    && grep -qE "drawn_tiles_pixels_are_their_tiles_clipped_to_the_area \.\.\. ok" unmutated.log \
    && grep -qE "a_descriptor_of_its_own_is_the_one_whose_actions_move \.\.\. ok" unmutated.log || ok=1
[ $ok -eq 0 ] || { echo "the unmutated tests fail (or hj-0018's did not run): no mutant run"; exit 1; }
src=ws/crates/metal2vulkan-runtime/src
cp $src/render_pass.rs render_pass.rs.orig; cp $src/clear_reach.rs clear_reach.rs.orig
fails=0
mutant() {  # name, file, text, its replacement (the text must occur exactly once)
    cp render_pass.rs.orig $src/render_pass.rs; cp clear_reach.rs.orig $src/clear_reach.rs
    python3 -I -c "import sys;p,a,b=sys.argv[1:4];t=open(p).read();assert t.count(a)==1,a;open(p,'w').write(t.replace(a,b))" "$src/$2" "$3" "$4" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
    if run >/dev/null; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
keep='    keep && load == LoadAction::DontCare && super::clear_reach::stores(store) && direct'
mutant "kept where not asked" render_pass.rs "$keep" '    load == LoadAction::DontCare && super::clear_reach::stores(store) && direct'
mutant "any load kept" render_pass.rs "$keep" '    keep && load != LoadAction::Clear && super::clear_reach::stores(store) && direct'
mutant "unstored kept" render_pass.rs "$keep" '    keep && load == LoadAction::DontCare && direct'
mutant "indirect kept" render_pass.rs "$keep" '    keep && load == LoadAction::DontCare && super::clear_reach::stores(store)'
mutant "taken without a texture" render_pass.rs "        if kept_dont_care(keep, c) {" "        if keep {"
mutant "takes without a texture" render_pass.rs "            .any(|c| moves(&c.texture, c.load_action, c.store_action) || kept_dont_care(keep, c))" "            .any(|c| moves(&c.texture, c.load_action, c.store_action) || keep)"
mutant "tiles unclipped across" clear_reach.rs "let width = (extent[0].saturating_sub(x)).min(self.tile[0]);" "let width = self.tile[0];"
mutant "tiles unclipped down" clear_reach.rs "let height = (extent[1].saturating_sub(y)).min(self.tile[1]);" "let height = self.tile[1];"
mutant "unreached tiles counted" clear_reach.rs "                if self.contains(tx, ty) {
                    let [x, y]" "                if true {
                    let [x, y]"
cp render_pass.rs.orig $src/render_pass.rs; cp clear_reach.rs.orig $src/clear_reach.rs
# 2. The plug-in's draw path words, header, bridge and row in agreement.
echo "hj-0018 plug-in draw path words:"
python3 -I - "$2" <<'PY' || fails=1
import re, sys
d = sys.argv[1]
h = open(d + '/bridge/NativeMetalObjects.h').read()
r = open(d + '/bridge/NativeMetalObjects.rs').read()
m = open(d + '/NativeBridgeMetalFrontend.mm').read()
words = int(re.search(r'enum \{ NMB_DRAW_PATHS = (\d+) \};', h).group(1))
f = re.search(r'pub extern "C" fn nmb_device_draw_paths\(.*?\n\}\n', r, re.S).group(0)
sliced = int(re.search(r'from_raw_parts_mut\(out, (\d+)\)', f).group(1))
filled = len(re.findall(r'^\s+w\.[a-z_]+,$', re.search(r'let values = \[(.*?)\];', f, re.S).group(1), re.M))
assert 'w.dont_care_colors_kept,\n            w.dont_care_kept_pixels,\n            w.dont_care_colors_cleared,\n            w.dont_care_cleared_pixels,' in f, 'the four counts, in order'
row = re.search(r'row\("DS (.*?)",(.*?)\);', m, re.S)
fmt, args = row.group(1), row.group(2)
read = [int(i) for i in re.findall(r'dp\[(\d+)\]', args)]
assert len(re.findall(r'%llu', fmt)) == len(read), 'one value per field'
assert read[-4:] == [24, 25, 26, 27], read
parts = fmt.split('%llu')
wide = len('DS ' + ''.join(p + ('' if i == len(parts) - 1 else '999' if i < 7 else '9999999') for i, p in enumerate(parts)))
print(f"  NMB_DRAW_PATHS {words}, sliced {sliced}, filled {filled}, DS reads dp[{min(read)}..{max(read)}], {wide} characters at its widest expected")
assert words == sliced == filled == 28 and max(read) < words, 'words disagree'
assert wide <= 90, 'the DS row passes 90 characters'
print("  agree")
PY
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
