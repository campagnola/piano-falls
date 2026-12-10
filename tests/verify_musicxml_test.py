#!/usr/bin/env python3
"""
Script to verify MusicXML test cases using MuseScore.

Usage:
    python verify_musicxml_test.py                           # Verify all tests in all modules
    python verify_musicxml_test.py pitch                     # Verify all tests in pitch module
    python verify_musicxml_test.py pitch single_note_c4      # Verify specific test(s)
    python verify_musicxml_test.py --output-path ./output    # Save MusicXML and MIDI files
    python verify_musicxml_test.py --output-path ./output --pdf  # Also export PDFs

This will:
1. Load the test data
2. Convert MusicXML -> MIDI via MuseScore
3. Parse the MIDI
4. Display the results for manual verification
"""

import sys
import os
import tempfile
import subprocess
import glob
import inspect
import argparse

sys.path.append(os.path.dirname(__file__))

from musicxml_test_utils import create_musicxml
from pianofalls.midi import load_midi
from pianofalls.song import Song


def get_all_musicxml_modules():
    """Get all test_musicxml_*.py module names."""
    test_dir = os.path.dirname(__file__) or '.'
    pattern = os.path.join(test_dir, 'test_musicxml_*.py')
    modules = []

    for filepath in glob.glob(pattern):
        basename = os.path.basename(filepath)
        if basename == 'test_musicxml_ties.py':
            # Skip ties module as tests are unverifiable
            continue
        # Extract module name: test_musicxml_pitch.py -> pitch
        module_name = basename.replace('test_musicxml_', '').replace('.py', '')
        modules.append(module_name)

    return sorted(modules)


def get_all_tests_in_module(test_module_name):
    """Get all test names from a module."""
    # Import the test module dynamically
    module_import_name = f'test_musicxml_{test_module_name}'
    test_module = __import__(module_import_name, fromlist=[''])

    # Find all test functions
    test_names = []
    for name, obj in inspect.getmembers(test_module):
        if inspect.isfunction(obj) and name.startswith('test_'):
            # Extract test name: test_single_note_c4 -> single_note_c4
            test_name = name.replace('test_', '')
            test_names.append(test_name)

    return sorted(test_names)


