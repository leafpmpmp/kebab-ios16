#!/usr/bin/env python3
"""kebab 0103 to 0107 host test checks.

check.py OUT.txt EXPECT.json   the listing against what make-tree.py says it must be
check.py --wiring TREE         SNAPLS's wiring (0103), SNAPASIDE's and SNAPBACK's (0104), SNAPGET's (0105) and
                               PBASIDE's and PBBACK's (0106) and POSTERASIDE's and POSTERBACK's (0107) in the
                               patched kebab_usb.c, kebab_log_pull.c and vfs_syscalls.c, then mutants of each
"""
import json
import re
import sys

UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
RUN = re.compile(r'[0-9A-Fa-f][0-9A-Fa-f-]*')
ENTRY = re.compile(r'^KEBAB SNAPLS ([fdo] |a path of \d+ characters, not listed$|.*: gone, error \d+$)')


def listing(out_path, expect_path):
    raw = open(out_path, 'rb').read()
    e = json.load(open(expect_path))
    errors = []
    if any(b < 0x20 and b != 0x0a or b >= 0x7f for b in raw):
        errors.append('a byte outside printable ASCII')
    text = raw.decode('ascii', 'replace')
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    for line in lines:
        if not line.startswith('KEBAB SNAPLS'):
            errors.append('not a SNAPLS line: %r' % line[:80])
        if len(line) >= 319:
            errors.append('a line long enough to have been cut: %r' % line[:80])
        if UUID.search(line):
            errors.append('a UUID printed: %r' % line[:120])
        for run in RUN.findall(line):
            if sum(c != '-' for c in run) >= 16:
                errors.append('a hex run printed: %r' % line[:120])
    if not lines or lines[0] != e['first']:
        errors.append('first line %r' % (lines[0] if lines else None))
    if not lines or lines[-1] != e['last']:
        errors.append('last line %r' % (lines[-1] if lines else None))
    for want in e['lines']:
        n = lines.count(want)
        if n != 1:
            errors.append('%d copies of %r' % (n, want))
    for p in e['patterns']:
        if not any(re.search(p, line) for line in lines):
            errors.append('nothing matches %r' % p)
    for p in e['forbidden']:
        hits = [line for line in lines if re.search(p, line)]
        if hits:
            errors.append('%r matches %r' % (p, hits[0][:120]))
    entries = sum(1 for line in lines if ENTRY.match(line))
    if entries != e['entries']:
        errors.append('%d entry lines, not %d' % (entries, e['entries']))
    for x in errors[:12]:
        print('  ' + x)
    if errors:
        print('FAIL (%d)' % len(errors))
        return 1
    print('listing passed: %d lines, %d entries, %d exact lines, %d patterns, %d forbidden' % (
        len(lines), entries, len(e['lines']), len(e['patterns']), len(e['forbidden'])))
    return 0


def wiring(usb, pull):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_SNAP_LIST', '134') not in defines:
        errors.append('UD_SNAP_LIST is not 134')
    elif numbers['134'] != ['UD_SNAP_LIST']:
        errors.append('134 is shared: %s' % numbers['134'])
    seen = re.findall(r'ud_command_seen\(buf, received, "([^"]*)", sizeof\("([^"]*)"\) - 1\)\) \{\n\t+return (UD_\w+);', usb)
    if any(a != b for a, b, _ in seen):
        errors.append('a command whose length is of another string')
    ours = [a for a, _, r in seen if r == 'UD_SNAP_LIST']
    if ours != ['SNAPLS\\n']:
        errors.append('the command returning UD_SNAP_LIST: %s' % ours)
    if usb.count('return UD_SNAP_LIST;') != 1:
        errors.append('UD_SNAP_LIST returned %d times' % usb.count('return UD_SNAP_LIST;'))
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    if commands.count('SNAPLS\n') != 1:
        errors.append('SNAPLS appears %d times' % commands.count('SNAPLS\n'))
    for c in commands:
        if c != 'SNAPLS\n' and (c in 'SNAPLS\n' or 'SNAPLS\n' in c):
            errors.append('%r and SNAPLS overlap' % c)
    if usb.count('command == UD_SNAP_LIST') != 1 or not re.search(
            r'\} else if \(command == UD_SNAP_LIST\) \{[^\n]*\n\t\tkebab_snap_list\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if', usb):
        errors.append('the dispatch is not kebab_snap_list() and a flush')
    if usb.count('extern void kebab_snap_list(void);') != 1:
        errors.append('no extern')
    if not re.search(r'^void\nkebab_snap_list\(void\)\n\{', pull, re.M) or pull.count('\nkebab_snap_list(void)\n') != 1:
        errors.append('kebab_snap_list is not defined once, not static')
    if pull.count('/* ---- kebab 0103: the snapshot listing ---- */') != 1 or pull.count('void kebab_snap_list(void);') != 1:
        errors.append('the section or the prototype')
    return errors


