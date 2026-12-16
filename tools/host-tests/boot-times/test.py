#!/usr/bin/env python3
"""Test run 182's timing tools: kebab-console.py's --times side file and kebab-boot-times.py.

1. The console's writer (Capture) on temporary files: the log keeps exactly the bytes written, notes included,
   appended to what was there; the side file gets one entry per write with the log's size after it.
2. The reader on made-up boots written the way the console writes them: kernel lines ending in \\r\\n, the
   console's notes, lines that arrive only with a later chunk, and FBCOLOR? replies that come after the next
   poll was sent. It checks every milestone, the lock-screen rule (a swap, the panel on, under 10 % black), the
   kernel times moved to the zero (the serve steps included), the zero's delay from since_ms, the counts, a log without times, --up, and the summary across arms.
3. If logs/p181b.log is here (it is not committed), the reader's kernel times on it, as read by hand.

usage: python3 -I -B tools/host-tests/boot-times/test.py
"""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parents[2]
READER = TOOLS / 'kebab-boot-times.py'
REPO = TOOLS.parent
passed = failed = 0


def check(what, ok, detail=''):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print(f'FAIL: {what} {detail}')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_console(tmp):
    console = load('kebab_console', TOOLS / 'kebab-console.py')
    log_path, times_path = tmp / 'c.log', tmp / 'c.times'
    log_path.write_bytes(b'old\n')
    before = time.time()
    with open(log_path, 'ab', buffering=0) as log, open(times_path, 'ab', buffering=0) as times:
        c = console.Capture(log, times)
        c.write(b'KEBAB A: one\r\n')
        c.note('opened /dev/ttyACM1')
        c.write(b'KEBAB B: part')
        c.write(b'ial\r\n')
    data = log_path.read_bytes()
    want = re.compile(rb'^old\nKEBAB A: one\r\n\n\[host \d\d:\d\d:\d\d\] opened /dev/ttyACM1\nKEBAB B: partial\r\n$')
    check('console: the log holds exactly what was written', want.match(data) is not None, repr(data))
    rows = [r.split() for r in times_path.read_text().splitlines()]
    check('console: one entry per write', len(rows) == 4, str(rows))
    sizes = [int(r[2]) for r in rows]
    note = len(data) - len(b'old\nKEBAB A: one\r\n') - len(b'KEBAB B: partial\r\n')
    check('console: sizes are the log size after each write',
          sizes == [18, 18 + note, 18 + note + 13, len(data)], str(sizes))
    monos = [float(r[1]) for r in rows]
    walls = [float(r[0]) for r in rows]
    check('console: monotonic times do not go back', monos == sorted(monos), str(monos))
    check('console: wall times are now', all(before - 1 <= w <= time.time() + 1 for w in walls), str(walls))
    plain = tmp / 'p.log'
    with open(plain, 'ab', buffering=0) as log:
        console.Capture(log).write(b'x\n')
    check('console: without --times only the log', plain.read_bytes() == b'x\n')
    out = subprocess.run([sys.executable, '-I', '-B', str(TOOLS / 'kebab-console.py'), '--help'],
                         capture_output=True, text=True)
    check('console: --help names --times', out.returncode == 0 and '--times' in out.stdout, out.stderr[-200:])


class Boot:
    """A made-up console log and its side file; each line arrives at the clock's time unless held for a chunk."""

    def __init__(self):
        self.data, self.entries, self.t, self.held = bytearray(), [], 0.0, False

    def at(self, t):
        self.t = t
        return self

    def kernel(self, text, hold=False):
        self.data += text.encode() + b'\r\n'
        if not hold:
            self.entries.append((1.8e9 + self.t, self.t, len(self.data)))

    def note(self, text):
        self.data += f'\n[host 12:00:{int(self.t) % 60:02d}] {text}\n'.encode()
        self.entries.append((1.8e9 + self.t, self.t, len(self.data)))

    def sent(self, command):
        self.note(f'sent {(command + chr(10)).encode()!r}')

    def poll_reply(self, swap, black, off=0, pixels=648000):
        self.kernel(f'KEBAB FB COLOR: panel 1080x2400, last copied swap {swap} (36 ms ago), panel off {off}')
        self.kernel('KEBAB FB COLOR: layer 0 surface 2: format 0x42475241, 4 bytes an element, 1125x2436')
        self.kernel(f'KEBAB FB COLOR: {pixels} pixels taken (every 2 of every 2 rows) in 113 ms, 5 pure white, '
                    f'{black} pure black')
        self.kernel('KEBAB FB COLOR: grey 0-31: 1227 pixels, 1226 exactly grey, r-g +0.00, b-g +0.00')
        self.kernel('KEBAB FB COLOR: row 00: 52c8fa 53ccfe 53ccff 53ccff 53ccff 52c8f7')

    def write(self, log, times=True):
        Path(log).write_bytes(bytes(self.data))
        if times:
            Path(log).with_suffix('.times').write_text(
                ''.join(f'{w:.3f} {m:.3f} {s}\n' for w, m, s in self.entries))


