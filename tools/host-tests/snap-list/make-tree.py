#!/usr/bin/env python3
"""kebab 0103 to 0107 host test: the folder tree SNAPLS lists, and what it must print (kshim.h: access time = creation).

usage: make-tree.py TREE EXPECT.json   (TREE must not exist)
"""
import json
import os
import sys

TREE, EXPECT = sys.argv[1], sys.argv[2]
APPS = 'private/var/mobile/Containers/Data/Application'
ROOT_PREFIX = '/' + APPS + '/'          # the kernel path of a container's folder, before its name
lines, patterns, forbidden = [], [], []


def mk(path, made=None, modified=None, size=None, folder=False, link=None):
    p = os.path.join(TREE.encode(), path if isinstance(path, bytes) else path.encode())
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if link is not None:
        os.symlink(link, p)
    elif folder:
        os.makedirs(p, exist_ok=True)
    else:
        with open(p, 'wb') as f:
            f.write(b'k' * (size or 0))
    if made is not None:
        os.utime(p, (made, modified), follow_symlinks=False)


def stamp(path, made, modified):
    os.utime(os.path.join(TREE, path), (made, modified), follow_symlinks=False)


U = ['%08x-1111-4111-8111-%012x' % (0xc0ffee00 + i, 0x5eed0000 + i) for i in range(8)]
OTHER = (1765500000, 1765500001)

# Preboot: two overlay generations, and what must not be printed
mk('private/preboot/.hios-gpu-24', folder=True)
mk('private/preboot/.hios-gpu-28', folder=True)
mk('private/preboot/' + 'ab12' * 24, folder=True)
mk('private/preboot/plain', folder=True)
mk('private/preboot/not-an-overlay-folder', folder=True)
mk('private/preboot/.hios-gpu-', folder=True)
mk('private/preboot/.hios-gpu-' + 'w' * 30, folder=True)
stamp('private/preboot/.hios-gpu-24', 1765700000, 1765700100)
stamp('private/preboot/.hios-gpu-28', 1765790000, 1765790100)
lines += ['KEBAB SNAPLS: now 1765800000',
          'KEBAB SNAPLS anchor .hios-gpu-24 folder made 1765700000 modified 1765700100',
          'KEBAB SNAPLS anchor .hios-gpu-28 folder made 1765790000 modified 1765790100']
forbidden += [r'plain', r'not-an-overlay', r'anchor (?!\.hios-gpu-(24|28) folder )', r'ab12']

# the system root: 5 entries
S = 'private/var/mobile/Library/SplashBoard/Snapshots/sceneID:com.apple.Preferences-default/'
mk(S + U[0] + '@3x.ktx', 1765600000, 1765600500, size=1234)
mk(S + 'downscaled/' + U[1] + '@3x.ktx', 1765610000, 1765610300, size=321)
mk('private/var/mobile/Library/Caches/keep', *OTHER)
lines += ['KEBAB SNAPLS root system Library/SplashBoard',
          'KEBAB SNAPLS f Snapshots/sceneID:com.apple.Preferences-default/UUID@3x.ktx size 1234 made 1765600000 modified 1765600500',
          'KEBAB SNAPLS f Snapshots/sceneID:com.apple.Preferences-default/downscaled/UUID@3x.ktx size 321 made 1765610000 modified 1765610300',
          'KEBAB SNAPLS root system Library/SplashBoard: 5 entries, 2 files, 1555 bytes, files made 1765600000 to 1765610000',
          'KEBAB SNAPLS root system Library/Caches/Snapshots: not there, error 2']
patterns += [r'^KEBAB SNAPLS d Snapshots made \d+ modified \d+$',
             r'^KEBAB SNAPLS d Snapshots/sceneID:com\.apple\.Preferences-default/downscaled made \d+ modified \d+$']

# the containers, in name order: app 1 is not a folder
mk(APPS + '/0stray', *OTHER)
lines += ['KEBAB SNAPLS root app 1 Library/SplashBoard: not a folder found without following, error 20',
          'KEBAB SNAPLS root app 1 Library/Caches/Snapshots: not a folder found without following, error 20',
          'KEBAB SNAPLS root app 1 Library/SplashBoard.kebab-old: not a folder found without following, error 20',
          'KEBAB SNAPLS root app 1 Library/SplashBoard.kebab-new: not a folder found without following, error 20']
PB = 'Library/Caches/com.apple.PaperBoardUI'      # kebab 0106: the PaperBoardUI roots, looked at in each app too
lines += ['KEBAB SNAPLS root app 1 %s: not a folder found without following, error 20' % r
          for r in (PB, PB + '.kebab-old', PB + '.kebab-new')]
