"""The ACCompanion's symbolic HMM score follower, as a Follow Player estimator.

Like score_followers.py, this module is free of Qt / MIDI / Song-loading
dependencies so it can be exercised with synthetic notes (see
tests/test_accompanion_follower.py) and replayed against recordings (replay.py).

``ACCompanionTracker`` reuses the scroll controller in ``FollowTrackerBase``
(head, gate, buffer, patience) and replaces the position estimate and the tempo
estimate with the HMM score follower and Kalman tempo model of the ACCompanion
automatic accompanist.

References
----------
* C. Cancino-Chacon, S. Peter, P. Hu, E. Karystinaios, F. Henkel, F. Foscarin
  and G. Widmer, "The ACCompanion: Combining Reactivity, Robustness, and Musical
  Expressivity in an Automatic Piano Accompanist", Proc. IJCAI 2023,
  arXiv:2304.12939. Section 3.1 ("HMM Follower") describes the follower;
  Technical Appendix A.6 the Kalman tempo model (KT).
* C. Raphael and Y. Gu, "Orchestral Accompaniment for a Reproducing Piano",
  Proc. ICMC 2009 -- the probabilistic follower the ACCompanion's design is
  partially based on (Kalman filter on tempo fed by an HMM on position).
* K. P. Murphy, "Switching Kalman Filters", Technical Report 98-10, Compaq
  Cambridge Research Lab, 1998 (the hybrid HMM / Kalman architecture).
* L. Rabiner and B. Juang, "An Introduction to Hidden Markov Models", IEEE ASSP
  Magazine 3(1):4-16, 1986 (the forward algorithm used for online decoding).
* J. Park, C. Cancino-Chacon, S. Chiruthapudi and J. Nam, "Matchmaker: An
  Open-Source Library for Real-Time Piano Score Following and Systematic
  Evaluation", Proc. ISMIR 2025, arXiv:2510.10087 (a later re-implementation of
  the same follower, ``matchmaker.prob.PitchIOIHMM``).

Ported code
-----------
The model is ported from the ACCompanion source code:

* https://github.com/CPJKU/accompanion, commit
  07e88f1fa34e24f2b5e7aae5a81065b915c199ba (2024-01-19):
  ``accompanion/mtchmkr/score_hmm.py`` (``PitchIOIKHMM``,
  ``PitchIOIObservationModel``, ``gumbel_transition_matrix``,
  ``gumbel_init_dist``, ``compute_ioi_matrix``, ``compute_pitch_profiles``),
  ``accompanion/accompanist/tempo_models.py`` (``KalmanTempoSyncModel``),
  ``accompanion/hmm_accompanion.py`` (``setup_score_follower``: parameter
  values), ``accompanion/config/__init__.py`` (the transition scale) and
  ``accompanion/score_follower/trackers.py`` (``HMMScoreFollower``: only chord
  states report a position). Copyright the ACCompanion authors (CPJKU),
  licensed under the Apache License, Version 2.0
  (http://www.apache.org/licenses/LICENSE-2.0).
* The forward step follows ``forward_algorithm_step`` of python-hiddenmarkov
  (https://github.com/neosatrapahereje/hiddenmarkov, commit
  a893434722f55756a8ad8dad7985ec5a52824504; MIT License, Copyright (c) 2022
  Carlos Eduardo Cancino-Chacon, Silvan Peter), which the ACCompanion uses.
* Matchmaker (https://github.com/pymatchmaker/matchmaker, commit
  1ac6a3eda4d0ff3313796499eef4fb8bfcfee04e, version 0.3.0; Apache License 2.0)
  was read for comparison; only its first-window IOI convention is used (see
  below).

The code was rewritten to fit this app (log-domain pitch likelihoods, a banded
transition matrix, the interface below); the modifications are listed under
"Deviations". No ACCompanion / Matchmaker package is imported.

The model
---------
* **States** (``score_hmm.compute_ioi_matrix``): one state per score onset
  (chord), with an *inserted* state between every two consecutive chords, for
  extra / wrong notes. Even states ``2k`` are chord ``k``; odd state ``2k + 1``
  sits halfway in time between chords ``k`` and ``k + 1``.
* **Transitions** (``score_hmm.gumbel_transition_matrix``): a constant matrix
  whose rows are left-skewed Gumbel densities over the state index, centred on
  the next chord state (``i + 2`` from chord state ``i``, ``i + 1`` from an
  inserted state), with scale ``transition_scale`` (0.5), normalized per row.
  The right tail falls off double-exponentially, the left tail exponentially:
  with scale 0.5, from a chord the next chord gets ~0.72, the inserted state
  in between ~0.23, staying ~0.035, and skipping a whole chord (~1e-22) is
  practically impossible in one step: after a missed note the follower lags
  a note or two before it catches up.
* **Pitch observation** (``score_hmm.compute_pitch_profiles``,
  ``PitchIOIObservationModel.compute_pitch_observation_probability``): each
  state has a 128-bin pitch profile; a chord state adds
  ``[0.02, 0.02, 1, 0.02, 0.02]`` around each of its pitches, every state
  adds 0.01 everywhere, and the profile is normalized to sum to 1 (so an
  inserted state is uniform). An observation is the *set* of pitches pressed
  in one window, as a binary 128-vector, scored as independent Bernoulli
  variables: ``prod_k p_k^x_k (1 - p_k)^(1 - x_k)``. Chords are thus scored as
  a whole; a missing chord note costs ``1 - p``, an extra or wrong note costs
  its small ``p``.
* **IOI observation** (``compute_ioi_observation_probability``): a Gaussian on
  the real time since the previous window, with mean ``beat_period *
  |onset(state) - onset(current_state)|`` (``current_state`` is the previous
  decoded state) and precision ``ioi_precision`` (2, i.e. sigma ~0.71 s).
* **Tempo** (``tempo_models.KalmanTempoSyncModel``; paper Appendix A.6,
  Eqs. 17-23): a scalar Kalman filter on the beat period, updated with the
  performed and score IOIs whenever the decoded state is a chord state
  (``PitchIOIKHMM.__call__``). Its beat period feeds back into the next IOI
  observation -- this is the switching Kalman filter of Section 3.1.
* **Decoding** (``hiddenmarkov.forward_algorithm_step``): one forward-algorithm
  step per window, in linear probabilities, normalized by
  ``max(sum, 1e-6)``; the first window uses the initial distribution
  (``gumbel_init_dist``: left Gumbel at the first state, scale 10) instead of
  a transition. The decoded position is the argmax of the forward variable;
  only chord states report a position (``HMMScoreFollower.__call__``).

Mapping onto this app
---------------------
* A decoded chord state is reported with ``_record_match`` at the chord's
  onset (so player_pos and the head follow it), and the chord notes matching
  the window's pitches are marked played. ``_measure_tempo`` takes the tempo
  from the Kalman filter (``1 / beat_period``) instead of the base EMA.
* The ACCompanion has no counterpart of the patience timeout (its
  ``HMMScoreFollower.update_position`` is a no-op), so abandoning a gate note
  leaves the HMM untouched.

Deviations
----------
* **Units.** Score onsets here are song-seconds, not beats: the model treats one
  song-second as one beat, so ``beat_period`` is real seconds per song-second
  (``1 / tempo``). The published Kalman variances are used unchanged in these
  units.
* **Chords.** The ACCompanion's states are the unique notated onsets. Our
  scores can be performance MIDI files, whose chord notes are spread over a
  few milliseconds, so onsets within ``chord_merge`` of the chord's first onset
  form one chord (state time: its first onset).
* **Windows.** The ACCompanion polls MIDI into fixed, non-overlapping 10 ms
  windows (paper Section 3.1) and runs one step per non-empty window. Here a
  window opens at a press and collects the presses within ``window`` seconds
  of it. So that each press is answered immediately, the window's step is run
  at its first press and *re-run* (from the state before the window) when
  another press joins it; the final result is the same as one step over the
  complete window.
* **First window.** Its IOI observation is 0 relative to the start state (as in
  Matchmaker's ``PitchIOIHMM.step``); the ACCompanion would use the time since
  its MIDI processor was created, which has no meaning here.
* **Starting point.** After ``reset(start_time)`` the initial distribution starts
  at the first chord at or after ``start_time`` (the ACCompanion always starts
  at the beginning of the piece); states before it get no initial probability.
* **Marking notes.** The ACCompanion's NoteTracker matches each press to the
  earliest unmatched score note of that pitch within +/-2 beats. That can
  attach a press to an earlier missed note and leave the note actually played
  unplayed -- which here would stall the head at it -- so only the notes of the
  decoded chord are marked.
* **Display tempo.** The Kalman beat period is used unclamped inside the model;
  the tempo handed to the scroll controller is clamped to ``tempo_clamp``
  like the base EMA (the KT model has no bounds of its own).
* **Numerics.** Pitch likelihoods are computed as sums of logs (the same
  product), and the transition matrix is stored as a band: entries below
  ``BAND_CUTOFF`` times their row's largest entry are dropped, which leaves
  the forward step unchanged to well below float64 resolution.
"""