def made_boot(sb=6.0, up=23.0, truncate_before_up=False):
    """Zero at 5.0 s. backboardd's start is held for the chunk at 7.5 s; PosterBoard starts at 20.0 s.
    Polls sent at 21.0 (black), 22.0 (61.7 % black), 22.5 (panel off), up (full), up + 0.5 (full)."""
    b = Boot()
    b.at(0.0).note('capture started; waiting for the console')
    b.at(0.5).note('opened /dev/ttyACM1')
    b.at(1.0).kernel('KEBAB GPUBOOT: start; property=1 wifi=1; the chain runs on gpu-boot beside the start')
    b.at(5.0).kernel('KEBAB GPUBOOT: end; result=0; phase=4 reason=0 failed_step=0 passed=21 wifi=1,2 waited_ms=40 '
                     'start_ms=42900 chain_ms=329 backboardd=0')
    b.kernel('KEBAB GPUSERVE: boot; metal=2 agx=1 phase=2 passed=4 failed_step=0 result=0 wifi=2 ms=1627 ddr=1/0 llcc=2/2')
    b.at(sb).kernel('KEBAB EXEC HEADER: pid=27 main=0x100003f00')
    b.at(7.0).kernel('KEBAB EXEC HEADER: pid=57 main=0x100004000', hold=True)
    b.at(7.5).kernel('KEBAB EXEC: pid 57 pre-copyout cs=1 imgp_cs=1 load_cs=1 stack=1')
    b.at(8.0).kernel('KEBAB EXEC HEADER: pid=57 main=0x100004000')
    b.at(20.0).kernel('KEBAB EXEC HEADER: pid=232 main=0x100008000')
    b.at(21.0).sent('FBCOLOR?')
    b.at(21.2).poll_reply(0, 648000)
    b.at(22.0).sent('FBCOLOR?')
    b.at(22.2).poll_reply(40, 400000)
    b.at(22.5).sent('FBCOLOR?')
    b.at(22.7).poll_reply(50, 100, off=1)
    b.at(up).sent('FBCOLOR?')
    b.at(up + 0.5).sent('FBCOLOR?')
    if truncate_before_up:
        return b
    b.at(up + 0.6).poll_reply(300, 371)
    b.at(up + 0.7).poll_reply(320, 300)
    b.at(30.0).sent('PROC?')
    for pid, name in ((300, 'CalendarFocusCon'), (232, 'PosterBoard'), (57, 'backboardd'), (27, 'SpringBoard')):
        b.kernel(f'KEBAB PROC: pid={pid} parent=1 state=2 flags=0x4004004 name={name}')
    b.kernel('KEBAB PROC: snapshot end count=4')
    for i in range(2):         # the second report would put serving's start 0.1 s later: only the first counts
        b.at(31.0 + 5 * i).sent('ACCEL?')
        b.kernel('KEBAB ACCEL: report; switch=2 service=AGXAccelerator names=1 opens=9668 client=4 created=4')
        b.kernel(f'KEBAB GPUSERVE: report; result=0 serving=1 since_ms={26100 + 4900 * i} made=4 refused=0 tests=0')
        b.kernel('KEBAB ACCEL: line 1; report2 pid=27 ms=62123-62123 chars=22: try-cache /var/tmp/m2v')
        b.kernel('KEBAB ACCEL: line 2; report2 pid=27 ms=64206-64207 chars=30: device-ready Darwin user cache')
        b.kernel('KEBAB ACCEL: type 0x1; count=2 first=backboardd[57] first_ms=61286 last_ms=63289')
    b.kernel('KEBAB RUNTIME EXIT: pid=99 signal=9')
    b.kernel('Sandbox: x(99) deny(1) file-read-data')
    return b


def reader(*args):
    out = subprocess.run([sys.executable, '-I', '-B', str(READER), *map(str, args)], capture_output=True, text=True)
    return out.returncode, out.stdout, out.stderr


def near(a, b):
    return a is not None and abs(a - b) < 1e-6


