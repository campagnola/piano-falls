#!/usr/bin/env python3
"""Reports the health of the Raspberry Pi display to Piano Falls.

Each TCP connection receives one JSON report and is closed (read by pianofalls/rpi_status.py).
This runs apart from frame_server so that it can't disturb the display's timing.
"""
import collections
import json
import pathlib
import shlex
import socketserver
import subprocess
import threading
import time

PORT = 1338
START_SCRIPT = pathlib.Path.home() / 'start_piano_server.sh'
# Setup step 2 in README.md disables these
JITTERY_UNITS = ['man-db.timer', 'apt-daily.timer', 'dpkg-db-backup.timer', 'apt-daily-upgrade.timer',
                 'avahi-daemon', 'packagekit', 'cups-browsed', 'cups', 'triggerhappy']
# Bits of `vcgencmd get_throttled` that mean the CPU is being slowed down now
THROTTLED_BITS = 0x2 | 0x4 | 0x8


def output(*command):
    return subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()


class VoltageMonitor:
    """Records when the Pi's 5 V supply is too low."""
    # The kernel updates the alarm every 2 s, so this sees every change.
    interval = 1.0
    # A poor connection makes the voltage come and go; dips closer together than this (in
    # seconds) are recorded as one.
    merge_gap = 10.0

    def __init__(self, alarm_file):
        self.alarm_file = alarm_file
        self.lock = threading.Lock()
        self.dips = collections.deque(maxlen=20)  # [start, end] times; end is None while low

    def sample(self, now):
        low = self.alarm_file.read_text().strip() == '1'
        with self.lock:
            was_low = bool(self.dips) and self.dips[-1][1] is None
            if low and not was_low:
                if self.dips and now - self.dips[-1][1] < self.merge_gap:
                    self.dips[-1][1] = None
                else:
                    self.dips.append([now, None])
            elif was_low and not low:
                self.dips[-1][1] = now

    def report(self, now):
        """Each dip's age, and its duration or None if it hasn't ended; oldest first."""
        with self.lock:
            return [{'seconds_ago': now - start, 'duration': None if end is None else end - start}
                    for start, end in self.dips]

    def run(self):
        while True:
            self.sample(time.monotonic())
            time.sleep(self.interval)


def find_voltage_alarm():
    for name_file in pathlib.Path('/sys/class/hwmon').glob('hwmon*/name'):
        if name_file.read_text().strip() == 'rpi_volt':
            return name_file.with_name('in0_lcrit_alarm')
    raise RuntimeError("no rpi_volt sensor found")


def check_server_flags(script_text, server_args):
    """Whether the display server is running with every --led-* flag in the start script: (ok, detail)."""
    wanted = [arg for arg in shlex.split(script_text, comments=True) if arg.startswith('--led-')]
    missing = [flag for flag in wanted if flag not in server_args]
    return not missing, 'not running with ' + ' '.join(missing) if missing else ' '.join(wanted)


def check_setup():
    """Whether each optimization documented in README.md is in place: (name, ok, detail)."""
    # pgrep and systemctl is-active signal "none found" and "not active" by exit status.
    server = subprocess.run(['pgrep', '-a', '-x', 'frame_server'], stdout=subprocess.PIPE, text=True).stdout
    if server:
        yield ('Display server flags', *check_server_flags(START_SCRIPT.read_text(), server.split()))
    else:
        yield 'Display server flags', False, 'frame_server is not running'

    isolated = pathlib.Path('/sys/devices/system/cpu/isolated').read_text().strip()
    yield 'CPU core 3 reserved', isolated == '3', f'isolated cores: {isolated or "none"}'

    audio = 'snd_bcm2835' in pathlib.Path('/proc/modules').read_text()
    yield 'Built-in audio disabled', not audio, 'snd_bcm2835 is ' + ('loaded' if audio else 'not loaded')

    eee = next(line.split(':')[1].strip() for line in output('ethtool', '--show-eee', 'eth0').splitlines()
               if 'EEE status' in line)
    yield 'Ethernet power saving off', eee == 'disabled', f'EEE status: {eee}'

    states = subprocess.run(['systemctl', 'is-active', *JITTERY_UNITS], stdout=subprocess.PIPE, text=True)
    active = [unit for unit, state in zip(JITTERY_UNITS, states.stdout.split(), strict=True) if state == 'active']
    yield 'Background services off', not active, 'running: ' + ', '.join(active) if active else 'none running'


def make_report(voltage):
    throttled = int(output('vcgencmd', 'get_throttled').split('=')[1], 16)
    temperature = pathlib.Path('/sys/class/thermal/thermal_zone0/temp').read_text()
    return {
        'dips': voltage.report(time.monotonic()),
        'throttled': bool(throttled & THROTTLED_BITS),
        'cpu_mhz': round(int(output('vcgencmd', 'measure_clock', 'arm').split('=')[1]) / 1e6),
        'temperature': int(temperature) / 1000,
        'checks': [{'name': name, 'ok': ok, 'detail': detail} for name, ok, detail in check_setup()],
    }


def main():
    voltage = VoltageMonitor(find_voltage_alarm())

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.sendall(json.dumps(make_report(voltage)).encode())

    socketserver.TCPServer.allow_reuse_address = True
    server = socketserver.TCPServer(('', PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    voltage.run()


if __name__ == '__main__':
    main()
