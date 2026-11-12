"""Scenario tests for the Follow Player tracking algorithm.

FollowTracker is pure (no Qt / MIDI), so we drive it directly with synthetic
note lists and hand-built note-on event streams, simulating the per-tick update
loop that scroller.py runs in real time.
"""

from pianofalls.follow_tracker import FollowTracker, START_LEAD
from pianofalls.song import Note, Pitch


def make_notes(specs):
    """Build a start_time-sorted note list from (start_time, midi_note) specs."""
    notes = [Note(pitch=Pitch(m), start_time=t, duration=0.4) for t, m in specs]
    notes.sort(key=lambda n: (n.start_time, n.pitch.midi_note))
    return notes


class Event:
    """Minimal stand-in for a MidiMessage note-on (pitch + real timestamp)."""
    def __init__(self, note, perf_counter):
        self.note = note
        self.perf_counter = perf_counter


def simulate(tracker, events, duration, dt=0.01):
    """Run the tracker tick-by-tick, injecting events at their scheduled times.

    Returns a list of (time, head) samples covering the whole timeline.
    """
    events = sorted(events)
    samples = []
    t = 0.0
    ei = 0
    while t < duration:
        due = []
        while ei < len(events) and events[ei][0] <= t + 1e-9:
            time, midi = events[ei]
            due.append(Event(note=midi, perf_counter=time))
            ei += 1
        if due:
            tracker.feed_notes(due)
        tracker.update(dt)
        samples.append((t, tracker.head))
        t += dt
    return samples


def head_at(samples, t):
    """Return the head value sampled nearest to time t."""
    return min(samples, key=lambda s: abs(s[0] - t))[1]


def test_no_input_waits_at_first_note():
    """With no key presses the head scrolls to the first note and stops there."""
    notes = make_notes([(2.0, 60)])
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)
    samples = simulate(tracker, events=[], duration=5.0)
    assert 1.9 < tracker.head < 2.05  # eased to a stop at the first note
    assert notes[0].played is False
    assert max(h for _, h in samples) <= 2.01  # never overshoots the gate


def test_steady_tempo_tracks_player():
    """Playing each note on time keeps the head tracking the player at tempo 1."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65), (5.0, 67)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)
    events = [(t, m) for t, m in specs]  # played exactly on time
    simulate(tracker, events, duration=5.5)
    # All notes matched, head has tracked forward to the final note, tempo ~ 1.
    assert all(n.played for n in notes)
    assert 4.6 < tracker.head < 5.6
    assert 0.8 < tracker.tempo < 1.2


def test_isolated_missed_note_stops_at_bottom_then_resumes():
    """A single skipped note parks at the bottom; a late hit resumes without rewind."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64)]
    notes = make_notes(specs)
    buffer = 1.0
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=buffer)
    # Play notes 1 and 2 on time, then note 3 late at t=5.
    events = [(1.0, 60), (2.0, 62), (5.0, 64)]
    samples = simulate(tracker, events, duration=7.0)

    # Before the late hit the head eased to a stop at note3.start + buffer (bottom).
    assert abs(head_at(samples, 4.9) - (3.0 + buffer)) < 0.1
    # Head never rewinds anywhere on the timeline.
    heads = [h for _, h in samples]
    assert all(b >= a - 1e-9 for a, b in zip(heads, heads[1:]))
    # The late note eventually registers and the head moves on past the cap.
    assert notes[-1].played is True
    assert tracker.head > 3.0 + buffer


def test_deliberate_skip_needs_corroboration_then_advances():
    """A skip is not taken on one note; a corroborating run then advances past it.

    A single later note could be a mistake, so it no longer jumps the head. Once a
    consistent run confirms the new position, the skipped note is left behind.
    """
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65), (5.0, 67)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            relocation_scale=2.0, promote_base=1.0, promote_gain=0.0,
                            confidence_decay_tau=100.0)
    note3 = next(n for n in notes if n.pitch.midi_note == 64)
    note4 = next(n for n in notes if n.pitch.midi_note == 65)

    tracker.feed_notes([Event(60, 1.0)])
    tracker.feed_notes([Event(62, 2.0)])
    tracker.feed_notes([Event(65, 3.0)])  # note4 -- one note past the gate; not enough
    assert note4.played is False
    assert tracker.player_pos == 2.0

    tracker.feed_notes([Event(67, 4.0)])  # note5 -- corroborates the relocation
    assert note3.played is False          # skipped, stays unplayed (white)
    assert note4.played is True
    assert tracker.player_pos == 5.0