USB_MUTANTS = [
    ('no flush', '\t\tkebab_snap_list();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_list();\n'),
    ('number shared', '#define UD_SNAP_LIST 134u', '#define UD_SNAP_LIST 133u'),
    ('wrong return', 'return UD_SNAP_LIST;          /* kebab 0103 */', 'return UD_LOG_LIST;           /* kebab 0103 */'),
    ('overlapping command', '"SNAPLS\\n", sizeof("SNAPLS\\n")', '"OGLS\\n", sizeof("OGLS\\n")'),
    ('wrong call', '\t\tkebab_snap_list();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_log_list();\n\t\tkebab_usb_log_flush();\n'),
    ('no extern', 'extern void kebab_snap_list(void);', 'extern void kebab_snap_lists(void);'),
]
PULL_MUTANTS = [
    ('static definition', '\nvoid\nkebab_snap_list(void)\n{', '\nstatic void\nkebab_snap_list(void)\n{'),
]


def arm_loop(word, back):
    w = 'sizeof("%s ") - 1' % word
    return ('\t\tfor (uint32_t i = 0; i + %s <= received; i++) {\n'
            '\t\t\tif (!memcmp(buf + i, "%s ", %s)) {\n'
            '\t\t\t\tkebab_snap_move_arm(%s, buf + i + %s,\n'
            '\t\t\t\t    received - i - (uint32_t)(%s));\n'
            '\t\t\t\treturn UD_SNAP_MOVE;\n'
            '\t\t\t}\n'
            '\t\t}\n') % (w, word, w, 'true' if back else 'false', w, w)


# the lines run 176 sends: no other command may be found in them
SENT = ['SNAPASIDE com.apple.mobilesafari\n', 'SNAPBACK com.apple.mobilesafari\n']
RENAME_CALL = ('\treturn renameat_internal(ctx, AT_FDCWD, CAST_USER_ADDR_T(from), AT_FDCWD, CAST_USER_ADDR_T(to), '
               'UIO_SYSSPACE,\n\t           RENAME_EXCL | RENAME_NOFOLLOW_ANY);\n')


def wiring_0104(usb, pull, vfs):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_SNAP_MOVE', '135') not in defines or numbers.get('135') != ['UD_SNAP_MOVE']:
        errors.append('UD_SNAP_MOVE is not 135 alone')
    for word, back in (('SNAPASIDE', False), ('SNAPBACK', True)):
        if usb.count(arm_loop(word, back)) != 1:
            errors.append('the %s loop' % word)
    if usb.count('return UD_SNAP_MOVE;') != 2 or usb.count('kebab_snap_move_arm(') != 3:
        errors.append('UD_SNAP_MOVE returned or armed elsewhere')
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    if commands.count('SNAPASIDE ') != 1 or commands.count('SNAPBACK ') != 1:
        errors.append('SNAPASIDE or SNAPBACK not once')
    for c in commands:
        if c not in ('SNAPASIDE ', 'SNAPBACK ') and any(c in s for s in SENT):
            errors.append('%r is found in a line run 176 sends' % c)
        if c not in ('SNAPASIDE ', 'SNAPBACK ') and ('SNAPASIDE ' in c or 'SNAPBACK ' in c):
            errors.append('%r holds SNAPASIDE or SNAPBACK' % c)
    if usb.count('command == UD_SNAP_MOVE') != 1 or not re.search(
            r'\} else if \(command == UD_SNAP_MOVE\) \{[^\n]*\n\t\tkebab_snap_move\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if', usb):
        errors.append('the dispatch is not kebab_snap_move() and a flush')
    for decl in ('extern void kebab_snap_move_arm(bool back, const char *text, uint32_t length);',
                 'extern void kebab_snap_move(void);'):
        if usb.count(decl) != 1:
            errors.append('no %s' % decl)
    for head in ('void\nkebab_snap_move_arm(bool back, const char *text, uint32_t length)\n{', 'void\nkebab_snap_move(void)\n{'):
        if pull.count('\n' + head) != 1 or pull.count('\n' + head.split('\n')[1] + '\n') != 1:
            errors.append('%s is not defined once, not static' % head.split('(')[0].split('\n')[1])
    if pull.count('extern int kebab_snap_rename(vfs_context_t context, const char *from, const char *to);') != 1:
        errors.append('no kebab_snap_rename declaration')
    m = re.search(r'\n#if defined\(KEBAB\)\n/\* kebab 0104:[^\n]*\n(?: \*[^\n]*\n)*int kebab_snap_rename\(vfs_context_t ctx, '
                  r'const char \*from, const char \*to\);\nint\nkebab_snap_rename\(vfs_context_t ctx, const char \*from, '
                  r'const char \*to\)\n\{\n((?:\t[^\n]*\n)+)\}\n#endif\n', vfs)
    if not m or m.group(1) != RENAME_CALL or vfs.count('kebab_snap_rename(') != 2:
        errors.append('kebab_snap_rename is not the exclusive, unfollowing kernel-space rename under KEBAB')
    return errors


