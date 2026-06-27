"""Tempo-following play-head tracker for "Follow Player" scroll mode.

This module is deliberately free of any Qt / MIDI / Song-loading dependencies so
that the tracking algorithm can be exercised in isolation with synthetic note
lists and timestamps (see tests/test_follow_tracker.py). The Qt-facing adapter
lives in scroller.py (``FollowScrollMode``).

The problem
-----------
A human plays a piece with their own expressive, drifting tempo. We want the
waterfall to scroll so that upcoming notes arrive at the play line right as the
player wants to play them, while tolerating missed, extra and out-of-order notes.

Two separate quantities
-----------------------
The central design point is that "where the player is" and "where the display is"
are *different things* and must not be conflated:

* ``player_pos`` -- our best estimate of where in the music the player currently
  is, derived purely from matched key presses. This is what note matching is
  anchored to. It is **never** based on the play line, because the play line is
  deliberately allowed to drift away from the player (see below).

* ``head`` -- the scroll position, i.e. how the music is aligned to the play line.
  Notes at song time ``head`` are drawn at the play line. The head is a
  *compromise* between two extremes:

    1. always align the play line to ``player_pos`` (tight, but jerky and unable
       to show a not-yet-played note drifting past), and
    2. always advance at a smooth tempo (fluid, but drifts away from the player).

  The compromise is a controller (see ``update`` / ``_correct_head``) whose
  behaviour is governed by two knobs: ``buffer`` (how far the head may lead the
  player before we pull it back -- this is ``play_line_seconds``) and
  ``correction_gain`` (how quickly we re-align). With ``buffer == 0`` the head is
  pinned to the player (extreme 1); with a large buffer it is free to glide at
  tempo (extreme 2).

The gate
--------
``gate`` is the earliest unplayed note at or after ``player_pos`` -- the note we
are currently waiting for. It serves two roles:

* It is the centre of the note-matching window. Matching the *next expected note*
  (rather than whatever is nearest the play line) is what makes the tracker
  robust to repetition: a repeated pitch is matched to its soonest expected
  occurrence, not a later one that happens to sit near the drifted play line.
* It caps the head at ``gate.start + buffer``. The head may scroll a not-yet-
  played note from the play line down into the buffer, but no further: it eases
  to a stop with that note parked at the bottom of the screen until it is played.

Notes before ``player_pos`` that are still unplayed are treated as skipped (the
player demonstrably moved past them); they stop gating the head and simply scroll
away still marked unplayed. This single rule yields both desired behaviours with
no special cases:

* Isolated missed note: nothing later is matched, so the gate stays on it; the
  head eases to a stop with it at the bottom; when it is finally played (late),
  the gate advances and the head resumes -- without rewinding it back up.
* Deliberate skip: the player plays a *later* note, which matches; ``player_pos``
  jumps forward, the gate jumps past the skipped note, the head resumes.
"""

import bisect
import math
from collections import deque


