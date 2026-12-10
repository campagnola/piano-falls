"""Replay recorded sessions through the Follow Player trackers and compare them.

Usage::

    python -m pianofalls.replay RECORDING.json [RECORDING.json ...]
        [--modes follow,follow_hmm,follow_align]
        [--params recorded|current] [--set KEY=VALUE ...]
        [--plot] [--show]

Each recording (see recording.py) is replayed tick by tick through every
requested mode's tracker, reproducing what the app does: key presses, seeks,
track-mode, speed, play-line and patience changes, pauses and active loops
(applied to each replayed head, since its timing differs from the live one).
The replay is open-loop: the recorded player was reacting to the live display,
not to the replayed one.

Parameters come from the recording (``--params recorded``, the default; edits
made with the Params dialog during the session are replayed too) or from the
current config (``--params current``); ``--set`` overrides individual config
keys either way, e.g. ``--set hmm_p_extra=0.05``.

Scoring needs to know what the player was actually doing. With no hand-made
annotation, the reference is an offline best alignment of the whole session
(``reference_alignment``): it uses the same score model as the Align mode but
sees every press, before and after, so it is far more reliable than any online
estimate. Expect it to favour the probabilistic modes a little, and check the
plot (black dots) where results look surprising.

Metrics, over presses the reference matched to a score note:

* ``pos med``: median |player_pos - reference position| right after the press
* ``ahead`` / ``behind``: % of those presses where player_pos was more than
  ``--tolerance`` song-seconds ahead of / behind the reference
* ``head med`` / ``head>1s``: median |head - reference position| at the moment of
  the press, and % beyond 1 s: how far the display was from where the player was
* ``mark P`` / ``mark R``: precision / recall of the notes the tracker marked
  played against the notes the reference says were played
"""

import argparse
import pathlib

import numpy as np

from .config import config
from .recording import load_recording
from .scroller import SCROLL_MODES, follow_mode_settings
from .score_followers import ScoreModel, viterbi_align
from .song import Note, Pitch


TICK = 0.005  # simulation step, seconds
SETTLE = 2.0  # seconds simulated after the last recorded event
DEFAULT_MODES = ['follow', 'follow_hmm', 'follow_align', 'follow_warp', 'follow_accomp', 'follow_arhsmm']
# Settings for the reference alignment's score model (see reference_alignment).
REFERENCE_PREFIX = 'align'


class Press:
    """A recorded note-on, in the shape trackers expect (``.note``, ``.perf_counter``)."""
    def __init__(self, note, perf_counter):
        self.note = note
        self.perf_counter = perf_counter

    # viterbi_align's names for the same fields
    @property
    def pitch(self):
        return self.note

    @property
    def time(self):
        return self.perf_counter


def build_notes(rec):
    """Fresh Note objects for the recording's score snapshot (``Song.notes`` order)."""
    return [Note(pitch=Pitch(midi), start_time=start, duration=duration)
            for start, midi, duration, _ in rec['notes']]


def initial_player_indices(rec):
    return next(e['indices'] for e in rec['events'] if e['type'] == 'player_notes')


