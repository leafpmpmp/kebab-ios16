#!/usr/bin/env python3
"""kebab hj-0028: static checks of the ASTC check's wiring through houji's plug-in, and their mutants.

Usage: python3 -I check.py HOUJI_TREE

What the lavapipe and block tests cannot see: the build switch is off by default, needs the trace's switch, and reaches
the compiler; every use of the check in the frontend is compiled out without it; only backboardd checks (the trace's
process); the startup check runs after the journal opens; a texture is checked after it is made and its slot kept, before
its maker gets it, at most 32 a process; its lines go into the journal; the frontend's structs are the bridge's, field for
field and word for word; the two entry points are declared alike on both sides, exported, and called with the blocks in
the bridge's order; the bridge builds the reader from the build's AIR, by the kernel's name, with its six words in the
kernel's order; the build script passes the switch and the AIR and records what the frontend and bridge do.
Exit status 0 only if the real files pass and every mutant is caught.
"""
import re
import sys
# kebab hj-0029: the frontend is read as built without --gpu-source-trace (whose hooks sit inside this patch's blocks; see
# hj-0029-source-trace/source_off.py); hj-0029's own check.py reads it whole.
import os
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'hj-0029-source-trace'))
from source_off import source_off  # noqa: E402

A = 'graphics/metal/AdrenoMetal/'
FILES = {
    'frontend': A + 'NativeBridgeMetalFrontend.mm',
    'header': A + 'bridge/NativeMetalObjects.h',
    'objects': A + 'bridge/NativeMetalObjects.rs',
    'check': A + 'bridge/NativeAstcCheck.rs',
    'blocks': A + 'bridge/NativeAstcBlocks.rs',
    'kernel': A + 'bridge/astc_read.ll',
    'build': 'tools/build-metal.py',
}
USES = re.compile(r'astc_check::|nmb_astc_check\b|nmb_astc_start_check\b|NmbAstcCheck\b|NmbAstcStart\b')
CAP = 32


def method(m, head):
    """The body of the Objective-C method whose declaration starts with `head`, to the next method or @end."""
    at = m.find(head)
    if at < 0:
        return ''
    nxt = [x for x in (m.find('\n- (', at + 1), m.find('\n@end', at + 1)) if x >= 0]
    return m[at:min(nxt)] if nxt else m[at:]


def function(m, head):
    """The body of the C function whose declaration starts with `head`, to the next line that starts with `}`."""
    at = m.find(head)
    if at < 0:
        return ''
    end = m.find('\n}\n', at)
    return m[at:end if end >= 0 else len(m)]


def switched(m):
    """Spans of `#if HOUJI_GPU_ASTC_CHECK` to its `#endif`: (start, end, bad), bad if unclosed or with a directive inside."""
    spans = []
    for x in re.finditer(r'^#if HOUJI_GPU_ASTC_CHECK\n', m, re.M):
        end = re.compile(r'^#endif\b', re.M).search(m, x.end())
        stop = end.start() if end else len(m)
        inner = re.compile(r'^#(if|else|elif)', re.M).search(m, x.end(), stop)
        spans.append((x.start(), stop, end is None or inner is not None))
    return spans


def rust_words(text, name, consts):
    """A #[repr(C)] Rust struct's fields as (name, u64 words), nested structs expanded; None if not repr(C) or absent."""
    x = re.search(r'#\[repr\(C\)\]\n(?:#\[[^\n]*\]\n)*pub struct ' + name + r' \{\n(.*?)\n\}', text, re.S)
    if not x:
        return None
    out = []
    for line in x.group(1).splitlines():
        f = re.match(r'\s*pub (\w+): (.+),$', line)
        if not f:
            continue
        field, kind = f.groups()
        if kind == 'u64':
            out.append((field, 1))
        elif re.fullmatch(r'\[u64; (\w+)\]', kind):
            n = re.fullmatch(r'\[u64; (\w+)\]', kind).group(1)
            out.append((field, int(consts.get(n, n))))
        else:
            out.append((field, ('struct', kind)))
    return out


