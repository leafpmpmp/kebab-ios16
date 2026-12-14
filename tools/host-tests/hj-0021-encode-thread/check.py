#!/usr/bin/env python3
"""kebab hj-0021: static checks of the encoding thread in houji's plug-in, and their mutants.

Usage: python3 -I check.py HOUJI_ROOT

Reads the patched frontend, the bridge and tools/build-metal.py under HOUJI_ROOT, checks the rules below, then applies each
mutant in memory and requires the checks to fail on it. Exit status 0 only if the real files pass and every mutant is caught.
"""
import re
import sys

FE = 'graphics/metal/AdrenoMetal/NativeBridgeMetalFrontend.mm'
RS = 'graphics/metal/AdrenoMetal/bridge/NativeMetalObjects.rs'
BM = 'tools/build-metal.py'

# Runtime calls that belong to an encoder's work, and must run in order on the encoding thread.
ENCODER_CALL = re.compile(r'\b(nmb_(?:encoder|render|compute|blit)_[a-z0-9_]+|nmb_command_buffer_(?:signal_event|wait_event|commit|on_completed|on_scheduled))\s*\(')
NOT_ENCODER = re.compile(r'^nmb_(?:compute_pipeline_|render_pipeline_)|^nmb_encoder_discard$')
# What a body must not read or do: caller state that changes later, early returns, locks.
FORBIDDEN_IN_BODY = [
    ('objc_getAssociatedObject', r'objc_getAssociatedObject'),
    ('the per-buffer counters', r'encodedWork'),
    ('a timing', r'ScopedTimed|\bgTime[A-Z]\w*'),
    ('the resource sets', r'resourceOwners|\bsurfaces\b'),
    ('an early return', r'\breturn\b'),
    ('a lock', r'@synchronized|lock_guard|unique_lock|\.lock\(\)|os_unfair_lock'),
]


