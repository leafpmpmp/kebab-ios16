#!/bin/bash
# kebab hj-0029 host test: hj-0026's (tools/host-tests/hj-0026-frame-trace/test.sh), over NativeFrameTrace.rs as hj-0029
# patches it: the plug-in's NativeFrameTrace.rs run through the runtime on lavapipe by frame_trace_host.rs (passes made in the
# frontend's order over textures of known contents, every line checked; at its end, the watched windows); the watched
# windows' lines through tools/kebab-frame-trace.py; then hj-0026's mutants and hj-0029's, each of which must make a check fail.
#
# bash test.sh WS FRAME_TRACE_RS WORKDIR
#   WS              a metal2vulkan workspace whose runtime crate lists the example frame_trace_host (this directory's
#                   frame_trace_host.rs, as examples/frame_trace_host.rs), which includes examples/frame_trace/NativeFrameTrace.rs
#   FRAME_TRACE_RS  the patched graphics/metal/AdrenoMetal/bridge/NativeFrameTrace.rs
#   WORKDIR         empty or absent
# Needs lavapipe (vulkan-swrast); cargo runs offline.
set -u
WS="$1"; RS="$2"; W="$3"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
cmp -s "$HERE/frame_trace_host.rs" "$WS/crates/metal2vulkan-runtime/examples/frame_trace_host.rs" || { echo "the workspace's frame_trace_host.rs is not this one"; exit 1; }
LVP=/usr/share/vulkan/icd.d/lvp_icd.json
[ -f "$LVP" ] || { echo "no lavapipe"; exit 1; }
DEST="$WS/crates/metal2vulkan-runtime/examples/frame_trace/NativeFrameTrace.rs"
mkdir -p "$(dirname "$DEST")"

# run NAME FILE: build the host test over FILE and run it; prints its last line
run() {
  cp "$2" "$DEST"
  (cd "$WS" && RUSTUP_AUTO_INSTALL=0 CARGO_NET_OFFLINE=true cargo build --release --offline -q -p metal2vulkan-runtime \
     --example frame_trace_host) > "$W/$1.build.log" 2>&1 || { echo "build failed"; return; }
  VK_DRIVER_FILES=$LVP timeout 300 "$WS/target/release/examples/frame_trace_host" > "$W/$1.run.log" 2> "$W/$1.err.log"
  tail -n 1 "$W/$1.run.log"
}

real=$(run real "$RS")
echo "real: $real"
case "$real" in "frame trace host: "*" checks passed") ;; *) grep '^FAIL' "$W/real.run.log"; echo "FAIL: the real trace failed"; exit 1;; esac
# The real lines through tools/kebab-frame-trace.py: every line understood, pass 1.5's clear to the purple seen, pass 1's copies
# and draws shown.
FRAME_TRACE_LINES="$W/lines.log" VK_DRIVER_FILES=$LVP timeout 300 "$WS/target/release/examples/frame_trace_host" > /dev/null 2>&1
python3 -I "$HERE/../../kebab-frame-trace.py" "$W/lines.log" --window 1 > "$W/report.txt" 2>&1
for want in '1 windows, 0 with a pass adding the signature; 0 lines not understood' 'pass 1.5 t1 cleared to a signature colour 662166ff' \
            '    draw 3 r1 - v=- f=-: pr3 x1:6@64 bv-3 i2+1 ' '    in     t2 n=16 sig=8 mag=0 box=0,2,3,3 a=255-255 mean=a080a0ff' '    skip   t9 after multisampled'; do
  grep -qF -- "$want" "$W/report.txt" || { cat "$W/report.txt"; echo "FAIL: the report lacks: $want"; exit 1; }
done
echo "report: the real lines understood"
# kebab hj-0029: the watched windows' lines, `T W ... forced` among them, understood.
FRAME_TRACE_WATCHED_LINES="$W/watched.log" VK_DRIVER_FILES=$LVP timeout 300 "$WS/target/release/examples/frame_trace_host" > /dev/null 2>&1
python3 -I "$HERE/../../kebab-frame-trace.py" "$W/watched.log" > "$W/watched-report.txt" 2>&1
grep -qF '2 windows, 0 with a pass adding the signature; 0 lines not understood' "$W/watched-report.txt" \
  && [ "$(grep -c '^T W [12] t=[0-9]* n=[12] forced$' "$W/watched.log")" = 2 ] \
  || { cat "$W/watched-report.txt"; echo "FAIL: the watched lines not understood"; exit 1; }