class ModeRun:
    """Replays one recording through one mode's tracker; the results are attributes.

    * ``trace``: (t, head, player_pos) per tick
    * ``presses``: (t, pitch, head before the press, player_pos after it)
    * ``marked``: indices of the notes the tracker left marked played
    """

    def __init__(self, rec, mode, params, overrides, replay_param_changes):
        """``params`` maps config keys to values; ``overrides`` always take
        precedence, even over Params-dialog edits replayed when
        ``replay_param_changes`` is set."""
        self.rec = rec
        self.mode = mode
        self.params = {**params, **overrides}
        self.overrides = overrides
        self.replay_param_changes = replay_param_changes
        self.tracker_class = SCROLL_MODES[mode].tracker_class
        self.notes = build_notes(rec)
        self.start_times = np.array([n.start_time for n in self.notes])
        self.note_index = {id(n): i for i, n in enumerate(self.notes)}

        settings = rec['settings']
        self.speed = settings['speed']
        self.play_line = settings['play_line']
        self.zoom = settings.get('zoom', 1.0)  # absent from recordings made before zoom was recorded
        self.patience = settings['patience']
        self.scrolling = settings['scrolling']
        self.loops = settings['loops']
        self.player_indices = set(initial_player_indices(rec))
        self.marked = set()
        self.trace = []
        self.presses = []
        self._build(settings['start_time'])
        self._run()

    def _reset_played(self, target_time):
        """Same rule as ScrollMode.reset_future_notes_played."""
        first = int(np.searchsorted(self.start_times, target_time))
        for i, note in enumerate(self.notes):
            note.played = i < first or i not in self.player_indices
        self.marked = {i for i in self.marked if i < first}

    def _build(self, target_time):
        """(Re)create the tracker at ``target_time``, as FollowScrollMode does."""
        self._reset_played(target_time)
        player_notes = [n for i, n in enumerate(self.notes) if i in self.player_indices]
        self.tracker = self.tracker_class.from_settings(
            player_notes, self.params,
            initial_tempo=self.speed, buffer=self.play_line / self.zoom, patience=self.patience)
        self.tracker.reset(target_time)

    def _seek(self, time):
        self._reset_played(time)
        self.tracker.reset(time)

    def _handle(self, event, pending):
        kind = event['type']
        if kind == 'note_on':
            pending.append(Press(event['note'], event['t']))
        elif kind == 'seek':
            self._seek(event['time'])
        elif kind == 'speed':
            self.speed = event['speed']
        elif kind == 'play_line':
            self.play_line = event['seconds']
            self.tracker.set_buffer(self.play_line / self.zoom)
        elif kind == 'zoom':
            self.zoom = event['zoom']
            self.tracker.set_buffer(self.play_line / self.zoom)
        elif kind == 'patience':
            self.patience = event['patience']
            self.tracker.set_patience(self.patience)
        elif kind == 'scrolling':
            self.scrolling = event['on']
        elif kind == 'loops':
            self.loops = event['loops']
        elif kind == 'player_notes':
            self.player_indices = set(event['indices'])
            self._build(self.tracker.restart_time())
        elif kind == 'params' and self.replay_param_changes:
            self.params = {**self.params, **event['params'], **self.overrides}
            self._build(self.tracker.restart_time())
        # 'head', 'loop_wrap', 'note_off' and 'mode' describe the live session only.

    def _run(self):
        events = self.rec['events']
        end = (events[-1]['t'] if events else 0.0) + SETTLE
        pending = []
        # The first event is the initial ``player_notes``, already built in __init__.
        ei = 1
        t = 0.0
        while t < end:
            while ei < len(events) and events[ei]['t'] <= t:
                self._handle(events[ei], pending)
                ei += 1
            tracker = self.tracker
            if self.scrolling:
                for press in pending:
                    head_before = tracker.head
                    for note in tracker.feed_notes([press]):
                        index = self.note_index[id(note)]
                        if note.played:
                            self.marked.add(index)
                        else:
                            self.marked.discard(index)
                    self.presses.append((press.perf_counter, press.note, head_before, tracker.player_pos))
                pending = []
                tracker.set_nominal_tempo(self.speed)
                prev = tracker.head
                new = tracker.update(TICK)
                for loop in self.loops:
                    if prev < loop['end'] <= new:
                        self._seek(loop['start'])
                        break
            self.trace.append((t, tracker.head, tracker.player_pos))
            t += TICK


