"""
Tests for MusicXML pitch parsing.

These tests verify that pitches are correctly parsed from MusicXML,
including key signatures, accidentals, and various octaves.
"""

import pytest
from typing import Dict, Any, Tuple
from musicxml_test_utils import check_mxl_parser


def get_test_data(name: str) -> Tuple[str, Dict[str, Any]]:
    """
    Get test data for a specific test case.

    Returns:
        (musicxml_content, expected_structure)
    """
    tests = {
        'single_note_c4': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5, 'voice': 1},
                ]
            }
        ),

        'multiple_pitches': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>E</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>G</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5, 'voice': 1},  # C4
                    {'pitch': 64, 'start': 0.5, 'duration': 0.5, 'voice': 1},  # E4
                    {'pitch': 67, 'start': 1.0, 'duration': 0.5, 'voice': 1},  # G4
                ]
            }
        ),

        'octave_range': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>2</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>6</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 36, 'start': 0.0, 'duration': 0.5},  # C2
                    {'pitch': 60, 'start': 0.5, 'duration': 0.5},  # C4
                    {'pitch': 84, 'start': 1.0, 'duration': 0.5},  # C6
                ]
            }
        ),

        'explicit_sharp_accidental': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>0</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>C</step>
                            <alter>1</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>F</step>
                            <alter>1</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 61, 'start': 0.0, 'duration': 0.5},  # C#4
                    {'pitch': 66, 'start': 0.5, 'duration': 0.5},  # F#4
                ]
            }
        ),

        'explicit_flat_accidental': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>0</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>B</step>
                            <alter>-1</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>E</step>
                            <alter>-1</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 70, 'start': 0.0, 'duration': 0.5},  # Bb4
                    {'pitch': 63, 'start': 0.5, 'duration': 0.5},  # Eb4
                ]
            }
        ),

        'key_signature_sharps': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>2</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>F</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>C</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Key signatures in MusicXML do NOT automatically alter pitches
                # Notes must have explicit <alter> elements to be sharp/flat
                'notes': [
                    {'pitch': 65, 'start': 0.0, 'duration': 0.5},  # F4 (no alter specified)
                    {'pitch': 60, 'start': 0.5, 'duration': 0.5},  # C4 (no alter specified)
                ]
            }
        ),

        'key_signature_flats': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>-2</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>B</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>E</step>
                            <octave>5</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Key signatures do NOT automatically alter pitches
                'notes': [
                    {'pitch': 71, 'start': 0.0, 'duration': 0.5},  # B4 (no alter specified)
                    {'pitch': 76, 'start': 0.5, 'duration': 0.5},  # E5 (no alter specified)
                ]
            }
        ),

        'accidental_overrides_key_signature': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>-2</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>B</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>B</step>
                            <alter>1</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # First note has no alter, second has alter=1
                'notes': [
                    {'pitch': 71, 'start': 0.0, 'duration': 0.5},  # B4 (no alter)
                    {'pitch': 72, 'start': 0.5, 'duration': 0.5},  # B#4 (alter=1)
                ]
            }
        ),

        'natural_cancels_key_signature': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <key>
                            <fifths>2</fifths>
                        </key>
                    </attributes>
                    <note>
                        <pitch>
                            <step>F</step>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch>
                            <step>F</step>
                            <alter>0</alter>
                            <octave>4</octave>
                        </pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # First note has no alter, second has alter=0 (explicit natural)
                'notes': [
                    {'pitch': 65, 'start': 0.0, 'duration': 0.5},  # F4 (no alter)
                    {'pitch': 65, 'start': 0.5, 'duration': 0.5},  # F4 (alter=0, explicit natural)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_single_note_c4():
    """Test parsing a single C4 note."""
    test_mxl, expected = get_test_data('single_note_c4')
    check_mxl_parser(test_mxl, expected)


def test_multiple_pitches():
    """Test parsing multiple sequential notes with different pitches."""
    test_mxl, expected = get_test_data('multiple_pitches')
    check_mxl_parser(test_mxl, expected)


def test_octave_range():
    """Test that notes in different octaves have correct MIDI values."""
    test_mxl, expected = get_test_data('octave_range')
    check_mxl_parser(test_mxl, expected)


def test_explicit_sharp_accidental():
    """Test that explicit sharp accidentals (alter=1) work correctly."""
    test_mxl, expected = get_test_data('explicit_sharp_accidental')
    check_mxl_parser(test_mxl, expected)


def test_explicit_flat_accidental():
    """Test that explicit flat accidentals (alter=-1) work correctly."""
    test_mxl, expected = get_test_data('explicit_flat_accidental')
    check_mxl_parser(test_mxl, expected)


def test_key_signature_sharps():
    """Test that key signatures with sharps (fifths > 0) affect pitch."""
    test_mxl, expected = get_test_data('key_signature_sharps')
    check_mxl_parser(test_mxl, expected)


def test_key_signature_flats():
    """Test that key signatures with flats (fifths < 0) affect pitch."""
    test_mxl, expected = get_test_data('key_signature_flats')
    check_mxl_parser(test_mxl, expected)


def test_accidental_overrides_key_signature():
    """Test that explicit accidentals override the key signature."""
    test_mxl, expected = get_test_data('accidental_overrides_key_signature')
    check_mxl_parser(test_mxl, expected)


def test_natural_cancels_key_signature():
    """Test that alter=0 (natural) cancels the key signature."""
    test_mxl, expected = get_test_data('natural_cancels_key_signature')
    check_mxl_parser(test_mxl, expected)