def c_words(text, name):
    """A C typedef struct's fields as (name, u64 words) (uint64_t fields only; another type is ('struct', type))."""
    x = re.search(r'typedef struct ' + name + r' \{\n(.*?)\n\} ' + name + ';', text, re.S)
    if not x:
        return None
    out = []
    for line in x.group(1).splitlines():
        line = re.sub(r'/\*.*?\*/', '', line).strip()
        if not line:
            continue
        kind, names = line.rstrip(';').split(None, 1)
        for n in names.split(','):
            n = n.strip()
            a = re.fullmatch(r'(\w+)\[(\d+)\]', n)
            if kind != 'uint64_t':
                out.append((n, ('struct', kind)))
            elif a:
                out.append((a.group(1), int(a.group(2))))
            else:
                out.append((n, 1))
    return out


def expand(fields, structs):
    out = []
    for name, words in fields or []:
        if isinstance(words, tuple):
            out += [(name + '.' + n, w) for n, w in expand(structs.get(words[1]), structs)]
        else:
            out.append((name, words))
    return out


def check(t):
    t = dict(t, frontend=source_off(t['frontend']))   # kebab hj-0029
    p = []
    m, h, ob, ck, bk, ll, bl = (t[k] for k in ('frontend', 'header', 'objects', 'check', 'blocks', 'kernel', 'build'))
    # The switch.
    if '#ifndef HOUJI_GPU_ASTC_CHECK\n#define HOUJI_GPU_ASTC_CHECK 0\n#endif\n' not in m:
        p.append('the switch is not off by default')
    if '#if HOUJI_GPU_ASTC_CHECK && !HOUJI_GPU_ASTC_TRACE\n#error ' not in m:
        p.append('the switch does not need the trace')
    spans = switched(m)
    if any(bad for _, _, bad in spans):
        p.append('a switched block is unclosed or has a directive inside')
    if [x.start() for x in USES.finditer(m) if not any(a <= x.start() < b for a, b, _ in spans)]:
        p.append('the frontend uses the check outside the switch')
    # The startup check: backboardd, after the journal opens.
    opened = function(m, 'extern "C" id native_bridge_metal_open(')
    journal_at = opened.find('gJournalBegan=nowUs();}')
    start_at = opened.find(' if(cache && astc_trace::gOn)astc_check::start();\n')
    if start_at < 0:
        p.append('the startup check is not called in backboardd alone, with a journal')
    elif journal_at < 0 or start_at < journal_at:
        p.append('the startup check runs before the journal opens')
    ns = m[m.find('namespace astc_check {'):]
    ns = ns[:ns.find('\n}\n#endif')]
    start = function(ns, 'static void start()')
    if 'if(!nmb_astc_start_check(gDevice,s,3)){gStart=3;journal(' not in start or 'NmbAstcStart s[3]={};' not in start:
        p.append('the startup check is not asked for its three sizes, or its failure not journaled')
    if start.count('journal(text);') != 1 or 'A start %llux%llu' not in start:
        p.append('the startup lines are not journaled')
    # Each texture: made, its slot kept, before its maker gets it; at most CAP; backboardd alone.
    body = method(m, '- (id<MTLTexture>)newTextureWithBytesNoCopy:')
    hook = ' if(astcSlot)astc_check::check(astcSlot,handle,layout->format,layout->block,bytes,d);\n'
    at, made, kept, back = body.find(hook), body.find(' if(!handle){'), body.find(' texture.astcTrace=astcSlot;\n'), body.find(' return (id<MTLTexture>)texture;')
    if at < 0:
        p.append('a texture is not checked where it is made')
    elif not (made < kept < at < back) or made < 0:
        p.append('a texture is checked before it is made and its slot kept, or after its maker gets it')
    one = function(ns, 'static void check(')
    if ' if(!astc_trace::gOn || gTried.fetch_add(1)>=%d)return;\n' % CAP not in one:
        p.append('the texture checks are not backboardd\'s alone, or not capped at %d' % CAP)
    if 'nmb_astc_check(gDevice,texture,(const uint8_t *)memory,l.blocks.width,l.blocks.height,l.blocks.row,&c)' not in one:
        p.append('the texture check is not given its blocks in the bridge\'s order (across, rows, row)')
    if one.count('journal(std::string(head)') != 2:
        p.append('the texture check lines are not journaled')
    # The AK row.
    tel = function(m, 'extern "C" size_t native_bridge_metal_telemetry(')
    ak = tel.find('row("AK st%d c%llu f%llu')
    if ak < 0 or not any(a <= tel.find(' if(astc_trace::gOn)\n  row("AK') < b for a, b, _ in switched(tel)):
        p.append('the AK row is missing, unswitched, or not backboardd\'s alone')
    # The structs, word for word.
    consts = dict(re.findall(r'pub const (\w+): usize = (\d+);', bk))
    rust = {'NmbAstcCheck': rust_words(bk, 'NmbAstcCheck', consts), 'NmbAstcStart': rust_words(ck, 'NmbAstcStart', consts)}
    c = {'NmbAstcCheck': c_words(h, 'NmbAstcCheck'), 'NmbAstcStart': c_words(h, 'NmbAstcStart')}
    for name in rust:
        if rust[name] is None:
            p.append('the bridge\'s %s is not #[repr(C)]' % name)
        elif c[name] is None:
            p.append('the header has no %s' % name)
        elif expand(rust[name], rust) != expand(c[name], c):
            p.append('the header\'s %s is not the bridge\'s, field for field' % name)
    # The entry points: alike on both sides, exported.
    if 'bool nmb_astc_start_check(const NmbDevice *, NmbAstcStart *out, size_t count);' not in h or \
            'bool nmb_astc_check(const NmbDevice *, const NmbTexture *, const uint8_t *memory, uint64_t across, uint64_t rows, uint64_t row,\n                    NmbAstcCheck *out);' not in h:
        p.append('the header does not declare the entry points as the bridge has them')
    if '#[unsafe(no_mangle)]\npub extern "C" fn nmb_astc_start_check(device: *const NmbDevice, out: *mut NmbAstcStart, count: usize) -> bool {' not in ck or \
            '#[unsafe(no_mangle)]\npub unsafe extern "C" fn nmb_astc_check(device: *const NmbDevice, texture: *const NmbTexture, memory: *const u8, across: u64, rows: u64, row: u64,' not in ck:
        p.append('the bridge\'s entry points are not exported as the header declares them')
    if '#[path = "NativeAstcCheck.rs"]\npub mod astc_check;\n' not in ob or '\nfn dcache_flush(bytes: &[u8]) {\n' not in ob:
        p.append('the bridge does not build the check in')
    if '#[path = "NativeAstcBlocks.rs"]\npub mod blocks;\n' not in ck:
        p.append('the check does not use the block classes')
    # The reader: the build's AIR, by the kernel's name, its six words in the kernel's order.
    if 'static READ_AIR: &[u8] = include_bytes!(env!("NMB_ASTC_READ_AIR"));' not in ck:
        p.append('the reader is not the build\'s AIR')
    kernel = re.search(r'define void @(\w+)\(', ll)
    if not kernel or 'new_function_with_name("%s")' % kernel.group(1) not in ck or '!0 = !{ptr @%s,' % kernel.group(1) not in ll:
        p.append('the reader is not asked for by the kernel\'s name')
    words = ['ox', 'oy', 'sx', 'sy', 'mx', 'my']
    loads = re.findall(r'%(\w+) = load i32, ptr addrspace\(1\) %p(\d*), align 4', ll)
    if [w for w, _ in loads] != words or [int(i or 0) for _, i in loads] != list(range(6)):
        p.append('the kernel does not read its six words in order')
    if '[g.origin[0], g.origin[1], g.step[0], g.step[1], g.last[0], g.last[1]]' not in ck:
        p.append('the check does not give the kernel its words in the kernel\'s order')
    # The build script.
    if "'-DHOUJI_GPU_ASTC_CHECK=' + str(int(args.gpu_astc_check))," not in bl:
        p.append('the build does not pass the switch')
    if "parser.error('--gpu-astc-check needs --gpu-astc-trace and --astc-read-air (kebab hj-0028)')" not in bl or \
            'if args.gpu_astc_check and not (args.gpu_astc_trace and args.astc_read_air):' not in bl:
        p.append('the build allows the check without the trace or the AIR')
    if 'NMB_ASTC_READ_AIR=str(astc_read))' not in bl or "astc_read.write_bytes(b'')" not in bl:
        p.append('the build does not always give the bridge its AIR (empty without the check)')
    sizes = re.search(r'pub const SIZES: \[\(u64, u64\); 3\] = \[\((\d+), (\d+)\), \((\d+), (\d+)\), \((\d+), (\d+)\)\];', ck)
    record = re.search(r"gpu_astc_check=\(dict\(process='backboardd', textures=(\d+), start_sizes=\[(.*?)\],", bl)
    if not sizes or not record:
        p.append('the startup sizes or the build record are missing')
    else:
        want = ', '.join("'%sx%s'" % (sizes.group(i), sizes.group(i + 1)) for i in (1, 3, 5))
        if record.group(2) != want or int(record.group(1)) != CAP:
            p.append('the build record is not what the bridge and frontend do')
    return p


