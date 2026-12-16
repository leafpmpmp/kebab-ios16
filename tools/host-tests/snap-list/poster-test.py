#!/usr/bin/env python3
"""kebab 0107 host test: SNAPLS's PosterBoard data store root, POSTERASIDE and POSTERBACK over made folder trees.

usage: poster-test.py TEST_BINARY WORKDIR   (WORKDIR must not exist)

The listing cases make a tree with PosterBoard's data store in app containers and in /private/var/mobile and check
every line SNAPLS prints, in order. Each move case makes a tree, runs the steps (test.c's modes), and checks what each
step printed, how many renames it asked for, and every path in the tree afterwards: the tree before, with the
expected moves applied, and nothing else.
"""
import os
import re
import subprocess
import sys

BIN, WORK = sys.argv[1], sys.argv[2]
APPS = 'private/var/mobile/Containers/Data/Application'
SYS = 'private/var/containers/Data/System'
R = 'Library/Application Support/PRBPosterExtensionDataStore'
PB = 'Library/Caches/com.apple.PaperBoardUI'
UUID = re.compile(r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}')
ADDRESS = re.compile(r'0[xX][0-9A-Fa-f]')
RUN = re.compile(r'[0-9A-Fa-f][0-9A-Fa-f-]*')
C1, C2, C3, C4 = ('%d0000000-cccc-4ccc-8ccc-cccccccccccc' % i for i in (1, 2, 3, 4))
P1, P2, P3, P4 = ('%d0000000-eeee-4eee-8eee-eeeeeeeeeeee' % i for i in (1, 2, 3, 4))
E1 = 'com.apple.PhotosUIPrivate.PhotosPosterProvider'
E2 = 'com.apple.EmojiPoster'
E3 = 'com.apple.WallpaperKit.CollectionsPoster'
HOME = 'RuntimeSnapshot-home'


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
OFF = D + r' \(off the way, not entered\)'
DEEP = D + r' \(deeper, not entered\)'
LINK = D + r' \(not entered\)'


def listing_tree(root):
    put(root, 'private/preboot/.hios-gpu-29', folder=True, made=1765700000)
    # app 1: a store with each kind of folder off the way, and level 8's folders
    S = f'{APPS}/{C1}/{R}/61'
    V = f'{S}/Extensions/{E1}/configurations/{P1}/versions/3'
    put(root, f'{V}/{HOME}', 'h' * 300, made=1765100000)
    put(root, f'{V}/RuntimeSnapshotMetadata-home', 'm' * 40, made=1765100010)
    put(root, f'{V}/contents/c.plist', 'c', made=1765100020)
    put(root, f'{V}/supplements', folder=True)
    put(root, f'{S}/Extensions/{E1}/configurations/{P1}/snapshots/s.bin', 's', made=1765100030)
    put(root, f'{S}/Extensions/{E1}/descriptors/d.plist', 'd', made=1765100040)
    put(root, f'{S}/DeletedExtensions/old/x', 'x', made=1765100050)
    put(root, f'{S}/Ext/{E1}/configurations/{P1}/versions/3/{HOME}', 'e', made=1765100060)
    put(root, f'{S}/GalleryCache/{E1}/configurations/{P1}/versions/3/{HOME}', 'g', made=1765100070)
    put(root, f'{S}/store.plist', 'p' * 5, made=1765000000)
    # app 2: the store a link; app 3: Application Support a link; app 4: no store, a root listed after one
    put(root, f'private/elsewhere/store/61/x', 'x')
    put(root, f'{APPS}/{C2}/Library/Application Support', folder=True)
    put(root, f'{APPS}/{C2}/{R}', link=up(f'{APPS}/{C2}/{R}') + 'private/elsewhere/store')
    put(root, f'private/elsewhere/support/PRBPosterExtensionDataStore/61/x', 'x')
    put(root, f'{APPS}/{C3}/Library/Application Support',
        link=up(f'{APPS}/{C3}/Library/Application Support') + 'private/elsewhere/support')
    put(root, f'{APPS}/{C4}/Library/SplashBoard/Snapshots/sceneID:x/a.ktx', 'a', made=1765150000)
    # the system's own: a link at each step but the last, an address in a name
    M = f'private/var/mobile/{R}'
    put(root, f'{M}/60', link='61')
    put(root, f'{M}/61/Extensions/a.link.ext', link=E2)
    put(root, f'{M}/61/Extensions/{E2}/configurations/{P2}/versions', link=f'../{P3}/versions')
    put(root, f'{M}/61/Extensions/{E2}/configurations/{P3}/versions/1/RuntimeSnapshot-lock-0x10a2b3c40', 'l' * 7,
        made=1765200000)
    put(root, f'{M}/61/Extensions/{E2}/configurations/{P3}/versions/1/snap-link', link='RuntimeSnapshot-lock-0x10a2b3c40')
    put(root, f'{M}/61/Extensions/{E2}/configurations/{P3}/versions/2', link='1')
    put(root, f'{M}/61/Extensions/{E2}/configurations/{P4}', link=P3)
    put(root, f'{M}/61/Extensions/{E3}/configurations', link=f'../{E2}/configurations')
    put(root, f'{M}/62/Extensions', link='../61/Extensions')
    put(root, SYS, folder=True)


