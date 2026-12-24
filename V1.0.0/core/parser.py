"""Industry-standard audio filename recognition parser.

Handles patterns like:
  - "IBDY - Who's Ready for Tomorrow.flac"  -> artist="IBDY", title="Who's Ready for Tomorrow"
  - "01 - IBDY - Who's Ready for Tomorrow.flac" -> track="01", artist="IBDY", title="..."
  - "01. IBDY - Who's Ready for Tomorrow.flac"   -> track="01", artist="IBDY", title="..."
  - "1-02 Artist - Title.flac"                  -> disc="1", track="02", artist="Artist", title="Title"
  - "03 - Song Title.flac"                      -> track="03", title="Song Title"
  - "Artist_Name_-_Song_Title.flac"             -> artist="Artist Name", title="Song Title"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_DISC_TRACK_RE = re.compile(r"^\s*(\d{1,2})\s*[-.]\s*(\d{1,3})\s*(?:[-._\s]+)?(.*)$")
_TRACK_ONLY_RE = re.compile(r"^\s*(\d{1,3})\s*(?:[.\-_]+|\s+)\s*(.+)$")


@dataclass
class ParsedFilename:
    artist: str = ""
    title: str = ""
    track_number: str = ""
    disc_number: str = ""
    pattern_matched: str = ""


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("_", " ").strip(" -_.")).strip()


def parse_filename(filepath: str) -> ParsedFilename:
    """Parse artist, title, track number, and disc number from an audio filename."""
    stem = Path(filepath).stem.strip()
    if not stem:
        return ParsedFilename()

    result = ParsedFilename()

    # Check leading disc-track like "1-02 ..."
    dm = _DISC_TRACK_RE.match(stem)
    if dm and " - " in dm.group(3):
        result.disc_number = dm.group(1).lstrip("0") or "1"
        result.track_number = dm.group(2).zfill(2)
        stem = dm.group(3).strip()
    else:
        # Check leading track number like "01 - Artist - Title" or "01. Artist - Title"
        tm = _TRACK_ONLY_RE.match(stem)
        if tm and not re.match(r"^\d{4}\s*$", tm.group(1)):  # avoid mistaking a year like "2024 - ..."
            rest = tm.group(2).strip()
            if rest:
                # Only strip leading number if followed by ". ", " - ", or a clear separator
                if re.match(r"^\d{1,3}\s*[-.]\s*", stem) or " - " in rest:
                    result.track_number = tm.group(1).zfill(2)
                    stem = rest

    # Normalize spaced en/em dashes (" – ", " — ") to standard " - "
    norm_stem = re.sub(r"\s+[–—]\s+", " - ", stem)

    # Primary industry pattern: "Artist - Title" (or "Artist - Album - Title")
    if " - " in norm_stem:
        parts = [p.strip() for p in norm_stem.split(" - ") if p.strip()]
        if len(parts) == 2:
            result.artist = _clean(parts[0])
            result.title = _clean(parts[1])
            result.pattern_matched = "Artist - Title"
            return result
        if len(parts) >= 3:
            # Handle "Artist - Title (Part A - Part B)" or "Artist - Album - Title"
            result.artist = _clean(parts[0])
            result.title = _clean(" - ".join(parts[1:]))
            result.pattern_matched = "Artist - Title"
            return result

    # Underscore-separated fallback: "Artist_-_Title"
    if "_-_" in stem:
        left, right = stem.split("_-_", 1)
        result.artist = _clean(left)
        result.title = _clean(right)
        result.pattern_matched = "Artist_-_Title"
        return result

    # Fallback: title only
    result.title = _clean(stem)
    result.pattern_matched = "Title only"
    return result
