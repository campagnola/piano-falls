import time
import numpy as np
from .qt import QtCore, QtGui, QtWidgets
from .effects.base import Canvas
from .effects.layer import EffectLayer

# Effects are drawn at this many pixels per keyboard unit, then smoothly scaled to the
# view, so their cost does not grow with the window.
_PIXELS_PER_UNIT = 4


class EffectsItem(QtWidgets.QGraphicsItem):
    """Shows the enabled effects in a rectangle whose bottom edge is the top of the keyboard.

    The effects' light is added to whatever is drawn beneath.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rect = QtCore.QRectF()
        self.image = None
        self.frame = None  # the pixels of image
        self.layer = EffectLayer(self._canvas())
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._render)
        self._start_or_stop()

    def _canvas(self):
        return Canvas(rows=round(self.rect.height() * _PIXELS_PER_UNIT),
                      cols=round(self.rect.width() * _PIXELS_PER_UNIT),
                      left=0, scale=_PIXELS_PER_UNIT)

    def set_size(self, width, height):
        """Set the size in scene units; the keyboard is 88 units wide."""
        self.prepareGeometryChange()
        self.rect = QtCore.QRectF(0, 0, width, height)
        self.layer.set_canvas(self._canvas())

    def reload(self):
        """Rebuild the enabled effects from config."""
        self.layer.reload()
        self._start_or_stop()

    def _start_or_stop(self):
        if self.layer.active:
            self.timer.start(16)
        else:
            self.timer.stop()
            self.image = None
            self.update()

    def midi_message(self, msg):
        self.layer.midi_message(msg)

    def _render(self):
        canvas = self.layer.canvas
        frame = np.zeros((canvas.rows, canvas.cols, 3), dtype=np.uint8)
        self.layer.draw(frame, time.perf_counter())
        self.frame = frame  # image uses frame's memory
        self.image = QtGui.QImage(frame.data, canvas.cols, canvas.rows, canvas.cols * 3,
                                  QtGui.QImage.Format.Format_RGB888)
        self.update()

    def boundingRect(self):
        return self.rect

    def paint(self, painter, option, widget=None):
        if self.image is None:
            return
        painter.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(self.rect, self.image)
