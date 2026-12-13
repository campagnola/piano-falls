import collections
import queue
import threading, math, time, random
from .qt import QtCore
import atexit
from .config import config
from .follow_tracker import FollowTracker
from .score_followers import HMMTracker, AlignTracker
from .warp_follower import WarpTracker
from .accompanion_follower import ACCompanionTracker
from .arhsmm_follower import ARHSMMTracker
from .recording import Recorder


class TimeScroller(QtCore.QObject):
    current_time_changed = QtCore.Signal(float)
    recording_changed = QtCore.Signal(bool)  # saving the recording to disk started (True) or stopped (False)
    recording_saved = QtCore.Signal(str)  # path the recording was saved to

    def __init__(self, display_model):
        super().__init__()
        self.current_time = 0.0
        # (time.perf_counter(), current_time) at each recent update, read by time_at()
        self.time_history = collections.deque(maxlen=64)
        self.display_model = display_model

        self.song = None

        self.target_time = 0.0  # time to scroll to
        self.scroll_tau = 0.0  # how quickly to scroll to the target time
        self.scroll_speed = 1.0 # how quickly to scroll in song seconds per real second
        self.scrolling = False
        self.scroll_mode = None
        self.play_line_seconds = 0.0  # play-line offset; used by follow mode as the late-note buffer
        self.zoom = 1.0  # display zoom; converts the play-line offset to song seconds
        self.follow_patience = config['follow_patience']  # follow-mode wait/tempo tradeoff
        self.recorder = None  # Recorder for the current song, kept in memory (see recording.py)
        self.saving_recording = False  # whether the recording is to be written to disk

        self.scroll_mode_name = None
        self.set_scroll_mode('wait')

        self.active_loops = []

        self.stop_thread = False
        self.thread = threading.Thread(target=self.auto_scroll_loop, daemon=True)
        self.thread.start()
        atexit.register(self.stop)

    def set_scrolling(self, scrolling):
        self.scrolling = scrolling
        self._record('scrolling', on=scrolling)

    def toggle_scrolling(self):
        self.set_scrolling(not self.scrolling)

    def set_song(self, song_info):
        """Set the song from a SongInfo instance."""
        self.stop_recording()  # a recording covers a single song
        self.song = song_info.get_song()
        self.song_info = song_info
        self.set_time(-2)  # Reset time before setting song on scroll mode
        self.scroll_mode.set_song(self.song)
        self.set_scrolling(True)
        self._start_recorder()

    def set_scroll_speed(self, speed):
        self.scroll_speed = speed
        self._record('speed', speed=speed)

    def set_scroll_mode(self, mode):
        # Preserve current settings before creating new scroll mode
        old_volume = None
        old_midi_output = None
        if self.scroll_mode is not None:
            old_volume = self.scroll_mode.autoplay_volume
            old_midi_output = self.scroll_mode.midi_output

        # Create new scroll mode
        self.scroll_mode = SCROLL_MODES[mode](self)
        self.scroll_mode_name = mode
        self._record('mode', name=mode)

        # Restore settings to new scroll mode
        if old_volume is not None:
            self.scroll_mode.autoplay_volume = old_volume
        if old_midi_output is not None:
            self.scroll_mode.midi_output = old_midi_output
        self.scroll_mode.set_play_line(self.play_line_song_seconds())
        self.scroll_mode.set_patience(self.follow_patience)

    def set_track_modes(self, track_modes):
        """Set the track modes for the current scroll mode"""
        if hasattr(self.scroll_mode, 'set_track_modes'):
            self.scroll_mode.set_track_modes(track_modes)
        if self.recorder is not None:
            self._record('player_notes', indices=self._player_note_indices())

    def reload_mode_parameters(self):
        """Re-read the scroll mode's tunable parameters from config."""
        self.scroll_mode.reload_parameters()
        self._record('params', params=follow_mode_settings())

    def set_time(self, time):
        """Jump the play head to ``time`` at the user's request."""
        self._record('seek', time=time)
        self._jump_to_time(time)

    def _jump_to_time(self, time):
        """Move the display and the scroll mode to ``time`` (user seeks and loop wraps)."""
        self.current_time = time
        self.time_history.clear()  # time_at() must not interpolate across the jump
        self.target_time = time
        self.scroll_mode.set_time(time)

    def set_target_time(self, time):
        self.target_time = time
        self.scroll_mode.set_time(time)

    def time_at(self, t):
        """Song time at ``time.perf_counter()`` time ``t``.

        Interpolated between recent updates, extrapolated from the last two after the
        latest, and clamped to the oldest before that.
        """
        history = list(self.time_history)  # the scroll thread appends concurrently
        if not history:
            return self.current_time
        # Consecutive pairs of updates, newest first
        for (t0, time0), (t1, time1) in zip(history[-2::-1], history[:0:-1]):
            if t >= t0:
                return time0 + (time1 - time0) * (t - t0) / (t1 - t0)
        return history[0][1]

    def scroll_by(self, delta):
        self.set_time(self.target_time + delta)

    def set_loops(self, loops):
        """Set the active loop regions from a list of loop dicts."""
        self.active_loops = [l for l in loops if l.get('active')]
        self._record('loops', loops=self.active_loops)

    def _check_loop_crossing(self, prev_time, new_time):
        """Return the loop start time if new_time crosses an active loop end, else None."""
        for loop in self.active_loops:
            if prev_time < loop['end'] <= new_time:
                return loop['start']
        return None

    def connect_midi_input(self, midi_input):
        midi_input.message.connect(self.on_midi_message)

    def connect_midi_output(self, midi_output):
        """Connect MIDI output to scroll mode"""
        if hasattr(self.scroll_mode, 'set_midi_output'):
            self.scroll_mode.set_midi_output(midi_output)

    def set_autoplay_volume(self, volume):
        """Set autoplay volume (0.0-1.0)"""
        if hasattr(self.scroll_mode, 'set_autoplay_volume'):
            self.scroll_mode.set_autoplay_volume(volume)

    def set_play_line(self, seconds):
        """Set the play-line offset, forwarding it to the scroll mode.

        Follow mode uses this as the buffer below the play line within which a
        late note may linger before the head stops waiting for it.
        """
        self.play_line_seconds = seconds
        self.scroll_mode.set_play_line(self.play_line_song_seconds())
        self._record('play_line', seconds=seconds)

    def set_zoom(self, zoom):
        """Set the display zoom, which scales the play-line offset in song time."""
        self.zoom = zoom
        self.scroll_mode.set_play_line(self.play_line_song_seconds())
        self._record('zoom', zoom=zoom)

    def play_line_song_seconds(self):
        """Song-seconds between the play line and the bottom of the screen.

        ``play_line_seconds`` is the offset at 100% zoom (a fixed screen
        distance), so it covers less song time when zoomed in.
        """
        return self.play_line_seconds / self.zoom

    def set_follow_patience(self, patience):
        """Set the follow-mode wait/tempo tradeoff (0=tempo, 1=wait)."""
        self.follow_patience = patience
        self.scroll_mode.set_patience(patience)
        self._record('patience', patience=patience)

    def on_midi_message(self, midi_input, msg):
        self.scroll_mode.on_midi_message(msg)
        if self.recorder is not None and msg.type in ('note_on', 'note_off'):
            if msg.type == 'note_on' and msg.velocity > 0:
                self._record('note_on', msg.perf_counter, note=msg.note, velocity=msg.velocity)
            else:
                self._record('note_off', msg.perf_counter, note=msg.note)

    def set_recording(self, recording):
        """Start (True) or stop (False) saving the current song's recording to disk."""
        if recording:
            self.start_recording()
        else:
            self.stop_recording()

    def start_recording(self):
        """Save the current song's recording (everything since the song was loaded).

        The recording keeps being saved until stop_recording(), which writes the
        events added in the meantime. Does nothing (and reports not saving) if no
        song is loaded.
        """
        if self.recorder is None:
            self.recording_changed.emit(False)
            return
        self.saving_recording = True
        self.recording_saved.emit(str(self._save_recording()))
        self.recording_changed.emit(True)

    def stop_recording(self):
        """Stop saving the recording to disk, after a final save of the events so far."""
        if not self.saving_recording:
            return
        path = self._save_recording()
        self.saving_recording = False
        self.recording_changed.emit(False)
        self.recording_saved.emit(str(path))

    def _start_recorder(self):
        """Begin recording key presses and scroller activity in memory for the current song."""
        settings = {
            'scroll_mode': self.scroll_mode_name,
            'speed': self.scroll_speed,
            'play_line': self.play_line_seconds,
            'zoom': self.zoom,
            'patience': self.follow_patience,
            'start_time': self.target_time,
            'scrolling': self.scrolling,
            'loops': self.active_loops,
            'params': follow_mode_settings(),
        }
        recorder = Recorder(self.song_info.filename, self.song.notes, settings)
        recorder.add('player_notes', indices=self._player_note_indices())
        self.recorder = recorder

    def _save_recording(self):
        """Write the current recording under the config directory; return its path."""
        path = self.recorder.save(config.config_dir / 'recordings')
        print(f'Saved recording to {path}')
        return path

    def _record(self, type, perf_counter=None, **fields):
        """Add an event to the recording, if one is in progress."""
        recorder = self.recorder
        if recorder is not None:
            recorder.add(type, perf_counter, **fields)

    def _player_note_indices(self):
        """Indices into ``song.notes`` of the notes the user is expected to play."""
        return [i for i, note in enumerate(self.song.notes) if self.scroll_mode.is_player_note(note)]

    def auto_scroll_loop(self):
        last_time = time.perf_counter()
        while not self.stop_thread:
            now = time.perf_counter()
            dt = now - last_time
            last_time = now

            if self.song is None:
                time.sleep(0.1)
                continue
            
            if self.scrolling:
                new_target = self.scroll_mode.update(self.current_time, dt, self.scroll_speed)
                loop_start = self._check_loop_crossing(self.current_time, new_target)
                if loop_start is not None:
                    self._record('loop_wrap', time=loop_start)
                    self._jump_to_time(loop_start)
                else:
                    self.target_time = new_target

            # Exponentially approach target
            if self.scroll_tau > 0:
                self.current_time += (self.target_time - self.current_time) * math.exp(-dt / self.scroll_tau)
            else:
                self.current_time = self.target_time
            self.time_history.append((now, self.current_time))
            self.current_time_changed.emit(self.current_time)
            recorder = self.recorder
            if recorder is not None:
                recorder.sample_head(self.current_time)

            last_note = self.song.notes[-1]
            if self.current_time > last_note.start_time + last_note.duration:
                self.set_scrolling(False)

            time.sleep(0.003)

    def stop(self):
        self.stop_thread = True
        self.thread.join()
        if self.saving_recording:
            self._save_recording()  # don't lose a recording being saved at exit


