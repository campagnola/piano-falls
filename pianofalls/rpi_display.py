import socket, threading, time, atexit, collections, errno, math, statistics, struct
import numpy as np
import pyqtgraph as pg
from .qt import QtGui, QtCore
from .config import config
from .keyboard import Keyboard
from .song import Note, Barline
from .pixel_draw import draw_interpolated_line, draw_interpolated_box
from .effects.base import Canvas
from .effects.layer import EffectLayer


def interpolate_frames(frame1, frame2, s, gamma=0.5):
    """Interpolate between two frames using gamma correction
    When s=0, the output is frame1; when s=1, the output is frame2"""
    interp = frame1 * (1 - s)**gamma + frame2 * s**gamma
    return np.clip(interp, 0, 255).astype('uint8')


class FrameSender:
    """Streams frames to the display server on the Raspberry Pi (rpi/frame_server.cc).

    The server shows each frame for exactly one panel refresh and replies with the time,
    on the Pi's clock, at which the frame went on the panels. From these replies the
    sender knows how many frames are still waiting on the Pi, measures the refresh period,
    and predicts when the next frame sent will be shown.

    connect(), wait_until_ready() and send_frame() raise ConnectionError if the Pi can't be
    reached or stops replying. After disconnect(), connect() can be called again.
    """
    # Frames sent but not yet shown. With 2, one frame waits on the Pi for the next refresh
    # while the one after it is rendered and sent, so each frame has about two refresh
    # periods to arrive.
    max_queued = 2
    # Number of recent replies used to measure the refresh period and the clock offset.
    history_length = 128
    # Measure the refresh period from replies this recent, in seconds
    refresh_window = 3.0
    # Frames shown further apart than this (in seconds) were sent apart, and say nothing
    # about the refresh period.
    max_refresh_period = 0.1
    # Seconds without progress (connecting, sending, or a reply to a waiting frame) after
    # which the connection counts as lost. A Pi that loses power doesn't close the connection.
    timeout = 2.0
    # Each reply: when the frame was shown, in nanoseconds of the Pi's CLOCK_MONOTONIC
    reply_format = struct.Struct('<q')

    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.sock = None
        self.reply_thread = None
        self.cond = threading.Condition()
        self._reset()

    def _reset(self):
        """Clear all per-connection state."""
        self.closing = False
        self.error = None  # the ConnectionError that ended the connection
        self.waiting_since = None  # when the oldest queued frame began waiting for its reply
        self.queued = 0  # frames sent and not yet shown
        self.last_shown = None  # Pi time at which the last frame was shown
        self.intervals = collections.deque(maxlen=self.history_length)  # (time shown, time since previous frame)
        # Host time minus Pi time, measured as each reply arrives. The smallest value has
        # the least network and scheduling delay.
        self.clock_offsets = collections.deque(maxlen=self.history_length)

    def connect(self):
        self._reset()
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise ConnectionError(str(exc)) from exc
        # Without this, the end of a frame can wait for the server's acknowledgement of the
        # previous packets (Nagle's algorithm).
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.reply_thread = threading.Thread(target=self._receive_replies, daemon=True)
        self.reply_thread.start()

    def wait_until_ready(self, timeout):
        """Wait until fewer than max_queued frames are waiting to be shown.

        Returns False if the timeout expired first.
        """
        with self.cond:
            ready = self.cond.wait_for(
                lambda: self.error is not None or self.queued < self.max_queued, timeout)
            if self.error is not None:
                raise self.error
            return ready

    def send_frame(self, frame):
        with self.cond:
            if self.queued == 0:
                self.waiting_since = time.perf_counter()
            self.queued += 1
        try:
            self.sock.sendall(frame)
        except OSError as exc:
            raise ConnectionError(str(exc)) from exc

    def refresh_period(self):
        """Measured panel refresh period in seconds (1/60 until measured)."""
        rate = self.refresh_rate()
        return 1 / 60 if rate is None else 1 / rate

    def refresh_rate(self):
        """Measured panel refresh rate in Hz, or None until measured."""
        with self.cond:
            if not self.intervals:
                return None
            # Frames are shown a whole number of refreshes apart; the closest, exactly one.
            intervals = [interval for _, interval in self.intervals]
            shortest = min(intervals)
            return 1 / statistics.median(i for i in intervals if i < 1.5 * shortest)

    def next_display_time(self):
        """Host time (time.perf_counter) at which the next frame sent will be shown."""
        with self.cond:
            now = time.perf_counter()
            if self.last_shown is None:
                return now
            last_shown = self.last_shown + min(self.clock_offsets)
            period = self.refresh_period()
            # Shown right after the queued frames, or at the next refresh if none are queued.
            refreshes = max(self.queued + 1, math.floor((now - last_shown) / period) + 1)
            return last_shown + refreshes * period

    def _receive_replies(self):
        try:
            while (reply := self._read_reply()) is not None:
                received = time.perf_counter()
                shown = self.reply_format.unpack(reply)[0] * 1e-9
                with self.cond:
                    if self.last_shown is not None and shown - self.last_shown < self.max_refresh_period:
                        self.intervals.append((shown, shown - self.last_shown))
                        while self.intervals[0][0] < shown - self.refresh_window:
                            self.intervals.popleft()
                    self.clock_offsets.append(received - shown)
                    self.last_shown = shown
                    self.queued -= 1
                    self.waiting_since = received
                    self.cond.notify_all()
            if not self.closing:
                raise ConnectionError("the display server closed the connection")
        except OSError as exc:
            with self.cond:
                self.error = ConnectionError(str(exc))
                self.cond.notify_all()

    def _read_reply(self):
        """The next reply, or None if the server closed the connection."""
        reply = b''
        while len(reply) < self.reply_format.size:
            try:
                data = self.sock.recv(self.reply_format.size - len(reply))
            except socket.timeout:
                with self.cond:
                    overdue = (self.queued > 0
                               and time.perf_counter() - self.waiting_since > self.timeout)
                if overdue:
                    raise ConnectionError("the display server stopped replying")
                continue  # nothing was due
            if not data:
                return None
            reply += data
        return reply

    def disconnect(self):
        """Drop the connection, if there is one, without blanking the display."""
        if self.sock is None:
            return
        self.closing = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the reply thread
        except OSError as exc:
            if exc.errno != errno.ENOTCONN:  # the connection may already be gone
                raise
        self.reply_thread.join()
        self.sock.close()
        self.sock = None

    def close(self):
        """Blank the display and disconnect. Call only once no more frames are being sent."""
        if self.sock is None or self.error is not None:
            self.disconnect()  # no connection to send the blank frame on
            return
        self.closing = True
        rows, cols = config['rpi_display']['resolution']
        self.send_frame(np.zeros((rows, cols, 3), dtype='uint8'))
        # The server closes its end once it has shown the blank frame.
        self.sock.shutdown(socket.SHUT_WR)
        self.reply_thread.join(timeout=1)
        self.disconnect()
        if self.error is not None:
            raise self.error  # the blank frame may not have been shown