def test_wrong_note_is_ignored():
    """A press with no nearby matching pitch leaves the head untouched."""
    specs = [(1.0, 60), (2.0, 62)]
    base_events = [(1.0, 60)]
    extra_events = base_events + [(1.5, 99)]  # 99 is not in the score

    notes_a = make_notes(specs)
    tracker_a = FollowTracker(notes_a, initial_tempo=1.0, buffer=0.0)
    samples_a = simulate(tracker_a, base_events, duration=3.0)

    notes_b = make_notes(specs)
    tracker_b = FollowTracker(notes_b, initial_tempo=1.0, buffer=0.0)
    samples_b = simulate(tracker_b, extra_events, duration=3.0)

    # The wrong note matched nothing, so the trajectories are identical.
    assert [h for _, h in samples_a] == [h for _, h in samples_b]
    assert all(not n.played for n in notes_b if n.pitch.midi_note == 62)


def test_partial_chord_is_tolerant():
    """Missing one chord note does not block forever; a continuing run moves on."""
    specs = [(1.0, 60), (1.0, 64), (1.0, 67), (2.0, 72), (3.0, 74)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            relocation_scale=2.0, promote_base=1.0, promote_gain=0.0,
                            confidence_decay_tau=100.0)
    # Play two of the three chord notes, then continue with the next two notes.
    tracker.feed_notes([Event(60, 1.0)])
    tracker.feed_notes([Event(67, 1.05)])
    tracker.feed_notes([Event(72, 2.0)])  # past the missed chord note -- candidate
    tracker.feed_notes([Event(74, 3.0)])  # corroborates -> move on

    missed = next(n for n in notes if n.pitch.midi_note == 64)
    following = next(n for n in notes if n.pitch.midi_note == 72)
    assert missed.played is False  # the un-played chord note stays unplayed
    assert following.played is True
    assert tracker.player_pos >= 2.0  # advanced past the chord rather than stalling


def test_tempo_speeds_up_with_player():
    """An accelerating player drags the estimated tempo up and the head keeps pace."""
    # Notes one song-second apart; player plays them every 0.5 real-seconds (2x).
    specs = [(float(k), 60 + k) for k in range(1, 7)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)
    events = [(0.5 * k, 60 + k) for k in range(1, 7)]  # song time k at real time 0.5k
    simulate(tracker, events, duration=3.5)

    assert all(n.played for n in notes)
    assert 1.5 < tracker.tempo < 2.5  # converged toward the player's 2x tempo
    assert 5.0 < tracker.head < 6.5   # head kept up with the player


def test_repeated_pitch_matches_gate_not_play_line():
    """A repeated pitch is matched to the next expected note, not one near the head.

    Regression for: with a non-zero play line the head leads the player, so a
    repeated pitch must be matched relative to where we think the player is (the
    gate), not relative to the drifted play line -- otherwise playing the first
    note would jump several notes ahead.
    """
    specs = [(1.0, 60), (2.0, 60), (3.0, 60), (4.0, 62)]  # 60 repeats three times
    notes = make_notes(specs)
    buffer = 1.0
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=buffer)
    # Wait (head glides until the first note sits at the bottom, i.e. head -> 2.0),
    # then play pitch 60 exactly once.
    samples = simulate(tracker, [(3.0, 60)], duration=4.0)

    first = notes[0]   # (1.0, 60)
    second = notes[1]  # (2.0, 60)
    assert first.played is True       # matched the gate, the soonest occurrence
    assert second.played is False     # not the repetition sitting near the play line
    # The head must not race ahead: it advances at most to the new gate + buffer.
    assert tracker.head < second.start_time + buffer + 0.1


def test_glides_to_a_stop():
    """The head decelerates through the buffer rather than stopping suddenly.

    Regression for: 'doesn't glide to a stop, it just maintains full speed until
    stopping suddenly.' The glide happens in the buffer zone (play line -> bottom),
    so this uses a non-zero buffer.
    """
    notes = make_notes([(3.0, 60)])
    buffer = 1.0
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=buffer, glide_tau=0.7)
    dt = 0.01
    samples = simulate(tracker, events=[], duration=8.0, dt=dt)
    heads = [h for _, h in samples]

    def speed_near(t):
        i = int(t / dt)
        return heads[i] - heads[i - 1]

    mid_speed = speed_near(2.0)         # approaching the play line: ~ tempo * dt
    near_stop_speed = speed_near(5.0)   # deep in the buffer, nearing the bottom
    assert near_stop_speed < 0.5 * mid_speed  # clearly decelerating
    assert abs(tracker.head - (3.0 + buffer)) < 0.1  # eased to rest at the bottom