class ScrollMode:
    @classmethod
    def parameter_groups(cls):
        """Tunable parameters as ``[(group title, [TrackerParam, ...]), ...]``.

        Most modes have none; the Follow modes expose their tracker's.
        """
        return []

    def __init__(self, scroller):
        self.scroller = scroller
        self.incoming_midi = []

        # Track modes and note tracking
        self.next_note_index = 0
        self.next_autoplay_check_index = 0
        self.early_key_time = 1.0  # seconds before a note is due to be played where a key press will count as a hit
        self.track_modes = {}  # Dictionary mapping track to mode

        # Autoplay settings
        self.midi_output = None
        self.autoplay_volume = 1.0  # 0.0-1.0 scale factor
        self.play_line_seconds = 0.0  # play-line offset (used by follow mode)
        self.patience = config['follow_patience']  # wait/tempo tradeoff (used by follow mode)
        self.autoplay_volume_randomness = config['autoplay_volume_randomness'] / 100.0  # 0.0-1.0 scale
        self.active_autoplay_notes = {}  # Map note_id -> note object for fast lookup

        self.set_song(self.scroller.song)

    def on_midi_message(self, msg):
        if msg.type in ['note_on', 'note_off']:
            self.incoming_midi.append(msg)

    def set_song(self, song):
        # Stop notes from previous song
        self.stop_all_midi()
        self.song = song
        self.next_note_index = 0
        self.next_autoplay_check_index = 0
        if song is None:
            return
        # mark all notes as unplayed
        self.set_time(self.scroller.target_time)

    def set_time(self, new_time):
        """Called when the scroller is set to a new time"""
        # Stop active notes before time jump
        self.stop_all_midi()
        self.reset_future_notes_played(new_time)

    def check_midi(self):
        """Return all midi messages received since the last call"""
        messages = self.incoming_midi
        self.incoming_midi = []
        return messages

    def set_track_modes(self, track_modes):
        """Set the track modes for this scroll mode"""
        # Stop notes that might be from tracks changing away from autoplay
        self.stop_all_midi()
        self.track_modes = track_modes
        self.restart(self.restart_time())

    def restart_time(self):
        """Song time to restart from after a track-mode or parameter change."""
        return self.scroller.target_time

    def restart(self, time):
        """Re-derive per-note state at ``time`` after a track-mode or parameter change."""
        self.reset_future_notes_played(time)

    def stop_all_midi(self):
        """Stop all active MIDI notes"""
        if self.midi_output is not None:
            self.midi_output.stop_all()
        self.active_autoplay_notes = {}

    def set_midi_output(self, midi_output):
        """Set MIDI output instance"""
        self.midi_output = midi_output

    def set_autoplay_volume(self, volume):
        """Set autoplay volume scale (0.0-1.0)"""
        self.autoplay_volume = volume

    def set_play_line(self, seconds):
        """Set the play-line offset in song-seconds. Most modes ignore it; follow mode uses it."""
        self.play_line_seconds = seconds

    def set_patience(self, patience):
        """Set the wait/tempo tradeoff. Most modes ignore it; follow mode uses it."""
        self.patience = patience

    def reload_parameters(self):
        """Re-read tunable parameters from config. Most modes have none."""

    def is_player_note(self, note):
        """Whether ``note`` is on a track the user plays (rather than autoplay/hidden)."""
        return self.track_modes.get((note.part, note.staff), 'player') == 'player'

    def reset_future_notes_played(self, time):
        """Reset played state of notes at/after ``time`` based on track modes
        Also sets next_note_index to the first note after ``time``.
        """
        if self.song is None:
            self.next_note_index = 0
            self.next_autoplay_check_index = 0
            return

        index = self.song.index_of_note_starting_at(time)
        if index is None:
            # We're past all notes, set to end of song
            self.next_note_index = len(self.song.notes)
        else:
            self.next_note_index = index
        self.next_autoplay_check_index = self.next_note_index

        # mark next event + all following events as unplayed, but only for 'player' tracks
        for i, note in enumerate(self.song.notes):
            track_key = (note.part, note.staff)
            track_mode = self.track_modes.get(track_key, 'player')  # default to 'player' mode; saved modes may not have been loaded yet

            # mark note as unplayed if it's in a 'player' track and starts at or after the current time
            note.played = (i < self.next_note_index) or (track_mode != 'player')

        # Notify display model that played states changed
        self.scroller.display_model.notify_notes_played()

    def check_and_mark_played_notes(self, current_time):
        """Check MIDI input and mark matching notes as played.
        Returns list of recent note_on messages.
        """
        recent_messages = self.check_midi()
        recent_presses = [msg for msg in recent_messages if msg.type == 'note_on']

        # check if any recent key presses match upcoming notes
        any_marked = False
        for msg in recent_presses:
            matched_time = None
            for note in self.song.notes[self.next_note_index:]:
                if note.start_time > current_time + self.early_key_time:
                    # too early to count any key presses toward the next note
                    break
                if note.played:
                    continue
                if note.pitch.midi_note == msg.note:
                    # a key press matches an upcoming note. It only counts if it's the first key press for this note
                    # or if the note is being played at the same time as another that already accepted this key press
                    if matched_time is None or matched_time == note.start_time:
                        note.played = True
                        matched_time = note.start_time
                        any_marked = True

        # Notify display model if any notes were marked as played
        if any_marked:
            self.scroller.display_model.notify_notes_played()

        return recent_presses

    def handle_autoplay(self, new_time):
        """Handle autoplay notes - play and stop notes based on time.
        Should be called after new_time is determined.
        """
        if self.midi_output is None:
            return

        # Play autoplay notes whose start_time has been passed
        while (self.next_autoplay_check_index < len(self.song.notes) and
               self.song.notes[self.next_autoplay_check_index].start_time < new_time):
            note = self.song.notes[self.next_autoplay_check_index]
            track_key = (note.part, note.staff)
            track_mode = self.track_modes.get(track_key, 'player')

            if track_mode == 'autoplay':
                # Apply random volume variation
                variation = random.uniform(-self.autoplay_volume_randomness, self.autoplay_volume_randomness)
                randomized_volume = self.autoplay_volume * (1 + variation)
                randomized_volume = max(0.0, min(1.0, randomized_volume))  # Clamp to valid range
                self.midi_output.note_on(note, randomized_volume)
                self.active_autoplay_notes[id(note)] = note

            self.next_autoplay_check_index += 1

        # Stop autoplay notes whose end_time has been reached
        for note_id, note in list(self.active_autoplay_notes.items()):
            end_time = note.start_time + note.duration
            if end_time <= new_time:
                self.midi_output.note_off(note)
                self.active_autoplay_notes.pop(id(note), None)

    def update(self, current_time, dt, scroll_speed):
        """Called periodically to update the current time

        Returns the new current time"""
        raise NotImplementedError()


