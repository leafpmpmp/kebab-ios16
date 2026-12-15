#!/bin/bash
# kebab hj-0027: run apple-probe.m on the Mac, each case in a process of its own. usage: bash apple-probe.sh WORKDIR
# A case Metal stops (an assert, a crash) prints its exit status instead of its line.
set -u
work=$1
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$work" && cd "$work" || exit 1
DEVELOPER_DIR=${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer} xcrun clang -fobjc-arc -O1 -Wall \
    -framework Metal -framework Foundation "$here/apple-probe.m" -o apple-probe || exit 1
for size in "846 1827" "1125 2436" "217 215"; do
    for c in exact image-floor image-minus-row image-zero region-blocks-up region-past region-short origin-odd region-in-blocks row-padded offset halves; do
        out=$(./apple-probe $size $c 2>stderr.txt); status=$?
        if [ $status -eq 0 ]; then echo "$out"; else echo "$size $c stopped status=$status $(head -c 160 stderr.txt | tr '\n' ' ')"; fi
    done
done
