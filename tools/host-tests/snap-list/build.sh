#!/bin/bash
# kebab 0103 to 0106 host test: bash build.sh PATCHED_TREE WORKDIR (WORKDIR empty or absent). gcc, ASan/UBSan, python3.
# Cuts the snapshot section from the patched kebab_log_pull.c and runs SNAPLS over a made folder tree (make-tree.py)
# through kshim.h's stand-ins, checks what it prints (check.py), and runs SNAPASIDE and SNAPBACK over the trees of
# move-test.py, and SNAPGET over the trees of get-test.py (0105, with the sending helpers and file_read() cut too),
# and SNAPLS's PaperBoardUI roots, PBASIDE and PBBACK over the trees of pb-test.py (0106, its section cut as pb.inc);
# then mutants of the sections, each of which must fail one of them; then the wiring.
set -u
TREE="$1"; W="$2"; HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W" && [ -z "$(ls -A "$W")" ] || { echo "work dir not empty"; exit 1; }
python3 -I - "$TREE/bsd/dev/kebab_log_pull.c" "$W" <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
def cut(a, b, name, keep_b=False):
    assert t.count(a) == 1 and t.count(b) == 1 and t.index(a) < t.index(b), name
    open(sys.argv[2] + '/' + name, 'w').write(t[t.index(a):t.index(b) + (len(b) if keep_b else 0)])
cut('/* ---- kebab 0103: the snapshot listing ---- */', '/* ---- kebab 0106: PaperBoardUI', 'snap.inc')
cut('/* ---- kebab 0106: PaperBoardUI', '/* ---- what is sent', 'pb.inc')
cut('/* ---- what is sent', '/* ---- the file ---- */', 'sent.inc')
cut('static int\nfile_read(', '\treturn error != 0 ? error : residual != 0 ? EIO : 0;\n}\n', 'fileread.inc', True)
cut('/* ---- kebab 0105: one app', '/* ---- end of kebab 0105 ---- */', 'get.inc')
PY
run() {  # run DIR: DIR/snap.inc built, run over a fresh tree, and checked
  gcc -std=c11 -O1 -g -Wall -Wextra -Werror -Wno-unused-function -Wno-type-limits -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I "$1" "$HERE/test.c" "$HERE/shim.c" -o "$1/test" > "$1/build.log" 2>&1 || { echo "  build failed: $(head -n 3 "$1/build.log")"; return 1; }
  python3 -I "$HERE/make-tree.py" "$1/tree" "$1/expect.json" || { echo "  tree failed"; return 1; }
  SNAP_TREE="$1/tree" "$1/test" > "$1/out.txt" 2> "$1/err.txt" || { echo "  run failed: $(head -n 2 "$1/err.txt")"; return 1; }
  python3 -I "$HERE/check.py" "$1/out.txt" "$1/expect.json" > "$1/check.log" 2>&1 || return 1
  python3 -I "$HERE/move-test.py" "$1/test" "$1/mt" > "$1/move.log" 2>&1 || return 1
  python3 -I "$HERE/get-test.py" "$1/test" "$HERE/../../kebab-snapget.py" "$1/gt" > "$1/get.log" 2>&1 || return 1
  python3 -I "$HERE/pb-test.py" "$1/test" "$1/pt" > "$1/pb.log" 2>&1
}
INCS="snap.inc pb.inc sent.inc fileread.inc get.inc"
mkdir -p "$W/real" && for i in $INCS; do cp "$W/$i" "$W/real/"; done
if run "$W/real"; then tail -n 1 "$W/real/check.log"; tail -n 1 "$W/real/move.log"; tail -n 1 "$W/real/get.log"; tail -n 1 "$W/real/pb.log"; else
  echo "FAIL"; cat "$W/real/check.log" "$W/real/move.log" "$W/real/get.log" "$W/real/pb.log" 2>/dev/null | head -n 30; exit 1; fi
