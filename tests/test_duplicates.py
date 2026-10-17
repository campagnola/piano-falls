"""
Tests for the pianofalls.duplicates module.

These tests verify when the user is asked about duplicate songs (files that arrive
while the app runs, and files that appeared while it was closed), what is recorded
silently, and what happens with the user's choices.
"""
import pytest

from pianofalls.duplicates import DuplicateChecker, DuplicateDialog, DuplicateGroup
from pianofalls.qt import QtTest, QtWidgets
from pianofalls.song_repository import SongRepository


@pytest.fixture
def music_dir(isolated_file_manager):
    SongRepository._instance = None
    yield isolated_file_manager[1]
    SongRepository._instance = None


@pytest.fixture
def song(music_dir):
    """A song file whose path is recorded with a rating, as if seen in an earlier session."""
    path = music_dir / 'song.mid'
    path.write_bytes(b'song content')
    SongRepository.get_instance().get_song_info(path).update_settings(rating=6)
    restart()
    return path


@pytest.fixture
def found():
    """Lists of DuplicateGroup reported by the checker, one list per report."""
    return []


@pytest.fixture
def checker(music_dir, found):
    checker = DuplicateChecker()
    checker.duplicates_found.connect(found.append)
    return checker


def restart():
    """Forget in-memory song metadata, as when the app is restarted."""
    SongRepository._instance = None


def recorded(path):
    return SongRepository.get_instance().recorded_song(path) is not None


class TestStartupCheck:

    def test_new_file_is_recorded_without_asking(self, music_dir, checker, found):
        path = music_dir / 'new.mid'
        path.write_bytes(b'new content')

        checker.check_library()

        assert found == []
        assert recorded(path)

    def test_duplicate_is_reported(self, music_dir, song, checker, found):
        copy = music_dir / 'sub' / 'copy.mid'
        copy.parent.mkdir()
        copy.write_bytes(b'song content')

        checker.check_library()

        assert found == [[DuplicateGroup(str(copy), [str(song)])]]
        assert not recorded(copy)

    def test_several_duplicates_reported_together(self, music_dir, song, checker, found):
        other = music_dir / 'other.mid'
        other.write_bytes(b'other content')
        checker.check_library()
        (music_dir / 'copy1.mid').write_bytes(b'song content')
        (music_dir / 'copy2.mid').write_bytes(b'other content')

        checker.check_library()

        assert len(found) == 1
        assert {group.new_file for group in found[0]} == {str(music_dir / 'copy1.mid'), str(music_dir / 'copy2.mid')}

    def test_postponed_duplicate_is_reported_again(self, music_dir, song, checker, found):
        (music_dir / 'copy.mid').write_bytes(b'song content')
        checker.check_library()

        restart()
        next_session = DuplicateChecker()
        next_session.duplicates_found.connect(found.append)
        next_session.check_library()

        assert len(found) == 2
        assert found[0] == found[1]

    def test_file_moved_while_closed_keeps_metadata(self, music_dir, song, checker, found):
        moved = music_dir / 'moved.mid'
        song.rename(moved)

        checker.check_library()

        assert found == []
        assert SongRepository.get_instance().get_song_info(moved).get_setting('rating') == 6

    def test_edited_file_keeps_metadata(self, music_dir, song, checker, found):
        song.write_bytes(b'edited song content')

        checker.check_library()

        assert found == []
        assert SongRepository.get_instance().get_song_info(song).get_setting('rating') == 6

    def test_recorded_files_are_not_read(self, music_dir, song, checker, found):
        """Startup only reads files it has not seen before."""
        song.chmod(0)
        try:
            checker.check_library()
        finally:
            song.chmod(0o644)

        assert found == []

    def test_browsing_a_duplicate_does_not_record_it(self, music_dir, song, checker, found):
        """Displaying a duplicate's metadata (e.g. in the file tree) does not hide it from the check."""
        copy = music_dir / 'copy.mid'
        copy.write_bytes(b'song content')

        assert SongRepository.get_instance().get_song_info(copy).get_setting('rating') == 6
        checker.check_library()

        assert found == [[DuplicateGroup(str(copy), [str(song)])]]