class RPiRenderer:
    # Seconds between attempts to connect to the Pi
    reconnect_interval = 3.0
    # Longest time between frames, even if nothing changed. The replies show that the Pi is
    # still there.
    heartbeat_interval = 1.0
    # Sent back to back, because only consecutive frames measure the refresh period
    heartbeat_frames = 2

    def __init__(self, mainwindow, sender):
        self.display_model = mainwindow.display_model
        self.scroller = mainwindow.scroller
        self.zoom = 1
        # Vertical offset of the play line from the bottom, in seconds at zoom=1.
        # Mirrors the same setting used by the Qt Waterfall.
        self.play_line_seconds = 0.0
        self.sender = sender
        self.need_update = True  # Start dirty to render initial frame
        rows, cols = config['rpi_display']['resolution']
        first_col, last_col = config['rpi_display']['bounds']
        self.canvas = Canvas(rows, cols, first_col, (last_col - first_col) / 88)
        self.effect_layer = EffectLayer(self.canvas)
        self.connection_error = "not connected yet"  # why there is no connection, or None
        self.stop = threading.Event()

        # Connect to display model signals
        mainwindow.display_model.display_events_changed.connect(self.update)  # Song, colors, modes changed
        mainwindow.display_model.played_states_changed.connect(self.update)  # Note played states changed

        self.render_thread = threading.Thread(target=self.render_loop, daemon=True)
        self.render_thread.start()
        atexit.register(self.close)

    def connect_midi_input(self, midi_input):
        midi_input.message.connect(self.on_midi_message)

    def on_midi_message(self, midi_input, msg):
        self.effect_layer.midi_message(msg)

    def update(self):
        """Mark that the display needs updating."""
        self.need_update = True

    def set_zoom(self, zoom):
        self.zoom = zoom
        self.update()

    def set_play_line(self, seconds: float):
        """Set the play line offset from the bottom, in seconds at zoom=1."""
        self.play_line_seconds = seconds
        self.update()

    def time_range_at(self, song_time):
        """The (start, stop) song times shown when the play line is at song_time."""
        # play_line_seconds / zoom seconds of past content appear below the play line.
        start = song_time - self.play_line_seconds / self.zoom
        return (start, start + 3 / self.zoom)

    def render_frame(self, time_range):
        rows, cols = self.canvas.rows, self.canvas.cols
        first_col = self.canvas.left
        frame = np.zeros((rows, cols, 3), dtype='uint8')

        display_events = self.display_model.get_visible_events(time_range)

        row_scale = rows / (time_range[1] - time_range[0])  # pixels per second
        col_scale = self.canvas.scale  # pixels per keyboard unit

        # how many pixels have we moved to account for start of time range (float)
        y_pixel_offset = time_range[0] * row_scale

        # Render barlines first
        for display_evt in display_events:
            if isinstance(display_evt.event, Barline):
                start_y_pixel = y_pixel_offset + frame.shape[0] - (row_scale * display_evt.y_start)
                draw_interpolated_line(frame, start_y_pixel-1, 0, frame.shape[1], np.array([12, 12, 12]))

        # Render notes
        for display_evt in display_events:
            if not isinstance(display_evt.event, Note):
                continue

            # Use pre-computed geometry and color from DisplayEvent
            color = np.array(display_evt.color)
            start_y_pixel = y_pixel_offset + frame.shape[0] - (row_scale * display_evt.y_start)
            stop_y_pixel = start_y_pixel - max(1, row_scale * display_evt.height)

            w = int(display_evt.width * col_scale)
            x1 = first_col + int(display_evt.x_pos * col_scale)
            x2 = x1 + w

            draw_interpolated_box(frame, stop_y_pixel, start_y_pixel, x1, x2, (color*0.25, color))

            # Get played state from the source event (not cached in DisplayEvent)
            if not display_evt.event.played:
                draw_interpolated_line(frame, start_y_pixel-1, x1, x2, np.array([255, 255, 255]))

        # Draw the play line. The visible range spans 3/zoom seconds; the play line
        # sits at play_line_seconds/3 of total height from the bottom, independent of zoom.
        play_line_row = int(round(rows * (1 - self.play_line_seconds / 3)))
        if 0 <= play_line_row < rows:
            frame[play_line_row, 0:frame.shape[1]] = np.clip(
                frame[play_line_row, 0:frame.shape[1]].astype('int16') + 50, 0, 255
            ).astype('uint8')

        return frame

    def render_loop(self):
        """Stream frames to the Pi, reconnecting whenever the connection fails."""
        while not self.stop.is_set():
            try:
                self.sender.connect()
                print("Connected to the RPi display")
                self.connection_error = None
                self.stream_frames()
            except ConnectionError as exc:
                if str(exc) != self.connection_error:
                    self.connection_error = str(exc)
                    print(f"RPi display unavailable: {exc}; "
                          f"retrying every {self.reconnect_interval:g} s")
                self.sender.disconnect()
                self.stop.wait(self.reconnect_interval)
            except Exception as exc:
                self.connection_error = f"rendering failed: {exc!r}"
                raise

    def stream_frames(self):
        """Render and send a frame whenever the Pi has room for one, until stopped."""
        sent_range = None
        sent_time = -math.inf
        frames_due = 0  # left to send in the current heartbeat
        while not self.stop.is_set():
            if not self.sender.wait_until_ready(timeout=0.1):
                continue
            # Draw the song as it was max_queued refreshes before the frame is shown: the
            # scroller has (nearly) reached that time, so time_at() barely extrapolates, and
            # consecutive frames still step by exactly one refresh period.
            lag = self.sender.max_queued * self.sender.refresh_period()
            display_time = self.sender.next_display_time()
            song_time = self.scroller.time_at(display_time - lag)
            time_range = self.time_range_at(song_time)
            if time.perf_counter() - sent_time > self.heartbeat_interval:
                frames_due = self.heartbeat_frames
            # Only render and send if something changed (effects change every frame) or for
            # a heartbeat
            if (time_range == sent_range and not self.need_update
                    and not self.effect_layer.active and frames_due == 0):
                time.sleep(0.005)
                continue
            frames_due = max(0, frames_due - 1)
            self.need_update = False
            sent_range = time_range
            frame = self.render_frame(time_range)
            self.effect_layer.draw(frame, display_time)
            self.sender.send_frame(frame)
            sent_time = time.perf_counter()

    def close(self):
        self.stop.set()
        # Connecting or sending can block for up to sender.timeout.
        self.render_thread.join(timeout=self.sender.timeout + 1)
        if self.render_thread.is_alive():
            # Sending the blank frame now could interleave with a frame still being sent.
            raise RuntimeError("RPi render thread did not stop; not blanking the display")
        self.sender.close()


