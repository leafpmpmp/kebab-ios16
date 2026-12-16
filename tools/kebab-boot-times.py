#!/usr/bin/env python3
"""Time a boot's startup from its console log and the console's --times side file (run 182).

Zero is the arrival of "KEBAB GPUBOOT: end". The kernel prints it after the GPU chain and the serve steps, the
moment serving starts: kernel time start_ms + chain_ms + the serve steps' ms (the "GPUSERVE: boot" line after it;
run 182 found the line is not printed at the chain's end). Its delay on the console is checked against ACCEL?'s
"GPUSERVE: report" since_ms, the time since serving started, read when the console is quiet. From there:
  - process starts: the first "KEBAB EXEC HEADER: pid=N" of backboardd, SpringBoard and PosterBoard, named by
    the boot's own PROC? listing (pids are not assumed);
  - kernel times from ACCEL? (backboardd's first AGX open, each process's "try-cache" / "device-ready" /
    "no-device" report), moved to the same zero as kernel ms - (start_ms + chain_ms);
  - each FBCOLOR? poll: when it was sent (the console's "sent" note), the panel's last copied swap and the share
    of pure black pixels. The lock screen is up at the first poll with a non-zero swap, the panel on, and under
    10 % pure black; the poll before it bounds it from below;
  - the counts of process deaths, deny(1) lines and panics.
A line's arrival is the time of the first side-file entry whose size reaches the line's end. Without a side
file only the kernel times and the polls' contents are given.

Several logs give a summary: per arm (ARM:LOG), each milestone's values, lowest, highest and mean.

usage: kebab-boot-times.py [ARM:]LOG [[ARM:]LOG ...] [--times FILE] [--polls] [--json]
       kebab-boot-times.py LOG --up        exit 0 when the lock screen is up, 1 when not (yet)
The side file defaults to LOG with .times for .log, when it exists; --times names it for a single log.
"""
import argparse
import bisect
import json
import re
import sys
from pathlib import Path

BLACK_LIMIT = 0.10
NAMES = ('backboardd', 'SpringBoard', 'PosterBoard')
REPORTS = ('try-cache', 'device-ready', 'no-device')

GPUBOOT = re.compile(rb'KEBAB GPUBOOT: end; result=(-?\d+);.*? start_ms=(\d+) chain_ms=(\d+)')
SERVE = re.compile(rb'KEBAB GPUSERVE: boot;.*? ms=(\d+)')
SINCE = re.compile(rb'KEBAB GPUSERVE: report; result=-?\d+ serving=1 since_ms=(\d+)')
EXEC = re.compile(rb'^KEBAB EXEC HEADER: pid=(\d+)\b')
PROC = re.compile(rb'^KEBAB PROC: pid=(\d+) parent=\d+ state=\d+ flags=\S+ name=(.*)$')
SENT = re.compile(rb"^\[host [0-9:]+\] sent b'([^']*)'")
PANEL = re.compile(rb'^KEBAB FB COLOR: panel \d+x\d+, last copied swap (\d+) \((\d+) ms ago\), panel off (\d+)')
PIXELS = re.compile(rb'^KEBAB FB COLOR: (\d+) pixels taken .*?, (\d+) pure white, (\d+) pure black')
AGX = re.compile(rb'KEBAB ACCEL: type 0x1; count=\d+ first=([^\[]*)\[(\d+)\] first_ms=(\d+)')
REPORT = re.compile(rb'report2 pid=(\d+) ms=(\d+)-\d+ chars=\d+: (' + b'|'.join(r.encode() for r in REPORTS) + rb')\b')
DEATH = re.compile(rb'KEBAB RUNTIME EXIT')
DENY = re.compile(rb'deny\(1\)')
PANIC = re.compile(rb'panic\(|KEBAB PANIC|Panicked')


def lines(data):
    """(text without \\r, end offset) for each line; a last line without \\n ends at the data's end."""
    out, pos = [], 0
    while pos < len(data):
        nl = data.find(b'\n', pos)
        end = len(data) if nl < 0 else nl + 1
        out.append((data[pos:end].rstrip(b'\r\n').replace(b'\r', b''), end))
        pos = end
    return out


def read_times(path):
    """The side file's entries as (sizes, monotonic times), in the order written."""
    sizes, monos = [], []
    for row in Path(path).read_text().splitlines():
        parts = row.split()
        if len(parts) != 3:
            continue
        sizes.append(int(parts[2]))
        monos.append(float(parts[1]))
    for a, b in zip(sizes, sizes[1:]):
        if b < a:
            raise SystemExit(f'{path}: sizes go back ({a} then {b})')
    return sizes, monos


