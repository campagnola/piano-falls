"""Detection and resolution of newly arrived files that duplicate existing songs."""
import dataclasses
import os

from .qt import QtCore, QtWidgets, Signal
from .file_manager import FileManager
from .song_repository import SongRepository


@dataclasses.dataclass
class DuplicateGroup:
    """A newly found file and the existing recorded files with the same content."""
    new_file: str
    existing_files: list

    @property
    def all_files(self):
        return [self.new_file] + self.existing_files


class DuplicateChecker(QtCore.QObject):
    """
    Finds newly arrived files whose content duplicates an existing song file.

    Checks files that arrive while the app is running (FileManager.file_added), and,
    when check_library() is called, files that appeared while it was closed. Only
    files whose paths are not yet recorded in song metadata are hashed.

    New songs and moved files are recorded without asking. Duplicates are reported
    with duplicates_found and stay unrecorded until resolve() is called, so a
    duplicate the user postpones is found again by the next check_library().
    """

    # Emitted with a list of DuplicateGroup
    duplicates_found = Signal(object)

    def __init__(self):
        super().__init__()
        self.file_manager = FileManager.get_instance()
        self.song_repository = SongRepository.get_instance()
        self.file_manager.file_added.connect(self._on_file_added)

    def check_library(self):
        """Check every unrecorded music file under the search paths."""
        paths = []
        for root in self.file_manager.get_search_paths():
            paths.extend(self.file_manager.iter_music_files(root))
        self._check(self.song_repository.unrecorded_files(paths))

    def resolve(self, group, keep):
        """
        Apply the user's choice for a duplicate group.

        Deletes the group's files that are not in keep, and records the new file if
        it is kept.

        Parameters
        ----------
        group : DuplicateGroup
        keep : set of str
            Paths from group.all_files to keep; must not be empty

        Raises
        ------
        ValueError
            If keep would delete every copy of the song
        """
        if not keep & set(group.all_files):
            raise ValueError("Refusing to delete every copy of a song")
        for filepath in group.all_files:
            if filepath not in keep:
                self.file_manager.delete_file(filepath)
        if group.new_file in keep:
            self.song_repository.record_file(group.new_file)

    def _on_file_added(self, filepath):
        self._check(self.song_repository.unrecorded_files([filepath]))

    def _check(self, filepaths):
        """Record each file that is not a duplicate; report the ones that are."""
        groups = []
        for filepath in filepaths:
            duplicates = self.song_repository.find_duplicates(filepath)
            if duplicates:
                groups.append(DuplicateGroup(str(filepath), duplicates))
            else:
                self.song_repository.record_file(filepath)
        if groups:
            self.duplicates_found.emit(groups)


class DuplicateDialog(QtWidgets.QDialog):
    """
    Lets the user choose which copies of duplicated songs to keep.

    Every copy starts checked (kept). Apply deletes the unchecked copies through
    the DuplicateChecker; Ask Later changes nothing, so the same duplicates are
    offered again at the next startup.
    """

    def __init__(self, groups, checker, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Duplicate Files Found')
        self.checker = checker

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(
            f'Found {len(groups)} file(s) with the same content as existing songs.\n'
            'Uncheck the copies you want to delete.'
        ))

        # One box per group, each with a checkbox per copy: [(group, {path: checkbox})]
        self._choices = []
        groups_widget = QtWidgets.QWidget()
        groups_layout = QtWidgets.QVBoxLayout(groups_widget)
        for group in groups:
            box = QtWidgets.QGroupBox(os.path.basename(group.new_file))
            box_layout = QtWidgets.QVBoxLayout(box)
            checkboxes = {}
            for filepath in group.all_files:
                label = f'{filepath}  (new)' if filepath == group.new_file else filepath
                checkbox = QtWidgets.QCheckBox(label)
                checkbox.setChecked(True)
                checkbox.toggled.connect(self._update_apply_enabled)
                box_layout.addWidget(checkbox)
                checkboxes[filepath] = checkbox
            groups_layout.addWidget(box)
            self._choices.append((group, checkboxes))

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(groups_widget)
        layout.addWidget(scroll)

        buttons = QtWidgets.QDialogButtonBox()
        self.apply_button = buttons.addButton('Apply', QtWidgets.QDialogButtonBox.AcceptRole)
        buttons.addButton('Ask Later', QtWidgets.QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_apply_enabled(self):
        # Every group must keep at least one copy
        self.apply_button.setEnabled(all(
            any(cb.isChecked() for cb in checkboxes.values())
            for group, checkboxes in self._choices
        ))

    def accept(self):
        for group, checkboxes in self._choices:
            keep = {path for path, cb in checkboxes.items() if cb.isChecked()}
            try:
                self.checker.resolve(group, keep)
            except OSError as exc:
                QtWidgets.QMessageBox.critical(
                    self, 'Delete Failed', f"Could not delete a copy of '{os.path.basename(group.new_file)}'.\n{exc}"
                )
        super().accept()
