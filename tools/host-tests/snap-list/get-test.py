#!/usr/bin/env python3
"""kebab 0105 host test: SNAPGET over made folder trees.

usage: get-test.py TEST_BINARY SNAPGET_TOOL WORKDIR   (WORKDIR must not exist)

Each case makes a tree and runs the harness. Then it checks:
  - every line printed other than the data lines, exactly;
  - each sent file's data lines (one per 96 bytes);
  - which files were read (the stand-in tells each read): only the expected ones, never a scene snapshot;
  - the files put back by kebab-snapget.py, against the tree's bytes with the network's name blanked;
  - the tree unchanged.
Then kebab-snapget.py on a changed line, a lost line and a line given twice.
"""
import json
import os
import random
import re
import subprocess
import sys
import zlib

BIN, TOOL, WORK = sys.argv[1], sys.argv[2], sys.argv[3]
APPS = 'private/var/mobile/Containers/Data/Application'
G = ' - {DEFAULT GROUP}'
SAFARI = 'com.apple.mobilesafari'
S = '10000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
P = '20000000-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
X = '30000000-cccc-4ccc-8ccc-cccccccccccc'
SB, OLD, NEW = 'Library/SplashBoard', 'Library/SplashBoard.kebab-old', 'Library/SplashBoard.kebab-new'
UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
REFUSED_CHARS = 'a bundle ID is letters, digits, dots and dashes, starting with a letter or digit'
U = ['%08X-%04X-4%03X-8%03X-%012X' % (0xA0000000 + i, i, i, i, i) for i in range(40)]
rand = random.Random(105)


def put(root, path, data=b'', link=None, folder=False, times=None):
    p = os.path.join(root.encode(), path if isinstance(path, bytes) else path.encode())
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if link is not None:
        os.symlink(link, p)
    elif folder:
        os.makedirs(p, exist_ok=True)
    else:
        with open(p, 'wb') as f:
            f.write(data)
    if times is not None:
        os.utime(p, times, follow_symlinks=False)


