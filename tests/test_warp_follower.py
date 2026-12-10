"""Scenario tests specific to the time-warp Follow Player estimator (warp_follower.py).

The scenarios it shares with the other probabilistic estimators are in
test_score_followers.py.
"""

import pytest

from pianofalls.config import config
from pianofalls.warp_follower import WarpTracker
from test_follow_tracker import make_notes, simulate, Event


def test_rolled_chords_match_in_any_order_without_tempo_spikes():
    """Score chords spread over 40 ms (as in performance MIDI) played as solid
    chords in the opposite order: all notes match, and the tempo estimate
    stays at the player's tempo."""
    pitches = (48, 55, 60, 64, 67)
    specs = [(1.0 + 0.8 * c + 0.01 * k, p) for c in range(8) for k, p in enumerate(pitches)]
    notes = make_notes(specs)
    tempo = 0.7
    presses = [(0.5 + 0.8 * c / tempo + 0.003 * k, p)
               for c in range(8) for k, p in enumerate(reversed(pitches))]
    tracker = WarpTracker(notes, initial_tempo=1.0, buffer=0.0)
    simulate(tracker, presses, duration=presses[-1][0] + 0.05)
    assert all(n.played for n in notes)
    assert tracker.tempo == pytest.approx(tempo, rel=0.1)
    assert tracker.player_pos == pytest.approx(specs[-1][0], abs=0.05)


def test_revision_moves_player_back():
    """Three stray notes that fit a run further on are read as a jump; when the
    following notes show the player never left, the position comes back and
    the marks move with it."""
    pitches = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79]
    specs = [(1.0 + 0.5 * i, p) for i, p in enumerate(pitches)]
    notes = make_notes(specs)
    tracker = WarpTracker(notes, initial_tempo=1.0, buffer=0.0)
    strays = [(2.2, 76), (2.7, 77), (3.2, 79)]
    tracker.feed_notes([Event(p, t) for t, p in specs[:3] + strays])
    assert tracker.player_pos == pytest.approx(specs[11][0])  # jumped
    resumed = [(3.5 + 0.5 * i, pitches[3 + i]) for i in range(4)]
    tracker.feed_notes([Event(p, t) for t, p in resumed])
    assert tracker.player_pos == pytest.approx(specs[6][0])
    assert all(n.played for n in notes[:7])
    assert not any(n.played for n in notes[7:])


def test_from_settings_reads_mode_config():
    notes = make_notes([(1.0, 60), (1.5, 62)])
    settings = {p.key: config[p.key]
                for p in WarpTracker.controller_parameters + WarpTracker.estimator_parameters}
    settings['follow_tempo_clamp'] = config['follow_tempo_clamp']
    settings['warp_order_window'] = 0.4
    tracker = WarpTracker.from_settings(notes, settings, initial_tempo=1.0, buffer=0.0, patience=0.5)
    assert tracker.order_window == 0.4
