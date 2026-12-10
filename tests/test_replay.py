"""Recording round trip and offline replay of all Follow modes (no Qt / MIDI needed)."""

import random

from pianofalls.recording import Recorder, load_recording
from pianofalls.replay import ModeRun, reference_alignment, score, main, DEFAULT_MODES
from pianofalls.scroller import follow_mode_settings
from pianofalls.song import Note, Pitch


def make_score():
    """Two-hand texture: a melody note every 0.5 s over a chord every 1 s."""
    notes = []
    for beat in range(24):
        t = 1.0 + 0.5 * beat
        notes.append(Note(pitch=Pitch(72 + (beat * 5) % 12), start_time=t, duration=0.4))
        if beat % 2 == 0:
            for p in (48, 55, 60):
                notes.append(Note(pitch=Pitch(p + (beat // 2) % 3), start_time=t, duration=0.9))
    notes.sort(key=lambda n: (n.start_time, n.pitch.midi_note))
    return notes


def perform(notes, tempo=0.8, seed=0):
    """A flawed performance: slower than written, jittered, with one missed
    note, one wrong note and a long hesitation. Returns [(real_time, pitch)]."""
    rng = random.Random(seed)
    presses = []
    pause = 0.0
    for i, note in enumerate(notes):
        if i == 10:
            continue  # missed
        if i == 30:
            pause = 2.5  # hesitation before this note and everything after it
        t = 0.5 + (note.start_time - notes[0].start_time) / tempo + pause + rng.gauss(0, 0.02)
        presses.append((t, note.pitch.midi_note))
        if i == 20:
            presses.append((t + 0.15, note.pitch.midi_note + 7))  # wrong extra note
    return sorted(presses)


def make_recording(tmp_path):
    notes = make_score()
    settings = {
        'scroll_mode': 'follow', 'speed': 1.0, 'play_line': 0.5, 'patience': 0.7,
        'start_time': 0.0, 'scrolling': True, 'loops': [], 'params': follow_mode_settings(),
    }
    recorder = Recorder('/songs/test song.xml', notes, settings)
    recorder.add('player_notes', perf_counter=recorder.t0, indices=list(range(len(notes))))
    for t, pitch in perform(notes):
        recorder.add('note_on', perf_counter=recorder.t0 + t, note=pitch, velocity=64)
    path = recorder.save(tmp_path)
    return path, notes


def test_recording_round_trip(tmp_path):
    path, notes = make_recording(tmp_path)
    assert path.name.endswith('_test_song.json')
    rec = load_recording(path)
    assert len(rec['notes']) == len(notes)
    times = [e['t'] for e in rec['events']]
    assert times == sorted(times)
    assert sum(e['type'] == 'note_on' for e in rec['events']) == len(notes)  # -1 missed +1 wrong


def test_replay_scores_all_modes(tmp_path):
    path, notes = make_recording(tmp_path)
    rec = load_recording(path)
    params = follow_mode_settings()
    reference = reference_alignment(rec, params)
    matched = [index for index, _ in reference if index is not None]
    assert len(matched) == len(notes) - 1  # everything but the missed note
    for mode in DEFAULT_MODES:
        run = ModeRun(rec, mode, params, {}, True)
        metrics = score(run, reference, tolerance=0.5)
        assert 0.0 <= metrics['mark P'] <= 1.0
    for mode in ('follow_hmm', 'follow_align'):
        metrics = score(ModeRun(rec, mode, params, {}, True), reference, tolerance=0.5)
        assert metrics['mark R'] > 0.95 and metrics['mark P'] > 0.95
        assert metrics['ahead %'] == 0


def test_replay_cli_writes_plot(tmp_path, capsys):
    path, _ = make_recording(tmp_path)
    main([str(path), '--plot', '--set', 'hmm_p_extra=0.05'])
    assert path.with_suffix('.png').exists()
    out = capsys.readouterr().out
    assert 'follow_hmm' in out and 'reference matched' in out
