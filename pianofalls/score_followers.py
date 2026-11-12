"""Probabilistic score followers for Follow Player mode.

Like follow_tracker.py, this module is free of Qt / MIDI / Song-loading
dependencies so the algorithms can be exercised with synthetic notes (see
tests/test_score_followers.py) and replayed against recordings (replay.py).

Both trackers here reuse the scroll controller in ``FollowTrackerBase`` (head,
gate, buffer, patience, tempo) and replace only the position estimate. Instead
of greedily matching each key press, they score *every* way the recent presses
could line up with the nearby stretch of the score, using one shared
probabilistic model (``ScoreModel``):

* The score is grouped into **events** -- notes whose onsets fall within
  ``chord_merge`` of each other (a chord). Event 0 is a sentinel meaning "before
  the first event".
* The hidden state is the **last event the player has reached**. Between two
  presses the player either stays on the same event (another note of the
  chord), advances to the next event, or skips ahead. Skipping ``d`` events
  costs ``p_miss ** (d - 1)``, plus a small flat ``p_jump`` (not judged on
  timing) so that a deliberate jump stays possible; nothing beyond
  ``jump_seconds`` is reachable in one step, except the very next event (which
  may follow a long held note or rest).
  Backward moves are not modelled (the mouse handles rewinding).
* **Timing**: the real time between two presses is compared with the song time
  between their events at the current tempo (once the player's tempo has been
  measured; until then the Speed setting is only a guess, so timing is ignored). The log ratio is scored with a
  Gaussian of width ``timing_sigma``, but playing *slower* than expected is
  never penalized below ``slow_tail`` (people hesitate and pause all the time),
  while playing much *faster* is. ``timing_floor`` seconds are added to both
  durations so that chord notes (expected gap ~0) are compared sensibly.
* **Pitch**: a press that matches an unplayed note of the event is a hit
  (likelihood 1). Otherwise it is a wrong note: ``p_slip`` if it is within two
  semitones of a note of the event (a finger slip), else ``p_wrong``.
* **Extra note**: any press may instead be an extra note that leaves the
  position unchanged, with probability ``p_extra`` and no timing constraint.

All the weights are relative likelihoods, so only their ratios matter. For
example, missing a note and playing the next one on time scores
``(1-p_miss) * p_miss`` for "skipped one event" against ``p_extra`` for "that was
an extra note"; with the defaults the skip wins after one note.

The two trackers differ only in how they decode the model:

* ``HMMTracker`` -- a forward filter. It keeps a probability distribution over
  the reached event and updates it once per press, summing over all paths. The
  most probable event decides what is marked played; if it later falls back
  behind events where notes were marked, those marks are withdrawn.
* ``AlignTracker`` -- windowed re-alignment (a Viterbi / edit-distance search).
  On every press it re-computes the single best alignment of the last
  ``history`` presses from scratch, so earlier assignments are revised (notes
  can be un-marked) when later presses make a mistake obvious.
"""

import numpy as np

from .follow_tracker import FollowTrackerBase, TrackerParam


# Relative timing likelihood floor for playing faster than expected, so that a
# badly wrong tempo estimate can't make every move look impossible.
FAST_TIMING_FLOOR = 0.01
# Hypotheses this many nats below the best are dropped.
PRUNE_LOG = 25.0
# Wrong notes within this many semitones of an expected note count as slips.
SLIP_SEMITONES = 2


