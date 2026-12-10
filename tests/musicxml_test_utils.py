"""
Utilities for MusicXML testing.

This module provides:
1. Test data generation: get_test_data(name) -> (musicxml_string, expected_structure)
2. Parser checking: check_mxl_parser(test_mxl, expected) -> validates parser output
3. MuseScore verification: check_musescore(test_mxl, expected) -> validates test data
"""

import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Any, Tuple

sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from pianofalls.musicxml import load_musicxml
from pianofalls.song import Song


def create_musicxml(content: str) -> str:
    """
    Wrap a MusicXML content snippet in a complete MusicXML document structure.

    Args:
        content: The inner content (typically <part> elements)

    Returns:
        Complete MusicXML document as a string
    """
    # If the content already has the score-partwise root, return as-is
    if '<score-partwise' in content:
        return content

    # If the content supplies its own part-list (e.g. multi-part tests), use it;
    # otherwise provide a default single-piano part-list.
    part_list = '' if '<part-list' in content else '''<part-list>
        <score-part id="P1">
            <part-name>Piano</part-name>
        </score-part>
    </part-list>'''

    # Otherwise, wrap it in a basic structure
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN"
    "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="3.1">
    {part_list}
    {content}
</score-partwise>'''


def song_to_dict(song: Song) -> Dict[str, Any]:
    """
    Convert a Song object to a dictionary for easy comparison.

    Returns a structure like:
    {{
        'notes': [
            {{'pitch': 60, 'start': 0.0, 'duration': 1.0, 'voice': 1, 'part': 'Piano'}},
            ...
        ],
        'tempo_changes': [...],
        'key_changes': [...],
        ...
    }}
    """
    result = {
        'notes': [],
        'tempo_changes': [],
        'key_changes': [],
        'time_signature_changes': [],
    }

    for event in song.events:
        from pianofalls.song import Note, TempoChange, KeySignatureChange, TimeSignatureChange

        if isinstance(event, Note):
            note_dict = {
                'pitch': event.pitch.midi_note,
                'start': round(event.start_time, 6),  # Round to avoid floating point issues
                'duration': round(event.duration, 6),
            }
            if hasattr(event, 'voice') and event.voice is not None:
                note_dict['voice'] = event.voice
            if hasattr(event, 'part') and event.part is not None:
                note_dict['part'] = event.part.name
            result['notes'].append(note_dict)
        elif isinstance(event, TempoChange):
            result['tempo_changes'].append({
                'time': round(event.start_time, 6),
                'tempo': event.tempo,
            })
        elif isinstance(event, KeySignatureChange):
            result['key_changes'].append({
                'time': round(event.start_time, 6),
                'fifths': event.fifths,
            })
        elif isinstance(event, TimeSignatureChange):
            result['time_signature_changes'].append({
                'time': round(event.start_time, 6),
                'numerator': event.numerator,
                'denominator': event.denominator,
            })

    return result


def parse_musicxml_string(xml_string: str) -> Song:
    """Parse a MusicXML string and return a Song object."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.xml', delete=False) as f:
        f.write(xml_string)
        temp_path = f.name

    try:
        song = load_musicxml(temp_path)
        return song
    finally:
        os.unlink(temp_path)


def check_mxl_parser(test_mxl: str, expected: Dict[str, Any]):
    """
    Check that the MusicXML parser produces the expected output.

    Args:
        test_mxl: MusicXML content (will be wrapped if needed)
        expected: Expected structure (same format as song_to_dict output)
    """
    full_xml = create_musicxml(test_mxl)
    song = parse_musicxml_string(full_xml)
    actual = song_to_dict(song)

    actual_notes = actual['notes']
    expected_notes = expected.get('notes', [])

    # The parser does not guarantee any particular ordering among notes that start
    # at the same time (they come out in part/voice insertion order), so compare
    # order-independently by sorting both sides on (start, pitch). This is only
    # possible when every expected note pins its start time; tests that omit it
    # (e.g. pitch-only expectations) are compared in their given order instead.
    if all('start' in n for n in expected_notes):
        note_sort_key = lambda n: (n['start'], n['pitch'])
        actual_notes = sorted(actual_notes, key=note_sort_key)
        expected_notes = sorted(expected_notes, key=note_sort_key)

    assert len(actual_notes) == len(expected_notes), \
        f"Expected {len(expected_notes)} notes, got {len(actual_notes)}"

    for i, (actual_note, expected_note) in enumerate(zip(actual_notes, expected_notes)):
        for key in expected_note:
            assert key in actual_note, f"Note {i}: missing key '{key}' in actual note"
            assert actual_note[key] == expected_note[key], \
                f"Note {i}: {key} mismatch. Expected {expected_note[key]}, got {actual_note[key]}"

    # Compare tempo changes if specified
    if 'tempo_changes' in expected:
        assert actual['tempo_changes'] == expected['tempo_changes'], \
            f"Tempo changes mismatch. Expected {expected['tempo_changes']}, got {actual['tempo_changes']}"

    # Compare key signature changes if specified
    if 'key_changes' in expected:
        assert actual['key_changes'] == expected['key_changes'], \
            f"Key signature changes mismatch. Expected {expected['key_changes']}, got {actual['key_changes']}"

    # Compare time signature changes if specified
    if 'time_signature_changes' in expected:
        assert actual['time_signature_changes'] == expected['time_signature_changes'], \
            f"Time signature changes mismatch. Expected {expected['time_signature_changes']}, got {actual['time_signature_changes']}"


def check_musescore(test_mxl: str, expected: Dict[str, Any], musescore_path: str = 'musescore'):
    """
    Verify test data by converting MusicXML -> MIDI via MuseScore and comparing.

    This function is used to validate that the test expectations are correct,
    not as part of normal test runs.

    Args:
        test_mxl: MusicXML content (will be wrapped if needed)
        expected: Expected structure
        musescore_path: Path to MuseScore executable (default: 'musescore')
    """
    import subprocess
    from pianofalls.midi import load_midi

    full_xml = create_musicxml(test_mxl)

    # Create temporary files
    with tempfile.NamedTemporaryFile(mode='w', suffix='.xml', delete=False) as xml_file:
        xml_file.write(full_xml)
        xml_path = xml_file.name

    midi_path = tempfile.mktemp(suffix='.mid')

    try:
        # Convert MusicXML to MIDI using MuseScore
        result = subprocess.run(
            [musescore_path, xml_path, '-o', midi_path],
            capture_output=True,
            timeout=30
        )

        if result.returncode != 0:
            raise RuntimeError(f"MuseScore conversion failed: {result.stderr.decode()}")

        # Load the MIDI file
        midi_song = load_midi(midi_path)
        midi_dict = song_to_dict(midi_song)

        # Compare with expected
        # Note: MIDI timing might be slightly different, so we allow some tolerance
        assert len(midi_dict['notes']) == len(expected.get('notes', [])), \
            f"MIDI has {len(midi_dict['notes'])} notes, expected {len(expected.get('notes', []))}"

        for i, (midi_note, expected_note) in enumerate(zip(midi_dict['notes'], expected.get('notes', []))):
            # Check pitch (should be exact)
            if 'pitch' in expected_note:
                assert midi_note['pitch'] == expected_note['pitch'], \
                    f"Note {i}: MIDI pitch {midi_note['pitch']}, expected {expected_note['pitch']}"

            # Check timing (allow small tolerance for rounding)
            if 'start' in expected_note:
                assert abs(midi_note['start'] - expected_note['start']) < 0.01, \
                    f"Note {i}: MIDI start {midi_note['start']}, expected {expected_note['start']}"

            if 'duration' in expected_note:
                assert abs(midi_note['duration'] - expected_note['duration']) < 0.01, \
                    f"Note {i}: MIDI duration {midi_note['duration']}, expected {expected_note['duration']}"

    finally:
        # Cleanup
        if os.path.exists(xml_path):
            os.unlink(xml_path)
        if os.path.exists(midi_path):
            os.unlink(midi_path)
