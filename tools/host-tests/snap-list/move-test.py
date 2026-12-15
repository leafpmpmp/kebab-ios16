#!/usr/bin/env python3
"""kebab 0104 host test: SNAPASIDE and SNAPBACK over made folder trees.

usage: move-test.py TEST_BINARY WORKDIR   (WORKDIR must not exist)

Each case makes a tree, runs the steps (test.c's modes), and checks what each step printed, how many renames it
asked for, and every path in the tree afterwards: the tree before, with the expected moves applied, and nothing else.
"""
import os
import re
import subprocess
import sys

BIN, WORK = sys.argv[1], sys.argv[2]
APPS = 'private/var/mobile/Containers/Data/Application'
G = ' - {DEFAULT GROUP}'
SAFARI = 'com.apple.mobilesafari'
S = '10000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
P = '20000000-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
X = '30000000-cccc-4ccc-8ccc-cccccccccccc'
SB, OLD, NEW = 'Library/SplashBoard', 'Library/SplashBoard.kebab-old', 'Library/SplashBoard.kebab-new'
UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
REFUSED_CHARS = 'a bundle ID is letters, digits, dots and dashes, starting with a letter or digit'
REFUSED_LENGTH = 'the bundle ID is empty or longer than 100 characters'


def put(root, path, text='', link=None, folder=False):
    p = os.path.join(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if link is not None:
        os.symlink(link, p)
    elif folder:
        os.makedirs(p, exist_ok=True)
    else:
        with open(p, 'w') as f:
            f.write(text)


def group(c, under, bundle, mark):
    return f'{APPS}/{c}/{under}/Snapshots/{bundle}{G}/{mark}.ktx'


def up(path):
    """a relative link from the folder holding path back to the tree's top"""
    return '../' * path.count('/')


def base(root, safari=SAFARI):
    put(root, APPS + '/0stray', 'x')
    put(root, group(S, SB, safari, 'old'), 'old')
    put(root, group(P, SB, 'com.apple.Preferences', 'p'), 'p')
    put(root, group(X, SB, SAFARI + 'X', 'x'), 'x')
    put(root, f'{APPS}/{X}/{SB}/Snapshots/{SAFARI} - {{OTHER GROUP}}/y.ktx', 'y')


def aside_done(root):
    base(root)
    os.rename(os.path.join(root, APPS, S, SB), os.path.join(root, APPS, S, OLD))


def listing(root):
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
                out[rel] = ('f', open(p).read())
    return out


def moved(before, moves):
    now = dict(before)
    for a, b in moves:
        now = {(b + r[len(a):] if r == a or r.startswith(a + '/') else r): v for r, v in now.items()}
    return now


def c(container, path):
    return f'{APPS}/{container}/{path}'


def found(verb, bundle, n, under):
    return f'KEBAB {verb} {bundle}: one of {n} containers has its launch group under {under}'


def none(verb, bundle, n, k, under, more=''):
    return (f'KEBAB {verb} {bundle}: {n} containers{more}, 0 too long to look at, {k} with its launch group under '
            f'{under}; nothing changed')


def refused(verb, why):
    return [f'KEBAB {verb}: refused: {why}; nothing changed', f'KEBAB {verb}: end']


A_END, B_END = 'KEBAB SNAPASIDE: end', 'KEBAB SNAPBACK: end'
ASIDE_ONE = [found('SNAPASIDE', SAFARI, 4, SB), f'KEBAB SNAPASIDE {SAFARI}: {SB} moved to {OLD}', A_END]
NOT_FOUND = [none('SNAPASIDE', SAFARI, 4, 0, SB), A_END]
CASES = []


def case(name, setup, steps, moves):
    """steps: (arguments, lines printed, renames asked for); moves: (from, to) applied to the tree before"""
    CASES.append((name, setup, steps, moves))


case('aside: one app has the group', base, [(['aside', SAFARI + '\n'], ASIDE_ONE, 1)], [(c(S, SB), c(S, OLD))])
case('aside: the buffer goes on after the line', base,
     [(['aside', SAFARI + '\nACCEL?\nSNAPBACK x\n'], ASIDE_ONE, 1)], [(c(S, SB), c(S, OLD))])
case('aside, then back', base, [
    (['aside', SAFARI + '\n'], ASIDE_ONE, 1),
    (['back', SAFARI + '\n'], [found('SNAPBACK', SAFARI, 4, OLD), f'KEBAB SNAPBACK {SAFARI}: {OLD} moved to {SB}',
                               B_END], 1)], [])
case('back: nothing made since', aside_done,
     [(['back', SAFARI + '\n'], [found('SNAPBACK', SAFARI, 4, OLD), f'KEBAB SNAPBACK {SAFARI}: {OLD} moved to {SB}',
                                 B_END], 1)], [(c(S, OLD), c(S, SB))])


def made_since(root):
    aside_done(root)
    put(root, group(S, SB, SAFARI, 'new'), 'new')


case('back: a folder made since', made_since,
     [(['back', SAFARI + '\n'], [found('SNAPBACK', SAFARI, 4, OLD), f'KEBAB SNAPBACK {SAFARI}: {SB} moved to {NEW}',
                                 f'KEBAB SNAPBACK {SAFARI}: {OLD} moved to {SB}', B_END], 2)],
     [(c(S, SB), c(S, NEW)), (c(S, OLD), c(S, SB))])


def new_there(root):
    made_since(root)
    put(root, c(S, NEW + '/prev.ktx'), 'prev')


case('back: .kebab-new already there', new_there,
     [(['back', SAFARI + '\n'], [found('SNAPBACK', SAFARI, 4, OLD),
                                 f'KEBAB SNAPBACK {SAFARI}: {SB} not moved to {NEW}, error 17',
                                 f'KEBAB SNAPBACK {SAFARI}: nothing changed', B_END], 1)], [])


def here_is_link(root):
    aside_done(root)
    put(root, c(S, SB), link=up(c(S, SB)) + c(P, SB))


def here_is_file(root):
    aside_done(root)
    put(root, c(S, SB), 'a file')


for name, setup in (('a link', here_is_link), ('a file', here_is_file)):
    case('back: Library/SplashBoard is ' + name, setup,
         [(['back', SAFARI + '\n'], [found('SNAPBACK', SAFARI, 4, OLD),
                                     f'KEBAB SNAPBACK {SAFARI}: {SB} is not a folder; nothing changed', B_END], 0)], [])
case('back: no app has the group under .kebab-old', base,
     [(['back', SAFARI + '\n'], [none('SNAPBACK', SAFARI, 4, 0, OLD), B_END], 0)], [])


def old_there(root):
    base(root)
    put(root, c(S, OLD + '/prev.ktx'), 'prev')


case('aside: .kebab-old already there', old_there,
     [(['aside', SAFARI + '\n'], [found('SNAPASIDE', SAFARI, 4, SB),
                                  f'KEBAB SNAPASIDE {SAFARI}: {SB} not moved to {OLD}, error 17', A_END], 1)], [])
case('aside: no app has the group', lambda r: base(r, 'com.apple.Maps'),
     [(['aside', SAFARI + '\n'], NOT_FOUND, 0)], [])


def two(root):
    base(root)
    put(root, group(P, SB, SAFARI, 'two'), 'two')


case('aside: two apps have the group', two,
     [(['aside', SAFARI + '\n'], [none('SNAPASIDE', SAFARI, 4, 2, SB), A_END], 0)], [])


def linked(at, inside):
    """the Safari container's path at is a link to a folder elsewhere holding inside, the group under it"""
    def setup(root):
        base(root, 'com.apple.Maps')
        where = f'private/elsewhere/{at.replace("/", "-")}'
        put(root, f'{where}/{inside}/old.ktx', 'old')
        p = c(S, at) if at else f'{APPS}/{S}'
        if os.path.lexists(os.path.join(root, p)):
            os.rename(os.path.join(root, p), os.path.join(root, 'private/moved-' + at.replace('/', '-')))
        put(root, p, link=up(p) + where)
    return setup


for at, inside in (('', f'{SB}/Snapshots/{SAFARI}{G}'), ('Library', f'SplashBoard/Snapshots/{SAFARI}{G}'),
                   (SB, f'Snapshots/{SAFARI}{G}'), (SB + '/Snapshots', f'{SAFARI}{G}'),
                   (f'{SB}/Snapshots/{SAFARI}{G}', '.')):
    case('aside: a link at ' + (at or 'the container'), linked(at, inside),
         [(['aside', SAFARI + '\n'], NOT_FOUND, 0)], [])


def group_file(root):
    base(root, 'com.apple.Maps')
    put(root, c(S, f'{SB}/Snapshots/{SAFARI}{G}'), 'a file')


case('aside: the group is a file', group_file, [(['aside', SAFARI + '\n'], NOT_FOUND, 0)], [])
for text, why in (('com.apple/mobilesafari\n', REFUSED_CHARS), ('..\n', REFUSED_CHARS), ('.hidden\n', REFUSED_CHARS),
                  ('-x\n', REFUSED_CHARS), ('com.apple mobilesafari\n', REFUSED_CHARS),
                  (SAFARI + '\r\n', REFUSED_CHARS), ('com.apple.*\n', REFUSED_CHARS),
                  ('\n', REFUSED_LENGTH), ('a' * 101 + '\n', REFUSED_LENGTH),
                  (SAFARI, 'no end of line'), ('', 'no end of line')):
    case('aside refused: %r' % text[:24], base, [(['aside', text], refused('SNAPASIDE', why), 0)], [])
case('back refused: %r' % '../x', aside_done, [(['back', '../x\n'], refused('SNAPBACK', REFUSED_CHARS), 0)], [])
LONGEST = 'a' * 99 + 'Z'


def longest(root):
    base(root)
    put(root, group(P, SB, LONGEST, 'l'), 'l')


case('aside: a bundle ID of 100 characters', longest,
     [(['aside', LONGEST + '\n'], [found('SNAPASIDE', LONGEST, 4, SB),
                                   f'KEBAB SNAPASIDE {LONGEST}: {SB} moved to {OLD}', A_END], 1)],
     [(c(P, SB), c(P, OLD))])


def dashed(root):
    base(root)
    put(root, group(X, SB, 'com.example.app-2', 'd'), 'd')


case('aside: digits and a dash', dashed,
     [(['aside', 'com.example.app-2\n'], [found('SNAPASIDE', 'com.example.app-2', 4, SB),
                                          f'KEBAB SNAPASIDE com.example.app-2: {SB} moved to {OLD}', A_END], 1)],
     [(c(X, SB), c(X, OLD))])
case('nothing asked', base, [(['move'], refused('SNAPASIDE', 'nothing asked'), 0)], [])
case('asked once, moved once', base, [(['twice', SAFARI + '\n'], ASIDE_ONE + refused('SNAPASIDE', 'nothing asked'), 1)],
     [(c(S, SB), c(S, OLD))])


def crowded(root):
    base(root)
    for i in range(4001):
        put(root, f'{APPS}/f{i:05d}', folder=True)


case('more containers than the limit', crowded,
     [(['aside', SAFARI + '\n'], [none('SNAPASIDE', SAFARI, 4001, 1, SB, ' (more than the limit)'), A_END], 0)], [])


def run_case(n, name, setup, steps, moves):
    root = os.path.join(WORK, 'case%02d' % n)
    setup(root)
    before = listing(root)
    errors = []
    for args, lines, renames in steps:
        r = subprocess.run([BIN] + args, env=dict(os.environ, SNAP_TREE=root), capture_output=True)
        out = r.stdout.decode('ascii', 'replace').split('\n')
        err = r.stderr.decode('ascii', 'replace').split('\n')
        if out[-1] == '':
            out.pop()
        if err[-1] == '':
            err.pop()
        if r.returncode != 0:
            errors.append('exit %d: %s' % (r.returncode, ' | '.join(x for x in err if not x.startswith('rename '))[:300]))
        if any(b < 0x20 and b != 0x0a or b >= 0x7f for b in r.stdout):
            errors.append('a byte outside printable ASCII')
        if any(UUID.search(x) for x in out):
            errors.append('a container named')
        if out != lines:
            errors.append('printed %r, not %r' % (out, lines))
        asked = [x for x in err if x.startswith('rename ')]
        if len(asked) != renames:
            errors.append('%d renames asked for, not %d: %s' % (len(asked), renames, asked))
    after = listing(root)
    want = moved(before, moves)
    if after != want:
        extra = sorted(set(after.items()) - set(want.items()))[:3]
        missing = sorted(set(want.items()) - set(after.items()))[:3]
        errors.append('the tree: %s there and not expected, %s expected and not there' % (extra, missing))
    return errors


def main():
    os.makedirs(WORK)
    failed = 0
    for n, (name, setup, steps, moves) in enumerate(CASES):
        errors = run_case(n, name, setup, steps, moves)
        if errors:
            failed += 1
            print('FAIL %s' % name)
            for e in errors[:4]:
                print('  ' + e[:400])
    if failed:
        print('moves FAIL: %d of %d cases' % (failed, len(CASES)))
        return 1
    print('moves passed: %d cases' % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
