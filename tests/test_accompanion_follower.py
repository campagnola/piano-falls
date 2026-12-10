"""Tests for the ACCompanion HMM score follower (accompanion_follower.py).

The model checks compare the ported pieces with literal transcriptions of the
ACCompanion formulas; the scenarios reuse the helpers of test_follow_tracker and
test_score_followers.
"""

import numpy as np
import pytest
from scipy.stats import gumbel_l

from pianofalls.accompanion_follower import (
    ACCompanionTracker, DEFAULT_CONFIG, KalmanTempoModel, compute_pitch_profiles,
    gumbel_transition_matrix)
from test_follow_tracker import make_notes, simulate, Event
from test_score_followers import scale


def tracker(specs, **kwargs):
    """Notes for ``specs`` and an ACCompanionTracker on them (tempo 1, no buffer)."""
    notes = make_notes(specs)
    return notes, ACCompanionTracker(notes, initial_tempo=1.0, buffer=0.0, **kwargs)


# --- the ported model ----------------------------------------------------

@pytest.mark.parametrize('n_states, scale_', [(41, 0.5), (41, 1.0), (7, 0.5)])
def test_transition_matrix_matches_dense_original(n_states, scale_):
    """The banded matrix equals score_hmm.gumbel_transition_matrix (inserted states)."""
    dense = np.zeros((n_states, n_states))
    for i in range(n_states):
        loc = i + 2 if i % 2 == 0 else i + 1
        dense[i] = gumbel_l.pdf(np.arange(n_states), loc=loc, scale=scale_)
    dense /= dense.sum(1, keepdims=True)
    banded = gumbel_transition_matrix(n_states, scale_).toarray()
    np.testing.assert_allclose(banded, dense, rtol=1e-12, atol=1e-35)


def test_pitch_profiles():
    """Chord states: profile around each pitch plus eps, normalized; inserted states uniform."""
    profiles = compute_pitch_profiles([[60], [60, 64]])
    assert profiles.shape == (3, 128)
    total = 1.08 + 128 * 0.01
    assert profiles[0, 60] == pytest.approx(1.01 / total)
    assert profiles[0, 58] == pytest.approx(0.03 / total)
    assert profiles[0, 30] == pytest.approx(0.01 / total)
    np.testing.assert_allclose(profiles[1], 1 / 128)
    assert profiles[2, 62] == pytest.approx(0.05 / (2 * 1.08 + 1.28))


def test_kalman_update_follows_equations():
    """One predict-update cycle of KalmanTempoSyncModel (paper Eqs. 17-21)."""
    k = KalmanTempoModel(0.5, trans_var=0.03, obs_var=0.0213, init_var=1.0)
    k.update_beat_period(10.0, 4.0)  # first update: no IOI, only the variance grows
    assert k.beat_period == 0.5 and k.var_est == pytest.approx(1.03)
    k.update_beat_period(11.2, 6.0)  # performed IOI 1.2 s over 2 score units
    var_pred = 1.03 + 0.03
    gain = var_pred * 2 / (4 * var_pred + 0.0213)
    assert k.beat_period == pytest.approx(0.5 + gain * (1.2 - 2 * 0.5))
    assert k.var_est == pytest.approx((1 - 2 * gain) * var_pred)


def test_window_rerun_equals_one_step_over_the_window():
    """Presses joining a window re-run its step: same result as one observation of all of them."""
    specs = [(1.0, 60), (1.0, 64), (1.0, 67), (1.5, 72)]
    notes, a = tracker(specs)
    a.feed_notes([Event(67, 1.0), Event(60, 1.004), Event(64, 1.008)])
    _, b = tracker(specs)
    b._forward_step(np.array([60, 64, 67]), 1.0)
    np.testing.assert_allclose(a._forward, b._forward)
    assert all(n.played for n in notes[:3])


# --- scenarios -----------------------------------------------------------

