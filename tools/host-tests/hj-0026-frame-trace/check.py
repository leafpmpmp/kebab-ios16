#!/usr/bin/env python3
"""kebab hj-0026: static checks of the frame trace's wiring through houji's plug-in, and their mutants.

Usage: python3 -I check.py HOUJI_TREE

What frame_trace_host.rs cannot see: the build switch is off by default and reaches the compiler, only backboardd starts the
trace, after the journal has its path; every call into the trace is compiled out without the switch; the hooks sit where
the frontend records the call, in the order the encoder's work is made (the copies before a pass ahead of the pass, the
copies after it after its end, another encoder's notice inside its making); the words the frontend passes are the words the
bridge reads; the bridge, header and ACCEL? row agree; the trace's settings are the plan's and the build record's. Exit
status 0 only if the real files pass and every mutant is caught.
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
    'bridge': 'graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.rs',
    'header': 'graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.h',
    'trace': 'graphics/metal/AdrenoMetal/bridge/NativeFrameTrace.rs',
    'build': 'tools/build-metal.py',
}
PLAN = dict(start='Duration::from_secs(90)', interval='Duration::from_secs(10)', windows='60',
            window='Duration::from_millis(40)', passes='64', bytes='96 << 20', abandon='Duration::from_secs(10)',
            journal='48 << 20', forced='0')   # kebab hj-0029: no window opened by a watched pass
RECORD = ("dict(process='backboardd', start_seconds=90, interval_seconds=10, windows=60, window_ms=40,\n"
          "                                        passes=64, copy_bytes=96 << 20, journal_bytes=48 << 20)")


def method(m, head):
    """The body of the Objective-C method whose declaration starts with `head`, to the next method or @end."""
    at = m.find(head)
    if at < 0:
        return ''
    nxt = [x for x in (m.find('\n- (', at + 1), m.find('\n@end', at + 1)) if x >= 0]
    return m[at:min(nxt)] if nxt else m[at:]


def switched(m):
    """Spans of `#if HOUJI_GPU_FRAME_TRACE` to its `#else` or `#endif` (none nested inside)."""
    spans = []
    for x in re.finditer(r'^#if HOUJI_GPU_FRAME_TRACE\n', m, re.M):
        end = re.compile(r'^#(else|endif)\b', re.M).search(m, x.end())
        inner = re.compile(r'^#if', re.M).search(m, x.end(), end.start() if end else len(m))
        spans.append((x.start(), end.start() if end else -1, inner is not None))
    return spans


def check(t):
    t = dict(t, frontend=source_off(t['frontend']))   # kebab hj-0029
    p = []
    m = t['frontend']
    if '#ifndef HOUJI_GPU_FRAME_TRACE\n#define HOUJI_GPU_FRAME_TRACE 0\n#endif\n' not in m:
        p.append('the switch is not off by default')
    spans = switched(m)
    if any(bad or end < 0 for _, end, bad in spans):
        p.append('a switched block is unclosed or has an #if inside')
    if '#else\n#define FRAME_TRACE(...) do{}while(0)\n#endif\n' not in m:
        p.append('FRAME_TRACE is not empty without the switch')
    # Every call into the trace (and the kinds and the writer) is in a switched block or a FRAME_TRACE(...) hook.
    for x in re.finditer(r'nmb_frame_trace_\w+\(|traceKind\(|traceWrite\b|gFrameTrace\b|tracePass\b', m):
        at = x.start()
        line = m[m.rfind('\n', 0, at) + 1:m.find('\n', at)]
        if line.lstrip().startswith('//'):
            continue
        inside = any(a <= at < b for a, b, _ in spans)
        hook = re.search(r'\bFRAME_TRACE\(', m[m.rfind('\n', 0, at) + 1:at]) or line.startswith('             nmb_frame_trace_texture(')
        if not inside and not hook:
            p.append('a trace call outside the switch: ' + line.strip()[:70])
            break
    start = (' if(cache && !strcmp(getprogname(),"backboardd"))gFrameTrace=nmb_frame_trace_start(gDevice,traceWrite);\n')
    if m.count(start) != 1:
        p.append('the trace is not started in backboardd alone, with the journal writer')
    elif m.find(start) < m.find(' if(cache){gJournalPath=std::string(cache)+"/pipelines.log";'):
        p.append('the trace starts before the journal has its path')
    if 'static void traceWrite(const char *text,size_t length) {journal(std::string(text,length));}\n' not in m:
        p.append('the lines do not go into the journal')
    kinds = re.search(r'static uint64_t traceKind\(NBTexture \*t\) \{\n(.*?)\n\}\n', m, re.S)
    want = [('if(t.surface)kind|=1;', 1), ('{kind|=2;if([(NBBuffer *)buffer wrapped])kind|=4;}', 2),
            ('if(t.parentHeap)kind|=8;', 8), ('if(t.parent)kind|=16;', 16), ('if(t.descriptor.framebuffer_only)kind|=32;', 32),
            ('if(t.descriptor.is_drawable)kind|=64;', 64)]
    if not kinds or any(w not in kinds.group(1) for w, _ in want):
        p.append("the texture kinds are not the K line's")
    doc = re.search(r'KIND \(hex, from the caller\): (.*?)\n//!\s+`T R', t['trace'], re.S)
    doc = re.sub(r'\s*//!\s+', ' ', doc.group(1)) if doc else ''
    for words in ('1 IOSurface', '2 over a buffer', "4 that buffer's pages the caller's (no copy)", '8 from a heap',
                  '16 a view', '32 made framebuffer-only', '64 a drawable'):
        if words not in doc:
            p.append('the K line does not state the kind ' + words)
            break
    # The bind hooks: after the call is checked, before it is encoded, with what was set.
    binds = [('- (void)buffer:', 'FRAME_TRACE(nmb_frame_trace_buffer(tracePass,stage,(uint32_t)index,buffer?[(NBBuffer *)buffer handle]:nullptr,offset));',
              '[_commandBuffer refuse:@"foreign buffer"];return;}'),
             ('- (void)texture:', 'nmb_frame_trace_texture(tracePass,stage,(uint32_t)index,t?t.handle:nullptr,t?t.globalTraceObjectID:0,t?traceKind(t):0));',
              '[_commandBuffer refuse:@"foreign texture"];return;}'),
             ('- (void)sampler:', 'FRAME_TRACE(nmb_frame_trace_sampler(tracePass,stage,(uint32_t)index,sampler?[(NBSampler *)sampler globalTraceObjectID]:0));',
              '[_commandBuffer refuse:@"foreign sampler"];return;}'),
             ('- (void)bytes:', 'FRAME_TRACE(nmb_frame_trace_bytes(tracePass,stage,(uint32_t)index,bytes,length));', 'Scope profile'),
             ('- (void)offset:', 'FRAME_TRACE(nmb_frame_trace_offset(tracePass,stage,(uint32_t)index,offset));', 'Scope profile')]
    for head, hook, before in binds:
        body = method(m, head)
        at = body.find(hook)
        if at < 0 or not (body.find(before) < at < body.find('ENCODE(') or (head == '- (void)bytes:' and at < body.find('if(!encode_thread::on())'))):
            p.append('the %s hook is missing or out of place' % re.sub(r'^- \([^)]*\)', '', head)[:30])
    if not (0 <= method(m, '- (void)bytes:').find('FRAME_TRACE(') < method(m, '- (void)bytes:').find('if(!encode_thread::on())')):
        p.append('the bytes hook is not ahead of the inline return')
    render = [('- (void)setRenderPipelineState:', 'nmb_frame_trace_pipeline(tracePass,p.globalTraceObjectID,p.journalLine.UTF8String?:"-"));'),
              ('- (void)setViewport:', 'FRAME_TRACE(nmb_frame_trace_state(tracePass,0,values.data()));'),
              ('- (void)setScissorRect:', 'FRAME_TRACE(const double v[6]={(double)r.x,(double)r.y,(double)r.width,(double)r.height,0,0};nmb_frame_trace_state(tracePass,1,v));'),
              ('- (void)setBlendColorRed:', 'FRAME_TRACE(const double v[6]={r,g,b,a,0,0};nmb_frame_trace_state(tracePass,2,v));'),
              ('- (void)drawPrimitives:(MTLPrimitiveType)t vertexStart:(NSUInteger)s vertexCount:(NSUInteger)n instanceCount:(NSUInteger)i baseInstance:',
               'FRAME_TRACE(const uint64_t v[8]={(uint64_t)t,s,n,i,b,0,0,0};nmb_frame_trace_draw(tracePass,v));'),
              ('- (void)drawIndexedPrimitives:(MTLPrimitiveType)t indexCount:(NSUInteger)n indexType:(MTLIndexType)k indexBuffer:(id<MTLBuffer>)b indexBufferOffset:(NSUInteger)o\n                instanceCount:',
               'FRAME_TRACE(const uint64_t values[8]={(uint64_t)t,n,0,i,bi,1+(uint64_t)k,o,(uint64_t)(int64_t)v};nmb_frame_trace_draw(tracePass,values));')]
    for head, hook in render:
        body = method(m, head)
        if not (0 <= body.find(hook) < body.find('ENCODE(')):
            p.append('the %s hook is missing or out of place' % re.sub(r'^- \([^)]*\)', '', head)[:30])
    if m.count('nmb_frame_trace_draw(') != 2:
        p.append('a draw form is traced twice or not at all')
    end = method(m, '- (void)endEncoding')
    after = ' if(const uint64_t tracePass=_tracePass){_tracePass=0;NmbCommandBuffer *cb=_commandBuffer.handle;ENCODE(nmb_frame_trace_copies(cb,tracePass,true));}\n'
    if not (0 <= end.find('nmb_encoder_end(handle)') < end.find(after) < end.find('encode_thread::handOver(encode_thread::End);')):
        p.append("a pass's copies after it are not encoded after its end")
    rp = method(m, '- (id<MTLRenderCommandEncoder>)renderCommandEncoderWithDescriptor:')
    if (' if(gFrameTrace && nmb_frame_trace_due()) {\n' not in rp
            or '   if(NBTexture *t=(NBTexture *)c.texture){keys[i]=t.globalTraceObjectID;kinds[i]=traceKind(t);}\n' not in rp
            or '   if(NBTexture *t=(NBTexture *)c.resolveTexture){keys[8+i]=t.globalTraceObjectID;kinds[8+i]=traceKind(t);}\n' not in rp
            or '  uint64_t keys[16]={},kinds[16]={};' not in rp
            or '  tracePass=nmb_frame_trace_pass(handle,self.globalTraceObjectID,&pass,keys,kinds);\n' not in rp
            or ' NBRenderEncoder *encoder=[NBRenderEncoder new];encoder.tracePass=tracePass;\n' not in rp):
        p.append('a pass is not given to the trace with its numbers and kinds, or its encoder not told')
    if 'make:^{if(tracePass)nmb_frame_trace_copies(handle,tracePass,false);return nmb_render_encoder_new(handle,&pass);}' not in rp:
        p.append("a pass's copies before it are not made ahead of the pass, in its making")
    for head, new in (('- (id<MTLComputeCommandEncoder>)computeCommandEncoder {', 'nmb_compute_encoder_new'),
                      ('- (id<MTLBlitCommandEncoder>)blitCommandEncoder {', 'nmb_blit_encoder_new')):
        body = method(m, head)
        if ('make:^{if(serial)nmb_frame_trace_other_encoder(serial);return %s(handle);}' % new not in body
                or 'const uint64_t serial=gFrameTrace?self.globalTraceObjectID:0;' not in body):
            p.append('another encoder is not told to the trace in its making: ' + new)
    if (' const std::string journalLine=journalRenderPipeline(' not in m or ' if(gFrameTrace)state.journalLine=[NSString stringWithUTF8String:journalLine.c_str()];\n' not in m
            or ' journal(line);\n return line;\n}' not in m):
        p.append("a pipeline's journal line is not kept for the trace")
    row = re.search(r'   row\("TR (.*?)",(.*?)\);\n', m, re.S)
    if not row:
        p.append('no TR row')
    else:
        fmt, args = row.group(1), row.group(2)
        words = re.findall(r'\(unsigned long long\)(\(?tr\[\d\](?:>>20\))?)', args)
        if fmt != 'st%llu w%llu p%llu d%llu c%llu b%llu s%llu' or words != ['tr[0]', 'tr[1]', 'tr[2]', 'tr[3]', 'tr[4]', '(tr[5]>>20)', 'tr[6]']:
            p.append('the TR row does not print the seven words in order, the bytes in megabytes')
        if len('TR ' + fmt.replace('%llu', '99999999')) > 90:
            p.append('the TR row passes 90 characters')
    if ' if(nmb_frame_trace_progress(tr,why,sizeof why) && tr[0]){' not in m or 'if(why[0])row("TE %.80s",why);}}' not in m:
        p.append('the TR row is not asked of the bridge, or TE not written')

    b = t['bridge']
    if '#[path = "NativeFrameTrace.rs"]\nmod frame_trace;\n' not in b:
        p.append('the bridge does not include the trace')
    if 'frame_trace::FrameTrace::start(device, frame_trace::Settings::PHONE, ' not in b:
        p.append("the trace does not start with the phone's settings")
    fn = re.search(r'pub unsafe extern "C" fn nmb_frame_trace_pass\(.*?\n\}\n', b, re.S)
    g = fn.group(0) if fn else ''
    for need in ('std::slice::from_raw_parts(keys, 16), std::slice::from_raw_parts(kinds, 16)', 'key: keys[i],', 'kind: kinds[i],',
                 'texture: &get(a.resolve_texture)?.0,', 'key: keys[8 + i],', 'kind: kinds[8 + i],', 'level: a.resolve_level,',
                 'slice: a.resolve_slice,', 'load: 0,',
                 'level: a.level,', 'slice: a.slice,', 'load: a.load,', 'store: a.store,', 'clear: a.clear,',
                 'Ok(t.pass(cb, serial, [width, height, samples], &colors))'):
        if need not in g:
            p.append('the pass call does not read the words as passed: ' + need)
            break
    for name, need in (('state', 'read_unaligned(values as *const [f64; 6])'), ('draw', 'read_unaligned(values as *const [u64; 8])'),
                       ('progress', 'from_raw_parts_mut(out, 7)'), ('copies', 't.copies(&get(command_buffer)?.0, pass, after);'),
                       ('other_encoder', 't.other_encoder(serial);')):
        fn = re.search(r'extern "C" fn nmb_frame_trace_%s\(.*?\n\}\n' % name, b, re.S)
        if not fn or need not in fn.group(0):
            p.append('the bridge reads %s wrongly' % name)
    h = t['header']
    names_b = set(re.findall(r'extern "C" fn (nmb_frame_trace_\w+)\(', b))
    names_h = set(re.findall(r'\b(nmb_frame_trace_\w+)\(', h))
    names_m = set(re.findall(r'\b(nmb_frame_trace_\w+)\(', m))
    if names_b != names_h or not names_m <= names_h or len(names_b) != 16:   # kebab hj-0029: 14 and its two
        p.append('the bridge, header and frontend name different calls')
    for need in ('const uint64_t keys[16], const uint64_t kinds[16]);', 'void nmb_frame_trace_state(uint64_t pass, uint32_t what, const double values[6]);',
                 'void nmb_frame_trace_draw(uint64_t pass, const uint64_t values[8]);', 'bool nmb_frame_trace_progress(uint64_t out[7], char *why, size_t size);',
                 'bool nmb_frame_trace_start(const NmbDevice *, void (*write)(const char *, size_t));'):
        if need not in h:
            p.append('the header does not declare: ' + need[:60])
            break
    phone = re.search(r'pub const PHONE: Settings = Settings \{\n(.*?)\n    \};', t['trace'], re.S)
    got = dict(re.findall(r'(\w+): (.*?),\n', phone.group(1) + '\n')) if phone else {}
    if got != PLAN:
        p.append("the phone's settings are not the plan's: %s" % {k: v for k, v in got.items() if PLAN.get(k) != v})
    bl = t['build']
    if ("'-DHOUJI_GPU_FRAME_TRACE=' + str(int(args.gpu_frame_trace))," not in bl or "parser.add_argument('--gpu-frame-trace', action='store_true'," not in bl):
        p.append('the build switch does not reach the compiler')
    if RECORD not in bl:
        p.append("the build record does not state the trace's settings")
    return p


MUTANTS = [
    ('on by default', 'frontend', '#define HOUJI_GPU_FRAME_TRACE 0\n', '#define HOUJI_GPU_FRAME_TRACE 1\n'),
    ('FRAME_TRACE kept without the switch', 'frontend', '#else\n#define FRAME_TRACE(...) do{}while(0)\n#endif\n',
     '#else\n#define FRAME_TRACE(...) do{__VA_ARGS__;}while(0)\n#endif\n'),
    ('a hook outside the switch', 'frontend', ' FRAME_TRACE(nmb_frame_trace_offset(tracePass,stage,(uint32_t)index,offset));\n',
     ' if(const uint64_t tracePass=self.tracePass)nmb_frame_trace_offset(tracePass,stage,(uint32_t)index,offset);\n'),
    ('started in every process', 'frontend', ' if(cache && !strcmp(getprogname(),"backboardd"))gFrameTrace=nmb_frame_trace_start(',
     ' if(cache)gFrameTrace=nmb_frame_trace_start('),
    ('started before the journal', 'frontend', None, 'start-first'),
    ('lines not in the journal', 'frontend', '{journal(std::string(text,length));}', '{NSLog(@"%.*s",(int)length,text);}'),
    ('a view as a heap', 'frontend', 'if(t.parent)kind|=16;', 'if(t.parent)kind|=8;'),
    ('the K line without a kind', 'trace', ' 32 made\n//!                                                  framebuffer-only,', ' 32 made,'),
    ('the buffer hook before the refusal', 'frontend', None, 'buffer-early'),
    ('the bytes hook after the inline return', 'frontend', None, 'bytes-late'),
    ('the scissor as a viewport', 'frontend', 'nmb_frame_trace_state(tracePass,1,v));', 'nmb_frame_trace_state(tracePass,0,v));'),
    ('draw counts swapped', 'frontend', '{(uint64_t)t,s,n,i,b,0,0,0}', '{(uint64_t)t,n,s,i,b,0,0,0}'),
    ('index type unmarked', 'frontend', '1+(uint64_t)k,o,', '(uint64_t)k,o,'),
    ('copies after taken before the end', 'frontend', None, 'after-early'),
    ('copies after as before', 'frontend', 'ENCODE(nmb_frame_trace_copies(cb,tracePass,true));', 'ENCODE(nmb_frame_trace_copies(cb,tracePass,false));'),
    ('copies before after the pass is made', 'frontend',
     'make:^{if(tracePass)nmb_frame_trace_copies(handle,tracePass,false);return nmb_render_encoder_new(handle,&pass);}',
     'make:^{NmbEncoder *e=nmb_render_encoder_new(handle,&pass);if(tracePass)nmb_frame_trace_copies(handle,tracePass,false);return e;}'),
    ('textures keyed by address', 'frontend', '{keys[i]=t.globalTraceObjectID;kinds[i]', '{keys[i]=(uint64_t)(uintptr_t)t.handle;kinds[i]'),
    ('command buffers keyed by address', 'frontend', 'nmb_frame_trace_pass(handle,self.globalTraceObjectID,', 'nmb_frame_trace_pass(handle,(uint64_t)(uintptr_t)handle,'),
    ('a blit not told', 'frontend', 'make:^{if(serial)nmb_frame_trace_other_encoder(serial);return nmb_blit_encoder_new(handle);}',
     'make:^{return nmb_blit_encoder_new(handle);}'),
    ('a pipeline line not kept', 'frontend', ' if(gFrameTrace)state.journalLine=', ' if(false)state.journalLine='),
    ('TR bytes in bytes', 'frontend', '(unsigned long long)(tr[5]>>20)', '(unsigned long long)tr[5]'),
    ('the bridge reads eight kinds', 'bridge', 'std::slice::from_raw_parts(kinds, 16)', 'std::slice::from_raw_parts(kinds, 8)'),
    ('a resolve keyed as its attachment', 'bridge', 'key: keys[8 + i],', 'key: keys[i],'),
    ('a resolve loaded', 'bridge', '                    load: 0,\n', '                    load: 1,\n'),
    ('the frontend gives no resolves', 'frontend', '{keys[8+i]=t.globalTraceObjectID;kinds[8+i]=traceKind(t);}', '{}'),
    ('the bridge keys textures by address', 'bridge', 'key: keys[i],', 'key: a.texture as u64,'),
    ('the bridge keys command buffers by address', 'bridge', 't.pass(cb, serial, ', 't.pass(cb, command_buffer as u64, '),
    ('the bridge gives six words', 'bridge', 'from_raw_parts_mut(out, 7)', 'from_raw_parts_mut(out, 6)'),
    ('a call undeclared', 'header', 'void nmb_frame_trace_offset(uint64_t pass, uint32_t stage, uint32_t index, uint64_t offset);\n', ''),
    ('a window ten times longer', 'trace', '        window: Duration::from_millis(40),\n', '        window: Duration::from_millis(400),\n'),
    ('the record unlike the trace', 'build', 'window_ms=40,', 'window_ms=4,'),
    ('the switch not passed', 'build', "'-DHOUJI_GPU_FRAME_TRACE=' + str(int(args.gpu_frame_trace)),", "'-DHOUJI_GPU_FRAME_TRACE=0',"),
]


def special(u, how):
    m = u['frontend']
    if how == 'start-first':
        path = ' if(cache){gJournalPath=std::string(cache)+"/pipelines.log";gJournalBegan=nowUs();}\n'
        block = ('#if HOUJI_GPU_FRAME_TRACE\n // kebab hj-0026: backboardd traces a few of its frames, from 90 s on, into the journal.\n'
                 ' if(cache && !strcmp(getprogname(),"backboardd"))gFrameTrace=nmb_frame_trace_start(gDevice,traceWrite);\n#endif\n')
        assert m.count(path) == 1 and m.count(block) == 1
        m = m.replace(block, '').replace(path, block + path)
    elif how == 'buffer-early':
        hook = ' FRAME_TRACE(nmb_frame_trace_buffer(tracePass,stage,(uint32_t)index,buffer?[(NBBuffer *)buffer handle]:nullptr,offset));\n'
        refuse = ' if(buffer && ![(id)buffer isKindOfClass:[NBBuffer class]]){[_commandBuffer refuse:@"foreign buffer"];return;}\n'
        assert m.count(hook) == 1 and m.count(refuse) == 1
        m = m.replace(hook, '').replace(refuse, hook + refuse)
    elif how == 'bytes-late':
        hook = ' FRAME_TRACE(nmb_frame_trace_bytes(tracePass,stage,(uint32_t)index,bytes,length));\n'
        copy = ' NSData *copy=bytes?[NSData dataWithBytes:bytes length:length]:nil;\n'
        assert m.count(hook) == 1 and m.count(copy) == 1
        m = m.replace(hook, '').replace(copy, copy + hook)
    elif how == 'after-early':
        after = ('#if HOUJI_GPU_FRAME_TRACE\n // kebab hj-0026: a traced pass\'s copies after it, encoded after its end.\n'
                 ' if(const uint64_t tracePass=_tracePass){_tracePass=0;NmbCommandBuffer *cb=_commandBuffer.handle;ENCODE(nmb_frame_trace_copies(cb,tracePass,true));}\n#endif\n')
        end = ' ENCODE(NmbEncoder *handle=self->_handle;self->_handle=nullptr;\n'
        assert m.count(after) == 1 and m.count(end) == 1
        m = m.replace(after, '').replace(end, after + end)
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