import copy

import numpy as np
from scipy import sparse
from scipy.stats import gumbel_l

from .follow_tracker import FollowTrackerBase, TrackerParam


# Pitch profile added around each chord pitch, and the floor added to every
# bin (score_hmm.compute_pitch_profiles defaults).
PITCH_PROFILE = np.array([0.02, 0.02, 1.0, 0.02, 0.02])
PITCH_EPS = 0.01
# Scale of the initial distribution, in states (score_hmm.gumbel_init_dist).
INIT_SCALE = 10.0
# Kalman tempo model transition parameter (KalmanTempoSyncModel.trans_par;
# alpha_K / gamma_K in paper Eqs. 17-18).
KALMAN_TRANS_PAR = 1.0
# Forward-variable normalization floor (hiddenmarkov.forward_algorithm_step).
FORWARD_NORM_FLOOR = 1e-6
# Transition entries smaller than this fraction of their row's largest entry are
# dropped from the banded matrix (numerically irrelevant; see "Deviations").
BAND_CUTOFF = 1e-40

DEFAULT_CONFIG = {
    # Seconds; presses this close to a window's first press are one observation
    # (paper Section 3.1: 10 ms windows).
    "accomp_window": 0.01,
    # Seconds; score onsets this close to a chord's first onset are one chord
    # (not in the ACCompanion, whose scores have exact chords).
    "accomp_chord_merge": 0.05,
    # Gumbel transition scale, in states (ACCompanion CONFIG
    # "gumbel_transition_matrix_scale").
    "accomp_transition_scale": 0.5,
    # Precision (1 / s^2) of the IOI Gaussian (hmm_accompanion.setup_score_follower).
    "accomp_ioi_precision": 2.0,
    # Kalman tempo model (KalmanTempoSyncModel defaults, "values from old
    # ACCompanion"): beat-period transition variance, IOI observation variance
    # (s^2) and initial beat-period variance.
    "accomp_trans_var": 0.03,
    "accomp_obs_var": 0.0213,
    "accomp_init_var": 1.0,
}