def test_steady_tempo_tracks_player():
    specs = scale(6)
    notes, tr = tracker(specs)
    simulate(tr, events=specs, duration=4.0)
    assert all(n.played for n in notes)
    assert 3.2 < tr.head < 4.1
    assert 0.8 < tr.tempo < 1.2


def test_tempo_comes_from_kalman_model():
    """Playing at half speed: the Kalman beat period, and so the tempo, follows."""
    specs = scale(12)
    notes, tr = tracker(specs)
    played = [(1.0 + 2 * (t - 1.0), m) for t, m in specs]
    simulate(tr, played, duration=played[-1][0] + 0.05)
    assert all(n.played for n in notes)
    assert tr.tempo == pytest.approx(1.0 / tr._kalman.beat_period)
    assert 0.4 < tr.tempo < 0.65


def test_chord_notes_in_any_order():
    notes, tr = tracker([(1.0, 60), (1.0, 64), (1.0, 67), (1.5, 72)])
    simulate(tr, [(1.0, 67), (1.01, 60), (1.02, 64), (1.5, 72)], duration=2.0)
    assert all(n.played for n in notes)


def test_skipped_note_followed_after_two_notes():
    """The Gumbel transitions make skipping a chord nearly impossible in one
    step, so after a missed note the follower lags one note, then catches up."""
    specs = scale(10)
    notes, tr = tracker(specs)
    played = [specs[0], specs[1]] + specs[3:6]
    simulate(tr, played, duration=specs[5][0] + 0.05)
    assert tr.player_pos == pytest.approx(specs[5][0])
    assert notes[5].played and not notes[2].played


def test_wrong_note_matching_future_does_not_jump():
    specs = scale(10)
    notes, tr = tracker(specs)
    events = specs[:3] + [(specs[2][0] + 0.2, specs[7][1])] + specs[3:6]
    simulate(tr, events, duration=specs[5][0] + 0.05)
    assert all(n.played for n in notes[:6])
    assert not notes[7].played
    assert tr.player_pos == pytest.approx(specs[5][0])


def test_pause_then_continue_does_not_jump():
    specs = scale(10)
    notes, tr = tracker(specs)
    late = [(specs[3][0] + 5.0, specs[3][1]), (specs[3][0] + 5.5, specs[4][1])]
    simulate(tr, specs[:3] + late, duration=late[-1][0] + 0.05)
    assert all(n.played for n in notes[:5])
    assert tr.player_pos == pytest.approx(specs[4][0])


def test_repeated_pitch_matches_next_occurrence():
    specs = [(1.0 + 0.5 * i, 60) for i in range(4)]
    notes, tr = tracker(specs)
    simulate(tr, specs[:2], duration=specs[1][0] + 0.05)
    assert [n.played for n in notes] == [True, True, False, False]


def test_reset_starts_at_start_time():
    specs = scale(10)
    notes, tr = tracker(specs)
    for n in notes[:5]:
        n.played = True
    tr.reset(specs[5][0])
    tr.feed_notes([Event(specs[5][1], 0.0)])
    assert notes[5].played
    assert tr.player_pos == pytest.approx(specs[5][0])


def test_no_notes_ignores_presses():
    tr = ACCompanionTracker([], initial_tempo=1.0)
    assert tr.feed_notes([Event(60, 1.0)]) == []


def test_from_settings_reads_default_config():
    notes = make_notes(scale(3))
    settings = {p.key: 0.3 for p in ACCompanionTracker.controller_parameters}
    settings.update(DEFAULT_CONFIG)
    settings['follow_tempo_clamp'] = (0.25, 4.0)
    settings['accomp_ioi_precision'] = 1.0
    tr = ACCompanionTracker.from_settings(notes, settings, initial_tempo=1.0, buffer=0.0, patience=0.5)
    assert tr.ioi_precision == 1.0
    assert {p.key for p in ACCompanionTracker.estimator_parameters} == set(DEFAULT_CONFIG)
