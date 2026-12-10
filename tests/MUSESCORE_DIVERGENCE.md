# MusicXML parsing: where we diverge from MuseScore

MusicXML is poorly specified, so our ground truth for "what should this file
sound like" is **MuseScore's MusicXML → MIDI conversion**. The custom parser in
`pianofalls/musicxml.py` matches MuseScore in most cases, but deliberately
differs in a few places, and has a couple of known limitations. This document
records exactly where and why, so the test expectations in `tests/` can be read
without re-deriving the reasoning each time.

Each item names the test(s) that pin the behavior.

## Intentional divergences

These are deliberate choices for a piano-practice waterfall; the tests assert
*our* behavior, not MuseScore's.

### 1. Leading silence is stripped

The parser offsets every event so that the **first sounding note starts at
t=0**. A song that begins with a rest should not begin with dead time in the
waterfall. **Internal** rests are preserved — only silence before the first note
is removed.

- `tests/test_musicxml_timing.py::test_rest_advances_time`
- `tests/test_musicxml_grace.py::test_grace_note_after_rest`

Implementation: the offset loop at the end of `MusicXMLParser.calculate_event_times`.

### 2. Tied notes are merged into one sustained note

A chain of tied notes of the same pitch becomes a **single** note whose duration
spans the whole chain. MuseScore's MIDI export instead emits a separate note-on
for each written note, so tied-note tests cannot be verified against MuseScore
MIDI (see the header of `tests/test_musicxml_ties.py`).

- `tests/test_musicxml_ties.py` (`simple_tie`, `tie_across_measures`,
  `multiple_tied_notes`, `tied_chord`)

Implementation: the tie-merge loop in `calculate_event_times`. A note that is
both a tie `stop` and a tie `start` (the middle of a 3+ note chain) keeps
extending the original chain head rather than restarting the chain.

### 3. `steal-time-previous` grace notes are honored

MuseScore **ignores** the `steal-time-previous` attribute and makes such grace
notes steal from the *following* note. We **honor** it: the grace steals the
requested percentage of the *previous* note, which is shortened, and the grace
plays in the freed slot. The following note keeps its position.

- `tests/test_musicxml_grace.py::test_grace_note_steal_from_previous`
  (currently `xfail` — see Known limitations below)

Note: the **default** grace-note timing (no steal attribute) *does* follow
MuseScore's rule — the target note keeps 50% of its duration and the remaining
50% is split equally among the grace notes. See the `*_grace_*` timing tests,
which match MuseScore.

### 4. Under-full measures are not padded

If the written notes in a measure do not fill it, the parser leaves each note at
its written duration and does not stretch the final note to the barline.

- `tests/test_musicxml_timing.py::test_dotted_notes`

### 5. Unpitched (percussion) notes are not playable

Notes written with `<unpitched>` instead of `<pitch>` (e.g. a drumset part) have
no piano key. They are carried through as timing events but excluded from the
playable/displayed notes (`Song` drops notes whose `pitch is None`). MuseScore
would map them to a percussion MIDI channel.

## Known limitations (tracked as `xfail`)

These tests assert the behavior we *want* (matching MuseScore). They are marked
`xfail(strict=True)`, so they will start failing — alerting us — as soon as the
underlying work lands and they begin to pass.

### A. Cross-measure `steal-time-previous` mis-times the following note

When a grace note at the start of a measure steals from a note in the *previous*
measure, the grace is relocated across the barline correctly, but the following
note is pulled earlier (it overlaps the grace) instead of staying at the measure
boundary. The intended output is encoded in the test expectation.

- `tests/test_musicxml_grace.py::test_grace_note_steal_from_previous`

### B. Ornaments are not yet realized

A trill keeps its single written notehead; the parser does not expand it into
alternating main/auxiliary notes the way MuseScore's MIDI export does. The target
behavior (verified against `mscore3`) is a 32nd-note alternation between the written
pitch and its upper diatonic neighbor (a quarter note → 8 notes, a half note → 16).

- `tests/test_musicxml_ornaments.py::test_simple_trill`
- `tests/test_musicxml_ornaments.py::test_trill_with_wavy_line`

Intentional divergence within this: MuseScore only realizes a trill whose `wavy-line`
spanner is properly terminated (`type="start"` with a matching `type="stop"`). It
leaves a trill with an *unterminated* wavy-line as a single note. We treat `wavy-line`
as engraving-only and realize any note bearing a `<trill-mark>` regardless, because
replicating MuseScore's non-realization of a malformed spanner is a quirk, not a
useful spec. (`test_trill_with_wavy_line` pins this case.)

Not yet handled: a terminated `wavy-line` that spans several notes trills across the
whole span in MuseScore; we would realize only the note carrying the `trill-mark`.

### C. Arpeggiated chords are not spread

A chord marked `<arpeggiate/>` is played as a simultaneous block chord rather
than spread over time.

- `tests/test_musicxml_ornaments.py::test_arpeggiated_chord`
