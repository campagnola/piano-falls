"""Frame pacing for the Raspberry Pi display, against a stand-in for rpi/frame_server.cc,
and the scroller's song-time lookup that the renderer draws each frame for."""
import atexit
import math
import pathlib
import socket
import threading
import time
import types

import numpy as np
import pytest

from pianofalls.config import config
from pianofalls.display_model import DisplayModel
from pianofalls.musicxml import load_musicxml
from pianofalls.rpi_display import FrameSender, RPiRenderer
from pianofalls.scroller import TimeScroller


RESOLUTION = (4, 8)
FRAME_SIZE = RESOLUTION[0] * RESOLUTION[1] * 3


class FakeDisplayServer:
    """Like rpi/frame_server.cc: shows each frame at the next of a regular series of
    refreshes, then replies with the time it did. Times are time.perf_counter()."""

    def __init__(self, period, port=0):
        self.period = period
        self.start = time.perf_counter()
        self.shown = []  # (frame number, refresh time)
        self.listener = socket.create_server(('127.0.0.1', port))
        self.port = self.listener.getsockname()[1]
        self.conn = None
        self.replying = True
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        self.conn, _ = self.listener.accept()
        frames = self.conn.makefile('rb')
        while len(frame := frames.read(FRAME_SIZE)) == FRAME_SIZE:
            refreshes = math.ceil((time.perf_counter() - self.start) / self.period)
            refresh_time = self.start + refreshes * self.period
            time.sleep(max(0.0, refresh_time - time.perf_counter()))
            self.shown.append((int(frame[0]), refresh_time))
            if self.replying:
                self.conn.sendall(FrameSender.reply_format.pack(round(refresh_time * 1e9)))
        self.conn.close()

    def stop(self):
        """Close the connection and stop listening, as when the server exits."""
        self.listener.close()
        self.conn.shutdown(socket.SHUT_RDWR)
        self.thread.join(timeout=1)


@pytest.fixture
def rpi_config():
    config['rpi_display'] = {'ip_address': '127.0.0.1', 'port': 0,
                             'resolution': list(RESOLUTION), 'bounds': [0, 8]}
    yield
    config['rpi_display'] = None


@pytest.mark.parametrize('max_queued', [1, 2])
def test_frames_are_paced_by_the_display(rpi_config, max_queued):
    period = 0.01
    server = FakeDisplayServer(period)
    sender = FrameSender('127.0.0.1', server.port)
    sender.max_queued = max_queued
    sender.connect()

    predicted = []
    n_frames = 80
    for i in range(n_frames):
        assert sender.wait_until_ready(timeout=1)
        predicted.append(sender.next_display_time())
        sender.send_frame(np.full(RESOLUTION + (3,), i, dtype='uint8'))
    sender.close()
    server.thread.join(timeout=1)

    # every frame, then the blank frame from close()
    assert [n for n, t in server.shown] == list(range(n_frames)) + [0]
    shown_times = np.array([t for n, t in server.shown[:n_frames]])
    # Each frame is shown for exactly one refresh: the next frame is always waiting.
    assert np.allclose(np.diff(shown_times), period)
    assert sender.refresh_period() == pytest.approx(period, abs=1e-6)
    # Once the first frames have been shown, each frame's display time is predicted.
    assert np.allclose(predicted[10:], shown_times[10:], atol=0.5e-3)


def test_sender_waits_for_the_display(rpi_config):
    """At most max_queued frames are ever waiting to be shown."""
    period = 0.02
    server = FakeDisplayServer(period)
    sender = FrameSender('127.0.0.1', server.port)
    sender.connect()

    for i in range(sender.max_queued):
        assert sender.wait_until_ready(timeout=1)
        sender.send_frame(np.full(RESOLUTION + (3,), i, dtype='uint8'))
    # Not ready again until the first frame is shown, at the next refresh.
    assert not sender.wait_until_ready(timeout=0)
    assert sender.wait_until_ready(timeout=1)
    assert len(server.shown) == 1
    sender.close()


