"""Security hardening utilities for PyTag Editor.

Protects users against:
  - MITM / SSRF / unexpected redirects (HTTPS-only + strict host allowlist + TLS 1.2+)
  - Memory exhaustion / DoS (hard caps on JSON, LRC, and image downloads)
  - Decompression-bomb / crafted images (Pillow pixel limit + strict format allowlist)
  - Unsafe file writes / path traversal / control-character injection
"""

from __future__ import annotations

import io
import os
import re
import ssl
import urllib.parse
from pathlib import Path
from typing import Tuple

from PIL import Image

# Cap Pillow image decoding to prevent zip/decompression bombs (~64 megapixels = max 8000x8000)
Image.MAX_IMAGE_PIXELS = 64_000_000

MAX_JSON_BYTES = 2 * 1024 * 1024        # 2 MB max API JSON payload
MAX_IMAGE_BYTES = 15 * 1024 * 1024      # 15 MB max image download/embed
MAX_LRC_BYTES = 1 * 1024 * 1024         # 1 MB max lyrics file
MAX_TAG_LEN = 8192                      # 8 KB max single text tag (lyrics exempt up to MAX_LRC_BYTES)

ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "BMP"}

# Strict domain suffix allowlist for outbound HTTPS requests & redirects.
# No other domains, IPs, localhost, or file:// URLs can ever be contacted.
ALLOWED_HOST_SUFFIXES = (
    "itunes.apple.com",
    "mzstatic.com",
    "api.deezer.com",
    "dzcdn.net",
    "deezer.com",
    "musicbrainz.org",
    "coverartarchive.org",
    "archive.org",
    "wikipedia.org",
    "wikimedia.org",
    "wikidata.org",
    "lrclib.net",
    "api.lyrics.ovh",
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def build_tls_context() -> ssl.SSLContext:
    """Create a strict TLS 1.2+ context with full certificate & hostname verification."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def validate_remote_url(url: str) -> str:
    """Validate URL is HTTPS and targets an allowlisted public music/metadata domain."""
    if not isinstance(url, str):
        raise ValueError("URL must be a string")
    u = url.strip()
    parsed = urllib.parse.urlsplit(u)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Blocked non-HTTPS URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("Blocked URL with missing hostname")
    if parsed.username or parsed.password:
        raise ValueError("Blocked URL containing embedded credentials")
    if not any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES):
        raise ValueError(f"Blocked non-allowlisted host: {host!r}")
    return u


def sanitize_text(value: str, max_len: int = MAX_TAG_LEN, allow_newlines: bool = False) -> str:
    """Strip unsafe ASCII control characters (and optionally newlines) from metadata strings."""
    cleaned = _CONTROL_RE.sub("", value or "")
    if not allow_newlines:
        cleaned = cleaned.replace("\r", " ").replace("\n", " ")
    return cleaned[:max_len]


def sanitize_filename(name: str) -> str:
    """Prevent path traversal and invalid Windows filename characters."""
    cleaned = _CONTROL_RE.sub("", name or "")
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", cleaned).replace("..", "_").strip(" .")
    return cleaned[:200] or "untitled"


def validate_audio_path(path: str, allowed_exts: set[str], must_exist: bool = True) -> Path:
    """Ensure target path is a regular file with an allowed audio extension (blocks symlinks/devices)."""
    p = Path(path).resolve()
    if p.suffix.lower() not in allowed_exts:
        raise ValueError(f"Unsupported file extension: {p.suffix!r}")
    if must_exist:
        if not p.exists():
            raise FileNotFoundError(f"File not found: {p}")
        if not p.is_file():
            raise ValueError(f"Path is not a regular file: {p}")
        if os.path.islink(path):
            raise ValueError(f"Refusing to operate directly on symbolic link: {path}")
    return p


def safe_inspect_image(data: bytes) -> Tuple[str, int, int]:
    """Verify image bytes safely (checks size, format allowlist, and pixel-bomb limits).

    Returns (mime_type, width, height). Raises ValueError on unsafe/invalid images.
    """
    if not data:
        raise ValueError("Image data is empty")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"Image exceeds {MAX_IMAGE_BYTES // (1024 * 1024)} MB safety limit")
    with Image.open(io.BytesIO(data)) as img:
        fmt = (img.format or "").upper()
        if fmt not in ALLOWED_IMAGE_FORMATS:
            raise ValueError(f"Blocked unsupported image format: {fmt!r}")
        w, h = int(img.width), int(img.height)
        if w <= 0 or h <= 0 or w * h > Image.MAX_IMAGE_PIXELS:
            raise ValueError(f"Image dimensions ({w}x{h}) exceed safety limit")
        img.verify()
    mime = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
        "BMP": "image/bmp",
    }[fmt]
    return mime, w, h