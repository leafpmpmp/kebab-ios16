#!/usr/bin/env python3
"""kebab hj-0029: static checks of the source trace's wiring through houji's plug-in, and their mutants.

Usage: python3 -I check.py HOUJI_TREE

What the ring, region and frame-trace tests cannot see: the build switch is off by default, needs the frame trace, the ASTC
trace and the ASTC check, and reaches the compiler; every use of the source trace in the frontend is compiled out without
it; only backboardd traces, once its journal is open, and the ring is made there alone; the frame trace starts with the
watched settings in its place; a render into the watched size marks itself before the trace is asked whether the pass is
due; each encoder enters the ring when it is made, each bound texture and blit copy after its checks and before it is
encoded; an ASTC texture's Q line and dump come after its check, before its maker gets it, with that check's verdict; the
S lines come after the texture is made; the bridge exports what the header declares; the build record states what the
header and the trace do. Exit status 0 only if the real files pass and every mutant is caught.
"""
import re
import sys

A = 'graphics/metal/AdrenoMetal/'
FILES = {
    'frontend': A + 'NativeBridgeMetalFrontend.mm',
    'source': A + 'NativeSourceTrace.h',
    'header': A + 'bridge/NativeMetalObjects.h',
    'objects': A + 'bridge/NativeMetalObjects.rs',
    'trace': A + 'bridge/NativeFrameTrace.rs',
    'build': 'tools/build-metal.py',
}
USES = re.compile(r'source_hook::|source_trace::|sourceSeq\b|nmb_frame_trace_force\b|nmb_frame_trace_start_watched\b|NativeSourceTrace\.h')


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
    """Spans where HOUJI_GPU_SOURCE_TRACE is on: each `#if HOUJI_GPU_SOURCE_TRACE` to its own #else, #elif or #endif, nesting
    followed. None if a block is unclosed."""
    spans, stack = [], []
    for x in re.finditer(r'^#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)$', m, re.M):
        kind, rest = x.groups()
        if kind in ('if', 'ifdef', 'ifndef'):
            stack.append([kind == 'if' and rest.strip() == 'HOUJI_GPU_SOURCE_TRACE', x.end()])
        elif not stack:
            return None
        elif kind in ('elif', 'else', 'endif'):
            if stack[-1][0]:
                spans.append((stack[-1][1], x.start()))
                stack[-1][0] = False
            if kind == 'endif':
                stack.pop()
    return None if stack else spans


def inside(spans, at):
    return any(a <= at < b for a, b in spans)


