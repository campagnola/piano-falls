"""
Tests for the pianofalls.file_manager module.

These tests verify file listing, file operations, and change notifications, both for
changes made through FileManager and for changes made by other programs.
"""
import shutil
import threading
import time

import pytest

from pianofalls.file_manager import FileManager
from pianofalls.paths import normalize_path
from pianofalls.qt import QtTest


def names(paths):
    return {p.name for p in paths}


@pytest.fixture
def fm(isolated_file_manager):
    return isolated_file_manager[0]


@pytest.fixture
def signals(fm):
    """List of directory paths reported by directory_changed, in order."""
    received = []
    fm.directory_changed.connect(received.append)
    return received


def write_slowly(path, chunks=8, interval=0.1):
    """Simulate a download by writing a file in chunks from a background thread."""
    def worker():
        with open(path, 'wb') as f:
            for _ in range(chunks):
                time.sleep(interval)
                f.write(b'fake midi chunk data' * 50)
                f.flush()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return thread


class TestFileManagerBasics:
    """Test basic FileManager functionality."""

    def test_singleton_pattern(self, isolated_file_manager):
        """Test that FileManager follows singleton pattern."""
        fm1, _ = isolated_file_manager
        fm2 = FileManager.get_instance()

        assert fm1 is fm2

    def test_get_search_paths(self, isolated_file_manager):
        """Test getting search paths from config."""
        fm, test_search_path = isolated_file_manager

        search_paths = fm.get_search_paths()
        assert search_paths == [str(test_search_path)]


class TestFileListingAndFiltering:
    """Test file listing and filtering functionality."""

    def test_list_folder_contents_filters_correctly(self, sample_music_files, fm):
        """Test that folder listing filters to only supported files."""
        music_dir, _ = sample_music_files

        contents = fm.list_folder_contents(music_dir)

        # Should include supported music files and directories, but not
        # unsupported files such as readme.txt and song6.mp3
        assert names(contents) == {
            'song1.mid', 'song2.midi', 'song3.xml',
            'song4.mxl', 'song5.musicxml', 'classical'
        }

    def test_extensions_are_case_insensitive(self, sample_music_files, fm):
        music_dir, _ = sample_music_files
        (music_dir / 'LOUD.MID').write_bytes(b'midi')

        assert 'LOUD.MID' in names(fm.list_folder_contents(music_dir))
        assert fm.is_supported_file('LOUD.MID')
        assert not fm.is_supported_file('readme.txt')

    def test_list_folder_contents_sorts_correctly(self, sample_music_files, fm):
        """Test that directories come before files, then alphabetically."""
        music_dir, _ = sample_music_files

        contents = fm.list_folder_contents(music_dir)

        # First item should be the directory
        assert contents[0].name == 'classical'
        assert contents[0].is_dir()

        # Remaining items should be files in alphabetical order
        file_names = [p.name for p in contents[1:]]
        assert file_names == sorted(file_names)

    def test_listed_paths_are_absolute(self, sample_music_files, fm, monkeypatch):
        """Paths are reported the same way no matter how the directory was named."""
        music_dir, _ = sample_music_files
        monkeypatch.chdir(music_dir.parent)

        contents = fm.list_folder_contents('music')

        assert music_dir / 'song1.mid' in contents

    def test_iter_music_files_is_recursive(self, sample_music_files, fm):
        music_dir, _ = sample_music_files

        assert set(fm.iter_music_files(music_dir)) == {
            music_dir / name for name in
            ('song1.mid', 'song2.midi', 'song3.xml', 'song4.mxl', 'song5.musicxml', 'classical/bach.mid')
        }

    def test_list_invalid(self, sample_music_files, fm):
        """Test listing invalid paths raises appropriate errors."""
        _, created_files = sample_music_files

        # Test listing a nonexistent directory raises FileNotFoundError.
        with pytest.raises(FileNotFoundError):
            fm.list_folder_contents('/nonexistent/path')

        # Test listing a file instead of directory raises NotADirectoryError
        with pytest.raises(NotADirectoryError):
            fm.list_folder_contents(created_files['song1.mid'])