class TestArrival:

    def test_downloaded_duplicate_is_reported(self, music_dir, song, checker, found, wait_until, fast_stability):
        checker.file_manager.list_folder_contents(music_dir)  # watch the folder, as the file tree does

        (music_dir / 'copy.mid').write_bytes(b'song content')

        assert wait_until(lambda: found == [[DuplicateGroup(str(music_dir / 'copy.mid'), [str(song)])]])

    def test_downloaded_new_song_is_recorded_without_asking(self, music_dir, checker, found, wait_until,
                                                            fast_stability):
        checker.file_manager.list_folder_contents(music_dir)  # watch the folder, as the file tree does

        (music_dir / 'new.mid').write_bytes(b'new content')

        assert wait_until(lambda: recorded(music_dir / 'new.mid'))
        assert found == []

    def test_file_moved_in_app_is_not_reported(self, music_dir, song, checker, found, wait_until, fast_stability):
        signals = []
        checker.file_manager.directory_changed.connect(signals.append)
        (music_dir / 'sub').mkdir()

        checker.file_manager.move_file(song, music_dir / 'sub' / 'song.mid')
        assert wait_until(lambda: str(music_dir / 'sub') in signals)
        QtTest.QTest.qWait(800)  # longer than the stability duration

        assert found == []


class TestResolve:

    @pytest.fixture
    def group(self, music_dir, song, checker, found):
        (music_dir / 'copy.mid').write_bytes(b'song content')
        checker.check_library()
        return found[0][0]

    def test_keep_all(self, music_dir, song, checker, found, group):
        checker.resolve(group, {str(song), group.new_file})

        assert song.exists() and recorded(group.new_file)
        checker.check_library()
        assert len(found) == 1

    def test_delete_new(self, music_dir, song, checker, group):
        checker.resolve(group, {str(song)})

        assert song.exists()
        assert not (music_dir / 'copy.mid').exists()

    def test_delete_existing_keeps_metadata(self, music_dir, song, checker, group):
        checker.resolve(group, {group.new_file})

        assert not song.exists()
        restart()
        assert SongRepository.get_instance().get_song_info(group.new_file).get_setting('rating') == 6

    def test_refuses_to_delete_every_copy(self, music_dir, song, checker, group):
        with pytest.raises(ValueError):
            checker.resolve(group, set())

        assert song.exists()
        assert (music_dir / 'copy.mid').exists()


class TestDialog:

    @pytest.fixture
    def dialog(self, music_dir, song, checker, found):
        (music_dir / 'copy.mid').write_bytes(b'song content')
        checker.check_library()
        dialog = DuplicateDialog(found[0], checker)
        yield dialog
        dialog.deleteLater()

    def checkboxes(self, dialog):
        """Checkboxes by the path they show."""
        return {cb.text().replace('  (new)', ''): cb for cb in dialog.findChildren(QtWidgets.QCheckBox)}

    def test_every_copy_starts_kept(self, music_dir, song, dialog):
        assert {path: cb.isChecked() for path, cb in self.checkboxes(dialog).items()} == {
            str(music_dir / 'copy.mid'): True, str(song): True
        }

    def test_apply_deletes_unchecked_copies(self, music_dir, song, dialog):
        self.checkboxes(dialog)[str(song)].setChecked(False)

        dialog.apply_button.click()

        assert not song.exists()
        assert (music_dir / 'copy.mid').exists()

    def test_cannot_apply_with_no_copy_kept(self, dialog):
        for cb in self.checkboxes(dialog).values():
            cb.setChecked(False)

        assert not dialog.apply_button.isEnabled()

    def test_ask_later_changes_nothing(self, music_dir, song, dialog, checker, found):
        self.checkboxes(dialog)[str(song)].setChecked(False)

        dialog.reject()

        assert song.exists()
        checker.check_library()
        assert len(found) == 2
