#!/usr/bin/env python3
"""Stream a test pattern covering the whole panel chain to the display server.

See README.md ("Test the panels") for what it should look like.
"""
import argparse, colorsys, socket, time

ROWS, COLS, PANEL = 64, 512, 64
LEVEL = 160  # keeps the total current draw modest

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('host', nargs='?', default='127.0.0.1')
parser.add_argument('port', nargs='?', type=int, default=1337)
parser.add_argument('--fps', type=float, default=30)
args = parser.parse_args()


def set_px(buf, x, y, rgb):
    i = (y * COLS + x) * 3
    buf[i:i + 3] = bytes(rgb)


base = bytearray(ROWS * COLS * 3)
for p in range(COLS // PANEL):
    x0 = p * PANEL
    color = [int(c * LEVEL) for c in colorsys.hsv_to_rgb(p / 8, 1, 1)]
    for i in range(PANEL):
        set_px(base, x0 + i, 0, color)
        set_px(base, x0 + i, ROWS - 1, color)
        set_px(base, x0, i, color)
        set_px(base, x0 + PANEL - 1, i, color)
    for d in range(p + 1):
        set_px(base, x0 + 3 + 3 * d, 3, (LEVEL, LEVEL, LEVEL))
for x in range(COLS):
    color = [int(c * LEVEL) for c in colorsys.hsv_to_rgb(x / COLS, 1, 1)]
    for y in range(20, 32):
        set_px(base, x, y, color)
    for y in range(40, 52):  # checkerboard: the content most sensitive to GPIO timing
        if (x + y) % 2:
            set_px(base, x, y, (LEVEL, LEVEL, LEVEL))

sock = socket.create_connection((args.host, args.port))
replies = sock.makefile('rb')
frame_time = 1 / args.fps
x = 0
while True:
    start = time.perf_counter()
    frame = bytearray(base)
    for y in range(ROWS):
        set_px(frame, x, y, (255, 255, 255))
    sock.sendall(frame)
    replies.read(8)  # the time the frame was shown; reading it keeps replies from piling up
    x = (x + 4) % COLS
    time.sleep(max(0.0, frame_time - (time.perf_counter() - start)))