USB_MUTANTS_0104 = [
    ('0104 number shared', '#define UD_SNAP_MOVE 135u', '#define UD_SNAP_MOVE 134u'),
    ('0104 back armed as aside', 'kebab_snap_move_arm(true, buf', 'kebab_snap_move_arm(false, buf'),
    ('0104 aside armed as back', 'kebab_snap_move_arm(false, buf', 'kebab_snap_move_arm(true, buf'),
    ('0104 a length off', 'received - i - (uint32_t)(sizeof("SNAPBACK ") - 1));',
     'received - i - (uint32_t)(sizeof("SNAPBACK ")));'),
    ('0104 no flush', '\t\tkebab_snap_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_move();\n'),
    ('0104 wrong call', '\t\tkebab_snap_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_list();\n\t\tkebab_usb_log_flush();\n'),
    ('0104 a command inside the line', '"SNAPLS\\n", sizeof("SNAPLS\\n")', '"SNAP", sizeof("SNAP")'),
]
PULL_MUTANTS_0104 = [
    ('0104 static move', '\nvoid\nkebab_snap_move(void)\n{', '\nstatic void\nkebab_snap_move(void)\n{'),
]
VFS_MUTANTS_0104 = [
    ('0104 links followed', 'RENAME_EXCL | RENAME_NOFOLLOW_ANY);', 'RENAME_EXCL);'),
    ('0104 not exclusive', 'RENAME_EXCL | RENAME_NOFOLLOW_ANY);', 'RENAME_NOFOLLOW_ANY);'),
    ('0104 swapped', 'RENAME_EXCL | RENAME_NOFOLLOW_ANY);', 'RENAME_SWAP | RENAME_NOFOLLOW_ANY);'),
    ('0104 user space', 'CAST_USER_ADDR_T(to), UIO_SYSSPACE,\n\t           RENAME_EXCL',
     'CAST_USER_ADDR_T(to), UIO_USERSPACE,\n\t           RENAME_EXCL'),
    ('0104 outside KEBAB', '#if defined(KEBAB)\n/* kebab 0104:', '#if 1\n/* kebab 0104:'),
]


GET_LOOP = ('\t\t/* kebab 0105: SNAPGET carries a bundle ID, copied out here before the buffer is re-armed */\n'
            '\t\tfor (uint32_t i = 0; i + sizeof("SNAPGET ") - 1 <= received; i++) {\n'
            '\t\t\tif (!memcmp(buf + i, "SNAPGET ", sizeof("SNAPGET ") - 1)) {\n'
            '\t\t\t\tkebab_snap_get_arm(buf + i + sizeof("SNAPGET ") - 1,\n'
            '\t\t\t\t    received - i - (uint32_t)(sizeof("SNAPGET ") - 1));\n'
            '\t\t\t\treturn UD_SNAP_GET;\n'
            '\t\t\t}\n'
            '\t\t}\n')
