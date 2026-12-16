#!/usr/bin/env python3
"""kebab 0106 host test: SNAPLS's PaperBoardUI roots, PBASIDE and PBBACK over made folder trees.

usage: pb-test.py TEST_BINARY WORKDIR   (WORKDIR must not exist)

The listing case makes a tree with PaperBoardUI's caches in an app's container, in /private/var/mobile and in system
containers, and checks every line SNAPLS prints, in order. Each move case makes a tree, runs the steps (test.c's
modes), and checks what each step printed, how many renames it asked for, and every path in the tree afterwards: the
tree before, with the expected moves applied, and nothing else.
"""
import os
import re
import subprocess
import sys

BIN, WORK = sys.argv[1], sys.argv[2]
APPS = 'private/var/mobile/Containers/Data/Application'
SYS = 'private/var/containers/Data/System'
HERE = 'Library/Caches/com.apple.PaperBoardUI'
OLD, NEW = HERE + '.kebab-old', HERE + '.kebab-new'
UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
ADDRESS = re.compile(r'0[xX][0-9A-Fa-f]')
RUN = re.compile(r'[0-9A-Fa-f][0-9A-Fa-f-]*')
C1, C2, C3 = ('%d0000000-cccc-4ccc-8ccc-cccccccccccc' % i for i in (1, 2, 3))
C4 = '40000000-dddd-4ddd-8ddd-dddddddddddd'
UL = 'CachedSnapshot-UltraLightTintedBlur_tinted_2010:0:0:0.0:80:0.0:0.0.cpbitmap'
MG = 'CachedSnapshot-MediumGrayTintedBlur_tinted_2020:0:0:0.0:10:0.5:0.6.cpbitmap'


