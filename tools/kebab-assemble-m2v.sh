#!/bin/bash
# kebab stage 3 step 1. Runs on the Mac (ssh studio 'bash -s' < tools/kebab-assemble-m2v.sh). Needs the sparse checkout
# made by: git fetch --depth 1 --filter=blob:none origin $REV; git sparse-checkout set --cone crates/metal2vulkan
# crates/metal2vulkan-air crates/metal2vulkan-runtime; git checkout --detach FETCH_HEAD.
# Assemble houji's .deps/metal2vulkan from the sparse checkout (root files and three crates), as houji's
# prepare-sources.py does for the whole tree: the tree at the pin, then houji's overlay, then a source record.
set -euo pipefail
export GIT_NO_LAZY_FETCH=1
M="$HOME/kebab/work/src/metal2vulkan"
H="$HOME/kebab/work/src/houji"
OUT="$H/.deps/metal2vulkan"
REV=219f01365dc4c8eb346816c405b5b17403793764
if [ -e "$OUT" ]; then echo "exists: $OUT"; exit 1; fi
TMP="$(mktemp -d /tmp/m2v-assemble.XXXXXX)"
ROOTS="$(git -C "$M" ls-tree "$REV" | awk '$2 == "blob" { print $4 }')"
# From the sparse checkout, which is at the pin and clean (git archive in a partial clone reads objects
# outside the paths asked for)
[ "$(git -C "$M" rev-parse HEAD)" = "$REV" ] && [ -z "$(git -C "$M" status --porcelain)" ] || { echo "checkout not clean at the pin"; exit 1; }
# shellcheck disable=SC2086
(cd "$M" && tar -c $ROOTS crates/metal2vulkan crates/metal2vulkan-air crates/metal2vulkan-runtime) | tar -x -C "$TMP"
cp -R "$H/graphics/runtime/overlay/." "$TMP/"
# houji's record exactly as its tools/build-metal.py wants it; ours says the assembly is sparse (hj-0001 reads it)
printf '{\n  "component": "graphics/runtime",\n  "revision": "%s"\n}\n' "$REV" > "$TMP/.houji-source.json"
printf '{\n  "kind": "sparse",\n  "revision": "%s",\n  "crates": ["metal2vulkan", "metal2vulkan-air", "metal2vulkan-runtime"],\n  "how": "the root files and these crates from a clean checkout at the pin, then houji'"'"'s graphics/runtime overlay"\n}\n' "$REV" > "$TMP/.kebab-assembly.json"
mkdir -p "$H/.deps"
mv "$TMP" "$OUT"
echo "assembled: $(du -sh "$OUT" | cut -f1), $(find "$OUT" -type f | wc -l | tr -d ' ') files, root files: $(echo $ROOTS)"

R="$HOME/kebab/work/rust"
export RUSTUP_HOME="$R/rustup" CARGO_HOME="$R/cargo"
cd "$H"
set +e
"$R/cargo/bin/cargo" +1.98.0 fetch --locked --manifest-path graphics/bridge/Cargo.toml > "$HOME/kebab/work/fetch-logs/cargo-fetch.log" 2>&1
status=$?
set -e
tail -5 "$HOME/kebab/work/fetch-logs/cargo-fetch.log"
echo "fetch exit $status"
if [ -d "$R/cargo/registry/cache" ]; then
    echo "crates: $(find "$R/cargo/registry/cache" -name '*.crate' | wc -l | tr -d ' '), $(du -sh "$R/cargo/registry/cache" | cut -f1)"
fi