class TestFileOperations:
    """Test file operations like move, rename, delete."""

    def test_move_file_between_directories(self, sample_music_files, fm, signals, wait_until):
        music_dir, created_files = sample_music_files
        dest_dir = music_dir / 'moved'
        dest_dir.mkdir()
        old_path = created_files['song1.mid']
        new_path = dest_dir / 'moved_song1.mid'

        fm.move_file(old_path, new_path)

        assert wait_until(lambda: {str(music_dir), str(dest_dir)} <= set(signals))
        assert new_path.read_bytes() == b'fake midi content for song1'
        assert not old_path.exists()
        # Moved files are listed immediately, without waiting for stability
        assert new_path in fm.list_folder_contents(dest_dir)
        assert old_path not in fm.list_folder_contents(music_dir)

    def test_move_file_destination_exists(self, sample_music_files, fm):
        """Test move operation fails when destination exists."""
        _, created_files = sample_music_files
        old_path = created_files['song1.mid']
        new_path = created_files['song2.midi']  # Already exists

        with pytest.raises(FileExistsError):
            fm.move_file(old_path, new_path)
        assert old_path.read_bytes() == b'fake midi content for song1'
        assert new_path.read_bytes() == b'fake midi content for song2'

    def test_rename_file(self, sample_music_files, fm, signals, wait_until):
        music_dir, created_files = sample_music_files
        old_path = created_files['song1.mid']

        fm.rename_file(old_path, 'renamed_song.mid')

        assert wait_until(lambda: str(music_dir) in signals)
        contents = fm.list_folder_contents(music_dir)
        assert music_dir / 'renamed_song.mid' in contents
        assert old_path not in contents

    def test_delete_file(self, sample_music_files, fm, signals, wait_until):
        music_dir, created_files = sample_music_files
        target_path = created_files['song1.mid']

        fm.delete_file(target_path)

        assert wait_until(lambda: str(music_dir) in signals)
        assert not target_path.exists()
        assert target_path not in fm.list_folder_contents(music_dir)

    def test_delete_directory_with_contents(self, sample_music_files, fm, signals, wait_until):
        music_dir, _ = sample_music_files
        subdir = music_dir / 'classical'
        fm.list_folder_contents(subdir)

        fm.delete_file(subdir)

        assert wait_until(lambda: str(music_dir) in signals)
        assert not subdir.exists()
        assert subdir not in fm.list_folder_contents(music_dir)

    def test_move_directory_lists_contents_at_new_location(self, sample_music_files, fm, signals, wait_until):
        music_dir, _ = sample_music_files
        dest_dir = music_dir / 'dest'
        dest_dir.mkdir()
        fm.list_folder_contents(music_dir / 'classical')

        fm.move_file(music_dir / 'classical', dest_dir / 'classical')

        assert wait_until(lambda: {str(music_dir), str(dest_dir)} <= set(signals))
        assert fm.list_folder_contents(dest_dir / 'classical') == [dest_dir / 'classical' / 'bach.mid']

    def test_renamed_directory_reports_changes(self, sample_music_files, fm, signals, wait_until):
        """Changes inside a renamed directory are reported under its new name."""
        music_dir, _ = sample_music_files
        fm.list_folder_contents(music_dir / 'classical')
        fm.rename_file(music_dir / 'classical', 'baroque')
        assert wait_until(lambda: str(music_dir) in signals)
        fm.list_folder_contents(music_dir / 'baroque')

        (music_dir / 'baroque' / 'bach.mid').unlink()

        assert wait_until(lambda: str(music_dir / 'baroque') in signals)
        assert fm.list_folder_contents(music_dir / 'baroque') == []

    def test_directory_recreated_at_moved_path_reports_changes(self, sample_music_files, fm, signals, wait_until):
        """A new directory created where a moved directory used to be is watched afresh."""
        music_dir, _ = sample_music_files
        old_dir = music_dir / 'classical'
        fm.list_folder_contents(old_dir)
        fm.rename_file(old_dir, 'baroque')
        old_dir.mkdir()
        (old_dir / 'satie.mid').write_bytes(b'midi')
        assert names(fm.list_folder_contents(old_dir)) == {'satie.mid'}

        (old_dir / 'satie.mid').unlink()

        assert wait_until(lambda: str(old_dir) in signals)
        assert fm.list_folder_contents(old_dir) == []


