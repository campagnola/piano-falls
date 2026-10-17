"""
Tests for the pianofalls.file_tree module.

These tests verify that the tree shows what is on disk, follows changes made by other
programs, and carries out the rename / move / delete actions a user can trigger.
"""
import pytest

from pianofalls.file_tree import FileTree, FileTreeItem
from pianofalls.qt import QtTest, QtWidgets
from pianofalls.song_repository import SongRepository


@pytest.fixture
def music_dir(sample_music_files, isolated_file_manager):
    return sample_music_files[0]


@pytest.fixture
def tree(music_dir):
    # Song metadata (shown in the tree) must not remember files from other tests,
    # or identical sample files are reported as duplicates.
    SongRepository._instance = None
    tree = FileTree()
    tree.set_roots([str(music_dir)])
    yield tree
    tree.deleteLater()
    SongRepository._instance = None


@pytest.fixture(autouse=True)
def dialogs(monkeypatch):
    """Keep tests from blocking on modal dialogs.

    Confirmations are answered Yes. Warnings, errors, and any other message box are
    recorded instead of shown, so tests can assert that none appeared.
    """
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, 'question', lambda *args, **kwargs: QtWidgets.QMessageBox.Yes)
    monkeypatch.setattr(QtWidgets.QMessageBox, 'warning', lambda parent, title, text, *args: shown.append(text))
    monkeypatch.setattr(QtWidgets.QMessageBox, 'critical', lambda parent, title, text, *args: shown.append(text))
    for name in ('exec', 'exec_'):
        monkeypatch.setattr(QtWidgets.QMessageBox, name, lambda box: shown.append(box.text()))
    yield shown
    assert shown == [], f"Unexpected dialogs: {shown}"


def find_item(tree, path):
    for item in tree._iter_items():
        if item.path == path:
            return item
    return None


def child_names(tree, dir_path):
    """Names shown under the tree item for dir_path (expanding it if needed)."""
    item = find_item(tree, dir_path)
    item.setExpanded(True)
    return {item.child(i).text(0) for i in range(item.childCount()) if isinstance(item.child(i), FileTreeItem)}


def select_only(tree, path):
    tree.clearSelection()
    find_item(tree, path).setSelected(True)


class TestDisplay:

    def test_shows_folders_and_supported_files(self, tree, music_dir):
        assert child_names(tree, music_dir) == {
            'song1.mid', 'song2.midi', 'song3.xml', 'song4.mxl', 'song5.musicxml', 'classical'
        }
        assert child_names(tree, music_dir / 'classical') == {'bach.mid'}


class TestExternalChanges:

    def test_new_file_appears_once_stable(self, tree, music_dir, wait_until, fast_stability):
        child_names(tree, music_dir)

        (music_dir / 'downloaded.mid').write_bytes(b'midi')

        assert wait_until(lambda: 'downloaded.mid' in child_names(tree, music_dir))

    def test_file_being_written_is_not_shown(self, tree, music_dir, wait_until, fast_stability):
        """A partially written file stays out of the tree even when its folder is refreshed."""
        child_names(tree, music_dir)
        partial = music_dir / 'partial.mid'
        partial.write_bytes(b'part')
        QtTest.QTest.qWait(100)

        # Removing another file refreshes the folder while partial.mid is still unstable
        (music_dir / 'song1.mid').unlink()
        assert wait_until(lambda: 'song1.mid' not in child_names(tree, music_dir))

        assert 'partial.mid' not in child_names(tree, music_dir)

    def test_deleted_file_disappears(self, tree, music_dir, wait_until):
        child_names(tree, music_dir / 'classical')

        (music_dir / 'classical' / 'bach.mid').unlink()

        assert wait_until(lambda: child_names(tree, music_dir / 'classical') == set())


class TestUserActions:

    def test_rename_file(self, tree, music_dir, wait_until):
        find_item(tree, music_dir / 'song1.mid').setText(0, 'renamed.mid')

        assert (music_dir / 'renamed.mid').exists()
        assert not (music_dir / 'song1.mid').exists()
        assert wait_until(lambda: find_item(tree, music_dir / 'renamed.mid') is not None)
        assert find_item(tree, music_dir / 'song1.mid') is None

    def test_rename_to_existing_name_is_refused(self, tree, music_dir, dialogs):
        item = find_item(tree, music_dir / 'song1.mid')

        item.setText(0, 'song3.xml')

        assert len(dialogs) == 1
        dialogs.clear()
        assert item.text(0) == 'song1.mid'
        assert (music_dir / 'song1.mid').read_bytes() == b'fake midi content for song1'
        assert (music_dir / 'song3.xml').read_bytes() == b'<musicxml>fake musicxml content</musicxml>'

    def test_rename_expanded_folder_keeps_children_usable(self, tree, music_dir, wait_until):
        child_names(tree, music_dir / 'classical')

        find_item(tree, music_dir / 'classical').setText(0, 'baroque')

        assert wait_until(lambda: find_item(tree, music_dir / 'baroque') is not None)
        assert child_names(tree, music_dir / 'baroque') == {'bach.mid'}
        opened = []
        tree.file_double_clicked.connect(opened.append)
        tree.on_item_double_clicked(find_item(tree, music_dir / 'baroque' / 'bach.mid'), 0)
        assert opened == [str(music_dir / 'baroque' / 'bach.mid')]

    def test_delete_file(self, tree, music_dir, wait_until):
        select_only(tree, music_dir / 'song1.mid')

        tree.trigger_delete()

        assert not (music_dir / 'song1.mid').exists()
        assert wait_until(lambda: 'song1.mid' not in child_names(tree, music_dir))

    def test_delete_folder(self, tree, music_dir, wait_until):
        child_names(tree, music_dir / 'classical')
        select_only(tree, music_dir / 'classical')

        tree.trigger_delete()

        assert not (music_dir / 'classical').exists()
        assert wait_until(lambda: 'classical' not in child_names(tree, music_dir))

    def test_move_file_with_menu(self, tree, music_dir, wait_until):
        child_names(tree, music_dir / 'classical')
        items = [find_item(tree, music_dir / 'song1.mid')]
        menu = tree._build_move_to_menu(items)
        root_menu = menu.actions()[0].menu()
        move_to_classical = next(a for a in root_menu.actions() if a.text() == 'classical')

        move_to_classical.trigger()

        assert (music_dir / 'classical' / 'song1.mid').exists()
        assert wait_until(lambda: 'song1.mid' in child_names(tree, music_dir / 'classical'))
        assert wait_until(lambda: 'song1.mid' not in child_names(tree, music_dir))

    def test_search_root_cannot_be_deleted(self, tree, music_dir):
        select_only(tree, music_dir)

        tree.trigger_delete()

        assert music_dir.exists()
        assert find_item(tree, music_dir) is not None
