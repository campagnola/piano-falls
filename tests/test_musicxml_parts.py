"""
Tests for MusicXML multiple parts parsing.

Parts represent different instruments or voices in the score.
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
        'two_parts_simple': (
            '''<part-list>
                    <score-part id="P1">
                        <part-name>Violin</part-name>
                    </score-part>
                    <score-part id="P2">
                        <part-name>Cello</part-name>
                    </score-part>
                </part-list>
                <part id="P1">
                    <measure number="1">
                        <attributes>
                            <divisions>4</divisions>
                        </attributes>
                        <note>
                            <pitch><step>E</step><octave>5</octave></pitch>
                            <duration>8</duration>
                            <type>half</type>
                        </note>
                    </measure>
                </part>
                <part id="P2">
                    <measure number="1">
                        <attributes>
                            <divisions>4</divisions>
                        </attributes>
                        <note>
                            <pitch><step>C</step><octave>3</octave></pitch>
                            <duration>8</duration>
                            <type>half</type>
                        </note>
                    </measure>
                </part>''',
            {
                # Two parts playing simultaneously
                'notes': [
                    {'pitch': 48, 'start': 0.0, 'duration': 1.0, 'part': 'Cello'},
                    {'pitch': 76, 'start': 0.0, 'duration': 1.0, 'part': 'Violin'},
                ]
            }
        ),

        'two_parts_different_rhythms': (
            '''<part-list>
                    <score-part id="P1">
                        <part-name>Melody</part-name>
                    </score-part>
                    <score-part id="P2">
                        <part-name>Bass</part-name>
                    </score-part>
                </part-list>
                <part id="P1">
                    <measure number="1">
                        <attributes>
                            <divisions>4</divisions>
                        </attributes>
                        <note>
                            <pitch><step>C</step><octave>5</octave></pitch>
                            <duration>4</duration>
                            <type>quarter</type>
                        </note>
                        <note>
                            <pitch><step>D</step><octave>5</octave></pitch>
                            <duration>4</duration>
                            <type>quarter</type>
                        </note>
                    </measure>
                </part>
                <part id="P2">
                    <measure number="1">
                        <attributes>
                            <divisions>4</divisions>
                        </attributes>
                        <note>
                            <pitch><step>C</step><octave>2</octave></pitch>
                            <duration>8</duration>
                            <type>half</type>
                        </note>
                    </measure>
                </part>''',
            {
                # Melody has two quarters, bass has one half
                'notes': [
                    {'pitch': 36, 'start': 0.0, 'duration': 1.0, 'part': 'Bass'},
                    {'pitch': 72, 'start': 0.0, 'duration': 0.5, 'part': 'Melody'},
                    {'pitch': 74, 'start': 0.5, 'duration': 0.5, 'part': 'Melody'},
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_two_parts_simple():
    """Test two parts playing simultaneously."""
    test_mxl, expected = get_test_data('two_parts_simple')
    check_mxl_parser(test_mxl, expected)


def test_two_parts_different_rhythms():
    """Test two parts with different rhythms."""
    test_mxl, expected = get_test_data('two_parts_different_rhythms')
    check_mxl_parser(test_mxl, expected)