def check(t):
    p = []
    m, src, h, ob, tr, bl = (t[k] for k in ('frontend', 'source', 'header', 'objects', 'trace', 'build'))
    # The switch.
    if '#ifndef HOUJI_GPU_SOURCE_TRACE\n#define HOUJI_GPU_SOURCE_TRACE 0\n#endif\n' not in m:
        p.append('the switch is not off by default')
    if ('#if HOUJI_GPU_SOURCE_TRACE && !(HOUJI_GPU_FRAME_TRACE && HOUJI_GPU_ASTC_TRACE && HOUJI_GPU_ASTC_CHECK)\n#error ' not in m):
        p.append('the switch does not need the frame trace, the ASTC trace and the ASTC check')
    spans = switched(m)
    if spans is None:
        p.append('a block is unclosed')
        return p
    for x in USES.finditer(m):
        line = m[m.rfind('\n', 0, x.start()) + 1:m.find('\n', x.start())]
        if not line.lstrip().startswith('//') and not inside(spans, x.start()):
            p.append('the frontend uses the source trace outside the switch: ' + line.strip()[:60])
            break
    # Backboardd alone, with a journal; the ring made there alone.
    ns = m[m.find('namespace source_hook {'):]
    ns = ns[:ns.find('\n}\n#endif')]
    if (' static const bool gBackboardd=!strcmp(getprogname(),"backboardd");' not in '\n ' + ns.replace('\nstatic', '\n static')
            or 'static bool on() {return gBackboardd && !gJournalPath.empty();}' not in ns):
        p.append('the source trace is not backboardd\'s alone, with its journal open')
    if 'static source_trace::Ring &ring() {static source_trace::Ring *r=new source_trace::Ring();return *r;}' not in ns \
            or re.search(r'^static source_trace::Ring g', ns, re.M):
        p.append('the ring is not made on first use')
    for fn in ('static uint64_t begin(', 'static void dump(', 'static uint32_t q(', 'static void qf(', 'static void s(', 'static bool watchedPass('):
        body = function(ns, fn)
        if not re.search(r'\n if\(!on\(\)(\s*\|\|[^)]*)?\)return\b', body):
            p.append('%s does not stop outside backboardd first' % fn.split('(')[0].split()[-1])
    if 'row("SQ ' not in m or not re.search(r'\n if\(source_hook::on\(\)\)\n  row\("SQ ', m):
        p.append('the SQ row is missing or not backboardd\'s alone')
    # The start: the watched settings in place of the phone's, after the journal opens.
    opened = function(m, 'extern "C" id native_bridge_metal_open(')
    base = m.find('extern "C" id native_bridge_metal_open(')
    journal_at = opened.find('gJournalBegan=nowUs();}')
    watched_start = opened.find('  gFrameTrace=nmb_frame_trace_start_watched(gDevice,traceWrite);\n')
    phone_start = opened.find(' if(cache && !strcmp(getprogname(),"backboardd"))gFrameTrace=nmb_frame_trace_start(gDevice,traceWrite);\n')
    if watched_start < 0 or not inside(spans, base + watched_start) or ' if(cache && !strcmp(getprogname(),"backboardd")) {\n  gFrameTrace=nmb_frame_trace_start_watched(' not in opened:
        p.append('the frame trace is not started with the watched settings in backboardd')
    elif journal_at < 0 or watched_start < journal_at:
        p.append('the watched trace starts before the journal opens')
    if phone_start < 0 or inside(spans, base + phone_start) or '#else\n#if HOUJI_GPU_FRAME_TRACE\n // kebab hj-0026:' not in opened:
        p.append("the phone's frame trace is not the build's without the source trace")
    # The render pass: marked before the trace is asked; the ring after the trace's answer, before the encoder is made.
    rp = method(m, '- (id<MTLRenderCommandEncoder>)renderCommandEncoderWithDescriptor:')
    mark = rp.find(' const bool watched=source_hook::watchedPass(d);\n if(gFrameTrace && watched)nmb_frame_trace_force();\n')
    due = rp.find(' if(gFrameTrace && nmb_frame_trace_due()) {\n')
    asked = rp.find('  tracePass=nmb_frame_trace_pass(')
    entered = rp.find(" encoder.sourceSeq=source_hook::begin('R',self.globalTraceObjectID,d,tracePass!=0,watched);\n")
    made = rp.find(' return [self encoder:encoder make:^{if(tracePass)')
    if mark < 0 or due < 0 or mark > due:
        p.append('a watched pass is not marked before the trace is asked whether it is due')
    if entered < 0 or not (asked < entered < made) or asked < 0:
        p.append('a render pass does not enter the ring after the trace\'s answer and before it is made')
    wp = function(ns, 'static bool watchedPass(')
    if 'if(t && source_trace::watched(t.width,t.height)){gWatched++;return true;}' not in wp or 'for(unsigned i=0;i<8;i++)' not in wp:
        p.append('a watched pass is not one with any colour attachment of the watched size')
    for head, kind in (('- (id<MTLComputeCommandEncoder>)computeCommandEncoder {', 'C'), ('- (id<MTLBlitCommandEncoder>)blitCommandEncoder {', 'B')):
        body = method(m, head)
        at, ret = body.find(" encoder.sourceSeq=source_hook::begin('%s',self.globalTraceObjectID,nil,false,false);\n" % kind), body.find(' return [self encoder:encoder make:')
        if at < 0 or ret < 0 or at > ret:
            p.append('a %s encoder does not enter the ring before it is made' % kind)
    # Bound textures and blit copies: after the call's checks, before it is encoded.
    tx = method(m, '- (void)texture:')
    at = tx.find(' if(texture)source_hook::sampled(_sourceSeq,texture);\n')
    if not (0 <= tx.find('[_commandBuffer refuse:@"foreign texture"];return;}') < at < tx.find('ENCODE(')):
        p.append('a bound texture does not reach the ring after its check, before it is encoded')
    copies = [('- (void)copyFromBuffer:(id<MTLBuffer>)s sourceOffset:(NSUInteger)so toBuffer:', 'if(![self buffers:NB_OBJECTS(s,d) count:2])return;'),
              ('- (void)copyFromTexture:(id<MTLTexture>)s sourceSlice:(NSUInteger)ss sourceLevel:', 'if(![self textures:NB_OBJECTS(s,d) count:2])return;'),
              ('- (void)copyFromBuffer:(id<MTLBuffer>)s sourceOffset:(NSUInteger)o sourceBytesPerRow:',
               'if(![self buffers:NB_OBJECTS(s) count:1] || ![self textures:NB_OBJECTS(d) count:1])return;'),
              ('- (void)copyFromTexture:(id<MTLTexture>)s sourceSlice:(NSUInteger)slice sourceLevel:(NSUInteger)level sourceOrigin:(MTLOrigin)so sourceSize:(MTLSize)z\n               toBuffer:',
               'if(![self textures:NB_OBJECTS(s) count:1] || ![self buffers:NB_OBJECTS(d) count:1])return;')]
    for head, guard in copies:
        body = method(m, head)
        at = body.find(' source_hook::copy(self.sourceSeq,s,d);\n')
        if not (0 <= body.find(guard) < at < body.find('ENCODE(')):
            p.append('a blit copy does not reach the ring after its checks, before it is encoded: ' + head[:50])
            break
    # The ASTC textures: Q and the dump after the check, with its verdict, before the maker gets the texture; the file's path
    # (proc_info, a Unix call not yet seen made in backboardd) last, for the purple and the watched alone.
    body = method(m, '- (id<MTLTexture>)newTextureWithBytesNoCopy:')
    checked = body.find(' if(astcSlot)astc_check::check(astcSlot,handle,layout->format,layout->block,bytes,d);\n')
    q = body.find('  const uint32_t qn=source_hook::q(astcSlot,layout->format,layout->block.width,layout->block.height,bytes,length,purple);\n')
    branch = '  if(purple || source_trace::watched(layout->block.width,layout->block.height)) {\n   source_hook::dump(purple?"purple":"size");\n   source_hook::qf(qn,bytes);\n  }\n }\n'
    dumped = body.find(branch)
    back = body.find(' return (id<MTLTexture>)texture;')
    if checked < 0 or q < 0 or dumped < 0 or not (checked < q < dumped < back):
        p.append('an ASTC texture\'s Q line, dump and file are not in that order after its check, before its maker has it')
    if body.count('source_hook::qf(') != 1 or m.count('source_hook::qf(') != 1:
        p.append('the file is read somewhere else too')
    one_qf = function(ns, 'static void qf(')
    if ' if(!on() || !n)return;\n const std::string f=source_trace::fileText(memory);\n if(!f.empty())journal("QF #"+std::to_string(n)+" "+f);' not in one_qf:
        p.append('the QF line is not the file of a written Q line, into the journal')
    if ' if(layout->compressed) {\n  const bool purple=astcSlot && astcSlot<=256 && astc_check::gPurple[astcSlot];\n' not in body:
        p.append('the Q line is not for ASTC textures alone, or not given the check\'s verdict')
    ck = function(m, 'static void check(uint32_t slot,')
    if ' if(slot && slot<=256)gPurple[slot]=c.classes[0] && c.stored_signature*2>c.classes[0];' not in ck or \
            ck.find('gPurple[slot]=') < ck.find('journal(std::string(head)+" "+summary(c)'):
        p.append('the check\'s verdict is not most void-extent blocks stored with the signature, kept by slot')
    if 'static std::atomic<bool> gPurple[257];' not in m:
        p.append('the verdicts have no room for 256 slots')
    # The S lines: after the texture is made.
    for head, call, before in (('- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d {\n NmbTextureDescriptor descriptor;',
                                ' source_hook::s("new",texture,nullptr,0);', 'texture.descriptor=descriptor;'),
                               ('- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d iosurface:',
                                ' source_hook::s("surface",texture,surface,plane);', 'texture.surface=(IOSurfaceRef)CFRetain(surface);')):
        b = method(m, head)
        if not (0 <= b.find(before) < b.find(call) < b.rfind(' return (id<MTLTexture>)texture;')):
            p.append('an S line is not written after its texture is made: ' + call.strip()[:40])
    # The caps the frontend uses are the header's.
    one_s = function(ns, 'static void s(')
    one_q = function(ns, 'static uint32_t q(')
    if 'if(n>=source_trace::kMaxQLines)return 0;' not in one_q or 'if(n>=source_trace::kMaxSLines)return;' not in one_s:
        p.append('the Q or S lines are not capped')
    if 'journal(std::string(head)+" "+source_trace::regionText(memory)+" "+source_trace::stackText());' not in one_q or \
            'journal(std::string(text)+" "+source_trace::stackText());' not in one_s or not one_q.endswith('\n return n+1;'):
        p.append('the Q or S lines do not carry the region and the stack into the journal, or Q does not give its number')
    # The header: Apple's calls only on Apple's systems; the constants.
    apple = src.find('#if defined(__APPLE__)\n// ---- the region and the stack')
    if apple < 0 or any(src.find(w) < apple for w in ('mach_vm_region_recurse(mach_task_self()', 'proc_regionfilename(getpid()', 'backtrace(frames', 'dladdr(')):
        p.append('the header calls Apple\'s readers outside its Apple part')
    if 'vm_region_recurse_64(' in src:
        p.append('the header uses vm_region_recurse_64, a routine not yet seen in backboardd (NativeMetalPages.rs uses mach_vm_region_recurse)')
    region_text = src[src.find('inline std::string regionText('):src.find('inline std::string fileText(')]
    file_text = src[src.find('inline std::string fileText('):src.find('inline std::string frameText(')]
    if src.count('proc_regionfilename(getpid()') != 1 or 'proc_regionfilename(' not in file_text or 'fileText(' in region_text \
            or '(r.external ? " file=+" : " file=-")' not in region_text:
        p.append('the region\'s text reads the file\'s path, or the path is read elsewhere')
    if not file_text.startswith('inline std::string fileText(const void *p) {\n  if (!region(p).external) return "";\n'):
        p.append('the path is read for memory no file is behind (libproc then answers with the next file\'s)')
    consts = dict(re.findall(r'\b(k\w+) = (\d+)', src))
    want = dict(kWatchedWidth='846', kWatchedHeight='1827', kRingEntries='4096', kSpanUs='5000000', kMaxDumps='32', kMaxLines='40000',
                kMaxQLines='64', kMaxSLines='64', kMaxFrames='32')
    if any(consts.get(k) != v for k, v in want.items()):
        p.append('the header\'s caps are not the plan\'s: %s' % {k: consts.get(k) for k, v in want.items() if consts.get(k) != v})
    start_line = re.search(r'journal\("G start watched (\d+)x(\d+) ring (\d+) span (\d+)ms dumps (\d+) lines (\d+) q (\d+) s (\d+) windows (\d+)"\);', m)
    if not start_line or [int(x) for x in start_line.groups()] != [846, 1827, 4096, 5000, 32, 40000, 64, 64, 16]:
        p.append('the G start line does not state the caps')
    # The bridge and header.
    if '#[unsafe(no_mangle)]\npub extern "C" fn nmb_frame_trace_force() {\n    if let Some(t) = FRAME_TRACE.get() {\n        t.force();\n    }\n}' not in ob:
        p.append('the bridge does not export the mark')
    sw = re.search(r'#\[unsafe\(no_mangle\)\]\npub extern "C" fn nmb_frame_trace_start_watched\(.*?\n\}\n', ob, re.S)
    if not sw or 'frame_trace::FrameTrace::start(device, frame_trace::Settings::SOURCE, ' not in sw.group(0):
        p.append('the watched start does not use the watched settings')
    if 'bool nmb_frame_trace_start_watched(const NmbDevice *, void (*write)(const char *, size_t));\nvoid nmb_frame_trace_force(void);\n' not in h:
        p.append('the header does not declare the watched start and the mark')
    source = re.search(r'pub const SOURCE: Settings = Settings \{ (.*?) \};', tr)
    if not source or source.group(1) != 'start: Duration::ZERO, windows: 0, forced: 16, ..Settings::PHONE':
        p.append('the watched settings are not the phone\'s with no timed window and 16 forced')
    # The build.
    if "'-DHOUJI_GPU_SOURCE_TRACE=' + str(int(args.gpu_source_trace))," not in bl:
        p.append('the build does not pass the switch')
    if 'if args.gpu_source_trace and not (args.gpu_frame_trace and args.gpu_astc_trace and args.gpu_astc_check):' not in bl:
        p.append('the build allows the source trace without the frame trace, the ASTC trace and the check')
    if "report['gpu_frame_trace'].update(start_seconds=0, windows=0, forced_windows=16)" not in bl:
        p.append('the build record does not state the watched settings')
    rec = re.search(r"gpu_source_trace=\(dict\(process='backboardd', watched='(\d+)x(\d+)', q_lines=(\d+), s_lines=(\d+), ring=(\d+), span_ms=(\d+),\n\s*"
                    r"dumps=(\d+), dump_lines=(\d+), forced_windows=(\d+)\)", bl)
    if not rec or [int(x) for x in rec.groups()] != [846, 1827, 64, 64, 4096, 5000, 32, 40000, 16]:
        p.append('the build record does not state the source trace\'s caps')
    return p


