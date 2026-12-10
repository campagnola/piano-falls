"""
Tests for MusicXML voice parsing.

Voices allow multiple independent musical lines within a single staff.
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
        'two_voices_overlapping': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>5</octave></pitch>
                        <duration>8</duration>
                        <voice>1</voice>
                        <type>half</type>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <voice>2</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <voice>2</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Voice 1: half note, Voice 2: two quarter notes (using backup to overlap)
                # MIDI orders by pitch when start times are equal
                # Note: MIDI doesn't preserve voice information
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},  # C4 quarter (voice 2)
                    {'pitch': 72, 'start': 0.0, 'duration': 1.0},  # C5 half (voice 1)
                    {'pitch': 62, 'start': 0.5, 'duration': 0.5},  # D4 quarter (voice 2)
                ]
            }
        ),

        'voice_independence': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>E</step><octave>5</octave></pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>F</step><octave>5</octave></pitch>
                        <duration>4</duration>
                        <voice>1</voice>
                        <type>quarter</type>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>G</step><octave>3</octave></pitch>
                        <duration>16</duration>
                        <voice>2</voice>
                        <type>whole</type>
                    </note>
                </measure>
            </part>''',
            {
                # Voice 1: two quarter notes, Voice 2: whole note (independent timing)
                # MIDI orders by pitch
                'notes': [
                    {'pitch': 55, 'start': 0.0, 'duration': 2.0},  # G3 whole (voice 2)
                    {'pitch': 76, 'start': 0.0, 'duration': 0.5},  # E5 (voice 1)
                    {'pitch': 77, 'start': 0.5, 'duration': 0.5},  # F5 (voice 1)
                ]
            }
        ),

        'three_voices': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>5</octave></pitch>
                        <duration>8</duration>
                        <voice>1</voice>
                        <type>half</type>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <voice>2</voice>
                        <type>half</type>
                    </note>
                    <backup>
                        <duration>8</duration>
                    </backup>
                    <note>
                        <pitch><step>C</step><octave>3</octave></pitch>
                        <duration>4</duration>
                        <voice>3</voice>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>G</step><octave>2</octave></pitch>
                        <duration>4</duration>
                        <voice>3</voice>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Three voices with different rhythms
                # MIDI orders by pitch
                'notes': [
                    {'pitch': 48, 'start': 0.0, 'duration': 0.5},  # C3 (voice 3)
                    {'pitch': 64, 'start': 0.0, 'duration': 1.0},  # E4 (voice 2)
                    {'pitch': 72, 'start': 0.0, 'duration': 1.0},  # C5 (voice 1)
                    {'pitch': 43, 'start': 0.5, 'duration': 0.5},  # G2 (voice 3)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_two_voices_overlapping():
    """Test two voices with overlapping timing."""
    test_mxl, expected = get_test_data('two_voices_overlapping')
    check_mxl_parser(test_mxl, expected)


def test_voice_independence():
    """Test that voices maintain independent timing."""
    test_mxl, expected = get_test_data('voice_independence')
    check_mxl_parser(test_mxl, expected)


def test_three_voices():
    """Test three simultaneous voices."""
    test_mxl, expected = get_test_data('three_voices')
    check_mxl_parser(test_mxl, expected)
