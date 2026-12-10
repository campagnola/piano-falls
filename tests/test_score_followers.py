"""Scenario tests for the probabilistic Follow Player estimators (score_followers.py).

Every scenario runs against both decoders, since they share one score model and
should agree on these unambiguous cases. Helpers come from test_follow_tracker.
"""

import pytest

from pianofalls.config import config
from pianofalls.score_followers import HMMTracker, AlignTracker
from pianofalls.warp_follower import WarpTracker
from test_follow_tracker import make_notes, simulate, Event


TRACKERS = [HMMTracker, AlignTracker, WarpTracker]


def scale(n, start=1.0, step=0.5, first_pitch=60):
    """(start_time, midi) specs for an ascending white-key-ish run (distinct pitches)."""
    return [(start + i * step, first_pitch + 2 * i) for i in range(n)]


@pytest.mark.parametrize('cls', TRACKERS)
def test_steady_tempo_tracks_player(cls):
    specs = scale(6)
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    simulate(tracker, events=specs, duration=4.0)
    assert all(n.played for n in notes)
    assert 3.2 < tracker.head < 4.1
    assert 0.8 < tracker.tempo < 1.2


@pytest.mark.parametrize('cls', TRACKERS)
def test_chord_notes_in_any_order(cls):
    notes = make_notes([(1.0, 60), (1.0, 64), (1.0, 67), (1.5, 72)])
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    events = [(1.0, 67), (1.01, 60), (1.02, 64), (1.5, 72)]
    simulate(tracker, events, duration=2.0)
    assert all(n.played for n in notes)


@pytest.mark.parametrize('cls', TRACKERS)
def test_missed_note_recovers_on_next_note(cls):
    """Skipping one note: the very next correct note is matched and moves us on."""
    specs = scale(5)
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    played = [specs[0], specs[2]]  # miss the second note
    simulate(tracker, played, duration=specs[2][0] + 0.05)
    assert notes[2].played and not notes[1].played
    assert tracker.player_pos == pytest.approx(specs[2][0])


@pytest.mark.parametrize('cls', TRACKERS)
def test_wrong_note_matching_future_does_not_jump(cls):
    """A stray note that matches a note 2 s ahead is treated as an extra note."""
    specs = scale(10)
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    stray = specs[7][1]
    events = specs[:3] + [(specs[2][0] + 0.2, stray)] + specs[3:6]
    simulate(tracker, events, duration=specs[5][0] + 0.05)
    assert all(n.played for n in notes[:6])
    assert not notes[7].played
    assert tracker.player_pos == pytest.approx(specs[5][0])


@pytest.mark.parametrize('cls', TRACKERS)
def test_deliberate_skip_relocates_after_a_few_notes(cls):
    specs = scale(12)
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    # Play three notes, then jump ahead three seconds and carry on at tempo.
    jump = [(specs[2][0] + 0.5 + i * 0.5, specs[8 + i][1]) for i in range(4)]
    simulate(tracker, specs[:3] + jump, duration=jump[-1][0] + 0.05)
    assert tracker.player_pos == pytest.approx(specs[11][0])
    assert notes[10].played and notes[11].played
    assert not any(n.played for n in notes[3:8])


@pytest.mark.parametrize('cls', TRACKERS)
def test_pause_then_continue_does_not_jump(cls):
    """After a long hesitation the next note is still matched in place."""
    specs = scale(10)
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    late = [(specs[3][0] + 5.0, specs[3][1]), (specs[3][0] + 5.5, specs[4][1])]
    simulate(tracker, specs[:3] + late, duration=late[-1][0] + 0.05)
    assert all(n.played for n in notes[:5])
    assert tracker.player_pos == pytest.approx(specs[4][0])


@pytest.mark.parametrize('cls', TRACKERS)
def test_repeated_pitch_matches_next_occurrence(cls):
    """Repeated notes are matched one at a time, in order."""
    specs = [(1.0 + 0.5 * i, 60) for i in range(4)]
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0)
    simulate(tracker, specs[:2], duration=specs[1][0] + 0.05)
    assert [n.played for n in notes] == [True, True, False, False]


@pytest.mark.parametrize('cls', TRACKERS)
def test_patience_timeout_moves_estimate_past_abandoned_note(cls):
    """With zero patience the head skips an unplayed note; the estimate follows."""
    specs = scale(6, start=0.0)  # the head starts with the first note, in step with the clock
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0, patience=0.0)
    # Never play the first two notes; start with the third, on time.
    simulate(tracker, [specs[2], specs[3]], duration=specs[3][0] + 0.05)
    assert notes[2].played and notes[3].played
    assert not notes[0].played and not notes[1].played


