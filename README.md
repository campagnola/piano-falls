# Piano Falls

Piano Falls is a different way to play the piano. Music appears as a "waterfall" of
notes falling toward the keys they belong to. You play each note when it reaches the
keyboard. There's no notation to decode: the music shows you which key to press and
when, right where your hands are.

Think of it as a kind of sheet music that takes minutes to learn instead of years:

- **Complete beginners can play simple pieces right away.** In *Wait for Player* mode,
  the music waits for you to find each note, so nobody gets left behind.
- **Several people can play together with no rehearsal.** Give each person a track or a
  hand in its own color, and anyone who walks up can join in.
- **Parts you don't play can play themselves.** The app can autoplay any track through
  the piano, so a single player can carry the melody over a full accompaniment.
- **It's also a practice tool.** Slow a piece down, loop the hard passages, and let the
  app follow your tempo as you get better.

Piano Falls listens to the piano over MIDI, so it always knows what you are playing. It
runs as a PyQt desktop app on a PC connected to a digital piano. The waterfall can be
shown on an ordinary monitor, or on a display mounted on the piano itself: either a
projector or a strip of LED panels behind the keys (see [Piano displays](#piano-displays)).

## Features

- **Loads MIDI and MusicXML** (`.mid`, `.xml`, `.mxl`), including grace notes, ties,
  multiple voices and staves.
- **Scroll modes:**
  - *Wait for Player* stops at each note until you play it.
  - *Constant Tempo* scrolls at the song's tempo.
  - *Follow Player* tracks your position and tempo as you play. Several alternative
    score-following algorithms are also available, each with tunable parameters.
- **Per-track control:** each track or staff can be played by you, autoplayed through
  MIDI output, shown only, or hidden. Track colors can be changed.
- **Practice settings per song:** speed, zoom, transpose and practice loops. They are
  saved with the song, along with ratings and tags.
- **Song library:** a file tree over your music folders that picks up new files as they
  arrive, with search, tags and duplicate detection.
- **Recording:** records a session's key presses and scrolling. Recordings can be replayed
  offline against any score follower (`pianofalls/replay.py`).

## Running

```bash
conda env create -f environment.yml      # creates the "pianofalls" env
conda activate pianofalls
pip install -r requirements.txt
python pianofalls.py [path/to/song.mid]
```

On startup, the app picks the first MIDI input whose name contains "piano". If none
does, it falls back to the last input listed. Settings are kept in
`~/.pianofalls/config.json` on Linux/Mac, or `~/AppData/Local/pianofalls/config.json` on
Windows. Per-song settings are kept under `songs/` in the same folder. Keys: `space`
pauses or resumes scrolling, and `=` / `-` zoom.

## Piano displays

### Projector

There is no special projector mode. The projector is just another monitor: drag the
main window onto it, then resize the window and its panels until the waterfall and its
on-screen keyboard line up with the real keys.

The hard part is the hardware. The image has to span the whole keyboard, about 1.23 m,
from a short distance. Most cheap projectors have too long a throw to do that. This setup
uses a sub-$100 projector mounted above the ceiling, projecting through a small hole; the
extra distance gives the image room to spread across the full width of the keyboard.

### LED matrix (Raspberry Pi)

Eight 64×64 LED panels make a 512×64-pixel strip as wide as the keyboard, mounted behind
the keys. A Raspberry Pi 4 with an Adafruit RGB Matrix Bonnet drives the panels. Piano
Falls renders a separate low-resolution, anti-aliased view of the waterfall
(`pianofalls/rpi_display.py`) and streams it to the Pi over a direct Ethernet link.
To turn it on, add an `rpi_display` section to the config.

Parts list, Bonnet soldering, Pi setup, the display server, and the config are all
covered in [rpi/README.md](rpi/README.md).