echo "report: the watched lines understood"

missed=0
mutant() {  # mutant NAME OLD NEW: a check must fail
  python3 -I - "$RS" "$W/m-$1.rs" "$2" "$3" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  local out; out=$(run "m-$1" "$W/m-$1.rs")
  case "$out" in
    *" checks FAILED") echo "  mutant $1: caught ($(grep -m1 '^FAIL' "$W/m-$1.run.log" | cut -c1-90))";;
    *) echo "  mutant $1: NOT caught ($out)"; missed=1;;
  esac
}
mutant signature-green 'u16::from(c[1]) + 8 <= ' 'u16::from(c[1]) + 80 <= '
mutant bgra-order '80 | 81 => [p[2], p[1], p[0], p[3]],' '80 | 81 => [p[0], p[1], p[2], p[3]],'
mutant half-rounding '(value * 255.0 + 0.5) as u8' '(value * 255.0) as u8'
mutant no-copy-before 'if after || t.load == 1 {' 'if after {'
mutant copied-again 'if captured && when != "after" {' 'if captured && when == "in" {'
mutant blit-not-seen 'b.captured.clear();' 'let _ = &b.captured;'
mutant no-sampled "wanted.push((\"in\", t.clone(), *key, *id, 0, 0));" 'let _ = (key, id, t);'
mutant level-size 'let (width, height) = (texture.width() >> level, texture.height() >> level);' 'let (width, height) = (texture.width(), texture.height());'
mutant slice-zero 'copy_from_texture_to_buffer(&texture, slice, level,' 'copy_from_texture_to_buffer(&texture, 0, level,'
mutant bytes-cap 'w.bytes + length > self.settings.bytes' 'w.bytes > self.settings.bytes'
mutant passes-cap '|| w.passes >= self.settings.passes' '|| w.passes > self.settings.passes'
mutant bindings-every-draw 'if p.written[k].get(&i) != Some(&content) {' 'if true {'
mutant pipeline-by-key 'entry((key, fnv(line.as_bytes())))' 'entry((key, 0))'
mutant abandon-late '> self.settings.abandon)' '> self.settings.abandon * 100)'
mutant errors-to-stop 'const ERRORS_TO_STOP: u32 = 3;' 'const ERRORS_TO_STOP: u32 = 4;'
mutant done-gate '} else if s.stopped || (s.timed >= self.settings.windows' '} else if s.stopped || (s.timed > self.settings.windows'
# kebab hj-0029's
mutant force-ignored 'if force && s.forced < self.settings.forced {' 'if false && s.forced < self.settings.forced {'
mutant force-past-cap 'if !s.stopped && s.forced < self.settings.forced {' 'if !s.stopped {'
mutant forced-not-counted 's.forced += 1;' 's.forced += 0;'
mutant mark-kept 'let force = std::mem::take(&mut s.force_next);' 'let force = s.force_next;'
mutant mark-not-due 'let gate = if s.force_next && !s.stopped {' 'let gate = if false && !s.stopped {'
mutant armed-at-start 'if settings.windows == 0 { u64::MAX }' 'if false { u64::MAX }'
mutant not-labelled 'if force { " forced" } else { "" }' 'if force { "" } else { "" }'
mutant done-before-forced ' && s.forced >= self.settings.forced && !open' ' && !open'
mutant forced-takes-timed '} else if s.timed >= self.settings.windows || now < s.next_arm {' '} else if s.windows >= self.settings.windows || now < s.next_arm {'
mutant forced-arms 's.timed += 1;
                s.next_arm = now + self.settings.interval;
            }' 's.timed += 1;
            }
            s.next_arm = now + self.settings.interval;'
mutant journal-cap 'if self.written.load(Ordering::Relaxed) >= self.settings.journal {' 'if false {'
mutant idle-early 's.batches.is_empty() && s.passes.is_empty() && s.writing == 0' 's.batches.is_empty() && s.passes.is_empty()'
cp "$RS" "$DEST"
[ $missed = 0 ] && echo "PASS: every mutant caught" || { echo "FAIL: a mutant was missed"; exit 1; }