SENT_0105 = ['SNAPGET com.apple.mobilesafari\n']
GET_START, GET_END = '/* ---- kebab 0105: one app', '/* ---- end of kebab 0105 ---- */'
WRITES = ('kebab_snap_rename(', 'snap_rename_in(', 'kebab_snap_move(', 'UIO_WRITE', 'VNOP_WRITE', 'VNOP_REMOVE', 'VNOP_RENAME',
          'vnode_setattr(', 'unlink', 'O_CREAT', 'O_TRUNC', 'FWRITE')


def wiring_0105(usb, pull, vfs):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_SNAP_GET', '136') not in defines or numbers.get('136') != ['UD_SNAP_GET']:
        errors.append('UD_SNAP_GET is not 136 alone')
    if usb.count(GET_LOOP) != 1 or usb.count('return UD_SNAP_GET;') != 1 or usb.count('kebab_snap_get_arm(') != 2:
        errors.append('the SNAPGET loop, or UD_SNAP_GET returned or armed elsewhere')
    if usb.count(GET_LOOP) == 1 and usb.index(GET_LOOP) < usb.find('return UD_SNAP_MOVE;'):
        errors.append('the SNAPGET loop before the moves')
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    if commands.count('SNAPGET ') != 1:
        errors.append('SNAPGET not once')
    for c in commands:
        if c != 'SNAPGET ' and any(c in s for s in SENT_0105):
            errors.append('%r is found in a line run 177 sends' % c)
        if c != 'SNAPGET ' and 'SNAPGET ' in c:
            errors.append('%r holds SNAPGET' % c)
    if usb.count('command == UD_SNAP_GET') != 1 or not re.search(
            r'\} else if \(command == UD_SNAP_GET\) \{[^\n]*\n\t\tkebab_snap_get\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if', usb):
        errors.append('the dispatch is not kebab_snap_get() and a flush')
    for decl in ('extern void kebab_snap_get_arm(const char *text, uint32_t length);', 'extern void kebab_snap_get(void);'):
        if usb.count(decl) != 1:
            errors.append('no %s' % decl)
    for head in ('void\nkebab_snap_get_arm(const char *text, uint32_t length)\n{', 'void\nkebab_snap_get(void)\n{'):
        if pull.count('\n' + head) != 1 or pull.count('\n' + head.split('\n')[1] + '\n') != 1:
            errors.append('%s is not defined once, not static' % head.split('(')[0].split('\n')[1])
    if pull.count(GET_START) != 1 or pull.count(GET_END) != 1 or not pull.endswith(GET_END + '\n'):
        errors.append('the 0105 section is not the end of kebab_log_pull.c')
    else:
        section = pull[pull.index(GET_START):]
        for w in WRITES:
            if w in section:
                errors.append('the 0105 section has %s' % w)
        if section.count('vnode_lookup(') != 1 or 'VNODE_LOOKUP_NOFOLLOW' not in section.split('vnode_lookup(')[1][:60]:
            errors.append('a lookup in the 0105 section that may follow')
    return errors


USB_MUTANTS_0105 = [
    ('0105 number shared', '#define UD_SNAP_GET 136u', '#define UD_SNAP_GET 135u'),
    ('0105 a length off', 'received - i - (uint32_t)(sizeof("SNAPGET ") - 1));', 'received - i - (uint32_t)(sizeof("SNAPGET ")));'),
    ('0105 armed as a move', 'kebab_snap_get_arm(buf + i', 'kebab_snap_move_arm(false, buf + i'),
    ('0105 returns a move', 'return UD_SNAP_GET;', 'return UD_SNAP_MOVE;'),
    ('0105 no flush', '\t\tkebab_snap_get();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_get();\n'),
    ('0105 wrong call', '\t\tkebab_snap_get();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_move();\n\t\tkebab_usb_log_flush();\n'),
    ('0105 a command inside the line', '"SNAPLS\\n", sizeof("SNAPLS\\n")', '"GET", sizeof("GET")'),
]
PULL_MUTANTS_0105 = [
    ('0105 static get', '\nvoid\nkebab_snap_get(void)\n{', '\nstatic void\nkebab_snap_get(void)\n{'),
    ('0105 a rename', '\tg->sent++;\n', '\tg->sent++;\n\t(void)kebab_snap_rename(w->context, w->path, w->path);\n'),
    ('0105 a following lookup', 'if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) != 0) {\n\t\tsay("KEBAB SNAPGET',
     'if ((error = vnode_lookup(w->path, 0, &vp, w->context)) != 0) {\n\t\tsay("KEBAB SNAPGET'),
    ('0105 not last', GET_END + '\n', GET_END + '\n\nstatic int later;\n'),
]