missed=0; count=0
mutant() {  # mutant NAME OLD NEW [FILE]: OLD must appear once in FILE (snap.inc)
  local d="$W/m-$1" f="${4:-snap.inc}"
  count=$((count + 1))
  mkdir -p "$d" && for i in $INCS; do cp "$W/$i" "$d/"; done
  python3 -I - "$d/$f" "$2" "$3" <<'PY' || { echo "  mutant $1: not applied"; missed=1; return; }
import sys
t = open(sys.argv[1]).read()
if t.count(sys.argv[2]) != 1:
    raise SystemExit(1)
open(sys.argv[1], 'w').write(t.replace(sys.argv[2], sys.argv[3]))
PY
  if run "$d" > "$d/why.txt" 2>&1; then echo "  mutant $1: NOT caught"; missed=1; fi
  rm -rf "$d/tree" "$d/mt" "$d/gt" "$d/pt"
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
# kebab 0105 (get.inc)
G=get.inc
mutant get-ktx-off 'memcmp(name + length - (sizeof(snapget_end) - 1), snapget_end, sizeof(snapget_end) - 1) != 0) {' '0) {' $G
mutant get-ktx-bare 'if (length < sizeof(snapget_end) ||' 'if (length < sizeof(snapget_end) - 1 ||' $G
mutant get-17-files 'if (g->files >= SNAPGET_FILES_MOST) {' 'if (g->files > SNAPGET_FILES_MOST) {' $G
mutant get-stop-ignored "g->stopped = true;${NL}${T}${T}return 1;" "return 1;" $G
mutant get-65537 '} else if (size > SNAPGET_FILE_MOST) {' '} else if (size > SNAPGET_FILE_MOST + 1) {' $G
mutant get-65536-refused '} else if (size > SNAPGET_FILE_MOST) {' '} else if (size >= SNAPGET_FILE_MOST) {' $G
mutant get-file-follows 'vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) != 0) {' 'vnode_lookup(w->path, 0, &vp, w->context)) != 0) {' $G
mutant get-not-regular-read "if (!file) {" "if (0) {" $G
mutant get-size-unchecked '} else if (!sized) {' '} else if (0) {' $G
mutant get-not-blanked 'kebab_wifi_known_forms_blank(g->forms, g->count, g->data, (uint32_t)size, found);' ';' $G
mutant get-no-network-goes-on 'if ((g->forms = kebab_wifi_known_forms_make(&g->count)) == NULL) {' 'if ((g->forms = kebab_wifi_known_forms_make(&g->count)) == NULL && 0) {' $G
mutant get-two-apps 'if (g->w.full || g->w.matches != 1) {' 'if (g->w.full || g->w.matches < 1) {' $G
mutant get-find-unfollowed 'if (snap_folder_steps(w) == 0) {' 'if (snap_folder_steps(w) != ENOENT) {' $G
mutant get-find-one-root "for (unsigned r = 0; r < SNAPGET_ROOTS; r++) {" "for (unsigned r = 0; r < 1; r++) {" $G
mutant get-find-counted-twice "${T}${T}${T}break;${NL}" "" $G
mutant get-downscaled-unread 'for (unsigned f = 0; f < SNAPGET_FOLDERS && !g->stopped; f++) {' 'for (unsigned f = 0; f < 1 && !g->stopped; f++) {' $G
mutant get-steps-off "if (error == 0) {${NL}${T}${T}${T}${T}error = snap_read_folder" "if (1) {${NL}${T}${T}${T}${T}error = snap_read_folder" $G
mutant get-missing-told '== ENOENT) {' '== -12345) {' $G
mutant get-group-end 'snap_group_end, snapget_folders[f]);' '"", snapget_folders[f]);' $G
mutant get-shown-shifted 'g->w.root_length = strlen(g->w.found) + 1 + strlen(g->root);' 'g->w.root_length = strlen(g->w.found) + strlen(g->root);' $G
mutant get-crc-unset 'g->s.crc = 0xffffffffu;' ';' $G
mutant get-nothing-printed 'g->s.to = ~0ull;' ';' $G
mutant get-last-line-lost "if (g->s.used != 0) {" "if (0) {" $G
mutant get-stream-carried 'memset(&g->s, 0, sizeof(g->s));' ';' $G
mutant get-others-uncounted "g->others++;" ";" $G
mutant get-refused-uncounted "g->refused++;${NL}${T}${T}return 0;${NL}${T}}${NL}${T}kebab_wifi" "return 0;${NL}${T}}${NL}${T}kebab_wifi" $G
mutant get-no-put "vnode_put(vp);${NL}${T}w->path[at] = 0;${NL}${T}if (error != 0) {" "w->path[at] = 0;${NL}${T}if (error != 0) {" $G
mutant get-path-kept "w->path[at] = 0;${NL}${T}if (error != 0) {" "if (error != 0) {" $G
mutant get-forms-kept 'kebab_wifi_known_forms_free(g->forms);' ';' $G
mutant get-asked-kept "${T}snapget_asked = false;${NL}" "" $G
mutant get-wrong-kept "snapget_asked = false;${NL}${T}snap_wrong = \"nothing asked\";" "snapget_asked = false;" $G
mutant get-arm-not-checked 'if (!snapget_asked || snap_wrong != NULL) {' 'if (!snapget_asked) {' $G
# kebab 0106: SNAPLS's PaperBoardUI roots and the address mask (snap.inc)
mutant pb-address-off 'if (address != 0) {' 'if (0) {'
mutant pb-address-run-on '(run == 0 || snap_address_at(in + i + run, n - i - run) == 0)) {' '1) {'
mutant pb-address-lower "(s[1] != 'x' && s[1] != 'X')" "s[1] != 'x'"
mutant pb-address-short 'while (length < left && snap_hex(s[length])) {' 'while (0) {'
mutant pb-apps-unlisted 'if (snap_pb_root(w, who, snap_apps, name, length, r, w->apps_pb_with)) {' 'if (0) {'
mutant pb-mobile-unlisted 'snap_root(w, "system", snap_pb_roots[r]);' ';'
mutant pb-systems-unlisted 'if (!w->full && (error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {' 'if (0) {'
mutant pb-systems-after-full 'if (!w->full && (error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {' 'if ((error = snap_read_folder(w, snap_systems, snap_system_each)) != 0) {'
mutant pb-mobile-after-full 'for (unsigned r = 0; r < SNAP_PB_ROOTS && !w->full; r++) {' 'for (unsigned r = 0; r < SNAP_PB_ROOTS; r++) {'
mutant pb-sys-named 'snprintf(who, sizeof(who), "sys %u", w->systems);' 'snprintf(who, sizeof(who), "%.*s", (int)length, name);'
mutant pb-root-unfollowed "${T}error = snap_folder_steps(w);${NL}${T}if (error == ENOENT) {${NL}${T}${T}return 0;" "${T}error = 0;${NL}${T}if (error == ENOENT) {${NL}${T}${T}return 0;"
mutant pb-uncounted "${T}with[r]++;${NL}${T}snap_root(w, who, snap_pb_roots[r]);" "${T}snap_root(w, who, snap_pb_roots[r]);"
mutant pb-one-root '#define SNAP_PB_ROOTS   (sizeof(snap_pb_roots) / sizeof(snap_pb_roots[0]))' '#define SNAP_PB_ROOTS   1u'
mutant pb-full-goes-on 'return w->full ? 1 : 0;' 'return 0;'
# kebab 0106: PBASIDE and PBBACK (pb.inc)
B=pb.inc
mutant pb-arm-ignored 'if (pb_wrong != NULL) {' 'if (0) {' $B
mutant pb-asked-twice "pb_wrong = \"nothing asked\";${NL}${T}say" "say" $B
mutant pb-asked-at-start 'static const char *pb_wrong = "nothing asked";' 'static const char *pb_wrong;' $B
mutant pb-two 'if (w->full || w->matches != 1) {' 'if (w->full || w->matches < 1) {' $B
mutant pb-full-ignored 'if (w->full || w->matches != 1) {' 'if (w->matches != 1) {' $B
mutant pb-unlimited 'if (++w->systems > SNAP_CONTAINERS_MOST) {' 'if (++w->systems > SNAP_CONTAINERS_MOST * 2) {' $B
mutant pb-unfollowed 'if (snap_folder_steps(w) == 0 && ++w->matches == 1) {' 'if (snap_folder_steps(w) != ENOENT && ++w->matches == 1) {' $B
mutant pb-back-under 'w->under = pb_back ? pb_old : pb_here;' 'w->under = pb_here;' $B
mutant pb-aside-reversed 'snap_moved(verb, w, pb_here, pb_old, snap_rename_in(w, pb_here, pb_old));' 'snap_moved(verb, w, pb_here, pb_old, snap_rename_in(w, pb_old, pb_here));' $B
mutant pb-back-goes-on "say(\"KEBAB PBBACK %s: nothing changed\\n\", w->bundle);${NL}${T}${T}${T}goto end;" "say(\"KEBAB PBBACK %s: nothing changed\\n\", w->bundle);" $B
mutant pb-back-new-kept 'error = snap_rename_in(w, pb_here, pb_new);' 'error = 0;' $B
mutant pb-back-link-moved "if (!folder) {${NL}${T}${T}${T}say(\"KEBAB PBBACK" "if (!folder && 0) {${NL}${T}${T}${T}say(\"KEBAB PBBACK" $B
mutant pb-back-lookup-follows 'if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {' 'if ((error = vnode_lookup(w->path, 0, &vp, w->context)) == 0) {' $B
mutant pb-found-not-freed 'kfree_data(w->found, MAXPATHLEN);' ';' $B
mutant pb-put-missing "vnode_put(vp);${NL}${T}${T}if (!folder) {" "if (!folder) {" $B
mutant pb-apps-looked-at 'snap_read_folder(w, snap_systems, pb_find_each)' 'snap_read_folder(w, snap_apps, pb_find_each)' $B
mutant pb-found-in-apps 'snprintf(w->found, MAXPATHLEN, "%s/%.*s", snap_systems, (int)length, name);' 'snprintf(w->found, MAXPATHLEN, "%s/%.*s", snap_apps, (int)length, name);' $B
mutant pb-old-is-new 'static const char pb_old[] = "Library/Caches/com.apple.PaperBoardUI.kebab-old";' 'static const char pb_old[] = "Library/Caches/com.apple.PaperBoardUI.kebab-new";' $B
[ "$missed" = 0 ] || { echo "FAIL: a mutant was missed"; exit 1; }
echo "snap list host: $count mutants, each caught"
python3 -I "$HERE/check.py" --wiring "$TREE" || exit 1
python3 -I "$HERE/tool-test.py" "$HERE/../../kebab-snapls.py" || exit 1
rm -rf "$W/ktx"
python3 -I "$HERE/ktx-test.py" "$HERE/../../kebab-ktx.py" "$W/ktx" || exit 1
