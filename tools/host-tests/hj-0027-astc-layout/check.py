#!/usr/bin/env python3
"""kebab hj-0027: static checks of the ASTC trace's wiring through houji's plug-in, and their mutants.

Usage: python3 -I check.py HOUJI_TREE

What layout_check.cc cannot see: the build switch is off by default and reaches the compiler; every use of the trace is
compiled out without it; only backboardd traces; the lines go into the journal and stop at their caps (the texture lines'
cap is the slot table's size); each layout copy is traced after it ran, with today's verdict and the old rules'; a texture's
zero blocks are counted where it is made over the memory (after its maker's copies), and again at its first bind, after the
foreign-object refusal, once; a refused copy's message counts as a texture problem; the ACCEL? row and the build record
agree with the trace. Exit status 0 only if the real files pass and every mutant is caught.
"""
import re
import sys
# kebab hj-0029: the frontend is read as built without --gpu-source-trace (whose hooks sit inside this patch's blocks; see
# hj-0029-source-trace/source_off.py); hj-0029's own check.py reads it whole.
import os
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'hj-0029-source-trace'))
from source_off import source_off  # noqa: E402

FILES = {
    'frontend': 'graphics/metal/AdrenoMetal/NativeBridgeMetalFrontend.mm',
    'layout': 'graphics/metal/AdrenoMetal/NativeLinearTextureLayout.h',
    'build': 'tools/build-metal.py',
}
RECORD = "gpu_astc_trace=(dict(process='backboardd', copy_lines=256, texture_lines=256) if args.gpu_astc_trace else None),"
USES = re.compile(r'astc_trace::|astcTrace\b|astcSlot\b')


def method(m, head):
    """The body of the Objective-C method whose declaration starts with `head`, to the next method or @end."""
    at = m.find(head)
    if at < 0:
        return ''
    nxt = [x for x in (m.find('\n- (', at + 1), m.find('\n@end', at + 1)) if x >= 0]
    return m[at:min(nxt)] if nxt else m[at:]


def switched(m):
    """Spans of `#if HOUJI_GPU_ASTC_TRACE` to its `#endif`: (start, end, bad), bad if unclosed or with #else or #if inside.
    kebab hj-0028: also `#if HOUJI_GPU_ASTC_CHECK`, where the check cannot be built without the trace (its #error)."""
    spans = []
    head = r'^#if HOUJI_GPU_ASTC_(TRACE|CHECK)\n' if '#if HOUJI_GPU_ASTC_CHECK && !HOUJI_GPU_ASTC_TRACE\n#error ' in m else r'^#if HOUJI_GPU_ASTC_TRACE\n'
    for x in re.finditer(head, m, re.M):
        end = re.compile(r'^#endif\b', re.M).search(m, x.end())
        stop = end.start() if end else len(m)
        inner = re.compile(r'^#(if|else|elif)', re.M).search(m, x.end(), stop)
        spans.append((x.start(), stop, end is None or inner is not None))
    return spans


def outside(m, spans):
    """Uses of the trace in `m` not inside a switched span."""
    return [x.start() for x in USES.finditer(m) if not any(a <= x.start() < b for a, b, _ in spans)]


