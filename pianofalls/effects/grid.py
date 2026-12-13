import math
import numpy as np
from .base import Effect, KEYS


def _interpolation_matrix(positions, n):
    """Weights (len(positions), n) that linearly interpolate n samples, at 0 .. n-1, to
    positions given in samples. Positions more than half a sample outside get nothing."""
    weights = np.zeros((len(positions), n))
    clipped = np.clip(positions, 0, n - 1)
    below = np.minimum(np.floor(clipped).astype(int), max(n - 2, 0))
    above = np.minimum(below + 1, n - 1)
    fraction = clipped - below
    index = np.arange(len(positions))
    np.add.at(weights, (index, below), 1 - fraction)
    np.add.at(weights, (index, above), fraction)
    weights[(positions < -0.5) | (positions > n - 0.5)] = 0
    return weights


class Grid:
    """A simulation grid of square cells ``spacing`` keyboard units wide, spanning the
    keyboard. Row 0 lies along the keyboard's edge and rows go up; ``margin`` extra rows
    continue above the top of the frame, out of view.
    """

    def __init__(self, canvas, spacing, margin=0):
        self.spacing = spacing
        visible_rows = math.ceil(canvas.rows / canvas.scale / spacing)
        self.shape = (visible_rows + margin, math.ceil(88 / spacing))
        # Each pixel's centre, in cells
        col_x = (np.arange(canvas.cols) + 0.5 - canvas.left) / canvas.scale / spacing - 0.5
        row_y = (canvas.rows - np.arange(canvas.rows) - 0.5) / canvas.scale / spacing - 0.5
        self._across = _interpolation_matrix(col_x, self.shape[1]).T
        self._up = _interpolation_matrix(row_y, self.shape[0])

    def key_cells(self, key):
        """The (left, right) edges of key 0-87, in cells (floats)."""
        spec = KEYS[key]
        return spec['x_pos'] / self.spacing, (spec['x_pos'] + spec['width']) / self.spacing

    def key_center(self, key):
        """The centre of key 0-87, as a column index (float): cell j's centre is at j."""
        return sum(self.key_cells(key)) / 2 - 0.5

    def to_canvas(self, field):
        """A field on the grid, interpolated to the canvas's (rows, cols)."""
        return self._up @ field @ self._across


class GridEffect(Effect):
    """An effect simulated on a Grid, one step per frame."""
    # Longest simulation step. A display that stalls for longer slows the simulation
    # rather than making it take one huge step.
    max_step = 0.05

    def __init__(self, canvas, spacing, margin=0):
        super().__init__(canvas)
        self.grid = Grid(canvas, spacing, margin)
        self.last_time = None

    def step_time(self, t):
        """Seconds to simulate to reach the frame at time t."""
        if self.last_time is None:
            self.last_time = t
        # A display's predicted frame times can step back slightly as its clock estimate
        # improves; the simulation then waits for time to catch up.
        dt = min(max(t - self.last_time, 0.0), self.max_step)
        self.last_time = max(t, self.last_time)
        return dt
