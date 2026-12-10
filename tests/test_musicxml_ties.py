"""
Tests for MusicXML tie parsing.

Ties connect notes of the same pitch, extending their duration.

NOTE: These tests CANNOT be verified with MuseScore->MIDI because MuseScore
exports tied notes as separate notes in MIDI. The MusicXML parser is expected
to merge them, but we cannot verify this behavior automatically.

TODO: Find alternative verification method or verify manually.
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
        'simple_tie': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="start"/>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="stop"/>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Two tied quarter notes should combine into one half note
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.0},
                ]
            }
        ),

        'tie_across_measures': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>16</duration>
                        <tie type="start"/>
                        <type>whole</type>
                    </note>
                </measure>
                <measure number="2">
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <tie type="stop"/>
                        <type>half</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                </measure>
            </part>''',
            {
                # Whole note tied to half note = 1.5 measures
                'notes': [
                    {'pitch': 62, 'start': 0.0, 'duration': 3.0},  # D4: whole + half
                    {'pitch': 64, 'start': 3.0, 'duration': 1.0},  # E4: half
                ]
            }
        ),

        'multiple_tied_notes': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="start"/>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="stop"/>
                        <tie type="start"/>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="stop"/>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Three tied quarter notes = one dotted half note
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.5},
                ]
            }
        ),

        'tied_chord': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="start"/>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <tie type="stop"/>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Chord with C tied, E not tied - should result in:
                # C held for 1.0s, E played twice at 0.0 and 0.5
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.0},  # C4 tied (full duration)
                    {'pitch': 64, 'start': 0.0, 'duration': 0.5},  # E4 first (not tied)
                    {'pitch': 64, 'start': 0.5, 'duration': 0.5},  # E4 second (not tied)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_simple_tie():
    """Test two notes tied together."""
    test_mxl, expected = get_test_data('simple_tie')
    check_mxl_parser(test_mxl, expected)


def test_tie_across_measures():
    """Test ties that span measure boundaries."""
    test_mxl, expected = get_test_data('tie_across_measures')
    check_mxl_parser(test_mxl, expected)


def test_multiple_tied_notes():
    """Test chain of tied notes."""
    test_mxl, expected = get_test_data('multiple_tied_notes')
    check_mxl_parser(test_mxl, expected)


def test_tied_chord():
    """Test chord where one note is tied and others are not."""
    test_mxl, expected = get_test_data('tied_chord')
    check_mxl_parser(test_mxl, expected)
