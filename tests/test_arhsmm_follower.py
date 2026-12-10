"""Scenario and model tests for the ARHSMM Follow Player estimator (arhsmm_follower.py).

The scenarios mirror tests/test_score_followers.py; helpers come from
test_follow_tracker.
"""

import math
import time

import numpy as np
import pytest

from pianofalls.config import config
from pianofalls.arhsmm_follower import (
    ARHSMMTracker, DEFAULT_CONFIG, TRANSITION_TABLE, _SwitchingKalmanTempo, pitch_log_probabilities)
from test_follow_tracker import make_notes, simulate, Event


def scale(n, start=1.0, step=0.5, first_pitch=60):
    """(start_time, midi) specs for an ascending run of minor thirds (distinct pitches).

    Minor thirds rather than whole tones: the pitch model rates a whole-tone
    slip as the most common error (Nakamura et al. 2014, Table 5), so a
    whole-tone scale makes every neighbouring note a plausible wrong note.
    """
    return [(start + i * step, first_pitch + 3 * i) for i in range(n)]


def tracker_for(notes, **kwargs):
    return ARHSMMTracker(notes, **{'initial_tempo': 1.0, 'buffer': 0.0, **kwargs})


# --- model ingredients ------------------------------------------------------

def test_pitch_probabilities_are_normalised():
    for pitches in ([60], [60, 64, 67], [0, 127], [21, 22, 23, 24]):
        assert np.exp(pitch_log_probabilities(pitches)).sum() == pytest.approx(1.0, abs=1e-3)


def test_pitch_error_ordering():
    """Correct > whole tone > semitone > octave > other, per note (Nakamura 2014, Table 5)."""
    logp = pitch_log_probabilities([60])
    assert logp[60] > logp[62] > logp[61] > logp[72] > logp[66]
    assert logp[58] == logp[62] and logp[59] == logp[61] and logp[48] == logp[72]


def test_transition_table_band_is_nearly_normalised():
    assert sum(TRANSITION_TABLE.values()) == pytest.approx(1.0, abs=0.01)


def test_duration_exit_probabilities():
    """d_i(s) = N(s; n_i, 1) on s = 1..2 n_i (Nakamura et al. 2015, Eq. (2))."""
    notes = make_notes([(1.0, 60), (1.0, 64), (1.0, 67), (2.0, 72)])
    tracker = tracker_for(notes)
    chord = tracker.state_event == 0
    assert list(tracker.state_s[chord]) == [1, 2, 3, 4, 5, 6]
    exit_p = np.exp(tracker.log_exit[chord])
    assert exit_p[-1] == pytest.approx(1.0)
    d = np.exp(-0.5 * (np.arange(1, 7) - 3.0) ** 2)
    assert exit_p[2] == pytest.approx(d[2] / d[2:].sum())


def test_tempo_filter_converges_to_steady_tempo():
    f = _SwitchingKalmanTempo(v0=1.0, quarter_seconds=0.5)
    for _ in range(20):
        f.update(0.25, 0.5)  # twice as fast as v0
    assert f.mean == pytest.approx(0.5, rel=0.03)


def test_tempo_filter_shrugs_off_one_pause():
    f = _SwitchingKalmanTempo(v0=1.0, quarter_seconds=0.5)
    for _ in range(10):
        f.update(0.5, 0.5)
    f.update(3.0, 0.5)
    assert f.mean == pytest.approx(1.0, rel=0.1)


# --- following scenarios ----------------------------------------------------

def test_steady_tempo_tracks_player():
    specs = scale(6)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    simulate(tracker, events=specs, duration=4.0)
    assert all(n.played for n in notes)
    assert 3.2 < tracker.head < 4.1
    assert 0.8 < tracker.tempo < 1.2


def test_tempo_follows_faster_player():
    specs = scale(16)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    played = [(1.0 + 0.3 * i, m) for i, (_, m) in enumerate(specs)]
    simulate(tracker, played, duration=played[-1][0] + 0.05)
    assert all(n.played for n in notes)
    assert tracker.tempo == pytest.approx(0.5 / 0.3, rel=0.1)


def test_chord_notes_in_any_order():
    notes = make_notes([(1.0, 60), (1.0, 64), (1.0, 67), (1.5, 72)])
    tracker = tracker_for(notes)
    events = [(1.0, 67), (1.01, 60), (1.02, 64), (1.5, 72)]
    simulate(tracker, events, duration=2.0)
    assert all(n.played for n in notes)


def test_rolled_score_chord_is_one_event():
    """A chord rolled over 30 ms in the score (performance-MIDI scores) is one event."""
    notes = make_notes([(1.0, 48), (1.01, 55), (1.02, 60), (1.03, 64), (1.5, 72)])
    tracker = tracker_for(notes)
    assert len(tracker.event_notes) == 2
    events = [(1.0, 64), (1.0, 48), (1.02, 60), (1.03, 55), (1.5, 72)]
    simulate(tracker, events, duration=2.0)
    assert all(n.played for n in notes)


def test_missed_note_recovers_on_next_note():
    specs = scale(5)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    played = [specs[0], specs[2]]
    simulate(tracker, played, duration=specs[2][0] + 0.05)
    assert notes[2].played and not notes[1].played
    assert tracker.player_pos == pytest.approx(specs[2][0])