V1 = f'61/Extensions/{E1}/configurations/UUID/versions/3'
EM = f'61/Extensions/{E2}/configurations/UUID'
NF = ': not a folder found without following, error 20'
LISTING = [
    'KEBAB SNAPLS: now 1765800000',
    r'KEBAB SNAPLS anchor \.hios-gpu-29 folder' + D,
    'KEBAB SNAPLS root system Library/SplashBoard: not there, error 2',
    'KEBAB SNAPLS root system Library/Caches/Snapshots: not there, error 2',
    f'KEBAB SNAPLS root app 1 {R}',
    'KEBAB SNAPLS d 61' + D,
    'KEBAB SNAPLS d 61/DeletedExtensions' + OFF,
    'KEBAB SNAPLS d 61/Ext' + OFF,
    'KEBAB SNAPLS d 61/Extensions' + D,
    f'KEBAB SNAPLS d 61/Extensions/{E1}' + D,
    f'KEBAB SNAPLS d 61/Extensions/{E1}/configurations' + D,
    f'KEBAB SNAPLS d 61/Extensions/{E1}/configurations/UUID' + D,
    f'KEBAB SNAPLS d 61/Extensions/{E1}/configurations/UUID/snapshots' + OFF,
    f'KEBAB SNAPLS d 61/Extensions/{E1}/configurations/UUID/versions' + D,
    f'KEBAB SNAPLS d {V1}' + D,
    f'KEBAB SNAPLS f {V1}/{HOME} size 300 made 1765100000 modified 1765100001',
    f'KEBAB SNAPLS f {V1}/RuntimeSnapshotMetadata-home size 40 made 1765100010 modified 1765100011',
    f'KEBAB SNAPLS d {V1}/contents' + DEEP,
    f'KEBAB SNAPLS d {V1}/supplements' + DEEP,
    f'KEBAB SNAPLS d 61/Extensions/{E1}/descriptors' + OFF,
    'KEBAB SNAPLS d 61/GalleryCache' + OFF,
    'KEBAB SNAPLS f 61/store.plist size 5 made 1765000000 modified 1765000001',
    f'KEBAB SNAPLS root app 1 {R}: 17 entries, 3 files, 345 bytes, files made 1765000000 to 1765100010',
    f'KEBAB SNAPLS root app 2 {R}{NF}',
    f'KEBAB SNAPLS root app 3 {R}{NF}',
    'KEBAB SNAPLS root app 4 Library/SplashBoard',
    'KEBAB SNAPLS d Snapshots' + D,
    'KEBAB SNAPLS d Snapshots/sceneID:x' + D,
    'KEBAB SNAPLS f Snapshots/sceneID:x/a.ktx size 1 made 1765150000 modified 1765150001',
    'KEBAB SNAPLS root app 4 Library/SplashBoard: 3 entries, 1 files, 1 bytes, files made 1765150000 to 1765150000',
    'KEBAB SNAPLS apps: 4 containers, 1 with Library/SplashBoard, 0 with Library/Caches/Snapshots, '
    '0 with Library/SplashBoard.kebab-old, 0 with Library/SplashBoard.kebab-new',
    f"KEBAB SNAPLS apps' PaperBoardUI: 0 with {PB}, 0 with {PB}.kebab-old, 0 with {PB}.kebab-new",
    f"KEBAB SNAPLS apps' PosterBoard: 1 with {R}",
    f'KEBAB SNAPLS root system {PB}: not there, error 2',
    f'KEBAB SNAPLS root system {PB}.kebab-old: not there, error 2',
    f'KEBAB SNAPLS root system {PB}.kebab-new: not there, error 2',
    f'KEBAB SNAPLS root system {R}',
    'KEBAB SNAPLS o 60' + LINK,
    'KEBAB SNAPLS d 61' + D,
    'KEBAB SNAPLS d 61/Extensions' + D,
    'KEBAB SNAPLS o 61/Extensions/a.link.ext' + LINK,
    f'KEBAB SNAPLS d 61/Extensions/{E2}' + D,
    f'KEBAB SNAPLS d 61/Extensions/{E2}/configurations' + D,
    f'KEBAB SNAPLS d {EM}' + D,
    f'KEBAB SNAPLS o {EM}/versions' + LINK,
    f'KEBAB SNAPLS d {EM}' + D,
    f'KEBAB SNAPLS d {EM}/versions' + D,
    f'KEBAB SNAPLS d {EM}/versions/1' + D,
    f'KEBAB SNAPLS f {EM}/versions/1/RuntimeSnapshot-lock-0xHEX size 7 made 1765200000 modified 1765200001',
    f'KEBAB SNAPLS o {EM}/versions/1/snap-link' + LINK,
    f'KEBAB SNAPLS o {EM}/versions/2' + LINK,
    f'KEBAB SNAPLS o {EM}' + LINK,
    f'KEBAB SNAPLS d 61/Extensions/{E3}' + D,
    f'KEBAB SNAPLS o 61/Extensions/{E3}/configurations' + LINK,
    'KEBAB SNAPLS d 62' + D,
    'KEBAB SNAPLS o 62/Extensions' + LINK,
    f'KEBAB SNAPLS root system {R}: 19 entries, 1 files, 7 bytes, files made 1765200000 to 1765200000',
    f'KEBAB SNAPLS systems: 0 containers, 0 with {PB}, 0 with {PB}.kebab-old, 0 with {PB}.kebab-new',
    'KEBAB SNAPLS: end; 39 entries',
]


