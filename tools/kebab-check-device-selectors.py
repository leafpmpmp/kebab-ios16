#!/usr/bin/env python3
"""kebab stage 3 step 1: which MTLDevice selectors 20H392's QuartzCore may send that the native device would not answer.

Runs on the Mac. usage: kebab-check-device-selectors.py CACHE_DIR DSC_DIR HOUJI_DIR RUNTIME_DIR [--image QuartzCore ...]

The native device (houji's NativeBridgeMetalFrontend.mm) is a class made at run time: a subclass of the target's own _MTLDevice, given
NBDeviceMethods' methods and the scalar answers the bridge installs (PrivateCount, PrivateFlag, PUBLIC_ANSWERS). A selector it lacks
raises doesNotRecognizeSelector:, which ends the process. This reads, from 20H392's shared cache:
  - the selectors each named image references (__objc_selrefs), QuartzCore by default;
  - every method of every protocol in Metal whose name starts with MTLDevice (required and optional, inherited protocols followed);
  - _MTLDevice's instance size (the frontend refuses unless it is 528 or 536) and the instance methods of _MTLDevice and its superclasses;
and from houji's sources the methods of NBDeviceMethods and the answered selectors. It lists the image's selectors that a MTLDevice protocol
declares, split by who answers them. A selector named in a protocol may also be sent to other objects, so the list over-reports.
DSC_DIR (the dylibs extracted from the cache) gives each image's section addresses; the bytes are read from the cache itself.
"""
import argparse
import glob
import os
import re
import struct
import subprocess
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('cache_dir')
ap.add_argument('dsc_dir', type=Path)
ap.add_argument('houji', type=Path)
ap.add_argument('runtime', type=Path)
ap.add_argument('--image', action='append', default=[])
args = ap.parse_args()
images = args.image or ['System/Library/Frameworks/QuartzCore.framework/QuartzCore']

maps = []
handles = {}
def load(name):
    h = handles[name] = open(os.path.join(args.cache_dir, name), 'rb')
    hdr = h.read(0x200)
    moff, mcount = struct.unpack_from('<II', hdr, 0x10)
    h.seek(moff)
    raw = h.read(32 * mcount)
    for i in range(mcount):
        addr, size, fo, _, _ = struct.unpack_from('<QQQII', raw, 32 * i)
        maps.append((addr, size, fo, name))
load('dyld_shared_cache_arm64')
for sub in sorted(glob.glob(os.path.join(args.cache_dir, 'dyld_shared_cache_arm64.[0-9]*'))):
    load(os.path.basename(sub))
maps.sort()

def read(addr, n):
    for a, s, fo, name in maps:
        if a <= addr < a + s:
            h = handles[name]
            h.seek(fo + addr - a)
            return h.read(n)
    raise ValueError('address outside the cache: %#x' % addr)
def u32(a): return struct.unpack('<I', read(a, 4))[0]
def i32(a): return struct.unpack('<i', read(a, 4))[0]
def i64(a): return struct.unpack('<q', read(a, 8))[0]
def ptr(a):
    raw = struct.unpack('<Q', read(a, 8))[0]
    return raw & 0xFFFFFFFFFF          # arm64 (iPhone X) slide info v2: the high bits carry the chain's delta
def cstr(a):
    out = b''
    while True:
        chunk = read(a + len(out), 64)
        z = chunk.find(b'\0')
        if z >= 0:
            return (out + chunk[:z]).decode()
        out += chunk

