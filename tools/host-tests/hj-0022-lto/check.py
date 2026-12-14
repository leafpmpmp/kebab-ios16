#!/usr/bin/env python3
"""kebab hj-0022: static checks of build-metal.py's --lto, and their mutants.

Usage: python3 -I check.py HOUJI_ROOT

The option sets cargo's release profile to fat LTO and one code unit through the environment of the build's commands
only when given; no CARGO_PROFILE_ variable of the caller's environment reaches a build; the build record says which.
Exit status 0 only if the real file passes and every mutant is caught.
"""
import ast
import re
import sys

BM = 'tools/build-metal.py'


def check(text):
    problems = []
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return ['does not parse: %s' % e]
    if "parser.add_argument('--lto', action='store_true'," not in text:
        problems.append('no --lto option, off by default')
    # The environment: every CARGO_PROFILE_ variable dropped, then the two set under the option alone.
    drop = "    for name in [name for name in env if name.startswith('CARGO_PROFILE_')]:\n        del env[name]\n"
    sets = "    if args.lto:\n        env.update(CARGO_PROFILE_RELEASE_LTO='fat', CARGO_PROFILE_RELEASE_CODEGEN_UNITS='1')\n"
    if drop not in text:
        problems.append("the caller's CARGO_PROFILE_ variables are not dropped")
    if sets not in text:
        problems.append('--lto does not set fat LTO and one code unit, or not under the option alone')
    if drop in text and sets in text and text.index(drop) > text.index(sets):
        problems.append('the variables are dropped after the option sets them')
    made = text.find('    env = dict(os.environ,')
    used = text.find('subprocess.run(command, env=env,')
    for part in (drop, sets):
        if part in text and not (made < text.index(part) < used):
            problems.append('the environment is changed outside its making and its use')
    if len(re.findall(r'CARGO_PROFILE_RELEASE_\w+', text)) != 2:
        problems.append('another cargo profile variable is set')
    # Every command runs with that environment.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'run' and node.args:
            first = node.args[0]
            if isinstance(first, ast.Name) and first.id == 'command' and not any(k.arg == 'env' for k in node.keywords):
                problems.append('a build command runs without the environment')
    if "                  lto=dict(lto='fat', codegen_units=1) if args.lto else None,\n" not in text:
        problems.append('the build record does not say whether LTO was on')
    if '--release' not in text:
        problems.append('the bridge is not built in the release profile')
    return problems


MUTANTS = [
    ('thin LTO', "CARGO_PROFILE_RELEASE_LTO='fat'", "CARGO_PROFILE_RELEASE_LTO='thin'"),
    ('16 code units', "CARGO_PROFILE_RELEASE_CODEGEN_UNITS='1'", "CARGO_PROFILE_RELEASE_CODEGEN_UNITS='16'"),
    ('set without the option', "    if args.lto:\n        env.update(", "    if True:\n        env.update("),
    ("the caller's variables kept", "        del env[name]\n", "        pass\n"),
    ('dropped after being set', None, None),
    ('no record', "                  lto=dict(lto='fat', codegen_units=1) if args.lto else None,\n", ''),
    ('the option on by default', "parser.add_argument('--lto', action='store_true',", "parser.add_argument('--lto', action='store_false',"),
    ('another profile variable', "CARGO_PROFILE_RELEASE_CODEGEN_UNITS='1')", "CARGO_PROFILE_RELEASE_CODEGEN_UNITS='1', CARGO_PROFILE_RELEASE_OPT_LEVEL='s')"),
    ('a command without the environment', 'subprocess.run(command, env=env,', 'subprocess.run(command,'),
]


def main():
    text = open('%s/%s' % (sys.argv[1], BM)).read()
    problems = check(text)
    if problems:
        print('FAIL on the real file:')
        for p in problems:
            print('  ' + p)
        return 1
    print('PASS: real file')
    drop = "    for name in [name for name in env if name.startswith('CARGO_PROFILE_')]:\n        del env[name]\n"
    sets = "    if args.lto:\n        env.update(CARGO_PROFILE_RELEASE_LTO='fat', CARGO_PROFILE_RELEASE_CODEGEN_UNITS='1')\n"
    missed = 0
    for name, old, new in MUTANTS:
        if old is None:
            mutant = text.replace(drop + sets, sets + drop)
            assert mutant != text
        else:
            assert text.count(old) == 1, name
            mutant = text.replace(old, new)
        got = check(mutant)
        print('  mutant %-34s %s' % (name, 'caught: ' + got[0][:80] if got else 'MISSED'))
        missed += not got
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