def score_model_parameters(prefix):
    """``TrackerParam`` list for the ``ScoreModel`` options, under config keys ``<prefix>_<name>``."""
    def param(name, label, minimum, maximum, step, decimals, tooltip):
        return TrackerParam(name, f'{prefix}_{name}', label, minimum, maximum, step,
                            decimals=decimals, tooltip=tooltip)
    return [
        param('chord_merge', 'Chord merge (s)', 0.0, 0.5, 0.01, 3,
              'Score notes whose onsets are this close are one event (a chord).'),
        param('p_miss', 'P(miss)', 0.001, 0.99, 0.01, 3,
              'Chance of skipping each event; skipping d events costs p_miss^(d-1).'),
        param('p_jump', 'P(jump)', 0.0, 0.1, 0.0001, 5,
              'Flat per-event chance of jumping anywhere within the jump range.'),
        param('p_extra', 'P(extra note)', 0.0001, 0.5, 0.005, 4,
              'Chance that a press is an extra note that does not move the position.'),
        param('p_wrong', 'P(wrong note)', 0.0001, 0.5, 0.001, 4,
              'Likelihood of a press that matches nothing in the event.'),
        param('p_slip', 'P(slip)', 0.0001, 0.5, 0.005, 4,
              'Likelihood of a wrong press within two semitones of an expected note.'),
        param('timing_sigma', 'Timing sigma (log)', 0.01, 3.0, 0.05, 2,
              'Width of the timing match, in log units of the gap ratio (0.3 ~ +/-35%).'),
        param('slow_tail', 'Slow tail', 0.0, 1.0, 0.05, 3,
              'Minimum timing likelihood for playing slower than expected (hesitations).'),
        param('timing_floor', 'Timing floor (s)', 0.001, 1.0, 0.01, 3,
              'Seconds added to actual and expected gaps before comparing them.'),
        param('jump_seconds', 'Jump range (s)', 0.1, 30.0, 0.5, 1,
              'Furthest song-time distance reachable in a single step (the next event is always reachable).'),
    ]


def _logsumexp(x, axis):
    """log(sum(exp(x))) along ``axis``, safe for all -inf slices."""
    m = np.max(x, axis=axis, keepdims=True)
    m = np.where(np.isfinite(m), m, 0.0)
    with np.errstate(divide='ignore'):
        s = np.log(np.sum(np.exp(x - m), axis=axis, keepdims=True)) + m
    return np.squeeze(s, axis=axis)


