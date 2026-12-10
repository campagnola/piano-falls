"""
Tests for MusicXML tempo change parsing.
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
        'time_signature_change': (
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
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>16</duration>
                        <type>whole</type>
                    </note>
                </measure>
                <measure number="2">
                    <attributes>
                        <time>
                            <beats>3</beats>
                            <beat-type>4</beat-type>
                        </time>
                    </attributes>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>12</duration>
                        <type>half</type>
                        <dot/>
                    </note>
                </measure>
            </part>''',
            {
                # 4/4 measure (2s) then 3/4 measure (1.5s)
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 2.0},
                    {'pitch': 62, 'start': 2.0, 'duration': 1.5},
                ]
            }
        ),

        'tempo_change_mid_song': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <direction placement="above">
                        <direction-type>
                            <metronome>
                                <beat-unit>quarter</beat-unit>
                                <per-minute>120</per-minute>
                            </metronome>
                        </direction-type>
                        <sound tempo="120"/>
                    </direction>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
                <measure number="2">
                    <direction placement="above">
                        <direction-type>
                            <metronome>
                                <beat-unit>quarter</beat-unit>
                                <per-minute>60</per-minute>
                            </metronome>
                        </direction-type>
                        <sound tempo="60"/>
                    </direction>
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
                # At 120 BPM: quarter = 0.5s, at 60 BPM: quarter = 1.0s
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},   # 120 BPM
                    {'pitch': 62, 'start': 0.5, 'duration': 0.5},   # 120 BPM
                    {'pitch': 64, 'start': 1.0, 'duration': 1.0},   # 60 BPM (slower)
                    {'pitch': 65, 'start': 2.0, 'duration': 1.0},   # 60 BPM
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_time_signature_change():
    """Test time signature change mid-song."""
    test_mxl, expected = get_test_data('time_signature_change')
    check_mxl_parser(test_mxl, expected)


def test_tempo_change_mid_song():
    """Test tempo change in the middle of a song."""
    test_mxl, expected = get_test_data('tempo_change_mid_song')
    check_mxl_parser(test_mxl, expected)
