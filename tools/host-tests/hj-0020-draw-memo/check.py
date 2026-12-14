#!/usr/bin/env python3
"""kebab hj-0020 host check (local-changes/hj-0020-plugin-draw-memo.patch): the draw memo's 14 words agree end to end.

  - the header's NMB_DRAW_MEMO and its declaration, the words the bridge slices, and the fields it fills, in the planned order;
  - each field is a public u64 of the runtime's WorkCounts, filled by Device::work_counts;
  - the DM and DN rows read every word once, in order, one value per field, each row within the table's 90 characters with
    9-digit values; the rows come after TF and before the sampler's and the commit rows, under a device and a filled memo.
Then mutants of the patched text, each of which the check must refuse.
usage: check.py ADRENO_METAL_DIR WORK_COUNTS_RS   (graphics/metal/AdrenoMetal of houji's worktree; the runtime's work_counts.rs)
"""
import re
import sys

FIELDS = ['draw_shapes_made', 'draw_shapes_found', 'draw_shapes_reused', 'draws_settled', 'graphics_pipelines_looked_up',
          'stage_tables_read', 'stage_tables_read_in_part', 'argument_samplers_taken', 'bind_views_worked_out', 'no_copy_lies_read',
          'argument_tables_retained', 'commands_noted_as_before', 'draw_states_recorded', 'set_zero_writes_pushed']
CUT = 90


def check(h, r, m, wc):
    words = int(re.search(r'enum \{ NMB_DRAW_MEMO = (\d+) \};', h).group(1))
    assert 'bool nmb_device_draw_memo(const NmbDevice *, uint64_t out[NMB_DRAW_MEMO]);' in h, 'the declaration'
    f = re.search(r'pub extern "C" fn nmb_device_draw_memo\(.*?\n\}\n', r, re.S).group(0)
    sliced = int(re.search(r'from_raw_parts_mut\(out, (\d+)\)', f).group(1))
    filled = re.findall(r'^\s+w\.([a-z_0-9]+),$', re.search(r'let values = \[(.*?)\];', f, re.S).group(1), re.M)
    assert words == sliced == len(filled) == len(FIELDS), f'words {words}, sliced {sliced}, filled {len(filled)}'
    assert filled == FIELDS, f'the fields or their order: {filled}'
    struct = wc[wc.index('pub struct WorkCounts {'):]
    struct = struct[:struct.index('\n}\n')]
    made = wc[wc.index('pub fn work_counts(&self) -> WorkCounts {'):]
    for name in filled:
        assert re.search(r'^    pub ' + name + r': u64,$', struct, re.M), f'{name} is not a WorkCounts u64'
        assert re.search(r'^\s+' + name + r'(:|,)', made, re.M), f'{name} is not filled by work_counts'
    block = re.search(r' if\(gDevice\) \{\n  uint64_t dm\[NMB_DRAW_MEMO\]=\{\};\n  if\(nmb_device_draw_memo\(gDevice,dm\)\) \{\n(.*?)\n  \}\n \}\n', m, re.S)
    assert block, 'the rows under a device and a filled memo'
    at = block.start()
    tf, cpu, q = m.index('row("%s",text);\n }\n'), m.index('#if HOUJI_GPU_CPU_PROFILE\n // hj-0019'), m.index('Q timing v2')
    assert tf < at < cpu < q, 'the rows after TF and before the sampler\'s and the commit rows'
    read = []
    for name, first in (('DM', 0), ('DN', 7)):
        row = re.search(r'row\("' + name + r' (.*?)",(.*?)\);', block.group(1), re.S)
        assert row, f'the {name} row'
        fmt, args = row.group(1), row.group(2)
        idx = [int(i) for i in re.findall(r'dm\[(\d+)\]', args)]
        assert len(re.findall(r'%llu', fmt)) == len(idx) == 7, f'{name}: one value per field'
        assert idx == list(range(first, first + 7)), f'{name} reads {idx}'
        wide = len(name + ' ' + fmt.replace('%llu', '9' * 9))
        assert wide <= CUT, f'{name} is {wide} characters at 9 digits'
        read += idx
        print(f'  {name}: dm[{idx[0]}..{idx[-1]}], {wide} characters at 9 digits')
    assert sorted(read) == list(range(words)), 'every word read once'


def main():
    d, wcp = sys.argv[1], sys.argv[2]
    h = open(d + '/bridge/NativeMetalObjects.h').read()
    r = open(d + '/bridge/NativeMetalObjects.rs').read()
    m = open(d + '/NativeBridgeMetalFrontend.mm').read()
    wc = open(wcp).read()
    print('hj-0020 draw memo words:')
    check(h, r, m, wc)
    print('  agree')
    mutants = [
        ('a word dropped', 'r', '            w.no_copy_lies_read,\n', ''),
        ('two words swapped', 'r', '            w.draw_shapes_made,\n            w.draw_shapes_found,\n',
         '            w.draw_shapes_found,\n            w.draw_shapes_made,\n'),
        ('a field not counted', 'r', '            w.draws_settled,\n', '            w.draws_settled_again,\n'),
        ('the header\'s count', 'h', 'enum { NMB_DRAW_MEMO = 14 };', 'enum { NMB_DRAW_MEMO = 13 };'),
        ('the slice', 'r', 'from_raw_parts_mut(out, 14) };\n        let w = get(device)?.0.work_counts();\n        let values = [\n            w.draw_shapes_made',
         'from_raw_parts_mut(out, 13) };\n        let w = get(device)?.0.work_counts();\n        let values = [\n            w.draw_shapes_made'),
        ('a word read twice', 'm', '(unsigned long long)dm[12],(unsigned long long)dm[13]);', '(unsigned long long)dm[12],(unsigned long long)dm[12]);'),
        ('two reads swapped', 'm', '(unsigned long long)dm[5],(unsigned long long)dm[6]);', '(unsigned long long)dm[6],(unsigned long long)dm[5]);'),
        ('a field without a value', 'm', 'pw%llu",', 'pw%llu px%llu",'),
        ('a row too wide', 'm', 'row("DM sm%llu', 'row("DM ' + 'x' * 20 + ' sm%llu'),
        ('rows without the device check', 'm', ' if(gDevice) {\n  uint64_t dm[NMB_DRAW_MEMO]={};', ' {\n  uint64_t dm[NMB_DRAW_MEMO]={};'),
        ('a field the runtime lacks', 'wc', '    pub draws_settled: u64,\n', ''),
        ('a field work_counts leaves out', 'wc', '            draws_settled: counters.draws_settled.load(Ordering::Relaxed),\n', ''),
    ]
    fails = 0
    for name, which, old, new in mutants:
        texts = {'h': h, 'r': r, 'm': m, 'wc': wc}
        assert texts[which].count(old) == 1, f'mutant {name!r} not applied'
        texts[which] = texts[which].replace(old, new)
        try:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                check(texts['h'], texts['r'], texts['m'], texts['wc'])
        except (AssertionError, AttributeError, ValueError) as e:
            print(f'  mutant {name!r} caught ({str(e)[:60] or type(e).__name__})')
            continue
        print(f'  mutant {name!r} NOT caught')
        fails += 1
    print('all mutants caught' if not fails else f'FAIL: {fails} mutants not caught')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
