#!/usr/bin/env python3
"""kebab hj-0023: static checks of the option's wiring, through the runtime and houji's plug-in, and their mutants.

Usage: python3 -I check.py RUNTIME_TREE ADRENO_METAL_DIR

What the runtime's own tests cannot see without a device: the option reaches the device's field and the texture's rule,
the count is taken where the pattern is skipped, the plug-in turns the option on, and the bridge, header and ACCEL? row
agree. Exit status 0 only if the real files pass and every mutant is caught.
"""
import re
import sys

FILES = {
    'create': 'crates/metal2vulkan-runtime/src/device/create.rs',
    'mod': 'crates/metal2vulkan-runtime/src/device/mod.rs',
    'adopt': 'crates/metal2vulkan-runtime/src/device/adopt.rs',
    'texture': 'crates/metal2vulkan-runtime/src/texture.rs',
    'counts': 'crates/metal2vulkan-runtime/src/work_counts.rs',
    'bridge': 'bridge/NativeMetalObjects.rs',
    'header': 'bridge/NativeMetalObjects.h',
    'frontend': 'NativeBridgeMetalFrontend.mm',
}
SKIP = ("        if !heap_tiled::takes_fresh_pattern(levels, self.shared().fresh_reads_zero) {\n"
        "            let texels = width * height * u64::from(plan.layers);\n"
        "            self.shared().counts.fresh_zeroed(texels);\n"
        "            return Ok(None);\n"
        "        }\n")


def check(t):
    p = []
    if '    pub fresh_textures_read_zero: bool,\n' not in t['create']:
        p.append('no DeviceOptions field')
    if '        fresh_textures_read_zero: options.fresh_textures_read_zero,\n' not in t['create']:
        p.append("the device's parts do not take the option")
    if '        && *fresh_textures_read_zero == b.fresh_textures_read_zero\n' not in t['create']:
        p.append('same_options does not compare the option')
    if '            fresh_reads_zero: fresh_textures_read_zero,\n' not in t['mod']:
        p.append("the device's field is not the option")
    if '            fresh_textures_read_zero: false,\n' not in t['adopt']:
        p.append('an adopted device does not leave it off')
    tx = t['texture']
    if tx.count(SKIP) != 1:
        p.append("the texture's rule does not read the device's field, count, and skip the pattern")
    else:
        f = re.search(r'    fn fresh_patterned\(.*?\n    }\n', tx, re.S)
        body = f.group(0) if f else ''
        zero = body.find("        if levels == 0 {\n            return Ok(None);\n        }\n")
        at = body.find(SKIP)
        probe = body.find('        let pattern = houji_pattern_probe(pf, levels, pattern);')
        if not (0 <= zero < at < probe):
            p.append('the rule is not between the levels and the pattern, inside fresh_patterned')
    if tx.count('fresh_zeroed(') != 1:
        p.append('the count is taken elsewhere too')
    c = t['counts']
    for need in ('    pub(crate) fn fresh_zeroed(&self, texels: u64) {\n'
                 '        self.fresh_zeroed_textures.fetch_add(1, Ordering::Relaxed);\n'
                 '        self.fresh_zeroed_texels.fetch_add(texels, Ordering::Relaxed);\n',
                 '            fresh_zeroed_textures: counters.fresh_zeroed_textures.load(Ordering::Relaxed),\n'
                 '            fresh_zeroed_texels: counters.fresh_zeroed_texels.load(Ordering::Relaxed),\n'):
        if need not in c:
            p.append('the counts are not kept or not read as they are kept')
    b = t['bridge']
    if '        options.fresh_textures_read_zero = true;\n' not in b:
        p.append('the plug-in does not turn the option on')
    fz = re.search(r'pub extern "C" fn nmb_device_fresh_zeroed\(.*?\n\}\n', b, re.S)
    if not fz:
        p.append('no bridge call')
    else:
        g = fz.group(0)
        if 'from_raw_parts_mut(out, 2)' not in g or 'out.copy_from_slice(&[w.fresh_zeroed_textures, w.fresh_zeroed_texels]);' not in g:
            p.append('the bridge does not fill the two words in order')
    if 'bool nmb_device_fresh_zeroed(const NmbDevice *, uint64_t out[2]);' not in t['header']:
        p.append('the header does not declare two words')
    m = t['frontend']
    if ' uint64_t freshZeroed[2]={};if(gDevice)nmb_device_fresh_zeroed(gDevice,freshZeroed);\n' not in m:
        p.append('the row does not ask the bridge')
    row = re.search(r' row\("INIT (.*?)",(.*?)\);\n', m, re.S)
    if not row:
        p.append('no INIT row')
    else:
        fmt, args = row.group(1), row.group(2)
        if len(re.findall(r'%llu', fmt)) != 4 or 'freshZeroed[0]' not in args or '(freshZeroed[1]/1000000)' not in args:
            p.append('the row does not print the two counts')
        elif args.index('freshZeroed[0]') > args.index('freshZeroed[1]'):
            p.append('the row prints the counts swapped')
        widest = len('INIT ' + fmt.replace('%llu', '9999999'))
        if widest > 90:
            p.append('the row passes 90 characters')
    return p


MUTANTS = [
    ('the device ignores the option', 'mod', '            fresh_reads_zero: fresh_textures_read_zero,\n', '            fresh_reads_zero: false,\n'),
    ('the parts ignore the option', 'create', '        fresh_textures_read_zero: options.fresh_textures_read_zero,\n', '        fresh_textures_read_zero: false,\n'),
    ('the rule ignores the device', 'texture', 'takes_fresh_pattern(levels, self.shared().fresh_reads_zero)', 'takes_fresh_pattern(levels, false)'),
    ('not counted', 'texture', '            self.shared().counts.fresh_zeroed(texels);\n', ''),
    ('the plug-in leaves it off', 'bridge', '        options.fresh_textures_read_zero = true;\n', '        options.fresh_textures_read_zero = false;\n'),
    ('an adopted device turns it on', 'adopt', '            fresh_textures_read_zero: false,\n', '            fresh_textures_read_zero: true,\n'),
    ('the words swapped', 'bridge', '[w.fresh_zeroed_textures, w.fresh_zeroed_texels]', '[w.fresh_zeroed_texels, w.fresh_zeroed_textures]'),
    ('the texels counted as textures', 'counts', '        self.fresh_zeroed_texels.fetch_add(texels, Ordering::Relaxed);\n', '        self.fresh_zeroed_texels.fetch_add(1, Ordering::Relaxed);\n'),
    ('the row prints one count', 'frontend', ',\n     (unsigned long long)freshZeroed[0],(unsigned long long)(freshZeroed[1]/1000000));', ',\n     (unsigned long long)freshZeroed[0],(unsigned long long)0);'),
    ('the rule after the pattern', 'texture', None, None),
]


def main():
    rt, am = sys.argv[1], sys.argv[2]
    t = {k: open((rt if not k in ('bridge', 'header', 'frontend') else am) + '/' + v).read() for k, v in FILES.items()}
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
            probe = '        let pattern = houji_pattern_probe(pf, levels, pattern);\n'
            assert u['texture'].count(SKIP) == 1 and u['texture'].count(probe) == 1
            u['texture'] = u['texture'].replace(SKIP, '').replace(probe, probe + SKIP)
        else:
            assert u[key].count(old) == 1, name
            u[key] = u[key].replace(old, new)
        got = check(u)
        print('  mutant %-34s %s' % (name, 'caught: ' + got[0][:80] if got else 'MISSED'))
        missed += not got
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
