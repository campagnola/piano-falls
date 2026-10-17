"""SongRepository class providing centralized song metadata management for Piano Falls.

This module manages song metadata using individual JSON files for each unique song SHA.
Replaces the song-related functionality that was previously handled by the Config class.
"""

import os
import hashlib
import pathlib
from .config import config
from .paths import normalize_path


class SongRepository:
    """
    Centralized repository for managing song metadata.

    Manages song metadata using individual JSON files stored in ~/.pianofalls/songs/.
    Each file is named by the SHA hash of the song content and contains all metadata
    for songs with that SHA.

    Files are matched to songs in two ways:
    - A recorded path (one listed in a song's known_files) always maps to that song,
      even if the file has been edited since. Recorded files are never hashed.
    - An unrecorded path is hashed and matched by content. If its content matches a
      song that has no other existing file, it is new or has been moved, and is
      recorded. If another existing file has the same content, it is a duplicate,
      and is left unrecorded until the user decides what to keep (see
      duplicates.DuplicateChecker).

    Lookups never ask the user anything or delete files.

    Implements singleton pattern to ensure consistent state across the application.
    """

    _instance = None

    @classmethod
    def get_instance(cls):
        """Get the singleton SongRepository instance."""
        if cls._instance is None:
            cls._instance = SongRepository()
        return cls._instance

    def __init__(self):
        """Initialize SongRepository singleton."""
        if SongRepository._instance is not None:
            raise RuntimeError("Use SongRepository.get_instance() instead of direct instantiation")

        # Cache for loaded SongInfo instances: SHA -> SongInfo
        self._song_cache = {}

        # Recorded file path (str) -> SongInfo. An entry may outlive the song's
        # record of the path (e.g. after verify_files drops a missing file), so
        # recorded_song() checks it against song_info.known_files.
        self._songs_by_path = {}

        # Content hashes of files: path (str) -> (size, mtime_ns, sha)
        self._sha_cache = {}

        # Whether every song's metadata has been read from the songs directory
        self._all_loaded = False

        # Set this instance as the singleton
        SongRepository._instance = self

    def load_all_songs(self):
        """
        Load all song metadata from ~/.pianofalls/songs/*.json files.

        Scans the songs directory for JSON files and loads them into the cache.
        Also removes any stale entries based on the configured threshold.
        Songs that are already cached are kept as they are, so SongInfo instances
        held elsewhere stay current.

        Returns
        -------
        dict
            Dictionary mapping SHA to SongInfo for all loaded songs
        """
        from .song_info import SongInfo

        for json_path in config.songs_dir.glob("*.json"):
            # Extract SHA from filename
            sha = json_path.stem
            try:
                # Use the cached instance, or create one and let it load from the file
                song_info = self._song_cache.get(sha)
                if song_info is None:
                    song_info = SongInfo(sha)

                # Check if stale and remove if needed
                if song_info.is_stale():
                    self._remove_stale_song(sha, json_path)
                    continue

                self._add_to_cache(song_info)

            except Exception as e:
                print(f"Warning: Could not load song metadata from {json_path}: {e}")

        self._all_loaded = True
        return self._song_cache

    def get_song_info(self, filepath):
        """
        Get the SongInfo for a file path, recording the path when it is not a duplicate.

        This is the main entry point for getting song metadata. Recorded paths are
        looked up without hashing. Unrecorded paths are hashed and matched by
        content, and recorded unless they duplicate another existing file (see the
        class docstring).

        Parameters
        ----------
        filepath : str or pathlib.Path
            Path to the song file

        Returns
        -------
        SongInfo
            SongInfo instance for this file
        """
        song_info = self.recorded_song(filepath)
        if song_info is not None:
            return song_info

        song_info = self._song_for_sha(self._compute_sha(filepath))
        if not self.find_duplicates(filepath):
            self.record_file(filepath)
        return song_info

    def recorded_song(self, filepath):
        """
        Return the SongInfo a path is recorded with, or None if it is not recorded.

        Parameters
        ----------
        filepath : str or pathlib.Path

        Returns
        -------
        SongInfo or None
        """
        if not self._all_loaded:
            self.load_all_songs()
        filepath = str(normalize_path(filepath))
        song_info = self._songs_by_path.get(filepath)
        if song_info is not None and filepath in song_info.known_files:
            return song_info
        return None

    def unrecorded_files(self, filepaths):
        """
        Return the paths, of those given, that are not recorded with any song.

        Parameters
        ----------
        filepaths : iterable of str or pathlib.Path

        Returns
        -------
        list of pathlib.Path
            Normalized paths
        """
        return [normalize_path(p) for p in filepaths if self.recorded_song(p) is None]

    def find_duplicates(self, filepath):
        """
        Return the other existing recorded files whose content matches a file.

        Parameters
        ----------
        filepath : str or pathlib.Path
            Path to a file, normally one that is not recorded yet

        Returns
        -------
        list of str
            Recorded paths, excluding filepath itself
        """
        if not self._all_loaded:
            self.load_all_songs()
        filepath = str(normalize_path(filepath))
        song_info = self._song_cache.get(self._compute_sha(filepath))
        if song_info is None:
            return []
        song_info.verify_files()
        return [f for f in song_info.known_files if f != filepath]

    def record_file(self, filepath):
        """
        Record a file with the song matching its current content.

        Parameters
        ----------
        filepath : str or pathlib.Path
        """
        filepath = str(normalize_path(filepath))
        song_info = self._song_for_sha(self._compute_sha(filepath))
        song_info.add_file(filepath)
        self._songs_by_path[filepath] = song_info

    def _song_for_sha(self, sha):
        """Return the cached SongInfo for a SHA, creating it if needed."""
        from .song_info import SongInfo

        if sha not in self._song_cache:
            self._add_to_cache(SongInfo(sha))
        return self._song_cache[sha]

    def _add_to_cache(self, song_info):
        """Add a SongInfo to the cache and index its recorded paths."""
        self._song_cache[song_info.sha] = song_info
        for filepath in song_info.known_files:
            self._songs_by_path[filepath] = song_info

    def _compute_sha(self, filepath):
        """
        Compute SHA-1 hash of a file.

        Hashes are cached until the file's size or modification time changes.

        Parameters
        ----------
        filepath : str or pathlib.Path
            Path to file

        Returns
        -------
        str
            SHA-1 hash as hexadecimal string
        """
        filepath = str(normalize_path(filepath))
        try:
            stat = os.stat(filepath)
            cached = self._sha_cache.get(filepath)
            if cached is not None and cached[:2] == (stat.st_size, stat.st_mtime_ns):
                return cached[2]
            with open(filepath, 'rb') as f:
                data = f.read()
        except OSError as e:
            raise ValueError(f"Could not read file for SHA calculation: {filepath}") from e
        sha = hashlib.sha1()
        sha.update(data)
        sha = sha.hexdigest()
        self._sha_cache[filepath] = (stat.st_size, stat.st_mtime_ns, sha)
        return sha

    def _remove_stale_song(self, sha, json_path):
        """
        Remove a stale song metadata file.

        Parameters
        ----------
        sha : str
            SHA hash of the song
        json_path : str
            Path to the JSON metadata file to remove
        """
        try:
            os.remove(json_path)
            print(f"Removed stale song metadata: {sha}")
        except OSError as e:
            print(f"Warning: Could not remove stale metadata file {json_path}: {e}")

        # Also remove from cache if present
        if sha in self._song_cache:
            del self._song_cache[sha]
