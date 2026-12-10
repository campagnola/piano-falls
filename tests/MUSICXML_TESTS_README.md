# MusicXML Test Suite

Comprehensive test suite for MusicXML parsing, verified against MuseScore as ground truth.

## Overview

All tests follow the pattern:
1. Define MusicXML input
2. Define expected Song structure output
3. Verify against MuseScore -> MIDI conversion

## Test Files

### ✅ test_musicxml_pitch.py (9 tests)
Tests for pitch parsing including:
- Basic pitches across octaves
- Explicit accidentals (sharps, flats)
- Key signatures (DO NOT auto-apply - need explicit `<alter>`)
- Accidental overrides

**Key Finding**: In MusicXML, key signatures are metadata only. Pitches require explicit `<alter>` elements to be sharp/flat.

### ✅ test_musicxml_timing.py (7 tests)
Tests for timing and durations:
- Quarter, half, whole, eighth note durations
- Dotted notes
- Rests (preserve absolute timing)
- Pickup/implicit measures
- Different time signatures (3/4, 6/8)

### ✅ test_musicxml_chords.py (3 tests)
Tests for chord parsing:
- Simple simultaneous notes
- Sequential chords
- Chords with different durations

### ✅ test_musicxml_voices.py (3 tests)
Tests for multiple voices:
- Two overlapping voices
- Voice independence
- Three simultaneous voices

**Note**: MIDI doesn't preserve voice numbers, so tests verify pitch/timing/duration only.

### ✅ test_musicxml_tempo.py (1 test)
Tests for tempo changes:
- Tempo change mid-song

### ⚠️ test_musicxml_ties.py (4 tests - CANNOT VERIFY)
Tests for tied notes:
- Simple ties
- Ties across measures
- Multiple tied notes
- Tied notes within chords

**Issue**: MuseScore exports tied notes as separate MIDI notes, so we cannot verify tie merging behavior automatically. These tests exist but cannot be verified with our current approach.

## Verification Tool

`verify_musicxml_test.py` - Verifies tests against MuseScore output

Usage:
```bash
# Verify all tests in all modules
python verify_musicxml_test.py

# Verify all tests in a specific module
python verify_musicxml_test.py chords

# Verify specific tests in a module
python verify_musicxml_test.py pitch single_note_c4
python verify_musicxml_test.py timing dotted_notes pickup_measure
python verify_musicxml_test.py chords simple_chord sequential_chords
```

The script automatically discovers all test modules and tests, making it easy to verify the entire test suite or specific subsets.

## Test Infrastructure

- **musicxml_test_utils.py**: Core test framework
  - `create_musicxml()`: Wraps XML fragments in complete MusicXML documents
  - `parse_musicxml_string()`: Parses MusicXML string to Song
  - `song_to_dict()`: Converts Song to comparable dict structure
  - `check_mxl_parser()`: Validates parser output against expectations
  - `check_musescore()`: Validates against MuseScore (not used in normal tests)

- **verify_musicxml_test.py**: MuseScore verification tool
  - Converts MusicXML -> MIDI via MuseScore
  - Parses MIDI
  - Compares with expected values
  - Reports mismatches
  - Auto-discovers all test modules and tests
  - Can verify entire test suite, single module, or specific tests

## Important Notes

### MIDI Normalization
The MIDI loader's time normalization is **DISABLED** for test verification to get raw MuseScore output. See `pianofalls/midi.py` lines 180-184.

### MuseScore as Ground Truth
We use MuseScore -> MIDI as the source of truth for MusicXML interpretation. The parser should match MuseScore's understanding of MusicXML.

### Limitations
- **Ties**: Cannot verify (MuseScore doesn't merge in MIDI)
- **Voice numbers**: Cannot verify (MIDI doesn't preserve)
- **Staff numbers**: Cannot verify (MIDI doesn't preserve)

## Test Files (Complete)

### ✅ test_musicxml_tempo.py (2 tests)
Tests for tempo and time signature changes:
- Tempo change mid-song
- Time signature change mid-song

### ✅ test_musicxml_parts.py (2 tests)
Tests for multiple parts (different instruments):
- Two parts simple
- Two parts with different rhythms

### ✅ test_musicxml_grace.py (6 tests)
Tests for grace notes:
- Simple grace note before main note
- Multiple grace notes
- Grace note after main note (between two main notes)
- Grace note after rest
- Grace note with steal-time-previous (at start of measure)
- Grace note with steal-time-following

**Note**: MuseScore gives grace notes actual duration in MIDI export. The steal-time-previous attribute is not honored by MuseScore; grace notes take time from the following note by default.

### ✅ test_musicxml_staffs.py (2 tests)
Tests for multiple staffs (like piano):
- Two staffs simple
- Staffs with voices

### ✅ test_musicxml_ornaments.py (3 tests)
Tests for ornaments and embellishments:
- Simple trill (MuseScore expands into rapid alternating notes)
- Trill with wavy line (not expanded by MuseScore)
- Arpeggiated chord (notes played in sequence with slight delays)

**Note**: MuseScore expands simple trill markings into actual note sequences in MIDI. Arpeggiated chords are played with slight time offsets between notes.

## Test Statistics

**Total Verified Tests**: 38
- Pitch: 9 tests
- Timing: 7 tests
- Chords: 3 tests
- Voices: 3 tests
- Tempo/Time Sig: 2 tests
- Parts: 2 tests
- Grace Notes: 6 tests
- Staffs: 2 tests
- Ornaments: 3 tests (trills, arpeggiated chords)

**Unverifiable**: 4 (ties - MuseScore doesn't merge in MIDI)

## Running Tests Against Parser

When ready to test the parser:
```bash
python -m pytest tests/test_musicxml_pitch.py -v
python -m pytest tests/test_musicxml_timing.py -v
python -m pytest tests/test_musicxml_chords.py -v
python -m pytest tests/test_musicxml_voices.py -v
python -m pytest tests/test_musicxml_tempo.py -v
python -m pytest tests/test_musicxml_parts.py -v
python -m pytest tests/test_musicxml_grace.py -v
python -m pytest tests/test_musicxml_staffs.py -v
python -m pytest tests/test_musicxml_ornaments.py -v

# Run all MusicXML tests (excluding unverifiable ties)
python -m pytest tests/test_musicxml_*.py -v --ignore=tests/test_musicxml_ties.py

# Run all tests including unverifiable ones
python -m pytest tests/test_musicxml_*.py -v
```

Note: Tests will likely fail initially as they represent correct behavior, not current parser behavior. The tie tests cannot be verified against MuseScore but represent the expected behavior.
