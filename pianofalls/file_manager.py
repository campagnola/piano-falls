import os
import pathlib
import time
import threading
import queue
import shutil
from .qt import QtCore
from .config import config
from .paths import normalize_path


class FileStabilityMonitor(QtCore.QObject):
    """
    Background monitoring for file stability.

    Monitors files for size stability and emits file_ready when files
    have been stable for the configured duration.
    """
    # Signal emitted when a file becomes stable and ready for use
    file_ready = QtCore.Signal(str)  # file path that became ready

    # Configuration constants
    stability_duration = 3.0  # seconds - how long size must be unchanged
    check_interval = 0.5      # seconds - how often to check file sizes

    def __init__(self):
        super().__init__()
        self.monitor_queue = queue.Queue()  # Files to monitor
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()

    def monitor_file(self, file_path):
        """Queue a file for monitoring."""
        self.monitor_queue.put(pathlib.Path(file_path))

    def _monitor_loop(self):
        """
        Background thread main loop - monitors file stability.
        """
        monitor_files = {}
        while True:
            # Process any new files to monitor
            while self.monitor_queue.qsize() > 0:
                monitor_files[self.monitor_queue.get()] = [None, None]

            # Check stability of currently monitored files
            for file_path in list(monitor_files.keys()):
                try:
                    current_size = file_path.stat().st_size
                except OSError:
                    # File not accessible, remove from monitoring
                    del monitor_files[file_path]
                    continue

                # check size stability
                now = time.time()
                last_size, last_time = monitor_files[file_path]
                if last_size != current_size:
                    monitor_files[file_path] = (current_size, now)
                elif now - last_time >= self.stability_duration:
                    # File is stable, emit signal
                    self.file_ready.emit(str(file_path))
                    del monitor_files[file_path]

            time.sleep(self.check_interval)


