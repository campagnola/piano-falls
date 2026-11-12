"""Autoregressive hidden semi-Markov model (ARHSMM) score follower for Follow Player mode.

Like score_followers.py, this module is free of Qt / MIDI / Song-loading
dependencies so it can be exercised with synthetic notes
(tests/test_arhsmm_follower.py) and replayed against recordings (replay.py).

References
----------
[N2015] E. Nakamura, P. Cuvillier, A. Cont, N. Ono, S. Sagayama, "Autoregressive
    Hidden Semi-Markov Model of Symbolic Music Performance for Score Following",
    Proc. 16th ISMIR, pp. 392-398, 2015. (The model implemented here.)
[N2014] E. Nakamura, T. Nakamura, Y. Saito, N. Ono, S. Sagayama, "Outer-Product
    Hidden Markov Model and Polyphonic MIDI Score Following", J. New Music
    Research 43(2), pp. 183-201, 2014. arXiv:1404.2313. (Event transition
    table, pitch error model, fast Viterbi update for skips.)
[N2015b] E. Nakamura, N. Ono, S. Sagayama, K. Watanabe, "A Stochastic Temporal
    Model of Polyphonic MIDI Performance with Ornaments", J. New Music Research
    44(4), pp. 287-304, 2015. arXiv:1404.2314. (IOI distributions, switching
    Kalman filter tempo model, online parameter values.)
[AT] E. Nakamura, "Symbolic music alignment tool" (AlignmentTool_v240109,
    https://midialignment.github.io/), file Code/ScoreFollower_v170503.hpp,
    MIT licence (notice reproduced above ``_SwitchingKalmanTempo``). The
    authors' own online follower for the [N2015b] HMM; used to settle details
    the papers leave open, and the source of the ported tempo filter.

Equation, table and section numbers of [N2014] / [N2015b] refer to the arXiv
versions, which is how [N2015] cites them.

The model [N2015, Sec. 2]
-------------------------
* **Top states** are musical events: the score's notes grouped into chords
  (notes whose onsets lie within ``chord_merge`` of the event's first onset).
  Event ``i`` has onset ``tau_i`` (song seconds) and ``n_i`` notes.
* **Semi-Markov states** are pairs ``(i, s)``: the performer is at event ``i``
  and has played ``s`` notes of it so far, ``s = 1 .. s_max_i`` with
  ``s_max_i = 2 n_i`` [N2015, Sec. 3.3]. The number of notes performed per
  event follows ``d_i(s) = N(s; n_i, sigma)`` [N2015, Sec. 2.3; sigma = 1 for
  chords, Sec. 4], whose exit probability is ``P_exit_i(s) = d_i(s) / sum_{s'>=s}
  d_i(s')`` [N2015, Eq. (2)]. A press either starts a new event (exit, then a
  top-level transition, ``s = 1``) or is another note of the same event
  (``s + 1``) [N2015, Eq. (1)].
* **Top-level transitions** ``P(j | i) = a_{j-i}`` depend only on ``j - i`` and
  come from piano performance data [N2014, Table 3]: within a band
  ``-D1 <= j - i <= D2`` [N2014, Table 4] each has its own value, and every
  other target gets a uniform ``gamma = gamma_bar / N`` ("uniform skip model",
  [N2014, Eq. (10)]), so arbitrary repeats and skips are possible at O(D N) cost
  with the recombination of [N2014, Eqs. (12), (17)].
* **Pitch output** ``P_i(p)`` is independent per note [N2015, Sec. 2.3], with
  the error model of [N2014, Eq. (30), Table 5]: probability mass for the
  correct pitches, semitone, whole-tone and octave errors and all other pitches,
  each spread uniformly over its pitch set.
* **Onset output** is autoregressive [N2015, Eqs. (3)-(6)]: a press that starts
  an event is scored with the mixture ``w1 P_IOI1 + w2 P_IOI2`` of the time since
  the *first* note of the previous event (IOI1) and since the previous note
  (IOI2); another note of the same event is scored on IOI3, the time since the
  previous note. For a straight progression IOI1 and IOI2 are Cauchy around the
  tempo's prediction [N2015, Eqs. (7), (8)].
* **Tempo** is estimated separately with a switching Kalman filter [N2015,
  Sec. 2.4; N2015b, Sec. 3.4], fed with the intervals between the times the
  estimated event changed, and used for the next press's IOI predictions
  [N2015b, Sec. 5.1].
* **Inference** is the online Viterbi algorithm: on each press the best-path
  score of every state is updated and the current position is its argmax
  [N2015, Sec. 3.3; N2014, Eq. (9)]. No pruning: every state is updated on
  every press, with skips handled by the recombination above.

Deviations, and why
-------------------
* **Every event is a chord.** The paper's other event types (trill, tremolo,
  arpeggio, short appoggiatura, after note) come from score notation, and the
  note lists this app follows carry none (ornaments are already expanded into
  notes, and some scores are themselves recorded performances). So the
  "stolen time" ``dev_i`` of [N2015, Eq. (7)] is 0, ``tau_end_i = tau_i``, and
  IOI3 is the chordal-note distribution only. Score notes are grouped into
  events by onset proximity (``chord_merge``) since performance-MIDI scores
  have no exactly simultaneous notes. The default, 50 ms, is a little above
  the 35 ms chord IOI limit of [N2014, Sec. 2.4]: scores whose chords are
  themselves rolled over 20-40 ms were otherwise split inconsistently, so two
  copies of a repeated passage got different event structures and the model
  could prefer the wrong copy.
* **Transitions other than straight progressions.** [N2015] specifies the IOI
  outputs only for ``j = i + 1``. Forward steps within the band (small skips)
  use the same Cauchy around ``v (tau_j - tau_i)`` ([N2015b, Eq. (16)]).
  Re-entering the same or an earlier event, and large skips, use the
  repeat/skip/insertion IOI distribution of [N2015b, Fig. 5(e)] for both IOI1
  and IOI2, with near-zero density below 0.3 s [N2015b, Sec. 5.1]; the
  near-zero values (e^-10 within the band, e^-20 for large skips) are those of
  [AT].
* **Self transition of the event level.** In [N2014, Table 3] ``a_0`` also
  covers chord notes; here chord notes are counted by ``s``, so the top-level
  self transition only means re-playing an event. [AT] moves 0.1 of the
  probability from ``a_0`` to ``a_1`` for exactly this reason; we do the same
  (``a_0 = 0.01342``, ``a_1 = 0.94531``).
* **IOI3 tail.** The chordal IOI density (half-exponential, scale 0.0101 s,
  [N2015b, Fig. 5(a)]) is mixed 0.995 / 0.005 with the insertion distribution,
  as in [AT], so that a late chord note is not judged impossible.
* **Tempo model scale.** [N2015b, Eq. (17)] scales tempo noise by the note
  value in quarter notes; these scores have no beat information, so a quarter
  note is taken to last ``quarter_seconds`` of song time.
* **First press.** The paper's initial distribution is not given for a start
  in mid-score; the first press after a reset is scored as a top-level
  transition out of the event just before the start position (so it is most
  likely the start event itself), without timing.
* **Reporting to the scroll controller.** Every press reports its estimated
  event to the controller. A press whose estimated event holds an unplayed
  note of its pitch marks that note played. The model may move backward
  (repeats are part of the transition table, and a wrong jump ahead is undone
  by later presses); when it does, the controller's ``player_pos`` is moved
  back with it. Marks are kept: the online Viterbi estimate places only the
  current press and never re-assigns earlier ones, and in practice most
  backward steps are a late note of an earlier event (e.g. a rolled chord).
* **Patience timeouts** do not change the model: it does not know about the
  display, and the next presses re-locate it (a forward step or skip).
* **Tempo for the controller.** ``_measure_tempo`` reports the filter's
  estimate (clamped to the controller's tempo band) instead of the shared EMA.
  Until the filter has had a measurement the nominal tempo (Speed setting) is
  used, both for display and for the model's IOI predictions.
"""

