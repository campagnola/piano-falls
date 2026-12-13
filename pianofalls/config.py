import json
import os
import sys
import pathlib

from .accompanion_follower import DEFAULT_CONFIG as ACCOMPANION_DEFAULTS
from .arhsmm_follower import DEFAULT_CONFIG as ARHSMM_DEFAULTS
from .effects import DEFAULT_CONFIG as EFFECT_DEFAULTS


# Define config directory based on platform
if sys.platform == 'win32':
    default_config_dir = pathlib.Path.home() / 'AppData' / 'Local' / 'pianofalls'
else:
    default_config_dir = pathlib.Path.home() / '.pianofalls'

default_config = {
    "search_paths": ["~/Downloads"],
    "tags": [],  # List of all available tag names
    "rpi_display": None,
        # {"ip_address": "10.10.10.10", "port": 1337,
        #  "resolution": [64, 512], "bounds": [10, 501]},
    "autoplay_volume": 80,  # 0-100 percentage
    "autoplay_volume_randomness": 10,  # 0-100 percentage of volume variation
    "scroll_mode": "wait",  # 'wait', 'tempo', 'follow', 'follow_hmm', 'follow_align', 'follow_warp', 'follow_accomp' or 'follow_arhsmm'
    "play_line_seconds": 0.0,  # vertical offset of play line from bottom, in seconds at 100% zoom
    "stale_threshold_days": 30,  # Days after which unused song metadata is considered stale
    # Follow Player mode tuning (see follow_tracker.FollowTracker)
    "follow_match_window": 2.0,  # seconds ahead of the head to search for a matching note
    "follow_correction_gain": 0.3,  # fraction of head/player error closed per match
    "follow_tempo_smoothing": 0.3,  # EMA weight for newly measured tempo
    "follow_tempo_clamp": [0.25, 4.0],  # min/max tempo as multiples of the Speed setting
    "follow_glide_tau": 0.7,  # seconds; easing time constant when gliding to a stop at a gated note
    "follow_patience": 0.7,  # wait<->tempo tradeoff: 1=wait for every note, 0=hold tempo and skip
    "follow_patience_scale": 1.0,  # seconds; wait timeout at patience=0.5
    "follow_catchup_tau": 0.3,  # seconds; time constant for easing in head corrections (0 = jump)
    # Follow-mode evidence accumulation (resists relocating on a single wrong note)
    "follow_chord_window": 0.05,  # song-seconds counted as the current note/chord (accepted with no evidence)
    "follow_chain_window": 1.5,  # song-seconds; max spacing between consecutive notes of a candidate run
    "follow_confidence_cap": 5.0,  # max confidence in the current position
    "follow_confidence_decay_tau": 4.0,  # seconds; decay time constant for confidence/support
    "follow_promote_base": 1.2,  # candidate support needed to relocate; >1 means a lone note never jumps
    "follow_promote_gain": 0.0,  # optional incumbency: extra support per unit of confidence (0 = off)
    "follow_relocation_scale": 2.0,  # song-seconds; how fast a candidate's per-note worth decays with distance
    # Follow (HMM) mode score model (see score_followers.ScoreModel); also uses the follow_* controller keys above
    "hmm_chord_merge": 0.07,  # song-seconds; notes with onsets this close form one event (chord)
    "hmm_p_miss": 0.1,  # chance of skipping each event
    "hmm_p_jump": 0.0001,  # flat per-event chance of jumping anywhere in the jump range
    "hmm_p_extra": 0.03,  # chance a press is an extra note that doesn't move the position
    "hmm_p_wrong": 0.005,  # likelihood of a press matching nothing in the event
    "hmm_p_slip": 0.03,  # likelihood of a wrong press within two semitones of an expected note
    "hmm_timing_sigma": 0.3,  # width of the timing match, log units of the gap ratio
    "hmm_slow_tail": 0.3,  # minimum timing likelihood when playing slower than expected
    "hmm_timing_floor": 0.05,  # seconds added to actual and expected gaps before comparing
    "hmm_jump_seconds": 4.0,  # song-seconds; furthest reachable distance in one step
    # Follow (Align) mode: same score model options, plus the re-alignment history length
    "align_chord_merge": 0.07,
    "align_p_miss": 0.1,
    "align_p_jump": 0.0001,
    "align_p_extra": 0.03,
    "align_p_wrong": 0.005,
    "align_p_slip": 0.03,
    "align_timing_sigma": 0.3,
    "align_slow_tail": 0.3,
    "align_timing_floor": 0.05,
    "align_jump_seconds": 4.0,
    "align_history": 16,  # number of recent presses re-aligned on every press
    # Follow (Warp) mode time-warp model (see warp_follower.py); also uses the follow_* controller keys above
    "warp_onset_sigma": 0.03,  # seconds; std. dev. of each onset around its warped time
    "warp_rubato": 0.05,  # seconds per sqrt(score second); timing drift independent of tempo
    "warp_tempo_drift": 0.1,  # fractional tempo change per sqrt(score second)
    "warp_p_late": 0.1,  # chance a press comes late after a hesitation
    "warp_late_scale": 0.5,  # seconds; typical hesitation length
    "warp_p_miss": 0.1,  # chance of passing each score note without playing it
    "warp_p_extra": 0.03,  # chance a press is a wrong or extra note
    "warp_p_jump": 0.0001,  # chance a press jumps anywhere within the jump range
    "warp_jump_seconds": 8.0,  # score seconds searched ahead for the next match
    "warp_order_window": 0.15,  # score seconds behind a match where notes can still match out of order
    "warp_beam": 48,  # number of alignment hypotheses kept
    # Follow (ACCompanion) mode: defaults and their sources are in accompanion_follower.py
    **ACCOMPANION_DEFAULTS,
    # Follow (ARHSMM) mode: defaults and their sources are in arhsmm_follower.py
    **ARHSMM_DEFAULTS,
    # Visual effects generated by key presses: defaults are in effects/
    **EFFECT_DEFAULTS,
}


class Config:

    singleton = None

    @classmethod
    def get_config(cls):
        if cls.singleton is None:
            cls.singleton = Config(default_config_dir / 'config.json')
        return cls.singleton

    def __init__(self, config_file):
        self.load(config_file)

    def load(self, config_file):
        config_file = pathlib.Path(config_file)
        self.config_file = config_file
        self.config_dir = config_file.parent
        self.songs_dir = config_file.parent / 'songs'

        # Ensure config and songs directories exist
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.songs_dir.mkdir(parents=True, exist_ok=True)

        if not config_file.exists():
            self._data = default_config.copy()
            with open(config_file, 'w') as f:
                f.write(json.dumps(self._data, indent=4))
        try:
            with open(config_file) as f:
                self._data = json.load(f)
        except Exception as e:
            print(f"Error loading config file {config_file}: {e}")
            self._data = default_config.copy()

        # Ensure all default config fields are present
        for key, default_value in default_config.items():
            if key not in self._data:
                self._data[key] = default_value

    def save(self):
        with open(self.config_file, 'w') as f:
            json.dump(self._data, f, indent=4)

    def __getitem__(self, key):
        return self._data[key]

    def __setitem__(self, key, value):
        self._data[key] = value
        self.save()

    def get_all_tags(self):
        """Return the sorted list of all available tag names."""
        return self._data.get('tags', [])

    def add_tag(self, tag_name):
        """Add a tag to the global list if not already present, then save."""
        tags = self._data.setdefault('tags', [])
        if tag_name not in tags:
            tags.append(tag_name)
            tags.sort()
            self.save()


config = Config.get_config()