def check(t):
    t = dict(t, frontend=source_off(t['frontend']))   # kebab hj-0029
    p = []
    m, lay, bl = t['frontend'], t['layout'], t['build']
    if '#ifndef HOUJI_GPU_ASTC_TRACE\n#define HOUJI_GPU_ASTC_TRACE 0\n#endif\n' not in m:
        p.append('the switch is not off by default')
    for name, text in (('frontend', m), ('layout', lay)):
        spans = switched(text)
        if any(bad for _, _, bad in spans):
            p.append('a switched block in the %s is unclosed or has a directive inside' % name)
        if outside(text, spans):
            p.append('the %s uses the trace outside the switch' % name)
    ns = m[m.find('namespace astc_trace {'):]
    ns = ns[:ns.find('\n}\n#endif\n')]
    if not ns:
        p.append('no astc_trace namespace')
    if 'static const bool gOn=!strcmp(getprogname(),"backboardd");' not in ns:
        p.append('not backboardd only')
    for fn in ('static void copy(', 'static uint32_t made('):
        body = ns[ns.find(fn):]
        if not body or not re.match(r'[^{]*\{\n if\(!gOn\)return( 0)?;', body):
            p.append('%s does not stop outside backboardd first' % fn.split('(')[0].split()[-1])
    if 'static Slot gSlots[256];' not in ns:
        p.append('the slot table is not 256')
    if ' if(gCopyLines.fetch_add(1)>=256)return;' not in ns:
        p.append('copy lines are not capped at 256')
    if ' const uint32_t n=gMadeLines.fetch_add(1);\n if(n>=256)return 0;' not in ns:
        p.append('texture lines are not capped at the slot table')
    if ns.count(' journal(text);') != 3:
        p.append('not every line goes into the journal')
    bind = ns[ns.find('static void bind('):]
    if '{std::lock_guard<std::mutex> lock(gLock);slot=t.astcTrace;if(!slot)return;t.astcTrace=0;s=gSlots[slot-1];}' not in bind:
        p.append('a first bind does not take and clear its slot under the lock')
    # The layout's copies: traced after the copy ran, with today's verdict and the old rules'.
    for head, direction in (('- (void)copyFromLinearBytes:', 'true'), ('- (void)copyFromTextureMemory:', 'false')):
        body = method(lay, head)
        ran = body.find('const bool copied=compressed?native_linear::blockCopy(')
        hook = body.find('if(compressed)astc_trace::copy(%s,format,block,memory,bytes,offset,row,image,slice,level,r,why,'
                         'native_linear::blockRefusal(block,row,image,r,true));' % direction)
        if ran < 0 or hook < 0 or hook < ran:
            p.append('%s is not traced after it ran with both verdicts' % head.split(')')[1].rstrip(':'))
        if not re.search(r'if\(!copied\)NBLOG\(@"native-metal: texture layout refused an? \w+ \(%s\)",compressed\?\(why\?:"\?"\)', body):
            p.append('%s refusal is not a named texture problem' % head.split(')')[1].rstrip(':'))
    if 'astc_trace::made(' in lay:
        p.append('a texture counted in the layout')
    nc = method(m, '- (id<MTLTexture>)newTextureWithBytesNoCopy:')
    made = nc.find(' const uint32_t astcSlot=layout->compressed?astc_trace::made(layout->format,layout->block,bytes,length,handle!=nullptr):0;')
    handle = nc.find(' NmbTexture *handle=layout->compressed?')
    given = nc.find(' texture.astcTrace=astcSlot;')
    made_at = nc.find(' NBTexture *texture=[NBTexture new];')
    if m.count('astc_trace::made(') != 1 or made < 0 or handle < 0 or made < handle:
        p.append('a texture is not counted once, where it is made over the memory')
    if given < 0 or given < made_at:
        p.append('a made texture is not given its slot')
    tex = method(m, '- (void)texture:(id<MTLTexture>)texture index:')
    refuse = tex.find('[_commandBuffer refuse:@"foreign texture"];return;}')
    hook = tex.find(' if(texture)astc_trace::bind((NBTexture *)texture,stage);')
    if m.count('astc_trace::bind(') != 1 or refuse < 0 or hook < refuse:
        p.append('the first bind is not checked once, after the foreign-texture refusal')
    tel = m[m.find('extern "C" size_t native_bridge_metal_telemetry('):]
    au = re.search(r' if\(astc_trace::gOn\)\n  row\("AU i%llu o%llu r%llu w%llu h%llu s%llu p%llu old%llu n%llu z%llu b%llu y%llu",(.*?)\);\n', tel, re.S)
    want = ['gIn', 'gOut', 'gRefused', 'gRefusedWidth', 'gRefusedHeight', 'gRefusedShape', 'gRefusedSpan', 'gOldRefused', 'gMade',
            'gMadeZero', 'gBound', 'gBoundZero']
    if not au or re.findall(r'astc_trace::(\w+)\.load\(\)', au.group(1)) != want:
        p.append('the AU row is not the counters in order')
    if "parser.add_argument('--gpu-astc-trace', action='store_true'," not in bl:
        p.append('no build switch')
    if "'-DHOUJI_GPU_ASTC_TRACE=' + str(int(args.gpu_astc_trace))," not in bl:
        p.append('the build switch does not reach the compiler')
    if RECORD not in bl:
        p.append("the build record does not state the trace's caps")
    return p