def compare(out, listing):
    errors = []
    want = [w if re.search(r'^KEBAB SNAPLS [do] |^KEBAB SNAPLS anchor', w) else re.escape(w) for w in listing]
    for i in range(max(len(out), len(want))):
        got = out[i] if i < len(out) else None
        if got is None or i >= len(want) or not re.fullmatch(want[i], got):
            errors.append('line %d: %r, not %r' % (i + 1, got, listing[i] if i < len(listing) else None))
            break
    return errors


def listing_case():
    root = os.path.join(WORK, 'listing')
    listing_tree(root)
    out, renames, errors = run(root, [])
    return errors + compare(out, LISTING) + (['renames asked for: %s' % renames] if renames else [])


def mobile_linked_case():
    """the system's store found only through a link: not listed"""
    root = os.path.join(WORK, 'mobile-linked')
    put(root, 'private/elsewhere/support/PRBPosterExtensionDataStore/61/Extensions/x', 'x')
    put(root, 'private/var/mobile/Library/Application Support', link='../../../elsewhere/support')
    put(root, APPS, folder=True)
    put(root, SYS, folder=True)
    out, renames, errors = run(root, [])
    want = f'KEBAB SNAPLS root system {R}: not there, error 20'
    if out.count(want) != 1:
        errors.append('%d copies of %r' % (out.count(want), want))
    if [x for x in out if re.match(r'KEBAB SNAPLS [fdo] ', x)]:
        errors.append('entries listed: %r' % [x for x in out if re.match(r'KEBAB SNAPLS [fdo] ', x)][:2])
    return errors + (['renames asked for'] if renames else [])