def test_patience_high_waits_forever():
    """patience=1 never abandons a missed note (Wait-mode behavior)."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64)]
    notes = make_notes(specs)
    buffer = 1.0
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=buffer, patience=1.0)
    # Play notes 1 and 2 on time; never play note 3.
    samples = simulate(tracker, [(1.0, 60), (2.0, 62)], duration=10.0)

    assert notes[-1].played is False
    # Head holds at the gate note's bottom and never passes it.
    assert max(h for _, h in samples) <= 3.0 + buffer + 0.05
    assert abs(tracker.head - (3.0 + buffer)) < 0.1


def test_patience_zero_holds_tempo():
    """patience=0 skips an overdue note immediately and holds tempo (Tempo-mode)."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0, patience=0.0)
    # Play notes 1 and 2 on time; never play note 3.
    simulate(tracker, [(1.0, 60), (2.0, 62)], duration=6.0)

    assert notes[-1].played is False     # skipped, stays unplayed (white)
    assert tracker.head > 4.5            # kept advancing at tempo past the missed note


def test_patience_mid_waits_then_continues():
    """patience=0.5 waits about T_wait at a missed note, then moves on."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64)]
    notes = make_notes(specs)
    # patience_scale=1.0 -> T_wait = 1.0s at patience 0.5.
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            patience=0.5, patience_scale=1.0)
    samples = simulate(tracker, [(1.0, 60), (2.0, 62)], duration=6.0)

    # Note 3 becomes due ~t=3; the head should still be waiting there at t=3.5...
    assert head_at(samples, 3.5) < 3.1
    # ...and have moved on by t=4.5 (after the ~1s timeout).
    assert head_at(samples, 4.5) > 3.3
    assert notes[-1].played is False     # abandoned note stays unplayed


def test_large_chord_accepts_any_order():
    """Every note of a large chord is accepted regardless of order.

    Regression for: the top note of a 4-note chord (e.g. the opening
    [G3 B3 E4 B4] of Chopin Op.28 No.4) only counted if played last, because
    continuation was measured in note-index span rather than song-time.
    """
    # Opening chord, then a following note. All four chord notes share start 0.
    chord = [(0.0, 55), (0.0, 59), (0.0, 64), (0.0, 71)]  # G3 B3 E4 B4
    notes = make_notes(chord + [(1.0, 60)])
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)

    # Play the chord top-down (worst case for the old index-based window).
    for pitch in (71, 64, 59, 55):
        tracker.feed_notes([Event(pitch, 0.0)])

    for n in notes:
        if n.start_time == 0.0:
            assert n.played is True, f"chord note {n.pitch.midi_note} not counted"


def test_near_future_mistake_does_not_jump():
    """A lone mistake matching a near-future note must not jump the head ahead.

    Regression for: 'random jumps ahead when a mistake happens to look like
    something in the near future.' Previously any match within the continuation
    window was accepted on a single note; now even a near skip needs evidence.
    """
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)  # default knobs
    tracker.feed_notes([Event(60, 1.0)])
    tracker.feed_notes([Event(62, 2.0)])
    assert tracker.player_pos == 2.0

    # One stray press matching note4 (1s ahead) -- a near-future note.
    tracker.feed_notes([Event(65, 2.5)])
    assert tracker.player_pos == 2.0
    assert notes[3].played is False


def test_single_wrong_note_does_not_relocate():
    """A lone wrong note matching a far-ahead pitch must not relocate the estimate.

    Regression for: 'wrong notes are taken as strong evidence that the player is
    in a very different part of the music.'
    """
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65), (5.0, 67), (6.0, 69)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            match_window=8.0, chain_window=1.5,
                            promote_base=1.5, promote_gain=1.0,
                            confidence_decay_tau=100.0, relocation_scale=1000.0)
    tracker.feed_notes([Event(60, 1.0)])
    tracker.feed_notes([Event(62, 2.0)])
    assert tracker.player_pos == 2.0

    # 69 only occurs far ahead (index 5); one stray press must not move us there.
    tracker.feed_notes([Event(69, 2.3)])
    assert tracker.player_pos == 2.0
    assert notes[5].played is False

    # Normal play resumes from where we actually were.
    tracker.feed_notes([Event(64, 3.0)])
    assert notes[2].played is True
    assert tracker.player_pos == 3.0


def test_consistent_run_relocates_when_unsure():
    """When confidence is low, a consistent run in a new region is followed."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65), (5.0, 67), (6.0, 69)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            match_window=8.0, chain_window=1.5,
                            promote_base=1.5, promote_gain=1.0,
                            confidence_decay_tau=100.0, relocation_scale=1000.0)
    # From the start (no confidence yet), play a consistent run at indices 4, 5.
    tracker.feed_notes([Event(67, 1.0)])  # index 4 -- seeds candidate, no jump yet
    assert tracker.player_pos == float('-inf')
    tracker.feed_notes([Event(69, 2.0)])  # index 5 -- corroborates -> promote
    assert tracker.player_pos == 6.0
    assert notes[4].played is True and notes[5].played is True


