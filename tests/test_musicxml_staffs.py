"""
Tests for MusicXML multiple staff parsing.

Staffs are used for instruments like piano that need multiple lines (treble and bass clef).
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
        'two_staffs_piano': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <staves>2</staves>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>5</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                        <staff>1</staff>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>C</step><octave>3</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                        <staff>2</staff>
                    </note>
                </measure>
            </part>''',
            {
                # Two staffs (like piano) playing simultaneously
                # MIDI orders by pitch
                'notes': [
                    {'pitch': 48, 'start': 0.0, 'duration': 1.0},  # C3 on staff 2
                    {'pitch': 72, 'start': 0.0, 'duration': 1.0},  # C5 on staff 1
                ]
            }
        ),

        'staffs_with_voices': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <staves>2</staves>
                    </attributes>
                    <note>
                        <pitch><step>E</step><octave>5</octave></pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                        <staff>1</staff>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>5</octave></pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                        <staff>1</staff>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>C</step><octave>3</octave></pitch>
                        <duration>8</duration>
                        <voice>2</voice>
                        <type>half</type>
                        <staff>2</staff>
                    </note>
                </measure>
            </part>''',
            {
                # Staff 1: two quarters (E5 then D5), Staff 2: one half
                # Notes ordered as they appear in XML when start times equal
                'notes': [
                    {'pitch': 48, 'start': 0.0, 'duration': 1.0},  # C3 staff 2
                    {'pitch': 76, 'start': 0.0, 'duration': 0.5},  # E5 staff 1 (first)
                    {'pitch': 74, 'start': 0.5, 'duration': 0.5},  # D5 staff 1 (second)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_two_staffs_piano():
    """Test two staffs (like piano treble/bass)."""
    test_mxl, expected = get_test_data('two_staffs_piano')
    check_mxl_parser(test_mxl, expected)


def test_staffs_with_voices():
    """Test multiple staffs with different voices."""
    test_mxl, expected = get_test_data('staffs_with_voices')
    check_mxl_parser(test_mxl, expected)