MUTANTS = [
    ('on by default', 'frontend', '#define HOUJI_GPU_SOURCE_TRACE 0\n', '#define HOUJI_GPU_SOURCE_TRACE 1\n'),
    ('without the ASTC check', 'frontend', '!(HOUJI_GPU_FRAME_TRACE && HOUJI_GPU_ASTC_TRACE && HOUJI_GPU_ASTC_CHECK)', '!(HOUJI_GPU_FRAME_TRACE && HOUJI_GPU_ASTC_TRACE)'),
    ('a hook outside the switch', 'frontend', '#if HOUJI_GPU_SOURCE_TRACE\n source_hook::s("new",texture,nullptr,0);', '#if 1\n source_hook::s("new",texture,nullptr,0);'),
    ('every process', 'frontend', 'static bool on() {return gBackboardd && !gJournalPath.empty();}', 'static bool on() {return !gJournalPath.empty();}'),
    ('before the journal', 'frontend', 'static bool on() {return gBackboardd && !gJournalPath.empty();}', 'static bool on() {return gBackboardd;}'),
    ('the ring made in every process', 'frontend', 'static source_trace::Ring &ring() {static source_trace::Ring *r=new source_trace::Ring();return *r;}',
     'static source_trace::Ring gRing;\nstatic source_trace::Ring &ring() {return gRing;}'),
    ('a dump in every process', 'frontend', 'static void dump(const char *why) {\n if(!on())return;', 'static void dump(const char *why) {'),
    ('the phone\'s trace with the source trace', 'frontend', '  gFrameTrace=nmb_frame_trace_start_watched(gDevice,traceWrite);\n', '  gFrameTrace=nmb_frame_trace_start(gDevice,traceWrite);\n'),
    ('marked after the trace is asked', 'frontend', None, 'mark-late'),
    ('the ring before the trace\'s answer', 'frontend', None, 'ring-early'),
    ('a watched pass by its first attachment', 'frontend', 'for(unsigned i=0;i<8;i++){\n  id<MTLTexture> t=d.colorAttachments[i].texture;', 'for(unsigned i=0;i<1;i++){\n  id<MTLTexture> t=d.colorAttachments[i].texture;'),
    ('a blit encoder not in the ring', 'frontend', " encoder.sourceSeq=source_hook::begin('B',self.globalTraceObjectID,nil,false,false);\n", ''),
    ('a bound texture before its check', 'frontend', None, 'bind-early'),
    ('a buffer-to-texture copy not in the ring', 'frontend', None, 'copy-missing'),
    ('the Q line before the check', 'frontend', None, 'q-early'),
    ('the Q line for every texture', 'frontend', ' if(layout->compressed) {\n  const bool purple=', ' if(true) {\n  const bool purple='),
    ('the verdict at the slot past the table', 'frontend', 'const bool purple=astcSlot && astcSlot<=256 && astc_check::gPurple[astcSlot];', 'const bool purple=astcSlot && astc_check::gPurple[astcSlot];'),
    ('purple as any signature block', 'frontend', 'gPurple[slot]=c.classes[0] && c.stored_signature*2>c.classes[0];', 'gPurple[slot]=c.stored_signature>0;'),
    ('the S line before its surface', 'frontend', None, 's-early'),
    ('Q lines uncapped', 'frontend', 'if(n>=source_trace::kMaxQLines)return 0;', 'if(false)return 0;'),
    ('the file before the dump', 'frontend', '   source_hook::dump(purple?"purple":"size");\n   source_hook::qf(qn,bytes);\n',
     '   source_hook::qf(qn,bytes);\n   source_hook::dump(purple?"purple":"size");\n'),
    ('the file for every texture', 'frontend', '   source_hook::dump(purple?"purple":"size");\n   source_hook::qf(qn,bytes);\n  }\n',
     '   source_hook::dump(purple?"purple":"size");\n  }\n  source_hook::qf(qn,bytes);\n'),
    ('the file in every process', 'frontend', ' if(!on() || !n)return;\n const std::string f=', ' if(!n)return;\n const std::string f='),
    ('the file with the Q line', 'source', '  return std::string(text) + (r.external ? " file=+" : " file=-");',
     '  return std::string(text) + (r.external ? " " + fileText(p) : std::string(" file=-"));'),
    ('the file for anonymous memory', 'source', '  if (!region(p).external) return "";\n', ''),
    ('the vm_map routine', 'source', 'if (mach_vm_region_recurse(mach_task_self(), &at,', 'if (vm_region_recurse_64(mach_task_self(), (vm_address_t *)&at,'),
    ('Q lines without the stack', 'frontend', '+" "+source_trace::regionText(memory)+" "+source_trace::stackText());', '+" "+source_trace::regionText(memory));'),
    ('the SQ row in every process', 'frontend', ' if(source_hook::on())\n  row("SQ ', ' \n  row("SQ '),
    ('another watched size', 'source', 'kWatchedWidth = 846, kWatchedHeight = 1827', 'kWatchedWidth = 846, kWatchedHeight = 1828'),
    ('a longer span', 'source', 'kSpanUs = 5000000', 'kSpanUs = 50000000'),
    ('Apple\'s calls on every system', 'source', '#if defined(__APPLE__)\n// ---- the region and the stack', '#if 1\n// ---- the region and the stack'),
    ('the mark not exported', 'objects', '#[unsafe(no_mangle)]\npub extern "C" fn nmb_frame_trace_force() {', 'pub extern "C" fn nmb_frame_trace_force() {'),
    ('the watched start with the phone\'s settings', 'objects', 'frame_trace::FrameTrace::start(device, frame_trace::Settings::SOURCE, ', 'frame_trace::FrameTrace::start(device, frame_trace::Settings::PHONE, '),
    ('the mark undeclared', 'header', 'void nmb_frame_trace_force(void);\n', ''),
    ('timed windows in the watched settings', 'trace', 'start: Duration::ZERO, windows: 0, forced: 16, ..Settings::PHONE', 'start: Duration::ZERO, forced: 16, ..Settings::PHONE'),
    ('the switch not passed', 'build', "'-DHOUJI_GPU_SOURCE_TRACE=' + str(int(args.gpu_source_trace)),", "'-DHOUJI_GPU_SOURCE_TRACE=0',"),
    ('the source trace without the check', 'build', 'if args.gpu_source_trace and not (args.gpu_frame_trace and args.gpu_astc_trace and args.gpu_astc_check):',
     'if args.gpu_source_trace and not (args.gpu_frame_trace and args.gpu_astc_trace):'),
    ('the record unlike the caps', 'build', 'dumps=32, dump_lines=40000, forced_windows=16)', 'dumps=32, dump_lines=4000, forced_windows=16)'),
    ('the record without the watched settings', 'build', "report['gpu_frame_trace'].update(start_seconds=0, windows=0, forced_windows=16)", "report['gpu_frame_trace'].update(forced_windows=16)"),
]


