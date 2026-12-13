"""Antialiased drawing onto uint8 RGB frames (rows, cols, 3). Colors are added to the
frame, saturating at 255."""
import numba
import numpy as np


@numba.jit(nopython=True, cache=True)
def draw_interpolated_line(frame, row, col1, col2, color, gamma=0.5):
    irow = int(row)
    row_fraction = row % 1
    if 0 <= irow < frame.shape[0]:
        frame[irow, col1:col2] = np.clip(frame[irow, col1:col2].astype('int16') + color * (1 - row_fraction)**gamma, 0, 255).astype('uint8')
    if 0 <= irow + 1 < frame.shape[0]:
        frame[irow+1, col1:col2] = np.clip(frame[irow+1, col1:col2].astype('int16') + color * row_fraction**gamma, 0, 255).astype('uint8')
    return (irow, irow+1), (1-row_fraction, row_fraction)


@numba.jit(nopython=True, cache=True)
def draw_interpolated_box(frame, y1, y2, col1, col2, colors, gamma=0.5):
    """
    Row1 and row2 are floats representing the top and bottom of the box to draw.
    Example: 
    row1 = 1.3, row2 = 3.7
    [ 0 | 1 | 2 | 3 | 4 | 5 ]
         ^y1       ^y2
        ^start_row  ^end_row 
    """
    for row in range(int(y1), int(y2)+1):
        if row < 0 or row >= frame.shape[0]:
            continue
        draw_amount = 1
        if row <= y1:
            draw_amount -= y1 - row
        if y2 < row + 1:
            draw_amount -= (row + 1) - y2
        if draw_amount <= 0:
            continue
        frac_across = max(0.0, min(1.0, (row - y1) / (y2 - y1)))
        color = colors[0] * (1 - frac_across) + colors[1] * frac_across
        draw_row = frame[row, col1:col2]
        applied_color = (color * draw_amount**gamma)
        for i in range(draw_row.shape[0]):
            for j in range(draw_row.shape[1]):
                draw_row[i, j] = min(255, max(0, draw_row[i, j] + applied_color[j]))


@numba.jit(nopython=True, cache=True)
def add_image(frame, image):
    """Add an RGB image of the frame's shape to it."""
    rows, cols, channels = frame.shape
    for i in range(rows):
        for j in range(cols):
            for c in range(channels):
                frame[i, j, c] = min(255, frame[i, j, c] + max(0, image[i, j, c]))