# ---- the moves ----

S1 = f'{APPS}/{C1}/{R}'
SM = f'private/var/mobile/{R}'
I1 = f'{S1}/61/Extensions/{E1}/configurations/{P1}/versions/3'      # the instance folder with the home snapshot
IM = f'{SM}/61/Extensions/{E2}/configurations/{P2}/versions/1'      # the system's
OLD, NEW = HOME + '.kebab-old', HOME + '.kebab-new'


def base(root, home=True):
    if home:
        put(root, f'{I1}/{HOME}', 'home')
    put(root, f'{I1}/RuntimeSnapshotMetadata-home', 'meta')
    put(root, f'{I1}/RuntimeSnapshot-lock', 'lock')
    put(root, f'{I1}/contents/{HOME}', 'deeper')
    # the same name off the way: in the gallery, under a folder named as the start of a step, beside configurations
    put(root, f'{S1}/61/GalleryCache/{E1}/configurations/{P1}/versions/3/{HOME}', 'gallery')
    put(root, f'{S1}/61/Ext/{E1}/configurations/{P1}/versions/3/{HOME}', 'ext')
    put(root, f'{S1}/61/Extensions/{E1}/configurationsX/{P1}/versions/3/{HOME}', 'configurationsX')
    put(root, f'{S1}/61/Extensions/{E1}/configurations/{P1}/vers/3/{HOME}', 'vers')
    put(root, f'{APPS}/{C2}/Library/Preferences/keep', 'k')
    put(root, f'{IM}/RuntimeSnapshot-other', 'other')
    put(root, f'{SM}/61/Extensions/{E2}/descriptors/{P2}/versions/1/{HOME}', 'descriptor')
    put(root, f'{SYS}/{C3}/{PB}/x.cpbitmap', 'purple')


def aside_done(root):
    base(root)
    os.rename(os.path.join(root, f'{I1}/{HOME}'), os.path.join(root, f'{I1}/{OLD}'))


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


def found(verb, stores=2, name=HOME):
    return f'KEBAB {verb} {name}: one instance folder in {stores} stores has it' + (' set aside' if verb == 'POSTERBACK' else '')


def none(verb, matches=0, apps=2, stores=2, entries=14, long=0, more='', name=HOME):
    return (f'KEBAB {verb} {name}: {apps} app containers and the system\'s, {stores} stores, {entries} entries looked at'
            f'{more}, {long} too long to look at, {matches} instance folders with it'
            + (' set aside' if verb == 'POSTERBACK' else '') + '; nothing changed')


def refused(verb, why):
    return [f'KEBAB {verb}: refused: {why}; nothing changed', f'KEBAB {verb}: end']


A_END, B_END = 'KEBAB POSTERASIDE: end', 'KEBAB POSTERBACK: end'
ASIDE_ONE = [found('POSTERASIDE'), f'KEBAB POSTERASIDE {HOME}: it moved to {OLD}', A_END]
BACK_ONE = [found('POSTERBACK'), f'KEBAB POSTERBACK {HOME}: the one set aside moved to {HOME}', B_END]
NOT_FOUND = [none('POSTERASIDE'), A_END]
CASES = []


def case(name, setup, steps, moves):
    """steps: (arguments, lines printed, renames asked for); moves: (from, to) applied to the tree before"""
    CASES.append((name, setup, steps, moves))


