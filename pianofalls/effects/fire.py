import math
import numba
import numpy as np
from ..params import Param
from ..pixel_draw import add_image
from .grid import GridEffect

DEFAULT_CONFIG = {
    'effect_fire_brightness': 1.0,
    'effect_fire_rise': 120.0,
    'effect_fire_cooling': 3.0,
    'effect_fire_turbulence': 30.0,
    'effect_fire_fade': 0.5,
    'effect_fire_sustain': 0.8,
}

# Black through red, orange and yellow to white, indexed by temperature * 255
FIRE_COLORS = (np.clip(np.linspace(0, 3, 256)[:, None] - np.arange(3)[None, :], 0, 1) * 255).astype(np.uint8)
# Decay rate (per second) of the air's velocity, so the gas slows once it cools
DRAG = 1.0
# Rows along the keyboard edge that pressed keys heat
SOURCE_ROWS = 2
# Upward speed, in keyboard units per second, of the air leaving a key at full loudness
JET_SPEED = 20.0
# Random sideways speed of the air leaving a key, as a fraction of its upward speed
JITTER = 0.5
# Pressure solver iterations per step
PRESSURE_ITERATIONS = 20


class Fire(GridEffect):
    """Flames: pressed keys heat the air above them, which rises, swirls and cools.

    The air is a simplified incompressible fluid on a grid (semi-Lagrangian advection, a
    pressure projection and vorticity confinement). The keyboard edge and the sides are
    walls; the top is open.
    """
    label = 'Fire'
    params = [
        Param('brightness', 'effect_fire_brightness', 'Brightness', 0.0, 5.0, 0.1),
        Param('rise', 'effect_fire_rise', 'Rise', 0.0, 200.0, 5.0, decimals=0,
              tooltip='Buoyancy of hot air, in keyboard units per second squared'),
        Param('cooling', 'effect_fire_cooling', 'Cooling (/s)', 0.0, 20.0, 0.1, decimals=1,
              tooltip='How fast the flames cool: higher makes them shorter'),
        Param('turbulence', 'effect_fire_turbulence', 'Turbulence', 0.0, 50.0, 0.5, decimals=1,
              tooltip='Strength of the swirls (vorticity confinement)'),
        Param('fade', 'effect_fire_fade', 'Fade time (s)', 0.05, 10.0, 0.05),
        Param('sustain', 'effect_fire_sustain', 'Sustain', 0.0, 1.0, 0.05,
              tooltip='How much holding the key keeps it burning: 0 not at all, 1 until release'),
    ]

    def __init__(self, canvas, brightness, rise, cooling, turbulence, fade, sustain):
        super().__init__(canvas, spacing=0.5)
        self.brightness = brightness
        self.rise = rise
        self.cooling = cooling
        self.turbulence = turbulence
        self.fade = fade
        self.sustain = sustain

        shape = self.grid.shape
        self.temperature = np.zeros(shape)
        self.u = np.zeros(shape)  # velocity across, units per second
        self.v = np.zeros(shape)  # velocity up
        self.pressure = np.zeros(shape)  # kept between steps as the solver's first guess
        self.scratch = np.zeros(shape)
        self.random = np.random.default_rng()

    def draw(self, frame, t):
        dt = self.step_time(t)
        self._heat(t)
        self._step(dt)
        temperature = self.grid.to_canvas(self.temperature) * self.brightness
        add_image(frame, FIRE_COLORS[np.clip(temperature * 255, 0, 255).astype(int)])

    def _heat(self, t):
        """Heat the air above each sounding key to its loudness, flickering, and blow it upward."""
        for key, amplitude in zip(*self.keys.sounding(t, self.fade, self.sustain)):
            left, right = self.grid.key_cells(key)
            source = np.s_[:SOURCE_ROWS, math.floor(left):math.ceil(right)]
            shape = self.temperature[source].shape
            flicker = self.random.uniform(0.6, 1.0, shape)
            self.temperature[source] = np.maximum(self.temperature[source], amplitude * flicker)
            jet = amplitude * JET_SPEED
            self.v[source] = np.maximum(self.v[source], jet)
            self.u[source] += self.random.normal(0, JITTER * jet, shape)

    def _step(self, dt):
        cells = dt / self.grid.spacing  # converts velocities to cells per step
        self.v += dt * self.rise * self.temperature
        _confine_vorticity(self.u, self.v, self.turbulence * dt, self.scratch)
        u, v = self.u.copy(), self.v.copy()
        _advect(u, u, v, cells, self.u)
        _advect(v, u, v, cells, self.v)
        _project(self.u, self.v, self.pressure, self.scratch, PRESSURE_ITERATIONS)
        temperature = self.temperature.copy()
        _advect(temperature, self.u, self.v, cells, self.temperature)
        self.temperature *= math.exp(-self.cooling * dt)
        drag = math.exp(-DRAG * dt)
        self.u *= drag
        self.v *= drag


