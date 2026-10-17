import os
import pathlib
from .qt import QtCore, QtWidgets, QtGui, Signal, QAction, Qt
from .file_manager import FileManager
from .paths import normalize_path
from .song_repository import SongRepository


class FileTree(QtWidgets.QTreeWidget):

    file_double_clicked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setHeaderLabels(['File', 'Rating', 'Difficulty', 'Tags'])
        self.itemDoubleClicked.connect(self.on_item_double_clicked)
        self.itemExpanded.connect(self.on_item_expanded)
        self.itemClicked.connect(self.on_item_clicked)
        self.setEditTriggers(self.EditKeyPressed)
        # allow sorting
        self.setSortingEnabled(True)
        self.itemChanged.connect(self.on_item_changed)
        # enable multi-selection
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)

        self.rename_action = QAction('Rename', self)
        self.delete_action = QAction('Delete', self)
        self.rename_action.triggered.connect(self.trigger_rename)
        self.delete_action.triggered.connect(self.trigger_delete)

        # The tree only displays the file system: it lists and changes files through
        # FileManager, and refreshes when FileManager reports a directory change.
        self.file_manager = FileManager.get_instance()
        self.file_manager.directory_changed.connect(self._on_directory_changed)
        self.song_repository = SongRepository.get_instance()

    def on_item_double_clicked(self, item, column):
        if item.path.is_file():
            self.file_double_clicked.emit(str(item.path))

    def on_item_clicked(self, item, column):
        """Show rating widget for column 1 or tag picker for column 3."""
        if not isinstance(item, FileTreeItem) or not item.path.is_file():
            return
        if column == 1:
            self._show_rating_widget(item)
        elif column == 3:
            self._show_tag_widget(item)

    def _show_tag_widget(self, item):
        """Show tag picker popup for item."""
        from .tag_widget import TagPickerWidget
        from .song_info import SongInfo
        from .config import config

        try:
            song_info = SongRepository.get_instance().get_song_info(str(item.path))
            current_tags = song_info.get_setting('tags')
        except Exception:
            return

        # Include any song tags that aren't in the global list yet
        all_tags = list(config.get_all_tags())
        all_tags_set = set(all_tags)
        for tag in current_tags:
            if tag not in all_tags_set:
                all_tags.append(tag)

        widget = TagPickerWidget(all_tags, current_tags, parent=self)

        def on_tags_changed(new_tags):
            song_info.update_settings(tags=new_tags)
            item._update_tags_display()

        widget.tags_changed.connect(on_tags_changed)

        cursor_pos = QtGui.QCursor.pos()
        widget.move(cursor_pos.x() + 10, cursor_pos.y() + 10)
        widget.show()

    def _show_rating_widget(self, item):
        """Show rating popup for item."""
        from .rating_widget import RatingWidget

        try:
            song_info = self.song_repository.get_song_info(str(item.path))
            current_rating = song_info.get_setting('rating')
        except Exception:
            return

        widget = RatingWidget(current_rating, parent=self)

        def on_rating_changed(new_rating):
            song_info.update_settings(rating=new_rating)
            item._update_rating_display()

        widget.rating_changed.connect(on_rating_changed)

        # Position near cursor
        cursor_pos = QtGui.QCursor.pos()
        widget.move(cursor_pos.x() + 10, cursor_pos.y() + 10)
        widget.show()

    def _on_directory_changed(self, path):
        """Reload the tree item for a directory whose contents FileManager reports changed."""
        item = self._find_item(pathlib.Path(path))
        # Unexpanded directories load their contents lazily on expand
        if item is not None and item.children_loaded:
            item.reload_children()

    def _find_item(self, path):
        """Return the FileTreeItem displaying path, or None if it is not in the tree."""
        for item in self._iter_items():
            if item.path == path:
                return item
        return None

    def set_roots(self, roots):
        self.clear()
        for root in roots:
            self.add_root(root)

    def add_root(self, root):
        path = normalize_path(root)
        if not path.exists():
            return
        item = FileTreeItem(path)
        # Search paths come from config and are not renamed from the tree
        item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
        self.addTopLevelItem(item)
        item.setExpanded(True)
        self.resizeColumnToContents(0)

    def on_item_expanded(self, item):
        item.load_children()

    # if item is edited, rename the file
    def on_item_changed(self, item, column):
        if column == 0:
            new_name = item.text(0).strip()
            if not new_name or new_name == item.path.name:
                with QtCore.QSignalBlocker(self):
                    item.setText(0, item.path.name)
                return

            # On success the tree is refreshed by FileManager's directory_changed signal
            try:
                self.file_manager.rename_file(item.path, new_name)
            except FileExistsError:
                QtWidgets.QMessageBox.warning(
                    self,
                    'Rename Failed',
                    f"A file or directory named '{new_name}' already exists."
                )
                with QtCore.QSignalBlocker(self):
                    item.setText(0, item.path.name)
            except OSError as exc:
                QtWidgets.QMessageBox.critical(
                    self,
                    'Rename Failed',
                    f"Could not rename '{item.path.name}' to '{new_name}'.\n{exc}"
                )
                with QtCore.QSignalBlocker(self):
                    item.setText(0, item.path.name)

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        if not isinstance(item, FileTreeItem):
            return

        selected_items = self._editable_selection()
        if not selected_items:
            return

        menu = QtWidgets.QMenu(self)

        # Only show rename for single selection
        if len(selected_items) == 1:
            menu.addAction(self.rename_action)

        menu.addAction(self.delete_action)

        # Add "Move to..." submenu with folder hierarchy
        move_menu = self._build_move_to_menu(selected_items)
        if move_menu is not None:
            menu.addMenu(move_menu)

        menu.exec(event.globalPos())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete:
            if self._editable_selection():
                self.trigger_delete()
                return
        elif event.key() == Qt.Key_F2:
            if self._editable_selection():
                self.trigger_rename()
                return
        super().keyPressEvent(event)

    def _editable_selection(self):
        """Return the selected items whose files may be renamed, moved or deleted.

        Top-level items are the configured search paths, which are not changed
        from the tree.
        """
        return [item for item in self.selectedItems()
                if isinstance(item, FileTreeItem) and item.parent() is not None]

    def trigger_rename(self):
        # Only allow rename for single selection
        selected = self._editable_selection()
        if len(selected) != 1:
            return
        item = selected[0]
        self.scrollToItem(item)
        self.editItem(item, 0)

    def trigger_delete(self):
        items = self._editable_selection()
        if not items:
            return

        # Create confirmation message
        if len(items) == 1:
            message = f"Delete '{items[0].path.name}'?"
        else:
            message = f"Delete {len(items)} items?"
        if any(item.path.is_dir() for item in items):
            message += "\nFolders are deleted with everything inside them."

        response = QtWidgets.QMessageBox.question(
            self,
            'Confirm Delete',
            message,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if response != QtWidgets.QMessageBox.Yes:
            return

        # Delete all selected items using FileManager; the tree is refreshed by
        # FileManager's directory_changed signal
        for item in items:
            try:
                self.file_manager.delete_file(item.path)
            except OSError as exc:
                QtWidgets.QMessageBox.critical(
                    self,
                    'Delete Failed',
                    f"Could not delete '{item.path}'.\n{exc}"
                )

    def _build_move_to_menu(self, source_items):
        """Build a hierarchical menu showing all valid destination folders."""
        move_menu = QtWidgets.QMenu('Move to...', self)

        def mk_move_callback(source_items, destination_path):
            def callback():
                self._perform_move(source_items, destination_path)
            return callback

        path_menus = {}
        for i in range(self.topLevelItemCount()):
            item = self.topLevelItem(i)
            if isinstance(item, FileTreeItem) and item.path.is_dir():
                for (dirpath, dirnames, filenames) in os.walk(item.path):
                    parent_path, name = os.path.split(dirpath)
                    parent_menu = path_menus.get(parent_path, move_menu)
                    callback = mk_move_callback(source_items, pathlib.Path(dirpath))
                    if len(dirnames) == 0:
                        # Add folder as action (immediately move here)
                        action = parent_menu.addAction(name)
                        action.triggered.connect(callback)
                    else:
                        # folder has subfolders; make a tree and add action inside
                        path_menus[dirpath] = submenu = parent_menu.addMenu(name)
                        action = submenu.addAction(f'← Move here')
                        action.triggered.connect(mk_move_callback(source_items, pathlib.Path(dirpath)))
                        submenu.addSeparator()

        return move_menu

    def _perform_move(self, source_items, destination_path):
        """Move source_items into destination_path folder."""
        # Ensure source_items is a list
        if not isinstance(source_items, list):
            source_items = [source_items]

        # Check for conflicts
        conflicts = []
        for item in source_items:
            final_destination = destination_path / item.path.name
            if final_destination.exists():
                conflicts.append(item.path.name)

        if conflicts:
            QtWidgets.QMessageBox.warning(
                self,
                'Move Not Allowed',
                f"The following items already exist in the destination:\n" + "\n".join(conflicts)
            )
            return

        # Create confirmation message
        if len(source_items) == 1:
            message = f"Move '{source_items[0].path.name}' to '{destination_path}'?"
        else:
            message = f"Move {len(source_items)} items to '{destination_path}'?"

        confirmation = QtWidgets.QMessageBox.question(
            self,
            'Confirm Move',
            message,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if confirmation != QtWidgets.QMessageBox.Yes:
            return

        # Move all items; the tree is refreshed by FileManager's directory_changed signal
        for item in source_items:
            source_path = item.path
            try:
                self.file_manager.move_file(source_path, destination_path / source_path.name)
            except OSError as exc:
                QtWidgets.QMessageBox.critical(
                    self,
                    'Move Failed',
                    f"Could not move '{source_path}' to '{destination_path}'.\n{exc}"
                )

    def _iter_items(self):
        root = self.invisibleRootItem()
        stack = [root]
        while stack:
            current = stack.pop()
            for index in range(current.childCount()):
                child = current.child(index)
                stack.append(child)
                if isinstance(child, FileTreeItem):
                    yield child

    def search(self, search_text):
        """
        Filter the tree to show only items matching the search query.

        Accepts comma-separated tokens (see search_bar.parse_search_query for syntax).
        Walks the search roots for candidate files, then applies metadata filters
        using the metadata recorded for each file's path.
        """
        from .search_bar import parse_search_query

        search_text = search_text.strip()

        if not search_text:
            for item in self._iter_items():
                item.setHidden(False)
            return

        filters = parse_search_query(search_text)
        has_text = bool(filters['text'])
        has_rating = filters['rating_min'] is not None or filters['rating_max'] is not None
        has_tags = bool(filters['tags'])

        if not (has_text or has_rating or has_tags):
            for item in self._iter_items():
                item.setHidden(False)
            return

        # Find all matching files
        matching_paths = set()
        for i in range(self.topLevelItemCount()):
            root_item = self.topLevelItem(i)
            if isinstance(root_item, FileTreeItem) and root_item.path.is_dir():
                for file_path in self.file_manager.iter_music_files(root_item.path):
                    filename = file_path.name

                    # Text filter: all terms must appear in filename
                    if has_text and any(term not in filename.lower() for term in filters['text']):
                        continue

                    # Metadata filters use recorded song metadata (no SHA computation needed)
                    if has_rating or has_tags:
                        song_info = self.song_repository.recorded_song(file_path)
                        settings = song_info.get_settings() if song_info is not None else {}

                        if has_rating:
                            rating = settings.get('rating', 0)
                            if filters['rating_min'] is not None and rating < filters['rating_min']:
                                continue
                            if filters['rating_max'] is not None and rating > filters['rating_max']:
                                continue

                        if has_tags:
                            song_tags = settings.get('tags', [])
                            full_lower = {t.lower() for t in song_tags}
                            leaf_lower = {t.rsplit('/', 1)[-1].lower() for t in song_tags}
                            all_tag_vals = full_lower | leaf_lower
                            if not all(req in all_tag_vals for req in filters['tags']):
                                continue

                    matching_paths.add(file_path)
                    # Add all parent directories so the tree stays navigable
                    parent = file_path.parent
                    while parent != root_item.path.parent:
                        matching_paths.add(parent)
                        parent = parent.parent

        # Lazy-load and show/hide items
        self._filter_tree(matching_paths)

    def _filter_tree(self, matching_paths):
        """Hide/show items based on matching_paths set."""
        for item in self._iter_items():
            if item.path in matching_paths:
                # This item should be visible
                item.setHidden(False)
                # Ensure parent folders are loaded
                if item.path.is_dir() and not item.children_loaded:
                    item.load_children()
            else:
                # Check if this is a directory that contains matching descendants
                is_ancestor = False
                if item.path.is_dir():
                    for matching_path in matching_paths:
                        try:
                            matching_path.relative_to(item.path)
                            is_ancestor = True
                            break
                        except ValueError:
                            continue

                if is_ancestor:
                    # This directory contains matches, show it and load children
                    item.setHidden(False)
                    if not item.children_loaded:
                        item.load_children()
                else:
                    # No matches, hide this item
                    item.setHidden(True)

class FileTreeItem(QtWidgets.QTreeWidgetItem):
    """Tree item displaying one file or directory, as listed by FileManager."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.setText(0, path.parts[-1])
        flags = self.flags() | QtCore.Qt.ItemFlag.ItemIsEditable
        if self.path.is_dir():
            self._loading_item = QtWidgets.QTreeWidgetItem(['loading..'])
            self.addChild(self._loading_item)
        else:
            # Update rating and tags display for files
            self._update_rating_display()
            self._update_tags_display()
        self.setFlags(flags)
        self.children_loaded = False

    def __lt__(self, other):
        if isinstance(other, FileTreeItem):
            return self.path < other.path
        return super().__lt__(other)
    
    def load_children(self):
        if self.children_loaded:
            return        

        if not self.path.is_dir():
            return

        if getattr(self, '_loading_item', None) is not None:
            try:
                self.removeChild(self._loading_item)
            except RuntimeError:
                pass
            self._loading_item = None

        existing = {}
        for index in range(self.childCount()):
            child = self.child(index)
            if isinstance(child, FileTreeItem):
                existing[child.path] = child

        seen_paths = set()
        for child_path in FileManager.get_instance().list_folder_contents(self.path):
            seen_paths.add(child_path)
            item = existing.get(child_path)
            if item is None:
                item = FileTreeItem(child_path)
                self.addChild(item)
            else:
                item.setText(0, child_path.name)
                # Update rating and tags when reloading
                if child_path.is_file():
                    item._update_rating_display()
                    item._update_tags_display()

        for index in reversed(range(self.childCount())):
            child = self.child(index)
            if isinstance(child, FileTreeItem) and child.path not in seen_paths:
                self.removeChild(child)

        self.children_loaded = True

    def reload_children(self):
        self.children_loaded = False
        self.load_children()

    def _update_rating_display(self):
        """Update the rating column display based on song rating in config."""
        if not self.path.is_file():
            return
        try:
            from .song_info import SongInfo
            from .rating_widget import rating_to_stars
            song_info = SongRepository.get_instance().get_song_info(str(self.path))
            rating = song_info.get_setting('rating')
            stars = rating_to_stars(rating)
            # Don't show stars for unrated files in the tree
            self.setText(1, stars if rating > 0 else '')
        except Exception:
            # If file can't be loaded or isn't a valid song, leave blank
            self.setText(1, '')

    def _update_tags_display(self):
        """Update the tags column display based on song tags in config."""
        if not self.path.is_file():
            return
        try:
            from .song_info import SongInfo
            song_info = SongRepository.get_instance().get_song_info(str(self.path))
            tags = song_info.get_setting('tags')
            # Show leaf part of each tag (after last "/") comma-separated
            leaves = [t.rsplit('/', 1)[-1] for t in tags]
            self.setText(3, ', '.join(leaves))
        except Exception:
            self.setText(3, '')