def test_align_revises_earlier_assignment():
    """A press first read as an extra note is re-assigned once later presses
    show the player had skipped ahead."""
    specs = scale(12)
    notes = make_notes(specs)
    tracker = AlignTracker(notes, initial_tempo=1.0, buffer=0.0)
    jump = [(specs[2][0] + 0.5 + i * 0.5, specs[8 + i][1]) for i in range(4)]
    tracker.feed_notes([Event(m, t) for t, m in specs[:3]])
    tracker.feed_notes([Event(jump[0][1], jump[0][0])])
    assert not notes[8].played  # one far note alone is not trusted
    tracker.feed_notes([Event(m, t) for t, m in jump[1:]])
    assert notes[8].played  # ...but it is claimed once the run confirms it


@pytest.mark.parametrize('cls, prefix', [(HMMTracker, 'hmm'), (AlignTracker, 'align')])
def test_from_settings_reads_mode_config(cls, prefix):
    notes = make_notes(scale(3))
    settings = {p.key: config[p.key] for p in cls.controller_parameters + cls.estimator_parameters}
    settings['follow_tempo_clamp'] = config['follow_tempo_clamp']
    settings[f'{prefix}_p_miss'] = 0.25
    tracker = cls.from_settings(notes, settings, initial_tempo=1.0, buffer=0.0, patience=0.5)
    assert tracker.model.p_miss == 0.25


def test_hmm_withdraws_marks_when_estimate_falls_back():
    """Real fumble (from a Swan Lake recording): the 74/86 dyad is played twice
    too early, and one copy gets matched to the 74/86 at 2.538. When later
    presses show the player is still around 1.7, that mark must be withdrawn;
    otherwise the dyad's real arrival at 2.538 finds it already played and
    the estimate jumps to the next repeat of the passage (4.138)."""
    chords = [
        (-0.105, (59, 64, 67)), (0.037, (73, 76, 79, 85)), (0.323, (59, 64, 67)),
        (0.609, (73, 76, 79, 85)), (0.895, (62, 65, 70, 74, 86)), (1.305, (73, 85)),
        (1.511, (74, 86)), (1.579, (74, 86)), (1.716, (62, 65, 70)), (1.853, (73, 85)),
        (1.99, (62, 65, 70)), (2.264, (74, 86)), (2.538, (30, 42, 74, 86)),
        (2.805, (58, 61, 64)), (3.072, (58, 61, 64)), (3.338, (58, 61, 64)),
        (3.605, (58, 61, 64)), (3.872, (73, 85)), (4.138, (30, 42, 74, 86)),
        (4.405, (58, 61, 64)), (4.672, (58, 61, 64)), (4.938, (58, 61, 64)),
        (5.205, (58, 61, 64)), (5.472, (73, 85)), (5.738, (30, 42, 74, 86)),
    ]
    notes = make_notes([(t, p) for t, pitches in chords for p in pitches])
    presses = [
        (0.05, 62), (0.07, 65), (0.11, 70), (0.17, 74), (0.18, 86), (0.62, 73), (0.62, 85),
        (0.89, 62), (0.89, 70), (0.91, 65), (1.02, 86), (1.02, 74), (1.28, 86), (1.28, 74),
        (1.5, 62), (1.5, 70), (1.51, 65), (1.73, 85), (1.73, 73), (2.2, 74), (2.2, 86),
        (2.57, 30), (2.61, 42), (2.7, 74), (2.7, 86),
    ]
    tracker = HMMTracker(notes, initial_tempo=0.7, buffer=0.0)
    simulate(tracker, presses, duration=presses[-1][0] + 0.05)
    assert tracker.player_pos == pytest.approx(2.538)
    assert all(n.played for n in notes if n.start_time == 2.538)
    assert not any(n.played for n in notes if n.start_time > 2.6)


@pytest.mark.parametrize('cls', TRACKERS)
def test_next_event_reachable_after_long_gap(cls):
    """A held note or rest longer than jump_seconds must not strand the estimate."""
    specs = [(1.0, 60), (1.5, 62), (7.5, 64), (8.0, 65)]
    notes = make_notes(specs)
    tracker = cls(notes, initial_tempo=1.0, buffer=0.0, jump_seconds=4.0)
    simulate(tracker, specs, duration=8.05)
    assert all(n.played for n in notes)
    assert tracker.player_pos == pytest.approx(8.0)