def gumbel_transition_matrix(n_states, scale):
    """Banded version of ``score_hmm.gumbel_transition_matrix`` (with inserted
    states, ``mp_trans_state=1``), as a sparse ``[from, to]`` matrix.

    Rows from chord states (even) centre on ``i + 2``, rows from inserted states
    (odd) on ``i + 1``; each row is normalized over all ``n_states`` targets.
    """
    offsets = np.arange(-(n_states - 1), n_states)
    rows, cols, vals = [], [], []
    for parity, loc in ((0, 2), (1, 1)):
        with np.errstate(over='ignore'):  # far right tail: exp(exp(z)) overflows to a density of 0
            kernel = gumbel_l.pdf(offsets, loc=loc, scale=scale)
        band = kernel >= BAND_CUTOFF * kernel.max()
        d, k = offsets[band], kernel[band]
        src = np.arange(parity, n_states, 2)
        r = np.repeat(src, len(d))
        c = r + np.tile(d, len(src))
        v = np.tile(k, len(src))
        valid = (c >= 0) & (c < n_states)
        rows.append(r[valid])
        cols.append(c[valid])
        vals.append(v[valid])
    rows, cols, vals = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)
    vals = vals / np.bincount(rows, weights=vals, minlength=n_states)[rows]
    return sparse.csr_matrix((vals, (rows, cols)), shape=(n_states, n_states))


def gumbel_init_dist(n_states, first):
    """``score_hmm.gumbel_init_dist`` with its location moved to state ``first``
    (states before it get zero)."""
    scale = INIT_SCALE if INIT_SCALE < n_states else n_states / 10
    x = np.arange(n_states) - first
    return np.where(x >= 0, gumbel_l.pdf(x, loc=0, scale=scale), 0.0)


def compute_pitch_profiles(chord_pitches):
    """``score_hmm.compute_pitch_profiles`` with inserted states and the full
    128-pitch range: one normalized 128-bin profile per state."""
    n_states = 2 * len(chord_pitches) - 1
    profiles = np.zeros((n_states, 128))
    centre = int(PITCH_PROFILE.argmax())
    for k, chord in enumerate(chord_pitches):
        for pitch in chord:
            bins = pitch - centre + np.arange(len(PITCH_PROFILE))
            inside = (bins >= 0) & (bins < 128)
            profiles[2 * k, bins[inside]] += PITCH_PROFILE[inside]
    profiles += PITCH_EPS
    profiles /= profiles.sum(1, keepdims=True)
    return profiles


