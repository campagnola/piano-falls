import os
from .qt import QtWidgets, QtCore
from .config import config
from .scroller import SCROLL_MODES
from .mode_params_dialog import ModeParamsDialog


class CtrlPanel(QtWidgets.QWidget):
    autoplay_volume_changed = QtCore.Signal(float)
    scroll_mode_changed = QtCore.Signal(str)
    play_line_changed = QtCore.Signal(float)
    follow_patience_changed = QtCore.Signal(float)
    mode_params_changed = QtCore.Signal()  # the current scroll mode's parameters were edited
    recording_toggled = QtCore.Signal(bool)

    def __init__(self):
        super().__init__()

        self.layout = QtWidgets.QHBoxLayout()
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(self.layout)

        self.load_button = QtWidgets.QPushButton('Load')
        self.layout.addWidget(self.load_button)

        self.autoplay_volume_label = QtWidgets.QLabel('Autoplay Vol:')
        self.autoplay_volume_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.layout.addWidget(self.autoplay_volume_label)
        self.autoplay_volume_spin = QtWidgets.QSpinBox(
            minimum=0, maximum=100, singleStep=5, value=80, suffix='%'
        )
        self.layout.addWidget(self.autoplay_volume_spin)

        self.scroll_mode_label = QtWidgets.QLabel('Scroll Mode:')
        self.scroll_mode_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.layout.addWidget(self.scroll_mode_label)
        self.scroll_mode_combo = QtWidgets.QComboBox()
        self.scroll_mode_combo.addItem('Wait for Player', 'wait')
        self.scroll_mode_combo.addItem('Constant Tempo', 'tempo')
        self.scroll_mode_combo.addItem('Follow Player', 'follow')
        self.scroll_mode_combo.addItem('Follow (HMM)', 'follow_hmm')
        self.scroll_mode_combo.addItem('Follow (Align)', 'follow_align')
        self.scroll_mode_combo.addItem('Follow (Warp)', 'follow_warp')
        self.scroll_mode_combo.addItem('Follow (ACCompanion)', 'follow_accomp')
        self.scroll_mode_combo.addItem('Follow (ARHSMM)', 'follow_arhsmm')
        self.layout.addWidget(self.scroll_mode_combo)

        # Opens a dialog with the current scroll mode's tunable parameters.
        self.mode_params_button = QtWidgets.QPushButton('Params...')
        self.layout.addWidget(self.mode_params_button)
        self.mode_params_dialog = None

        self.play_line_label = QtWidgets.QLabel('Play Line:')
        self.play_line_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.layout.addWidget(self.play_line_label)
        self.play_line_spin = QtWidgets.QDoubleSpinBox(
            minimum=0.0, maximum=10.0, singleStep=0.25, value=0.0, suffix='s', decimals=1
        )
        self.layout.addWidget(self.play_line_spin)

        # Follow-mode wait/tempo tradeoff: "Wait" (left) waits for every note,
        # "Tempo" (right) holds the player's tempo and skips missed notes.
        self.follow_patience_label = QtWidgets.QLabel('Follow:')
        self.follow_patience_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.layout.addWidget(self.follow_patience_label)
        self.layout.addWidget(QtWidgets.QLabel('Wait'))
        self.follow_patience_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.follow_patience_slider.setRange(0, 100)
        self.follow_patience_slider.setMaximumWidth(80)
        self.layout.addWidget(self.follow_patience_slider)
        self.layout.addWidget(QtWidgets.QLabel('Tempo'))

        # Records key presses and scrolling for offline replay (see recording.py).
        self.record_button = QtWidgets.QPushButton('Record')
        self.record_button.setCheckable(True)
        self.layout.addWidget(self.record_button)

        self.load_button.clicked.connect(self.on_load)
        self.autoplay_volume_spin.valueChanged.connect(self.on_autoplay_volume_changed)
        self.scroll_mode_combo.currentIndexChanged.connect(self.on_scroll_mode_changed)
        self.play_line_spin.valueChanged.connect(self.on_play_line_changed)
        self.follow_patience_slider.valueChanged.connect(self.on_follow_patience_changed)
        self.mode_params_button.clicked.connect(self.on_mode_params)
        self.record_button.toggled.connect(self.recording_toggled)

    def load_config(self):
        scroll_mode = config['scroll_mode']
        index = self.scroll_mode_combo.findData(scroll_mode)
        if index >= 0:
            self.scroll_mode_combo.setCurrentIndex(index)
        # Ensure signal is emitted even if index doesn't change
        self.scroll_mode_changed.emit(scroll_mode)
        self._update_mode_params_button(scroll_mode)

        # Load autoplay volume after scroll mode is set
        autoplay_volume = config['autoplay_volume']
        self.autoplay_volume_spin.setValue(autoplay_volume)
        # Ensure signal is emitted even if value doesn't change
        self.autoplay_volume_changed.emit(autoplay_volume / 100.0)

        play_line_seconds = config['play_line_seconds']
        self.play_line_spin.setValue(play_line_seconds)
        # Ensure signal is emitted even if value doesn't change
        self.play_line_changed.emit(play_line_seconds)

        follow_patience = config['follow_patience']
        # Slider is inverted: left ("Wait") = high patience, right ("Tempo") = low.
        self.follow_patience_slider.setValue(int(round((1.0 - follow_patience) * 100)))
        # Ensure signal is emitted even if value doesn't change
        self.follow_patience_changed.emit(follow_patience)

    def on_load(self):
        mw = self.window()
        path = None
        if mw.song_info is not None:
            path = os.path.dirname(mw.song_info.filename)
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Open File', path, 'MIDI Files (*.mid);;MusicXML Files (*.xml)')
        mw.load(filename)

    def on_autoplay_volume_changed(self, value):
        self.autoplay_volume_changed.emit(value / 100.0)  # Convert to 0.0-1.0
        # Save to global config
        config['autoplay_volume'] = value

    def on_scroll_mode_changed(self, index):
        scroll_mode = self.scroll_mode_combo.itemData(index)
        self.scroll_mode_changed.emit(scroll_mode)
        # Save to global config
        config['scroll_mode'] = scroll_mode
        # The parameter dialog belongs to the previous mode
        if self.mode_params_dialog is not None:
            self.mode_params_dialog.close()
            self.mode_params_dialog = None
        self._update_mode_params_button(scroll_mode)

    def _update_mode_params_button(self, scroll_mode):
        """Enable the parameter button only for modes that have parameters."""
        self.mode_params_button.setEnabled(bool(SCROLL_MODES[scroll_mode].parameter_groups()))

    def on_mode_params(self):
        if self.mode_params_dialog is None:
            scroll_mode = self.scroll_mode_combo.currentData()
            self.mode_params_dialog = ModeParamsDialog(
                self.scroll_mode_combo.currentText(),
                SCROLL_MODES[scroll_mode].parameter_groups(),
                parent=self)
            self.mode_params_dialog.params_changed.connect(self.mode_params_changed)
        self.mode_params_dialog.show()
        self.mode_params_dialog.raise_()

    def set_recording(self, recording):
        """Show whether a recording is in progress (without re-emitting recording_toggled)."""
        self.record_button.blockSignals(True)
        self.record_button.setChecked(recording)
        self.record_button.blockSignals(False)
        self.record_button.setText('Stop Recording' if recording else 'Record')

    def on_recording_saved(self, path):
        self.record_button.setToolTip(f'Last recording: {path}')

    def on_play_line_changed(self, value):
        self.play_line_changed.emit(value)
        config['play_line_seconds'] = value

    def on_follow_patience_changed(self, value):
        # Slider is inverted: left ("Wait") = high patience, right ("Tempo") = low.
        patience = (100 - value) / 100.0
        self.follow_patience_changed.emit(patience)
        config['follow_patience'] = patience