PB_SEEN = ('\t\t/* kebab 0106: PBASIDE and PBBACK carry no argument; armed here, as the bundle commands are */\n'
           '\t\tif (ud_command_seen(buf, received, "PBASIDE\\n", sizeof("PBASIDE\\n") - 1)) {\n'
           '\t\t\tkebab_pb_move_arm(false);\n'
           '\t\t\treturn UD_PB_MOVE;\n'
           '\t\t}\n'
           '\t\tif (ud_command_seen(buf, received, "PBBACK\\n", sizeof("PBBACK\\n") - 1)) {\n'
           '\t\t\tkebab_pb_move_arm(true);\n'
           '\t\t\treturn UD_PB_MOVE;\n'
           '\t\t}\n')
# the lines run 179 sends: no other command may be found in them, nor they in another
SENT_0106 = ['PBASIDE\n', 'PBBACK\n']
PB_START, PB_END = '/* ---- kebab 0106: PaperBoardUI', '/* ---- end of kebab 0106 ---- */'


def wiring_0106(usb, pull, vfs):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_PB_MOVE', '137') not in defines or numbers.get('137') != ['UD_PB_MOVE']:
        errors.append('UD_PB_MOVE is not 137 alone')
    if usb.count(PB_SEEN) != 1 or usb.count('return UD_PB_MOVE;') != 2 or usb.count('kebab_pb_move_arm(') != 3:
        errors.append('the PBASIDE and PBBACK checks, or UD_PB_MOVE returned or armed elsewhere')
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    for ours in SENT_0106:
        if commands.count(ours) != 1:
            errors.append('%r not once' % ours)
    for c in commands:
        if c not in SENT_0106 and any(c in x or x in c for x in SENT_0106):
            errors.append('%r and a line run 179 sends overlap' % c)
    if usb.count('command == UD_PB_MOVE') != 1 or not re.search(
            r'\} else if \(command == UD_PB_MOVE\) \{[^\n]*\n\t\tkebab_pb_move\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if', usb):
        errors.append('the dispatch is not kebab_pb_move() and a flush')
    for decl in ('extern void kebab_pb_move_arm(bool back);', 'extern void kebab_pb_move(void);'):
        if usb.count(decl) != 1:
            errors.append('no %s' % decl)
    for head in ('void\nkebab_pb_move_arm(bool back)\n{', 'void\nkebab_pb_move(void)\n{'):
        if pull.count('\n' + head) != 1 or pull.count('\n' + head.split('\n')[1] + '\n') != 1:
            errors.append('%s is not defined once, not static' % head.split('(')[0].split('\n')[1])
    if pull.count(PB_START) != 1 or pull.count(PB_END) != 1 or not (
            pull.index(PB_START) < pull.index(PB_END) < pull.index('/* ---- what is sent')):
        errors.append('the 0106 section is not one, before what is sent')
    else:
        section = pull[pull.index(PB_START):pull.index(PB_END)]
        for w in WRITES:
            if w in section and w not in ('snap_rename_in(',):
                errors.append('the 0106 section has %s' % w)
        if section.count('snap_rename_in(') != 3:
            errors.append('the 0106 section renames %d times, not 3' % section.count('snap_rename_in('))
        lookups = section.split('vnode_lookup(')[1:]
        if len(lookups) != 1 or not lookups[0].startswith('w->path, VNODE_LOOKUP_NOFOLLOW,'):
            errors.append('a lookup in the 0106 section that may follow')
    return errors


