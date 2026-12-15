#!/bin/bash
# kebab hj-0025 host test: the plug-in's NativeSelfTest.rs, as patched, drawn on lavapipe (input attachments for
# framebuffer fetch, as Turnip) and compared with Apple's Metal (pipe_ab.swift, one case a process); then mutants of its
# reader and writer, each of which must change the outcome.
#
# bash test.sh WS SELFTEST_RS METALLIB PACK APPLE.txt APPLE.bin WORKDIR
#   WS          a metal2vulkan workspace whose runtime crate lists the example self_test_host (this directory's
#               self_test_host.rs, as examples/self_test_host.rs), which includes examples/self_test/NativeSelfTest.rs
#   SELFTEST_RS the patched graphics/metal/AdrenoMetal/bridge/NativeSelfTest.rs
#   METALLIB    Quartz Core's default.metallib (20H392)
#   PACK        tools/kebab-self-test-pack.py's pack; APPLE.* its cases drawn by pipe_ab.swift, one case a process
#   WORKDIR     empty or absent
# Needs lavapipe (vulkan-swrast); cargo runs offline.
set -u
WS="$1"; RS="$2"; LIB="$3"; PACK="$4"; AT="$5"; AB="$6"; W="$7"
HERE="$(cd "$(dirname "$0")" && pwd)"
COMPARE="$HERE/../../kebab-self-test-compare.py"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
cmp -s "$HERE/self_test_host.rs" "$WS/crates/metal2vulkan-runtime/examples/self_test_host.rs" || { echo "the workspace's self_test_host.rs is not this one"; exit 1; }
LVP=/usr/share/vulkan/icd.d/lvp_icd.json
[ -f "$LVP" ] || { echo "no lavapipe"; exit 1; }
DEST="$WS/crates/metal2vulkan-runtime/examples/self_test/NativeSelfTest.rs"
mkdir -p "$(dirname "$DEST")"

# run NAME FILE: build the runner over FILE, draw the pack, compare; prints the comparison's last line
run() {
  cp "$2" "$DEST"
  (cd "$WS" && RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true cargo build --release --offline -q -p metal2vulkan-runtime \
     --example self_test_host) > "$W/$1.build.log" 2>&1 || { echo "build failed"; return; }
  VK_DRIVER_FILES=$LVP timeout 300 "$WS/target/release/examples/self_test_host" "$LIB" "$PACK" "$W/$1.bin" \
    > "$W/$1.run.log" 2> "$W/$1.err.log" || { echo "run failed: $(tail -n 1 "$W/$1.run.log")"; return; }
  python3 -I "$COMPARE" "$PACK" "$W/$1.bin" "$AT,$AB" > "$W/$1.compare.txt" 2>&1 || { echo "compare failed: $(tail -n 1 "$W/$1.compare.txt")"; return; }
  tail -n 1 "$W/$1.compare.txt"
}

real=$(run real "$RS")
echo "real: $real"
# Lavapipe against Apple: every case drawn, none failed, and only edge pixels apart (no case off in more than 64 pixels).
grep -q "^run None " "$W/real.run.log" && grep -q " failed=0 " "$W/real.run.log" || { echo "FAIL: the real run failed a case"; exit 1; }
python3 -I - "$W/real.compare.txt" <<'PY' || exit 1
import re, sys
worst = 0
for line in open(sys.argv[1]):
    m = re.search(r'; (\d+) of (\d+) off by >2', line)
    if m:
        worst = max(worst, int(m.group(1)))
if worst > 64:
    raise SystemExit(f'FAIL: an attachment differs from Apple in {worst} pixels')
print(f'real: no attachment differs from Apple in more than {worst} pixels')
PY

