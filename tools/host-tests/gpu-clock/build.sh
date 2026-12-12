#!/bin/bash
# Host test of kebab 0088 (tools/patch-kebab-gpu-clock.py): the GMU's performance table and start votes as the
# patched tree has them. Each GPU level's vote is made again here, as Linux's a6xx_gmu_rpmh_arc_votes_init()
# makes it, from the command DB's gfx.lvl and mx.lvl as KebabGmuHfiInitMetadataCheck() holds them (lifted out
# of KebabGmuHfiInitCore.h), and /chosen's hios-gpu-level is read through stand-in device-tree lookups. Under
# ASan and UBSan.
# Usage, in an empty directory, with a tree patched through 0088:
#   bash <repo>/tools/host-tests/gpu-clock/build.sh XNU_TREE
set -u
[ $# -eq 1 ] || { echo "usage: build.sh XNU_TREE" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
T=$1
mkdir -p src/pexpert || exit 1
cp "$T/osfmk/kern/KebabGmuHfiInitTables.h" "$T/osfmk/kern/KebabGmuHfiInitCore.h" "$T/osfmk/kern/KebabGmuHfiCore.h" src/ || exit 1
python3 -I - "$T/osfmk/kern/KebabGmuHfiInitCore.h" src/metadata.inc <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
a = ' static const uint32_t address[7]='
b = '{530000,196624,0,0,0,0,0,0}};\n'
assert t.count(a) == 1 and t.count(b) == 1, 'KebabGmuHfiInitMetadataCheck() changed'
i = t.index(a)
j = t.index(b) + len(b)
open(sys.argv[2], 'w').write(t[i:j])
PY
cp "$H/device_tree.h" src/pexpert/device_tree.h || exit 1
cp "$H/test.c" test.c || exit 1
cc -std=gnu11 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra -Werror \
    -Wno-unused-function -Wno-unused-parameter -Wno-misleading-indentation -DKERNEL -Isrc -o clock-test test.c || exit 1
./clock-test