import math
from collections import deque

import numpy as np

from .follow_tracker import FollowTrackerBase, TrackerParam


# Event-level transition probabilities a_delta for delta = j - i, -17..6
# [N2014, Table 3]; a_0 and a_1 as in [AT] (see "Self transition of the event
# level" in the module docstring).
TRANSITION_TABLE = {
    -17: 0.00015, -16: 0.00044, -15: 0.00058, -14: 0.00044, -13: 0.00029, -12: 0.00007,
    -11: 0.00022, -10: 0.00051, -9: 0.00065, -8: 0.00124, -7: 0.00182, -6: 0.00073,
    -5: 0.00153, -4: 0.00218, -3: 0.00509, -2: 0.00516, -1: 0.00886,
    0: 0.01342, 1: 0.94531, 2: 0.00610, 3: 0.00073, 4: 0.00029, 5: 0.00015, 6: 0.0,
}

# Pitch output probabilities [N2014, Eq. (30), Table 5]: correct pitch,
# semitone, whole-tone and octave errors, and any other pitch.
P_CHORD, P_SEMITONE, P_WHOLE_TONE, P_OCTAVE, P_REST = 0.9497, 0.0145, 0.0224, 0.0047, 0.0086

# IOI distributions [N2015b, Fig. 5], seconds.
CHORD_IOI_SCALE = 0.0101  # (a) chordal notes: half-exponential
SKIP_IOI_MEDIAN, SKIP_IOI_WIDTH = 0.509, 0.333  # (e) repeat/skip/insertion: Cauchy
# Below this IOI the skip density is replaced by a near-zero constant [N2015b, Sec. 5.1].
SKIP_IOI_MIN = 0.3
LOG_SKIP_IOI_FLOOR_BAND = -10.0  # for repeats/insertions within the band [AT]
LOG_SKIP_IOI_FLOOR_FAR = -20.0  # for large skips [AT]
CHORD_IOI_INSERTION_WEIGHT = 0.005  # IOI3 mixture weight of the insertion density [AT]

