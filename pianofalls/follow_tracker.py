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

Evidence accumulation
---------------------
A single wrong note must not be able to relocate the estimate to a distant part
of the piece. So matching does not greedily jump ``player_pos`` to any nearby
pitch match. Instead we keep a tiny beam of two hypotheses (generalizable to
more):

* the **primary** -- the trusted position (``player_pos``) with a ``confidence``
  that grows with each consistent note and decays over time, and
* one **candidate** -- a probationary alternative suggested by notes that don't
  continue the primary, with its own accumulating ``support``.

A note that plays the current position (the gate note or the rest of its chord,
within ``chord_window`` song-seconds) is accepted immediately -- this is ordinary
playing. Any larger forward skip is treated as relocation evidence, never
accepted on its own.
A note that fits neither the primary nor near the play position seeds or extends
the candidate. The candidate is promoted to primary only once its support
outweighs the trusted primary:

    promote when  cand_support >= promote_base + promote_gain * confidence

so a confident primary demands a longer corroborating run to be overturned, while
a low-confidence primary (we are unsure where the player is) yields quickly. A
note that matches nothing in the local window is ignored outright (a true wrong
note). Large relocations remain out of scope -- the matching window keeps every
hypothesis local; jumping somewhere far is the mouse's job.

Two further safeguards keep the primary properly favoured, especially when the
music repeats (so a candidate elsewhere can match the player just as well):

* **Distance discounting.** Each note corroborating the candidate is worth less
  the farther the candidate sits beyond the current position (``relocation_scale``).
  Even a near skip accrues evidence gradually; a far one needs a long, consistent
  run. So a couple of stray notes cannot fling the play head across the piece.
* **Incumbency.** Matching always prefers the occurrence nearest the gate, and a
  note consistent with the primary is taken as primary progress (never seeds a
  competing candidate). Combined with the confidence margin above, a repeat of
  the current material is followed in place rather than treated as a jump.