missed=0
mutant() {  # mutant NAME OLD NEW: the outcome must differ from the real one's
  python3 -I - "$RS" "$W/m-$1.rs" "$2" "$3" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  local out; out=$(run "m-$1" "$W/m-$1.rs")
  if [ "$out" = "$real" ]; then echo "  mutant $1: NOT caught ($out)"; missed=1; else echo "  mutant $1: caught ($out)"; fi
}
mutant seed-not-loaded 'LoadAction::Load } else { LoadAction::Clear }' 'LoadAction::Clear } else { LoadAction::Clear }'
mutant readback-order 'for rb in &readbacks {' 'for rb in readbacks.iter().rev() {'
mutant texture-offset 'slice(data, off, (row * th) as usize)?, row, 0)?;' 'slice(data, off + 16, (row * th) as usize)?, row, 0)?;'
mutant big-buffers-inline 'if len > 4096 {' 'if len > usize::MAX {'
mutant clear-channels '[2, 3, 4, 5].map' '[1, 2, 3, 4].map'
mutant vertex-constants 'let vk = constants(&c.vconst)?;' 'let vk = constants(&[])?;'
mutant record-length 'format!("case {} {}\n", c.name, bytes.len())' 'format!("case {} {}\n", c.name, bytes.len() + 1)'
mutant sampler-filter 's.mag_filter = s.min_filter;' 's.mag_filter = SamplerMinMagFilter::Nearest;'

# A case that fails (its first texture points past the data): written as failed, and the next cases go on.
python3 -I - "$PACK" "$W/bad.pack" <<'PY' || exit 1
import sys
p = open(sys.argv[1], 'rb').read(); nl = p.index(b'\n'); _, _, t, d = p[:nl].decode().split()
text, data = p[nl + 1:nl + 1 + int(t)], p[nl + 1 + int(t):]
at = text.index(b'\nftex ') + 1
end = text.index(b'\n', at)
w = text[at:end].split(b' ')
w[5] = str(len(data)).encode()
text = text[:at] + b' '.join(w) + text[end:]
open(sys.argv[2], 'wb').write(f'kebab-self-test-pack 1 {len(text)} {len(data)}\n'.encode() + text + data)
PY
bad() {  # bad NAME FILE: the runner over FILE on the bad pack; prints its result line
  cp "$2" "$DEST"
  (cd "$WS" && RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true cargo build --release --offline -q -p metal2vulkan-runtime \
     --example self_test_host) > "$W/$1.build.log" 2>&1 || { echo "build failed"; return; }
  VK_DRIVER_FILES=$LVP timeout 300 "$WS/target/release/examples/self_test_host" "$LIB" "$W/bad.pack" "$W/$1.bin" 2>/dev/null \
    | tail -n 1 | sed -E 's/ ms=[0-9]+ / /'
}
cases=$(grep -c '^case ' <(python3 -I -c 'import sys;p=open(sys.argv[1],"rb").read();nl=p.index(b"\n");print(p[nl+1:nl+1+int(p[:nl].split()[2])].decode())' "$PACK"))
real_bad=$(bad bad-real "$RS")
echo "bad pack: $real_bad"
case "$real_bad" in "run None cases=$cases failed=1 "*) ;; *) echo "FAIL: the failing case did not leave the others drawn"; exit 1;; esac
grep -aq '^case .* failed: bytes .* are past the pack' "$W/bad-real.bin" || { echo "FAIL: the failed case is not written"; exit 1; }
python3 -I - "$RS" "$W/m-failure-stops.rs" <<'PY' || { echo "  mutant failure-stops: not applied"; missed=1; }
import sys
t = open(sys.argv[1]).read()
a = 'progress.note(&format!("{}: {why}", c.name));'
if t.count(a) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(a, a + ' return Err((STOPPED, why));'))
PY
out=$(bad m-failure-stops "$W/m-failure-stops.rs")
if [ "$out" = "$real_bad" ]; then echo "  mutant failure-stops: NOT caught ($out)"; missed=1; else echo "  mutant failure-stops: caught ($out)"; fi
cp "$RS" "$DEST"
[ $missed = 0 ] && echo "PASS: every mutant caught" || { echo "FAIL: a mutant was missed"; exit 1; }