# Switching Kalman filter tempo model [N2015b, Secs. 3.4, 4.3].
TEMPO_SIGMA_T = (0.014, 0.16)  # onset noise sd (s): motor noise, erroneous timing
TEMPO_XI = (0.95, 0.05)  # weights of the two noise sources
TEMPO_SIGMA_V = 0.03  # tempo random-walk sd per quarter note, relative to initial tempo
TEMPO_INITIAL_SD = 0.2  # initial tempo sd, relative [AT]
TEMPO_MIN_IOI = 0.035  # shorter state-onset intervals are not measured [AT]


DEFAULT_CONFIG = {
    'arhsmm_chord_merge': 0.05,  # s; score onsets this close form one event (see module docstring)
    'arhsmm_duration_sigma': 1.0,  # sd of notes per chord, d_i(s) [N2015, Sec. 4]
    'arhsmm_ioi1_weight': 0.5,  # w1 (w2 = 1 - w1) [N2015, Sec. 4]
    'arhsmm_ioi_width': 0.4,  # s; Cauchy width of predicted IOIs [N2015, Eqs. (7), (8)]
    'arhsmm_log_skip': -20.0,  # log gamma_bar, total large-skip probability [N2015b, Sec. 5.1]
    'arhsmm_band_back': 15,  # D1 [N2014, Table 4, D = 20]
    'arhsmm_band_forward': 4,  # D2 [N2014, Table 4, D = 20]
    'arhsmm_quarter_seconds': 0.5,  # s of song time per quarter note, for the tempo model
}


def _cauchy_pdf(x, median, width):
    """Cauchy density with ``median`` and half width ``width``."""
    return width / (math.pi * ((x - median) ** 2 + width ** 2))


def _skip_ioi_pdf(dt, log_floor):
    """Repeat/skip/insertion IOI density [N2015b, Fig. 5(e)], near zero below SKIP_IOI_MIN."""
    return np.where(dt >= SKIP_IOI_MIN, _cauchy_pdf(dt, SKIP_IOI_MEDIAN, SKIP_IOI_WIDTH),
                    math.exp(log_floor))


