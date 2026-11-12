from .qt import QtWidgets, QtCore
from .config import config, default_config


class ModeParamsDialog(QtWidgets.QDialog):
    """Non-modal editor for a scroll mode's tunable parameters.

    Built from the mode's ``parameter_groups()`` (lists of ``TrackerParam``).
    Every edit is written straight to config and announced with
    ``params_changed`` so the running mode can reload them.
    """
    params_changed = QtCore.Signal()

    def __init__(self, title, parameter_groups, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f'{title} parameters')

        layout = QtWidgets.QVBoxLayout()
        self.setLayout(layout)

        self.spins = {}  # config key -> spin box
        for group_title, params in parameter_groups:
            group = QtWidgets.QGroupBox(group_title)
            form = QtWidgets.QFormLayout()
            group.setLayout(form)
            for param in params:
                spin = self._make_spin(param)
                label = QtWidgets.QLabel(param.label)
                label.setToolTip(param.tooltip)
                form.addRow(label, spin)
                self.spins[param.key] = spin
            layout.addWidget(group)

        buttons = QtWidgets.QHBoxLayout()
        defaults_button = QtWidgets.QPushButton('Restore Defaults')
        defaults_button.clicked.connect(self.restore_defaults)
        buttons.addWidget(defaults_button)
        buttons.addStretch()
        close_button = QtWidgets.QPushButton('Close')
        close_button.clicked.connect(self.close)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def _make_spin(self, param):
        """Spin box for one parameter, initialised from config and saving back to it."""
        if param.kind is int:
            spin = QtWidgets.QSpinBox()
            spin.setRange(int(param.minimum), int(param.maximum))
            spin.setSingleStep(int(param.step))
        else:
            spin = QtWidgets.QDoubleSpinBox()
            spin.setDecimals(param.decimals)
            spin.setRange(param.minimum, param.maximum)
            spin.setSingleStep(param.step)
        spin.setValue(config[param.key])
        spin.setToolTip(param.tooltip)
        # Apply on Enter / focus change / arrows, not on every keystroke.
        spin.setKeyboardTracking(False)
        spin.valueChanged.connect(lambda value, key=param.key: self._on_value_changed(key, value))
        return spin

    def _on_value_changed(self, key, value):
        config[key] = value
        self.params_changed.emit()

    def restore_defaults(self):
        for key, spin in self.spins.items():
            spin.setValue(default_config[key])
