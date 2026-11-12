"""Time-warp score follower for Follow Player mode.

Like score_followers.py, this module is free of Qt / MIDI / Song-loading
dependencies so it can be exercised with synthetic notes and replayed against
recordings (replay.py). It reuses the scroll controller in
``FollowTrackerBase`` and replaces the position *and* tempo estimates.

Generative model of a performance
---------------------------------
* The player maps score time to real time through a smooth, monotonic **time
  warp**. Locally it is linear: the note at score time ``s`` is due at
  ``T + b * (s - s_ref)``, where ``s_ref`` is the score time of the last matched
  note, ``T`` the real time the player reached it and ``b`` the real seconds per
  score second (1 / tempo). ``(T, b)`` is Gaussian and follows a random walk
  along the score: moving ``ds`` score seconds adds variance
  ``rubato**2 * |ds|`` to ``T`` and ``(tempo_drift * b)**2 * |ds|`` to ``b``.
* Each played note lands at its warped time plus **onset noise** of standard
  deviation ``onset_sigma`` (chord-note asynchrony, rolled chords, imprecision).
  Notes a few tens of milliseconds apart in the score are therefore nearly
  interchangeable, and a tiny score step carries almost no tempo information,
  without any chord grouping rule.
* A press may instead come **late** after a hesitation (probability
  ``p_late``), with a heavy-tailed lateness density
  ``late_scale / (late_scale + lateness)**2``. A late note re-anchors ``T`` but
  says nothing about tempo.
* Each press plays one not-yet-played score note of its pitch; score notes the
  player passes without playing are **misses** (``p_miss`` each). A press can
  also be an **extra** (wrong or extra note, probability ``p_extra``) that leaves
  the state unchanged, or a **jump** (``p_jump``) to any note of its pitch
  within ``jump_seconds``, which skips the passed notes at no per-note cost and
  restarts the timing from that press (tempo is kept).

Inference
---------
A beam search over alignments (a Viterbi approximation): each hypothesis holds
which score notes are already accounted for, a 2-D Kalman filter for ``(T, b)``,
its log weight and a back-pointer chain of its matches. Hypotheses that agree on
the accounted-for notes are merged, keeping the more probable one, and only the
best ``beam`` are kept. Notes become accounted for either by being matched or by
falling more than ``order_window`` score seconds behind a matched note -- the
window only bounds the search (beyond it, swapping notes costs more than calling
one of them extra), it is not a grouping rule.

The best hypothesis decides what is shown: its tempo drives the head, its
latest match moves the player position, and the notes it matched recently are
marked played. When a later press changes which hypothesis is best, the marks
are revised to match.
"""

import bisect
import math

import numpy as np

from .follow_tracker import FollowTrackerBase, TrackerParam


# Hypotheses this many nats below the best are dropped.
PRUNE_LOG = 25.0
# Number of most recent matches of the best hypothesis whose marks are kept in
# step with it; older marks are final.
MARK_HISTORY = 32
LOG_2PI = math.log(2 * math.pi)


class _Hypothesis:
    """One alignment of the presses so far, with its timing state."""
    __slots__ = ('frontier', 'pending', 'anchored', 's_ref', 't_ref', 'T', 'b',
                 'p_tt', 'p_tb', 'p_bb', 'logw', 'chain')

    def __init__(self, frontier, pending, anchored, s_ref, t_ref, T, b, p_tt, p_tb, p_bb, logw, chain):
        self.frontier = frontier  # every note before this index is accounted for
        self.pending = pending  # frozenset of matched note indices >= frontier
        self.anchored = anchored  # whether any press has been matched (timing known)
        self.s_ref = s_ref  # score time of the last matched note
        self.t_ref = t_ref  # real time of the press that matched it
        self.T = T  # real time at s_ref
        self.b = b  # real seconds per score second
        self.p_tt, self.p_tb, self.p_bb = p_tt, p_tb, p_bb  # covariance of (T, b)
        self.logw = logw
        self.chain = chain  # (note index, parent chain) of matches, newest first; None if none

    def key(self):
        return self.frontier, self.pending


