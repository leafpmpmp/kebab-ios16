#!/usr/bin/env python3
"""kebab 0103, 0106 and 0107: tools/kebab-snapls.py on made-up console logs.   usage: tool-test.py KEBAB_SNAPLS_PY"""
import os
import subprocess
import sys
import tempfile

TOOL = sys.argv[1]
ENV = dict(os.environ, TZ='UTC')


def listing(files, extra=(), end=True):
    out = ['KEBAB SNAPLS: now 1765800000',
           'KEBAB SNAPLS anchor .hios-gpu-24 folder made 1765700000 modified 1765700100',
           'KEBAB SNAPLS anchor .hios-gpu-28 folder made 1765790000 modified 1765790100']
    roots = {}
    for root, path, size, made, modified in files:
        roots.setdefault(root, []).append('KEBAB SNAPLS f %s size %d made %d modified %d' % (path, size, made, modified))
    for root, lines in roots.items():
        out.append('KEBAB SNAPLS root ' + root)
        out.append('KEBAB SNAPLS d Snapshots made 1765000000 modified 1765000000')
        out += lines
        out.append('KEBAB SNAPLS root %s: %d entries, %d files, 0 bytes, files made 1 to 2' % (root, len(lines) + 1, len(lines)))
    out += list(extra)
    if end:
        out += ['KEBAB SNAPLS apps: 3 containers, 1 with Library/SplashBoard, 0 with Library/Caches/Snapshots',
                'KEBAB SNAPLS: end; 9 entries']
    return out


SYS, APP = 'system Library/SplashBoard', 'app 2 Library/SplashBoard'
PB = 'sys 3 Library/Caches/com.apple.PaperBoardUI'      # kebab 0106
FIRST = [(SYS, 'Snapshots/s/UUID@3x.ktx', 1234, 1765750000, 1765750500),
         (APP, 'Snapshots/a/UUID@3x.ktx', 2000, 1765795000, 1765795100),
         (APP, 'Snapshots/a/downscaled/UUID@3x.ktx', 900, 1765100000, 1765100001)]
SECOND = [FIRST[0],
          (APP, 'Snapshots/a/UUID@3x.ktx', 2000, 1765795000, 1765799999),      # rewritten in place
          (APP, 'Snapshots/a/downscaled/UUID@3x.ktx', 700, 1765799000, 1765799001)]   # replaced
NOTE = 'KEBAB SNAPLS root system Library/Caches/Snapshots: not there, error 2'
STORE = 'app 3 Library/Application Support/PRBPosterExtensionDataStore'     # kebab 0107: a name with a space
STORE_FILES = [(STORE, '61/Extensions/com.apple.PhotosUIPrivate.PhotosPosterProvider/configurations/UUID/versions/3/'
                       'RuntimeSnapshot-home', 812345, 1765020000, 1765020001)]
STORE_NOTE = 'KEBAB SNAPLS root app 4 Library/Application Support/PRBPosterExtensionDataStore: not a folder found without following, error 20'
PB_FILES = [(PB, 'PosterViewController-0xHEX/MappedImageCache/Variant-home/CachedSnapshot-UltraLightTintedBlur_tinted_'
                 '2010:0:0:0.0:80:0.0:0.0.cpbitmap', 96884, 1765030000, 1765030001),
            (PB, 'PosterViewController-0xHEX/MappedImageCache/Variant-home/CachedSnapshot-MediumGrayTintedBlur_tinted_'
                 '2020:0:0:0.0:10:0.5:0.6.cpbitmap', 96884, 1765799800, 1765799801)]


def run(lines, *args):
    with tempfile.NamedTemporaryFile('wb', suffix='.log', delete=False) as f:
        f.write(('\r\n'.join(lines) + '\r\n').encode())
        name = f.name
    try:
        r = subprocess.run([sys.executable, '-I', TOOL, name] + list(args), capture_output=True, text=True, env=ENV)
    finally:
        os.unlink(name)
    return r.returncode, r.stdout + r.stderr