class TempoScrollMode(ScrollMode):
    """Scroll at constant speed"""
    def update(self, current_time, dt, scroll_speed):
        # Check for recent midi input and mark notes as played
        self.check_and_mark_played_notes(current_time)

        # Calculate new time at constant tempo (no waiting)
        new_time = current_time + dt * scroll_speed

        # Mark notes as played once they've passed (for player tracks only)
        # This ensures missed notes are marked as played in tempo mode
        any_marked = False
        while self.next_note_index < len(self.song.notes):
            note = self.song.notes[self.next_note_index]
            if note.start_time < new_time:
                track_key = (note.part, note.staff)
                track_mode = self.track_modes.get(track_key, 'player')
                # Mark as played if it's a player track (autoplay tracks are already marked)
                if track_mode == 'player':
                    note.played = True
                    any_marked = True
                self.next_note_index += 1
            else:
                break

        # Notify display model if any notes were marked as played
        if any_marked:
            self.scroller.display_model.notify_notes_played()

        # Handle autoplay notes
        self.handle_autoplay(new_time)

        return new_time
    

class WaitScrollMode(ScrollMode):
    """Wait for the next note to be played before scrolling"""

    def update(self, current_time, dt, scroll_speed):
        # Check for recent midi input and mark notes as played
        self.check_and_mark_played_notes(current_time)

        if self.next_note_index is None:
            return current_time

        # Advance next_note_index to the first unplayed note
        for i in range(self.next_note_index, len(self.song)):
            if self.song.notes[i].played:
                self.next_note_index = i + 1
            else:
                break

        # Calculate max_time based on next unplayed note
        if self.next_note_index >= len(self.song):
            max_time = self.song.end_time
        else:
            max_time = self.song.notes[self.next_note_index].start_time

        # Calculate new time, but don't advance past next unplayed note
        desired_time = current_time + dt * scroll_speed
        new_time = min(desired_time, max_time)

        # Handle autoplay notes
        self.handle_autoplay(new_time)

        return new_time