def body(n, word=None):
    data = bytearray(rand.getrandbits(8) for _ in range(n))
    if word is not None:
        data[n // 2:n // 2 + len(word)] = word
    return bytes(data)


def group(c, root, name, ds=False):
    return f'{APPS}/{c}/{root}/Snapshots/{SAFARI}{G}/' + ('downscaled/' if ds else '') + name


def others(root):
    put(root, APPS + '/0stray', b'x')
    put(root, f'{APPS}/{P}/{SB}/Snapshots/com.apple.Preferences{G}/{U[30]}@3x.ktx', b'p')
    put(root, f'{APPS}/{X}/{SB}/Snapshots/{SAFARI}X{G}/{U[31]}@3x.ktx', b'x')


class Case:
    def __init__(self, name, mode='get', text=SAFARI + '\n', env=None):
        self.name, self.mode, self.text, self.env = name, mode, text, env or {}
        self.files = []         # (path in the tree, root, shown, bytes, made, modified)
        self.refused = []       # (root, downscaled, name, why): files that get a start line but are not sent
        self.folder_errors = [] # (root, downscaled, error): a folder that is there but not read as one
        self.setup = []

    def file(self, c, root, name, data, ds=False, made=1765400000, modified=1765400100, word=None):
        path = group(c, root, name, ds)
        self.setup.append(lambda r: put(r, path, data, times=(made, modified)))
        self.files.append((path, root, shown(name, ds), data, made, modified))


def shown(name, ds):
    return f'Snapshots/{SAFARI}{G}/' + ('downscaled/' if ds else '') + UUID.sub('UUID', name).replace('\x01', '?')


def blanked(data):
    for word in (b'KEBABNET', b'KEBABPASS'):
        data = data.replace(word, b'\0' * len(word))
    return data


def found_count(data, word):
    return data.count(word)


def file_lines(k, root, shown_path, data, made, modified):
    sent = blanked(data)
    return [f'KEBAB SNAPGET file {k}: {root} {shown_path} size {len(data)} made {made} modified {modified}',
            f'KEBAB SNAPGET file {k}: end: {len(data)} bytes, {-(-len(data) // 96)} lines, crc32 '
            f'{zlib.crc32(sent):08x}; overwritten: the network\'s name {found_count(data, b"KEBABNET")} times, its '
            f'passphrase {found_count(data, b"KEBABPASS")} times, the phone\'s addresses 0 times']


def listing(root):
    """every entry with its kind, link or bytes; a file's times put back after it is read (the stand-in gives atime
    as the creation time)"""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = ('l', os.readlink(p))
            elif os.path.isdir(p):
                out[rel] = ('d', None)
            else:
                st = os.lstat(p)
                out[rel] = ('f', open(p, 'rb').read())
                os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    return out


CASES = []

# run 177 as planned: new files under Library/SplashBoard, old ones under .kebab-old; other entries; scene snapshots
c = Case('the new and the old launch images')
c.file(S, SB, U[0] + '@3x.ktx', body(2062, b'KEBABNET'))
c.file(S, SB, U[1] + '@3x.ktx', body(1222), ds=True, made=1765400200)
for i in range(4):
    c.file(S, OLD, U[2 + i] + '@3x.ktx', body(2043), made=1765000000 + i)
c.file(S, OLD, U[6] + '@3x.ktx', body(1615), made=1765300000)
c.file(S, OLD, U[7] + '@3x.ktx', body(1216), ds=True, made=1765100000)
c.file(S, OLD, U[8] + '@3x.ktx', body(1004, b'KEBABPASS'), ds=True, made=1765300001)
c.files.sort(key=lambda f: ([SB, OLD, NEW].index(f[1]), '/downscaled/' in f[0], f[0].rsplit('/', 1)[1]))
c.setup.append(lambda r: put(r, group(S, SB, 'info.plist'), b'i'))
c.setup.append(lambda r: put(r, group(S, SB, '.ktx'), b'dot'))
c.setup.append(lambda r: put(r, f'{APPS}/{S}/{SB}/Snapshots/sceneID:{SAFARI}-{U[20]}/{U[21]}@3x.ktx', b'screen'))
c.setup.append(lambda r: put(r, f'{APPS}/{S}/{SB}/Snapshots/sceneID:{SAFARI}-{U[20]}/downscaled/{U[22]}@3x.ktx', b's'))
c.summary = (len(c.files), 0, 4)        # sent, not sent, others: info.plist, .ktx, and two downscaled folders
CASES.append(c)

c = Case('only under .kebab-old (after SNAPASIDE)')
c.file(S, OLD, U[2] + '@3x.ktx', body(2043))
c.summary = (1, 0, 0)
CASES.append(c)

c = Case('sizes at the limit, a link, a folder, an empty file, a control byte')
c.file(S, SB, 'a.ktx', body(65536))
c.file(S, SB, 'e.ktx', b'')
c.file(S, SB, 'n\x01.ktx', body(5))
c.setup.append(lambda r: put(r, group(S, SB, 'b.ktx'), body(65537), times=(1765400000, 1765400100)))
c.setup.append(lambda r: put(r, group(S, SB, 'c.ktx'), link='a.ktx'))
c.setup.append(lambda r: put(r, group(S, SB, 'd.ktx'), folder=True))
c.refused = [(SB, False, 'b.ktx', 'larger than 65536 bytes; not read'),
             (SB, False, 'c.ktx', 'not a regular file found without following; not read'),
             (SB, False, 'd.ktx', 'not a regular file found without following; not read')]
c.summary = (3, 3, 0)
CASES.append(c)

c = Case('a file whose size is not given', env={'SNAP_NO_SIZE': '/u.ktx'})
c.file(S, SB, 't.ktx', body(20))
c.setup.append(lambda r: put(r, group(S, SB, 'u.ktx'), body(30), times=(1765400000, 1765400100)))
c.refused = [(SB, False, 'u.ktx', 'its size not had; not read')]
c.summary = (1, 1, 0)
CASES.append(c)

c = Case('more than 16 files')
for i in range(17):
    c.file(S, SB, 'f%02d.ktx' % i, body(10 + i))
c.files = c.files[:16]
c.stopped = True
c.summary = (16, 0, 0)
CASES.append(c)

c = Case('the downscaled folder a link')
c.file(S, SB, 'g.ktx', body(30))
c.setup.append(lambda r: put(r, 'private/elsewhere/h.ktx', b'elsewhere'))
c.setup.append(lambda r: put(r, group(S, SB, 'downscaled'), link='../../../../../../../../../../../../private/elsewhere'))
c.folder_errors = [(SB, True, 20)]
c.summary = (1, 0, 1)                   # the link named downscaled is an other entry
CASES.append(c)

c = Case('Library/SplashBoard a link, the group under .kebab-old real')
c.file(S, OLD, 'y.ktx', body(40))
c.setup.append(lambda r: put(r, f'private/elsewhere/Snapshots/{SAFARI}{G}/z.ktx', b'followed'))
c.setup.append(lambda r: put(r, f'private/elsewhere/Snapshots/{SAFARI}{G}/downscaled/z.ktx', b'followed'))
c.setup.append(lambda r: put(r, f'{APPS}/{S}/{SB}', link='../../../../../../../../private/elsewhere'))
c.folder_errors = [(SB, False, 20), (SB, True, 20)]
c.summary = (1, 0, 0)
CASES.append(c)

c = Case('Library/SplashBoard a link, nothing else')
c.setup.append(lambda r: put(r, f'private/elsewhere/Snapshots/{SAFARI}{G}/i.ktx', b'i'))
c.setup.append(lambda r: put(r, f'{APPS}/{S}/{SB}', link='../../../../../../../../private/elsewhere'))
c.none = 0
CASES.append(c)

c = Case('no app has the group')
c.none = 0
CASES.append(c)

c = Case('two apps have the group')
c.file(S, SB, 'j.ktx', body(3))
c.setup.append(lambda r: put(r, group(P, OLD, 'k.ktx'), b'k'))
c.none = 2
CASES.append(c)

c = Case('the buffer goes on after the line', text=SAFARI + '\nSNAPLS\n')
c.file(S, SB, 'l.ktx', body(97))
c.summary = (1, 0, 0)
CASES.append(c)

for name, mode, text, env, why in (
        ('no network joined', 'get', SAFARI + '\n', {'SNAP_NO_WIFI': '1'},
         'KEBAB SNAPGET: refused: no network has been joined on this boot, so its name could not be kept out; join it, '
         'then ask again'),
        ('a bundle ID with a slash', 'get', 'com.apple/x\n', {}, REFUSED_CHARS),
        ('no end of line', 'get', SAFARI, {}, 'no end of line'),
        ('nothing asked', 'getnone', None, {}, 'nothing asked')):
    c = Case(name, mode, text, env)
    c.file(S, SB, 'm.ktx', body(9))
    c.files_unread = True
    c.why = why
    CASES.append(c)

c = Case('asked once, sent once', 'gettwice')
c.file(S, SB, 'o.ktx', body(9))
c.summary = (1, 0, 0)
c.after = ['KEBAB SNAPGET: refused: nothing asked; nothing read', 'KEBAB SNAPGET: end']
CASES.append(c)

c = Case('a move after a SNAPGET, nothing armed for it', 'getmove')
c.file(S, SB, 'r.ktx', body(9))
c.summary = (1, 0, 0)
c.after = ['KEBAB SNAPASIDE: refused: nothing asked; nothing changed', 'KEBAB SNAPASIDE: end']
CASES.append(c)

c = Case('SNAPASIDE armed after a SNAPGET', 'getstale')
c.file(S, SB, 'q.ktx', body(9))
c.summary = (1, 0, 0)
c.after = ['KEBAB SNAPGET: refused: nothing asked; nothing read', 'KEBAB SNAPGET: end']
CASES.append(c)


def expected(c):
    if getattr(c, 'files_unread', False):
        return [c.why if c.why.startswith('KEBAB ') else f'KEBAB SNAPGET: refused: {c.why}; nothing read',
                'KEBAB SNAPGET: end']
    if hasattr(c, 'none'):
        return [f'KEBAB SNAPGET {SAFARI}: 4 containers, 0 too long to look at, {c.none} with its launch group; '
                'nothing read', 'KEBAB SNAPGET: end']
    lines = [f'KEBAB SNAPGET {SAFARI}: one of 4 containers has its launch group']
    for k, kind, x in order(c):
        if kind == 'file':
            path, root, shown_path, data, made, modified = x
            lines += file_lines(k, root, shown_path, data, made, modified)
        elif kind == 'refused':
            root, ds, name, why = x
            lines += [(f'KEBAB SNAPGET file {k}: {root} {shown(name, ds)} size ', name), f'KEBAB SNAPGET file {k}: {why}']
        else:
            root, ds, error = x
            lines.append(f'KEBAB SNAPGET: {root} Snapshots/{SAFARI}{G}' + ('/downscaled' if ds else '') +
                         f': not read as a folder, error {error}')
    if getattr(c, 'stopped', False):
        lines.append(f'KEBAB SNAPGET {SAFARI}: more than 16 files; the rest not read')
    sent, refused, other = c.summary
    lines += [f'KEBAB SNAPGET {SAFARI}: {sent} files sent, {refused} not sent, {other} other entries', 'KEBAB SNAPGET: end']
    return lines + getattr(c, 'after', [])


def run_case(n, c):
    root = os.path.join(WORK, 'case%02d' % n)
    others(root)
    put(root, f'{APPS}/{S}/Library/Preferences/keep', b'k')
    for s in c.setup:
        s(root)
    before = listing(root)
    args = [BIN, c.mode] + ([c.text] if c.text is not None else [])
    r = subprocess.run(args, env=dict(os.environ, SNAP_TREE=root, **c.env), capture_output=True)
    errors = []
    out = r.stdout.decode('ascii', 'replace').split('\n')
    err = r.stderr.decode('ascii', 'replace').split('\n')
    if out[-1] == '':
        out.pop()
    if r.returncode != 0:
        errors.append('exit %d: %s' % (r.returncode, ' | '.join(x for x in err if not x.startswith('read '))[:300]))
    if any(b < 0x20 and b != 0x0a or b >= 0x7f for b in r.stdout):
        errors.append('a byte outside printable ASCII')
    if any(UUID.search(x) for x in out):
        errors.append('a UUID printed')
    said = [x for x in out if not x.startswith('KEBAB LOG ')]
    if any(not x.startswith('KEBAB SNAPGET') and x not in getattr(c, 'after', []) for x in said):
        errors.append('a line not SNAPGET\'s: %r' % [x for x in said if not x.startswith('KEBAB SNAPGET')][:1])
    want = expected(c)
    if len(said) != len(want):
        errors.append('%d lines, not %d: %r' % (len(said), len(want), said[:8]))
    for got, w in zip(said, want):
        if isinstance(w, tuple):
            if not got.startswith(w[0]):
                errors.append('printed %r, not %r...' % (got, w[0]))
        elif got != w:
            errors.append('printed %r, not %r' % (got, w))
    reads = sorted(x[len('read '):].rsplit(' ', 1)[0] for x in err if x.startswith('read '))
    want_reads = sorted('/' + f[0] for f in c.files if f[3]) if not getattr(c, 'files_unread', False) and \
        not hasattr(c, 'none') else []
    if reads != want_reads:
        errors.append('read %r, not %r' % (reads[:4], want_reads[:4]))
    # the data lines: one per 96 bytes, in each file's place
    data_lines = 0
    for x in out:
        if x.startswith('KEBAB LOG '):
            data_lines += 1
    want_lines = sum(-(-len(f[3]) // 96) for f in c.files) if not getattr(c, 'files_unread', False) and \
        not hasattr(c, 'none') else 0
    if data_lines != want_lines:
        errors.append('%d data lines, not %d' % (data_lines, want_lines))
    log = os.path.join(root, '..', 'case%02d.log' % n)
    with open(log, 'wb') as f:
        f.write(r.stdout)
    if c.files and not getattr(c, 'files_unread', False) and not hasattr(c, 'none'):
        got = os.path.join(WORK, 'got%02d' % n)
        t = subprocess.run([sys.executable, '-I', TOOL, log, '--out', got, '--which', '1'], capture_output=True)
        if t.returncode != 0:
            errors.append('kebab-snapget.py: exit %d: %s' % (t.returncode, t.stdout.decode()[-300:]))
        for k, f in enumerate(sorted_sent(c), 1):
            p = os.path.join(got, '%d.ktx' % f[0])
            if not os.path.exists(p) or open(p, 'rb').read() != blanked(f[1][3]):
                errors.append('file %d put back wrong' % f[0])
        manifest = json.load(open(os.path.join(got, 'files.json')))
        if any(m['status'] != 'complete' and not m['status'].startswith('not sent') for m in manifest):
            errors.append('a file not complete: %r' % [m['status'] for m in manifest][:3])
    if listing(root) != before:
        errors.append('the tree changed')
    return errors


def order(c):
    """what the kernel says, in its order: root by root, the group folder then downscaled, each folder's entries by
    name (the stand-in lists a folder sorted); files numbered as they are found"""
    out, k = [], 0
    for root in (SB, OLD, NEW):
        for ds in (False, True):
            errors = [e for e in c.folder_errors if e[0] == root and e[1] == ds]
            if errors:
                out.append((None, 'folder', errors[0]))
                continue
            entries = [(f[0].rsplit('/', 1)[1], 'file', f) for f in c.files
                       if f[1] == root and ('/downscaled/' in f[0]) == ds]
            entries += [(x[2], 'refused', x) for x in c.refused if x[0] == root and x[1] == ds]
            for _, kind, x in sorted(entries, key=lambda e: e[0]):
                k += 1
                out.append((k, kind, x))
    return out


def sorted_sent(c):
    """(number, file) of each sent file"""
    return [(k, x) for k, kind, x in order(c) if kind == 'file']


def tool_checks():
    """kebab-snapget.py on a changed line, a lost line and a line given twice (case 0's log)"""
    errors = []
    log = os.path.join(WORK, 'case00.log')
    lines = open(log).read().split('\n')
    first = next(i for i, x in enumerate(lines) if x.startswith('KEBAB LOG '))
    for name, change, status in (
            ('a changed line', lambda ls: ls[:first] + [ls[first][:-6] + ('AAAA' if ls[first][-6:-2] != 'AAAA' else 'BBBB') +
                                                     ls[first][-2:]] + ls[first + 1:], 'crc32 does not match'),
            ('a lost line', lambda ls: ls[:first] + ls[first + 1:], 'incomplete'),
            ('a line given twice, the same', lambda ls: ls[:first + 1] + [ls[first]] + ls[first + 1:], 'lines, not')):
        p = os.path.join(WORK, 'tool-%s.log' % name.replace(' ', '-'))
        with open(p, 'w') as f:
            f.write('\n'.join(change(lines)))
        t = subprocess.run([sys.executable, '-I', TOOL, p, '--out', p + '.d'], capture_output=True)
        text = t.stdout.decode()
        if t.returncode == 0 or status not in text or os.path.exists(os.path.join(p + '.d', '1.ktx')):
            errors.append('kebab-snapget.py on %s: exit %d, %r' % (name, t.returncode, text[-200:]))
    return errors


def main():
    os.makedirs(WORK)
    failed = 0
    for n, c in enumerate(CASES):
        errors = run_case(n, c)
        if errors:
            failed += 1
            print('FAIL %s' % c.name)
            for e in errors[:5]:
                print('  ' + e[:400])
    errors = tool_checks()
    for e in errors:
        print('FAIL ' + e[:400])
    if failed or errors:
        print('get FAIL: %d of %d cases, %d tool checks' % (failed, len(CASES), len(errors)))
        return 1
    print('get passed: %d cases, 3 tool checks' % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