USB_MUTANTS_0106 = [
    ('0106 number shared', '#define UD_PB_MOVE 137u', '#define UD_PB_MOVE 136u'),
    ('0106 aside armed as back', 'kebab_pb_move_arm(false);', 'kebab_pb_move_arm(true);'),
    ('0106 back armed as aside', 'kebab_pb_move_arm(true);', 'kebab_pb_move_arm(false);'),
    ('0106 not armed', '\t\t\tkebab_pb_move_arm(true);\n\t\t\treturn UD_PB_MOVE;', '\t\t\treturn UD_PB_MOVE;'),
    ('0106 returns a bundle move', 'kebab_pb_move_arm(true);\n\t\t\treturn UD_PB_MOVE;', 'kebab_pb_move_arm(true);\n\t\t\treturn UD_SNAP_MOVE;'),
    ('0106 no end of line', '"PBBACK\\n", sizeof("PBBACK\\n")', '"PBBACK", sizeof("PBBACK")'),
    ('0106 no flush', '\t\tkebab_pb_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_pb_move();\n'),
    ('0106 wrong call', '\t\tkebab_pb_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_snap_move();\n\t\tkebab_usb_log_flush();\n'),
    ('0106 a command inside the line', '"SNAPLS\\n", sizeof("SNAPLS\\n")', '"BACK\\n", sizeof("BACK\\n")'),
]
PULL_MUTANTS_0106 = [
    ('0106 static move', '\nvoid\nkebab_pb_move(void)\n{', '\nstatic void\nkebab_pb_move(void)\n{'),
    ('0106 a removal', '\tw->bundle = pb_name;\n', '\tw->bundle = pb_name;\n\t(void)VNOP_REMOVE;\n'),
    ('0106 a following lookup', 'if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {\n\t\tbool folder = vnode_isdir(vp);\n\n\t\tvnode_put(vp);\n\t\tif (!folder) {\n\t\t\tsay("KEBAB PBBACK',
     'if ((error = vnode_lookup(w->path, 0, &vp, w->context)) == 0) {\n\t\tbool folder = vnode_isdir(vp);\n\n\t\tvnode_put(vp);\n\t\tif (!folder) {\n\t\t\tsay("KEBAB PBBACK'),
    ('0106 another rename', '\tw->bundle = pb_name;\n', '\tw->bundle = pb_name;\n\t(void)kebab_snap_rename(w->context, w->path, w->path);\n'),
    ('0106 after what is sent', PB_END, '/* ---- end of kebab 0106 -- */'),
]


# kebab 0107: POSTERASIDE and POSTERBACK carry a file name, armed where they are seen
POSTER_SENT = ['POSTERASIDE RuntimeSnapshot-home\n', 'POSTERBACK RuntimeSnapshot-home\n',
               'POSTERASIDE RuntimeSnapshot-lock\n', 'POSTERBACK RuntimeSnapshot-lock\n']
POSTER_START, POSTER_END = '/* ---- kebab 0107: the poster', '/* ---- end of kebab 0107 ---- */'


def poster_loop(word, back):
    w = 'sizeof("%s ") - 1' % word
    return ('\t\tfor (uint32_t i = 0; i + %s <= received; i++) {\n'
            '\t\t\tif (!memcmp(buf + i, "%s ", %s)) {\n'
            '\t\t\t\tkebab_poster_move_arm(%s, buf + i + %s,\n'
            '\t\t\t\t    received - i - (uint32_t)(%s));\n'
            '\t\t\t\treturn UD_POSTER_MOVE;\n'
            '\t\t\t}\n'
            '\t\t}\n') % (w, word, w, 'true' if back else 'false', w, w)


