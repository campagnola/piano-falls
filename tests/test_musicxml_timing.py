"""
Tests for MusicXML timing and duration parsing.

These tests verify that note durations, rests, and timing are correctly parsed.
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
        'quarter_note_duration': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <time>
                            <beats>4</beats>
                            <beat-type>4</beat-type>
                        </time>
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
                # At 120 BPM (default), quarter note = 0.5 seconds
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},
                ]
            }
        ),

        'rest_advances_time': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <rest/>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <rest/>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                </measure>
            </part>''',
            {
                # Rests advance time but don't create notes.
                # DIVERGENCE FROM MUSESCORE: the parser strips leading silence so the
                # first sounding note starts at t=0 (the half rest is dropped). Internal
                # rests are preserved, so the eighth rest between C4 and D4 still shows up
                # as the 0.25s gap (C4 ends at 0.5, D4 starts at 0.75).
                # See tests/MUSESCORE_DIVERGENCE.md.
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},     # leading half rest stripped
                    {'pitch': 62, 'start': 0.75, 'duration': 0.25},   # internal eighth rest preserved
                ]
            }
        ),

        'dotted_notes': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>6</duration>
                        <type>quarter</type>
                        <dot/>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>3</duration>
                        <type>eighth</type>
                        <dot/>
                    </note>
                    <note>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>1</duration>
                        <type>sixteenth</type>
                    </note>
                </measure>
            </part>''',
            {
                # Dotted quarter + eighth + dotted eighth + sixteenth. Each note keeps
                # its written duration; the parser does not pad the final note to fill an
                # under-full measure.
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.75},
                    {'pitch': 62, 'start': 0.75, 'duration': 0.25},
                    {'pitch': 64, 'start': 1.0, 'duration': 0.375},
                    {'pitch': 65, 'start': 1.375, 'duration': 0.125},  # sixteenth, as written
                ]
            }
        ),

        'pickup_measure': (
            '''<part id="P1">
                <measure number="1" implicit="yes">
                    <attributes>
                        <divisions>4</divisions>
                        <time>
                            <beats>4</beats>
                            <beat-type>4</beat-type>
                        </time>
                    </attributes>
                    <note>
                        <pitch><step>G</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                </measure>
                <measure number="2">
                    <note>
                        <pitch><step>C</step><octave>5</octave></pitch>
                        <duration>16</duration>
                        <type>whole</type>
                    </note>
                </measure>
            </part>''',
            {
                # Pickup measure (implicit) has half note, then full measure with whole note
                'notes': [
                    {'pitch': 67, 'start': 0.0, 'duration': 1.0},   # G4 half note
                    {'pitch': 72, 'start': 1.0, 'duration': 2.0},   # C5 whole note
                ]
            }
        ),

        'time_signature_3_4': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <time>
                            <beats>3</beats>
                            <beat-type>4</beat-type>
                        </time>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>12</duration>
                        <type>half</type>
                        <dot/>
                    </note>
                </measure>
                <measure number="2">
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # 3/4 time: dotted half = 1.5s (3 beats), three quarters = 0.5s each
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.5},
                    {'pitch': 62, 'start': 1.5, 'duration': 0.5},
                    {'pitch': 64, 'start': 2.0, 'duration': 0.5},
                    {'pitch': 65, 'start': 2.5, 'duration': 0.5},
                ]
            }
        ),

        'time_signature_6_8': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                        <time>
                            <beats>6</beats>
                            <beat-type>8</beat-type>
                        </time>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>12</duration>
                        <type>half</type>
                        <dot/>
                    </note>
                </measure>
            </part>''',
            {
                # 6/8 time: dotted half fills the measure = 1.5s
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 1.5},
                ]
            }
        ),

        'various_note_durations': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>16</duration>
                        <type>whole</type>
                    </note>
                </measure>
                <measure number="2">
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>G</step><octave>4</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                </measure>
            </part>''',
            {
                # At 120 BPM: whole=2s, half=1s, quarter=0.5s, eighth=0.25s
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 2.0},     # Whole note C
                    {'pitch': 62, 'start': 2.0, 'duration': 1.0},     # Half note D
                    {'pitch': 64, 'start': 3.0, 'duration': 0.5},     # Quarter note E
                    {'pitch': 65, 'start': 3.5, 'duration': 0.25},    # Eighth note F
                    {'pitch': 67, 'start': 3.75, 'duration': 0.25},   # Eighth note G
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_quarter_note_duration():
    """Test that a quarter note has the correct duration at 120 BPM."""
    test_mxl, expected = get_test_data('quarter_note_duration')
    check_mxl_parser(test_mxl, expected)


def test_rest_advances_time():
    """Test that rests advance time but don't create notes."""
    test_mxl, expected = get_test_data('rest_advances_time')
    check_mxl_parser(test_mxl, expected)


def test_dotted_notes():
    """Test dotted note durations (dotted quarter, dotted eighth)."""
    test_mxl, expected = get_test_data('dotted_notes')
    check_mxl_parser(test_mxl, expected)


def test_pickup_measure():
    """Test implicit/pickup measure timing."""
    test_mxl, expected = get_test_data('pickup_measure')
    check_mxl_parser(test_mxl, expected)


def test_time_signature_3_4():
    """Test 3/4 time signature."""
    test_mxl, expected = get_test_data('time_signature_3_4')
    check_mxl_parser(test_mxl, expected)


def test_time_signature_6_8():
    """Test 6/8 time signature."""
    test_mxl, expected = get_test_data('time_signature_6_8')
    check_mxl_parser(test_mxl, expected)


def test_various_note_durations():
    """Test whole, half, quarter, and eighth note durations."""
    test_mxl, expected = get_test_data('various_note_durations')
    check_mxl_parser(test_mxl, expected)