def aside(text=HOME + '\n'):
    return ['posteraside', text]


def back(text=HOME + '\n'):
    return ['posterback', text]


case('aside: one instance folder has it', base, [(aside(), ASIDE_ONE, 1)], [(f'{I1}/{HOME}', f'{I1}/{OLD}')])
case('aside, then back', base, [(aside(), ASIDE_ONE, 1), (back(), BACK_ONE, 1)], [])
case('back: nothing taken since', aside_done, [(back(), BACK_ONE, 1)], [(f'{I1}/{OLD}', f'{I1}/{HOME}')])
case('aside: the system\'s', base,
     [(aside('RuntimeSnapshot-other\n'), [found('POSTERASIDE', name='RuntimeSnapshot-other'),
                                          'KEBAB POSTERASIDE RuntimeSnapshot-other: it moved to '
                                          'RuntimeSnapshot-other.kebab-old', A_END], 1)],
     [(f'{IM}/RuntimeSnapshot-other', f'{IM}/RuntimeSnapshot-other.kebab-old')])
case('aside: the first line only', base, [(aside(HOME + '\nRuntimeSnapshot-lock\n'), ASIDE_ONE, 1)],
     [(f'{I1}/{HOME}', f'{I1}/{OLD}')])


def taken_since(root):
    aside_done(root)
    put(root, f'{I1}/{HOME}', 'taken since')


case('back: a snapshot taken since', taken_since,
     [(back(), [found('POSTERBACK'), f'KEBAB POSTERBACK {HOME}: the one taken since moved to {NEW}',
                f'KEBAB POSTERBACK {HOME}: the one set aside moved to {HOME}', B_END], 2)],
     [(f'{I1}/{HOME}', f'{I1}/{NEW}'), (f'{I1}/{OLD}', f'{I1}/{HOME}')])


def new_there(root):
    taken_since(root)
    put(root, f'{I1}/{NEW}', 'an earlier one')


case('back: .kebab-new already there', new_there,
     [(back(), [found('POSTERBACK'), f'KEBAB POSTERBACK {HOME}: the one taken since not moved to {NEW}, error 17',
                f'KEBAB POSTERBACK {HOME}: nothing changed', B_END], 1)], [])


def here_is_link(root):
    aside_done(root)
    put(root, f'{I1}/{HOME}', link='RuntimeSnapshot-lock')


def here_is_folder(root):
    aside_done(root)
    put(root, f'{I1}/{HOME}/x', 'x')


for what, setup in (('a link to a file', here_is_link), ('a folder', here_is_folder)):
    case('back: the one there now is ' + what, setup,
         [(back(), [found('POSTERBACK'), f'KEBAB POSTERBACK {HOME}: the one there now is not a file; nothing changed',
                    B_END], 0)], [])
case('back: nothing set aside', base, [(back(), [none('POSTERBACK'), B_END], 0)], [])


def old_there(root):
    base(root)
    put(root, f'{I1}/{OLD}', 'an earlier one')


case('aside: .kebab-old already there', old_there,
     [(aside(), [found('POSTERASIDE'), f'KEBAB POSTERASIDE {HOME}: it not moved to {OLD}, error 17', A_END], 1)], [])
case('aside: no instance folder has it (the same name off the way stays)', lambda r: base(r, False),
     [(aside(), NOT_FOUND, 0)], [])


def two_posters(root):
    base(root)
    put(root, f'{IM}/{HOME}', 'two')


def two_versions(root):
    base(root)
    put(root, f'{S1}/61/Extensions/{E1}/configurations/{P1}/versions/4/{HOME}', 'two')


case('aside: two posters have it', two_posters, [(aside(), [none('POSTERASIDE', 2), A_END], 0)], [])
case('aside: two versions of one poster have it', two_versions,
     [(aside(), [none('POSTERASIDE', 2, entries=15), A_END], 0)], [])