MUTANTS = [
    ('on by default', 'frontend', '#define HOUJI_GPU_ASTC_CHECK 0\n', '#define HOUJI_GPU_ASTC_CHECK 1\n'),
    ('without the trace', 'frontend', '#if HOUJI_GPU_ASTC_CHECK && !HOUJI_GPU_ASTC_TRACE\n#error ', '#if 0\n#error '),
    ('the texture hook outside the switch', 'frontend', '#if HOUJI_GPU_ASTC_CHECK\n // kebab hj-0028: checked here', '#if 1\n // kebab hj-0028: checked here'),
    ('the startup check in every process', 'frontend', ' if(cache && astc_trace::gOn)astc_check::start();', ' if(cache)astc_check::start();'),
    ('the startup check before the journal', 'frontend', None, 'start-early'),
    ('texture checks in every process', 'frontend', ' if(!astc_trace::gOn || gTried.fetch_add(1)>=32)return;', ' if(gTried.fetch_add(1)>=32)return;'),
    ('texture checks past their cap', 'frontend', 'gTried.fetch_add(1)>=32)return;', 'gTried.fetch_add(1)>=4096)return;'),
    ('a texture checked before it is made', 'frontend', None, 'check-early'),
    ('a texture checked after its maker has it', 'frontend', None, 'check-late'),
    ('check lines not in the journal', 'frontend', ' journal(std::string(head)+" "+summary(c)', ' NSLog(@"%s",(std::string(head)+" "+summary(c)'),
    ('start lines not in the journal', 'frontend', '(ull)r.edge_wrong_last,astc_trace::ms());\n  journal(text);', '(ull)r.edge_wrong_last,astc_trace::ms());\n  NSLog(@"%s",text);'),
    ('the blocks in the wrong order', 'frontend', 'l.blocks.width,l.blocks.height,l.blocks.row,&c)', 'l.blocks.height,l.blocks.width,l.blocks.row,&c)'),
    ('the AK row in every process', 'frontend', ' if(astc_trace::gOn)\n  row("AK', ' \n  row("AK'),
    ('header fields out of order', 'header', 'uint64_t differ, differ_first, differ_last;', 'uint64_t differ_first, differ, differ_last;'),
    ('a header field missing', 'header', 'uint64_t error_other, magenta;', 'uint64_t error_other;'),
    ('a narrower header field', 'header', 'uint64_t zero, zero_colour;', 'uint64_t zero; uint32_t zero_colour;'),
    ('a bridge struct not repr(C)', 'blocks', '#[repr(C)]\n#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]\npub struct NmbAstcCheck', '#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]\npub struct NmbAstcCheck'),
    ('a bridge field moved', 'check', '    pub zero: u64,\n    pub zero_colour: u64,', '    pub zero_colour: u64,\n    pub zero: u64,'),
    ('an entry point not exported', 'check', '#[unsafe(no_mangle)]\npub unsafe extern "C" fn nmb_astc_check(', 'pub unsafe extern "C" fn nmb_astc_check('),
    ('the check not built in', 'objects', '#[path = "NativeAstcCheck.rs"]\npub mod astc_check;\n', ''),
    ('another kernel asked for', 'check', 'new_function_with_name("read_grid")', 'new_function_with_name("read_texels")'),
    ('the words out of order', 'check', '[g.origin[0], g.origin[1], g.step[0], g.step[1], g.last[0], g.last[1]]', '[g.step[0], g.step[1], g.origin[0], g.origin[1], g.last[0], g.last[1]]'),
    ('the kernel reading its words out of order', 'kernel', '%sx = load i32, ptr addrspace(1) %p2, align 4', '%sx = load i32, ptr addrspace(1) %p3, align 4'),
    ('the AIR not the build\'s', 'check', 'include_bytes!(env!("NMB_ASTC_READ_AIR"))', 'include_bytes!(env!("NMB_FC_AIR"))'),
    ('the switch not passed', 'build', "'-DHOUJI_GPU_ASTC_CHECK=' + str(int(args.gpu_astc_check)),", "'-DHOUJI_GPU_ASTC_CHECK=0',"),
    ('the check without the trace', 'build', 'if args.gpu_astc_check and not (args.gpu_astc_trace and args.astc_read_air):', 'if args.gpu_astc_check and not args.astc_read_air:'),
    ('the AIR not given to the bridge', 'build', '               NMB_ASTC_READ_AIR=str(astc_read))', '               )'),
    ('the record unlike the cap', 'build', "textures=32, start_sizes", "textures=64, start_sizes"),
    ('the record unlike the sizes', 'check', 'pub const SIZES: [(u64, u64); 3] = [(846, 1827),', 'pub const SIZES: [(u64, u64); 3] = [(848, 1828),'),
]