class ScoreModel:
    """The score as events, plus the probabilistic scoring rules (see module docstring).

    Also tracks how many notes of each pitch are still unplayed in each event,
    which is what decides a hit. Owners keep it in step with ``note.played``
    through ``sync_played`` / ``set_unplayed``.
    """

    def __init__(self, notes, *, chord_merge, p_miss, p_jump, p_extra, p_wrong,
                 p_slip, timing_sigma, slow_tail, timing_floor, jump_seconds):
        self.p_miss = p_miss
        self.p_jump = p_jump
        self.log_p_extra = np.log(p_extra)
        self.log_p_wrong = np.log(p_wrong)
        self.log_p_slip = np.log(p_slip)
        self.timing_sigma = timing_sigma
        with np.errstate(divide='ignore'):
            self.log_slow_tail = np.log(slow_tail)
        self.timing_floor = timing_floor
        self.jump_seconds = jump_seconds

        # Group notes into events; each event's time is its first onset.
        event_notes = [[]]  # sentinel event 0
        times = [None]
        for note in notes:
            if len(event_notes) > 1 and note.start_time - times[-1] <= chord_merge:
                event_notes[-1].append(note)
            else:
                event_notes.append([note])
                times.append(note.start_time)
        times[0] = (times[1] if len(times) > 1 else 0.0) - 1.0
        self.event_notes = event_notes
        self.event_times = np.array(times)
        self.note_event = {id(n): k for k, ev in enumerate(event_notes) for n in ev}

        n_events = len(event_notes)
        self._near = np.zeros((n_events, 128), dtype=bool)
        for k, ev in enumerate(event_notes):
            for note in ev:
                p = note.pitch.midi_note
                self._near[k, max(0, p - SLIP_SEMITONES):p + SLIP_SEMITONES + 1] = True
        self._unplayed = np.zeros((n_events, 128), dtype=np.int16)

    def sync_played(self):
        """Rebuild the unplayed counts from every note's ``played`` flag."""
        self._unplayed[:] = 0
        for k, ev in enumerate(self.event_notes):
            for note in ev:
                if not note.played:
                    self._unplayed[k, note.pitch.midi_note] += 1

    def set_unplayed(self, note, unplayed):
        """Count ``note`` as unplayed (True) or played (False)."""
        self._unplayed[self.note_event[id(note)], note.pitch.midi_note] += 1 if unplayed else -1

    def is_hit(self, event, pitch):
        """Whether ``pitch`` matches a note of ``event`` that is counted unplayed."""
        return self._unplayed[event, pitch] > 0

    def first_state(self, start_time):
        """State for a fresh start at ``start_time``: the event just before the
        first event at/after it that still has unplayed notes."""
        k = max(1, int(np.searchsorted(self.event_times, start_time - 1e-6)))
        while k < len(self.event_notes) and not self._unplayed[k].any():
            k += 1
        return k - 1

    def reach(self, end):
        """Exclusive end of the events reachable in one step from events before ``end``."""
        horizon = self.event_times[end - 1] + self.jump_seconds
        reach = int(np.searchsorted(self.event_times, horizon, side='right'))
        return max(reach, min(end + 1, len(self.event_times)))

    def log_emission(self, pitch, a, b):
        """Log pitch likelihood of a press of ``pitch`` at each event in ``[a, b)``."""
        hit = self._unplayed[a:b, pitch] > 0
        near = self._near[a:b, pitch]
        return np.where(hit, 0.0, np.where(near, self.log_p_slip, self.log_p_wrong))

    def log_transitions(self, a, b, dt, tempo):
        """Log move likelihoods between events in ``[a, b)``, as matrix ``[from, to]``.

        ``dt`` is the real time since the previous press (None: no timing
        evidence, e.g. the first press after a reset).
        """
        idx = np.arange(a, b)
        d = idx[None, :] - idx[:, None]
        times = self.event_times[a:b]
        ds = times[None, :] - times[:, None]
        valid = (d >= 0) & ((ds <= self.jump_seconds) | (d == 1))

        # Ordinary progress (judged on timing) plus a flat jump term. A jump is a
        # discontinuity, so its timing carries no information and isn't scored.
        skip = np.maximum(d[valid], 1) - 1
        local = np.log(1 - self.p_miss) + skip * np.log(self.p_miss)
        if dt is not None:
            expected = np.maximum(ds[valid], 0.0) / tempo
            z = (np.log(dt + self.timing_floor) - np.log(expected + self.timing_floor)) / self.timing_sigma
            log_t = -0.5 * z ** 2
            floor = np.where(z > 0, self.log_slow_tail, np.log(FAST_TIMING_FLOOR))
            local += np.maximum(log_t, floor)

        logp = np.full(d.shape, -np.inf)
        with np.errstate(divide='ignore'):
            logp[valid] = np.logaddexp(local, np.log(self.p_jump))
        return logp


class _ScoreModelTracker(FollowTrackerBase):
    """Shared construction for trackers driven by a ``ScoreModel``."""

    def __init__(self, notes, *, chord_merge=0.07, p_miss=0.1, p_jump=1e-4,
                 p_extra=0.03, p_wrong=0.005, p_slip=0.03, timing_sigma=0.3,
                 slow_tail=0.3, timing_floor=0.05, jump_seconds=4.0, **kwargs):
        """Model options are described in the module docstring; ``kwargs`` are
        the scroll controller parameters (see ``FollowTrackerBase``)."""
        self.model = ScoreModel(
            notes, chord_merge=chord_merge, p_miss=p_miss, p_jump=p_jump,
            p_extra=p_extra, p_wrong=p_wrong, p_slip=p_slip,
            timing_sigma=timing_sigma, slow_tail=slow_tail,
            timing_floor=timing_floor, jump_seconds=jump_seconds)
        super().__init__(notes, **kwargs)

    def _take_note(self, event, pitch, available):
        """First note of ``event`` with ``pitch`` for which ``available(note)`` holds, or None."""
        for note in self.model.event_notes[event]:
            if note.pitch.midi_note == pitch and available(note):
                return note
        return None

    def _advance_to(self, event, real_time, matched):
        """Report reaching ``event``: a match re-anchors tempo and head, otherwise
        the player position just moves up to the event."""
        if event == 0:
            return
        song_time = self.model.event_times[event]
        if matched:
            self._record_match(real_time, song_time)
        else:
            self.player_pos = max(self.player_pos, song_time)


