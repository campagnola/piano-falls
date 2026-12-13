import queue
from ..config import config
from ..song import Pitch
from . import EFFECTS
from .base import KEYS


class EffectLayer:
    """The enabled effects, drawn onto one display's frames.

    Key presses may arrive from any thread; ``draw`` is called from the display's own.
    """

    def __init__(self, canvas):
        self.presses = queue.SimpleQueue()  # MIDI messages not yet passed to the effects
        self.set_canvas(canvas)

    def set_canvas(self, canvas):
        self.canvas = canvas
        self.reload()

    def reload(self):
        """Rebuild the enabled effects from config."""
        effects = []
        for effect_id in config['effects_enabled']:
            cls = EFFECTS[effect_id]
            effects.append(cls(self.canvas, **{param.name: config[param.key] for param in cls.params}))
        self.effects = effects  # replaced whole: draw() may be using the old list on another thread

    @property
    def active(self):
        return len(self.effects) > 0

    def midi_message(self, msg):
        if self.active and msg.type in ('note_on', 'note_off'):
            self.presses.put(msg)

    def draw(self, frame, t):
        """Add the enabled effects, as they are at time t, to a uint8 RGB frame."""
        effects = self.effects  # reload() may replace the list meanwhile
        while not self.presses.empty():
            msg = self.presses.get()
            key = Pitch(msg.note).key
            if not 0 <= key < len(KEYS):
                continue  # off the 88-key keyboard, so nowhere to draw it
            for effect in effects:
                if msg.type == 'note_on' and msg.velocity > 0:
                    effect.key_down(key, msg.velocity / 127, msg.perf_counter)
                else:
                    effect.key_up(key, msg.perf_counter)
        for effect in effects:
            effect.draw(frame, t)
