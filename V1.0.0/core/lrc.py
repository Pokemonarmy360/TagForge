"""Standard & Enhanced (A2) LRC parser, validator, offset shifter, and serializer.

Handles all common real-world timestamp formats:
  - [mm:ss.xx] / [mm:ss.xxx]  (dot centiseconds/ms — standard & LRCLIB)
  - [mm:ss:xx] / [mm:ss:xxx]  (colon centiseconds/ms)
  - [mm:ss,xx] / [mm:ss,xxx]  (comma centiseconds/ms)
  - [mm:ss]                   (whole seconds)
  - [hh:mm:ss.xx]             (hours)
  - Leading UTF-8 BOM stripped automatically
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple

HEADER_RE = re.compile(r"^\[([a-zA-Z]{2,10}):([^\]]*)\]$")
# Matches [hh:mm:ss.xx] (only when . or , follows ss), [mm:ss.xx], [mm:ss:xx], [mm:ss,xx], and [mm:ss]
TIME_TAG_RE = re.compile(
    r"\[(?:(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})|(\d{1,2}):(\d{2})(?:[.,:](\d{1,3}))?)\]"
)
WORD_TAG_RE = re.compile(
    r"<(?:(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})|(\d{1,2}):(\d{2})(?:[.,:](\d{1,3}))?)>"
)


@dataclass
class LrcIssue:
    line_num: int
    severity: str  # "warning" | "error"
    message: str


def ms_to_timestamp(ms: int, milliseconds: bool = False) -> str:
    clamped = max(0, int(round(ms)))
    minutes = clamped // 60000
    seconds = (clamped % 60000) // 1000
    rem = clamped % 1000
    if milliseconds:
        return f"{minutes:02d}:{seconds:02d}.{rem:03d}"
    return f"{minutes:02d}:{seconds:02d}.{rem // 10:02d}"


def _match_to_ms(m: re.Match[str]) -> int:
    h, m1, s1, f1, m2, s2, f2 = m.groups()
    if h is not None:
        frac = (f1 or "0").ljust(3, "0")[:3]
        return (int(h) * 3600 + int(m1) * 60 + int(s1)) * 1000 + int(frac)
    frac = (f2 or "0").ljust(3, "0")[:3]
    return (int(m2) * 60 + int(s2)) * 1000 + int(frac)


def parse_single_timestamp(ts_text: str) -> int | None:
    """Parse a standalone timestamp string like '01:23.45' or '[01:23:45]' to ms."""
    s = ts_text.strip()
    if not s:
        return None
    if not s.startswith("["):
        s = f"[{s}]"
    m = TIME_TAG_RE.match(s)
    if not m:
        return None
    return _match_to_ms(m)


def parse_lrc(raw: str) -> Tuple[List[Tuple[str, str]], List[Tuple[int, str]], int]:
    """Return (headers, [(time_ms, text), ...], offset_ms)."""
    headers: List[Tuple[str, str]] = []
    entries: List[Tuple[int, str]] = []
    offset_ms = 0

    cleaned = (raw or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    for line in cleaned.splitlines():
        s = line.strip()
        if not s:
            continue

        # Check time tags FIRST so [00:12:34] is never mistaken for a header tag
        matches = list(TIME_TAG_RE.finditer(s))
        if matches:
            text = TIME_TAG_RE.sub("", s).strip()
            for m in matches:
                t_ms = _match_to_ms(m)
                entries.append((t_ms, text))
            continue

        hm = HEADER_RE.match(s)
        if hm and not hm.group(1).isdigit():
            key, val = hm.group(1).lower(), hm.group(2).strip()
            headers.append((key, val))
            if key == "offset":
                try:
                    offset_ms = int(val)
                except ValueError:
                    pass
            continue

        last_ms = entries[-1][0] if entries else 0
        entries.append((last_ms, s))

    return headers, entries, offset_ms


def shift_lrc(raw: str, delta_ms: int, milliseconds: bool = False) -> str:
    """Shift all line and inline A2 word timestamps by delta_ms (baking directly into lines)."""
    headers, entries, _ = parse_lrc(raw)
    clean_headers = [(k, v) for k, v in headers if k != "offset"]

    def _shift_word(m: re.Match[str]) -> str:
        new_ms = max(0, _match_to_ms(m) + delta_ms)
        return f"<{ms_to_timestamp(new_ms, milliseconds)}>"

    out_lines: List[str] = [f"[{k}:{v}]" for k, v in clean_headers]
    if out_lines and entries:
        out_lines.append("")
    for t_ms, text in entries:
        new_t = max(0, t_ms + delta_ms)
        shifted_text = WORD_TAG_RE.sub(_shift_word, text)
        out_lines.append(f"[{ms_to_timestamp(new_t, milliseconds)}]{shifted_text}")
    return "\n".join(out_lines)


def auto_fill_headers(raw: str, title: str, artist: str, album: str) -> str:
    """Add or update [ar:], [ti:], [al:], [by:] header tags."""
    headers, entries, offset_ms = parse_lrc(raw)
    header_map = {k: v for k, v in headers}
    if artist:
        header_map["ar"] = artist
    if title:
        header_map["ti"] = title
    if album:
        header_map["al"] = album
    header_map.setdefault("by", "TagForge")
    if offset_ms:
        header_map["offset"] = str(offset_ms)

    order = ["ar", "ti", "al", "au", "length", "by", "offset"]
    out = [f"[{k}:{header_map[k]}]" for k in order if k in header_map and header_map[k]]
    for k, v in header_map.items():
        if k not in order and v:
            out.append(f"[{k}:{v}]")
    if out and entries:
        out.append("")
    for t_ms, text in entries:
        out.append(f"[{ms_to_timestamp(t_ms)}]{text}")
    return "\n".join(out)


def strip_timestamps(raw: str) -> str:
    """Convert synced or enhanced LRC into clean plain text lyrics."""
    out: List[str] = []
    for line in (raw or "").lstrip("\ufeff").replace("\r\n", "\n").splitlines():
        s = line.strip()
        if HEADER_RE.match(s) and not TIME_TAG_RE.match(s):
            continue
        cleaned = WORD_TAG_RE.sub("", TIME_TAG_RE.sub("", s)).strip()
        out.append(cleaned)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def validate_lrc(raw: str, duration_sec: float = 0.0) -> List[LrcIssue]:
    """Check LRC for out-of-order timestamps, unsynced lines, and timestamps past track end."""
    issues: List[LrcIssue] = []
    dur_ms = int(duration_sec * 1000) if duration_sec > 0 else 0
    prev_ms = -1

    for idx, line in enumerate((raw or "").lstrip("\ufeff").replace("\r\n", "\n").splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        matches = list(TIME_TAG_RE.finditer(s))
        if not matches:
            if HEADER_RE.match(s):
                continue
            issues.append(LrcIssue(idx, "warning", "Line has no timestamp (unsynced)."))
            continue
        for m in matches:
            cur_ms = _match_to_ms(m)
            if prev_ms >= 0 and cur_ms < prev_ms:
                issues.append(
                    LrcIssue(
                        idx,
                        "error",
                        f"Out of order: [{ms_to_timestamp(cur_ms)}] is earlier than [{ms_to_timestamp(prev_ms)}].",
                    )
                )
            if dur_ms and cur_ms > dur_ms:
                issues.append(
                    LrcIssue(
                        idx,
                        "error",
                        f"Timestamp [{ms_to_timestamp(cur_ms)}] exceeds track duration ({ms_to_timestamp(dur_ms)}).",
                    )
                )
            prev_ms = cur_ms
    return issues


def detect_lyrics_mode(raw: str) -> str:
    if not (raw or "").strip():
        return "None"
    if WORD_TAG_RE.search(raw):
        return "Enhanced LRC (A2)"
    if TIME_TAG_RE.search(raw):
        return "Synced LRC"
    return "Plain Text"