def reference_alignment(rec, params):
    """Offline best alignment of every press in the recording.

    Presses are split into segments at the live session's seeks and loop wraps
    (where the player's position jumped), and each segment is aligned in one
    pass with full hindsight. Timing is judged against a local tempo measured
    from a first, pitch-only pass. Returns one ``(note index or None, song
    position)`` per note-on, in recording order.
    """
    notes = build_notes(rec)
    player = sorted(initial_player_indices(rec))
    if any(e['type'] == 'player_notes' and sorted(e['indices']) != player for e in rec['events']):
        print('  note: track modes changed during the recording; the reference uses the initial ones')
    player_notes = [notes[i] for i in player]
    model = ScoreModel(player_notes, **{
        name: params[f'{REFERENCE_PREFIX}_{name}']
        for name in ('chord_merge', 'p_miss', 'p_jump', 'p_extra', 'p_wrong', 'p_slip',
                     'timing_sigma', 'slow_tail', 'timing_floor', 'jump_seconds')})
    for note in player_notes:
        note.played = False
    model.sync_played()
    note_index = {id(n): i for i, n in enumerate(notes)}

    segments = []  # (start time, [presses])
    start = rec['settings']['start_time']
    current = []
    for event in rec['events']:
        if event['type'] in ('seek', 'loop_wrap'):
            segments.append((start, current))
            start, current = event['time'], []
        elif event['type'] == 'note_on':
            current.append(Press(event['note'], event['t']))
    segments.append((start, current))

    result = []
    for start, presses in segments:
        if not presses:
            continue
        anchor = model.first_state(start)
        first = viterbi_align(model, anchor, None, None, presses, [None] * len(presses))
        tempos = _local_tempos(model, presses, first, rec['settings']['speed'])
        path = viterbi_align(model, anchor, None, None, presses, tempos)
        used = set()
        for press, (event, hit) in zip(presses, path):
            index = None
            if hit:
                for note in model.event_notes[event]:
                    if note.pitch.midi_note == press.pitch and id(note) not in used:
                        used.add(id(note))
                        index = note_index[id(note)]
                        break
            result.append((index, model.event_times[event]))
    return result


def _local_tempos(model, presses, path, speed, window=4.0):
    """Tempo (song-sec per real-sec) around each press, fitted to the matched
    presses of ``path`` within ``window`` real seconds; ``speed`` where too few."""
    matched = [(p.time, model.event_times[event]) for p, (event, hit) in zip(presses, path) if hit]
    t = np.array([m[0] for m in matched])
    s = np.array([m[1] for m in matched])
    tempos = []
    for press in presses:
        near = np.abs(t - press.time) <= window
        tempo = speed
        if near.sum() >= 3 and np.ptp(t[near]) > 0:
            tempo = float(np.polyfit(t[near], s[near], 1)[0])
        tempos.append(min(max(tempo, 0.25 * speed), 4.0 * speed))
    return tempos


def score(run, reference, tolerance):
    """Metrics for one ModeRun against the reference (see module docstring)."""
    pos_err, head_err = [], []
    for (t, pitch, head, pos), (index, ref_pos) in zip(run.presses, reference):
        if index is None:
            continue
        pos_err.append(pos - ref_pos)
        head_err.append(head - ref_pos)
    ref_marked = {index for index, _ in reference if index is not None}
    pos_err = np.array(pos_err)
    head_err = np.abs(np.array(head_err))
    hits = len(run.marked & ref_marked)
    return {
        'pos med': np.median(np.abs(pos_err)),
        'ahead %': 100 * np.mean(pos_err > tolerance),
        'behind %': 100 * np.mean(pos_err < -tolerance),
        'head med': np.median(head_err),
        'head>1s %': 100 * np.mean(head_err > 1.0),
        'mark P': hits / max(len(run.marked), 1),
        'mark R': hits / max(len(ref_marked), 1),
    }


def print_table(rows):
    columns = list(next(iter(rows.values())).keys())
    print(f'  {"mode":<14}' + ''.join(f'{c:>11}' for c in columns))
    for mode, metrics in rows.items():
        print(f'  {mode:<14}' + ''.join(f'{metrics[c]:>11.2f}' for c in columns))


