"""Health of the Raspberry Pi display, from its connection and from rpi/status_server.py."""
import atexit, collections, json, socket, threading, time
from .qt import QtCore
from .device_status import Detail, DeviceStatus, Level

STATUS_PORT = 1338
# The panels normally refresh at 65-72 Hz, and at about 30 Hz when the Pi is short of power.
MIN_REFRESH_RATE = 55
# Voltage dips are a warning for this long after they end, in seconds
RECENT_DIP = 600


def fetch_report(host, port, timeout=5.0):
    """Get a report from the Pi's status server. Raises OSError if there is no usable report."""
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with sock.makefile('rb') as stream:
            data = stream.read()
    if not data:
        raise ConnectionError("the status server sent no report; see its log on the Pi")
    try:
        return json.loads(data)
    except ValueError as exc:
        raise ConnectionError(f"unreadable report from the status server: {exc}") from exc


def clock_time(timestamp):
    return time.strftime('%H:%M:%S', time.localtime(timestamp))


def connection_details(connection_error, refresh_rate):
    if connection_error is not None:
        return [Detail('Display disconnected', connection_error, Level.ERROR)]
    details = [Detail('Display connected', 'receiving frames')]
    if refresh_rate is None:
        details.append(Detail('Refresh rate', 'not measured yet', Level.INFO))
    elif refresh_rate < MIN_REFRESH_RATE:
        details.append(Detail('Low refresh rate', f'{refresh_rate:.1f} Hz', Level.WARNING))
    else:
        details.append(Detail('Refresh rate', f'{refresh_rate:.1f} Hz'))
    return details


def dip_detail(dip):
    start = clock_time(time.time() - dip['seconds_ago'])
    if dip['duration'] is None:
        return Detail('Low supply voltage', f'since {start}; check the 5 V supply and its plug', Level.ERROR)
    recent = dip['seconds_ago'] - dip['duration'] < RECENT_DIP
    return Detail('Recent voltage dip' if recent else 'Earlier voltage dip',
                  f'{start}, for {dip["duration"]:.0f} s', Level.WARNING if recent else Level.INFO)


def report_details(report):
    """Details of a report from the Pi, newest voltage dip first."""
    details = [dip_detail(dip) for dip in reversed(report['dips'])]
    if not details:
        details.append(Detail('Supply voltage', 'no dips seen'))
    cpu = f'{report["cpu_mhz"]} MHz, {report["temperature"]:.0f} °C'
    details.append(Detail('CPU slowed down', cpu, Level.ERROR) if report['throttled'] else Detail('CPU', cpu))
    for check in report['checks']:
        if check['ok']:
            details.append(Detail(check['name'], check['detail']))
        else:
            details.append(Detail('Setup problem: ' + check['name'], check['detail'], Level.WARNING))
    details.append(Detail('Bonnet solder jumpers', "can't be checked from software", Level.INFO))
    return details


class RPiStatus(QtCore.QObject):
    """Polls the health of the display that an RPiRenderer draws on."""
    status_changed = QtCore.Signal(object)  # DeviceStatus
    poll_interval = 3.0

    def __init__(self, renderer, host, port=STATUS_PORT):
        super().__init__()
        self.renderer = renderer
        self.host = host
        self.port = port
        self.history = collections.deque(maxlen=20)  # (time, connected) at each change
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.poll_loop, daemon=True)
        self.thread.start()
        atexit.register(self.close)

    def poll_loop(self):
        try:
            while not self.stop.is_set():
                self.status_changed.emit(self.poll())
                self.stop.wait(self.poll_interval)
        except Exception as exc:
            # Don't leave the last status showing as if it were current.
            failure = Detail('Status monitoring failed', repr(exc), Level.ERROR)
            self.status_changed.emit(DeviceStatus('RPi display', [failure]))
            raise

    def poll(self):
        try:
            pi_details = report_details(fetch_report(self.host, self.port))
        except OSError as exc:
            pi_details = [Detail('No health report from the Pi', str(exc), Level.WARNING)]
        connection_error = self.renderer.connection_error
        details = connection_details(connection_error, self.renderer.sender.refresh_rate()) + pi_details

        connected = connection_error is None
        if not self.history or self.history[-1][1] != connected:
            self.history.append((time.time(), connected))
        for changed, was_connected in reversed(self.history):
            details.append(Detail('Connected' if was_connected else 'Disconnected', clock_time(changed), Level.INFO))
        return DeviceStatus('RPi display', details)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=1)
