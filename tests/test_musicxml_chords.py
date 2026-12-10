"""
Tests for MusicXML chord parsing.

Chords are notes that start simultaneously, indicated by the <chord/> element.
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
        'sequential_chords': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Two sequential chords
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},  # C
                    {'pitch': 64, 'start': 0.0, 'duration': 0.5},  # E (chord with C)
                    {'pitch': 62, 'start': 0.5, 'duration': 0.5},  # D
                    {'pitch': 65, 'start': 0.5, 'duration': 0.5},  # F (chord with D)
                ]
            }
        ),

        'chord_different_durations': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>G</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Half note chord followed by quarter note chord
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.0},  # C half
                    {'pitch': 64, 'start': 0.0, 'duration': 1.0},  # E half
                    {'pitch': 67, 'start': 0.0, 'duration': 1.0},  # G half
                    {'pitch': 62, 'start': 1.0, 'duration': 0.5},  # D quarter
                    {'pitch': 65, 'start': 1.0, 'duration': 0.5},  # F quarter
                ]
            }
        ),

        'simple_chord': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>G</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # All three notes start at the same time
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},  # C
                    {'pitch': 64, 'start': 0.0, 'duration': 0.5},  # E
                    {'pitch': 67, 'start': 0.0, 'duration': 0.5},  # G
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_sequential_chords():
    """Test multiple sequential chords."""
    test_mxl, expected = get_test_data('sequential_chords')
    check_mxl_parser(test_mxl, expected)


def test_chord_different_durations():
    """Test chords with different durations."""
    test_mxl, expected = get_test_data('chord_different_durations')
    check_mxl_parser(test_mxl, expected)


def test_simple_chord():
    """Test that chord notes start simultaneously."""
    test_mxl, expected = get_test_data('simple_chord')
    check_mxl_parser(test_mxl, expected)