def verify_test(test_module_name, test_name, output_path=None, export_pdf=False):
    """Verify a test case using MuseScore.

    Args:
        test_module_name: Name of the test module (e.g., 'pitch')
        test_name: Name of the test (e.g., 'single_note_c4')
        output_path: Optional directory to save output files
        export_pdf: If True, also export PDF (requires output_path)
    """

    # Import the test module dynamically
    test_module = __import__(f'test_musicxml_{test_module_name}', fromlist=['get_test_data'])

    # Get test data
    test_mxl, expected = test_module.get_test_data(test_name)

    print(f"Verifying test: {test_name}")
    print("="*60)

    # Create full XML
    full_xml = create_musicxml(test_mxl)

    # Determine file paths
    if output_path:
        os.makedirs(output_path, exist_ok=True)
        base_name = f"{test_module_name}_{test_name}"
        xml_path = os.path.join(output_path, f"{base_name}.xml")
        midi_path = os.path.join(output_path, f"{base_name}.mid")
        pdf_path = os.path.join(output_path, f"{base_name}.pdf") if export_pdf else None

        # Write XML file
        with open(xml_path, 'w') as xml_file:
            xml_file.write(full_xml)

        cleanup_files = False
    else:
        # Use temp files
        with tempfile.NamedTemporaryFile(mode='w', suffix='.xml', delete=False) as xml_file:
            xml_file.write(full_xml)
            xml_path = xml_file.name
        midi_path = tempfile.mktemp(suffix='.mid')
        pdf_path = None
        cleanup_files = True

    try:
        # Convert to MIDI using MuseScore
        print("\nConverting MusicXML -> MIDI via MuseScore...")
        result = subprocess.run(
            ['musescore', xml_path, '-o', midi_path],
            capture_output=True,
            timeout=30
        )

        if result.returncode != 0:
            print(f"MuseScore conversion failed!")
            print(f"stderr: {result.stderr.decode()}")
            return False

        # Export PDF if requested
        if export_pdf and pdf_path:
            print(f"Exporting PDF to {pdf_path}...")
            result = subprocess.run(
                ['musescore', xml_path, '-o', pdf_path],
                capture_output=True,
                timeout=30
            )
            if result.returncode != 0:
                print(f"PDF export failed!")
                print(f"stderr: {result.stderr.decode()}")
            else:
                print(f"✓ PDF saved to: {pdf_path}")

        # Parse MIDI
        print("Parsing MIDI...")
        midi_song = load_midi(midi_path)

        # Display file locations if saved
        if output_path:
            print(f"\n✓ MusicXML saved to: {xml_path}")
            print(f"✓ MIDI saved to: {midi_path}")

        # Display results
        print("\n" + "="*60)
        print("MIDI Results (Ground Truth):")
        print("="*60)
        for i, note in enumerate(midi_song.notes):
            print(f"Note {i}: pitch={note.pitch.midi_note}, start={note.start_time:.6f}, duration={note.duration:.6f}")

        print("\n" + "="*60)
        print("Expected Values in Test:")
        print("="*60)
        for i, note_data in enumerate(expected.get('notes', [])):
            print(f"Note {i}: {note_data}")

        print("\n" + "="*60)
        print("Comparison:")
        print("="*60)

        midi_notes = midi_song.notes
        expected_notes = expected.get('notes', [])

        if len(midi_notes) != len(expected_notes):
            print(f"❌ NOTE COUNT MISMATCH: MIDI has {len(midi_notes)}, expected {len(expected_notes)}")
        else:
            print(f"✓ Note count matches: {len(midi_notes)}")

        all_match = True
        for i, (midi_note, exp_note) in enumerate(zip(midi_notes, expected_notes)):
            matches = []
            mismatches = []

            if 'pitch' in exp_note:
                if midi_note.pitch.midi_note == exp_note['pitch']:
                    matches.append(f"pitch={exp_note['pitch']}")
                else:
                    mismatches.append(f"pitch: expected {exp_note['pitch']}, got {midi_note.pitch.midi_note}")
                    all_match = False

            if 'start' in exp_note:
                if abs(midi_note.start_time - exp_note['start']) < 0.01:
                    matches.append(f"start≈{exp_note['start']}")
                else:
                    mismatches.append(f"start: expected {exp_note['start']}, got {midi_note.start_time:.6f}")
                    all_match = False

            if 'duration' in exp_note:
                if abs(midi_note.duration - exp_note['duration']) < 0.01:
                    matches.append(f"duration≈{exp_note['duration']}")
                else:
                    mismatches.append(f"duration: expected {exp_note['duration']}, got {midi_note.duration:.6f}")
                    all_match = False

            if mismatches:
                print(f"\nNote {i}: ❌ MISMATCH")
                for mm in mismatches:
                    print(f"  - {mm}")
                if matches:
                    print(f"  Matches: {', '.join(matches)}")
            else:
                print(f"Note {i}: ✓ All fields match")

        print("\n" + "="*60)
        if all_match and len(midi_notes) == len(expected_notes):
            print("✅ TEST VERIFICATION PASSED")
            return True
        else:
            print("❌ TEST VERIFICATION FAILED")
            print("\nSuggested fix for expected values:")
            print("'notes': [")
            for note in midi_notes:
                print(f"    {{'pitch': {note.pitch.midi_note}, 'start': {note.start_time:.6f}, 'duration': {note.duration:.6f}}},")
            print("]")
            return False

    finally:
        # Cleanup temp files if not saving output
        if cleanup_files:
            if os.path.exists(xml_path):
                os.unlink(xml_path)
            if os.path.exists(midi_path):
                os.unlink(midi_path)