POSTER = 'Library/Application Support/PRBPosterExtensionDataStore'    # kebab 0107: PosterBoard's store, in each app too
lines += ['KEBAB SNAPLS root app 1 %s: not a folder found without following, error 20' % POSTER]

# app 2 (Safari): names to mask, a link out; 13 entries
A = APPS + '/10000000-aaaa-4aaa-8aaa-aaaaaaaaaaaa/Library/SplashBoard/Snapshots/'
D = A + 'sceneID:com.apple.mobilesafari-default/'
mk(D + U[2] + '@3x.ktx', 1765400000, 1765400100, size=2000)
mk(D + 'downscaled/' + U[3] + '@3x.ktx', 1765795000, 1765795100, size=1500)
mk(D.encode() + b'bad\x01name', *OTHER, size=1)
mk(D.encode() + b'\xff.bin', *OTHER, size=1)
mk(D + '0123456789abcdef.bin', *OTHER, size=1)
mk(D + '0123456789abcde.bin', *OTHER, size=1)
mk(D + '12345678-1234-1234-1234-12345678901Z.ktx', *OTHER, size=1)
mk(D + U[4] + '-default.ktx', *OTHER, size=1)
mk(A + 'sceneID:com.apple.mobilesafari-' + U[5], folder=True)
mk(A + 'escape', 1765300000, 1765300001, link='../../../../../../../../../../preboot')
SD = 'Snapshots/sceneID:com.apple.mobilesafari-default/'
lines += ['KEBAB SNAPLS root app 2 Library/SplashBoard',
          'KEBAB SNAPLS f ' + SD + 'UUID@3x.ktx size 2000 made 1765400000 modified 1765400100',
          'KEBAB SNAPLS f ' + SD + 'downscaled/UUID@3x.ktx size 1500 made 1765795000 modified 1765795100',
          'KEBAB SNAPLS f ' + SD + 'bad?name size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS f ' + SD + '?.bin size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS f ' + SD + 'HEX.bin size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS f ' + SD + '0123456789abcde.bin size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS f ' + SD + 'HEXZ.ktx size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS f ' + SD + 'UUID-default.ktx size 1 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS o Snapshots/escape made 1765300000 modified 1765300001 (not entered)',
          'KEBAB SNAPLS root app 2 Library/SplashBoard: 13 entries, 8 files, 3506 bytes, files made 1765400000 to 1765795000']
patterns += [r'^KEBAB SNAPLS d Snapshots/sceneID:com\.apple\.mobilesafari-UUID made \d+ modified \d+$']
forbidden += [r'escape/', r'Snapshots/escape/']

# app 3: no SplashBoard, but the folders SNAPASIDE and SNAPBACK set aside (kebab 0104); app 4: SplashBoard is a link
C3 = APPS + '/20000000-bbbb-4bbb-8bbb-bbbbbbbbbbbb/Library/'
mk(C3 + 'Preferences/keep', *OTHER)
mk(C3 + 'SplashBoard.kebab-old/Snapshots/a.ktx', 1765450000, 1765450001, size=3)
mk(C3 + 'SplashBoard.kebab-new/b.ktx', 1765460000, 1765460001, size=4)
lines += ['KEBAB SNAPLS root app 3 Library/SplashBoard.kebab-old',
          'KEBAB SNAPLS f Snapshots/a.ktx size 3 made 1765450000 modified 1765450001',
          'KEBAB SNAPLS root app 3 Library/SplashBoard.kebab-old: 2 entries, 1 files, 3 bytes, files made 1765450000 to 1765450000',
          'KEBAB SNAPLS root app 3 Library/SplashBoard.kebab-new',
          'KEBAB SNAPLS f b.ktx size 4 made 1765460000 modified 1765460001',
          'KEBAB SNAPLS root app 3 Library/SplashBoard.kebab-new: 1 entries, 1 files, 4 bytes, files made 1765460000 to 1765460000']
stamp(C3 + 'SplashBoard.kebab-old/Snapshots', 1765440000, 1765440001)
lines += ['KEBAB SNAPLS d Snapshots made 1765440000 modified 1765440001']
mk(APPS + '/30000000-cccc-4ccc-8ccc-cccccccccccc/Library/SplashBoard', link='../../../../../../../preboot')
lines += ['KEBAB SNAPLS root app 4 Library/SplashBoard: not a folder found without following, error 20']
forbidden += [r'root app 3 Library/(SplashBoard|Caches/Snapshots)(:|$)', r'root app 4 Library/SplashBoard$',
              r'root system Library/SplashBoard\.kebab']