def special(u, how):
    m = u['frontend']
    if how == 'mark-late':
        mark = ' const bool watched=source_hook::watchedPass(d);\n if(gFrameTrace && watched)nmb_frame_trace_force();\n'
        due = ' uint64_t tracePass=0;\n if(gFrameTrace && nmb_frame_trace_due()) {\n'
        assert m.count(mark) == 1 and m.count(due) == 1
        m = m.replace(mark, ' const bool watched=source_hook::watchedPass(d);\n').replace(
            due, ' uint64_t tracePass=0;\n if(gFrameTrace && nmb_frame_trace_due()) {\n#if HOUJI_GPU_SOURCE_TRACE\n if(gFrameTrace && watched)nmb_frame_trace_force();\n#endif\n')
    elif how == 'ring-early':
        entry = "#if HOUJI_GPU_SOURCE_TRACE\n encoder.sourceSeq=source_hook::begin('R',self.globalTraceObjectID,d,tracePass!=0,watched);\n#endif\n"
        mark = ' if(gFrameTrace && watched)nmb_frame_trace_force();\n'
        assert m.count(entry) == 1 and m.count(mark) == 1
        m = m.replace(entry, '').replace(mark, mark + " uint64_t early=source_hook::begin('R',self.globalTraceObjectID,d,false,watched);\n")
        m = m.replace(' NBRenderEncoder *encoder=[NBRenderEncoder new];encoder.tracePass=tracePass;\n',
                      ' NBRenderEncoder *encoder=[NBRenderEncoder new];encoder.tracePass=tracePass;\n#if HOUJI_GPU_SOURCE_TRACE\n encoder.sourceSeq=early;\n#endif\n')
    elif how == 'bind-early':
        hook = '#if HOUJI_GPU_SOURCE_TRACE\n if(texture)source_hook::sampled(_sourceSeq,texture);\n#endif\n'
        refuse = ' if(texture && ![(id)texture isKindOfClass:[NBTexture class]]){[_commandBuffer refuse:@"foreign texture"];return;}\n'
        assert m.count(hook) == 1 and m.count(refuse) == 1
        m = m.replace(hook, '').replace(refuse, hook + refuse)
    elif how == 'copy-missing':
        old = (' if(![self buffers:NB_OBJECTS(s) count:1] || ![self textures:NB_OBJECTS(d) count:1])return;\n'
               '#if HOUJI_GPU_SOURCE_TRACE\n source_hook::copy(self.sourceSeq,s,d);\n#endif\n')
        assert m.count(old) == 1
        m = m.replace(old, ' if(![self buffers:NB_OBJECTS(s) count:1] || ![self textures:NB_OBJECTS(d) count:1])return;\n')
    elif how == 'q-early':
        block = m[m.find('#if HOUJI_GPU_SOURCE_TRACE\n // kebab hj-0029: where its bytes are'):]
        block = block[:block.find('#endif\n') + 7]
        check = '#if HOUJI_GPU_ASTC_CHECK\n // kebab hj-0028: checked here'
        assert m.count(block) == 1 and m.count(check) == 1
        m = m.replace(block, '').replace(check, block + check)
    elif how == 's-early':
        call = '#if HOUJI_GPU_SOURCE_TRACE\n source_hook::s("surface",texture,surface,plane);   // kebab hj-0029\n#endif\n'
        made = ' texture.surface=(IOSurfaceRef)CFRetain(surface);[texture countUse];\n'
        assert m.count(call) == 1 and m.count(made) == 1
        m = m.replace(call, '').replace(made, call + made)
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
