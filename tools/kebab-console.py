#!/usr/bin/env python3
"""Capture the kebab kernel's USB CDC-ACM console to a log file.

Only one program may hold the port, so this is the single capturer. It waits
for the console (USB 1209:0001, nothing else), appends everything to
the log with the raw bytes untouched, and reopens the port when the phone
resets. To send a console command (for example FASTBOOT after a panic), drop a
file into --send-dir: its bytes are written to the port and the file is renamed
to *.sent.

usage: kebab-console.py --log boot.log [--send-dir DIR] [--max-seconds 900]
"""
import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--send-dir', type=Path)
    parser.add_argument('--max-seconds', type=float, default=900)
    args = parser.parse_args()
    if args.send_dir:
        args.send_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + args.max_seconds
    with open(args.log, 'ab', buffering=0) as log:
        def note(text):
            log.write(f'\n[host {time.strftime("%H:%M:%S")}] {text}\n'.encode())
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
                            log.write(data)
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
