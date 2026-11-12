"""Recording of practice sessions, for offline evaluation of the Follow modes.

A recording captures everything needed to replay a session through any Follow
Player tracker (see replay.py) without the app, the MIDI device or the score
file: a snapshot of the score's notes, the settings in effect, and a timeline of
key presses and of everything the user did to the scroller.

File format (JSON)::

    {
      "version": 1,
      "song_file": "/path/to/song.xml",       # for reference only
      "recorded_at": "2026-10-17T14:03:12",
      "notes": [[start_time, midi_note, duration, track_name], ...],  # Song.notes order
      "settings": {                            # in effect when recording started
        "scroll_mode": "follow", "speed": 1.0, "play_line": 0.5, "zoom": 1.0,
        "patience": 0.7, "start_time": 12.0, "scrolling": true,
        "loops": [{"start": ..., "end": ..., "active": true}, ...],
        "params": {"follow_match_window": 2.0, ...}   # every Follow-mode config key
      },
      "events": [{"t": seconds_since_start, "type": ..., ...}, ...]
    }

Event types (``t`` is real time in seconds since recording started; note events
use the MIDI driver's own timestamp):

* ``note_on`` (``note``, ``velocity``), ``note_off`` (``note``)
* ``player_notes`` (``indices``): which notes are on 'player' tracks; always the
  first event, and repeated whenever track modes change
* ``seek`` (``time``): the user moved the play head (mouse, wheel, overview)
* ``loop_wrap`` (``time``): the live head crossed an active loop end and jumped
  back to ``time``. Informational: a replay applies loops to its own head.
* ``loops`` (``loops``), ``speed`` (``speed``), ``scrolling`` (``on``),
  ``mode`` (``name``), ``play_line`` (``seconds``, at 100% zoom), ``zoom`` (``zoom``),
  ``patience`` (``patience``),
  ``params`` (``params``): settings changed
* ``head`` (``time``): the live display position, sampled every
  ``HEAD_SAMPLE_INTERVAL`` seconds
"""

import datetime
import json
import pathlib
import re
import threading
import time


RECORDING_VERSION = 1
HEAD_SAMPLE_INTERVAL = 0.05  # seconds between 'head' samples


class Recorder:
    """Accumulates one recording in memory; thread-safe, written out by ``save``."""

    def __init__(self, song_file, notes, settings):
        """``notes`` is the song's note list; ``settings`` the dict described in
        the module docstring."""
        self._lock = threading.Lock()
        self.t0 = time.perf_counter()
        self.song_file = song_file
        self.data = {
            'version': RECORDING_VERSION,
            'song_file': song_file,
            'recorded_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'notes': [[n.start_time, n.pitch.midi_note, n.duration, _track_name(n)] for n in notes],
            'settings': settings,
            'events': [],
        }
        self._last_head_sample = None
        self.path = None  # file written by save(); chosen on the first save

    def add(self, type, perf_counter=None, **fields):
        """Append an event stamped ``perf_counter`` (default: now)."""
        if perf_counter is None:
            perf_counter = time.perf_counter()
        event = {'t': perf_counter - self.t0, 'type': type, **fields}
        with self._lock:
            self.data['events'].append(event)

    def sample_head(self, head_time):
        """Record the live head position, at most every ``HEAD_SAMPLE_INTERVAL``."""
        now = time.perf_counter()
        if self._last_head_sample is None or now - self._last_head_sample >= HEAD_SAMPLE_INTERVAL:
            self._last_head_sample = now
            self.add('head', perf_counter=now, time=head_time)

    def save(self, directory):
        """Write the recording so far to a file in ``directory``; return its path.

        The first save creates a new timestamped file; later saves overwrite it
        with the events added since.
        """
        if self.path is None:
            directory = pathlib.Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r'[^\w.-]+', '_', pathlib.Path(self.song_file).stem)
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            self.path = directory / f'{stamp}_{stem}.json'
        with self._lock:
            # Note events arrive with driver timestamps, so keep the file in time order.
            self.data['events'].sort(key=lambda e: e['t'])
            with open(self.path, 'w') as f:
                json.dump(self.data, f)
        return self.path


def _track_name(note):
    """Human-readable track label for a note (part name and staff)."""
    part = getattr(note.part, 'name', None)
    return f'{part}/{note.staff}' if part is not None else str(note.staff)


def load_recording(path):
    """Load a recording file written by ``Recorder.save``."""
    with open(path) as f:
        data = json.load(f)
    if data['version'] != RECORDING_VERSION:
        raise ValueError(f'Unsupported recording version {data["version"]} in {path}')
    return data
