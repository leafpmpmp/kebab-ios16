#!/bin/bash
# kebab 0103 and 0104 host test: bash build.sh PATCHED_TREE WORKDIR (WORKDIR empty or absent). gcc, ASan/UBSan, python3.
# Cuts the snapshot section from the patched kebab_log_pull.c and runs SNAPLS over a made folder tree (make-tree.py)
# through kshim.h's stand-ins, checks what it prints (check.py), and runs SNAPASIDE and SNAPBACK over the trees of
# move-test.py; then mutants of the section, each of which must fail one of them; then the wiring.
set -u
TREE="$1"; W="$2"; HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
python3 -I - "$TREE/bsd/dev/kebab_log_pull.c" "$W/snap.inc" <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
a = '/* ---- kebab 0103: the snapshot listing ---- */'
b = '/* ---- what is sent'
assert t.count(a) == 1 and t.count(b) == 1 and t.index(a) < t.index(b)
open(sys.argv[2], 'w').write(t[t.index(a):t.index(b)])
PY
run() {  # run DIR: DIR/snap.inc built, run over a fresh tree, and checked
  gcc -std=c11 -O1 -g -Wall -Wextra -Werror -Wno-unused-function -Wno-type-limits -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I "$1" "$HERE/test.c" "$HERE/shim.c" -o "$1/test" > "$1/build.log" 2>&1 || { echo "  build failed: $(head -n 3 "$1/build.log")"; return 1; }
  python3 -I "$HERE/make-tree.py" "$1/tree" "$1/expect.json" || { echo "  tree failed"; return 1; }
  SNAP_TREE="$1/tree" "$1/test" > "$1/out.txt" 2> "$1/err.txt" || { echo "  run failed: $(head -n 2 "$1/err.txt")"; return 1; }
  python3 -I "$HERE/check.py" "$1/out.txt" "$1/expect.json" > "$1/check.log" 2>&1 || return 1
  python3 -I "$HERE/move-test.py" "$1/test" "$1/mt" > "$1/move.log" 2>&1
}
mkdir -p "$W/real" && cp "$W/snap.inc" "$W/real/"
if run "$W/real"; then tail -n 1 "$W/real/check.log"; tail -n 1 "$W/real/move.log"; else
  echo "FAIL"; cat "$W/real/check.log" "$W/real/move.log" 2>/dev/null | head -n 30; exit 1; fi
missed=0; count=0
mutant() {  # mutant NAME OLD NEW: OLD must appear once in snap.inc
  local d="$W/m-$1"
  count=$((count + 1))
  mkdir -p "$d" && cp "$W/snap.inc" "$d/"
  python3 -I - "$d/snap.inc" "$2" "$3" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[2]) != 1:
    raise SystemExit(1)
