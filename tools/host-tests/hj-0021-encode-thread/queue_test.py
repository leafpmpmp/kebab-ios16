#!/usr/bin/env python3
"""kebab hj-0021: the encoding thread's queue alone, built and run on the Mac, with mutants.

Usage: python3 -I queue_test.py FRONTEND WORKDIR

Takes the queue part of the patched frontend (between "kebab hj-0021 queue begin" and "end"), builds queue_driver.mm with it for
the Mac (clang++, ARC), runs it, then builds and runs each mutant of the queue part, each of which must fail (a hang ends in the
driver's alarm). WORKDIR must not exist. Exit status 0 only if the real queue passes and every mutant is caught.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

MUTANTS = [
    ('a hand-over at 65 calls', 'if(tBatch->calls.size()>=64)handOver(Full);', 'if(tBatch->calls.size()>=65)handOver(Full);'),
    ('a wait that does not wait', ' t.idle.wait(lock,done);\n', ' (void)done;\n'),
    ('batches out of order', 't.batches.push_back(b);', 't.batches.push_front(b);'),
    ('a lost call', 'tBatch->calls.push_back([call copy]);', 'if(tBatch->calls.size()!=5)tBatch->calls.push_back([call copy]);'),
    ('a batch never counted run', 'lock.lock();t.done++;t.idle.notify_all();', 'lock.lock();t.idle.notify_all();'),
    ('the thread not marked', 'Thread &t=*(Thread *)arg;tOnThread=true;', 'Thread &t=*(Thread *)arg;tOnThread=false;'),
]


def build_and_run(work, name, queue):
    d = os.path.join(work, name)
    os.mkdir(d)
    with open(os.path.join(d, 'queue.inc'), 'w') as f:
        f.write(queue)
    shutil.copy(os.path.join(HERE, 'queue_driver.mm'), d)
    exe = os.path.join(d, 'queue-test')
    cc = subprocess.run(['xcrun', 'clang++', '-std=c++17', '-fobjc-arc', '-O2', '-x', 'objective-c++', os.path.join(d, 'queue_driver.mm'),
                         '-framework', 'Foundation', '-o', exe], capture_output=True, text=True)
    if cc.returncode:
        return 'build failed: ' + (cc.stderr.strip().splitlines() or ['?'])[0][:120], False
    try:
        run = subprocess.run([exe], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return 'timed out', False
    lines = (run.stdout + run.stderr).strip().splitlines()
    return (' | '.join(lines[-2:])[:220] if lines else 'signal %d' % -run.returncode), run.returncode == 0


def main():
    frontend, work = sys.argv[1], sys.argv[2]
    os.makedirs(work)
    text = open(frontend).read()
    begin, end = '// kebab hj-0021 queue begin\n', '// kebab hj-0021 queue end\n'
    assert text.count(begin) == 1 and text.count(end) == 1
    queue = text[text.index(begin):text.index(end) + len(end)]
    out, ok = build_and_run(work, 'real', queue)
    print('real queue: %s' % out)
    if not ok:
        return 1
    missed = 0
    for i, (name, old, new) in enumerate(MUTANTS):
        assert queue.count(old) == 1, name
        out, ok = build_and_run(work, 'mutant%d' % i, queue.replace(old, new))
        print('  mutant %-28s %s' % (name, 'MISSED' if ok else 'caught: ' + out[:110]))
        missed += ok
    print('%d of %d mutants caught' % (len(MUTANTS) - missed, len(MUTANTS)))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