def strip_strings(text):
    """The text with string and character literals blanked (same length), so brackets inside them are not counted."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in '"\'':
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == '\\' else 1
            for k in range(i + 1, min(j, n)):
                out[k] = ' '
            i = j + 1
        elif text.startswith('//', i):
            j = text.find('\n', i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = ' '
            i = j
        else:
            i += 1
    return ''.join(out)


def closing(text, start, open_='(', close=')'):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_:
            depth += 1
        elif text[i] == close:
            depth -= 1
            if depth == 0:
                return i
    raise ValueError('unbalanced at %d' % start)


def methods(fe, plain):
    """(name, start, end) of each Objective-C method and C function body in the file."""
    out = []
    for m in re.finditer(r'(?m)^(?:- \([^)]*\)\s*(\w+)[^{\n]*|static [^;\n(]*\b(\w+)\([^;{\n]*\)\s*)\{', plain):
        name = m.group(1) or m.group(2)
        start = m.end() - 1
        out.append((name, start, closing(plain, start, '{', '}')))
    return out


def enclosing(meths, pos):
    best = None
    for name, s, e in meths:
        if s <= pos <= e and (best is None or s > best[1]):
            best = (name, s, e)
    return best


def check(files):
    fe, rs, bm = files[FE], files[RS], files[BM]
    plain = strip_strings(fe)
    problems = []
    meths = methods(fe, plain)

    # The macro, its default and who runs the thread.
    if '#ifndef HOUJI_ENCODE_THREAD\n#define HOUJI_ENCODE_THREAD 0\n#endif' not in fe:
        problems.append('the switch has no default of 0')
    m = re.search(r'#if HOUJI_ENCODE_THREAD\n#define ENCODE\(\.\.\.\) (.*)\n#else\n#define ENCODE\(\.\.\.\) (.*)\n#endif', fe)
    if not m or m.group(1) != 'encode_thread::later(^{__VA_ARGS__;})' or m.group(2) != 'do{__VA_ARGS__;}while(0)':
        problems.append('ENCODE is not the thread with the switch and the call itself without it')
    if 'static const bool on=HOUJI_ENCODE_THREAD && !strcmp(getprogname(),"backboardd");' not in fe:
        problems.append('the thread is not limited to backboardd built with the switch')

    # The bodies.
    bodies = []
    for m in re.finditer(r'\bENCODE\(', plain):
        if plain[max(0, m.start() - 16):m.start()].endswith('#define '):
            continue
        end = closing(plain, m.end() - 1)
        bodies.append((m.end(), end))
    if len(bodies) != 36:
        problems.append('%d ENCODE bodies, not 36' % len(bodies))

    def in_body(pos):
        return any(s <= pos < e for s, e in bodies)

    submit = next((x for x in meths if x[0] == 'submit'), None)
    if not submit:
        problems.append('no -submit')
    # Every encoder-side call is in a body, in -submit, or in an encoder's `make` block; -submit and make() run only from bodies.
    for m in ENCODER_CALL.finditer(plain):
        name = m.group(1)
        if NOT_ENCODER.search(name):
            continue
        pos = m.start()
        line = fe[fe.rfind('\n', 0, pos) + 1:fe.find('\n', pos)]
        if in_body(pos):
            continue
        if submit and submit[1] <= pos <= submit[2] and name.startswith('nmb_command_buffer_'):
            continue
        if re.search(r'make:\^\{return ' + name + r'\(', line):
            continue
        if name == 'nmb_encoder_set_bytes' and 'if(!encode_thread::on())' in line:
            continue
        problems.append('%s outside a body (line %d)' % (name, fe.count('\n', 0, pos) + 1))
    for m in re.finditer(r'\[self submit\]', plain):
        if not in_body(m.start()):
            problems.append('-submit called outside a body')
    for m in re.finditer(r'\bmake\(\)', plain):
        if not in_body(m.start()):
            problems.append('make() called outside a body')
    if len(re.findall(r'\[self submit\]', plain)) != 1:
        problems.append('-submit is not called exactly once')

    # What the bodies read and do.
    for s, e in bodies:
        body = plain[s:e]
        for what, pattern in FORBIDDEN_IN_BODY:
            if re.search(pattern, body):
                problems.append('a body reads or does %s (line %d)' % (what, fe.count('\n', 0, s) + 1))
    # No method with a body declares a C array (a block cannot take one by value; std::array it is).
    for name, s, e in meths:
        if any(s <= b < e for b, _ in bodies) and re.search(r'\b\w+\s*\[\d+\]\s*=\s*\{', plain[s:e]):
            problems.append('%s declares a C array beside a body' % name)
    # Encoder handles are read only in bodies (and dealloc, and setBytes' path without the thread).
    for impl in re.finditer(r'(?ms)^@implementation (NBEncoder|NBComputeEncoder|NBRenderEncoder|NBBlitEncoder)\n(.*?)^@end', plain):
        base = impl.start(2)
        for m in re.finditer(r'(?<![\w>])_handle\b|self\.handle\b|self->_handle\b', impl.group(2)):
            pos = base + m.start()
            meth = enclosing(meths, pos)
            line = fe[fe.rfind('\n', 0, pos) + 1:fe.find('\n', pos)]
            if in_body(pos) or (meth and meth[0] == 'dealloc') or 'if(!encode_thread::on())' in line:
                continue
            problems.append('%s reads the encoder handle outside a body (line %d)' % (impl.group(1), fe.count('\n', 0, pos) + 1))
    # setBytes' body passes its own copy, not the caller's pointer.
    bm_ = next((x for x in meths if x[0] == 'bytes'), None)
    if bm_:
        for s, e in bodies:
            if bm_[1] <= s <= bm_[2] and re.search(r'(?<![.\w])bytes\b', plain[s:e]):
                problems.append("setBytes' body reads the caller's bytes")
        if 'NSData *copy=bytes?[NSData dataWithBytes:bytes length:length]:nil;' not in fe:
            problems.append("setBytes does not copy the caller's bytes")
    # raster's values are read on the caller.
    r = next((x for x in meths if x[0] == 'raster'), None)
    if not r or 'const uint64_t c=cull.unsignedLongLongValue,w=winding.unsignedLongLongValue,f=fill.unsignedLongLongValue;' not in fe[r[1]:r[2]]:
        problems.append("raster's values are not read on the caller")

    # Waits before every read-back of a command buffer's runtime state.
    def body_of(name):
        x = [m for m in meths if m[0] == name]
        return fe[x[0][1]:x[0][2]] if len(x) == 1 else ''
    for name, wait, call in (('waitUntilCompleted', 'encode_thread::wait(^bool{return self.submitted;});', 'nmb_command_buffer_wait('),
                             ('waitUntilScheduled', 'encode_thread::wait(^bool{return self.submitted;});', 'nmb_command_buffer_wait_scheduled('),
                             ('waitForResource', 'encode_thread::wait(nil);', 'nmb_command_buffer_uses_')):
        b = body_of(name)
        if wait not in b or call not in b or b.index(wait) > b.index(call):
            problems.append('%s does not wait before %s' % (name, call))
    for call, allowed in (('nmb_command_buffer_wait(', {'waitUntilCompleted'}),
                          ('nmb_command_buffer_wait_scheduled(', {'waitUntilScheduled'}),
                          ('nmb_command_buffer_uses_', {'waitForResource'}),
                          ('nmb_command_buffer_status(', {'status'}),
                          ('nmb_command_buffer_error(', {'error'}),
                          ('nmb_command_buffer_gpu_time(', {'GPUStartTime', 'GPUEndTime', 'completed'})):
        for m in re.finditer(re.escape(call), plain):
            meth = enclosing(meths, m.start())
            if not meth or meth[0] not in allowed:
                problems.append('%s read in %s' % (call, meth[0] if meth else 'no function'))
    st = body_of('status')
    if 'if(self.committed && !self.submitted)return MTLCommandBufferStatusCommitted;' not in st or \
            st.index('!self.submitted') > st.index('nmb_command_buffer_status('):
        problems.append('status answers the runtime before the submission ran')
    er = body_of('error')
    if 'if(!self.submitted)return nil;' not in er or er.index('!self.submitted') > er.index('nmb_command_buffer_error('):
        problems.append('error answers the runtime before the submission ran')
    for name, end in (('GPUStartTime', 'false'), ('GPUEndTime', 'true')):
        if 'return self.submitted?nmb_command_buffer_gpu_time(_handle,%s):0;' % end not in body_of(name):
            problems.append('%s reads the runtime before the submission ran' % name)
    sb = fe[submit[1]:submit[2]] if submit else ''
    if sb.count('self.submitted=YES') != 2 or 'nmb_command_buffer_commit(_handle)){self.submitted=YES;return;}' not in sb or \
            'self.failedLocally=YES;gCommitFailures++;\n self.submitted=YES;' not in sb:
        problems.append('-submit does not mark both of its ends submitted')
    if fe.count('self.submitted=YES') != 2:
        problems.append('submitted is set outside -submit')

    # Hand-overs after an encoder's end and after a commit.
    ee = body_of('endEncoding')
    if not re.search(r'else \[self check:nmb_encoder_end\(handle\) what:"endEncoding"\]\);\n encode_thread::handOver\(encode_thread::End\);\n$', ee):
        problems.append("endEncoding does not hand its batch over")
    if not re.search(r' ENCODE\(\[self submit\]\);\n encode_thread::handOver\(encode_thread::Commit\);\n$', body_of('commit')):
        problems.append('commit does not hand its batch over')

    # The rows.
    rows = re.search(r'(?s) if\(encode_thread::enabled\(\)\) \{\n  const auto &e=encode_thread::gCounts;\n(.*?)\n \} else row\("ET off"\);\n', fe)
    if not rows:
        problems.append('no ET/EW rows')
    else:
        block = rows.group(1)
        fields = re.findall(r'e\.(\w+)\.load\(\)', block)
        counts = re.search(r'(?s)struct Counts \{\n(.*?)\n\};', fe).group(1)
        declared = re.findall(r'(\w+)\{0\}', counts)
        if sorted(fields) != sorted(declared) or len(fields) != len(set(fields)):
            problems.append('the rows do not read each count once: %s' % fields)
        for fmt, args in re.findall(r'row\("([^"]*)",(.*?)\);', block, re.S):
            spec = re.findall(r'%llu|%d', fmt)
            nargs = len(re.findall(r'e\.\w+\.load\(\)', args))
            if len(spec) != nargs:
                problems.append('row %s: %d formats for %d values' % (fmt[:2], len(spec), nargs))
            width = len(fmt.replace('%llu', '9' * 9).replace('%d', '9' * 3))
            if width > 90:
                problems.append('row %s is %d characters' % (fmt[:2], width))
        if [f[:2] for f in re.findall(r'row\("([^"]*)"', block)] != ['ET', 'EW']:
            problems.append('the rows are not ET then EW')
        at = fe.find(' if(encode_thread::enabled()) {\n  const auto &e')
        if not (fe.find('row("DN ') < at < fe.find('#if HOUJI_GPU_CPU_PROFILE\n // hj-0019')):
            problems.append('the rows are not after DN and before the sampler')

    # No call outside backboardd's syscall list (run 164: CLOCK_THREAD_CPUTIME_ID is thread_selfusage, Unix syscall 482, and the sandbox
    # killed backboardd at the encoding thread's first batch). The thread's CPU time is read with thread_info, as NBCost reads it.
    for banned in ('CLOCK_THREAD_CPUTIME_ID', 'CLOCK_PROCESS_CPUTIME_ID', 'thread_selfusage'):
        if re.search(r'\b%s\b' % banned, plain):
            problems.append('the frontend uses %s, which backboardd\'s sandbox refuses' % banned)
    cc = body_of('cpuClockUs')
    if 'thread_info(self,THREAD_BASIC_INFO,' not in cc:
        problems.append("the thread's CPU time is not read with thread_info")

    # The bridge's check and the build option.
    for need in ('send::<NmbEncoder>();', 'send_sync::<NmbCommandBuffer>();', 'send_sync::<CommandQueue>();', 'send_sync::<NmbDevice>();'):
        if need not in rs:
            problems.append('the bridge does not assert %s' % need)
    for need in ("parser.add_argument('--encode-thread', action='store_true',",
                 "'-DHOUJI_ENCODE_THREAD=' + str(int(args.encode_thread)),",
                 "if args.encode_thread and args.gpu_cpu_profile:",
                 "encode_thread=args.encode_thread,"):
        if need not in bm:
            problems.append('build-metal.py lacks %s' % need)
    return problems


def mutate(files, path, old, new, count=1):
    t = files[path]
    assert t.count(old) >= 1, (path, old[:80])
    out = dict(files)
    out[path] = t.replace(old, new, count)
    return out


MUTANTS = [
    ('no wait in waitUntilScheduled', FE, ' encode_thread::wait(^bool{return self.submitted;});   // kebab hj-0021: its submission has run\n bool scheduledOK', ' bool scheduledOK'),
    ('no wait in waitUntilCompleted', FE, ' encode_thread::wait(^bool{return self.submitted;});   // kebab hj-0021: its submission has run\n if(!self.failedLocally)nmb_command_buffer_wait(', ' if(!self.failedLocally)nmb_command_buffer_wait('),
    ('no wait in waitForResource', FE, ' encode_thread::wait(nil);', ''),
    ('a draw outside a body', FE, ' ENCODE([self check:nmb_render_draw(self.handle,t,(uint32_t)s,(uint32_t)n,(uint32_t)i,(uint32_t)b) what:"drawPrimitives"]);',
     ' [self check:nmb_render_draw(self.handle,t,(uint32_t)s,(uint32_t)n,(uint32_t)i,(uint32_t)b) what:"drawPrimitives"];'),
    ('status before the submission', FE, ' if(self.committed && !self.submitted)return MTLCommandBufferStatusCommitted;', ''),
    ('error before the submission', FE, ' if(!self.submitted)return nil;   // kebab hj-0021\n', ''),
    ('GPU time before the submission', FE, 'return self.submitted?nmb_command_buffer_gpu_time(_handle,false):0;', 'return nmb_command_buffer_gpu_time(_handle,false);'),
    ('a failed submission never marked', FE, 'self.failedLocally=YES;gCommitFailures++;\n self.submitted=YES;', 'self.failedLocally=YES;gCommitFailures++;'),
    ("no hand-over at an encoder's end", FE, ' encode_thread::handOver(encode_thread::End);\n', ''),
    ('no hand-over at a commit', FE, ' encode_thread::handOver(encode_thread::Commit);\n', ''),
    ('raster reads its state late', FE, ' ENCODE([self check:nmb_render_set_raster(self.handle,c,w,f) what:"raster state"]);',
     ' ENCODE([self check:nmb_render_set_raster(self.handle,c,w,((NSNumber *)objc_getAssociatedObject(self,"fill")).unsignedLongLongValue) what:"raster state"]);'),
    ('a C array beside a body', FE, ' const std::array<double,6> values={v.originX,v.originY,v.width,v.height,v.znear,v.zfar};',
     ' const double values[6]={v.originX,v.originY,v.width,v.height,v.znear,v.zfar};'),
    ("setBytes passes the caller's pointer", FE, 'copy?(copy.length?copy.bytes:""):nullptr', 'bytes'),
    ('a lock in a body', FE, ' ENCODE(NmbEvent *handle=[(NBEvent *)event handle];', ' ENCODE(@synchronized(self){} NmbEvent *handle=[(NBEvent *)event handle];'),
    ('the thread without the switch', FE, '#else\n#define ENCODE(...) do{__VA_ARGS__;}while(0)', '#else\n#define ENCODE(...) encode_thread::later(^{__VA_ARGS__;})'),
    ('a count read twice', FE, '(unsigned long long)(e.wallUs.load()/1000)', '(unsigned long long)(e.cpuUs.load()/1000)'),
    ('a row too wide', FE, 'row("EW dn%llu dr%llu', 'row("EW drains_begun%llu dr%llu'),
    ('an early return in a body', FE, '        if(!handle)[self->_commandBuffer refuse:@"endEncoding twice"];\n        else [self check',
     '        if(!handle){[self->_commandBuffer refuse:@"endEncoding twice"];return;}\n        [self check'),
    ('the thread in every process', FE, 'HOUJI_ENCODE_THREAD && !strcmp(getprogname(),"backboardd")', 'HOUJI_ENCODE_THREAD'),
    ('a per-buffer counter in a body', FE, ' gDraws++;self.commandBuffer->encodedWork.draws++;\n ENCODE([self check:nmb_render_draw(',
     ' gDraws++;\n ENCODE(self.commandBuffer->encodedWork.draws++;[self check:nmb_render_draw('),
    ("an encoder's handle read outside a body", FE, ' gBarrierRender++;\n', ' gBarrierRender++;if(!self.handle)return;\n'),
    ('-submit called outside a body', FE, ' ENCODE([self submit]);', ' [self submit];'),
    ('a draw outside a body, as many bodies', FE,
     ' ENCODE([self check:nmb_render_draw(self.handle,t,(uint32_t)s,(uint32_t)n,(uint32_t)i,(uint32_t)b) what:"drawPrimitives"]);',
     ' ENCODE((void)0);[self check:nmb_render_draw(self.handle,t,(uint32_t)s,(uint32_t)n,(uint32_t)i,(uint32_t)b) what:"drawPrimitives"];'),
    ('-submit outside a body, as many bodies', FE, ' ENCODE([self submit]);', ' ENCODE((void)0);[self submit];'),
    ('the CPU time by the thread clock', FE, 'cpu=cpuClockUs(self),calls', 'cpu=clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)/1000,calls'),
    ('the CPU time by thread_selfusage', FE, ' const uint64_t cpuEnd=cpuClockUs(self);', ' extern "C" uint64_t thread_selfusage(void);const uint64_t cpuEnd=thread_selfusage()/1000;'),
    ('the CPU time not by thread_info', FE, 'if(thread_info(self,THREAD_BASIC_INFO,(thread_info_t)&t,&n)!=KERN_SUCCESS)return 0;', 'if(self)return 0;'),
    ('no bridge check', RS, '    send::<NmbEncoder>();\n', ''),
    ('no define from the build', BM, "              '-DHOUJI_ENCODE_THREAD=' + str(int(args.encode_thread)),\n", ''),
]


def main():
    root = sys.argv[1]
    files = {p: open('%s/%s' % (root, p)).read() for p in (FE, RS, BM)}
    problems = check(files)
    if problems:
        print('FAIL on the real files:')
        for p in problems:
            print('  ' + p)
        return 1
    bodies = len([m for m in re.finditer(r'\bENCODE\(', strip_strings(files[FE]))]) - 2
    print('PASS: real files (%d ENCODE bodies)' % bodies)
    missed = 0
    for name, path, old, new in MUTANTS:
        got = check(mutate(files, path, old, new))
        print('  mutant %-40s %s' % (name, 'caught: ' + got[0][:70] if got else 'MISSED'))
        missed += not got
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