def wiring_0107(usb, pull, vfs):
    errors = []
    defines = re.findall(r'#define (UD_\w+) (\d+)u', usb)
    numbers = {}
    for name, value in defines:
        numbers.setdefault(value, []).append(name)
    if ('UD_POSTER_MOVE', '138') not in defines or numbers.get('138') != ['UD_POSTER_MOVE']:
        errors.append('UD_POSTER_MOVE is not 138 alone')
    for word, back in (('POSTERASIDE', False), ('POSTERBACK', True)):
        if usb.count(poster_loop(word, back)) != 1:
            errors.append('the %s loop is not there once, as written' % word)
    if usb.count('return UD_POSTER_MOVE;') != 2 or usb.count('kebab_poster_move_arm(') != 3:
        errors.append('UD_POSTER_MOVE returned or armed elsewhere')
    commands = re.findall(r'ud_command_seen\(buf, received, "([^"]*)"', usb) + re.findall(r'memcmp\(buf \+ i, "([^"]*)"', usb)
    commands = [c.replace('\\n', '\n') for c in commands]
    for ours in ('POSTERASIDE ', 'POSTERBACK '):
        if commands.count(ours) != 1:
            errors.append('%r not once' % ours)
    for c in commands:
        if c in ('POSTERASIDE ', 'POSTERBACK '):
            continue
        if any(c in x for x in POSTER_SENT) or any(x in c for x in ('POSTERASIDE ', 'POSTERBACK ')):
            errors.append('%r and a line run 180 may send overlap' % c)
    here, getting = usb.find('\n\t\t/* kebab 0107: POSTERASIDE'), usb.find('memcmp(buf + i, "SNAPGET ", ')
    if here < 0 or getting < 0 or here < getting:
        errors.append('the POSTERASIDE loops are not after the SNAPGET loop, among the argument commands')
    if usb.count('command == UD_POSTER_MOVE') != 1 or not re.search(
            r'\} else if \(command == UD_POSTER_MOVE\) \{[^\n]*\n\t\tkebab_poster_move\(\);\n\t\tkebab_usb_log_flush\(\);\n\t\} else if',
            usb):
        errors.append('the dispatch is not kebab_poster_move() and a flush')
    for decl in ('extern void kebab_poster_move_arm(bool back, const char *text, uint32_t length);',
                 'extern void kebab_poster_move(void);'):
        if usb.count(decl) != 1:
            errors.append('no %s' % decl)
    for head in ('void\nkebab_poster_move_arm(bool back, const char *text, uint32_t length)\n{',
                 'void\nkebab_poster_move(void)\n{'):
        if pull.count('\n' + head) != 1 or pull.count('\n' + head.split('\n')[1] + '\n') != 1:
            errors.append('%s is not defined once, not static' % head.split('(')[0].split('\n')[1])
    if pull.count(POSTER_START) != 1 or pull.count(POSTER_END) != 1 or not (
            pull.index(PB_END) < pull.index(POSTER_START) < pull.index(POSTER_END) < pull.index('/* ---- what is sent')):
        errors.append('the 0107 section is not one, after 0106 and before what is sent')
    else:
        section = pull[pull.index(POSTER_START):pull.index(POSTER_END)]
        for w in WRITES:
            if w in section and w != 'snap_rename_in(':
                errors.append('the 0107 section has %s' % w)
        if section.count('snap_rename_in(') != 1 or section.count('poster_rename(') != 4:
            errors.append('the 0107 section renames other than through poster_rename(), three times')
        lookups = section.split('vnode_lookup(')[1:]
        if len(lookups) != 3 or not all(x.startswith('w->path, VNODE_LOOKUP_NOFOLLOW,') for x in lookups):
            errors.append('a lookup in the 0107 section that may follow')
        if 'VNOP_OPEN' in section or 'file_read(' in section or 'vn_rdwr' in section:
            errors.append('the 0107 section opens or reads a file')
    return errors