# app 5: names too long to print and a path too long (4 entries); folders 7 deep (6 entries)
C5 = '40000000-dddd-4ddd-8ddd-dddddddddddd'
long_names = [c * 250 for c in 'xyzw']
mk(APPS + '/' + C5 + '/Library/SplashBoard/' + '/'.join(long_names) + '/x', *OTHER)
root5 = len(ROOT_PREFIX + C5 + '/Library/SplashBoard')
mk(APPS + '/' + C5 + '/Library/Caches/Snapshots/l1/l2/l3/l4/l5/l6/l7/deep.ktx', *OTHER, size=7)
mk(APPS + '/' + C5 + '/Library/Caches/Snapshots/l1/l2/l3/l4/f5.ktx', *OTHER, size=5)
lines += ['KEBAB SNAPLS root app 5 Library/SplashBoard',
          'KEBAB SNAPLS a path of %d characters, not listed' % (root5 + 4 * 251),
          'KEBAB SNAPLS root app 5 Library/SplashBoard: 4 entries, 0 files, 0 bytes, files made -1 to -1',
          'KEBAB SNAPLS root app 5 Library/Caches/Snapshots',
          'KEBAB SNAPLS f l1/l2/l3/l4/f5.ktx size 5 made 1765500000 modified 1765500001',
          'KEBAB SNAPLS root app 5 Library/Caches/Snapshots: 6 entries, 1 files, 5 bytes, files made 1765500000 to 1765500000']
patterns += [r'^KEBAB SNAPLS d \(a path of %d characters, too long to print\) made \d+ modified \d+$' % n for n in (250, 501, 752)]
patterns += [r'^KEBAB SNAPLS d l1/l2/l3/l4/l5 made \d+ modified \d+ \(deeper, not entered\)$',
             r'^KEBAB SNAPLS d l1/l2/l3/l4 made \d+ modified \d+$']
forbidden += [r'l6', r'deep\.ktx']

# app 6: more than a root's limit; apps 7-10: more than the limit in all; app 11 never reached
C6 = APPS + '/50000000-eeee-4eee-8eee-eeeeeeeeeeee/Library/SplashBoard/many/'
for i in range(2100):
    mk(C6 + 'f%04d' % i, *OTHER)
lines += ['KEBAB SNAPLS root app 6 Library/SplashBoard: 2000 entries, 1999 files, 0 bytes, files made 1765500000 to 1765500000 (the root\'s limit was reached)']
for n, c in enumerate('6789'):
    B = APPS + '/%s0000000-ffff-4fff-8fff-ffffffffffff/Library/SplashBoard/bulk/' % c
    for i in range(1950):
        mk(B + 'g%04d' % i, *OTHER)
lines += ['KEBAB SNAPLS root app 9 Library/SplashBoard: 1951 entries, 1950 files, 0 bytes, files made 1765500000 to 1765500000',
          'KEBAB SNAPLS root app 10 Library/SplashBoard: 116 entries, 115 files, 0 bytes, files made 1765500000 to 1765500000 (the limit in all was reached)',
          'KEBAB SNAPLS apps: 10 containers, 7 with Library/SplashBoard, 1 with Library/Caches/Snapshots, '
          '1 with Library/SplashBoard.kebab-old, 1 with Library/SplashBoard.kebab-new',
          'KEBAB SNAPLS apps\' PaperBoardUI: 0 with %s, 0 with %s.kebab-old, 0 with %s.kebab-new' % (PB, PB, PB),
          'KEBAB SNAPLS apps\' PosterBoard: 0 with %s' % POSTER,
          'KEBAB SNAPLS systems: 0 containers, 0 with %s, 0 with %s.kebab-old, 0 with %s.kebab-new' % (PB, PB, PB),
          'KEBAB SNAPLS: end; 8000 entries (the limit in all was reached)']
mk(APPS + '/a0000000-0000-4000-8000-000000000000/Library/SplashBoard/never.ktx', *OTHER)
forbidden += [r'root app 11', r'never\.ktx']
# kebab 0106: after the limit in all, neither the system's PaperBoardUI roots nor the system containers are looked at
forbidden += [r'root system Library/Caches/com\.apple\.PaperBoardUI', r'systems: not listed', r'root sys ']
# kebab 0107: nor PosterBoard's store in /private/var/mobile
forbidden += [r'root system Library/Application Support']

json.dump({'lines': lines, 'patterns': patterns, 'forbidden': forbidden, 'entries': 8000,
           'first': 'KEBAB SNAPLS: now 1765800000', 'last': 'KEBAB SNAPLS: end; 8000 entries (the limit in all was reached)'},
          open(EXPECT, 'w'), indent=1)