for name, text, why in (
        ('not RuntimeSnapshot', 'Snapshot-home\n', 'the name does not start with RuntimeSnapshot, or is longer than 100 characters'),
        ('starting otherwise', 'xRuntimeSnapshot-home\n', 'the name does not start with RuntimeSnapshot, or is longer than 100 characters'),
        ('shorter than RuntimeSnapshot', 'RuntimeSnap\n', 'the name does not start with RuntimeSnapshot, or is longer than 100 characters'),
        ('empty', '\n', 'the name does not start with RuntimeSnapshot, or is longer than 100 characters'),
        ('101 characters', 'RuntimeSnapshot-' + 'a' * 85 + '\n', 'the name does not start with RuntimeSnapshot, or is longer than 100 characters'),
        ('a slash', 'RuntimeSnapshot-home/../x\n', 'a name is letters, digits, dots and dashes'),
        ('an underscore', 'RuntimeSnapshot_home\n', 'a name is letters, digits, dots and dashes'),
        ('a space', 'RuntimeSnapshot-home \n', 'a name is letters, digits, dots and dashes'),
        ('a carriage return', 'RuntimeSnapshot-home\r\n', 'a name is letters, digits, dots and dashes'),
        ('no end of line', HOME, 'no end of line')):
    case('the name: ' + name, base, [(aside(text), refused('POSTERASIDE', why), 0)], [])
    case('the name, back: ' + name, aside_done, [(back(text), refused('POSTERBACK', why), 0)], [])
N100 = 'RuntimeSnapshot-' + 'x' * 84
case('the name: 100 characters', base, [(aside(N100 + '\n'), [none('POSTERASIDE', name=N100), A_END], 0)], [])
case('the name: RuntimeSnapshot alone', base,
     [(aside('RuntimeSnapshot\n'), [none('POSTERASIDE', name='RuntimeSnapshot'), A_END], 0)], [])


def linked(at, level):
    """S1's path at (relative to the app's container) is a link to a folder elsewhere that holds the rest"""
    def setup(root):
        base(root)
        p = f'{APPS}/{C1}/{at}'
        where = 'private/elsewhere/' + at.replace('/', '-').replace(' ', '-')
        os.makedirs(os.path.join(root, 'private/elsewhere'), exist_ok=True)
        os.rename(os.path.join(root, p), os.path.join(root, where))
        put(root, p, link=up(p) + where)
    return setup


I1_STEPS = ['Library', 'Library/Application Support', R, f'{R}/61', f'{R}/61/Extensions', f'{R}/61/Extensions/{E1}',
            f'{R}/61/Extensions/{E1}/configurations', f'{R}/61/Extensions/{E1}/configurations/{P1}',
            f'{R}/61/Extensions/{E1}/configurations/{P1}/versions',
            f'{R}/61/Extensions/{E1}/configurations/{P1}/versions/3']
for i, at in enumerate(I1_STEPS):
    # a link up to the store: the store is not one; a link at level k in it: k entries looked at there, then no more
    stores, entries = (1, 7) if i < 3 else (2, 7 + i - 2)
    case('aside: a link at ' + at.replace(R, 'the store'), linked(at, i),
         [(aside(), [none('POSTERASIDE', stores=stores, entries=entries), A_END], 0)], [])


def container_link(root):
    base(root)
    os.rename(os.path.join(root, f'{APPS}/{C1}'), os.path.join(root, 'private/moved-container'))
    put(root, f'{APPS}/{C1}', link=up(f'{APPS}/{C1}') + 'private/moved-container')


case('aside: the app container a link', container_link,
     [(aside(), [none('POSTERASIDE', stores=1, entries=7), A_END], 0)], [])


def apps_link(root):
    base(root)
    os.rename(os.path.join(root, APPS), os.path.join(root, 'private/var/mobile/Containers/Data/Real'))
    put(root, APPS, link='Real')