class FollowScrollMode(ScrollMode):
    """Scroll to follow the player's own tempo.

    This mode is a thin adapter: all of the tracking logic lives in the Qt-free
    :class:`FollowTracker` (see follow_tracker.py), which estimates the play head
    from matched MIDI note-on events. This class wires that tracker to the song,
    the track modes, the MIDI stream, the play-line buffer and the display.
    Subclasses select a different position estimator via ``tracker_class``.
    """
    tracker_class = FollowTracker

    @classmethod
    def parameter_groups(cls):
        return [
            ('Scroll controller (shared by all Follow modes)', cls.tracker_class.controller_parameters),
            ('Position estimator', cls.tracker_class.estimator_parameters),
        ]

    def __init__(self, scroller):
        self.tracker = None  # built once a song is set
        super().__init__(scroller)

    def _build_tracker(self, start_time):
        """(Re)create the tracker for the current song and track modes.

        Only notes on 'player' tracks participate in matching and gating; the
        head is seeded at ``start_time``.
        """
        if self.song is None:
            self.tracker = None
            return
        player_notes = [n for n in self.song.notes if self.is_player_note(n)]
        self.tracker = self.tracker_class.from_settings(
            player_notes, config,
            initial_tempo=self.scroller.scroll_speed,
            buffer=self.play_line_seconds,
            patience=self.patience,
        )
        self.tracker.reset(start_time)

    def set_song(self, song):
        super().set_song(song)
        self._build_tracker(self.scroller.target_time)

    def set_time(self, new_time):
        super().set_time(new_time)
        if self.tracker is not None:
            self.tracker.reset(new_time)

    def set_play_line(self, seconds):
        super().set_play_line(seconds)
        if self.tracker is not None:
            self.tracker.set_buffer(seconds)

    def set_patience(self, patience):
        super().set_patience(patience)
        if self.tracker is not None:
            self.tracker.set_patience(patience)

    def reload_parameters(self):
        # Rebuilding re-seeds the tracker at the current time, like a seek.
        self.restart(self.restart_time())

    def restart_time(self):
        """Just before the note the head is waiting on, if it has reached one,
        so a rebuild doesn't count that note as passed (and mark it played)."""
        if self.tracker is None:
            return super().restart_time()
        return self.tracker.restart_time()

    def restart(self, time):
        super().restart(time)
        self._build_tracker(time)

    def update(self, current_time, dt, scroll_speed):
        if self.tracker is None:
            return current_time

        # Feed real key presses (note-on with velocity > 0) to the tracker.
        messages = self.check_midi()
        presses = [m for m in messages if m.type == 'note_on' and m.velocity > 0]
        self.tracker.set_nominal_tempo(scroll_speed)
        matched = self.tracker.feed_notes(presses)
        if matched:
            self.scroller.display_model.notify_notes_played()

        new_time = self.tracker.update(dt)

        # Autoplay tracks still sound, driven by the tracker's head.
        self.handle_autoplay(new_time)

        return new_time