MUTANTS = [
    ('on by default', 'frontend', '#define HOUJI_GPU_ASTC_TRACE 0\n', '#define HOUJI_GPU_ASTC_TRACE 1\n'),
    ('a hook outside the switch', 'frontend', '#if HOUJI_GPU_ASTC_TRACE\n if(texture)astc_trace::bind((NBTexture *)texture,stage);\n#endif\n',
     ' if(texture)astc_trace::bind((NBTexture *)texture,stage);\n'),
    ('a layout hook outside the switch', 'layout', None, 'layout-unswitched'),
    ('every process', 'frontend', 'static const bool gOn=!strcmp(getprogname(),"backboardd");', 'static const bool gOn=true;'),
    ('copy not stopped outside backboardd', 'frontend', ' if(!gOn)return;\n (in?gIn:gOut)++;', ' (in?gIn:gOut)++;'),
    ('copy lines past their cap', 'frontend', 'fetch_add(1)>=256)return;', 'fetch_add(1)>=4096)return;'),
    ('texture lines past the slots', 'frontend', ' if(n>=256)return 0;', ' if(n>=4096)return 0;'),
    ('bind lines not in the journal', 'frontend', 'stage,ms());\n journal(text);', 'stage,ms());\n NSLog(@"%s",text);'),
    ('the slot not cleared', 'frontend', 'if(!slot)return;t.astcTrace=0;s=', 'if(!slot)return;s='),
    ('the slot not given', 'frontend', ' texture.astcTrace=astcSlot;\n', ''),
    ('the old verdict lost', 'layout', 'astc_trace::copy(true,format,block,memory,bytes,offset,row,image,slice,level,r,why,native_linear::blockRefusal(block,row,image,r,true));',
     'astc_trace::copy(true,format,block,memory,bytes,offset,row,image,slice,level,r,why,nullptr);'),
    ('the old verdict as today\'s', 'layout', 'astc_trace::copy(false,format,block,memory,bytes,offset,row,image,slice,level,r,why,native_linear::blockRefusal(block,row,image,r,true));',
     'astc_trace::copy(false,format,block,memory,bytes,offset,row,image,slice,level,r,why,native_linear::blockRefusal(block,row,image,r,false));'),
    ('a copy traced before it ran', 'layout', None, 'trace-early'),
    ('a download traced as an upload', 'layout', 'astc_trace::copy(false,', 'astc_trace::copy(true,'),
    ('the refusal not a texture problem', 'layout', 'NBLOG(@"native-metal: texture layout refused an upload', 'NBLOG(@"native-metal: layout refused an upload'),
    ('zeros counted before the copies', 'frontend', None, 'count-at-layout'),
    ('zeros counted before the texture', 'frontend', None, 'count-early'),
    ('the bind checked before the refusal', 'frontend', None, 'bind-early'),
    ('the AU row out of order', 'frontend', '(unsigned long long)astc_trace::gMade.load(),\n   (unsigned long long)astc_trace::gMadeZero.load()',
     '(unsigned long long)astc_trace::gMadeZero.load(),\n   (unsigned long long)astc_trace::gMade.load()'),
    ('the switch not passed', 'build', "'-DHOUJI_GPU_ASTC_TRACE=' + str(int(args.gpu_astc_trace)),", "'-DHOUJI_GPU_ASTC_TRACE=0',"),
    ('the record unlike the caps', 'build', 'copy_lines=256,', 'copy_lines=64,'),
]


def special(u, how):
    if how == 'layout-unswitched':
        lay = u['layout']
        block = ('#if HOUJI_GPU_ASTC_TRACE\n    if(compressed)astc_trace::copy(false,')
        assert lay.count(block) == 1
        u['layout'] = lay.replace(block, '#if 0\n#endif\n    if(compressed)astc_trace::copy(false,').replace(
            'native_linear::blockRefusal(block,row,image,r,true));\n#endif\n    if(!copied)NBLOG(@"native-metal: texture layout refused a download',
            'native_linear::blockRefusal(block,row,image,r,true));\n    if(!copied)NBLOG(@"native-metal: texture layout refused a download')
        return
    if how == 'trace-early':
        lay = u['layout']
        body = method(lay, '- (void)copyFromLinearBytes:')
        hook = ('#if HOUJI_GPU_ASTC_TRACE\n    if(compressed)astc_trace::copy(true,format,block,memory,bytes,offset,row,image,slice,level,r,why,'
                'native_linear::blockRefusal(block,row,image,r,true));\n#endif\n')
        ran = '    const bool copied=compressed?native_linear::blockCopy('
        assert body.count(hook) == 1 and body.count(ran) == 1
        u['layout'] = lay.replace(body, body.replace(hook, '').replace(ran, hook + ran))
        return
    m = u['frontend']
    hook = ('#if HOUJI_GPU_ASTC_TRACE\n // kebab hj-0027: its zero blocks as it is made, after every copy its maker made into the memory first.\n'
            ' const uint32_t astcSlot=layout->compressed?astc_trace::made(layout->format,layout->block,bytes,length,handle!=nullptr):0;\n#endif\n')
    if how == 'count-at-layout':
        assert m.count(hook) == 1
        m = m.replace(hook, '#if HOUJI_GPU_ASTC_TRACE\n const uint32_t astcSlot=0;\n#endif\n')
        lay = u['layout']
        init = '- (void)initializeTextureMemory:(void *)memory {if(memory)memset(memory,0,size_t(linear.bytes));}\n'
        assert lay.count(init) == 1
        u['layout'] = lay.replace(init, init.replace('size_t(linear.bytes));}', 'size_t(linear.bytes));\n#if HOUJI_GPU_ASTC_TRACE\n'
                                  ' if(compressed)astc_trace::made(format,block,memory,linear.bytes,true);\n#endif\n}'))
    elif how == 'count-early':
        made = ' NmbTexture *handle=layout->compressed?'
        assert m.count(hook) == 1 and m.count(made) == 1
        m = m.replace(hook, '').replace(made, hook.replace('handle!=nullptr', 'true') + made)
    elif how == 'bind-early':
        bind = '#if HOUJI_GPU_ASTC_TRACE\n if(texture)astc_trace::bind((NBTexture *)texture,stage);\n#endif\n'
        refuse = ' if(texture && ![(id)texture isKindOfClass:[NBTexture class]]){[_commandBuffer refuse:@"foreign texture"];return;}\n'
        assert m.count(bind) == 1 and m.count(refuse) == 1
        m = m.replace(bind, '').replace(refuse, bind + refuse)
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
        print('  mutant %-40s %s' % (name, 'caught: ' + got[0][:80] if got else 'MISSED'))
        missed += not got
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