def boot(log, times=None):
    """One boot's record: milestones in seconds from zero (None when not seen or not timed)."""
    data = Path(log).read_bytes()
    sizes, monos = read_times(times) if times else ([], [])

    def arrival(end):
        if not sizes:
            return None
        i = bisect.bisect_left(sizes, end)
        return monos[i] if i < len(monos) else None

    r = {'log': str(log), 'times': str(times) if times else None, 'entries': len(sizes), 'zero_kernel_s': None,
         'serve_s': None, 'zero_lag': None, 'gpuboot_result': None, 'starts': {}, 'kernel': {}, 'polls': [], 'up': None, 'up_poll': None,
         'before_up': None, 'deaths': 0, 'deny': 0, 'panics': 0}
    zero = zero_ms = serve_ms = serving = None
    first_exec, names, reports = {}, {}, {}
    agx = None
    pending, current = [], None
    for text, end in lines(data):
        t = arrival(end)
        m = GPUBOOT.search(text)
        if m and zero_ms is None:
            r['gpuboot_result'] = int(m.group(1))
            zero_ms = int(m.group(2)) + int(m.group(3))
            zero = t
            continue
        m = SERVE.search(text)
        if m and zero_ms is not None and serve_ms is None:
            serve_ms = int(m.group(1))
            continue
        m = SINCE.search(text)
        if m and serving is None and t is not None:
            serving = t - int(m.group(1)) / 1000
        m = EXEC.search(text)
        if m:
            first_exec.setdefault(int(m.group(1)), t)
            continue
        m = PROC.search(text)
        if m:
            names[int(m.group(1))] = m.group(2).decode(errors='replace').strip()
            continue
        m = SENT.search(text)
        if m:
            if m.group(1).startswith(b'FBCOLOR?'):
                pending.append(t)
            continue
        m = PANEL.search(text)
        if m:
            current = {'sent': pending.pop(0) if pending else None, 'reply': t, 'swap': int(m.group(1)),
                       'ago_ms': int(m.group(2)), 'off': int(m.group(3)), 'pixels': None, 'black': None}
            r['polls'].append(current)
            continue
        m = PIXELS.search(text)
        if m and current is not None and current['pixels'] is None:
            current['pixels'], current['black'] = int(m.group(1)), int(m.group(3))
            continue
        m = AGX.search(text)
        if m and agx is None:
            agx = (m.group(1).decode(errors='replace'), int(m.group(2)), int(m.group(3)))
        m = REPORT.search(text)
        if m:
            reports.setdefault((int(m.group(1)), m.group(3).decode()), int(m.group(2)))
        r['deaths'] += bool(DEATH.search(text))
        r['deny'] += bool(DENY.search(text))
        r['panics'] += bool(PANIC.search(text))

    def rel(t):
        return None if t is None or zero is None else round(t - zero, 3)

    if zero_ms is not None:
        zero_ms += serve_ms or 0
        r['zero_kernel_s'] = zero_ms / 1000
        r['serve_s'] = None if serve_ms is None else serve_ms / 1000
    if zero is not None and serving is not None:
        r['zero_lag'] = round(zero - serving, 3)
    pid_of = {}
    for pid, name in names.items():
        if name in NAMES:
            pid_of.setdefault(name, pid)
    for name in NAMES:
        pid = pid_of.get(name)
        r['starts'][name] = {'pid': pid, 's': rel(first_exec.get(pid)) if pid is not None else None}
    if zero_ms is not None:
        if agx:
            r['kernel'][f'{agx[0]} first AGX open'] = round((agx[2] - zero_ms) / 1000, 3)
        for (pid, kind), ms in sorted(reports.items(), key=lambda kv: kv[1]):
            who = names.get(pid, f'pid {pid}')
            r['kernel'][f'{who} {kind}'] = round((ms - zero_ms) / 1000, 3)
    before = None
    for i, p in enumerate(r['polls']):
        p['share'] = None if not p['pixels'] else round(p['black'] / p['pixels'], 4)
        when = p['sent'] if p['sent'] is not None else p['reply']
        p['s'] = rel(when)
        full = p['swap'] > 0 and not p['off'] and p['share'] is not None and p['share'] < BLACK_LIMIT
        p['full'] = full
        if full and r['up_poll'] is None:
            r['up_poll'] = i
            r['up'] = p['s']
            r['before_up'] = before
        before = p['s']
    return r