Code layout
-----------
The scroll controller (``head``, the gate, the buffer, patience, tempo) lives in
``FollowTrackerBase``. Subclasses supply only the position estimate, by
implementing ``_process_note``. ``FollowTracker`` below is the original estimator
(the evidence accumulation above); score_followers.py holds probabilistic
alternatives built on the same controller so they can be compared side by side.
"""

import bisect
import math
from collections import deque
from dataclasses import dataclass


# Song-seconds between a reset's start position and the first note after it.
START_LEAD = 1e-3


@dataclass(frozen=True)
class TrackerParam:
    """Describes one tunable tracker parameter, for building the tracker from
    config and for exposing the value in the scroll-mode parameter dialog."""
    name: str  # tracker constructor keyword
    key: str  # config key holding the value
    label: str
    minimum: float
    maximum: float
    step: float
    decimals: int = 2
    kind: type = float  # float or int
    tooltip: str = ''


class FollowTrackerBase:
    """Scroll controller shared by all Follow Player estimators.

    Owns the head, the gate, the buffer, patience and the tempo estimate (see the
    module docstring). Subclasses implement ``_process_note`` to turn key presses
    into matches, reporting each with ``_record_match`` and marking matched notes
    ``played``. All song positions are in seconds. ``notes`` must be the
    player-track notes sorted by ``start_time`` (the same order ``Song.notes`` is
    kept in). Note objects need only ``start_time``, ``pitch.midi_note`` and a
    writable ``played`` attribute.
    """

    # Controller parameters shared by every Follow mode (their config keys are shared too).
    controller_parameters = [
        TrackerParam('correction_gain', 'follow_correction_gain', 'Correction gain', 0.0, 1.0, 0.05,
                     tooltip='Fraction of the head/player error closed on each match.'),
        TrackerParam('tempo_smoothing', 'follow_tempo_smoothing', 'Tempo smoothing', 0.0, 1.0, 0.05,
                     tooltip='EMA weight for newly measured tempo (higher = reacts faster).'),
        TrackerParam('glide_tau', 'follow_glide_tau', 'Glide tau (s)', 0.01, 5.0, 0.1,
                     tooltip='Easing time constant when gliding to a stop at a gated note.'),
        TrackerParam('patience_scale', 'follow_patience_scale', 'Patience scale (s)', 0.0, 10.0, 0.1,
                     tooltip='Wait timeout at the midpoint of the Wait/Tempo slider.'),
        TrackerParam('catchup_tau', 'follow_catchup_tau', 'Catch-up tau (s)', 0.0, 5.0, 0.05,
                     tooltip='Time constant for easing in head corrections (0 = jump at once).'),
    ]
    # Estimator-specific parameters; overridden by subclasses.
    estimator_parameters = []

    @classmethod
    def from_settings(cls, notes, settings, **kwargs):
        """Build a tracker reading every tunable parameter from ``settings``.

        ``settings`` maps config keys to values (the global ``config`` or a plain
        dict). ``kwargs`` supplies the runtime values (``initial_tempo``,
        ``buffer``, ``patience``).
        """
        params = {p.name: p.kind(settings[p.key])
                  for p in cls.controller_parameters + cls.estimator_parameters}
        params['tempo_clamp'] = tuple(settings['follow_tempo_clamp'])
        return cls(notes, **params, **kwargs)

    def __init__(self, notes, *, initial_tempo=1.0, buffer=0.0,
                 correction_gain=0.3, tempo_smoothing=0.3,
                 tempo_clamp=(0.25, 4.0), glide_tau=0.7,
                 patience=1.0, patience_scale=1.0, catchup_tau=0.3):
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
            Song-seconds between the play line and the bottom of the screen
            (``play_line_seconds`` divided by the zoom). Doubles as the
            controller dead-zone: the head may lead ``player_pos`` by up to this
            much (a late note drifting into the buffer) before we pull it back.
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
        patience : float
            Wait/tempo tradeoff in [0, 1]. 1 = wait forever for a missed note
            (like Wait mode); 0 = never wait, skip overdue notes immediately and
            hold tempo (like Constant Tempo). See ``set_patience``.
        patience_scale : float
            Seconds; sets the wait timeout at the midpoint (``patience = 0.5``
            gives ``T_wait = patience_scale``).
        catchup_tau : float
            Time constant (seconds) for easing in each head correction, so the
            display catches up with (or drops back to) the player smoothly
            instead of jumping. 0 applies corrections at once.
        """
        self.notes = notes
        self._start_times = [n.start_time for n in notes]

        self.buffer = buffer
        self.correction_gain = correction_gain
        self.tempo_smoothing = tempo_smoothing
        self.tempo_clamp = tempo_clamp
        self.glide_tau = glide_tau
        self.catchup_tau = catchup_tau

        self.patience_scale = patience_scale
        self.set_patience(patience)

        self.nominal_tempo = initial_tempo
        self.reset(0.0)

    def reset(self, start_time):
        """Re-seed the head and clear all match/tempo history.

        Called on construction and whenever the user jumps the play head (mouse,
        overview click, loop wrap). Subclasses extend this to clear their own
        estimator state.

        The head starts just before the first note at or after ``start_time``,
        so the player's first note is the one waiting at the play line.
        """
        first = bisect.bisect_left(self._start_times, start_time)
        if first < len(self._start_times):
            start_time = self._start_times[first] - START_LEAD
        self.head = start_time
        self.tempo = self.nominal_tempo
        # Whether ``tempo`` has been measured from the player yet (vs. nominal).
        self.tempo_measured = False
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
        # How long the head has been waiting on an overdue, unplayed gate note.
        self._stall_time = 0.0
        # Head correction requested by _correct_head but not yet eased in by update.
        self._pending_correction = 0.0

    def set_nominal_tempo(self, tempo):
        """Update the fallback/clamp-centre tempo (from the Speed control).

        Before the player has established a tempo, this is also the live tempo.
        """
        self.nominal_tempo = tempo
        if not self._matched_any:
            self.tempo = tempo

    def set_buffer(self, buffer):
        """Update the play-line buffer (lead allowance / dead-zone), in song-seconds."""
        self.buffer = buffer

    def restart_time(self):
        """Song time to rebuild the tracker at (after a track-mode or parameter
        change) without passing over the note being waited on: the head, or
        just before the gate note if the head has already reached it."""
        gate = self._gate_note()
        if gate is None:
            return self.head
        return min(self.head, gate.start_time - START_LEAD)

    def set_patience(self, patience):
        """Set the wait/tempo tradeoff and recompute the wait timeout.

        ``patience`` in [0, 1] maps to ``T_wait``, how long the head will wait on
        an overdue unplayed note before abandoning it (see ``update``):

        * patience >= 1 -> T_wait = inf   (never give up: behaves like Wait mode)
        * patience <= 0 -> T_wait = 0     (give up at once: holds tempo, skips)
        * in between     -> T_wait = patience_scale * patience / (1 - patience)
          (smooth and monotonic; the midpoint 0.5 gives T_wait = patience_scale).
        """
        self.patience = patience
        if patience >= 1.0:
            self.wait_timeout = float('inf')
        elif patience <= 0.0:
            self.wait_timeout = 0.0
        else:
            self.wait_timeout = self.patience_scale * patience / (1.0 - patience)

    def feed_notes(self, events):
        """Match incoming note-on events to the notes we expect next.

        ``events`` is an iterable of objects with ``.note`` (MIDI pitch number)
        and ``.perf_counter`` (real-time stamp). Returns the list of score notes
        whose played state changed (normally: newly matched and marked played)
        so the caller can refresh the display. Unmatched events (wrong/extra
        notes, or notes far from where we think the player is) are silently
        ignored.
        """
        matched = []
        for event in events:
            matched.extend(self._process_note(event.note, event.perf_counter))
        return matched

    def update(self, dt):
        """Advance the head by ``dt`` real-seconds and return its new value.

        The controller has two phases relative to the gate note:

        * **Approaching** -- while the note is still above the play line, the head
          advances at the full estimated tempo, so notes arrive at the play line
          on time with no deceleration.
        * **Waiting** -- once the head reaches the note's play-line time without
          it being played, the note is overdue. The head glides on through the
          buffer toward ``gate.start + buffer`` (the bottom of the screen),
          decelerating to a smooth stop, while a patience clock runs. After
          ``wait_timeout`` we give up on the note and move on (see
          ``set_patience``): at full patience the timeout is infinite (pure
          waiting); at zero patience it is zero (never wait -- hold tempo, skip).

        The head is never moved backward here, except to ease in the
        re-alignment toward the player that ``_correct_head`` requests on matches.
        """
        # Ease in pending re-alignment (exponentially, time constant catchup_tau).
        if self.catchup_tau > 0:
            applied = self._pending_correction * (1 - math.exp(-dt / self.catchup_tau))
        else:
            applied = self._pending_correction
        self.head += applied
        self._pending_correction -= applied

        gate = self._gate_note()
        step = self.tempo * dt

        # Approaching phase: bring the note to the play line at full tempo.
        if gate is None or self.head + step <= gate.start_time:
            self.head += step
            self._stall_time = 0.0
            return self.head

        # Waiting phase: the note is due/overdue. Glide through the buffer toward
        # the bottom, decelerating as we approach it.
        cap = gate.start_time + self.buffer
        remaining = cap - self.head
        if remaining > 0:
            glide_step = remaining * (1 - math.exp(-dt / self.glide_tau))
            self.head += min(step, glide_step)
        # remaining <= 0: head is at/over the cap; hold it (never rewind).

        # Patience clock: give up on the overdue note after wait_timeout.
        self._stall_time += dt
        if self._stall_time >= self.wait_timeout:
            # Assume the player has moved on. Nudge player_pos just past the note
            # so _gate_note skips it; it stays unplayed (white) and scrolls away.
            self.player_pos = max(self.player_pos, gate.start_time + 1e-3)
            self._stall_time = 0.0
            self._on_gate_abandoned(gate)
        return self.head

    # --- internals -------------------------------------------------------

    def _process_note(self, pitch, real_time):
        """Fold one played note into the estimate; return notes whose played state changed."""
        raise NotImplementedError()

    def _on_gate_abandoned(self, gate):
        """Called when the patience timeout gives up on the unplayed ``gate`` note.

        ``player_pos`` has already been moved past it. Estimators that keep their
        own notion of position override this to move past the note as well.
        """

    def _record_match(self, real_time, song_time):
        """Update tempo and player position, and re-align the head, for a match."""
        self._anchors.append((real_time, song_time))
        self._measure_tempo(real_time, song_time)

        # The match tells us where the player actually is. max() keeps it
        # monotonic so out-of-order chord notes don't drag it backward.
        self.player_pos = max(self.player_pos, song_time)
        self._matched_any = True
        # A real match advances the gate, so the wait clock starts fresh.
        self._stall_time = 0.0

        self._correct_head(song_time)

    def _retract_player_pos(self, song_time):
        """Move ``player_pos`` back to ``song_time``, for estimators that revise
        an earlier estimate, and let the gate reconsider the notes it had passed.
        A head that now leads by more than ``buffer`` is brought all the way
        back to that limit (eased in over ``catchup_tau``), so the display shows
        the music where the player now is."""
        self.player_pos = song_time
        self._gate_index = min(self._gate_index, bisect.bisect_left(self._start_times, song_time - 1e-6))
        self._pending_correction = min(self._pending_correction, song_time + self.buffer - self.head)

    def _measure_tempo(self, real_time, song_time):
        """Update ``tempo`` (and ``tempo_measured``) for a match at ``song_time``.

        Blends the speed measured since the previous match into an EMA.
        Estimators that infer tempo themselves override this.
        """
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
                self.tempo_measured = True
        self._prev_anchor = (real_time, song_time)

    def _correct_head(self, player_song_time):
        """Re-align the head toward the player, within a dead-zone of ``buffer``.

        ``lead = head - player_song_time`` is how far the play line is ahead of
        where the player actually just played (counting corrections already
        requested but not yet eased in):

        * lead < 0      -- the head is behind the player (we are lagging); pull it
                           forward to catch up.
        * lead > buffer -- the head has drifted too far ahead (e.g. our tempo
                           estimate ran hot); gently pull it back to within buffer.
        * 0..buffer     -- a late note legitimately sitting in the buffer; leave
                           the head alone so it is neither yanked back up nor
                           stalled.

        Corrections are gentle (scaled by ``correction_gain``) so re-alignment is
        smooth rather than a jump. They are queued rather than applied, and
        ``update`` eases them in over ``catchup_tau``, so even a burst of matches
        (e.g. every note of a chord) can't make the display jump.
        """
        lead = self.head + self._pending_correction - player_song_time
        if lead < 0:
            self._pending_correction += self.correction_gain * (-lead)
        elif lead > self.buffer:
            self._pending_correction -= self.correction_gain * (lead - self.buffer)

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