class HMMFollowScrollMode(FollowScrollMode):
    """Follow Player using the forward-filter (HMM) estimator (see score_followers.py)."""
    tracker_class = HMMTracker


class AlignFollowScrollMode(FollowScrollMode):
    """Follow Player using the windowed re-alignment estimator (see score_followers.py)."""
    tracker_class = AlignTracker


class WarpFollowScrollMode(FollowScrollMode):
    """Follow Player using the time-warp estimator (see warp_follower.py)."""
    tracker_class = WarpTracker


class ACCompanionFollowScrollMode(FollowScrollMode):
    """Follow Player using the ACCompanion's score follower (see accompanion_follower.py)."""
    tracker_class = ACCompanionTracker


class ARHSMMFollowScrollMode(FollowScrollMode):
    """Follow Player using Nakamura et al.'s autoregressive HSMM (see arhsmm_follower.py)."""
    tracker_class = ARHSMMTracker


# Scroll modes by config / combo-box name.
SCROLL_MODES = {
    'tempo': TempoScrollMode,
    'wait': WaitScrollMode,
    'follow': FollowScrollMode,
    'follow_hmm': HMMFollowScrollMode,
    'follow_align': AlignFollowScrollMode,
    'follow_warp': WarpFollowScrollMode,
    'follow_accomp': ACCompanionFollowScrollMode,
    'follow_arhsmm': ARHSMMFollowScrollMode,
}


def follow_mode_settings():
    """Current config values of every Follow-mode tracker parameter, by config key."""
    keys = {'follow_tempo_clamp'}
    for mode in SCROLL_MODES.values():
        for _, params in mode.parameter_groups():
            keys.update(p.key for p in params)
    return {key: config[key] for key in sorted(keys)}
