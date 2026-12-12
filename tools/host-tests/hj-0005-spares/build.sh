#!/bin/bash
# Host test of kebab hj-0005 (local-changes/hj-0005-spare-command-pool-bound.patch): metal2vulkan-runtime's
# spares.rs as patched, compiled alone against stand-ins for what it reaches of the runtime (descriptor_arena.rs's
# SetNeeds and Room lifted out of the tree; a device that counts what is made, reset and released). Runs the
# runtime's own spares tests (src/tests/spares.rs, the new bound test among them) and this test's own, which give
# pools back through Spares::give_command_pool itself, from one thread and from eight.
# Usage, on the Mac, in an empty directory, with the patched runtime tree:
#   bash <repo>/tools/host-tests/hj-0005-spares/build.sh RUNTIME_ROOT
# Offline, with the toolchain the plug-in is built with; rustup may install nothing (see the plan, hj-0005).
set -u
[ $# -eq 1 ] || { echo "usage: build.sh RUNTIME_ROOT" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
R=$1/crates/metal2vulkan-runtime/src
mkdir -p src || exit 1
cp "$R/spares.rs" src/spares.rs || exit 1
cp "$R/tests/spares.rs" src/runtime_tests.rs || exit 1
python3 -I - "$R/descriptor_arena.rs" src/descriptor_arena_lifted.rs <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
a = '/// What one set of a layout takes from a pool'
b = '\nimpl Room {\n'
assert t.count(a) == 1 and t.count(b) == 1, 'descriptor_arena.rs changed'
i = t.index(a)
j = t.index('\n}\n', t.index(b)) + 3
open(sys.argv[2], 'w').write(t[i:j])
PY
cp "$H/Cargo.toml" Cargo.toml || exit 1
cp "$H/lib.rs" src/lib.rs || exit 1
cp "$H/tests.rs" src/tests.rs || exit 1
export RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true
cargo +1.98.0 test --offline -q 2>&1