class TestExternalChanges:
    """Test changes made by other programs, such as a browser downloading files."""

    def test_external_delete_is_reported(self, sample_music_files, fm, signals, wait_until):
        music_dir, created_files = sample_music_files
        fm.list_folder_contents(music_dir)

        created_files['song1.mid'].unlink()

        assert wait_until(lambda: str(music_dir) in signals)
        assert 'song1.mid' not in names(fm.list_folder_contents(music_dir))

    def test_external_new_directory_is_listed_immediately(self, sample_music_files, fm, signals, wait_until):
        music_dir, _ = sample_music_files
        fm.list_folder_contents(music_dir)

        (music_dir / 'jazz').mkdir()

        assert wait_until(lambda: str(music_dir) in signals)
        assert 'jazz' in names(fm.list_folder_contents(music_dir))

    def test_external_delete_of_watched_subdirectory(self, sample_music_files, fm, signals, wait_until):
        music_dir, _ = sample_music_files
        fm.list_folder_contents(music_dir)
        fm.list_folder_contents(music_dir / 'classical')

        shutil.rmtree(music_dir / 'classical')

        assert wait_until(lambda: str(music_dir) in signals)
        assert 'classical' not in names(fm.list_folder_contents(music_dir))

    def test_directory_recreated_after_external_move_reports_changes(self, sample_music_files, fm, signals,
                                                                     wait_until):
        """A directory created where another program moved a directory away from is watched afresh."""
        music_dir, _ = sample_music_files
        old_dir = music_dir / 'classical'
        fm.list_folder_contents(music_dir)
        fm.list_folder_contents(old_dir)
        old_dir.rename(music_dir.parent / 'elsewhere')
        assert wait_until(lambda: str(music_dir) in signals)
        assert 'classical' not in names(fm.list_folder_contents(music_dir))

        old_dir.mkdir()
        (old_dir / 'satie.mid').write_bytes(b'midi')
        assert names(fm.list_folder_contents(old_dir)) == {'satie.mid'}
        (old_dir / 'satie.mid').unlink()

        assert wait_until(lambda: str(old_dir) in signals)
        assert fm.list_folder_contents(old_dir) == []

    def test_download_hidden_until_stable(self, fm, signals, wait_until, fast_stability):
        test_search_path = fm.get_search_paths()[0]
        fm.list_folder_contents(test_search_path)
        download_path = normalize_path(test_search_path) / 'downloading.mid'

        thread = write_slowly(download_path)
        assert wait_until(lambda: not thread.is_alive())

        assert signals == [], 'No change should be reported while the file is being written'
        assert download_path not in fm.list_folder_contents(test_search_path)

        assert wait_until(lambda: signals == [str(download_path.parent)])
        assert download_path in fm.list_folder_contents(test_search_path)

    def test_download_stays_hidden_during_other_changes(self, sample_music_files, fm, signals, wait_until,
                                                        fast_stability):
        """Unrelated changes in the same directory do not reveal a file still being written."""
        music_dir, created_files = sample_music_files
        fm.list_folder_contents(music_dir)
        download_path = music_dir / 'downloading.mid'

        thread = write_slowly(download_path, chunks=10)
        assert wait_until(download_path.exists)
        created_files['song1.mid'].unlink()
        assert wait_until(lambda: str(music_dir) in signals)
        (music_dir / 'jazz').mkdir()
        assert wait_until(lambda: 'jazz' in names(fm.list_folder_contents(music_dir)))

        assert thread.is_alive(), 'Download finished too early for this test to be meaningful'
        assert download_path not in fm.list_folder_contents(music_dir)
        assert wait_until(lambda: download_path in fm.list_folder_contents(music_dir))

    def test_file_deleted_while_downloading_is_never_listed(self, sample_music_files, fm, fast_stability):
        music_dir, _ = sample_music_files
        fm.list_folder_contents(music_dir)
        partial = music_dir / 'partial.mid'

        partial.write_bytes(b'part')
        QtTest.QTest.qWait(200)
        partial.unlink()
        QtTest.QTest.qWait(1000)  # longer than the stability duration

        assert partial not in fm.list_folder_contents(music_dir)


class TestFileAdded:
    """file_added reports files that arrive from outside, once they are complete."""

    @pytest.fixture
    def added(self, fm):
        received = []
        fm.file_added.connect(received.append)
        return received

    def test_download_reported_once_complete(self, sample_music_files, fm, added, wait_until, fast_stability):
        music_dir, _ = sample_music_files
        fm.list_folder_contents(music_dir)

        thread = write_slowly(music_dir / 'new.mid')
        assert wait_until(lambda: not thread.is_alive())
        assert added == []

        assert wait_until(lambda: added == [str(music_dir / 'new.mid')])

    def test_moved_file_not_reported(self, sample_music_files, fm, added, signals, wait_until, fast_stability):
        music_dir, created_files = sample_music_files

        fm.move_file(created_files['song1.mid'], music_dir / 'classical' / 'song1.mid')
        assert wait_until(lambda: str(music_dir / 'classical') in signals)
        QtTest.QTest.qWait(800)  # longer than the stability duration

        assert added == []
