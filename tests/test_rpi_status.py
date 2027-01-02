"""Health reports from the Raspberry Pi display, and the indicator that shows them."""
import atexit
import importlib.util
import json
import pathlib
import socketserver
import threading
import types

import pytest

from pianofalls.device_status import DeviceStatusButton, Level
from pianofalls.rpi_status import RPiStatus

RPI_DIR = pathlib.Path(__file__).parent.parent / 'rpi'


def healthy_report():
    return {'dips': [], 'throttled': False, 'cpu_mhz': 1800, 'temperature': 45.0,
            'checks': [{'name': 'CPU core 3 reserved', 'ok': True, 'detail': 'isolated cores: 3'}]}


@pytest.fixture
def pi():
    """A stand-in for rpi/status_server.py, serving the first pi.length bytes of pi.report."""
    state = types.SimpleNamespace(report=healthy_report(), length=None)

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.sendall(json.dumps(state.report).encode()[:state.length])

    with socketserver.TCPServer(('127.0.0.1', 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        state.port = server.server_address[1]
        yield state
        server.shutdown()


@pytest.fixture
def renderer():
    sender = types.SimpleNamespace(refresh_rate=lambda: 72.0)
    return types.SimpleNamespace(connection_error=None, sender=sender)


@pytest.fixture
def monitor(pi, renderer, qapp, monkeypatch):
    monkeypatch.setattr(RPiStatus, 'poll_interval', 0.05)
    monitor = RPiStatus(renderer, '127.0.0.1', pi.port)
    yield monitor
    monitor.close()
    atexit.unregister(monitor.close)


def dip(seconds_ago, duration):
    return {'seconds_ago': seconds_ago, 'duration': duration}


@pytest.mark.parametrize('change, level, summary', [
    ({}, Level.OK, 'Working normally'),
    ({'dips': [dip(20, None)], 'throttled': True}, Level.ERROR, 'Low supply voltage, CPU slowed down'),
    ({'dips': [dip(60, 6)]}, Level.WARNING, 'Recent voltage dip'),
    ({'dips': [dip(7200, 6)]}, Level.OK, 'Working normally'),
    ({'checks': [{'name': 'CPU core 3 reserved', 'ok': False, 'detail': 'isolated cores: none'}]},
     Level.WARNING, 'Setup problem: CPU core 3 reserved'),
])
def test_report_from_the_pi(pi, monitor, change, level, summary):
    pi.report = healthy_report() | change
    status = monitor.poll()
    assert (status.level, status.summary) == (level, summary)


def test_low_refresh_rate(monitor, renderer):
    renderer.sender.refresh_rate = lambda: 30.0
    status = monitor.poll()
    assert (status.level, status.summary) == (Level.WARNING, 'Low refresh rate')


def test_indicator_follows_the_connection(monitor, renderer, wait_until):
    button = DeviceStatusButton(monitor)
    assert wait_until(lambda: button.toolTip() == 'RPi display: Working normally')
    renderer.connection_error = 'timed out'
    assert wait_until(lambda: button.toolTip() == 'RPi display: Display disconnected')
    history = [d.label for d in monitor.poll().details if d.label in ('Connected', 'Disconnected')]
    assert history == ['Disconnected', 'Connected']


def test_missing_status_server_is_reported(monitor):
    monitor.port = 1  # nothing listens here
    status = monitor.poll()
    assert (status.level, status.summary) == (Level.WARNING, 'No health report from the Pi')


@pytest.mark.parametrize('length', [0, 20])
def test_incomplete_report_is_reported(pi, monitor, length):
    pi.length = length
    status = monitor.poll()
    assert (status.level, status.summary) == (Level.WARNING, 'No health report from the Pi')


@pytest.mark.filterwarnings('ignore::pytest.PytestUnhandledThreadExceptionWarning')
def test_monitoring_failure_is_shown(pi, monitor, wait_until):
    """For example, a status server whose reports lack something this version expects."""
    button = DeviceStatusButton(monitor)
    assert wait_until(lambda: button.toolTip() == 'RPi display: Working normally')
    del pi.report['cpu_mhz']
    assert wait_until(lambda: button.toolTip() == 'RPi display: Status monitoring failed')


@pytest.fixture(scope='module')
def status_server():
    spec = importlib.util.spec_from_file_location('status_server', RPI_DIR / 'status_server.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_voltage_dips_are_recorded(status_server, tmp_path):
    alarm = tmp_path / 'alarm'
    voltage = status_server.VoltageMonitor(alarm)
    # The dips at 10 s and 14 s are close enough to count as one.
    for now, low in [(0, 0), (10, 1), (12, 0), (14, 1), (15, 0), (40, 1)]:
        alarm.write_text(f'{low}\n')
        voltage.sample(now)
    assert voltage.report(42) == [dip(32, 5), dip(2, None)]


def test_server_flags_are_checked_against_the_start_script(status_server):
    script = (RPI_DIR / 'start_piano_server.sh').read_text()
    ok, flags = status_server.check_server_flags(script, [])
    assert not ok
    running = flags.removeprefix('not running with ').split()
    assert '--led-slowdown-data=7' in running
    assert status_server.check_server_flags(script, running)[0]
    assert not status_server.check_server_flags(script, running[1:])[0]
