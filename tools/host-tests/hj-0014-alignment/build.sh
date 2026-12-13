#!/bin/bash
# Host test of kebab hj-0014 (local-changes/hj-0014-plugin-linear-alignment.patch): the linear alignment the plug-in answers
# (houji's bridge/NativeLinearAlignment.rs, as it is) against freedreno's rule for a linear image at an explicit layout, read
# from Turnip's fd6_layout.c (alignment_tests.rs); then seven mutants of it, each of which must fail.
# Usage, on the Mac, in an empty directory:
#   bash <repo>/tools/host-tests/hj-0014-alignment/build.sh <houji>/graphics/metal/AdrenoMetal/bridge/NativeLinearAlignment.rs
# No dependencies. Rust 1.98.0 only: RUSTUP_AUTO_INSTALL=0 and +1.98.0 on every call.
set -u
[ $# -eq 1 ] || { echo "usage: build.sh NATIVE_LINEAR_ALIGNMENT_RS" >&2; exit 2; }
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
H=$(cd "$(dirname "$0")" && pwd)
printf '[package]\nname = "kebab-hj0014-alignment"\nversion = "0.0.0"\nedition = "2024"\npublish = false\n[workspace]\n[lib]\npath = "lib.rs"\n' > Cargo.toml
printf '#[path = "NativeLinearAlignment.rs"]\npub mod linear_alignment;\n#[cfg(test)]\nmod alignment_tests;\n' > lib.rs
cp "$1" NativeLinearAlignment.rs.orig
cp "$1" NativeLinearAlignment.rs
cp "$H/alignment_tests.rs" alignment_tests.rs
run() { cargo +1.98.0 test --offline -q -- --test-threads=1 2>&1 | grep -E "^test result|error(\[|:)" | head -n 5; }
echo "hj-0014 linear alignment:"; run
fails=0
mutant() {  # name, text, its replacement (the text must occur exactly once)
    cp NativeLinearAlignment.rs.orig NativeLinearAlignment.rs
    python3 -I -c "import sys;t=open('NativeLinearAlignment.rs').read();a,b=sys.argv[1],sys.argv[2];assert t.count(a)==1,a;open('NativeLinearAlignment.rs','w').write(t.replace(a,b))" "$2" "$3" || { echo "mutant '$1' NOT APPLIED"; fails=1; return; }
    if cargo +1.98.0 test --offline -q -- --test-threads=1 >/dev/null 2>&1; then echo "mutant '$1' NOT caught"; fails=1; else echo "mutant '$1' caught"; fi
}
mutant "large texels one step less" "true if bytes > 4 => shift - 2," "true if bytes > 4 => shift - 1,"
mutant "the implicit layout's rule" "        true => 0," "        true => shift,"
mutant "Metal's base" "pub(crate) const BASE: u64 = 64;" "pub(crate) const BASE: u64 = 16;"
mutant "odd texels as large ones" "        false => shift," "        false => shift - 2,"
mutant "below the runtime's" "pitch.max(BASE).max(runtime)" "pitch.max(BASE)"
mutant "the device answer for 8-byte texels" "alignment(4, runtime).unwrap_or(runtime)" "alignment(8, runtime).unwrap_or(runtime)"
mutant "uploads' bytes uncounted" "COUNTED[REPLACE_BYTES].fetch_add(bytes, Ordering::Relaxed);" "COUNTED[REPLACE_BYTES].fetch_add(0, Ordering::Relaxed);"
cp NativeLinearAlignment.rs.orig NativeLinearAlignment.rs
[ $fails -eq 0 ] && echo "all mutants caught"
exit $fails