def chord_ioi_log_pdf(dt):
    """Log IOI3 density for another note of the same (chord) event.

    Half-exponential chordal-note IOI [N2015b, Fig. 5(a)] mixed with the
    insertion density as in [AT].
    """
    chord = math.exp(-dt / CHORD_IOI_SCALE) / CHORD_IOI_SCALE
    insertion = _cauchy_pdf(dt, SKIP_IOI_MEDIAN, SKIP_IOI_WIDTH)
    return math.log((1 - CHORD_IOI_INSERTION_WEIGHT) * chord + CHORD_IOI_INSERTION_WEIGHT * insertion)


def pitch_log_probabilities(pitches):
    """Log P_i(p) for p = 0..127 for an event whose correct pitches are ``pitches``.

    [N2014, Eq. (30)]: ``p_A / |c_i^A|`` for the correct pitches and the
    (exclusive) semitone, whole-tone, octave and residual error sets, with
    ``p_A`` from [N2014, Table 5].
    """
    midi = set(range(128))
    chord = set(pitches)
    semitone = ({p + d for p in chord for d in (-1, 1)} & midi) - chord
    whole_tone = ({p + d for p in chord for d in (-2, 2)} & midi) - chord - semitone
    octave = ({p + d for p in chord for d in (-12, 12)} & midi) - chord - semitone - whole_tone
    rest = midi - chord - semitone - whole_tone - octave
    logp = np.empty(128)
    for pitch_set, p in [(chord, P_CHORD), (semitone, P_SEMITONE), (whole_tone, P_WHOLE_TONE),
                         (octave, P_OCTAVE), (rest, P_REST)]:
        logp[list(pitch_set)] = math.log(p / len(pitch_set))
    return logp


# The class below is ported from ScoreFollower::UpdateTickPerSec in [AT]
# (Code/ScoreFollower_v170503.hpp), which carries this notice:
#
# Copyright 2019 Eita Nakamura
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the "Software"), to deal in
# the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
# the Software, and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
# FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
# COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
# IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

class _SwitchingKalmanTempo:
    """Switching Kalman filter for the inverse tempo ``v`` (real s per song s).

    [N2015b, Sec. 3.4]: ``v_n = v_{n-1} + (nu_{n-1} v0 / nu_QN) eps_v`` (Eq. (17))
    observed as ``dt_n = nu_n v_n + e_t`` (Eq. (18)), where the onset noise
    ``e_t`` comes from one of two Gaussian sources (motor noise or erroneous
    timing, Eq. (19)) chosen with weights ``TEMPO_XI``. Each branch of the switch
    is filtered and the two are merged after every update (generalised
    pseudo-Bayes), as in [AT].
    """

    def __init__(self, v0, quarter_seconds):
        self.v = np.full(2, v0)  # mean of v, per switch state
        self.var = np.full(2, (TEMPO_INITIAL_SD * v0) ** 2)
        self.log_switch = np.log(np.array(TEMPO_XI))
        self.log_xi = np.log(np.array(TEMPO_XI))
        self.obs_var = np.array(TEMPO_SIGMA_T) ** 2
        self.process_var = (TEMPO_SIGMA_V * v0 / quarter_seconds) ** 2  # per song second squared
        self.updates = 0

    @property
    def mean(self):
        """Current estimate of ``v``: the switch-weighted mean."""
        w = np.exp(self.log_switch)
        return float(np.dot(w, self.v))

    def update(self, ioi, nu):
        """Fold in ``ioi`` real seconds observed over ``nu`` song seconds."""
        # r: previous switch state, s: current one.
        var_pred = nu * nu * self.var[:, None] + self.obs_var[None, :]  # [r, s]
        gain = nu * self.var[:, None] / var_pred
        innovation = ioi - nu * self.v[:, None]
        v_post = self.v[:, None] + gain * innovation
        var_post = (1 - gain * nu) * self.var[:, None]
        log_w = (self.log_xi[None, :] + self.log_switch[:, None]
                 - 0.5 * np.log(2 * np.pi * var_pred) - 0.5 * innovation ** 2 / var_pred)
        log_ws = np.logaddexp.reduce(log_w, axis=0)  # weight of each current switch state
        w = np.exp(log_w - log_ws[None, :])  # P(r | s)
        self.v = (w * v_post).sum(axis=0)
        self.var = (w * (var_post + (self.v[None, :] - v_post) ** 2)).sum(axis=0)
        self.var += nu * nu * self.process_var
        self.log_switch = log_ws - np.logaddexp.reduce(log_ws)
        self.updates += 1