@pytest.fixture
def start_renderer(rpi_config, scroller, monkeypatch):
    """Return a function that starts an RPiRenderer, with short timeouts, for a given port."""
    monkeypatch.setattr(FrameSender, 'timeout', 0.3)
    monkeypatch.setattr(RPiRenderer, 'reconnect_interval', 0.1)
    monkeypatch.setattr(RPiRenderer, 'heartbeat_interval', 0.1)
    renderers = []

    def start(port):
        window = types.SimpleNamespace(display_model=scroller.display_model, scroller=scroller)
        renderers.append(RPiRenderer(window, FrameSender('127.0.0.1', port)))
        return renderers[-1]

    yield start
    for renderer in renderers:
        renderer.close()
        atexit.unregister(renderer.close)


def test_renderer_waits_for_the_server_to_start(start_renderer, wait_until):
    with socket.create_server(('127.0.0.1', 0)) as listener:
        port = listener.getsockname()[1]
    start_renderer(port)
    time.sleep(0.3)
    server = FakeDisplayServer(0.01, port)
    assert wait_until(lambda: server.shown)


def test_renderer_reconnects_after_the_server_restarts(start_renderer, wait_until):
    server = FakeDisplayServer(0.01)
    start_renderer(server.port)
    assert wait_until(lambda: server.shown)
    server.stop()
    restarted = FakeDisplayServer(0.01, server.port)
    assert wait_until(lambda: len(restarted.shown) > 3)


def test_renderer_reconnects_when_replies_stop(start_renderer, wait_until):
    """A Pi that loses power doesn't close the connection; it just goes silent."""
    server = FakeDisplayServer(0.01)
    start_renderer(server.port)
    assert wait_until(lambda: server.shown)
    server.listener.close()
    server.replying = False
    restarted = FakeDisplayServer(0.01, server.port)
    assert wait_until(lambda: len(restarted.shown) > 3)


def test_slow_rendering_is_not_a_lost_connection(rpi_config, monkeypatch):
    """Silence only counts while a frame is waiting to be shown."""
    monkeypatch.setattr(FrameSender, 'timeout', 0.1)
    server = FakeDisplayServer(0.01)
    sender = FrameSender('127.0.0.1', server.port)
    sender.connect()
    for i in range(3):
        sender.send_frame(np.full(RESOLUTION + (3,), i, dtype='uint8'))
        time.sleep(0.35)
        assert sender.wait_until_ready(timeout=1)
    sender.close()


def test_refresh_rate_is_measured_while_idle(start_renderer, wait_until):
    """Nothing on screen changes, so only heartbeats are sent."""
    server = FakeDisplayServer(0.02)
    renderer = start_renderer(server.port)
    assert wait_until(lambda: len(server.shown) > 8)
    assert renderer.sender.refresh_rate() == pytest.approx(50, abs=0.1)
    server.period = 0.04  # the Pi slows down
    assert wait_until(lambda: renderer.sender.refresh_rate() == pytest.approx(25, abs=0.1), timeout=6)


@pytest.fixture
def scroller(qapp):
    """A scroller playing tests/test.musicxml in tempo mode."""

    class SongInfoStub:
        filename = str(pathlib.Path(__file__).parent / 'test.musicxml')

        def get_song(self):
            return load_musicxml(self.filename)

    scroller = TimeScroller(DisplayModel())
    scroller.set_scroll_mode('tempo')
    scroller.set_song(SongInfoStub())
    yield scroller
    scroller.stop()


def test_time_at_follows_the_scroll(scroller):
    scroller.set_scroll_speed(0.5)
    scroller.set_scrolling(True)
    time.sleep(0.2)
    now = time.perf_counter()
    for lag in (0.003, 0.03, 0.1):
        assert scroller.time_at(now) - scroller.time_at(now - lag) == pytest.approx(0.5 * lag, abs=1e-4)
    assert scroller.time_at(time.perf_counter()) == pytest.approx(scroller.current_time, abs=0.005)


def test_time_at_does_not_reach_back_across_a_seek(scroller):
    scroller.set_scrolling(True)
    time.sleep(0.1)
    before_seek = time.perf_counter()
    scroller.set_time(10)
    time.sleep(0.05)
    assert scroller.time_at(before_seek) >= 10