class FileManager(QtCore.QObject):
    """
    Centralized owner of the music file system: watching, listing, and changing files.

    Manages:
    - File system watching with integrated stability monitoring
    - File operations (move, rename, delete)
    - File type filtering
    - Search path management
    - Change notifications via Qt signals
    - Coordination with background file stability monitoring

    Other components never watch or modify the file system themselves. They list
    directories with list_folder_contents(), change files with move_file(),
    rename_file() and delete_file(), and refresh when directory_changed is emitted.
    Every change, whether made through this class or by another program, is
    reported the same way: by the file system watcher, as a directory_changed signal.

    All paths are normalized with paths.normalize_path(), so the paths emitted by
    the signals compare equal to the paths returned by list_folder_contents().

    Implements singleton pattern to ensure consistent state across the application.
    """

    # Emitted with the path of a directory whose listing has changed. Removals,
    # moves made with move_file(), and new subdirectories are reported immediately;
    # new files are reported once their size has been stable (see FileStabilityMonitor).
    directory_changed = QtCore.Signal(str)

    # Emitted with the path of a file that appeared in a watched directory (by
    # download, copy, etc.) once its size has been stable. Not emitted for files
    # moved with move_file().
    file_added = QtCore.Signal(str)

    # Supported music file extensions
    supported_extensions = {'.mid', '.midi', '.mxl', '.xml', '.musicxml'}

    _instance = None

    @classmethod
    def get_instance(cls):
        """Get the singleton FileManager instance."""
        if cls._instance is None:
            cls._instance = FileManager()
        return cls._instance

    def __init__(self):
        """Initialize FileManager singleton."""
        if FileManager._instance is not None:
            raise RuntimeError("Use FileManager.get_instance() instead of direct instantiation")

        super().__init__()

        # File system watching. A directory is watched once it has been listed.
        self._watcher = QtCore.QFileSystemWatcher()
        self._watcher.directoryChanged.connect(self._on_directory_changed)

        # Last scanned entries of each watched directory, including files that are
        # hidden while they stabilize: {dir_path: set_of_paths}
        self._directory_entries = {}
        self._hidden_files = set()  # Files not yet stable/ready for listing
        self._recently_moved = set()  # Paths created by move_file, bypass stability checks
        self._stability_monitor = FileStabilityMonitor()

        # Connect to stability monitor signals
        self._stability_monitor.file_ready.connect(self._on_file_ready)

        # Set this instance as the singleton
        FileManager._instance = self

    def get_search_paths(self):
        """
        Get the list of top-level search paths for music files.

        Returns
        -------
        list of str
            List of directory paths to search for music files
        """
        return config['search_paths']

    def is_supported_file(self, path):
        """
        Check if a file has a supported music file extension (case-insensitive).

        Parameters
        ----------
        path : str or pathlib.Path
            File path to check

        Returns
        -------
        bool
            True if file extension is supported
        """
        return pathlib.Path(path).suffix.lower() in self.supported_extensions

    def list_folder_contents(self, path):
        """
        List files in a folder after applying type filtering.

        Filters to only include supported music file types and directories.
        Excludes new files that are still being written.

        Listing a directory also starts watching it, so that later changes to its
        contents are reported by directory_changed.

        Parameters
        ----------
        path : str or pathlib.Path
            Directory path to list contents for

        Returns
        -------
        list of pathlib.Path
            List of files and directories, with files filtered to supported types,
            directories first and then alphabetically (case-insensitive)
        """
        path = normalize_path(path)
        if not path.exists():
            raise FileNotFoundError(f"Directory does not exist: {path}")
        if not path.is_dir():
            raise NotADirectoryError(f"Path is not a directory: {path}")

        self._watch(path)
        contents = [p for p in self._directory_entries[path] if p not in self._hidden_files]
        return sorted(contents, key=lambda p: (not p.is_dir(), p.name.lower()))

    def iter_music_files(self, root):
        """
        Yield every supported music file beneath a directory, recursively.

        Unlike list_folder_contents(), this does not watch directories or hide
        files that are still being written.

        Parameters
        ----------
        root : str or pathlib.Path
            Directory to search

        Yields
        ------
        pathlib.Path
        """
        for dirpath, dirnames, filenames in os.walk(normalize_path(root)):
            for filename in filenames:
                if self.is_supported_file(filename):
                    yield pathlib.Path(dirpath) / filename

    def move_file(self, old_path, new_path):
        """
        Move a file or directory.

        The moved item is listed in its new directory immediately, without waiting
        for stability monitoring.

        Parameters
        ----------
        old_path : str or pathlib.Path
            Source path
        new_path : str or pathlib.Path
            Destination path

        Raises
        ------
        OSError
            If the move operation fails
        FileExistsError
            If destination already exists
        """
        old_path = normalize_path(old_path)
        new_path = normalize_path(new_path)

        if new_path.exists():
            raise FileExistsError(f"Destination already exists: {new_path}")
        if not new_path.parent.exists():
            raise FileNotFoundError(f"Destination directory does not exist: {new_path.parent}")

        # Watch source and destination so the move is reported for both
        self._watch(old_path.parent)
        self._watch(new_path.parent)

        # Track this as a moved file for immediate processing
        self._recently_moved.add(new_path)
        try:
            shutil.move(str(old_path), str(new_path))
        except OSError:
            self._recently_moved.discard(new_path)
            raise

        self._unwatch(old_path)

    def rename_file(self, old_path, new_name):
        """
        Rename a file or directory within the same directory.

        Parameters
        ----------
        old_path : str or pathlib.Path
            Current file path
        new_name : str
            New filename (not full path)

        Raises
        ------
        OSError
            If the rename operation fails
        FileExistsError
            If destination already exists
        """
        old_path = normalize_path(old_path)
        new_path = old_path.with_name(new_name)
        self.move_file(old_path, new_path)

    def delete_file(self, path):
        """
        Delete a file, or a directory and everything in it.

        Parameters
        ----------
        path : str or pathlib.Path
            Path to delete

        Raises
        ------
        OSError
            If the delete operation fails
        """
        path = normalize_path(path)

        # Watch the parent so the removal is reported
        self._watch(path.parent)
        self._unwatch(path)

        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()

    def _watch(self, dir_path):
        """Start watching a normalized directory path and record its current entries."""
        if dir_path not in self._directory_entries:
            self._watcher.addPath(str(dir_path))
            self._directory_entries[dir_path] = self._scan(dir_path)

    def _unwatch(self, path):
        """Stop watching a normalized path and every watched directory beneath it."""
        for watched in [d for d in self._directory_entries if d == path or path in d.parents]:
            self._watcher.removePath(str(watched))
            del self._directory_entries[watched]

    def _scan(self, dir_path):
        """Return the set of subdirectories and supported files in a directory."""
        entries = set()
        try:
            for item in dir_path.iterdir():
                if item.is_dir() or (item.is_file() and self.is_supported_file(item)):
                    entries.add(item)
        except (OSError, PermissionError):
            # Directory not accessible
            pass
        return entries

    def _on_directory_changed(self, dir_path):
        """
        Handle directory change notifications from QFileSystemWatcher.

        Compares the directory against its last scan. Removed entries, entries
        created by move_file, and new subdirectories are reported immediately; new
        files are hidden and handed to stability monitoring.

        Parameters
        ----------
        dir_path : str
            Directory path that changed
        """
        dir_path = pathlib.Path(dir_path)
        previous_entries = self._directory_entries[dir_path]
        current_entries = self._scan(dir_path)
        self._directory_entries[dir_path] = current_entries

        # Track whether we should emit a signal for this directory change
        should_emit_signal = False

        # Handle removed entries. QFileSystemWatcher stops watching a directory that
        # is deleted or moved away, so stop tracking it too; otherwise a directory
        # later created at the same path would never be watched.
        for removed in previous_entries - current_entries:
            self._hidden_files.discard(removed)
            self._recently_moved.discard(removed)
            self._unwatch(removed)
            should_emit_signal = True

        # Handle new entries
        for new in current_entries - previous_entries:
            if new in self._recently_moved or new.is_dir():
                # Moved items and new directories are available immediately
                self._recently_moved.discard(new)
                should_emit_signal = True
            else:
                # This is a genuinely new file that needs stability monitoring
                self._hidden_files.add(new)
                self._stability_monitor.monitor_file(new)

        if should_emit_signal:
            self.directory_changed.emit(str(dir_path))

    def _on_file_ready(self, file_path):
        """
        Handle file_ready signals from FileStabilityMonitor.

        Called when a file has become stable and ready for use.
        Unhides the file and emits file_added and a change signal for its directory.

        Parameters
        ----------
        file_path : str
            File path that became ready
        """
        file_path = pathlib.Path(file_path)

        # Unhide the file
        self._hidden_files.discard(file_path)

        # Emit change signals for the file and its directory
        self.file_added.emit(str(file_path))
        self.directory_changed.emit(str(file_path.parent))