def test_far_candidate_resisted_by_distance():
    """A couple of notes matching a far region must not relocate the play head.

    Regression for: 'it jumped way too far ahead for a couple of missed notes.'
    The candidate run is identical in both trackers; only the distance discount
    differs, so this isolates the distance weighting.
    """
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65),
             (5.0, 67), (6.0, 69), (7.0, 71)]

    # promote_gain=0 isolates distance: the confidence term is held out, so the
    # only difference between the two trackers is the distance discount.
    def build(relocation_scale):
        notes = make_notes(specs)
        t = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                          match_window=10.0, chain_window=1.5,
                          promote_base=1.5, promote_gain=0.0,
                          confidence_decay_tau=100.0, relocation_scale=relocation_scale)
        t.feed_notes([Event(60, 1.0)])
        t.feed_notes([Event(62, 2.0)])  # primary at index 1 (start 2)
        # 69, 71 are indices 5, 6 (starts 6, 7) -- far beyond the continuation zone.
        t.feed_notes([Event(69, 3.0)])
        t.feed_notes([Event(71, 4.0)])
        return t, notes

    # With distance discounting on, the far 2-note run does not promote.
    tracker, notes = build(relocation_scale=0.5)
    assert tracker.player_pos == 2.0
    assert notes[5].played is False and notes[6].played is False

    # Without the discount (large scale), the identical run relocates -- confirming
    # distance is what blocks it, not the rest of the machinery.
    loose, _ = build(relocation_scale=1000.0)
    assert loose.player_pos == 7.0


def test_confidence_resists_relocation():
    """A confident primary demands much more corroboration before relocating."""
    specs = [(1.0, 60), (2.0, 62), (3.0, 64), (4.0, 65),
             (5.0, 67), (6.0, 69), (7.0, 71)]
    notes = make_notes(specs)
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0,
                            match_window=10.0, chain_window=1.5,
                            promote_base=1.5, promote_gain=1.0,
                            confidence_decay_tau=100.0, relocation_scale=1000.0)
    tracker.feed_notes([Event(60, 1.0)])
    tracker.feed_notes([Event(62, 2.0)])
    tracker.confidence = 5.0  # as if a long correct run had built strong trust

    # The same 2-note far run that relocated above is now rejected (threshold 6.5).
    tracker.feed_notes([Event(69, 3.0)])  # index 5 -- far jump, seeds candidate
    tracker.feed_notes([Event(71, 4.0)])  # index 6 -- corroborates but not enough
    assert tracker.player_pos == 2.0
    assert notes[5].played is False and notes[6].played is False


def test_reset_clears_state():
    """reset re-seeds the head and forgets tempo/match history."""
    notes = make_notes([(1.0, 60), (2.0, 62)])
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.0)
    simulate(tracker, [(1.0, 60)], duration=1.5)
    tracker.reset(0.5)
    assert tracker.head == 1.0 - START_LEAD  # just before the first note after 0.5
    assert tracker.player_pos == float('-inf')
    assert tracker.tempo == tracker.nominal_tempo
    assert tracker.confidence == 0.0
    assert tracker._cand_index is None


def test_restart_time_does_not_pass_the_waited_note():
    """A rebuild restarts at the head while approaching the next note, but just
    before that note once the head has reached it and is waiting."""
    notes = make_notes([(1.0, 60), (2.0, 62)])
    tracker = FollowTracker(notes, initial_tempo=1.0, buffer=0.5, patience=1.0)
    tracker.reset(-2.0)
    assert tracker.head == 1.0 - START_LEAD
    tracker.update(0.2)  # into the buffer, waiting on the first note
    assert tracker.head > 1.0
    assert tracker.restart_time() == 1.0 - START_LEAD
    simulate(tracker, [(0.3, 60)], duration=0.5)
    assert tracker.restart_time() == tracker.head  # approaching the second note