def test_wrong_note_matching_future_does_not_jump():
    specs = scale(10)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    stray = specs[7][1]
    events = specs[:3] + [(specs[2][0] + 0.2, stray)] + specs[3:6]
    simulate(tracker, events, duration=specs[5][0] + 0.05)
    assert all(n.played for n in notes[:6])
    assert not notes[7].played
    assert tracker.player_pos == pytest.approx(specs[5][0])


def test_far_skip_relocates_after_a_few_notes():
    """A jump far outside the transition band is found through the uniform skip term."""
    specs = scale(40, step=0.5, first_pitch=10)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    jump = [(specs[2][0] + 0.8 + i * 0.5, specs[30 + i][1]) for i in range(5)]
    simulate(tracker, specs[:3] + jump, duration=jump[-1][0] + 0.05)
    assert tracker.player_pos == pytest.approx(specs[34][0])
    assert notes[33].played and notes[34].played
    assert not any(n.played for n in notes[3:30])


def test_pause_then_continue_does_not_jump():
    specs = scale(10)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    late = [(specs[3][0] + 5.0, specs[3][1]), (specs[3][0] + 5.5, specs[4][1])]
    simulate(tracker, specs[:3] + late, duration=late[-1][0] + 0.05)
    assert all(n.played for n in notes[:5])
    assert tracker.player_pos == pytest.approx(specs[4][0])


def test_repeated_pitch_matches_next_occurrence():
    specs = [(1.0 + 0.5 * i, 60) for i in range(4)]
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    simulate(tracker, specs[:2], duration=specs[1][0] + 0.05)
    assert [n.played for n in notes] == [True, True, False, False]


def test_patience_timeout_then_later_start():
    specs = scale(6)
    notes = make_notes(specs)
    tracker = tracker_for(notes, patience=0.0)
    simulate(tracker, [specs[2], specs[3]], duration=specs[3][0] + 0.05)
    assert notes[2].played and notes[3].played
    assert not notes[0].played and not notes[1].played


def test_next_event_reachable_after_long_gap():
    specs = [(1.0, 60), (1.5, 62), (7.5, 64), (8.0, 65)]
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    simulate(tracker, specs, duration=8.05)
    assert all(n.played for n in notes)
    assert tracker.player_pos == pytest.approx(8.0)


def test_repeat_backward_moves_player_back():
    """Going back two notes moves the controller back; marks are kept."""
    specs = scale(8)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    simulate(tracker, specs[:4], duration=specs[3][0] + 0.05)
    tracker.feed_notes([Event(specs[2][1], specs[3][0] + 0.6)])
    assert tracker.player_pos == pytest.approx(specs[2][0])
    assert notes[3].played
    tracker.feed_notes([Event(specs[2 + i][1], specs[3][0] + 0.6 + 0.5 * i) for i in range(1, 4)])
    # Back to note 2, then on through 3, 4, 5: the estimate resumes past the repeat.
    assert all(n.played for n in notes[:6])
    assert tracker.player_pos == pytest.approx(specs[5][0])


def test_display_follows_estimate_back_into_played_notes():
    """Repeating notes already marked played marks nothing new, but the head
    still comes back to where the model places the player."""
    specs = scale(8)
    notes = make_notes(specs)
    tracker = tracker_for(notes, catchup_tau=0.0)
    simulate(tracker, specs[:4], duration=specs[3][0] + 0.05)
    t = specs[3][0] + 0.6
    tracker.feed_notes([Event(specs[1][1], t), Event(specs[2][1], t + 0.5)])
    tracker.update(0.01)
    assert tracker.player_pos == pytest.approx(specs[2][0])
    assert tracker.head < specs[2][0] + 0.1


def test_reset_restarts_at_seek_position():
    specs = scale(10)
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    tracker.reset(specs[6][0])
    tracker.feed_notes([Event(specs[6][1], 10.0), Event(specs[7][1], 10.5)])
    assert notes[6].played and notes[7].played
    assert tracker.player_pos == pytest.approx(specs[7][0])


def test_from_settings_reads_default_config():
    notes = make_notes(scale(3))
    settings = {p.key: config[p.key] for p in ARHSMMTracker.controller_parameters}
    settings['follow_tempo_clamp'] = config['follow_tempo_clamp']
    settings.update(DEFAULT_CONFIG)
    settings['arhsmm_band_back'] = 3
    tracker = ARHSMMTracker.from_settings(notes, settings, initial_tempo=1.0, buffer=0.0, patience=0.5)
    assert tracker.band == [-3, -2, -1, 0, 1, 2, 3, 4]
    assert {p.key for p in ARHSMMTracker.estimator_parameters} == set(DEFAULT_CONFIG)


def test_press_cost_on_long_score():
    """Every state is updated on every press; that must stay well within real time."""
    rng = np.random.default_rng(0)
    specs = []
    for k in range(1000):  # ~2000 notes: single notes and dyads
        t = 1.0 + 0.25 * k
        specs.append((t, int(rng.integers(40, 80))))
        if k % 2:
            specs.append((t, int(rng.integers(40, 80))))
    notes = make_notes(specs)
    tracker = tracker_for(notes)
    start = time.perf_counter()
    for i, (t, m) in enumerate(specs[:200]):
        tracker.feed_notes([Event(m, t + 0.005 * i)])
    per_press = (time.perf_counter() - start) / 200
    assert per_press < 0.02
