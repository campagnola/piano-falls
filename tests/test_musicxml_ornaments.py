"""
Tests for MusicXML ornament parsing.

Ornaments include trills, mordents, turns, etc.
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
        'simple_trill': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                        <notations>
                            <ornaments>
                                <trill-mark/>
                            </ornaments>
                        </notations>
                    </note>
                </measure>
            </part>''',
            {
                # Trill on C4 - MuseScore expands this into rapid alternating notes C4-D4
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.0625},      # C4
                    {'pitch': 62, 'start': 0.0625, 'duration': 0.0625},   # D4
                    {'pitch': 60, 'start': 0.125, 'duration': 0.0625},    # C4
                    {'pitch': 62, 'start': 0.1875, 'duration': 0.0625},   # D4
                    {'pitch': 60, 'start': 0.25, 'duration': 0.0625},     # C4
                    {'pitch': 62, 'start': 0.3125, 'duration': 0.0625},   # D4
                    {'pitch': 60, 'start': 0.375, 'duration': 0.0625},    # C4
                    {'pitch': 62, 'start': 0.4375, 'duration': 0.0625},   # D4
                ]
            }
        ),

        'trill_with_wavy_line': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                        <notations>
                            <ornaments>
                                <trill-mark/>
                                <wavy-line type="start"/>
                            </ornaments>
                        </notations>
                    </note>
                </measure>
            </part>''',
            {
                # DIVERGENCE FROM MUSESCORE: MuseScore leaves this as a single note because
                # the wavy-line is an unterminated spanner (<wavy-line type="start"/> with no
                # matching "stop"), which it declines to realize. We treat the wavy-line as
                # engraving-only and realize the trill-mark regardless, so the D4 half note
                # becomes 16 alternating 32nd notes (D4 and its upper diatonic neighbor E4).
                # See tests/MUSESCORE_DIVERGENCE.md.
                'notes': [
                    {'pitch': 62 if i % 2 == 0 else 64,
                     'start': round(i * 0.0625, 6),
                     'duration': 0.0625}
                    for i in range(16)
                ]
            }
        ),

        'arpeggiated_chord': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                        <notations>
                            <arpeggiate/>
                        </notations>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                        <notations>
                            <arpeggiate/>
                        </notations>
                    </note>
                    <note>
                        <chord/>
                        <pitch><step>G</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                        <notations>
                            <arpeggiate/>
                        </notations>
                    </note>
                </measure>
            </part>''',
            {
                # Arpeggiated C major chord - MuseScore plays notes in sequence with slight delays
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},         # C4 (starts first)
                    {'pitch': 64, 'start': 0.065625, 'duration': 0.43},   # E4 (slightly delayed)
                    {'pitch': 67, 'start': 0.13, 'duration': 0.37},       # G4 (more delayed)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


@pytest.mark.xfail(reason="Ornament realization not implemented: the parser keeps the "
                          "written notehead instead of expanding a trill into alternating "
                          "notes. See tests/MUSESCORE_DIVERGENCE.md.",
                   strict=True)
def test_simple_trill():
    """Test a simple trill marking."""
    test_mxl, expected = get_test_data('simple_trill')
    check_mxl_parser(test_mxl, expected)


@pytest.mark.xfail(reason="Trill realization not implemented. We also intentionally depart "
                          "from MuseScore here: we realize the trill-mark even though its "
                          "wavy-line is an unterminated spanner (MuseScore leaves it as one "
                          "note). See tests/MUSESCORE_DIVERGENCE.md.",
                   strict=True)
def test_trill_with_wavy_line():
    """Test a trill with wavy line notation (realized despite the wavy-line)."""
    test_mxl, expected = get_test_data('trill_with_wavy_line')
    check_mxl_parser(test_mxl, expected)


@pytest.mark.xfail(reason="Arpeggio realization not implemented: the parser plays an "
                          "arpeggiated chord as a block chord instead of spreading the "
                          "notes over time. See tests/MUSESCORE_DIVERGENCE.md.",
                   strict=True)
def test_arpeggiated_chord():
    """Test an arpeggiated chord (notes played in sequence)."""
    test_mxl, expected = get_test_data('arpeggiated_chord')
    check_mxl_parser(test_mxl, expected)