@numba.njit(cache=True)
def _sample(field, y, x):
    """Bilinear sample of field at row y, column x (floats), clamped to its edges."""
    rows, cols = field.shape
    y = min(max(y, 0.0), rows - 1.0)
    x = min(max(x, 0.0), cols - 1.0)
    i = min(int(y), rows - 2)
    j = min(int(x), cols - 2)
    fy = y - i
    fx = x - j
    return ((field[i, j] * (1 - fx) + field[i, j + 1] * fx) * (1 - fy)
            + (field[i + 1, j] * (1 - fx) + field[i + 1, j + 1] * fx) * fy)


@numba.njit(cache=True)
def _advect(field, u, v, cells, out):
    """Move field along the velocity (u, v) for one step; ``cells`` converts velocity to
    cells moved. out must not be field."""
    rows, cols = field.shape
    for i in range(rows):
        for j in range(cols):
            out[i, j] = _sample(field, i - cells * v[i, j], j - cells * u[i, j])


@numba.njit(cache=True)
def _confine_vorticity(u, v, strength, curl):
    """Push the velocity around its swirls, restoring the small eddies that advection blurs away."""
    rows, cols = u.shape
    curl[:] = 0
    for i in range(1, rows - 1):
        for j in range(1, cols - 1):
            curl[i, j] = 0.5 * ((v[i, j + 1] - v[i, j - 1]) - (u[i + 1, j] - u[i - 1, j]))
    for i in range(2, rows - 2):
        for j in range(2, cols - 2):
            gx = 0.5 * (abs(curl[i, j + 1]) - abs(curl[i, j - 1]))
            gy = 0.5 * (abs(curl[i + 1, j]) - abs(curl[i - 1, j]))
            norm = math.sqrt(gx * gx + gy * gy) + 1e-9
            u[i, j] += strength * gy / norm * curl[i, j]
            v[i, j] -= strength * gx / norm * curl[i, j]


@numba.njit(cache=True)
def _pressure_neighbours(p, i, j):
    """p at the four neighbours of cell (i, j): walls mirror the cell, the open top is 0."""
    rows, cols = p.shape
    left = p[i, j - 1] if j > 0 else p[i, j]
    right = p[i, j + 1] if j < cols - 1 else p[i, j]
    down = p[i - 1, j] if i > 0 else p[i, j]
    up = p[i + 1, j] if i < rows - 1 else 0.0
    return left, right, down, up


@numba.njit(cache=True)
def _project(u, v, p, divergence, iterations):
    """Remove the divergence of (u, v), so the air neither piles up nor thins out."""
    rows, cols = u.shape
    for i in range(rows):
        for j in range(cols):
            divergence[i, j] = 0.5 * (u[i, min(j + 1, cols - 1)] - u[i, max(j - 1, 0)]
                                      + v[min(i + 1, rows - 1), j] - v[max(i - 1, 0), j])
    for _ in range(iterations):
        for i in range(rows):
            for j in range(cols):
                left, right, down, up = _pressure_neighbours(p, i, j)
                p[i, j] = (left + right + down + up - divergence[i, j]) / 4
    for i in range(rows):
        for j in range(cols):
            left, right, down, up = _pressure_neighbours(p, i, j)
            u[i, j] -= 0.5 * (right - left)
            v[i, j] -= 0.5 * (up - down)
    u[:, 0] = 0
    u[:, cols - 1] = 0
    v[0, :] = 0
