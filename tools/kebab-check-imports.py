#!/usr/bin/env python3
"""kebab stage 3 step 1. Runs on the Mac: kebab-check-imports.py DSC_DIR BINARY...

Every non-weak symbol a Mach-O imports must be exported by the 20H392 library its two-level binding names (re-exports followed).
Flat-namespace (dynamically looked up) imports must all be weak: they bind to NULL when nothing defines them.
DSC_DIR holds the dylibs extracted from 20H392's shared cache, at their install paths.
"""
import subprocess, sys, re, os
from pathlib import Path
DSC = Path(sys.argv[1])
def out(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
def path_of(install):
    p = DSC / install.lstrip('/')
    return p if p.exists() else None
cache = {}
def exports(install, seen=None):
    if install in cache: return cache[install]
    seen = seen or set()
    if install in seen: return set()
    seen.add(install)
    p = path_of(install)
    names = set()
    if p is None:
        cache[install] = None
        return None
    for line in out('nm', '-gm', str(p)).splitlines():
        m = re.search(r'\) (?:weak )?(?:external|non-external) (?:\[no dead strip\] )?(\S+)', line)
        if m and '(undefined)' not in line: names.add(m.group(1))
    lc = out('otool', '-l', str(p)).splitlines()
    for i, line in enumerate(lc):
        if line.strip() == 'cmd LC_REEXPORT_DYLIB':
            sub = lc[i + 2].split()[1]
            e = exports(sub, seen)
            if e: names |= e
    cache[install] = names
    return names
bad = 0
for binary in sys.argv[2:]:
    libs = {}
    for line in out('otool', '-L', binary).splitlines()[1:]:
        inst = line.strip().split(' (')[0]
        libs[Path(inst).name.split('.')[0]] = inst
    n = weak = 0
    flat = {True: 0, False: 0}
    missing = []
    for line in out('nm', '-m', '-u', binary).splitlines():
        d = re.match(r'\s*\(undefined\) (weak )?external (\S+) \(dynamically looked up\)', line)
        if d:
            flat[bool(d.group(1))] += 1
            continue
        m = re.match(r'\s*\(undefined\) (weak )?external (\S+) \(from (\S+)\)', line)
        if not m:
            if line.strip(): print('unparsed:', line.strip()); bad += 1
            continue
        isweak, sym, lib = m.groups()
        n += 1
        inst = libs.get(lib)
        e = exports(inst) if inst else None
        if e is None: missing.append((sym, lib, 'library not found')); continue
        if sym not in e:
            if isweak: weak += 1
            else: missing.append((sym, lib, 'not exported'))
    print(f'{Path(binary).name}: {n} imports, {len(libs)} libraries, {weak} weak missing, {len(missing)} missing; '
          f'flat lookups {flat[True]} weak, {flat[False]} not weak')
    bad += flat[False]
    for s in missing: print('  MISSING', *s)
    bad += len(missing)
sys.exit(1 if bad else 0)
