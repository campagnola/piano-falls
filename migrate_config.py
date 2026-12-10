"""
Migrate config from old flat format (~/.pianofalls.json) to new directory format
(~/.pianofalls/config.json + ~/.pianofalls/songs/{sha}.json).

Old format: single JSON with global settings + 'songs' array
New format: global config in config.json; per-song metadata in songs/{sha}.json
"""
import json
import pathlib
import sys
import time

OLD_CONFIG = pathlib.Path.home() / '.pianofalls.json'
NEW_CONFIG_DIR = pathlib.Path.home() / '.pianofalls'
NEW_CONFIG = NEW_CONFIG_DIR / 'config.json'
SONGS_DIR = NEW_CONFIG_DIR / 'songs'

GLOBAL_KEYS = {
    'search_paths', 'rpi_display', 'autoplay_volume', 'autoplay_volume_randomness',
    'scroll_mode', 'play_line_seconds', 'tags',
}

SONG_SETTING_KEYS = {'speed', 'zoom', 'transpose', 'rating', 'loops', 'track_modes', 'tags'}

DEFAULT_SONG_SETTINGS = {
    'speed': 100.0, 'zoom': 1.0, 'transpose': 0, 'rating': 0,
    'loops': [], 'track_modes': [], 'tags': [],
}


def migrate():
    if not OLD_CONFIG.exists():
        print(f"Old config not found: {OLD_CONFIG}")
        sys.exit(1)

    with open(OLD_CONFIG) as f:
        old = json.load(f)

    songs = old.get('songs', [])
    print(f"Old config: {len(songs)} songs, tags={old.get('tags', [])}")

    # --- Migrate global config ---
    new_global = {}
    if NEW_CONFIG.exists():
        with open(NEW_CONFIG) as f:
            new_global = json.load(f)

    for key in GLOBAL_KEYS:
        if key in old:
            new_global[key] = old[key]

    # Remove 'songs' if it snuck into the new config
    new_global.pop('songs', None)

    # Ensure stale_threshold_days is present
    new_global.setdefault('stale_threshold_days', 30)

    NEW_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(NEW_CONFIG, 'w') as f:
        json.dump(new_global, f, indent=4)
    print(f"Wrote global config: {NEW_CONFIG}")

    # --- Migrate per-song metadata ---
    SONGS_DIR.mkdir(exist_ok=True)

    created = updated = skipped = 0

    for song in songs:
        sha = song.get('sha', '').strip()
        filename = song.get('filename', '').strip()
        if not sha:
            skipped += 1
            continue

        song_path = SONGS_DIR / f"{sha}.json"

        # Load existing file if present, otherwise start fresh
        if song_path.exists():
            with open(song_path) as f:
                data = json.load(f)
            is_new = False
        else:
            data = {
                'sha': sha,
                'known_files': [],
                'last_verified': None,
                'settings': DEFAULT_SONG_SETTINGS.copy(),
            }
            is_new = True

        # Add filename to known_files if not already present
        if filename and filename not in data['known_files']:
            data['known_files'].append(filename)

        # Merge settings from old config
        settings = data.setdefault('settings', DEFAULT_SONG_SETTINGS.copy())
        for key in SONG_SETTING_KEYS:
            if key in song:
                settings[key] = song[key]

        with open(song_path, 'w') as f:
            json.dump(data, f, indent=2)

        if is_new:
            created += 1
        else:
            updated += 1

    print(f"Songs: {created} created, {updated} updated, {skipped} skipped (no sha)")
    print("Migration complete.")


if __name__ == '__main__':
    migrate()
