import math
import numba
import numpy as np
from ..params import Param
from ..pixel_draw import add_image
from .grid import GridEffect

DEFAULT_CONFIG = {
    'effect_ripple_brightness': 1.0,
    'effect_ripple_speed': 12.0,
    'effect_ripple_wavelength': 4.0,
    'effect_ripple_fade': 1.5,
    'effect_ripple_sustain': 0.0,
}

SPACING = 0.5  # keyboard units per grid cell
# Waves leaving the top of the frame die out in this many keyboard units above it
SPONGE = 6.0
# Waves shrink as they spread; this brings typical crests to full brightness
CREST_GAIN = 5.0


class Ripple(GridEffect):
    """Waves spreading out from each pressed key, like ripples on water; a chord's waves interfere.

    Each sounding key drives the water surface up and down at its place on the keyboard
    edge, for as long as it sounds: with ``sustain`` 0 that is about one wave, like a
    drop; with 1 it is a steady train of waves until release. The crests are drawn.
    """
    label = 'Ripple'
    params = [
        Param('brightness', 'effect_ripple_brightness', 'Brightness', 0.0, 5.0, 0.1),
        Param('speed', 'effect_ripple_speed', 'Speed (/s)', 1.0, 50.0, 0.5, decimals=1,
              tooltip='Keyboard units per second (a white key is 1.7 wide)'),
        Param('wavelength', 'effect_ripple_wavelength', 'Wavelength', 4 * SPACING, 30.0, 0.5,
              decimals=1, tooltip='Distance between crests, in keyboard units'),
        Param('fade', 'effect_ripple_fade', 'Fade time (s)', 0.05, 10.0, 0.05),
        Param('sustain', 'effect_ripple_sustain', 'Sustain', 0.0, 1.0, 0.05,
              tooltip='0: one wave per press, like a drop; 1: waves until the key is released'),
    ]
    color = np.array([255, 190, 90], dtype=np.float32)

    def __init__(self, canvas, brightness, speed, wavelength, fade, sustain):
        sponge_rows = math.ceil(SPONGE / SPACING)
        super().__init__(canvas, spacing=SPACING, margin=sponge_rows)
        self.brightness = brightness
        self.speed = speed
        self.wavelength = wavelength
        self.fade = fade
        self.sustain = sustain

        self.height = np.zeros(self.grid.shape)  # of the water surface
        self.rate = np.zeros(self.grid.shape)  # of change of height
        # Damping per second of each row, of both height and rate, so waves shrink by e
        # every fade seconds. It ramps up through the sponge rows so that waves leave the
        # top without reflecting back.
        rows = self.grid.shape[0]
        into_sponge = np.maximum(np.arange(rows) - (rows - sponge_rows - 1), 0) / sponge_rows
        self.damping = 1 / fade + 10 * speed / SPONGE * into_sponge ** 2

    def draw(self, frame, t):
        dt = self.step_time(t)
        period = self.wavelength / self.speed
        keys, amplitude = self.keys.sounding(t, period, self.sustain)
        centers = np.array([self.grid.key_center(key) for key in keys])
        phases = 2 * np.pi * (t - self.keys.pressed[keys]) / period
        _step(self.height, self.rate, self.damping, dt, self.speed / SPACING,
              centers, amplitude, phases, 2 * np.pi / period,
              self.wavelength / 4 / SPACING)
        crests = self.grid.to_canvas(np.maximum(self.height, 0)) * (CREST_GAIN * self.brightness)
        add_image(frame, crests[..., None] * self.color)


@numba.njit(cache=True)
def _step(height, rate, damping, dt, speed, centers, amplitudes, phases, omega, radius):
    """Advance the wave equation by dt seconds, in substeps short enough to be stable.

    speed is in cells per second. Each source drives the height within about radius cells
    of its center on row 0 towards amplitude * sin(phase), where phase is the source's at
    the end of the step and advances at omega radians per second.
    """
    rows, cols = height.shape
    substeps = max(1, math.ceil(dt * speed / 0.5))
    h = dt / substeps
    c2 = speed * speed
    reach = math.ceil(2 * radius)
    for s in range(substeps):
        for i in range(rows):
            keep = math.exp(-damping[i] * h)
            for j in range(cols):
                # The edges reflect waves: beyond them the surface mirrors the cell
                left = height[i, j - 1] if j > 0 else height[i, j]
                right = height[i, j + 1] if j < cols - 1 else height[i, j]
                down = height[i - 1, j] if i > 0 else height[i, j]
                up = height[i + 1, j] if i < rows - 1 else height[i, j]
                laplacian = left + right + down + up - 4 * height[i, j]
                rate[i, j] = (rate[i, j] + h * c2 * laplacian) * keep
        for i in range(rows):
            keep = math.exp(-damping[i] * h)
            for j in range(cols):
                height[i, j] = (height[i, j] + h * rate[i, j]) * keep
        for k in range(len(centers)):
            target = amplitudes[k] * math.sin(phases[k] - omega * (dt - (s + 1) * h))
            first = max(0, int(centers[k]) - reach)
            last = min(cols, int(centers[k]) + reach + 2)
            for i in range(min(rows, reach + 1)):
                for j in range(first, last):
                    weight = math.exp(-((j - centers[k]) ** 2 + i * i) / (radius * radius))
                    height[i, j] += weight * (target - height[i, j])