def test_reader(tmp):
    made_boot().write(tmp / 'a1.log')
    code, out, err = reader(f'A:{tmp / "a1.log"}', '--json')
    check('reader: --json runs', code == 0, err[-300:])
    r = json.loads(out)['boots'][0]
    check('reader: the side file is found beside the log', r['times'] == str(tmp / 'a1.times'), str(r['times']))
    check('reader: zero is the chain end and the serve steps in kernel time',
          near(r['zero_kernel_s'], 44.856) and near(r['serve_s'], 1.627), str((r['zero_kernel_s'], r['serve_s'])))
    check('reader: the zero line\'s delay from the first since_ms', near(r['zero_lag'], 0.1), str(r['zero_lag']))
    s = r['starts']
    check('reader: SpringBoard starts 1 s after zero', s['SpringBoard'] == {'pid': 27, 's': 1.0}, str(s))
    check('reader: a held line arrives with its chunk', s['backboardd'] == {'pid': 57, 's': 2.5}, str(s))
    check('reader: PosterBoard by its PROC? name', s['PosterBoard'] == {'pid': 232, 's': 15.0}, str(s))
    k = r['kernel']
    check('reader: kernel times moved to the zero',
          near(k.get('backboardd first AGX open'), 16.430) and near(k.get('SpringBoard try-cache'), 17.267)
          and near(k.get('SpringBoard device-ready'), 19.350), str(k))
    polls = r['polls']
    check('reader: every poll paired with its send', [p['s'] for p in polls] == [16.0, 17.0, 17.5, 18.0, 18.5],
          str([p['s'] for p in polls]))
    check('reader: only pictures with a swap, the panel on and little black are full',
          [p['full'] for p in polls] == [False, False, False, True, True], str([p['full'] for p in polls]))
    check('reader: lock screen up at the first full poll', r['up_poll'] == 3 and r['up'] == 18.0, str(r['up']))
    check('reader: the poll before bounds it', r['before_up'] == 17.5, str(r['before_up']))
    check('reader: counts', (r['deaths'], r['deny'], r['panics']) == (1, 1, 0), str((r['deaths'], r['deny'])))

    made_boot().write(tmp / 'n.log', times=False)
    r = json.loads(reader(tmp / 'n.log', '--json')[1])['boots'][0]
    check('reader: without times, no host milestones',
          r['times'] is None and r['up'] is None and all(v['s'] is None for v in r['starts'].values()), str(r))
    check('reader: without times, the kernel times and the full poll',
          near(r['kernel'].get('SpringBoard device-ready'), 19.350) and r['up_poll'] == 3 and r['zero_lag'] is None,
          str(r['kernel']))

    code, out, _ = reader(tmp / 'a1.log', '--up')
    check('reader: --up when up', code == 0 and out.strip() == 'up +18.00 s', out)
    made_boot(truncate_before_up=True).write(tmp / 'early.log')
    code, out, _ = reader(tmp / 'early.log', '--up')
    check('reader: --up before the full poll', code == 1 and out.strip() == 'not yet (3 polls)', out)

    made_boot(up=24.0).write(tmp / 'a2.log')
    made_boot(sb=6.5, up=25.0).write(tmp / 'b1.log')
    code, out, err = reader(f'A:{tmp / "a1.log"}', f'A:{tmp / "a2.log"}', f'B:{tmp / "b1.log"}', '--json')
    arms = json.loads(out)['arms']
    up_a, up_b = arms['A']['lock screen up'], arms['B']['lock screen up']
    check('reader: summary per arm', up_a == {'values': [18.0, 19.0], 'low': 18.0, 'high': 19.0, 'mean': 18.5}
          and up_b['values'] == [20.0] and arms['B']['start SpringBoard']['values'] == [1.5], str(arms))
    code, out, err = reader(f'A:{tmp / "a1.log"}', f'B:{tmp / "b1.log"}', '--polls')
    check('reader: text report and summary', code == 0 and '== summary' in out and 'lock screen up  +18.00 s' in out
          and '#3' in out, err[-300:] + out[-600:])
    code, _, err = reader(tmp / 'a1.log', tmp / 'a2.log', '--up')
    check('reader: --up takes one log', code != 0 and '--up' in err, err[-200:])


def test_real():
    log = REPO / 'logs' / 'p181b.log'
    if not log.exists():
        print('note: logs/p181b.log not here; the real-log check is skipped')
        return
    r = json.loads(reader(log, '--json')[1])['boots'][0]
    k = r['kernel']
    check('real 181b: kernel times as read by hand',
          near(r['zero_kernel_s'], 44.812) and near(k.get('backboardd first AGX open'), 16.474)
          and near(k.get('SpringBoard try-cache'), 17.311) and near(k.get('SpringBoard device-ready'), 19.394), str(k))
    check('real 181b: names from PROC?', r['starts']['SpringBoard']['pid'] == 27
          and r['starts']['backboardd']['pid'] == 57, str(r['starts']))
    check('real 181b: both polls full pictures, after the unlock', [p['full'] for p in r['polls']] == [True, True]
          and [p['swap'] for p in r['polls']] == [560, 1828], str(r['polls']))
    check('real 181b: no deaths, refusals or panics', (r['deaths'], r['deny'], r['panics']) == (0, 0, 0))


with tempfile.TemporaryDirectory() as d:
    test_console(Path(d))
    test_reader(Path(d))
test_real()
print(f'total: {passed} passed, {failed} failed')
sys.exit(1 if failed else 0)