class KalmanTempoModel:
    """Port of ``tempo_models.KalmanTempoSyncModel`` (paper Appendix A.6).

    The hidden variable is the beat period (real seconds per score unit); each
    update observes the performed IOI against the score IOI since the previous
    update.
    """

    def __init__(self, init_beat_period, trans_var, obs_var, init_var):
        self.beat_period = init_beat_period
        self.trans_var = trans_var
        self.obs_var = obs_var
        self.var_est = init_var
        self.prev_perf_onset = None
        self.prev_score_onset = None
        self.counter = 0

    def update_beat_period(self, performed_onset, score_onset):
        """One predict-update cycle (Eqs. 17-21)."""
        if self.counter == 0:
            score_ioi = 0.0
            performed_ioi = 0.0
        else:
            performed_ioi = abs(performed_onset - self.prev_perf_onset)
            score_ioi = abs(score_onset - self.prev_score_onset)
        self.prev_score_onset = score_onset
        self.prev_perf_onset = performed_onset
        # Prediction (Eqs. 17-18).
        period_pred = self.beat_period * KALMAN_TRANS_PAR
        var_pred = KALMAN_TRANS_PAR ** 2 * self.var_est + self.trans_var
        # Innovation and gain (Eqs. 19-20).
        err = performed_ioi - score_ioi * period_pred
        gain = var_pred * score_ioi / (score_ioi ** 2 * var_pred + self.obs_var)
        # Update (Eqs. 21-22).
        self.beat_period = period_pred + gain * err
        self.var_est = (1 - gain * score_ioi) * var_pred
        self.counter += 1