def show(s):
    return '-' if s is None else f'{s:+.2f} s'


def report(r, arm, polls):
    print(f'== {Path(r["log"]).stem} [{arm}]  {r["log"]}; times: '
          + (f'{r["times"]} ({r["entries"]} entries)' if r['times'] else 'none'))
    if r['zero_kernel_s'] is None:
        print('  no "GPUBOOT: end" line: nothing to time from')
    else:
        serve = 'no serve line' if r['serve_s'] is None else f'serve steps {r["serve_s"]:.3f} s'
        lag = '' if r['zero_lag'] is None else f'; arrived {r["zero_lag"]:+.2f} s after serving began (by since_ms)'
        print(f'  zero: "GPUBOOT: end" (result {r["gpuboot_result"]}), kernel {r["zero_kernel_s"]:.3f} s ({serve}){lag}')
    for name, v in r['starts'].items():
        pid = 'no PROC? name' if v['pid'] is None else f'pid {v["pid"]}'
        print(f'  start   {name:<34} {show(v["s"]):>10}  ({pid})')
    for what, s in r['kernel'].items():
        print(f'  kernel  {what:<34} {show(s):>10}')
    p = r['polls']
    print(f'  polls   {len(p)} FBCOLOR?' + (f', {show(p[0]["s"])} to {show(p[-1]["s"])}' if p else ''))
    if polls:
        for i, q in enumerate(p):
            share = '-' if q['share'] is None else f'{100 * q["share"]:.1f} %'
            print(f'    #{i:<3} {show(q["s"]):>10}  swap {q["swap"]:<6} off {q["off"]}  black {share:>7}'
                  + ('  full picture' if q['full'] else ''))
    if r['up_poll'] is None:
        print('  lock screen up: not seen')
    else:
        q = p[r['up_poll']]
        print(f'  lock screen up  {show(r["up"])} (poll #{r["up_poll"]}; the poll before {show(r["before_up"])}); '
              f'swap {q["swap"]}, black {100 * q["share"]:.1f} %')
    print(f'  deaths {r["deaths"]}, deny(1) {r["deny"]}, panics {r["panics"]}')


def milestones(r):
    out = {f'start {k}': v['s'] for k, v in r['starts'].items()}
    out.update({f'kernel {k}': v for k, v in r['kernel'].items()})
    out['lock screen up'] = r['up']
    out['the poll before'] = r['before_up']
    return out


def summary(boots):
    arms = {}
    for arm, r in boots:
        for k, v in milestones(r).items():
            arms.setdefault(arm, {}).setdefault(k, []).append(v)
    out = {}
    for arm, ms in arms.items():
        out[arm] = {}
        for k, values in ms.items():
            seen = [v for v in values if v is not None]
            out[arm][k] = {'values': values, 'low': min(seen) if seen else None, 'high': max(seen) if seen else None,
                           'mean': round(sum(seen) / len(seen), 3) if seen else None}
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('logs', nargs='+')
    a.add_argument('--times')
    a.add_argument('--polls', action='store_true')
    a.add_argument('--json', action='store_true')
    a.add_argument('--up', action='store_true')
    args = a.parse_args()
    if (args.times or args.up) and len(args.logs) != 1:
        a.error('--times and --up take one log')
    boots = []
    for spec in args.logs:
        arm, log = spec.split(':', 1) if ':' in spec and '/' not in spec.split(':', 1)[0] else ('-', spec)
        times = args.times
        if times is None:
            guess = Path(log).with_suffix('.times')
            times = guess if guess.exists() else None
        boots.append((arm, boot(log, times)))
    if args.up:
        r = boots[0][1]
        print(f'up {show(r["up"])}' if r['up_poll'] is not None else f'not yet ({len(r["polls"])} polls)')
        return 0 if r['up_poll'] is not None else 1
    if args.json:
        json.dump({'boots': [dict(r, arm=arm) for arm, r in boots], 'arms': summary(boots)}, sys.stdout, indent=1)
        print()
        return 0
    for arm, r in boots:
        report(r, arm, args.polls)
    if len(boots) > 1:
        print('== summary (seconds from "GPUBOOT: end")')
        for arm, ms in summary(boots).items():
            print(f'  [{arm}]')
            for k, v in ms.items():
                vals = ' '.join('-' if x is None else f'{x:.2f}' for x in v['values'])
                rng = '-' if v['low'] is None else f'{v["low"]:.2f} .. {v["high"]:.2f}, mean {v["mean"]:.2f}'
                print(f'    {k:<42} {vals:<24} {rng}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