class GraphicsViewUpdateWatcher(QtCore.QObject):
    """Every time a GraphicsView is repainted, emit a signal with the new frame.
    """
    new_frame = QtCore.Signal(object)

    def __init__(self, view):
        super().__init__()
        self.resolution = config['rpi_display']['resolution']
        self.view = view
        self.timer = QtCore.QTimer()
        # use qt event filter to detect when view is repainted
        view.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        try:
            if obj == self.view.viewport() and event.type() == QtCore.QEvent.Paint:
                self.timer.singleShot(0, self.emit_frame)
        except RuntimeError:
            pass  # exit error
        return False
    
    def emit_frame(self):
        img = self.render_frame_from_scene()
        self.new_frame.emit(img)

    def render_frame_from_screenshot(self):
        rows, cols = self.resolution
        frame = self.view.grab().toImage()
        array = ndarray_from_qimage(frame)[..., :3]
        return self.new_frame.emit(array[:rows, :cols].copy())

    def render_frame_from_scene(self):
        rows, cols = self.resolution
        source_rect = self.view.waterfall.sceneBoundingRect()
        source_rect.setLeft(-2)
        source_rect.setRight(source_rect.right() + 2)
        source_rect.setTop(source_rect.bottom() - source_rect.width() * rows / cols)
        return render_scene_to_rgb_bytes(self.view.scene, source_rect, cols, rows)