class HMMTracker(_ScoreModelTracker):
    """Forward-filter (HMM) estimate of the player's position; see module docstring."""

    estimator_parameters = score_model_parameters('hmm')

    def reset(self, start_time):
        super().reset(start_time)
        self.model.sync_played()
        # Log belief over reached events [_lo, _lo + len(_logb)).
        self._lo = self.model.first_state(start_time)
        self._logb = np.zeros(1)
        self._last_press_time = None
        # (event, note) for notes this tracker marked played, in event order;
        # only events still inside the belief window are kept.
        self._marked = []

    def _process_note(self, pitch, real_time):
        model = self.model
        dt = None
        if self._last_press_time is not None and self.tempo_measured:
            dt = real_time - self._last_press_time
        self._last_press_time = real_time

        a = self._lo
        b = model.reach(a + len(self._logb))
        logb = np.full(b - a, -np.inf)
        logb[:len(self._logb)] = self._logb

        trans = model.log_transitions(a, b, dt, self.tempo)
        log_move = _logsumexp(logb[:, None] + trans, axis=0) + model.log_emission(pitch, a, b)
        log_extra = logb + model.log_p_extra
        belief = np.logaddexp(log_move, log_extra)
        belief -= belief.max()

        best = int(np.argmax(belief))
        event = a + best
        matched = log_move[best] > log_extra[best] and model.is_hit(event, pitch)

        keep = np.nonzero(belief > -PRUNE_LOG)[0]
        self._lo = a + keep[0]
        self._logb = belief[keep[0]:keep[-1] + 1]

        changed = []
        # The estimate fell back: marks made at later events were wrong guesses.
        while self._marked and self._marked[-1][0] > event:
            _, note = self._marked.pop()
            note.played = False
            model.set_unplayed(note, True)
            changed.append(note)
        self._marked = [m for m in self._marked if m[0] >= self._lo]
        if matched:
            note = self._take_note(event, pitch, lambda n: not n.played)
            note.played = True
            model.set_unplayed(note, False)
            self._marked.append((event, note))
            changed.append(note)
        self._advance_to(event, real_time, matched)
        return changed

    def _on_gate_abandoned(self, gate):
        # Fold all belief in events before the abandoned note's event into it.
        g = self.model.note_event[id(gate)]
        cut = g - self._lo
        if cut <= 0:
            return
        if cut >= len(self._logb):
            self._logb = np.zeros(1)
        else:
            merged = _logsumexp(self._logb[:cut + 1], axis=0)
            self._logb = np.concatenate([[merged], self._logb[cut + 1:]])
        self._lo = g


class _Press:
    """One key press in the AlignTracker window and its current assignment."""
    def __init__(self, pitch, time):
        self.pitch = pitch
        self.time = time
        self.event = None  # reached event after this press
        self.note = None  # score note it was matched to, if any