class WarpTracker(FollowTrackerBase):
    """Time-warp estimate of the player's position and tempo; see module docstring."""

    estimator_parameters = [
        TrackerParam('onset_sigma', 'warp_onset_sigma', 'Onset noise (s)', 0.005, 0.5, 0.005, 3,
                     tooltip='Std. dev. of a note\'s real onset around its warped time '
                             '(chord asynchrony, rolled chords).'),
        TrackerParam('rubato', 'warp_rubato', 'Rubato (s/sqrt s)', 0.0, 1.0, 0.01, 3,
                     tooltip='Timing drift per square-root score second, independent of tempo.'),
        TrackerParam('tempo_drift', 'warp_tempo_drift', 'Tempo drift (/sqrt s)', 0.0, 2.0, 0.01, 3,
                     tooltip='Fractional tempo change per square-root score second.'),
        TrackerParam('p_late', 'warp_p_late', 'P(late)', 0.001, 0.9, 0.01, 3,
                     tooltip='Chance a press comes late after a hesitation (keeps the tempo).'),
        TrackerParam('late_scale', 'warp_late_scale', 'Late scale (s)', 0.01, 10.0, 0.1, 2,
                     tooltip='Typical hesitation length; lateness density is scale/(scale+late)^2.'),
        TrackerParam('p_miss', 'warp_p_miss', 'P(miss)', 0.001, 0.99, 0.01, 3,
                     tooltip='Chance of passing each score note without playing it.'),
        TrackerParam('p_extra', 'warp_p_extra', 'P(extra note)', 0.0001, 0.5, 0.005, 4,
                     tooltip='Chance a press is a wrong or extra note that does not move the position.'),
        TrackerParam('p_jump', 'warp_p_jump', 'P(jump)', 0.0, 0.1, 0.0001, 5,
                     tooltip='Chance a press jumps to any note of its pitch within the jump range.'),
        TrackerParam('jump_seconds', 'warp_jump_seconds', 'Jump range (s)', 0.5, 60.0, 0.5, 1,
                     tooltip='Score seconds ahead searched for the next match (the next unplayed '
                             'note is always reachable).'),
        TrackerParam('order_window', 'warp_order_window', 'Order window (s)', 0.0, 2.0, 0.01, 3,
                     tooltip='Score seconds behind a match where notes can still be matched out of '
                             'order (a search bound, not a grouping rule).'),
        TrackerParam('beam', 'warp_beam', 'Beam size', 1, 1000, 8, decimals=0, kind=int,
                     tooltip='Number of alignment hypotheses kept.'),
    ]

    def __init__(self, notes, *, onset_sigma=0.03, rubato=0.05, tempo_drift=0.1, p_late=0.1,
                 late_scale=0.5, p_miss=0.1, p_extra=0.03, p_jump=1e-4, jump_seconds=8.0,
                 order_window=0.15, beam=48, **kwargs):
        """Model options are described in the module docstring; ``kwargs`` are
        the scroll controller parameters (see ``FollowTrackerBase``)."""
        self.onset_var = onset_sigma ** 2
        self.rubato_var = rubato ** 2
        self.tempo_drift_var = tempo_drift ** 2
        self.log_on_time = math.log(1 - p_late)
        self.log_p_late = math.log(p_late)
        self.late_scale = late_scale
        self.log_p_miss = math.log(p_miss)
        self.log_p_extra = math.log(p_extra)
        self.log_p_jump = math.log(p_jump) if p_jump > 0 else -math.inf
        self.jump_seconds = jump_seconds
        self.order_window = order_window
        self.beam = beam

        self._times = np.array([n.start_time for n in notes])
        # Note indices of each pitch, in score order.
        self._by_pitch = {}
        for i, note in enumerate(notes):
            self._by_pitch.setdefault(note.pitch.midi_note, []).append(i)
        self._pitch_times = {p: [notes[i].start_time for i in idx] for p, idx in self._by_pitch.items()}
        super().__init__(notes, **kwargs)

    def reset(self, start_time):
        super().reset(start_time)
        # Notes already played at reset (behind the start, or not ours) are
        # accounted for from the outset; _unresolved_before counts the others.
        unresolved = np.array([not n.played for n in self.notes], dtype=int)
        self._unresolved_before = np.concatenate([[0], np.cumsum(unresolved)])
        self._resolved = ~unresolved.astype(bool)
        frontier = int(np.searchsorted(self._times, start_time - self.order_window))
        b = 1.0 / self.tempo
        self._hyps = [_Hypothesis(
            frontier, frozenset(), False, start_time, None, 0.0, b,
            0.0, 0.0, (0.3 * b) ** 2, 0.0, None)]
        self._best = self._hyps[0]
        self._marked = set()  # note indices marked played by the best hypothesis's recent matches

    # --- inference ---------------------------------------------------------

    def _process_note(self, pitch, real_time):
        merged = {}

        def offer(h):
            key = h.key()
            old = merged.get(key)
            if old is None or h.logw > old.logw:
                merged[key] = h

        for h in self._hyps:
            # An extra / wrong note: nothing changes.
            offer(_Hypothesis(h.frontier, h.pending, h.anchored, h.s_ref, h.t_ref, h.T, h.b,
                              h.p_tt, h.p_tb, h.p_bb, h.logw + self.log_p_extra, h.chain))
            for n in self._candidates(h, pitch):
                for new in self._match(h, n, real_time):
                    offer(new)

        hyps = sorted(merged.values(), key=lambda h: h.logw, reverse=True)[:self.beam]
        top = hyps[0].logw
        self._hyps = [h for h in hyps if h.logw > top - PRUNE_LOG]
        for h in self._hyps:
            h.logw -= top
        self._best = self._hyps[0]
        return self._report(real_time)

    def _candidates(self, h, pitch):
        """Unaccounted-for notes of ``pitch`` that ``h`` can match next."""
        indices = self._by_pitch.get(pitch)
        if indices is None:
            return []
        # Search from the next unaccounted-for note, so a long rest can't strand us.
        nxt = h.frontier
        while nxt < len(self._times) and (nxt in h.pending or self._resolved[nxt]):
            nxt += 1
        if nxt == len(self._times):
            return []
        horizon = max(h.s_ref, self._times[nxt]) + self.jump_seconds
        times = self._pitch_times[pitch]
        lo = bisect.bisect_left(indices, h.frontier)
        hi = bisect.bisect_right(times, horizon)
        return [n for n in indices[lo:hi] if n not in h.pending and not self._resolved[n]]

    def _match(self, h, n, real_time):
        """Hypotheses where the press at ``real_time`` played note ``n``, given ``h``."""
        s = self._times[n]
        frontier = max(h.frontier, int(np.searchsorted(self._times, s - self.order_window, side='right')))
        passed = {i for i in h.pending if i < frontier}
        pending = frozenset({i for i in h.pending if i >= frontier} | {n})
        missed = (self._unresolved_before[frontier] - self._unresolved_before[h.frontier]) - len(passed)
        chain = (n, h.chain)

        local = h.logw + missed * self.log_p_miss
        jump = h.logw + self.log_p_jump
        if not h.anchored:
            # First match since reset: the player starts at the play head
            # (passing notes costs misses, as always) or jumps; no timing yet.
            out = [self._anchored(h, frontier, pending, s, real_time, local, chain)]
            if missed > 0:
                out.append(self._anchored(h, frontier, pending, s, real_time, jump, chain))
            return out

        # Predict (T, b) forward (or back, within the order window) to s.
        ds = s - h.s_ref
        T = h.T + ds * h.b
        p_tt = h.p_tt + 2 * ds * h.p_tb + ds * ds * h.p_bb + self.rubato_var * abs(ds)
        p_tb = h.p_tb + ds * h.p_bb
        p_bb = h.p_bb + self.tempo_drift_var * h.b * h.b * abs(ds)

        out = []
        # On time: a Kalman update of (T, b) with the observed onset.
        S = p_tt + self.onset_var
        y = real_time - T
        k_t, k_b = p_tt / S, p_tb / S
        on_time = _Hypothesis(
            frontier, pending, True, s, real_time, T + k_t * y, h.b + k_b * y,
            p_tt - k_t * p_tt, p_tb - k_t * p_tb, p_bb - k_b * p_tb,
            local + self.log_on_time - 0.5 * (LOG_2PI + math.log(S) + y * y / S), chain)
        out.append(on_time)
        # Late after a hesitation: re-anchor the timing, keep the tempo.
        if y > 0:
            log_late = self.log_p_late + math.log(self.late_scale) - 2 * math.log(self.late_scale + y)
            out.append(self._anchored(h, frontier, pending, s, real_time, local + log_late, chain,
                                      b=h.b, p_bb=p_bb))
        # A jump: no per-note miss cost, timing restarts.
        if missed > 0:
            out.append(self._anchored(h, frontier, pending, s, real_time, jump, chain, b=h.b, p_bb=p_bb))
        return out

    def _anchored(self, h, frontier, pending, s, real_time, logw, chain, b=None, p_bb=None):
        """Hypothesis whose timing restarts at the press: ``T`` = ``real_time``."""
        return _Hypothesis(frontier, pending, True, s, real_time, real_time,
                           h.b if b is None else b, self.onset_var, 0.0,
                           h.p_bb if p_bb is None else p_bb, logw, chain)

    # --- reporting ---------------------------------------------------------

    def _report(self, real_time):
        """Bring marks, tempo and position in line with the best hypothesis."""
        best = self._best
        recent = set()
        known = set()  # a longer stretch of the chain, to tell revised marks from aged-out ones
        node = best.chain
        while node is not None and len(known) < 2 * MARK_HISTORY:
            if len(recent) < MARK_HISTORY:
                recent.add(node[0])
            known.add(node[0])
            node = node[1]

        changed = []
        for i in self._marked - known:
            self.notes[i].played = False
            changed.append(self.notes[i])
        for i in recent - self._marked:
            self.notes[i].played = True
            changed.append(self.notes[i])
        self._marked = recent

        if best.anchored and best.s_ref < self.player_pos:
            # The best alignment no longer puts the player as far as we said.
            self._retract_player_pos(best.s_ref)
        if best.t_ref == real_time:
            self._record_match(real_time, best.s_ref)
        elif best.anchored:
            # Revised to an alignment whose latest match came earlier; the
            # display still follows it.
            self.player_pos = max(self.player_pos, best.s_ref)
            self._correct_head(best.s_ref)
        return changed

    def _measure_tempo(self, real_time, song_time):
        lo = self.tempo_clamp[0] * self.nominal_tempo
        hi = self.tempo_clamp[1] * self.nominal_tempo
        self.tempo = min(max(1.0 / self._best.b, lo), hi)
        self.tempo_measured = True
