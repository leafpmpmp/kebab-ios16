#!/bin/bash
# hj-0019 host test, on the Mac: bash build.sh HOUJI_WORKTREE TEST_CPP WORKDIR (WORKDIR empty or absent).
# 1. houji's own check (checks/gpu-cpu-profile.py: the real Mach suspend/read/resume, its analyzer) on the patched tree;
# 2. five scenarios of the patched header's writer on a real host thread, with short windows;
# 3. mutants of the header, each of which must fail a scenario.
set -u
H="$1"; T="$2"; W="$3"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
python3 -I "$H/checks/gpu-cpu-profile.py" || { echo "FAIL houji check"; exit 1; }

scenario_flags() {
  case $1 in
    1) echo "-DHOUJI_GPU_CPU_PROFILE=1 -DHOUJI_CPU_PROFILE_WINDOW_US=400000ull" ;;
    2) echo "-DHOUJI_GPU_CPU_PROFILE=1 -DHOUJI_CPU_PROFILE_DEADLINE_US=300000ull" ;;
    3) echo "-DHOUJI_GPU_CPU_PROFILE=1 -DHOUJI_CPU_PROFILE_BYTES=600ull" ;;
    4) echo "-DHOUJI_GPU_CPU_PROFILE=1" ;;
    5) echo "-DHOUJI_GPU_CPU_PROFILE=0" ;;
  esac
}
# run_all INCLUDE_DIR TAG: 0 if every scenario passed
run_all() {
  local inc="$1" tag="$2" failed=0
  for s in 1 2 3 4 5; do
    # shellcheck disable=SC2046
    xcrun clang++ -std=c++17 -O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -Wall -Wno-unused-function \
      -DSCENARIO=$s $(scenario_flags $s) -I "$inc" "$T" -o "$W/$tag-s$s" > "$W/$tag-s$s.build.log" 2>&1 || { echo "  $tag s$s: build failed"; failed=1; continue; }
    mkdir -p "$W/$tag-d$s"
    "$W/$tag-s$s" "$W/$tag-d$s" > "$W/$tag-s$s.log" 2>&1 || failed=1
  done
  return $failed
}
mkdir -p "$W/inc"
cp "$H/graphics/metal/AdrenoMetal/NativeMetalCpuProfile.h" "$W/inc/"
if run_all "$W/inc" real; then
  echo "scenarios: 5 passed"; grep -h "samples" "$W"/real-s1.log
else
  echo "FAIL scenarios"; tail -n 5 "$W"/real-s*.log; exit 1
fi

H0="$W/inc/NativeMetalCpuProfile.h"
mutant() {  # mutant NAME OLD NEW
  local name="$1" old="$2" new="$3" d="$W/m-$1"
  mkdir -p "$d"
  python3 -I - "$H0" "$d/NativeMetalCpuProfile.h" "$old" "$new" <<'PY' || { echo "  mutant $name: not applied"; return 2; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[3]) != 1:
    raise SystemExit(1)
open(sys.argv[2], 'w').write(t.replace(sys.argv[3], sys.argv[4]))
PY
  if run_all "$d" "m-$name" 2>/dev/null; then echo "  mutant $name: NOT caught"; return 1; fi
  echo "  mutant $name: caught"; return 0
}
missed=0
mutant no-thread-state 'state.store(stopped?Failed:!ok?Full:!began?NoThread:Done);' 'state.store(stopped?Failed:!ok?Full:Done);' || missed=1
mutant full-state 'state.store(stopped?Failed:!ok?Full:!began?NoThread:Done);' 'state.store(stopped?Failed:!began?NoThread:Done);' || missed=1
mutant every-phase-draw 'if(s.phase==Draw){' 'if(true){' || missed=1
mutant waiting-counted 'if(s.state==TH_STATE_RUNNING)' 'if(s.state!=TH_STATE_RUNNING)' || missed=1
mutant piece-stride 'i+=80,piece++' 'i+=79,piece++' || missed=1
mutant piece-count 'piece<4;' 'piece<2;' || missed=1
mutant bytes-kept '  bytesWritten.store(written);' '' || missed=1
mutant no-file-state 'state.store(NoFile);' '' || missed=1
mutant sampling-state 'if(!began){began=micros();state.store(Sampling);}' 'if(!began){began=micros();}' || missed=1
mutant deadline-window 'micros()-opened<kDeadlineUs' 'micros()-opened<kDurationUs' || missed=1
mutant folder-copy 'strlcpy(folder,cache,sizeof folder);folderSet' 'folderSet' || missed=1
mutant header-window '(unsigned long long)kPeriodUs,(unsigned long long)kDurationUs' '(unsigned long long)kPeriodUs,(unsigned long long)90000000' || missed=1
[ $missed = 0 ] && echo "mutants: all caught" || { echo "FAIL mutants"; exit 1; }