case('aside: the app containers\' folder a link', apps_link,
     [(aside(), [f'KEBAB POSTERASIDE {HOME}: the app containers not listed, error 20; nothing changed', A_END], 0)],
     [])


def file_is(kind):
    def setup(root):
        base(root, False)
        if kind == 'link':
            put(root, f'{I1}/{HOME}', link='RuntimeSnapshot-lock')
        else:
            put(root, f'{I1}/{HOME}/x', 'x')
    return setup


for kind in ('link', 'folder'):
    case('aside: the snapshot a ' + kind, file_is(kind), [(aside(), NOT_FOUND, 0)], [])
case('nothing asked', base, [(['postermove'], refused('POSTERASIDE', 'nothing asked'), 0)], [])
case('asked once, moved once', base, [(['postertwice', HOME + '\n'], ASIDE_ONE + refused('POSTERASIDE', 'nothing asked'), 1)],
     [(f'{I1}/{HOME}', f'{I1}/{OLD}')])
case('POSTERASIDE armed, SNAPASIDE and PBASIDE not', base,
     [(['postercross', HOME + '\n'], refused('SNAPASIDE', 'nothing asked') + refused('PBASIDE', 'nothing asked') +
       ASIDE_ONE, 1)], [(f'{I1}/{HOME}', f'{I1}/{OLD}')])
case('SNAPASIDE and PBASIDE armed, POSTERASIDE not', base,
     [(['crossposter', 'com.apple.Maps\n'], refused('POSTERASIDE', 'nothing asked') + [
         'KEBAB SNAPASIDE com.apple.Maps: 2 containers, 0 too long to look at, 0 with its launch group under '
         'Library/SplashBoard; nothing changed', 'KEBAB SNAPASIDE: end',
         f'KEBAB PBASIDE PaperBoardUI: one of 1 system containers has {PB}',
         f'KEBAB PBASIDE PaperBoardUI: {PB} moved to {PB}.kebab-old', 'KEBAB PBASIDE: end'], 1)],
     [(f'{SYS}/{C3}/{PB}', f'{SYS}/{C3}/{PB}.kebab-old')])


def crowded(root):
    base(root)
    for i in range(3999):
        put(root, f'{APPS}/f{i:05d}', folder=True)


case('more app containers than the limit', crowded,
     [(aside(), [none('POSTERASIDE', 1, apps=4001, stores=1, entries=7, more=' (more than the limits)'), A_END], 0)], [])


def crowded_store(root):
    base(root)
    for i in range(3987):
        put(root, f'{SM}/v{i:05d}', folder=True)


case('more entries than the limit', crowded_store,
     [(aside(), [none('POSTERASIDE', 1, entries=4001, more=' (more than the limits)'), A_END], 0)], [])

# a version folder whose path leaves room for the name and not for the name set aside
EL, PL = 'e' * 251 + '.ext', 'p' * 255
NL = 'RuntimeSnapshot-' + 'y' * 84
AT = len(f'/{APPS}/{C1}/{R}/61/Extensions/{EL}/configurations/{PL}/versions/')
VL = 1024 - 1 - len(NL) - 1 - AT - 5
assert AT + VL + 1 + len(NL) < 1024 <= AT + VL + 1 + len(NL + '.kebab-old') and 0 < VL <= 255, VL


def too_long(root):
    base(root)
    put(root, f'{S1}/61/Extensions/{EL}/configurations/{PL}/versions/{"v" * VL}/{NL}', 'long')


case('a path too long to look at', too_long,
     [(aside(NL + '\n'), [none('POSTERASIDE', entries=19, long=1, name=NL), A_END], 0)], [])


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
    for name, check in (('the listing', listing_case), ('the system\'s store through a link', mobile_linked_case)):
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
        print('PosterBoard FAIL: %d of %d cases' % (failed, len(CASES) + 2))
        return 1
    print('PosterBoard passed: the listing (%d lines), the system\'s store through a link, and %d move cases' % (
        len(LISTING), len(CASES)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