def main():
    parser = argparse.ArgumentParser(
        description='Verify MusicXML test cases against MuseScore output',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                              # Verify all tests in all modules
  %(prog)s pitch                        # Verify all tests in pitch module
  %(prog)s pitch single_note_c4         # Verify specific test(s)
  %(prog)s --output-path ./output       # Save MusicXML and MIDI files
  %(prog)s --output-path ./out --pdf    # Also export PDFs
        """
    )

    parser.add_argument(
        'module',
        nargs='?',
        help='Test module name (e.g., pitch, timing, chords). If omitted, verifies all modules.'
    )

    parser.add_argument(
        'tests',
        nargs='*',
        help='Specific test names to verify. If omitted, verifies all tests in the module.'
    )

    parser.add_argument(
        '--output-path',
        type=str,
        help='Directory to save MusicXML and MIDI files. If not specified, files are deleted after verification.'
    )

    parser.add_argument(
        '--pdf',
        action='store_true',
        help='Export MusicXML files to PDF (requires --output-path)'
    )

    args = parser.parse_args()

    # Validate arguments
    if args.pdf and not args.output_path:
        parser.error("--pdf requires --output-path")

    # Determine what to verify
    if args.module is None:
        # No arguments: verify all tests in all modules
        modules = get_all_musicxml_modules()
        print(f"Verifying all tests in {len(modules)} modules: {', '.join(modules)}")
        if args.output_path:
            print(f"Output directory: {args.output_path}")
            if args.pdf:
                print("PDF export: enabled")
        print()

        all_results = {}
        for module in modules:
            test_names = get_all_tests_in_module(module)
            print(f"\n{'='*80}")
            print(f"MODULE: {module} ({len(test_names)} tests)")
            print('='*80)

            for test_name in test_names:
                print("\n" + "="*80)
                success = verify_test(module, test_name, args.output_path, args.pdf)
                all_results[f"{module}.{test_name}"] = success

        # Summary
        print("\n" + "="*80)
        print("VERIFICATION SUMMARY")
        print("="*80)
        passed = sum(1 for v in all_results.values() if v)
        failed = len(all_results) - passed

        for test_name, success in all_results.items():
            status = "✅ PASS" if success else "❌ FAIL"
            print(f"{status}: {test_name}")

        print(f"\nTotal: {len(all_results)} tests, {passed} passed, {failed} failed")
        if args.output_path:
            print(f"\nOutput files saved to: {args.output_path}")
        sys.exit(0 if failed == 0 else 1)

    elif not args.tests:
        # One argument: verify all tests in specified module
        test_module = args.module
        test_names = get_all_tests_in_module(test_module)
        print(f"Verifying all {len(test_names)} tests in module '{test_module}': {', '.join(test_names)}")
        if args.output_path:
            print(f"Output directory: {args.output_path}")
            if args.pdf:
                print("PDF export: enabled")
        print()

        results = {}
        for test_name in test_names:
            print("\n" + "="*80)
            success = verify_test(test_module, test_name, args.output_path, args.pdf)
            results[test_name] = success

        # Summary
        print("\n" + "="*80)
        print("VERIFICATION SUMMARY")
        print("="*80)
        passed = sum(1 for v in results.values() if v)
        failed = len(results) - passed

        for test_name, success in results.items():
            status = "✅ PASS" if success else "❌ FAIL"
            print(f"{status}: {test_name}")

        print(f"\nTotal: {len(results)} tests, {passed} passed, {failed} failed")
        if args.output_path:
            print(f"\nOutput files saved to: {args.output_path}")
        sys.exit(0 if failed == 0 else 1)

    else:
        # Multiple arguments: verify specified tests in specified module
        test_module = args.module
        test_names = args.tests

        if args.output_path:
            print(f"Output directory: {args.output_path}")
            if args.pdf:
                print("PDF export: enabled")

        results = {}
        for test_name in test_names:
            print("\n" + "="*80)
            success = verify_test(test_module, test_name, args.output_path, args.pdf)
            results[test_name] = success

        # Summary
        print("\n" + "="*80)
        print("VERIFICATION SUMMARY")
        print("="*80)
        passed = sum(1 for v in results.values() if v)
        failed = len(results) - passed

        for test_name, success in results.items():
            status = "✅ PASS" if success else "❌ FAIL"
            print(f"{status}: {test_name}")

        print(f"\nTotal: {len(results)} tests, {passed} passed, {failed} failed")
        if args.output_path:
            print(f"\nOutput files saved to: {args.output_path}")
        sys.exit(0 if failed == 0 else 1)


if __name__ == '__main__':
    main()
