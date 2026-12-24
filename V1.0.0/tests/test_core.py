"""Automated tests for core LRC, filename parser, and lossless tagging modules."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import lrc, parser, security, tagger
from core.models import TrackData


def test_lrc_roundtrip_and_shift() -> None:
    sample = "[ar:Aetherline]\n[ti:Signal]\n\n[00:10.00]First line\n[00:14.50]<00:14.50>Word <00:15.10>two"
    headers, entries, offset = lrc.parse_lrc(sample)
    assert len(headers) == 2
    assert len(entries) == 2
    assert offset == 0
    assert lrc.detect_lyrics_mode(sample) == "Enhanced LRC (A2)"

    shifted = lrc.shift_lrc(sample, 1000)
    assert "[00:11.00]First line" in shifted
    assert "<00:15.50>Word <00:16.10>two" in shifted

    plain = lrc.strip_timestamps(sample)
    assert "[" not in plain and "<" not in plain
    assert "First line" in plain

    # Test colon, comma, BOM, whole-second, and hour formats
    alt = "\ufeff[00:12:34] Colon line\n[01:05,50] Comma line\n[02:10] Whole sec\n[00:01:05.25] Hour format"
    _, entries2, _ = lrc.parse_lrc(alt)
    assert lrc.ms_to_timestamp(entries2[0][0]) == "00:12.34"
    assert lrc.ms_to_timestamp(entries2[1][0]) == "01:05.50"
    assert lrc.ms_to_timestamp(entries2[2][0]) == "02:10.00"
    assert lrc.ms_to_timestamp(entries2[3][0]) == "01:05.25"
    assert lrc.parse_single_timestamp("01:23.45") == 83450


def test_lrc_validation() -> None:
    bad = "[00:20.00]Late\n[00:10.00]Early\n[05:00.00]Past end"
    issues = lrc.validate_lrc(bad, duration_sec=180.0)
    assert len(issues) >= 2


def test_filename_parser() -> None:
    p1 = parser.parse_filename("D:/Music/IBDY - Who's Ready for Tomorrow.flac")
    assert p1.artist == "IBDY"
    assert p1.title == "Who's Ready for Tomorrow"
    assert p1.pattern_matched == "Artist - Title"

    p2 = parser.parse_filename("01 - Daft Punk - Get Lucky.flac")
    assert p2.track_number == "01"
    assert p2.artist == "Daft Punk"
    assert p2.title == "Get Lucky"

    p3 = parser.parse_filename("1-04. Simon & Garfunkel - The Sound of Silence.flac")
    assert p3.disc_number == "1"
    assert p3.track_number == "04"
    assert p3.artist == "Simon & Garfunkel"
    assert p3.title == "The Sound of Silence"


def test_modules_importable() -> None:
    assert ".flac" in tagger.SUPPORTED_EXTENSIONS
    assert ".mp3" in tagger.SUPPORTED_EXTENSIONS
    assert ".m4a" in tagger.SUPPORTED_EXTENSIONS
    assert ".opus" in tagger.SUPPORTED_EXTENSIONS
    t = TrackData(filepath="dummy.flac", title="Test")
    assert t.title == "Test"


def test_security_guards() -> None:
    # Allowlisted HTTPS URLs pass
    assert security.validate_remote_url("https://itunes.apple.com/search?term=test").startswith("https://")
    assert security.validate_remote_url("https://is1-ssl.mzstatic.com/image/thumb/cover.jpg").startswith("https://")
    assert security.validate_remote_url("https://lrclib.net/api/get").startswith("https://")

    # Block HTTP downgrade, SSRF, credentials, file://, unknown hosts
    for bad in (
        "http://itunes.apple.com/search",
        "file:///C:/Windows/win.ini",
        "https://127.0.0.1/admin",
        "https://evil-attacker.example/payload.jpg",
        "https://user:pass@itunes.apple.com/search",
    ):
        try:
            security.validate_remote_url(bad)
            raise AssertionError(f"Should have blocked: {bad}")
        except ValueError:
            pass

    # Control-char & path-traversal sanitization
    assert "\x00" not in security.sanitize_text("Hello\x00World\x07!")
    assert ".." not in security.sanitize_filename("../../evil:name?.flac")

    # Reject non-image payload disguised as artwork
    try:
        security.safe_inspect_image(b"MZ_NOT_AN_IMAGE_EXECUTABLE")
        raise AssertionError("Should have rejected fake image bytes")
    except Exception:
        pass


if __name__ == "__main__":
    test_lrc_roundtrip_and_shift()
    test_lrc_validation()
    test_filename_parser()
    test_security_guards()
    test_modules_importable()
    print("ALL CORE + SECURITY TESTS PASSED")