class FollowTracker:
    """Estimates the play head from a stream of matched MIDI note-on events.

    All song positions are in seconds. ``notes`` must be the player-track notes
    sorted by ``start_time`` (the same order ``Song.notes`` is kept in). Note
    objects need only ``start_time``, ``pitch.midi_note`` and a writable
    ``played`` attribute; the tracker sets ``played = True`` on matched notes.
    """

    def __init__(self, notes, *, initial_tempo=1.0, buffer=0.0,
                 match_window=2.0, correction_gain=0.3, tempo_smoothing=0.3,
                 tempo_clamp=(0.25, 4.0), glide_tau=0.7):
        """
        Parameters
        ----------
        notes : list
            Player-track notes sorted by ``start_time``.
        initial_tempo : float
            Tempo (song-sec per real-sec) used before the player establishes one
            and as the centre of the tempo clamp band. Driven by the Speed
            control.
        buffer : float
            Play-line offset in seconds (``play_line_seconds``). Doubles as the
            controller dead-zone: the head may lead ``player_pos`` by up to this
            much (a late note drifting into the buffer) before we pull it back.
        match_window : float
            How far on either side of the gate (in song-seconds) to look for a
            note matching an incoming key press.
        correction_gain : float
            Fraction of the head/player error closed on each match. Higher =
            tighter alignment, lower = smoother.
        tempo_smoothing : float
            EMA weight (alpha) for blending newly measured tempo.
        tempo_clamp : (float, float)
            Lower/upper bounds on tempo as multiples of ``initial_tempo``.
        glide_tau : float
            Time constant (seconds) for easing the head to a stop at the cap, so
            a gated note glides to rest at the bottom rather than stopping dead.
        """
        self.notes = notes
        self._start_times = [n.start_time for n in notes]

        self.buffer = buffer
        self.match_window = match_window
        self.correction_gain = correction_gain
        self.tempo_smoothing = tempo_smoothing
        self.tempo_clamp = tempo_clamp
        self.glide_tau = glide_tau

        self.nominal_tempo = initial_tempo
        self.reset(0.0)

    def reset(self, start_time):
        """Re-seed the head and clear all match/tempo history.

        Called on construction and whenever the user jumps the play head (mouse,
        overview click, loop wrap).
        """
        self.head = start_time
        self.tempo = self.nominal_tempo
        # Our estimate of where the player is. -inf means "nothing matched yet",
        # so the gate is simply the first note.
        self.player_pos = float('-inf')
        self._matched_any = False
        # (real_time, song_time) of the previous anchor, for tempo measurement.
        self._prev_anchor = None
        # Monotonic cursor used by _gate_note to skip played/abandoned notes.
        self._gate_index = 0
        # Recent anchors kept only for potential future use / debugging.
        self._anchors = deque(maxlen=16)

    def set_nominal_tempo(self, tempo):
        """Update the fallback/clamp-centre tempo (from the Speed control).

        Before the player has established a tempo, this is also the live tempo.
        """
        self.nominal_tempo = tempo
        if not self._matched_any:
            self.tempo = tempo

    def set_buffer(self, buffer):
        """Update the play-line buffer (lead allowance / dead-zone)."""
        self.buffer = buffer

    def feed_notes(self, events):
        """Match incoming note-on events to the notes we expect next.

        ``events`` is an iterable of objects with ``.note`` (MIDI pitch number)
        and ``.perf_counter`` (real-time stamp). Returns the list of score notes
        that were matched (and marked played) so the caller can refresh the
        display. Unmatched events (wrong/extra notes, or notes far from where we
        think the player is) are silently ignored.
        """
        matched = []
        for event in events:
            note = self._match_one(event.note)
            if note is None:
                continue
            note.played = True
            matched.append(note)
            self._record_match(event.perf_counter, note.start_time)
        return matched

    def update(self, dt):
        """Advance the head by ``dt`` real-seconds and return its new value.

        Free-runs at the estimated tempo (smooth), but eases to a stop at the cap
        ``gate.start + buffer`` so a gated note settles smoothly at the bottom of
        the screen. The head is never moved backward here -- re-alignment toward
        the player happens only on matches, in ``_correct_head``.
        """
        gate = self._gate_note()
        cap = gate.start_time + self.buffer if gate is not None else float('inf')
        remaining = cap - self.head
        if remaining > 0:
            # Advance at tempo when far from the cap; switch to an exponential
            # glide as we approach it, so the head decelerates into a stop
            # instead of charging in and halting abruptly.
            glide_step = remaining * (1 - math.exp(-dt / self.glide_tau))
            self.head += min(self.tempo * dt, glide_step)
        # remaining <= 0: head is at/over the cap; hold it (never rewind).
        return self.head

    # --- internals -------------------------------------------------------

    def _match_one(self, pitch):
        """Find the best unplayed note of ``pitch`` near the gate, or None.

        Candidates lie in ``[gate.start - match_window, gate.start + match_window]``
        -- i.e. near where we think the player is, NOT near the play line. Among
        same-pitch unplayed candidates we pick the one whose start is closest to
        the gate, so a repeated pitch matches its soonest expected occurrence.
        """
        gate = self._gate_note()
        if gate is None:
            return None
        centre = gate.start_time
        lo = bisect.bisect_left(self._start_times, centre - self.match_window)
        hi = bisect.bisect_right(self._start_times, centre + self.match_window)
        best = None
        best_dist = float('inf')
        for i in range(lo, hi):
            note = self.notes[i]
            if note.played or note.pitch.midi_note != pitch:
                continue
            dist = abs(note.start_time - centre)
            if dist < best_dist:
                best_dist = dist
                best = note
        return best

    def _record_match(self, real_time, song_time):
        """Update tempo and player position, and re-align the head, for a match."""
        self._anchors.append((real_time, song_time))

        # Tempo measurement from the gap to the previous match. Guards keep the
        # estimate clean rather than relying on downstream special cases.
        if self._prev_anchor is not None:
            prev_t, prev_s = self._prev_anchor
            dt = real_time - prev_t
            ds = song_time - prev_s
            # Skip same-chord notes (ds~0), simultaneous events (dt~0) and long
            # pauses (dt huge) -- those would corrupt the tempo. A long pause
            # still re-anchors the player position below.
            if ds > 1e-3 and 1e-3 < dt < 3.0:
                inst = ds / dt
                lo = self.tempo_clamp[0] * self.nominal_tempo
                hi = self.tempo_clamp[1] * self.nominal_tempo
                inst = min(max(inst, lo), hi)
                a = self.tempo_smoothing
                self.tempo = (1 - a) * self.tempo + a * inst
        self._prev_anchor = (real_time, song_time)

        # The match tells us where the player actually is. max() keeps it
        # monotonic so out-of-order chord notes don't drag it backward.
        self.player_pos = max(self.player_pos, song_time)
        self._matched_any = True

        self._correct_head(song_time)

    def _correct_head(self, player_song_time):
        """Re-align the head toward the player, within a dead-zone of ``buffer``.

        ``lead = head - player_song_time`` is how far the play line is ahead of
        where the player actually just played:

        * lead < 0      -- the head is behind the player (we are lagging); pull it
                           forward to catch up.
        * lead > buffer -- the head has drifted too far ahead (e.g. our tempo
                           estimate ran hot); gently pull it back to within buffer.
        * 0..buffer     -- a late note legitimately sitting in the buffer; leave
                           the head alone so it is neither yanked back up nor
                           stalled.

        Corrections are gentle (scaled by ``correction_gain``) so re-alignment is
        smooth rather than a jump.
        """
        lead = self.head - player_song_time
        if lead < 0:
            self.head += self.correction_gain * (-lead)
        elif lead > self.buffer:
            self.head -= self.correction_gain * (lead - self.buffer)

    def _gate_note(self):
        """Earliest note we are still waiting for, or None past the end.

        Advances a monotonic cursor over notes that are played or that sit before
        the latest match (skipped). Both conditions only ever become true as time
        moves forward, so the cursor never needs to move backward.
        """
        i = self._gate_index
        n = len(self.notes)
        while i < n:
            note = self.notes[i]
            if note.played or note.start_time < self.player_pos - 1e-6:
                i += 1
            else:
                break
        self._gate_index = i
        return self.notes[i] if i < n else None
