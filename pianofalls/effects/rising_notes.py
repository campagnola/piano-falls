import numpy as np
from ..params import Param
from ..pixel_draw import draw_interpolated_box
from .base import Effect

DEFAULT_CONFIG = {
    'effect_rising_brightness': 1.0,
    'effect_rising_speed': 10.0,
    'effect_rising_fade': 2.0,
}


class RisingNotes(Effect):
    """A waterfall in reverse: each note grows up from its key while held, then floats away."""
    label = 'Rising notes'
    params = [
        Param('brightness', 'effect_rising_brightness', 'Brightness', 0.0, 5.0, 0.1),
        Param('speed', 'effect_rising_speed', 'Speed (/s)', 0.5, 100.0, 0.5, decimals=1,
              tooltip='Keyboard units per second (a white key is 1.7 wide)'),
        Param('fade', 'effect_rising_fade', 'Fade time (s)', 0.1, 20.0, 0.1, decimals=1),
    ]
    color = np.array([90, 170, 255], dtype=np.float64)

    def __init__(self, canvas, brightness, speed, fade):
        super().__init__(canvas)
        self.brightness = brightness
        self.speed = speed
        self.fade = fade
        self.notes = []  # [key, velocity, press time, release time (inf while held)]
        self.held = {}  # key -> its note in self.notes

    def key_down(self, key, velocity, t):
        super().key_down(key, velocity, t)
        note = [key, velocity, t, np.inf]
        self.notes.append(note)
        self.held[key] = note

    def key_up(self, key, t):
        super().key_up(key, t)
        note = self.held.pop(key, None)
        if note is not None:
            note[3] = t

    def draw(self, frame, t):
        rows = self.canvas.rows
        speed = self.speed * self.canvas.scale  # pixels per second
        visible = []
        for note in self.notes:
            key, velocity, pressed, released = note
            bottom = rows - max(0.0, t - released) * speed
            fade = np.exp(-(t - pressed) / self.fade)
            if bottom <= 0 or fade <= 1e-3:
                continue  # risen out of the frame or faded to nothing: forget it
            visible.append(note)
            top = rows - (t - pressed) * speed
            left, right = self.canvas.key_columns(key)
            color = self.color * velocity * self.brightness * fade
            draw_interpolated_box(frame, top, bottom, int(left), int(right), (color, color * 0.3))
        self.notes = visible
