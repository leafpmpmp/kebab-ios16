#!/usr/bin/env python3
"""Capture the kebab kernel's USB CDC-ACM console to a log file.

Only one program may hold the port, so this is the single capturer. It waits
for the console (USB 1209:0001, nothing else), appends everything to
the log with the raw bytes untouched, and reopens the port when the phone
resets. To send a console command (for example FASTBOOT after a panic), drop a
file into --send-dir: its bytes are written to the port and the file is renamed
to *.sent.

With --times (run 182) it also keeps a side file of arrival times: after every write to the log (a chunk from
the port, or one of its own notes) one line "WALL MONO SIZE": wall-clock seconds, monotonic seconds, and the
log's size in bytes after that write. The log itself stays byte for byte what it was, so its readers are
unchanged; a line of the log arrived at the time of the first entry whose SIZE reaches the line's end.
Chunks are written at least every 0.2 s (the port's read timeout), so arrivals are known to about 0.2 s.

usage: kebab-console.py --log boot.log [--times boot.times] [--send-dir DIR] [--max-seconds 900]
"""
import argparse
import os
import time
from pathlib import Path

import serial
from serial.tools import list_ports


def find_port():
    # Only the phone's console. Falling back to any /dev/ttyACM* (as this did) took another board's
    # port while the phone sat in fastboot, and kept it: the phone's console was never opened.
    for port in list_ports.comports():
        if port.vid == 0x1209 and port.pid == 0x0001:
            return port.device
    return None


class Capture:
    """The log, and with --times its side file of arrival times."""

    def __init__(self, log, times=None):
        self.log = log
        self.times = times

    def write(self, data):
        self.log.write(data)
        if self.times is not None:
            size = os.fstat(self.log.fileno()).st_size
            self.times.write(f'{time.time():.3f} {time.monotonic():.3f} {size}\n'.encode())

    def note(self, text):
        self.write(f'\n[host {time.strftime("%H:%M:%S")}] {text}\n'.encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--times', type=Path)
    parser.add_argument('--send-dir', type=Path)
    parser.add_argument('--max-seconds', type=float, default=900)
    args = parser.parse_args()
    if args.send_dir:
        args.send_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + args.max_seconds
    times = open(args.times, 'ab', buffering=0) if args.times else None
    with open(args.log, 'ab', buffering=0) as log:
        capture = Capture(log, times)
        note = capture.note
        note('capture started; waiting for the console')
        while time.monotonic() < deadline:
            device = find_port()
            if not device:
                time.sleep(0.2)
                continue
            try:
                with serial.Serial(device, 115200, timeout=0.2) as port:
                    note(f'opened {device}')
                    while time.monotonic() < deadline:
                        data = port.read(4096)
                        if data:
                            capture.write(data)
                        if args.send_dir:
                            for command in sorted(args.send_dir.glob('*.cmd')):
                                payload = command.read_bytes()
                                port.write(payload)
                                port.flush()
                                note(f'sent {payload!r}')
                                command.rename(command.with_suffix('.sent'))
            except (serial.SerialException, OSError) as error:
                note(f'port closed: {error}')
                time.sleep(0.5)
        note('capture stopped (time limit)')


if __name__ == '__main__':
    main()