def special(u, how):
    m = u['frontend']
    if how == 'start-early':
        block = ('#if HOUJI_GPU_ASTC_CHECK\n // kebab hj-0028: backboardd reads known ASTC blocks back through the GPU at the snapshots\' sizes, '
                 'into the journal.\n if(cache && astc_trace::gOn)astc_check::start();\n#endif\n')
        opened = ' if(cache){gJournalPath=std::string(cache)+"/pipelines.log";gJournalBegan=nowUs();}\n'
        assert m.count(block) == 1 and m.count(opened) == 1
        u['frontend'] = m.replace(block, '').replace(opened, block + opened)
        return
    block = ('#if HOUJI_GPU_ASTC_CHECK\n // kebab hj-0028: checked here, made and before its maker gets it, over the memory its A new line counted.\n'
             ' if(astcSlot)astc_check::check(astcSlot,handle,layout->format,layout->block,bytes,d);\n#endif\n')
    assert m.count(block) == 1
    m = m.replace(block, '')
    if how == 'check-early':
        at = ' if(!handle){NBLOG(@"native-metal: raw linear texture bridge refused: %@",lastError());return nil;}\n'
        assert m.count(at) == 1
        m = m.replace(at, block + at)
    else:
        at = ' return (id<MTLTexture>)texture;\n}\n- (id)newTextureLayoutWithDescriptor:'
        assert m.count(at) == 1
        m = m.replace(at, at.replace(' return (id<MTLTexture>)texture;\n', ' id<MTLTexture> made=(id<MTLTexture>)texture;\n' + block + ' return made;\n'))
    u['frontend'] = m


def main():
    root = sys.argv[1]
    t = {k: open(root + '/' + v).read() for k, v in FILES.items()}
    p = check(t)
    if p:
        print('FAIL on the real files:')
        for x in p:
            print('  ' + x)
        return 1
    print('PASS: real files')
    missed = 0
    for name, key, old, new in MUTANTS:
        u = dict(t)
        if old is None:
            special(u, new)
        else:
            assert u[key].count(old) == 1, name
            u[key] = u[key].replace(old, new)
        got = check(u)
        print('  mutant %-44s %s' % (name, 'caught: ' + got[0][:80] if got else 'MISSED'))
        missed += not got
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