class FollowTracker(FollowTrackerBase):
    """Estimates the play head from a stream of matched MIDI note-on events.

    This is the evidence-accumulation estimator described in the module
    docstring; it sets ``played = True`` on matched notes.
    """

    estimator_parameters = [
        TrackerParam('match_window', 'follow_match_window', 'Match window (s)', 0.1, 10.0, 0.1,
                     tooltip='Song-seconds either side of the gate to search for a matching note.'),
        TrackerParam('chord_window', 'follow_chord_window', 'Chord window (s)', 0.0, 1.0, 0.01,
                     tooltip='Song-seconds ahead of the gate that count as the current note/chord.'),
        TrackerParam('chain_window', 'follow_chain_window', 'Chain window (s)', 0.0, 10.0, 0.1,
                     tooltip='Max spacing between consecutive notes of a candidate run.'),
        TrackerParam('confidence_cap', 'follow_confidence_cap', 'Confidence cap', 0.0, 50.0, 0.5,
                     tooltip='Maximum primary confidence (each consistent note adds 1).'),
        TrackerParam('confidence_decay_tau', 'follow_confidence_decay_tau', 'Confidence decay tau (s)',
                     0.1, 60.0, 0.5, tooltip='Decay time constant for confidence and candidate support.'),
        TrackerParam('promote_base', 'follow_promote_base', 'Promote base', 0.0, 20.0, 0.1,
                     tooltip='Candidate support needed to relocate; >1 means a lone note never jumps.'),
        TrackerParam('promote_gain', 'follow_promote_gain', 'Promote gain', 0.0, 10.0, 0.1,
                     tooltip='Extra support needed per unit of primary confidence (incumbency).'),
        TrackerParam('relocation_scale', 'follow_relocation_scale', 'Relocation scale (s)', 0.01, 20.0, 0.1,
                     tooltip="How fast a candidate's per-note worth decays with distance."),
    ]

    def __init__(self, notes, *, match_window=2.0,
                 chord_window=0.05, chain_window=1.5, confidence_cap=5.0,
                 confidence_decay_tau=4.0, promote_base=1.2, promote_gain=0.0,
                 relocation_scale=2.0, **kwargs):
        """
        Parameters
        ----------
        notes : list
            Player-track notes sorted by ``start_time``.
        match_window : float
            How far on either side of the gate (in song-seconds) to look for a
            note matching an incoming key press.
        chord_window : float
            Song-seconds ahead of the gate that count as playing the *current*
            position (the gate note and the rest of its chord, with a little slack
            for rolled chords). Only these are accepted with no evidence. Any
            larger forward skip must accumulate evidence as a relocation -- this is
            what stops a single mistake that happens to match a near-future note
            from jumping the play head ahead.
        chain_window : float
            Song-seconds; how far apart consecutive notes of a candidate run may be
            and still count as corroborating the same relocation.
        confidence_cap : float
            Maximum primary confidence (each consistent note adds 1).
        confidence_decay_tau : float
            Seconds; time constant for confidence and candidate-support decay.
        promote_base, promote_gain : float
            Promotion threshold ``promote_base + promote_gain * confidence``: the
            candidate support needed to overturn the trusted primary. Since a
            single note is worth at most 1.0, a ``promote_base`` above 1 guarantees
            no lone note can ever relocate the head -- at least two consistent
            notes are always required. ``promote_gain`` adds optional incumbency
            (a confident primary resists harder); it defaults to 0 so that genuine
            skips relocate promptly rather than fighting the patience timeout.
        relocation_scale : float
            Song-seconds; how quickly a candidate's per-note worth decays with
            distance beyond the chord window. Smaller = far guesses are discounted
            harder (need more corroboration to relocate).
        **kwargs
            Scroll controller parameters; see ``FollowTrackerBase``.
        """
        self.match_window = match_window

        self.chord_window = chord_window
        self.chain_window = chain_window
        self.confidence_cap = confidence_cap
        self.confidence_decay_tau = confidence_decay_tau
        self.promote_base = promote_base
        self.promote_gain = promote_gain
        self.relocation_scale = relocation_scale

        super().__init__(notes, **kwargs)

    def reset(self, start_time):
        super().reset(start_time)

        # Evidence accumulation (see module docstring "Evidence accumulation").
        self.confidence = 0.0          # trust in player_pos (the primary)
        self._cand_index = None        # candidate position (index into self.notes)
        self._cand_pos = None          # candidate position (song time)
        self._cand_support = 0.0       # accumulated evidence for the candidate
        self._cand_weight = 0.0        # per-note support (distance-discounted)
        self._cand_notes = []          # notes explained by the candidate (uncommitted)
        self._last_event_time = None   # real time of the last processed note (for decay)

    # --- internals -------------------------------------------------------

    def _process_note(self, pitch, real_time):
        """Fold one played note into the estimate; return notes newly marked played.

        Implements the evidence-accumulation logic described in the module
        docstring: accept ordinary forward progress immediately, but require a
        corroborating run before relocating to a distant match.
        """
        self._decay_evidence(real_time)

        gate = self._gate_note()
        if gate is None:
            return []
        gate_index = self._gate_index

        i = self._find_match_index(pitch, gate_index)
        if i is None:
            return []  # nothing of this pitch nearby: a true wrong note, ignore
        note = self.notes[i]

        # Playing the current position: the gate note or the rest of its chord
        # (all at essentially the same start time). Accept with no evidence. Any
        # larger forward skip falls through to the evidence path below, so a lone
        # mistake that happens to match a near-future note cannot jump us ahead.
        if note.start_time - gate.start_time <= self.chord_window:
            note.played = True
            self.confidence = min(self.confidence + 1.0, self.confidence_cap)
            # A correct primary note is evidence against the alternative.
            self._cand_support *= 0.5
            if self._cand_index is not None and self._cand_support < 0.5 * self._cand_weight:
                self._clear_candidate()
            self._record_match(real_time, note.start_time)
            return [note]

        # Otherwise this is a jump: treat it as probationary relocation evidence.
        # Each supporting note is worth less the farther the guess is from where
        # we think the player is, so a distant candidate needs far more
        # corroboration than a near one before it can overturn the primary.
        if (self._cand_pos is not None
                and self._cand_pos - 1e-6 <= note.start_time <= self._cand_pos + self.chain_window):
            # Extends the existing candidate (a consistent run, or its chord).
            self._cand_support += self._cand_weight
            self._cand_index = i
            self._cand_pos = max(self._cand_pos, note.start_time)
            self._cand_notes.append(note)
        elif self._cand_index is None or self._cand_support <= self._cand_weight:
            # Seed a fresh candidate (don't disturb a stronger one with a stray).
            self._cand_index = i
            self._cand_pos = note.start_time
            self._cand_weight = self._relocation_weight(note.start_time, gate.start_time)
            self._cand_support = self._cand_weight
            self._cand_notes = [note]

        # Promote only once the candidate outweighs the trusted primary.
        if self._cand_support >= self.promote_base + self.promote_gain * self.confidence:
            return self._promote_candidate(real_time)
        return []

    def _find_match_index(self, pitch, gate_index):
        """Index of the unplayed ``pitch`` note nearest the gate, at/ahead of it.

        Searches ``[gate.start - match_window, gate.start + match_window]`` but
        only at or after the gate (notes behind the gate are skipped, not
        rematched). Returns the closest-to-gate occurrence, or None.
        """
        centre = self.notes[gate_index].start_time
        lo = max(gate_index, bisect.bisect_left(self._start_times, centre - self.match_window))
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
                best = i
        return best

    def _relocation_weight(self, target_pos, gate_start):
        """How much each note corroborating a relocation to ``target_pos`` is worth.

        The weight decays exponentially with how far the guess sits beyond the
        current position (the chord window), so even a near skip accrues evidence
        gradually and a far guess must be confirmed by many consistent notes
        before it can overturn the trusted primary.
        """
        excess = (target_pos - gate_start) - self.chord_window
        return math.exp(-max(0.0, excess) / self.relocation_scale)

    def _decay_evidence(self, real_time):
        """Exponentially decay confidence and candidate support since the last note."""
        if self._last_event_time is not None:
            elapsed = real_time - self._last_event_time
            if elapsed > 0:
                decay = math.exp(-elapsed / self.confidence_decay_tau)
                self.confidence *= decay
                self._cand_support *= decay
                # Drop a candidate once it has decayed below half a single note's
                # worth (i.e. gone unreinforced long enough to be stale).
                if self._cand_index is not None and self._cand_support < 0.5 * self._cand_weight:
                    self._clear_candidate()
        self._last_event_time = real_time

    def _promote_candidate(self, real_time):
        """Adopt the candidate as the trusted position; return its notes."""
        notes = self._cand_notes
        for n in notes:
            n.played = True
        self.player_pos = max(self.player_pos, self._cand_pos)
        self.confidence = self._cand_support
        self._matched_any = True
        self._stall_time = 0.0
        # Don't measure tempo across the relocation jump; start fresh next note.
        self._prev_anchor = None
        self._correct_head(self._cand_pos)
        self._clear_candidate()
        return notes

    def _clear_candidate(self):
        """Discard the probationary hypothesis."""
        self._cand_index = None
        self._cand_pos = None
        self._cand_support = 0.0
        self._cand_weight = 0.0
        self._cand_notes = []