def plot(rec, runs, reference, title):
    """Figure of song position vs. real time: reference presses, live head, each mode."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(14, 8))
    presses = [e for e in rec['events'] if e['type'] == 'note_on']
    pt = np.array([e['t'] for e in presses])
    ref_pos = np.array([pos for _, pos in reference])
    matched = np.array([index is not None for index, _ in reference], dtype=bool)
    live = np.array([(e['t'], e['time']) for e in rec['events'] if e['type'] == 'head'])
    if len(live):
        ax.plot(live[:, 0], live[:, 1], color='0.6', lw=1, label='live head')
    colors = plt.rcParams['axes.prop_cycle'].by_key()['color']
    for i, ((mode, run), color) in enumerate(zip(runs.items(), colors)):
        trace = np.array(run.trace)
        player_pos = np.where(np.isfinite(trace[:, 2]), trace[:, 2], np.nan)
        # Earlier modes drawn wider so that identical traces remain visible.
        width = 1.0 + 1.5 * (len(runs) - 1 - i)
        ax.plot(trace[:, 0], trace[:, 1], color=color, lw=width, alpha=0.8, label=f'{mode} head')
        ax.plot(trace[:, 0], player_pos, color=color, lw=width * 0.7, ls=':', label=f'{mode} player_pos')
    if len(pt):
        ax.plot(pt[matched], ref_pos[matched], 'k.', ms=4, label='press (reference match)')
        ax.plot(pt[~matched], ref_pos[~matched], 'rx', ms=4, label='press (reference: extra/wrong)')
    ax.set_xlabel('real time (s)')
    ax.set_ylabel('song time (s)')
    ax.set_title(title)
    ax.legend(loc='upper left', fontsize='small')
    ax.grid(alpha=0.3)
    fig.tight_layout()
    return fig


def parse_value(text):
    """Config value from the command line: a number if it parses as one."""
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('recordings', nargs='+', type=pathlib.Path)
    parser.add_argument('--modes', default=','.join(DEFAULT_MODES),
                        help='comma-separated scroll modes to replay (default: %(default)s)')
    parser.add_argument('--params', choices=['recorded', 'current'], default='recorded',
                        help='tracker parameters from the recording or from the current config')
    parser.add_argument('--set', action='append', default=[], metavar='KEY=VALUE',
                        help='override one config key (repeatable)')
    parser.add_argument('--tolerance', type=float, default=0.5,
                        help='song-seconds of position error counted as ahead/behind')
    parser.add_argument('--plot', action='store_true', help='save a plot next to each recording')
    parser.add_argument('--show', action='store_true', help='show plots interactively')
    args = parser.parse_args(argv)

    if not args.show:
        import matplotlib
        matplotlib.use('Agg')
    modes = args.modes.split(',')
    overrides = {}
    for item in args.set:
        key, _, value = item.partition('=')
        overrides[key] = parse_value(value)

    for path in args.recordings:
        rec = load_recording(path)
        recorded = args.params == 'recorded'
        params = follow_mode_settings()
        if recorded:
            # On top of the current values, so recordings made before a parameter existed still replay.
            params.update(rec['settings']['params'])
        n_presses = sum(e['type'] == 'note_on' for e in rec['events'])
        print(f'{path.name}: {pathlib.Path(rec["song_file"]).name}, {n_presses} presses, '
              f'recorded in {rec["settings"]["scroll_mode"]} mode')

        reference = reference_alignment(rec, {**params, **overrides})
        print(f'  reference matched {sum(i is not None for i, _ in reference)} presses')
        runs = {mode: ModeRun(rec, mode, params, overrides, recorded) for mode in modes}
        print_table({mode: score(run, reference, args.tolerance) for mode, run in runs.items()})

        if args.plot or args.show:
            fig = plot(rec, runs, reference, f'{path.name} ({args.params} params)')
            if args.plot:
                out = path.with_suffix('.png')
                fig.savefig(out, dpi=120)
                print(f'  plot: {out}')
    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == '__main__':
    main()
