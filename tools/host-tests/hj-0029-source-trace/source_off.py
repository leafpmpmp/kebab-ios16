"""kebab hj-0029: the plug-in's frontend as it is built without --gpu-source-trace.

The static checks of hj-0026, hj-0027 and hj-0028 read the frontend's text for their own switches. hj-0029's hooks sit inside
their blocks (it cannot be built without them: its #error), so those checks read the frontend with the source trace's blocks
resolved off: what they checked is still there, word for word, in a build without it. hj-0029's own check.py reads it whole.
"""
import re

SWITCH = 'HOUJI_GPU_SOURCE_TRACE'


def source_off(text):
    """`text` with each `#if HOUJI_GPU_SOURCE_TRACE` block (alone, or the first term of an `&&`) resolved as the switch off:
    its lines and directives dropped, an `#else`'s lines kept, an `#elif` turned into the `#if` it then is. Any other use of
    the switch in a directive, but its `#ifndef`/`#define` default, is refused (ValueError)."""
    out, stack = [], []   # each open #if: 'other', 'skip' (the switch's on part), 'else' (its #else, kept), 'elif' (kept as #if), 'nested'
    for line in text.splitlines(keepends=True):
        d = re.match(r'#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)', line)
        skipping = any(x in ('skip', 'nested') for x in stack)
        if not d:
            if not skipping:
                out.append(line)
            continue
        kind, rest = d.groups()
        if kind in ('if', 'ifdef', 'ifndef'):
            if skipping:
                stack.append('nested')
            elif kind == 'if' and re.match(r'\s+%s\s*(&&.*)?$' % SWITCH, rest.rstrip('\n')):
                stack.append('skip')
            elif SWITCH in rest and not (kind == 'ifndef' and rest.strip() == SWITCH):
                raise ValueError('a directive this cannot resolve: ' + line.strip())
            else:
                stack.append('other')
                out.append(line)
            continue
        if not stack:
            raise ValueError('an unmatched ' + line.strip())
        top = stack[-1]
        if kind == 'endif':
            stack.pop()
            if top in ('other', 'elif'):
                out.append(line)
        elif kind == 'else':
            if top == 'skip':
                stack[-1] = 'else'
            elif top in ('other', 'elif'):
                out.append(line)
            elif top == 'else':
                raise ValueError('a second #else')
        else:   # elif
            if SWITCH in rest:
                raise ValueError('a directive this cannot resolve: ' + line.strip())
            if top == 'skip':
                stack[-1] = 'elif'
                out.append('#if' + rest + ('' if rest.endswith('\n') else '\n'))
            elif top in ('other', 'elif'):
                out.append(line)
            elif top == 'else':
                raise ValueError('an #elif after #else')
    if stack:
        raise ValueError('an unclosed #if')
    return ''.join(out)


if __name__ == '__main__':
    # Its own cases.
    cases = [
        ('a\n#if HOUJI_GPU_SOURCE_TRACE\nb\n#endif\nc\n', 'a\nc\n'),
        ('#if HOUJI_GPU_SOURCE_TRACE\nb\n#else\nc\n#endif\n', 'c\n'),
        ('#if HOUJI_GPU_SOURCE_TRACE\nb\n#elif HOUJI_GPU_FRAME_TRACE\nc\n#else\nd\n#endif\n', '#if HOUJI_GPU_FRAME_TRACE\nc\n#else\nd\n#endif\n'),
        ('#if HOUJI_GPU_SOURCE_TRACE && !(X)\n#error "y"\n#endif\nz\n', 'z\n'),
        ('#if X\na\n#if HOUJI_GPU_SOURCE_TRACE\n#if Y\nb\n#endif\n#endif\nc\n#else\nd\n#endif\n', '#if X\na\nc\n#else\nd\n#endif\n'),
        ('#ifndef HOUJI_GPU_SOURCE_TRACE\n#define HOUJI_GPU_SOURCE_TRACE 0\n#endif\n', '#ifndef HOUJI_GPU_SOURCE_TRACE\n#define HOUJI_GPU_SOURCE_TRACE 0\n#endif\n'),
        ('#if HOUJI_GPU_SOURCE_TRACE\nb\n#else\n#if HOUJI_GPU_FRAME_TRACE\nc\n#endif\n#endif\n', '#if HOUJI_GPU_FRAME_TRACE\nc\n#endif\n'),
    ]
    bad = ['#if !HOUJI_GPU_SOURCE_TRACE\n#endif\n', '#if HOUJI_GPU_SOURCE_TRACE || X\n#endif\n', '#if X\n#elif HOUJI_GPU_SOURCE_TRACE\n#endif\n',
           '#if HOUJI_GPU_SOURCE_TRACE\n', '#endif\n']
    failed = 0
    for text, want in cases:
        got = source_off(text)
        if got != want:
            failed += 1
            print('FAIL %r -> %r, not %r' % (text, got, want))
    for text in bad:
        try:
            source_off(text)
            failed += 1
            print('FAIL accepted %r' % text)
        except ValueError:
            pass
    print('source_off: %d of %d cases %s' % (len(cases) + len(bad) - failed, len(cases) + len(bad), 'passed' if not failed else 'FAILED'))
    raise SystemExit(1 if failed else 0)