noise = ['ath11k (debug): ext irq 1022', 'KEBAB PROC: pid=1 name=launchd']
log = noise + listing(FIRST, [NOTE]) + noise + ['ath11k (debug): ext irqKEBAB SNAPLS: now 1765800000'] + listing(SECOND, [NOTE])[1:]
cases = [
    ('the last listing by default', run(log), 0, [
        'listing 2 of 2 (log lines ', 'the phone\'s time 2025-12-15 12:00:00',
        'anchors: generation 24 made 2025-12-14 08:13:20, generation 28 made 2025-12-15 09:13:20',
        'reference: generation 24 made 2025-12-14 08:13:20',
        'system Library/SplashBoard: 2 entries, 1 files, 0 bytes, files made 1 to 2',
        '  after  2025-12-14 22:06:40  size     1234  modified 2025-12-14 22:15:00  Snapshots/s/UUID@3x.ktx',
        '  after  2025-12-15 11:43:20  size      700  modified 2025-12-15 11:43:21  Snapshots/a/downscaled/UUID@3x.ktx',
        'note: root system Library/Caches/Snapshots: not there, error 2',
        'note: apps: 3 containers, 1 with Library/SplashBoard, 0 with Library/Caches/Snapshots',
        'note: end; 9 entries',
        'totals: 3 files in 2 roots; 0 made before the reference, 3 after, 0 unknown'], ['NOT FINISHED']),
    ('the first listing', run(log, '--listing', '1'), 0, [
        'listing 1 of 2', 'totals: 3 files in 2 roots; 1 made before the reference, 2 after, 0 unknown',
        '  before 2025-12-07 09:33:20  size      900'], []),
    ('the diff', run(log, '--diff'), 0, [
        'diff with listing 1: 2 files gone, 2 new or changed',
        '  - app 2 Library/SplashBoard Snapshots/a/downscaled/UUID@3x.ktx  size 900  made 2025-12-07 09:33:20',
        '  + app 2 Library/SplashBoard Snapshots/a/UUID@3x.ktx  size 2000  made 2025-12-15 10:36:40  modified 2025-12-15 11:59:59',
        '  - app 2 Library/SplashBoard Snapshots/a/UUID@3x.ktx  size 2000  made 2025-12-15 10:36:40  modified 2025-12-15 10:38:20'],
     ['Snapshots/s/UUID@3x.ktx  size 1234  made']),
    ('another reference', run(log, '--reference', '28'), 0, [
        'reference: generation 28 made 2025-12-15 09:13:20',
        'totals: 3 files in 2 roots; 1 made before the reference, 2 after, 0 unknown'], []),
    ('no reference', run(log, '--reference', '30'), 0, [
        'no reference: generation 30\'s folder is not listed', 'totals: 3 files in 2 roots; 0 made before the reference, 0 after, 3 unknown'], []),
    ('a reference given', run(log, '--at', '1765796000'), 0, [
        'reference: 2025-12-15 10:53:20 (given)',
        'totals: 3 files in 2 roots; 2 made before the reference, 1 after, 0 unknown'], ['reference: generation']),
    ('an anchor from before the clock', run([l.replace('made 1765700000', 'made 43') for l in log]), 0, [
        'no reference: generation 24\'s folder time, 43, was written before the clock was set (use --at)',
        'totals: 3 files in 2 roots; 0 made before the reference, 0 after, 3 unknown'], ['reference: generation 24 made']),
    ('an unfinished listing', run(listing(FIRST, end=False)), 0, ['listing 1 of 1 (log lines 1-?), NOT FINISHED'], []),
    ('no listing', run(noise), 1, ['no SNAPLS listing in'], []),
    ('a listing out of range', run(log, '--listing', '3'), 1, ['there are 2 listings'], []),
    ('a system container\'s PaperBoardUI root, and this boot', run(listing(FIRST + PB_FILES), '--at', '1765700000',
                                                                     '--boot', '1765790000'), 0, [
        'this boot: from 2025-12-15 09:13:20 (given)',
        PB + ': 3 entries, 2 files, 0 bytes, files made 1 to 2',
        '  before 2025-12-06 14:06:40  size    96884  modified 2025-12-06 14:06:41  PosterViewController-0xHEX/'
        'MappedImageCache/Variant-home/CachedSnapshot-UltraLightTintedBlur_tinted_2010:0:0:0.0:80:0.0:0.0.cpbitmap',
        '  boot   2025-12-15 11:56:40  size    96884  modified 2025-12-15 11:56:41  PosterViewController-0xHEX/'
        'MappedImageCache/Variant-home/CachedSnapshot-MediumGrayTintedBlur_tinted_2020:0:0:0.0:10:0.5:0.6.cpbitmap',
        'totals: 5 files in 3 roots; 2 made before the reference, 3 after, 0 unknown; 2 of them made in this boot'],
     ['NO SUMMARY', 'note: root sys 3']),
    ('PosterBoard\'s store, a name with a space', run(listing(FIRST + STORE_FILES, [STORE_NOTE]), '--at', '1765700000'), 0, [
        STORE + ': 2 entries, 1 files, 0 bytes, files made 1 to 2',
        '  before 2025-12-06 11:20:00  size   812345  modified 2025-12-06 11:20:01  61/Extensions/'
        'com.apple.PhotosUIPrivate.PhotosPosterProvider/configurations/UUID/versions/3/RuntimeSnapshot-home',
        'note: root app 4 Library/Application Support/PRBPosterExtensionDataStore: not a folder found without following, error 20',
        'totals: 4 files in 3 roots; 2 made before the reference, 2 after, 0 unknown'],
     ['NO SUMMARY', 'note: root app 3']),
    ('PosterBoard\'s store in the diff', run(listing(FIRST) + listing(FIRST + STORE_FILES), '--diff'), 0, [
        'diff with listing 1: 0 files gone, 1 new or changed',
        '  + ' + STORE + ' 61/Extensions/com.apple.PhotosUIPrivate.PhotosPosterProvider/configurations/UUID/versions/3/'
        'RuntimeSnapshot-home  size 812345  made 2025-12-06 11:20:00'], []),
]
failed = 0
for name, (code, out), want_code, wants, unwanted in cases:
    bad = [w for w in wants if w not in out] + ['unwanted: ' + u for u in unwanted if u in out]
    if code != want_code:
        bad.append('exit %d' % code)
    if bad:
        failed += 1
        print('FAIL %s: %s\n%s' % (name, bad, out[:1500]))
if failed:
    sys.exit('kebab-snapls.py: %d of %d cases failed' % (failed, len(cases)))
print('kebab-snapls.py: %d cases passed' % len(cases))