USB_MUTANTS_0107 = [
    ('0107 number shared', '#define UD_POSTER_MOVE 138u', '#define UD_POSTER_MOVE 137u'),
    ('0107 aside armed as back', 'kebab_poster_move_arm(false, buf', 'kebab_poster_move_arm(true, buf'),
    ('0107 back armed as aside', 'kebab_poster_move_arm(true, buf', 'kebab_poster_move_arm(false, buf'),
    ('0107 returns a bundle move', '\t\t\t\treturn UD_POSTER_MOVE;\n\t\t\t}\n\t\t}\n\t\t/* kebab 0049',
     '\t\t\t\treturn UD_SNAP_MOVE;\n\t\t\t}\n\t\t}\n\t\t/* kebab 0049'),
    ('0107 the argument shifted', 'buf + i + sizeof("POSTERBACK ") - 1,', 'buf + i + sizeof("POSTERBACK "),'),
    ('0107 no space', 'memcmp(buf + i, "POSTERASIDE ", sizeof("POSTERASIDE ") - 1)', 'memcmp(buf + i, "POSTERASIDE", sizeof("POSTERASIDE") - 1)'),
    ('0107 no flush', '\t\tkebab_poster_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_poster_move();\n'),
    ('0107 wrong call', '\t\tkebab_poster_move();\n\t\tkebab_usb_log_flush();\n', '\t\tkebab_pb_move();\n\t\tkebab_usb_log_flush();\n'),
    ('0107 a command inside the line', '"PBBACK\\n", sizeof("PBBACK\\n")', '"-home\\n", sizeof("-home\\n")'),
    ('0107 no extern', 'extern void kebab_poster_move(void);', 'extern void kebab_poster_moves(void);'),
]
PULL_MUTANTS_0107 = [
    ('0107 static move', '\nvoid\nkebab_poster_move(void)\n{', '\nstatic void\nkebab_poster_move(void)\n{'),
    ('0107 a removal', '\tw->context = vfs_context_current();\n\tsnprintf(poster_old,',
     '\tw->context = vfs_context_current();\n\t(void)VNOP_REMOVE;\n\tsnprintf(poster_old,'),
    ('0107 a following lookup', 'if ((error = vnode_lookup(w->path, VNODE_LOOKUP_NOFOLLOW, &vp, w->context)) == 0) {\n\t\tbool file',
     'if ((error = vnode_lookup(w->path, 0, &vp, w->context)) == 0) {\n\t\tbool file'),
    ('0107 another rename', '\tw->context = vfs_context_current();\n\tsnprintf(poster_old,',
     '\tw->context = vfs_context_current();\n\t(void)kebab_snap_rename(w->context, w->path, w->path);\n\tsnprintf(poster_old,'),
    ('0107 a read', '\tw->context = vfs_context_current();\n\tsnprintf(poster_old,',
     '\tw->context = vfs_context_current();\n\t(void)VNOP_OPEN;\n\tsnprintf(poster_old,'),
    ('0107 after what is sent', POSTER_END, '/* ---- end of kebab 0107 -- */'),
]


def wiring_all(tree):
    usb = open(tree + '/bsd/dev/kebab_usb.c').read()
    pull = open(tree + '/bsd/dev/kebab_log_pull.c').read()
    vfs = open(tree + '/bsd/vfs/vfs_syscalls.c').read()
    errors = (wiring(usb, pull) + wiring_0104(usb, pull, vfs) + wiring_0105(usb, pull, vfs) + wiring_0106(usb, pull, vfs) +
              wiring_0107(usb, pull, vfs))
    if errors:
        print('wiring FAIL: ' + '; '.join(errors))
        return 1
    missed = 0
    groups = [(USB_MUTANTS, 'usb', wiring), (PULL_MUTANTS, 'pull', wiring), (USB_MUTANTS_0104, 'usb', wiring_0104),
              (PULL_MUTANTS_0104, 'pull', wiring_0104), (VFS_MUTANTS_0104, 'vfs', wiring_0104),
              (USB_MUTANTS_0105, 'usb', wiring_0105), (PULL_MUTANTS_0105, 'pull', wiring_0105),
              (USB_MUTANTS_0106, 'usb', wiring_0106), (PULL_MUTANTS_0106, 'pull', wiring_0106),
              (USB_MUTANTS_0107, 'usb', wiring_0107), (PULL_MUTANTS_0107, 'pull', wiring_0107)]
    count = 0
    for mutants, where, check in groups:
        for name, old, new in mutants:
            count += 1
            texts = {'usb': usb, 'pull': pull, 'vfs': vfs}
            if texts[where].count(old) != 1:
                print('  wiring mutant %s: not applied' % name)
                missed += 1
                continue
            texts[where] = texts[where].replace(old, new)
            found = check(texts['usb'], texts['pull']) if check is wiring else check(texts['usb'], texts['pull'], texts['vfs'])
            if not found:
                print('  wiring mutant %s: NOT caught' % name)
                missed += 1
    if missed:
        print('wiring FAIL: %d mutants missed' % missed)
        return 1
    print('wiring passed; %d mutants, each caught' % count)
    return 0


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--wiring':
        sys.exit(wiring_all(sys.argv[2]))
    if len(sys.argv) == 3:
        sys.exit(listing(sys.argv[1], sys.argv[2]))
    sys.exit(__doc__)