class AlignTracker(_ScoreModelTracker):
    """Windowed re-alignment (Viterbi) estimate of the player's position; see module docstring."""

    estimator_parameters = score_model_parameters('align') + [
        TrackerParam('history', 'align_history', 'History (presses)', 2, 200, 1, decimals=0, kind=int,
                     tooltip='How many recent presses are re-aligned on every press.'),
    ]

    def __init__(self, notes, *, history=16, **kwargs):
        self.history = history
        super().__init__(notes, **kwargs)

    def reset(self, start_time):
        super().reset(start_time)
        self.model.sync_played()
        # Everything before the window is committed: the window's alignment
        # starts from the event, time and pitch of the last committed press.
        self._anchor = self.model.first_state(start_time)
        self._anchor_time = None
        self._anchor_pitch = None
        self._presses = []

    def _commit(self, press):
        self._anchor = press.event
        self._anchor_time = press.time
        self._anchor_pitch = press.pitch

    def _process_note(self, pitch, real_time):
        model = self.model
        self._presses.append(_Press(pitch, real_time))
        if len(self._presses) > self.history:
            self._commit(self._presses.pop(0))

        # Re-decode with the window's own matches counted as unplayed again.
        old_notes = {id(p.note): p.note for p in self._presses if p.note is not None}
        for note in old_notes.values():
            model.set_unplayed(note, True)
        tempos = [self.tempo if self.tempo_measured else None] * len(self._presses)
        path = viterbi_align(model, self._anchor, self._anchor_time, self._anchor_pitch,
                             self._presses, tempos)

        new_notes = {}
        for press, (event, hit) in zip(self._presses, path):
            press.event = event
            press.note = None
            if hit:
                press.note = self._take_note(
                    event, press.pitch,
                    lambda n: (not n.played or id(n) in old_notes) and id(n) not in new_notes)
            if press.note is not None:
                new_notes[id(press.note)] = press.note

        changed = []
        for key, note in old_notes.items():
            if key not in new_notes:
                note.played = False
                changed.append(note)
        for key, note in new_notes.items():
            model.set_unplayed(note, False)
            if key not in old_notes:
                note.played = True
                changed.append(note)
        # A note un-marked behind the gate cursor simply stays unplayed (skipped).

        last = self._presses[-1]
        self._advance_to(last.event, real_time, last.note is not None)
        return changed

    def _on_gate_abandoned(self, gate):
        # Commit the window and restart the alignment after the abandoned note.
        if self._presses:
            self._commit(self._presses[-1])
            self._presses = []
        self._anchor = max(self._anchor, self.model.note_event[id(gate)])


def viterbi_align(model, anchor, anchor_time, anchor_pitch, presses, tempos):
    """Best alignment of ``presses`` to the score, starting from event ``anchor``.

    ``presses`` need ``.pitch`` and ``.time``; ``anchor_time`` / ``anchor_pitch``
    describe the press before them (None if there was none). ``tempos`` gives
    the tempo to judge each press's timing with (None: ignore timing for that
    press). Returns one ``(event, hit)`` per press: the event reached after the
    press, and whether the press played a note of it (rather than being an
    extra or wrong note).
    """
    lo = anchor
    score = np.zeros(1)
    steps = []  # per press: (lo, source event, hit) arrays over its states
    prev_time, prev_pitch = anchor_time, anchor_pitch
    for press, tempo in zip(presses, tempos):
        b = model.reach(lo + len(score))
        n = b - lo
        sc = np.full(n, -np.inf)
        sc[:len(score)] = score
        dt = None if (prev_time is None or tempo is None) else press.time - prev_time
        trans = model.log_transitions(lo, b, dt, tempo)
        emis = model.log_emission(press.pitch, lo, b)
        hit = emis == 0.0

        # Moving to a later event.
        cand = sc[:, None] + trans
        np.fill_diagonal(cand, -np.inf)
        src = np.argmax(cand, axis=0)
        move = cand[src, np.arange(n)] + emis
        # Another note of the same event; repeating the previous pitch can't be
        # the same chord note again.
        stay_hit = hit & (press.pitch != prev_pitch)
        stay = sc + np.diag(trans) + np.where(stay_hit, 0.0, np.minimum(emis, model.log_p_slip))
        # An extra note.
        extra = sc + model.log_p_extra

        options = np.stack([move, stay, extra])
        kind = np.argmax(options, axis=0)
        new = options[kind, np.arange(n)]
        source = np.where(kind == 0, lo + src, lo + np.arange(n))
        step_hit = np.where(kind == 0, hit, np.where(kind == 1, stay_hit, False))

        new -= new.max()
        keep = np.nonzero(new > -PRUNE_LOG)[0]
        k0, k1 = keep[0], keep[-1] + 1
        steps.append((lo + k0, source[k0:k1], step_hit[k0:k1]))
        lo += k0
        score = new[k0:k1]
        prev_time, prev_pitch = press.time, press.pitch

    path = []
    event = lo + int(np.argmax(score))
    for step_lo, source, step_hit in reversed(steps):
        i = event - step_lo
        path.append((event, bool(step_hit[i])))
        event = int(source[i])
    path.reverse()
    return path