class ARHSMMTracker(FollowTrackerBase):
    """Online-Viterbi ARHSMM estimate of the player's position; see module docstring."""

    estimator_parameters = [
        TrackerParam('chord_merge', 'arhsmm_chord_merge', 'Chord merge (s)', 0.0, 0.5, 0.005, decimals=3,
                     tooltip="Score notes this close to an event's first onset belong to that event."),
        TrackerParam('duration_sigma', 'arhsmm_duration_sigma', 'Notes-per-event sd', 0.1, 10.0, 0.1,
                     tooltip='Spread of the number of notes played per event, d_i(s).'),
        TrackerParam('ioi1_weight', 'arhsmm_ioi1_weight', 'IOI1 weight', 0.0, 1.0, 0.05,
                     tooltip='Weight of the event-to-event interval vs. the note-to-note interval.'),
        TrackerParam('ioi_width', 'arhsmm_ioi_width', 'IOI width (s)', 0.01, 5.0, 0.05,
                     tooltip='Cauchy width of the predicted interval to the next event.'),
        TrackerParam('log_skip', 'arhsmm_log_skip', 'log P(large skip)', -60.0, -1.0, 1.0, decimals=1,
                     tooltip='Log of the total probability of a repeat/skip outside the band.'),
        TrackerParam('band_back', 'arhsmm_band_back', 'Band back (events)', 0, 17, 1, decimals=0, kind=int,
                     tooltip='Backward event steps scored from the transition table (D1).'),
        TrackerParam('band_forward', 'arhsmm_band_forward', 'Band forward (events)', 1, 6, 1, decimals=0,
                     kind=int, tooltip='Forward event steps scored from the transition table (D2).'),
        TrackerParam('quarter_seconds', 'arhsmm_quarter_seconds', 'Quarter note (s)', 0.05, 5.0, 0.05,
                     tooltip='Song seconds per quarter note, scaling the tempo drift model.'),
    ]

    def __init__(self, notes, *, chord_merge=0.05, duration_sigma=1.0, ioi1_weight=0.5,
                 ioi_width=0.4, log_skip=-20.0, band_back=15, band_forward=4,
                 quarter_seconds=0.5, **kwargs):
        """Model options are described in the module docstring and ``DEFAULT_CONFIG``;
        ``kwargs`` are the scroll controller parameters (see ``FollowTrackerBase``)."""
        self.ioi1_weight = ioi1_weight
        self.ioi_width = ioi_width
        self.quarter_seconds = quarter_seconds
        self._build_events(notes, chord_merge)
        self._build_states(duration_sigma)
        n_events = len(self.event_notes)
        self.band = list(range(-band_back, band_forward + 1))
        self.log_a = {d: math.log(TRANSITION_TABLE[d]) if TRANSITION_TABLE[d] > 0 else -math.inf
                      for d in self.band}
        # Uniform skip probability per target event, gamma = gamma_bar / N [N2014, Sec. 3.3].
        self.log_gamma = log_skip - math.log(max(n_events, 1))
        super().__init__(notes, **kwargs)

    def _build_events(self, notes, chord_merge):
        """Group notes into events and tabulate their pitch outputs."""
        event_notes = []
        times = []
        for note in notes:
            if event_notes and note.start_time - times[-1] <= chord_merge:
                event_notes[-1].append(note)
            else:
                event_notes.append([note])
                times.append(note.start_time)
        self.event_notes = event_notes
        self.event_times = np.array(times)
        self.log_pitch = np.array([pitch_log_probabilities([n.pitch.midi_note for n in ev])
                                   for ev in event_notes])

    def _build_states(self, duration_sigma):
        """Lay out the semi-Markov states (i, s) as one flat array, event by event.

        ``s`` runs 1..2 n_i [N2015, Sec. 3.3]; the exit probabilities follow
        from ``d_i(s) = N(s; n_i, duration_sigma)`` by [N2015, Eq. (2)].
        """
        state_event, state_s, log_exit, log_stay = [], [], [], []
        offsets = []
        for i, ev in enumerate(self.event_notes):
            n = len(ev)
            s = np.arange(1, 2 * n + 1)
            d = np.exp(-0.5 * ((s - n) / duration_sigma) ** 2)
            exit_p = d / np.cumsum(d[::-1])[::-1]
            offsets.append(len(state_event))
            state_event.extend([i] * len(s))
            state_s.extend(s)
            with np.errstate(divide='ignore'):
                log_exit.extend(np.log(exit_p))
                log_stay.extend(np.log(1 - exit_p))
        self.offsets = np.array(offsets, dtype=int)
        self.state_event = np.array(state_event, dtype=int)
        self.state_s = np.array(state_s, dtype=int)
        self.log_exit = np.array(log_exit)
        self.log_stay = np.array(log_stay)
        self.max_s = int(self.state_s.max(initial=1))
        # States that continue an event (s > 1); each continues from the state before it.
        self._cont = np.nonzero(self.state_s > 1)[0]

    def reset(self, start_time):
        super().reset(start_time)
        # Event just before the start: the first event at/after start_time with unplayed notes.
        k = int(np.searchsorted(self.event_times, start_time - 1e-6))
        while k < len(self.event_notes) and all(n.played for n in self.event_notes[k]):
            k += 1
        self._start_event = k
        self._log_score = None  # best-path log score per state, None before the first press
        self._press_times = deque(maxlen=self.max_s)  # most recent last
        self._tempo_filter = _SwitchingKalmanTempo(1.0 / self.nominal_tempo, self.quarter_seconds)
        self._event = None  # current estimated event
        self._event_onset = None  # real time the estimate moved to it

    def _process_note(self, pitch, real_time):
        if not self.event_notes:
            return []
        if self._tempo_filter.updates == 0:
            # Tempo not yet measured: follow the Speed setting.
            self._tempo_filter = _SwitchingKalmanTempo(1.0 / self.nominal_tempo, self.quarter_seconds)
        if self._log_score is None:
            score = self._first_press_scores()
        else:
            score = self._viterbi_scores(real_time)
        score = score + self.log_pitch[self.state_event, pitch]
        self._log_score = score - score.max()
        self._press_times.append(real_time)

        event = int(self.state_event[np.argmax(self._log_score)])
        self._update_tempo(event, real_time)
        return self._report(event, pitch, real_time)

    def _first_press_scores(self):
        """Scores for the first press after a reset: a top-level transition out of
        the event before the start position, without timing (see module docstring)."""
        n_events = len(self.event_notes)
        entry = np.full(n_events, self.log_gamma)
        source = self._start_event - 1
        for d in self.band:
            j = source + d
            if 0 <= j < n_events:
                entry[j] = np.logaddexp(entry[j], self.log_a[d])
        score = np.full(len(self.state_event), -np.inf)
        score[self.offsets] = entry
        return score

    def _viterbi_scores(self, real_time):
        """One online Viterbi update over all states [N2014, Eq. (9)], before the
        pitch output, using the ARHSMM transitions [N2015, Eq. (1)] and onset
        outputs [N2015, Eqs. (3)-(8)]."""
        prev = self._log_score
        n_events = len(self.event_notes)
        offsets = self.offsets
        times = self.event_times
        v = self._tempo_filter.mean
        w1, w2 = self.ioi1_weight, 1.0 - self.ioi1_weight

        # IOI2: since the previous note. IOI1: since the first note of the
        # previous event, which on a path through state (i, s) was s notes ago.
        history = np.array(self._press_times)
        dt2 = real_time - history[-1]
        back = np.minimum(self.state_s, len(history))
        dt1 = real_time - history[len(history) - back]

        exiting = prev + self.log_exit
        entry = np.full(n_events, -np.inf)

        # Forward steps within the band: Cauchy around the tempo's prediction
        # [N2015, Eqs. (7), (8); N2015b, Eq. (16) for small skips].
        for d in (d for d in self.band if d > 0 and d < n_events):
            k = offsets[n_events - d]  # states whose event has a target i + d
            src = self.state_event[:k]
            expected = v * (times[src + d] - times[src])
            log_ioi = np.log(w1 * _cauchy_pdf(dt1[:k], expected, self.ioi_width)
                             + w2 * _cauchy_pdf(dt2, expected, self.ioi_width))
            best = np.maximum.reduceat(exiting[:k] + log_ioi, offsets[:n_events - d])
            entry[d:] = np.maximum(entry[d:], best + self.log_a[d])

        # Repeats / re-entering the event within the band: repeat/skip/insertion
        # IOIs [N2015b, Fig. 5(e), Sec. 5.1]; the same for every target.
        log_ioi = np.log(w1 * _skip_ioi_pdf(dt1, LOG_SKIP_IOI_FLOOR_BAND)
                         + w2 * _skip_ioi_pdf(dt2, LOG_SKIP_IOI_FLOOR_BAND))
        best = np.maximum.reduceat(exiting + log_ioi, offsets)
        for d in (d for d in self.band if d <= 0 and -d < n_events):
            entry[:n_events + d] = np.maximum(entry[:n_events + d], best[-d:] + self.log_a[d])

        # Large skips to any event: uniform gamma, recombined into one maximum
        # [N2014, Eq. (12)].
        log_ioi = np.log(w1 * _skip_ioi_pdf(dt1, LOG_SKIP_IOI_FLOOR_FAR)
                         + w2 * _skip_ioi_pdf(dt2, LOG_SKIP_IOI_FLOOR_FAR))
        entry = np.maximum(entry, np.max(exiting + log_ioi) + self.log_gamma)

        score = np.full(len(self.state_event), -np.inf)
        score[offsets] = entry
        # Another note of the same event: (i, s-1) -> (i, s), scored on IOI3.
        c = self._cont
        score[c] = prev[c - 1] + self.log_stay[c - 1] + chord_ioi_log_pdf(dt2)
        return score

    def _update_tempo(self, event, real_time):
        """Feed the tempo filter when the estimate steps to the next event
        [N2015b, Sec. 5.1; conditions as in AT]."""
        if event == self._event:
            return
        if self._event is not None and event == self._event + 1:
            ioi = real_time - self._event_onset
            if ioi > TEMPO_MIN_IOI:
                nu = self.event_times[event] - self.event_times[self._event]
                self._tempo_filter.update(ioi, nu)
        self._event = event
        self._event_onset = real_time

    def _report(self, event, pitch, real_time):
        """Mark the note the press played, if any, and tell the controller where
        the player is; return the notes whose played state changed."""
        note = next((n for n in self.event_notes[event]
                     if n.pitch.midi_note == pitch and not n.played), None)
        changed = []
        if note is not None:
            note.played = True
            changed.append(note)
        song_time = self.event_times[event]
        if song_time < self.player_pos:
            self._retract_player_pos(song_time)
        if note is not None:
            self._record_match(real_time, song_time)
        else:
            # No new note played (e.g. a repeat of notes already marked): the
            # display still follows the estimate.
            self.player_pos = max(self.player_pos, song_time)
            self._correct_head(song_time)
        return changed

    def _measure_tempo(self, real_time, song_time):
        """Report the tempo filter's estimate (clamped to the tempo band)."""
        if self._tempo_filter.updates == 0:
            return
        lo = self.tempo_clamp[0] * self.nominal_tempo
        hi = self.tempo_clamp[1] * self.nominal_tempo
        self.tempo = min(max(1.0 / self._tempo_filter.mean, lo), hi)
        self.tempo_measured = True
