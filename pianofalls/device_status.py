"""Shows the health of an attached device: an icon in the control panel, with details on click.

A status source is any object with a ``status_changed`` signal that emits DeviceStatus.
"""
import enum
from dataclasses import dataclass
from .qt import QtWidgets


class Level(enum.IntEnum):
    INFO = 0  # neither good nor bad
    OK = 1
    WARNING = 2
    ERROR = 3


@dataclass
class Detail:
    label: str
    text: str
    level: Level = Level.OK


@dataclass
class DeviceStatus:
    device: str
    details: list[Detail]

    @property
    def level(self):
        return max(detail.level for detail in self.details)

    @property
    def summary(self):
        """The labels of all problems, worst first."""
        problems = [detail for detail in self.details if detail.level > Level.OK]
        problems.sort(key=lambda detail: -detail.level)
        return ', '.join(dict.fromkeys(detail.label for detail in problems)) or 'Working normally'


ICONS = {
    Level.INFO: QtWidgets.QStyle.StandardPixmap.SP_MessageBoxInformation,
    Level.OK: QtWidgets.QStyle.StandardPixmap.SP_DialogApplyButton,
    Level.WARNING: QtWidgets.QStyle.StandardPixmap.SP_MessageBoxWarning,
    Level.ERROR: QtWidgets.QStyle.StandardPixmap.SP_MessageBoxCritical,
}


class DeviceStatusButton(QtWidgets.QToolButton):
    """An icon showing a device's status level; click it for the details."""

    def __init__(self, source):
        super().__init__()
        self.setAutoRaise(True)
        self.dialog = DeviceStatusDialog(self)
        self.clicked.connect(self.dialog.show)
        self.clicked.connect(self.dialog.raise_)
        self.hide()  # until there is a status to show
        source.status_changed.connect(self.set_status)

    def set_status(self, status):
        self.setIcon(self.style().standardIcon(ICONS[status.level]))
        self.setToolTip(f'{status.device}: {status.summary}')
        self.dialog.set_status(status)
        self.show()


class DeviceStatusDialog(QtWidgets.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.resize(700, 500)
        layout = QtWidgets.QVBoxLayout(self)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

    def set_status(self, status):
        self.setWindowTitle(status.device)
        self.summary.setText(status.summary)
        self.table.setRowCount(len(status.details))
        for row, detail in enumerate(status.details):
            label = QtWidgets.QTableWidgetItem(self.style().standardIcon(ICONS[detail.level]), detail.label)
            text = QtWidgets.QTableWidgetItem(detail.text)
            text.setToolTip(detail.text)
            self.table.setItem(row, 0, label)
            self.table.setItem(row, 1, text)
        self.table.resizeColumnToContents(0)