open(sys.argv[1], 'w').write(t.replace(sys.argv[2], sys.argv[3]))
PY
  if run "$d" > "$d/why.txt" 2>&1; then echo "  mutant $1: NOT caught"; missed=1; fi
  rm -rf "$d/tree" "$d/mt"
}
T=$'\t'; NL=$'\n'
mutant uuid-off 'if (snap_uuid_at(in + i, n - i)) {' 'if (0 && snap_uuid_at(in + i, n - i)) {'
mutant mask-off 'if (snap_hex(in[i])) {' 'if (0) {'
mutant hex-off 'hex >= SNAP_HEX_RUN ? snap_put' 'hex >= SNAP_HEX_RUN * 1000 ? snap_put'
mutant uuid-35 "i += 36;${NL}${T}${T}${T}${T}continue;" "i += 35;${NL}${T}${T}${T}${T}continue;"
mutant hex-17 '#define SNAP_HEX_RUN    16u' '#define SNAP_HEX_RUN    17u'
mutant printable "c >= 0x20 && c < 0x7f ? (char)c : '?'" '(char)c'
mutant follow-entry 'vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) != 0) {' 'vnode_lookup(w->path, 0, &vp, w->context)) != 0) {'
mutant follow-steps 'error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context);' 'error = vnode_lookup(w->path, 0, &vp, w->context);'
mutant depth-plus-1 'if (folder && w->depth < SNAP_DEPTH) {' 'if (folder && w->depth <= SNAP_DEPTH) {'
mutant root-limit-off 'if (w->entries >= SNAP_ROOT_MOST) {' 'if (0) {'
mutant all-limit-off 'if (w->all >= SNAP_ALL_MOST) {' 'if (0) {'
mutant root-limit-stops-all "w->root_full = true;${NL}${T}${T}return 1;" "w->root_full = w->full = true;${NL}${T}${T}return 1;"
mutant container-named 'snprintf(who, sizeof(who), "app %u", w->apps);' 'snprintf(who, sizeof(who), "%.*s", (int)length, name);'
mutant length-check-off 'if (at + 1 + length >= MAXPATHLEN) {' 'if (0) {'
mutant dot-listed "!(dp->d_namlen == 1 && dp->d_name[0] == '.') &&" ''
mutant times-swapped '*made = error == 0 && VATTR_IS_SUPPORTED(&w->va, va_create_time) ? (long)w->va.va_create_time.tv_sec' '*made = error == 0 && VATTR_IS_SUPPORTED(&w->va, va_create_time) ? (long)w->va.va_modify_time.tv_sec'
mutant no-put "vnode_put(vp);${NL}${T}if (file) {" "if (file) {"
mutant no-close '(void)VNOP_CLOSE(dvp, FREAD, w->context);' ''
mutant path-not-restored "w->path[at] = 0;${NL}${T}return w->root_full || w->full ? 1 : 0;" "return w->root_full || w->full ? 1 : 0;"
mutant anchors-unfiltered 'memcmp(name, snap_anchor, sizeof(snap_anchor) - 1) != 0) {' '0) {'
mutant shown-unchecked 'if (!snap_mask(relative, strlen(relative), w->shown, SNAP_SHOWN_MOST + 1)) {' 'if (!snap_mask(relative, strlen(relative), w->shown, MAXPATHLEN)) {'
# kebab 0104
mutant arm-slash "|| (c >= '0' && c <= '9');" "|| (c >= '0' && c <= '9') || c == '/';"
mutant arm-first-dot "if (!plain && (i == 0 || (c != '.' && c != '-'))) {" "if (!plain && (c != '.' && c != '-')) {"
mutant arm-dash-off "(c != '.' && c != '-')" "(c != '.')"
mutant arm-101 'if (n == 0 || n > SNAP_BUNDLE_MOST) {' 'if (n == 0 || n > SNAP_BUNDLE_MOST + 1) {'
mutant arm-100 'if (n == 0 || n > SNAP_BUNDLE_MOST) {' 'if (n == 0 || n >= SNAP_BUNDLE_MOST) {'
mutant arm-empty 'if (n == 0 || n > SNAP_BUNDLE_MOST) {' 'if (n > SNAP_BUNDLE_MOST) {'
mutant arm-no-eol "if (n >= length) {${NL}${T}${T}snap_wrong = \"no end of line\";" "if (0) {${NL}${T}${T}snap_wrong = \"no end of line\";"
mutant arm-past-length "while (n < length && text[n] != '\\n') {" "while (text[n] != '\\n') {"
mutant match-two 'if (w->full || w->matches != 1) {' 'if (w->full || w->matches < 1) {'
mutant match-full-ignored 'if (w->full || w->matches != 1) {' 'if (w->matches != 1) {'
mutant containers-unlimited 'if (++w->apps > SNAP_CONTAINERS_MOST) {' 'if (++w->apps > SNAP_CONTAINERS_MOST * 2) {'
mutant match-unfollowed 'if (snap_folder_steps(w) == 0 && ++w->matches == 1) {' 'if (snap_folder_steps(w) != ENOENT && ++w->matches == 1) {'
mutant match-group-end 'snap_group_end);' '"");'
mutant back-under 'w->under = snap_back ? snap_old : snap_here;' 'w->under = snap_here;'
mutant aside-reversed 'snap_moved(verb, w, snap_here, snap_old, snap_rename_in(w, snap_here, snap_old));' 'snap_moved(verb, w, snap_here, snap_old, snap_rename_in(w, snap_old, snap_here));'
mutant back-goes-on "say(\"KEBAB SNAPBACK %s: nothing changed\\n\", w->bundle);${NL}${T}${T}${T}goto end;" "say(\"KEBAB SNAPBACK %s: nothing changed\\n\", w->bundle);"
mutant back-new-kept 'error = snap_rename_in(w, snap_here, snap_new);' 'error = 0;'
mutant back-link-moved "if (!folder) {${NL}${T}${T}${T}say(\"KEBAB SNAPBACK" "if (!folder && 0) {${NL}${T}${T}${T}say(\"KEBAB SNAPBACK"
mutant back-lookup-follows 'if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {' 'if ((error = vnode_lookup(w->path, 0, &vp, w->context)) == 0) {'
mutant asked-twice "snap_wrong = \"nothing asked\";${NL}${T}snap_bundle[0] = 0;" "snap_bundle[0] = 0;"
mutant asked-at-start 'static const char *snap_wrong = "nothing asked";' 'static const char *snap_wrong;'
mutant move-put-missing "vnode_put(vp);${NL}${T}${T}if (!folder) {" "if (!folder) {"
mutant found-not-freed 'kfree_data(w->found, MAXPATHLEN);' ';'
[ "$missed" = 0 ] || { echo "FAIL: a mutant was missed"; exit 1; }
echo "snap list host: $count mutants, each caught"
python3 -I "$HERE/check.py" --wiring "$TREE" || exit 1
python3 -I "$HERE/tool-test.py" "$HERE/../../kebab-snapls.py" || exit 1