def sections(image):
    text = subprocess.run(['otool', '-l', str(args.dsc_dir / image)], check=True, capture_output=True, text=True).stdout
    found, cur = {}, {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in ('sectname', 'segname', 'addr', 'size'):
            cur[parts[0]] = parts[1]
            if parts[0] == 'size' and 'sectname' in cur:
                found[(cur['segname'], cur['sectname'])] = (int(cur['addr'], 16), int(cur['size'], 16))
                cur = {}
    return found

def section(image, name):
    for (seg, sect), v in sections(image).items():
        if sect == name:
            return v
    raise SystemExit(f'{image}: no {name}')

# The base relative method lists' selector offsets count from (objc_opt_t in libobjc's __objc_opt_ro).
opt, _ = section('usr/lib/libobjc.A.dylib', '__objc_opt_ro')
OPT_VERSION = u32(opt)
SEL_BASE = opt + i64(opt + 40)

def method_names(lst):
    if not lst:
        return []
    ef, count = u32(lst), u32(lst + 4)
    names = []
    if ef & 0x80000000:                     # small (relative) method list; in the cache its names are selector offsets
        for i in range(count):
            names.append(cstr(SEL_BASE + i32(lst + 8 + 12 * i)))
    else:
        size = ef & 0xFFFC
        for i in range(count):
            names.append(cstr(ptr(lst + 8 + size * i)))
    return names

def protocol(p, seen):
    if p in seen:
        return set()
    seen.add(p)
    names = set(method_names(ptr(p + 24))) | set(method_names(ptr(p + 40)))   # instance, optional instance
    plist = ptr(p + 16)
    if plist:
        for i in range(struct.unpack('<Q', read(plist, 8))[0]):
            names |= protocol(ptr(plist + 8 + 8 * i), seen)
    return names

metal = 'System/Library/Frameworks/Metal.framework/Metal'
addr, size = section(metal, '__objc_protolist')
device_protocols, protocol_selectors = [], set()
for i in range(size // 8):
    p = ptr(addr + 8 * i)
    name = cstr(ptr(p + 8))
    if name.startswith('MTLDevice'):
        device_protocols.append(name)
        protocol_selectors |= protocol(p, set())

addr, size = section(metal, '__objc_classlist')
base_methods, chain, instance_size = set(), [], None
for i in range(size // 8):
    c = ptr(addr + 8 * i)
    ro = ptr(c + 32) & ~7
    if cstr(ptr(ro + 24)) != '_MTLDevice':
        continue
    instance_size = u32(ro + 8)
    while c:
        ro = ptr(c + 32) & ~7
        chain.append(cstr(ptr(ro + 24)))
        base_methods |= set(method_names(ptr(ro + 32)))
        c = ptr(c + 8)
    break

def literals(path, start_pattern, stop_pattern):
    text = Path(path).read_text()
    start = re.search(start_pattern, text)
    if not start:
        raise SystemExit(f'{path}: {start_pattern} not found')
    body = text[start.end():]
    stop = re.search(stop_pattern, body)
    return set(re.findall(r'"([A-Za-z_][A-Za-z0-9_:]*)"', body[:stop.start() if stop else len(body)]))

props = args.runtime / 'crates/metal2vulkan-runtime/src/private_properties.rs'
bridge = args.houji / 'graphics/metal/AdrenoMetal'
answers = set()
text = props.read_text()
# Each selector() returns self.measured().0: the names are the first members of measured()'s (selector, value) pairs.
bodies = [m.end() for m in re.finditer(r"fn measured\(self\) -> \(&'static str, (?:u64|bool)\) \{", text)]
if len(bodies) != 2 or text.count('self.measured().0') != 2:
    raise SystemExit(f'{props}: expected the two measured() functions (PrivateCount, PrivateFlag), found {len(bodies)}')
for at in bodies:
    body = text[at:]
    answers |= set(re.findall(r'"([A-Za-z_][A-Za-z0-9_:]*)"', body[:body.index('\n    }\n')]))
answers |= literals(bridge / 'bridge/NativeMetalObjects.rs', r'const PUBLIC_ANSWERS[^=]*=', r'\];')

src = (bridge / 'NativeBridgeMetalFrontend.mm').read_text()
block = src[src.index('@implementation NBDeviceMethods'):]
block = block[:block.index('\n@end')]
own = set()
for m in re.finditer(r'^- *\([^)]*(?:\([^)]*\))?[^)]*\)\s*([^{;]*)', block, re.M):
    sig = m.group(1).strip()
    parts = re.findall(r'(\w+)\s*:', sig)
    own.add(''.join(p + ':' for p in parts) if parts else sig.split()[0])

print(f'objc_opt version {OPT_VERSION}; _MTLDevice instance size {instance_size} (the frontend wants 528 or 536); chain {" > ".join(chain)}')
print(f'{len(device_protocols)} MTLDevice protocols ({", ".join(sorted(device_protocols))}), {len(protocol_selectors)} selectors')
print(f'answered: {len(base_methods)} by the base chain, {len(own)} by NBDeviceMethods, {len(answers)} by the bridge\'s answers')
for image in images:
    addr, size = section(image, '__objc_selrefs')
    refs = {cstr(ptr(addr + 8 * i)) for i in range(size // 8)}
    hit = sorted(refs & protocol_selectors)
    groups = {'NBDeviceMethods': [], 'answers': [], 'base': [], 'NONE': []}
    for s in hit:
        groups['NBDeviceMethods' if s in own else 'answers' if s in answers else 'base' if s in base_methods else 'NONE'].append(s)
    print(f'\n{Path(image).name}: {len(refs)} selectors referenced, {len(hit)} declared by a MTLDevice protocol')
    for g, names in groups.items():
        print(f'  {g}: {len(names)}')
        if g in ('NONE', 'base'):
            for s in names:
                print('    ' + s)
