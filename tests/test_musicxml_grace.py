"""
Tests for MusicXML grace note parsing.

Grace notes are ornamental notes that don't count toward the measure's duration.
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
        'simple_grace_note': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Grace note gets actual duration in MIDI, main note delayed
                'notes': [
                    {'pitch': 62, 'start': 0.0, 'duration': 0.25},  # D4 grace
                    {'pitch': 60, 'start': 0.25, 'duration': 0.25},  # C4 main (delayed)
                ]
            }
        ),

        'multiple_grace_notes': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <grace/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <type>sixteenth</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>sixteenth</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Multiple grace notes before main note
                'notes': [
                    {'pitch': 64},  # E4 grace
                    {'pitch': 62},  # D4 grace
                    {'pitch': 60},  # C4 main
                ]
            }
        ),

        'grace_note_after_main': (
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
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Grace note between two main notes
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},   # C4 main
                    {'pitch': 62, 'start': 0.5, 'duration': 0.25},  # D4 grace
                    {'pitch': 64, 'start': 0.75, 'duration': 0.25}, # E4 main
                ]
            }
        ),

        'grace_note_after_rest': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <rest/>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Grace note after rest.
                # DIVERGENCE FROM MUSESCORE: the leading quarter rest is stripped, so the
                # first sounding note (the grace) starts at t=0 rather than 0.5s.
                # See tests/MUSESCORE_DIVERGENCE.md.
                'notes': [
                    {'pitch': 62, 'start': 0.0, 'duration': 0.25},  # D4 grace (leading rest stripped)
                    {'pitch': 60, 'start': 0.25, 'duration': 0.25}, # C4 main
                ]
            }
        ),

        'grace_note_steal_from_previous': (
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
                </measure>
                <measure number="2">
                    <note>
                        <grace steal-time-previous="50"/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>8</duration>
                        <type>half</type>
                    </note>
                </measure>
            </part>''',
            {
                # Grace note at the start of measure 2 with steal-time-previous="50".
                # DIVERGENCE FROM MUSESCORE: MuseScore ignores steal-time-previous and makes
                # the grace steal from the following note. We honor it: the grace steals 50%
                # of the previous note (C4), which is shortened, and the grace plays in the
                # freed slot. The following note (E4) is unaffected and keeps its position.
                # See tests/MUSESCORE_DIVERGENCE.md.
                'notes': [
                    {'pitch': 60, 'start': 0.0, 'duration': 0.5},   # C4 shortened by the 50% steal
                    {'pitch': 62, 'start': 0.5, 'duration': 0.5},   # D4 grace in the freed slot
                    {'pitch': 64, 'start': 1.0, 'duration': 1.0},   # E4 unaffected (measure 2 start)
                ]
            }
        ),

        'grace_note_steal_from_following': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <grace steal-time-following="50"/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>C</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                # Grace note with steal-time-following attribute
                # Grace note steals time from following note
                'notes': [
                    {'pitch': 62, 'start': 0.0, 'duration': 0.25},  # D4 grace
                    {'pitch': 60, 'start': 0.25, 'duration': 0.25}, # C4 main (shortened)
                ]
            }
        ),

        # --- Additional cases probing the 50%-kept rule ---

        'single_grace_before_sixteenth': (
            # N=1 default grace before a 16th note (0.25q).
            # The parser's flat 0.25q steal exactly equals the target's duration → crash.
            # MuseScore rule: main keeps 50% of target, grace gets the other 50%.
            # grace = 0.25q × 0.5 / 1 = 0.125q = 0.0625s; main keeps 0.125q = 0.0625s.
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
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <duration>1</duration>
                        <type>16th</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 60, 'start': 0.0,    'duration': 0.5},     # C4 quarter
                    {'pitch': 62, 'start': 0.5,    'duration': 0.0625},  # D4 grace (50% of 16th)
                    {'pitch': 64, 'start': 0.5625, 'duration': 0.0625},  # E4 16th (kept 50%)
                ]
            }
        ),

        'three_graces_before_eighth': (
            # N=3 default graces before an eighth note (0.5q).
            # Flat rule: 3×0.25q = 0.75q > 0.5q → crash.
            # MuseScore rule: main keeps 50% (0.25q = 0.125s); other 50% split 3 ways
            # → each grace gets 0.5q×0.5/3 = 1/12 q ≈ 0.041667s.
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
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>F</step><octave>4</octave></pitch>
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
                'notes': [
                    {'pitch': 60, 'start': 0.0,      'duration': 0.5},      # C4 quarter
                    {'pitch': 62, 'start': 0.5,      'duration': 0.041667}, # D4 grace (1/3 of stolen half)
                    {'pitch': 64, 'start': 0.541667, 'duration': 0.041667}, # E4 grace
                    {'pitch': 65, 'start': 0.583333, 'duration': 0.041667}, # F4 grace
                    {'pitch': 67, 'start': 0.625,    'duration': 0.125},    # G4 eighth (kept 50%)
                ]
            }
        ),

        'two_graces_before_quarter': (
            # N=2 default graces before a quarter note (1.0q).
            # Flat rule (2×0.25q=0.5q) happens to equal 50% of the target, so this case
            # does not crash — but it verifies the 50%-kept rule holds for larger targets too.
            # grace = 1.0q×0.5/2 = 0.25q = 0.125s; main keeps 0.5q = 0.25s.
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
                        <grace/>
                        <pitch><step>D</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>E</step><octave>4</octave></pitch>
                        <type>eighth</type>
                    </note>
                    <note>
                        <pitch><step>F</step><octave>4</octave></pitch>
                        <duration>4</duration>
                        <type>quarter</type>
                    </note>
                </measure>
            </part>''',
            {
                'notes': [
                    {'pitch': 60, 'start': 0.0,   'duration': 0.5},   # C4 quarter
                    {'pitch': 62, 'start': 0.5,   'duration': 0.125}, # D4 grace (25% of quarter)
                    {'pitch': 64, 'start': 0.625, 'duration': 0.125}, # E4 grace (25%)
                    {'pitch': 65, 'start': 0.75,  'duration': 0.25},  # F4 quarter (kept 50%)
                ]
            }
        ),

        'two_grace_notes_drain_next': (
            '''<part id="P1">
                <measure number="1">
                    <attributes>
                        <divisions>4</divisions>
                    </attributes>
                    <note>
                        <pitch><step>B</step><octave>5</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                </measure>
                <measure number="2">
                    <note>
                        <pitch><step>B</step><octave>5</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>G</step><alter>1</alter><octave>5</octave></pitch>
                        <type>16th</type>
                    </note>
                    <note>
                        <grace/>
                        <pitch><step>A</step><octave>5</octave></pitch>
                        <type>16th</type>
                    </note>
                    <note>
                        <pitch><step>G</step><alter>1</alter><octave>5</octave></pitch>
                        <duration>2</duration>
                        <type>eighth</type>
                    </note>
                </measure>
            </part>''',
            {
                # Two grace notes in measure 2 that would drain the next note with naive handling.
                # Flat rule: 2×0.25q = 0.5q = full duration of G#5 eighth → crash.
                # MuseScore rule: main keeps 50% (0.25q = 0.125s); each grace gets 0.125q = 0.0625s.
                'notes': [
                    {'pitch': 83, 'start': 0.0,    'duration': 0.25},    # B5 in measure 1
                    {'pitch': 83, 'start': 0.25,   'duration': 0.25},    # B5 in measure 2
                    {'pitch': 80, 'start': 0.5,    'duration': 0.0625},  # G#5 grace (25% of eighth)
                    {'pitch': 81, 'start': 0.5625, 'duration': 0.0625},  # A5 grace (25%)
                    {'pitch': 80, 'start': 0.625,  'duration': 0.125},   # G#5 main (kept 50%)
                ]
            }
        ),
    }

    if name not in tests:
        raise ValueError(f"Unknown test: {name}")

    return tests[name]


def test_simple_grace_note():
    """Test a single grace note before a main note."""
    test_mxl, expected = get_test_data('simple_grace_note')
    check_mxl_parser(test_mxl, expected)


def test_multiple_grace_notes():
    """Test multiple grace notes before a main note."""
    test_mxl, expected = get_test_data('multiple_grace_notes')
    check_mxl_parser(test_mxl, expected)


def test_grace_note_after_main():
    """Test a grace note that comes after a main note (between two main notes)."""
    test_mxl, expected = get_test_data('grace_note_after_main')
    check_mxl_parser(test_mxl, expected)


def test_grace_note_after_rest():
    """Test a grace note after a rest."""
    test_mxl, expected = get_test_data('grace_note_after_rest')
    check_mxl_parser(test_mxl, expected)


@pytest.mark.xfail(reason="Cross-measure steal-time-previous relocation mis-times the "
                          "following note (E4 overlaps the grace instead of starting at "
                          "the measure boundary). See tests/MUSESCORE_DIVERGENCE.md.",
                   strict=True)
def test_grace_note_steal_from_previous():
    """Test a grace note that steals time from the previous measure."""
    test_mxl, expected = get_test_data('grace_note_steal_from_previous')
    check_mxl_parser(test_mxl, expected)


def test_grace_note_steal_from_following():
    """Test a grace note with steal-time-following attribute."""
    test_mxl, expected = get_test_data('grace_note_steal_from_following')
    check_mxl_parser(test_mxl, expected)


def test_single_grace_before_sixteenth():
    """Single default grace note before a 16th note (0.25q target).

    The flat 0.25q steal exactly equals the target's full duration, leaving it at zero
    and causing an assertion error. MuseScore keeps ~50% of the target for the main note.
    """
    test_mxl, expected = get_test_data('single_grace_before_sixteenth')
    check_mxl_parser(test_mxl, expected)


def test_three_graces_before_eighth():
    """Three default grace notes before an eighth note (0.5q target).

    The flat rule (3×0.25q = 0.75q) exceeds the target's duration and crashes. MuseScore
    keeps ~50% of the target for the main note and splits the remaining 50% among 3 graces.
    """
    test_mxl, expected = get_test_data('three_graces_before_eighth')
    check_mxl_parser(test_mxl, expected)


def test_two_graces_before_quarter():
    """Two default grace notes before a quarter note (1.0q target).

    Does not crash with the flat rule (2×0.25q = 0.5q < 1.0q), but verifies that the
    timing matches MuseScore's actual behaviour — specifically whether the main note keeps
    50% of its original duration or something else.
    """
    test_mxl, expected = get_test_data('two_graces_before_quarter')
    check_mxl_parser(test_mxl, expected)


def test_two_grace_notes_drain_next():
    """Test two grace notes that completely drain the next note's duration.

    This replicates the issue from Grieg - Peer Gynt Suite where two grace notes
    with default timing each steal 0.25 quarters from an 0.5 quarter note,
    leaving it with 0 duration and causing an assertion error.
    """
    test_mxl, expected = get_test_data('two_grace_notes_drain_next')
    check_mxl_parser(test_mxl, expected)
