import json
import os
import sys
import pathlib


# Define config directory based on platform
if sys.platform == 'win32':
    default_config_dir = pathlib.Path.home() / 'AppData' / 'Local' / 'pianofalls'
else:
    default_config_dir = pathlib.Path.home() / '.pianofalls'

default_config = {
    "search_paths": ["~/Downloads"],
    "tags": [],  # List of all available tag names
    "rpi_display": None,
        # {"ip_address": "10.10.10.10", "port": 1337, "udp": False,
        #  "resolution": [64, 512], "bounds": [10, 501]},
    "autoplay_volume": 80,  # 0-100 percentage
    "autoplay_volume_randomness": 10,  # 0-100 percentage of volume variation
    "scroll_mode": "wait",  # 'wait', 'tempo', or 'follow'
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
    # Follow-mode evidence accumulation (resists relocating on a single wrong note)
    "follow_chord_window": 0.05,  # song-seconds counted as the current note/chord (accepted with no evidence)
    "follow_chain_window": 1.5,  # song-seconds; max spacing between consecutive notes of a candidate run
    "follow_confidence_cap": 5.0,  # max confidence in the current position
    "follow_confidence_decay_tau": 4.0,  # seconds; decay time constant for confidence/support
    "follow_promote_base": 1.2,  # candidate support needed to relocate; >1 means a lone note never jumps
    "follow_promote_gain": 0.0,  # optional incumbency: extra support per unit of confidence (0 = off)
    "follow_relocation_scale": 2.0,  # song-seconds; how fast a candidate's per-note worth decays with distance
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