def put(root, path, text='', link=None, folder=False, made=None):
    p = os.path.join(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if link is not None:
        os.symlink(link, p)
    elif folder:
        os.makedirs(p, exist_ok=True)
    else:
        with open(p, 'w') as f:
            f.write(text)
    if made is not None:
        os.utime(p, (made, made + 1), follow_symlinks=False)


def up(path):
    """a relative link from the folder holding path back to the tree's top"""
    return '../' * path.count('/')


def common(out):
    """what no line may hold, in any case"""
    errors = []
    for x in out:
        if UUID.search(x):
            errors.append('a container named: %r' % x[:120])
        if ADDRESS.search(x):
            errors.append('an address printed: %r' % x[:120])
        if any(sum(c != '-' for c in run) >= 16 for run in RUN.findall(x)):
            errors.append('a hex run printed: %r' % x[:120])
        if len(x) >= 319:
            errors.append('a line long enough to have been cut: %r' % x[:80])
    return errors


def run(root, args):
    r = subprocess.run([BIN] + args, env=dict(os.environ, SNAP_TREE=root), capture_output=True)
    out = r.stdout.decode('ascii', 'replace').split('\n')
    err = r.stderr.decode('ascii', 'replace').split('\n')
    for x in (out, err):
        if x[-1] == '':
            x.pop()
    errors = []
    if r.returncode != 0:
        errors.append('exit %d: %s' % (r.returncode, ' | '.join(x for x in err if not x.startswith('rename '))[:300]))
    if any(b < 0x20 and b != 0x0a or b >= 0x7f for b in r.stdout):
        errors.append('a byte outside printable ASCII')
    return out, [x for x in err if x.startswith('rename ')], errors + common(out)


# ---- the listing ----

D = r' made \d+ modified \d+'


def listing_tree(root):
    put(root, 'private/preboot/.hios-gpu-29', folder=True, made=1765700000)
    # app 1: a cache with an address in a folder's name; app 2: the cache is a link
    put(root, f'{APPS}/{C1}/{HERE}/PosterViewController-0x10a2b3c40/MappedImageCache/Variant-home/{UL}', 'u' * 400,
        made=1765100000)
    put(root, f'{APPS}/{C2}/Library/Caches', folder=True)
    put(root, f'{APPS}/{C2}/{HERE}', link='Elsewhere')
    # the system's own
    put(root, f'private/var/mobile/{HERE}/x.cpbitmap', 'x' * 5, made=1765200000)
    # sys 1 a file; sys 2 the purple pair, an older controller's folder and a folder set aside; sys 3 other caches;
    # sys 4 Library/Caches a link; sys 5 too deep, and addresses inside names
    put(root, f'{SYS}/0file', 'f')
    P2 = f'{SYS}/{C1}/{HERE}/PosterViewController-0xabcdef012/MappedImageCache/Variant-home/'
    put(root, P2 + MG, 'm' * 300, made=1765300000)
    put(root, P2 + UL, 'u' * 200, made=1765300100)
    put(root, f'{SYS}/{C1}/{HERE}/PosterViewController-0x1/MappedImageCache', folder=True)
    put(root, f'{SYS}/{C1}/{OLD}/PosterViewController-0xdead/old.cpbitmap', 'o' * 9, made=1765000000)
    put(root, f'{SYS}/{C2}/Library/Caches/other/keep', 'k')
    put(root, f'{SYS}/{C3}/Library/Preferences/keep', 'k')
    put(root, f'{SYS}/{C3}/Library/Caches', link=up(f'{SYS}/{C3}/Library/Caches') + f'{SYS}/{C1}/Library/Caches')
    put(root, f'{SYS}/{C4}/{HERE}/a/b/c/d/e/f.cpbitmap', 'f')
    put(root, f'{SYS}/{C4}/{HERE}/abc-0x12345.cpbitmap', 'a', made=1765400000)
    put(root, f'{SYS}/{C4}/{HERE}/b0XABCDEF.bin', 'b', made=1765400001)


R = 'Library/Caches/com.apple.PaperBoardUI'
STORE = 'Library/Application Support/PRBPosterExtensionDataStore'     # kebab 0107
NF = ': not a folder found without following, error 20'
LISTING = [
    'KEBAB SNAPLS: now 1765800000',
    r'KEBAB SNAPLS anchor \.hios-gpu-29 folder' + D,
    'KEBAB SNAPLS root system Library/SplashBoard: not there, error 2',
    'KEBAB SNAPLS root system Library/Caches/Snapshots: not there, error 2',
    f'KEBAB SNAPLS root app 1 {R}',
    'KEBAB SNAPLS d PosterViewController-0xHEX' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX/MappedImageCache' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX/MappedImageCache/Variant-home' + D,
    f'KEBAB SNAPLS f PosterViewController-0xHEX/MappedImageCache/Variant-home/{UL} size 400 made 1765100000 modified 1765100001',
    f'KEBAB SNAPLS root app 1 {R}: 4 entries, 1 files, 400 bytes, files made 1765100000 to 1765100000',
    f'KEBAB SNAPLS root app 2 {R}{NF}',
    'KEBAB SNAPLS apps: 2 containers, 0 with Library/SplashBoard, 0 with Library/Caches/Snapshots, '
    '0 with Library/SplashBoard.kebab-old, 0 with Library/SplashBoard.kebab-new',
    f"KEBAB SNAPLS apps' PaperBoardUI: 1 with {R}, 0 with {R}.kebab-old, 0 with {R}.kebab-new",
    f"KEBAB SNAPLS apps' PosterBoard: 0 with {STORE}",
    f'KEBAB SNAPLS root system {R}',
    'KEBAB SNAPLS f x.cpbitmap size 5 made 1765200000 modified 1765200001',
    f'KEBAB SNAPLS root system {R}: 1 entries, 1 files, 5 bytes, files made 1765200000 to 1765200000',
    f'KEBAB SNAPLS root system {R}.kebab-old: not there, error 2',
    f'KEBAB SNAPLS root system {R}.kebab-new: not there, error 2',
    f'KEBAB SNAPLS root system {STORE}: not there, error 2',
    f'KEBAB SNAPLS root sys 1 {R}{NF}',
    f'KEBAB SNAPLS root sys 1 {R}.kebab-old{NF}',
    f'KEBAB SNAPLS root sys 1 {R}.kebab-new{NF}',
    f'KEBAB SNAPLS root sys 2 {R}',
    'KEBAB SNAPLS d PosterViewController-0xHEX' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX/MappedImageCache' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX/MappedImageCache' + D,
    'KEBAB SNAPLS d PosterViewController-0xHEX/MappedImageCache/Variant-home' + D,
    f'KEBAB SNAPLS f PosterViewController-0xHEX/MappedImageCache/Variant-home/{MG} size 300 made 1765300000 modified 1765300001',
    f'KEBAB SNAPLS f PosterViewController-0xHEX/MappedImageCache/Variant-home/{UL} size 200 made 1765300100 modified 1765300101',
    f'KEBAB SNAPLS root sys 2 {R}: 7 entries, 2 files, 500 bytes, files made 1765300000 to 1765300100',
    f'KEBAB SNAPLS root sys 2 {R}.kebab-old',
    'KEBAB SNAPLS d PosterViewController-0xHEX' + D,
    'KEBAB SNAPLS f PosterViewController-0xHEX/old.cpbitmap size 9 made 1765000000 modified 1765000001',
    f'KEBAB SNAPLS root sys 2 {R}.kebab-old: 2 entries, 1 files, 9 bytes, files made 1765000000 to 1765000000',
    f'KEBAB SNAPLS root sys 4 {R}{NF}',
    f'KEBAB SNAPLS root sys 4 {R}.kebab-old{NF}',
    f'KEBAB SNAPLS root sys 4 {R}.kebab-new{NF}',
    f'KEBAB SNAPLS root sys 5 {R}',
    'KEBAB SNAPLS d a' + D,
    'KEBAB SNAPLS d a/b' + D,
    'KEBAB SNAPLS d a/b/c' + D,
    'KEBAB SNAPLS d a/b/c/d' + D,
    'KEBAB SNAPLS d a/b/c/d/e' + D + r' \(deeper, not entered\)',
    'KEBAB SNAPLS f abc-0xHEX.cpbitmap size 1 made 1765400000 modified 1765400001',
    'KEBAB SNAPLS f b0xHEX.bin size 1 made 1765400001 modified 1765400002',
    f'KEBAB SNAPLS root sys 5 {R}: 7 entries, 2 files, 2 bytes, files made 1765400000 to 1765400001',
    f'KEBAB SNAPLS systems: 5 containers, 2 with {R}, 1 with {R}.kebab-old, 0 with {R}.kebab-new',
    'KEBAB SNAPLS: end; 21 entries',
]


def listing_case():
    root = os.path.join(WORK, 'listing')
    listing_tree(root)
    out, renames, errors = run(root, [])
    if renames:
        errors.append('renames asked for: %s' % renames)
    want = [w if w.startswith('KEBAB SNAPLS d ') or w.startswith('KEBAB SNAPLS anchor') else re.escape(w)
            for w in LISTING]
    for i in range(max(len(out), len(want))):
        got = out[i] if i < len(out) else None
        if got is None or i >= len(want) or not re.fullmatch(want[i], got):
            errors.append('line %d: %r, not %r' % (i + 1, got, LISTING[i] if i < len(LISTING) else None))
            break
    return errors



def full_case():
    """the limit in all reached inside a PaperBoardUI root: nothing after it is looked at"""
    root = os.path.join(WORK, 'full')
    for k in range(5):
        folder = os.path.join(root, f'{SYS}/{k + 1}0000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa/{HERE}/v')
        os.makedirs(folder)
        for i in range(1700 if k < 4 else 1300):
            name = os.path.join(folder, 'f%04d' % i)
            open(name, 'w').close()
            os.utime(name, (1765500000, 1765500001))
    put(root, f'{SYS}/50000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa/{OLD}/later.cpbitmap', 'l')
    put(root, f'{SYS}/60000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa/{HERE}/later.cpbitmap', 'l')
    out, renames, errors = run(root, [])
    wants = [f'KEBAB SNAPLS root sys 4 {R}: 1701 entries, 1700 files, 0 bytes, files made 1765500000 to 1765500000',
             f'KEBAB SNAPLS root sys 5 {R}: 1196 entries, 1195 files, 0 bytes, files made 1765500000 to 1765500000 '
             '(the limit in all was reached)',
             f'KEBAB SNAPLS systems: 5 containers, 5 with {R}, 0 with {R}.kebab-old, 0 with {R}.kebab-new',
             'KEBAB SNAPLS: end; 8000 entries (the limit in all was reached)']
    for w in wants:
        if out.count(w) != 1:
            errors.append('%d copies of %r' % (out.count(w), w))
    if out and out[-1] != wants[-1]:
        errors.append('last line %r' % out[-1])
    for x in out:
        if re.search(r'root sys (5 .*kebab-old|6)|later', x):
            errors.append('looked at after the limit: %r' % x)
    return errors + (['renames asked for'] if renames else [])


# ---- the moves ----

def c(container, path):
    return f'{SYS}/{container}/{path}'


def base(root, here=True):
    put(root, SYS + '/0file', 'x')
    put(root, c(C1, 'Library/Preferences/keep'), 'k')
    if here:
        put(root, c(C1, HERE + '/PosterViewController-0x1/x.cpbitmap'), 'purple')
    put(root, c(C2, 'Library/Caches/other/keep'), 'k')
    put(root, c(C3, 'Library/Caches/com.apple.PaperBoardUIX/y'), 'y')
    put(root, f'{APPS}/{C1}/{HERE}/a.cpbitmap', 'app')
    put(root, f'private/var/mobile/{HERE}/z.cpbitmap', 'mobile')


def aside_done(root):
    base(root)
    os.rename(os.path.join(root, c(C1, HERE)), os.path.join(root, c(C1, OLD)))


def tree(root):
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


def found(verb, n, under):
    return f'KEBAB {verb} PaperBoardUI: one of {n} system containers has {under}'


def none(verb, n, k, under, more=''):
    return (f'KEBAB {verb} PaperBoardUI: {n} system containers{more}, 0 too long to look at, {k} with {under}; '
            f'nothing changed')


def refused(verb, why):
    return [f'KEBAB {verb}: refused: {why}; nothing changed', f'KEBAB {verb}: end']


A_END, B_END = 'KEBAB PBASIDE: end', 'KEBAB PBBACK: end'
ASIDE_ONE = [found('PBASIDE', 4, HERE), f'KEBAB PBASIDE PaperBoardUI: {HERE} moved to {OLD}', A_END]
BACK_ONE = [found('PBBACK', 4, OLD), f'KEBAB PBBACK PaperBoardUI: {OLD} moved to {HERE}', B_END]
NOT_FOUND = [none('PBASIDE', 4, 0, HERE), A_END]
CASES = []


def case(name, setup, steps, moves):
    """steps: (arguments, lines printed, renames asked for); moves: (from, to) applied to the tree before"""
    CASES.append((name, setup, steps, moves))


case('aside: one system container has the cache', base, [(['pbaside'], ASIDE_ONE, 1)], [(c(C1, HERE), c(C1, OLD))])
case('aside, then back', base, [(['pbaside'], ASIDE_ONE, 1), (['pbback'], BACK_ONE, 1)], [])
case('back: nothing made since', aside_done, [(['pbback'], BACK_ONE, 1)], [(c(C1, OLD), c(C1, HERE))])


def made_since(root):
    aside_done(root)
    put(root, c(C1, HERE + '/PosterViewController-0x2/new.cpbitmap'), 'new')


case('back: a folder made since', made_since,
     [(['pbback'], [found('PBBACK', 4, OLD), f'KEBAB PBBACK PaperBoardUI: {HERE} moved to {NEW}',
                    f'KEBAB PBBACK PaperBoardUI: {OLD} moved to {HERE}', B_END], 2)],
     [(c(C1, HERE), c(C1, NEW)), (c(C1, OLD), c(C1, HERE))])


def new_there(root):
    made_since(root)
    put(root, c(C1, NEW + '/prev.cpbitmap'), 'prev')


case('back: .kebab-new already there', new_there,
     [(['pbback'], [found('PBBACK', 4, OLD), f'KEBAB PBBACK PaperBoardUI: {HERE} not moved to {NEW}, error 17',
                    'KEBAB PBBACK PaperBoardUI: nothing changed', B_END], 1)], [])


def here_is_link(root):
    aside_done(root)
    put(root, c(C1, HERE), link=up(c(C1, HERE)) + c(C2, 'Library/Caches/other'))


def here_is_file(root):
    aside_done(root)
    put(root, c(C1, HERE), 'a file')


for name, setup in (('a link', here_is_link), ('a file', here_is_file)):
    case('back: the cache folder is ' + name, setup,
         [(['pbback'], [found('PBBACK', 4, OLD), f'KEBAB PBBACK PaperBoardUI: {HERE} is not a folder; nothing changed',
                        B_END], 0)], [])
case('back: nothing set aside', base, [(['pbback'], [none('PBBACK', 4, 0, OLD), B_END], 0)], [])


def old_there(root):
    base(root)
    put(root, c(C1, OLD + '/prev.cpbitmap'), 'prev')


case('aside: .kebab-old already there', old_there,
     [(['pbaside'], [found('PBASIDE', 4, HERE), f'KEBAB PBASIDE PaperBoardUI: {HERE} not moved to {OLD}, error 17',
                     A_END], 1)], [])
case('aside: no system container has it (the app\'s and the system\'s own stay)', lambda r: base(r, False),
     [(['pbaside'], NOT_FOUND, 0)], [])


def two(root):
    base(root)
    put(root, c(C2, HERE + '/two.cpbitmap'), 'two')


case('aside: two system containers have it', two, [(['pbaside'], [none('PBASIDE', 4, 2, HERE), A_END], 0)], [])


def linked(at):
    """C1's path at is a link to a folder elsewhere that holds the rest of the cache's path"""
    def setup(root):
        base(root, False)
        rest = HERE[len(at):].lstrip('/') if at else HERE
        where = 'private/elsewhere/' + (at.replace('/', '-') or 'container')
        put(root, f'{where}/{rest}/x.cpbitmap' if rest else f'{where}/x.cpbitmap', 'purple')
        p = c(C1, at) if at else f'{SYS}/{C1}'
        if os.path.lexists(os.path.join(root, p)):
            os.rename(os.path.join(root, p), os.path.join(root, 'private/moved-' + at.replace('/', '-')))
        put(root, p, link=up(p) + where)
    return setup


for at in ('', 'Library', 'Library/Caches', HERE):
    case('aside: a link at ' + (at or 'the container'), linked(at), [(['pbaside'], NOT_FOUND, 0)], [])


def cache_file(root):
    base(root, False)
    put(root, c(C1, HERE), 'a file')


case('aside: the cache is a file', cache_file, [(['pbaside'], NOT_FOUND, 0)], [])


def system_link(root):
    base(root)
    os.rename(os.path.join(root, SYS), os.path.join(root, 'private/var/containers/Data/Real'))
    put(root, SYS, link='Real')


case('aside: the system containers\' folder a link', system_link,
     [(['pbaside'], ['KEBAB PBASIDE PaperBoardUI: the system containers not listed, error 20; nothing changed',
                     A_END], 0)], [])
case('nothing asked', base, [(['pbmove'], refused('PBASIDE', 'nothing asked'), 0)], [])
case('asked once, moved once', base, [(['pbtwice'], ASIDE_ONE + refused('PBASIDE', 'nothing asked'), 1)],
     [(c(C1, HERE), c(C1, OLD))])
case('PBASIDE armed, SNAPASIDE not', base,
     [(['pbcross'], refused('SNAPASIDE', 'nothing asked') + ASIDE_ONE, 1)], [(c(C1, HERE), c(C1, OLD))])
case('SNAPASIDE armed, PBASIDE not', base,
     [(['snapcross', 'com.apple.Maps\n'], refused('PBASIDE', 'nothing asked') + [
         'KEBAB SNAPASIDE com.apple.Maps: 1 containers, 0 too long to look at, 0 with its launch group under '
         'Library/SplashBoard; nothing changed', 'KEBAB SNAPASIDE: end'], 0)], [])


def crowded(root):
    base(root)
    for i in range(4001):
        put(root, f'{SYS}/f{i:05d}', folder=True)


case('more system containers than the limit', crowded,
     [(['pbaside'], [none('PBASIDE', 4001, 1, HERE, ' (more than the limit)'), A_END], 0)], [])


def run_case(n, name, setup, steps, moves):
    root = os.path.join(WORK, 'case%02d' % n)
    setup(root)
    before = tree(root)
    errors = []
    for args, lines, renames in steps:
        out, asked, e = run(root, args)
        errors += e
        if out != lines:
            errors.append('printed %r, not %r' % (out, lines))
        if len(asked) != renames:
            errors.append('%d renames asked for, not %d: %s' % (len(asked), renames, asked))
    after = tree(root)
    want = moved(before, moves)
    if after != want:
        extra = sorted(set(after.items()) - set(want.items()))[:3]
        missing = sorted(set(want.items()) - set(after.items()))[:3]
        errors.append('the tree: %s there and not expected, %s expected and not there' % (extra, missing))
    return errors


def main():
    os.makedirs(WORK)
    failed = 0
    for name, check in (('the listing', listing_case), ('the limit in all', full_case)):
        errors = check()
        if errors:
            failed += 1
            print('FAIL ' + name)
            for e in errors[:4]:
                print('  ' + e[:400])
    for n, (name, setup, steps, moves) in enumerate(CASES):
        errors = run_case(n, name, setup, steps, moves)
        if errors:
            failed += 1
            print('FAIL %s' % name)
            for e in errors[:4]:
                print('  ' + e[:400])
    if failed:
        print('PaperBoardUI FAIL: %d of %d cases' % (failed, len(CASES) + 2))
        return 1
    print('PaperBoardUI passed: the listing (%d lines), the limit in all, and %d move cases' % (len(LISTING), len(CASES)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
