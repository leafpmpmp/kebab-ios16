#!/bin/bash
# Host test of kebab hj-0013 (local-changes/hj-0013-plugin-surface-seed.patch): the surfaces' seed log (houji's
# bridge/NativeSurfaceSeed.rs, as it is) against the runtime's dirty-page contract (DirtyStamp and DirtyPages lifted as they are
# from metal2vulkan-runtime's dirty_pages.rs into a stub crate of the runtime's name), with a fake seed (seed_tests.rs); then
# eight mutants of the log, each of which must fail.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0013-seed/build.sh <houji>/graphics/metal/AdrenoMetal/bridge/NativeSurfaceSeed.rs \
#        <m2v-hj0010>/crates/metal2vulkan-runtime/src/dirty_pages.rs
# No dependencies. Rust 1.98.0 only: RUSTUP_AUTO_INSTALL=0 and +1.98.0 on every call.
set -u
[ $# -eq 2 ] || { echo "usage: build.sh NATIVE_SURFACE_SEED_RS DIRTY_PAGES_RS" >&2; exit 2; }
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
H=$(cd "$(dirname "$0")" && pwd)
mkdir stub || exit 1
python3 -I - "$2" <<'PY' || exit 1
import sys
src = open(sys.argv[1]).read()
start = src.index("/// One publication of a [`DirtyPages`] source's log")
end = src.index("/// A [`DirtyPages`] source of any watch type, as the runtime keeps it")
open('stub/lib.rs', 'w').write('#![allow(rustdoc::broken_intra_doc_links)]\nuse std::num::NonZeroU64;\nuse std::ops::Range;\n\n'
                               + src[start:end])
open('stub/Cargo.toml', 'w').write('[package]\nname = "metal2vulkan-runtime"\nversion = "0.0.0"\nedition = "2024"\npublish = false\n'
                                   '[lib]\npath = "lib.rs"\n')
open('Cargo.toml', 'w').write('[package]\nname = "kebab-hj0013-seed"\nversion = "0.0.0"\nedition = "2024"\npublish = false\n'
                              '[workspace]\n[lib]\npath = "lib.rs"\n[dependencies]\nmetal2vulkan-runtime = { path = "stub" }\n')
open('lib.rs', 'w').write('#[path = "NativeSurfaceSeed.rs"]\npub mod surface_seed;\n#[cfg(test)]\nmod seed_tests;\n')
PY
cp "$1" NativeSurfaceSeed.rs.orig
cp "$1" NativeSurfaceSeed.rs
cp "$H/seed_tests.rs" seed_tests.rs
run() { cargo +1.98.0 test --offline -q -- --test-threads=1 2>&1 | grep -E "^test result|error(\[|:)" | head -n 5; }
echo "hj-0013 seed log:"; run
fails=0
mutant() {  # name, text, its replacement (the text must occur exactly once)
    cp NativeSurfaceSeed.rs.orig NativeSurfaceSeed.rs
    python3 -I -c "import sys;t=open('NativeSurfaceSeed.rs').read();a,b=sys.argv[1],sys.argv[2];assert t.count(a)==1,a;open('NativeSurfaceSeed.rs','w').write(t.replace(a,b))" "$2" "$3" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
    if cargo +1.98.0 test --offline -q -- --test-threads=1 >/dev/null 2>&1; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
mutant "a moved seed ignored" "let all = state.moved > since;" "let all = false;"
mutant "the log's own move taken as another's" "} else if bumped && after == before.wrapping_add(1) {" "} else if bumped && after == before.wrapping_add(2) {"
mutant "any move taken as the log's own" "} else if bumped && after == before.wrapping_add(1) {" "} else if bumped && after != before {"
mutant "unwatched pages as unchanged" "if !(all || page.watches == 0 || page.began > since || written) {" "if !(all || page.began > since || written) {"
mutant "a new writer forgets the last" "                page.other = page.last;
" ""
mutant "no look before a bump" "        self.look(&mut state);
        let before = state.seen;" "        let before = state.seen;"
mutant "a second watch restarts the watch" "            if page.watches == 0 {
                page.began" "            if page.watches < 2 {
                page.began"
mutant "the copy's own last write hides another's" "Some(writer) if page.writer == writer => page.other > since," "Some(writer) if page.writer == writer => false,"
cp NativeSurfaceSeed.rs.orig NativeSurfaceSeed.rs
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
