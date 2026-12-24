"""Data models shared between the tagging engine, LRC studio, lookup client, and GUI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# Standard ID3 / FLAC picture type mapping
PICTURE_TYPES: dict[int, str] = {
    3: "Front Cover",
    4: "Back Cover",
    5: "Leaflet",
    6: "Media / CD",
    8: "Artist",
    7: "Lead Artist",
    11: "Composer",
    19: "Band Logo",
    0: "Other",
}

PICTURE_TYPE_FROM_NAME: dict[str, int] = {v: k for k, v in PICTURE_TYPES.items()}


@dataclass
class ArtworkData:
    data: bytes
    mime: str = "image/jpeg"
    pic_type: int = 3  # 3 = Front Cover, 8 = Artist, 11 = Composer
    description: str = ""
    width: int = 0
    height: int = 0

    @property
    def type_name(self) -> str:
        return PICTURE_TYPES.get(self.pic_type, f"Type {self.pic_type}")

    @property
    def size_kb(self) -> float:
        return len(self.data) / 1024.0


@dataclass
class TechInfo:
    format_name: str = ""
    codec: str = ""
    tag_format: str = ""
    sample_rate: int = 0
    bit_depth: Optional[int] = None
    channels: int = 0
    bitrate_kbps: int = 0
    duration_sec: float = 0.0
    file_size_bytes: int = 0
    audio_md5: str = "N/A"
    padding_bytes: Optional[int] = None


@dataclass
class TrackData:
    filepath: str
    # Core identity
    title: str = ""
    artists: List[str] = field(default_factory=list)
    album: str = ""
    album_artist: str = ""
    composer: str = ""
    lyricist: str = ""
    genre: str = ""
    year: str = ""
    track_number: str = ""
    track_total: str = ""
    disc_number: str = ""
    disc_total: str = ""
    bpm: str = ""
    musical_key: str = ""
    label: str = ""
    isrc: str = ""
    language: str = ""
    comment: str = ""
    compilation: bool = False
    # ReplayGain
    replaygain_track_gain: str = ""
    replaygain_track_peak: str = ""
    replaygain_album_gain: str = ""
    replaygain_album_peak: str = ""
    # Custom / raw tags preserved verbatim
    custom_tags: List[Tuple[str, str]] = field(default_factory=list)
    # Lyrics
    lyrics: str = ""
    # Artwork(s): Front Cover, Artist Art, Composer Art, etc.
    artworks: List[ArtworkData] = field(default_factory=list)
    # Read-only technical properties
    tech: TechInfo = field(default_factory=TechInfo)