def render_scene_to_rgb_bytes(scene, source_rect, width, height):
    # Create a QImage with the specified size and format
    image = QtGui.QImage(width, height, QtGui.QImage.Format_RGB888)
    
    # Fill the image with white (optional)
    image.fill(QtCore.Qt.black)
    
    # Create a QPainter to paint on the QImage
    painter = QtGui.QPainter(image)

    # Render the specified region of the scene into the QImage
    target_rect = QtCore.QRectF(0, 0, width, height)
    scene.render(painter, target_rect, source_rect)
    
    # End the painting
    painter.end()
    
    # Extract the 8-bit RGB values
    ptr = image.bits()
    ptr.setsize(image.sizeInBytes())
    
    arr = np.array(ptr).reshape((height, image.bytesPerLine()))[:, :width * 3].reshape((height, width, 3))
    return np.ascontiguousarray(arr)


def ndarray_from_qimage(qimg):
    img_ptr = qimg.bits()

    if img_ptr is None:
        raise ValueError("Null QImage not supported")

    h, w = qimg.height(), qimg.width()
    bpl = qimg.bytesPerLine()
    depth = qimg.depth()
    logical_bpl = w * depth // 8

    # sizeInBytes() was introduced in Qt 5.10
    # however PyQt5 5.12 will fail with:
    #   "TypeError: QImage.sizeInBytes() is a private method"
    # note that sizeInBytes() works fine with:
    #   PyQt5 5.15, PySide2 5.12, PySide2 5.15
    img_ptr.setsize(h * bpl)

    memory = np.frombuffer(img_ptr, dtype=np.ubyte).reshape((h, bpl))
    memory = memory[:, :logical_bpl]

    if depth in (8, 24, 32):
        dtype = np.uint8
        nchan = depth // 8
    elif depth in (16, 64):
        dtype = np.uint16
        nchan = depth // 16
    else:
        raise ValueError("Unsupported Image Type")

    shape = h, w
    if nchan != 1:
        shape = shape + (nchan,)
    arr = memory.view(dtype).reshape(shape)
    return arr.copy()