class ACCompanionTracker(FollowTrackerBase):
    """The ACCompanion's HMM + Kalman tempo score follower; see module docstring."""

    estimator_parameters = [
        TrackerParam('window', 'accomp_window', 'Window (s)', 0.0, 0.2, 0.005, decimals=3,
                     tooltip='Presses this close to the first press of a window are one observation.'),
        TrackerParam('chord_merge', 'accomp_chord_merge', 'Chord merge (s)', 0.0, 0.5, 0.01, decimals=3,
                     tooltip='Score onsets this close to a chord\'s first onset are one chord.'),
        TrackerParam('transition_scale', 'accomp_transition_scale', 'Transition scale', 0.05, 5.0, 0.05,
                     tooltip='Spread of the Gumbel transition distribution, in states.'),
        TrackerParam('ioi_precision', 'accomp_ioi_precision', 'IOI precision', 0.01, 100.0, 0.5,
                     tooltip='Precision (1/s^2) of the inter-onset-interval Gaussian.'),
        TrackerParam('trans_var', 'accomp_trans_var', 'Tempo transition var', 0.0, 1.0, 0.005, decimals=4,
                     tooltip='Kalman tempo model: variance of beat-period changes per update.'),
        TrackerParam('obs_var', 'accomp_obs_var', 'Tempo observation var', 0.0001, 1.0, 0.005, decimals=4,
                     tooltip='Kalman tempo model: variance (s^2) of observed inter-onset intervals.'),
        TrackerParam('init_var', 'accomp_init_var', 'Tempo initial var', 0.0, 10.0, 0.1,
                     tooltip='Kalman tempo model: initial beat-period variance.'),
    ]

    def __init__(self, notes, *, window=0.01, chord_merge=0.05, transition_scale=0.5,
                 ioi_precision=2.0, trans_var=0.03, obs_var=0.0213, init_var=1.0, **kwargs):
        """Model options are described in the module docstring and
        ``DEFAULT_CONFIG``; ``kwargs`` are the scroll controller parameters (see
        ``FollowTrackerBase``)."""
        self.window = window
        self.ioi_precision = ioi_precision
        self.ioi_norm = np.sqrt(0.5 * ioi_precision / np.pi)
        self.trans_var = trans_var
        self.obs_var = obs_var
        self.init_var = init_var

        # Chords: notes whose onsets are within chord_merge of the chord's first.
        chords = []
        for note in notes:
            if chords and note.start_time - chords[-1][0].start_time <= chord_merge:
                chords[-1].append(note)
            else:
                chords.append([note])
        self.chords = chords
        onsets = np.array([c[0].start_time for c in chords])
        # State onsets: chords at even indices, midpoints at odd ones
        # (score_hmm.compute_ioi_matrix).
        self.state_onsets = np.insert(onsets, np.arange(1, len(onsets)),
                                      onsets[:-1] + 0.5 * np.diff(onsets))
        # With no player notes there is no model, and presses are ignored.
        if chords:
            n_states = len(self.state_onsets)
            self.transitions_t = gumbel_transition_matrix(n_states, transition_scale).T.tocsr()
            # Bernoulli pitch likelihood as logs: sum of log(1 - p) over all bins,
            # plus log(p / (1 - p)) for each observed bin.
            profiles = compute_pitch_profiles([[n.pitch.midi_note for n in c] for c in chords])
            self._log_absent = np.log1p(-profiles).sum(1)
            self._log_odds = np.log(profiles) - np.log1p(-profiles)
        super().__init__(notes, **kwargs)

    def reset(self, start_time):
        super().reset(start_time)
        first = 2 * int(np.searchsorted(self.state_onsets[::2], start_time - 1e-6))
        first = min(first, len(self.state_onsets) - 1)
        self._init = gumbel_init_dist(len(self.state_onsets), first)
        self._forward = None
        self._current_state = first
        self._prev_time = None
        self._kalman = KalmanTempoModel(1.0 / self.nominal_tempo, self.trans_var,
                                        self.obs_var, self.init_var)
        # The open window: its first press time, its pitches, the notes it
        # marked played, and the model state from before it (to re-run it).
        self._window_time = None
        self._window_pitches = []
        self._window_marked = []
        self._before_window = None

    def set_nominal_tempo(self, tempo):
        super().set_nominal_tempo(tempo)
        # Until the player has been observed, the Speed control sets the
        # Kalman model's initial beat period (ACCompanion: init_bpm).
        if self._kalman.counter == 0:
            self._kalman.beat_period = 1.0 / tempo

    def _process_note(self, pitch, real_time):
        if not self.chords:
            return []
        changed = []
        if self._window_time is not None and real_time - self._window_time <= self.window:
            # Another press of the open window: re-run its step with all its pitches.
            self._forward, self._current_state, self._prev_time, kalman = self._before_window
            self._kalman = copy.copy(kalman)
            for note in self._window_marked:
                note.played = False
                changed.append(note)
            self._window_marked = []
        else:
            self._before_window = (self._forward, self._current_state, self._prev_time,
                                   copy.copy(self._kalman))
            self._window_time = real_time
            self._window_pitches = []
            self._window_marked = []
        self._window_pitches.append(pitch)

        state = self._forward_step(np.unique(self._window_pitches), self._window_time)

        # Only chord states report a position (trackers.HMMScoreFollower).
        if state % 2 == 0:
            # Kalman update on reaching a chord state (score_hmm.PitchIOIKHMM.__call__).
            self._kalman.update_beat_period(self._window_time, self.state_onsets[state])
            for p in self._window_pitches:
                note = next((n for n in self.chords[state // 2]
                             if n.pitch.midi_note == p and not n.played), None)
                if note is not None:
                    note.played = True
                    self._window_marked.append(note)
            self._record_match(real_time, self.state_onsets[state])
        # A note un-marked and re-marked by a re-run is reported once, as it ends up.
        changed = list({id(n): n for n in changed + self._window_marked}.values())
        return changed

    def _forward_step(self, pitches, time):
        """One forward-algorithm step for a window of ``pitches`` at ``time``;
        returns the decoded (most probable) state.

        Follows ``hiddenmarkov.forward_algorithm_step`` with the observation model
        of ``score_hmm.PitchIOIObservationModel``.
        """
        ioi_obs = 0.0 if self._prev_time is None else time - self._prev_time
        self._prev_time = time
        if self._forward is None:
            prediction = self._init
        else:
            prediction = self.transitions_t @ self._forward
        pitch_prob = np.exp(self._log_absent + self._log_odds[:, pitches].sum(1))
        expected = self._kalman.beat_period * np.abs(self.state_onsets - self.state_onsets[self._current_state])
        ioi_prob = self.ioi_norm * np.exp(-0.5 * (expected - ioi_obs) ** 2 * self.ioi_precision)
        forward = pitch_prob * ioi_prob * prediction
        self._forward = forward / max(forward.sum(), FORWARD_NORM_FLOOR)
        self._current_state = int(np.argmax(self._forward))
        return self._current_state

    def _measure_tempo(self, real_time, song_time):
        # Tempo comes from the Kalman model, clamped for display like the base EMA.
        if self._kalman.counter < 2:
            return
        lo = self.tempo_clamp[0] * self.nominal_tempo
        hi = self.tempo_clamp[1] * self.nominal_tempo
        self.tempo = min(max(1.0 / self._kalman.beat_period, lo), hi)
        self.tempo_measured = True
