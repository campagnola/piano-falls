import numpy as np
from ..params import Param
from ..pixel_draw import add_image
from .base import Effect, KEYS

DEFAULT_CONFIG = {
    'effect_glow_brightness': 1.0,
    'effect_glow_size': 3.0,
    'effect_glow_spread': 4.0,
    'effect_glow_fade': 0.8,
    'effect_glow_sustain': 0.7,
}


class Glow(Effect):
    """A warm glow above each pressed key that spreads out and fades.

    The glow fades from the moment of the press, slowed while the key is held by
    ``sustain``: at 0 each press is a drop in water; at 1 the glow holds until release.
    """
    label = 'Glow'
    params = [
        Param('brightness', 'effect_glow_brightness', 'Brightness', 0.0, 5.0, 0.1),
        Param('size', 'effect_glow_size', 'Size', 0.5, 30.0, 0.5, decimals=1,
              tooltip='Radius at the press, in keyboard units (a white key is 1.7)'),
        Param('spread', 'effect_glow_spread', 'Spread (/s)', 0.0, 50.0, 0.5, decimals=1,
              tooltip='Growth of the radius, in keyboard units per second'),
        Param('fade', 'effect_glow_fade', 'Fade time (s)', 0.05, 10.0, 0.05),
        Param('sustain', 'effect_glow_sustain', 'Sustain', 0.0, 1.0, 0.05,
              tooltip='How much holding the key slows the fade: 0 not at all, 1 no fade until release'),
    ]
    color = np.array([255, 110, 25], dtype=np.float32)

    def __init__(self, canvas, brightness, size, spread, fade, sustain):
        super().__init__(canvas)
        self.brightness = brightness
        self.size = size
        self.spread = spread
        self.fade = fade
        self.sustain = sustain

        self.centers = np.array([sum(canvas.key_columns(key)) / 2 for key in range(len(KEYS))])
        self.col_x = np.arange(canvas.cols) + 0.5
        self.row_height = canvas.rows - (np.arange(canvas.rows) + 0.5)  # pixels above the bottom

    def draw(self, frame, t):
        keys, amplitude = self.keys.sounding(t, self.fade, self.sustain)
        if len(keys) == 0:
            return

        size = self.size * self.canvas.scale  # pixels
        radius = size + self.spread * self.canvas.scale * (t - self.keys.pressed[keys])
        # Dim in proportion as it spreads
        amplitude = amplitude * self.brightness * size / radius
        # Each glow is a Gaussian centred on its key at the bottom edge; separable in rows and columns.
        across = np.exp(-((self.col_x[None, :] - self.centers[keys, None]) / radius[:, None]) ** 2)
        up = np.exp(-(self.row_height[:, None] / radius[None, :]) ** 2) * amplitude
        intensity = up @ across
        add_image(frame, intensity[..., None] * self.color)
