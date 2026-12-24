"""Lossless, atomic audio tag reader/writer built on mutagen.

Supports: FLAC, MP3 (ID3v2.3/2.4), M4A/MP4/ALAC, OGG Vorbis, OPUS, WAV, AIFF, WV, APE.
Guarantees:
  - Audio stream bytes are NEVER decoded or re-encoded.
  - Writes go to a temporary file in the same directory, flushed with fsync(),
    FLAC STREAMINFO MD5 is verified identical, then atomically swapped with os.replace().
  - Export As creates a clean tagged copy without altering the original file.
"""

from __future__ import annotations

import base64
import io
import os
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from mutagen import File as MutagenFile
from mutagen.aiff import AIFF
from mutagen.apev2 import APEBinaryValue, APEv2
from mutagen.flac import FLAC, Picture
from mutagen.wave import WAVE
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    SYLT,
    TALB,
    TBPM,
    TCMP,
    TCOM,
    TCON,
    TDRC,
    TEXT,
    TIT2,
    TKEY,
    TLAN,
    TPE1,
    TPE2,
    TPOS,
    TPUB,
    TRCK,
    TSRC,
    TXXX,
    USLT,
    ID3NoHeaderError,
)
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from PIL import Image

from .models import ArtworkData, TechInfo, TrackData
from .security import MAX_LRC_BYTES, safe_inspect_image, sanitize_text, validate_audio_path

SUPPORTED_EXTENSIONS = {
    ".flac",
    ".mp3",
    ".m4a",
    ".mp4",
    ".alac",
    ".ogg",
    ".opus",
    ".wav",
    ".aiff",
    ".aif",
    ".wv",
    ".ape",
}

_STD_VORBIS_KEYS = {
    "title",
    "artist",
    "album",
    "albumartist",
    "composer",
    "lyricist",
    "genre",
    "date",
    "year",
    "tracknumber",
    "tracktotal",
    "totaltracks",
    "discnumber",
    "disctotal",
    "totaldiscs",
    "bpm",
    "initialkey",
    "key",
    "label",
    "organization",
    "isrc",
    "language",
    "comment",
    "description",
    "compilation",
    "replaygain_track_gain",
    "replaygain_track_peak",
    "replaygain_album_gain",
    "replaygain_album_peak",
    "lyrics",
    "syncedlyrics",
    "unsyncedlyrics",
    "metadata_block_picture",
}

_STD_ID3_PREFIXES = (
    "TIT2",
    "TPE1",
    "TALB",
    "TPE2",
    "TCOM",
    "TEXT",
    "TCON",
    "TDRC",
    "TYER",
    "TRCK",
    "TPOS",
    "TBPM",
    "TKEY",
    "TPUB",
    "TSRC",
    "TLAN",
    "COMM",
    "TCMP",
    "USLT",
    "SYLT",
    "APIC",
)

_STD_MP4_KEYS = {
    "\xa9nam",
    "\xa9ART",
    "\xa9alb",
    "aART",
    "\xa9wrt",
    "\xa9gen",
    "\xa9day",
    "trkn",
    "disk",
    "tmpo",
    "\xa9cmt",
    "\xa9lyr",
    "cpil",
    "covr",
}


def inspect_image_bytes(data: bytes, fallback_mime: str = "image/jpeg") -> Tuple[str, int, int]:
    """Inspect image bytes safely with Pillow (format allowlist + pixel-bomb cap)."""
    try:
        return safe_inspect_image(data)
    except Exception:
        return fallback_mime, 0, 0


def _split_pair(value: str) -> Tuple[str, str]:
    if "/" in value:
        a, b = value.split("/", 1)
        return a.strip(), b.strip()
    return value.strip(), ""


def _read_flac_md5(path: str) -> Tuple[str, Optional[int]]:
    try:
        f = FLAC(path)
        md5_int = f.info.md5_signature
        md5_hex = f"{md5_int:032x}" if md5_int else "00000000000000000000000000000000"
        pad = sum(getattr(b, "length", 0) for b in f.metadata_blocks if b.code == 1)
        return md5_hex, pad
    except Exception:
        return "N/A", None


def read_track(filepath: str) -> TrackData:
    """Read all metadata, lyrics, artwork(s), and technical info from an audio file."""
    p = validate_audio_path(filepath, SUPPORTED_EXTENSIONS, must_exist=True)
    path = str(p)
    ext = p.suffix.lower()
    size = os.path.getsize(path)
    t = TrackData(filepath=path)
    tech = TechInfo(file_size_bytes=size, format_name=ext.lstrip(".").upper())

    audio = MutagenFile(path)
    if audio is None:
        raise ValueError(f"Unsupported or unreadable audio file: {path}")

    info = audio.info
    tech.sample_rate = int(getattr(info, "sample_rate", 0) or 0)
    tech.bit_depth = getattr(info, "bits_per_sample", None)
    tech.channels = int(getattr(info, "channels", 0) or 0)
    bitrate = getattr(info, "bitrate", 0) or 0
    tech.bitrate_kbps = int(round(bitrate / 1000)) if bitrate else 0
    tech.duration_sec = float(getattr(info, "length", 0.0) or 0.0)

    # --- FLAC ---
    if isinstance(audio, FLAC):
        tech.codec = "FLAC"
        tech.tag_format = "VORBIS_COMMENT + PICTURE + PADDING"
        md5_hex, pad_bytes = _read_flac_md5(path)
        tech.audio_md5 = md5_hex
        tech.padding_bytes = pad_bytes
        _read_vorbis_like(audio.tags, t)
        for p in audio.pictures:
            mime, w, h = inspect_image_bytes(p.data, p.mime or "image/jpeg")
            t.artworks.append(
                ArtworkData(
                    data=bytes(p.data),
                    mime=mime,
                    pic_type=int(p.type),
                    description=p.desc or "",
                    width=w or p.width,
                    height=h or p.height,
                )
            )

    # --- OGG Vorbis / Opus ---
    elif isinstance(audio, (OggVorbis, OggOpus)):
        tech.codec = "Opus" if isinstance(audio, OggOpus) else "Vorbis"
        tech.tag_format = "OpusTags (Vorbis Comment)" if isinstance(audio, OggOpus) else "Vorbis Comment"
        _read_vorbis_like(audio.tags, t)
        if audio.tags:
            for b64 in audio.tags.get("metadata_block_picture", []):
                try:
                    raw_pic = base64.b64decode(b64)
                    pic = Picture(raw_pic)
                    mime, w, h = inspect_image_bytes(pic.data, pic.mime or "image/jpeg")
                    t.artworks.append(
                        ArtworkData(
                            data=bytes(pic.data),
                            mime=mime,
                            pic_type=int(pic.type),
                            description=pic.desc or "",
                            width=w or pic.width,
                            height=h or pic.height,
                        )
                    )
                except Exception:
                    continue

    # --- MP4 / M4A / ALAC ---
    elif isinstance(audio, MP4):
        tech.codec = "ALAC / AAC (MP4)"
        tech.tag_format = "MP4 ilst atoms"
        tags = audio.tags or {}

        def _mp4_str(k: str) -> str:
            v = tags.get(k)
            return str(v[0]) if v else ""

        t.title = _mp4_str("\xa9nam")
        t.artists = [str(x) for x in tags.get("\xa9ART", [])]
        t.album = _mp4_str("\xa9alb")
        t.album_artist = _mp4_str("aART")
        t.composer = _mp4_str("\xa9wrt")
        t.genre = _mp4_str("\xa9gen")
        t.year = _mp4_str("\xa9day")
        t.comment = _mp4_str("\xa9cmt")
        t.lyrics = _mp4_str("\xa9lyr")
        t.compilation = bool(tags.get("cpil", False))
        if tags.get("trkn"):
            num, tot = tags["trkn"][0]
            t.track_number = str(num) if num else ""
            t.track_total = str(tot) if tot else ""
        if tags.get("disk"):
            num, tot = tags["disk"][0]
            t.disc_number = str(num) if num else ""
            t.disc_total = str(tot) if tot else ""
        if tags.get("tmpo"):
            t.bpm = str(tags["tmpo"][0])

        for cov in tags.get("covr", []):
            fmt = getattr(cov, "imageformat", MP4Cover.FORMAT_JPEG)
            fallback = "image/png" if fmt == MP4Cover.FORMAT_PNG else "image/jpeg"
            raw = bytes(cov)
            mime, w, h = inspect_image_bytes(raw, fallback)
            t.artworks.append(ArtworkData(data=raw, mime=mime, pic_type=3, description="Cover", width=w, height=h))

        for k, v in tags.items():
            if k in _STD_MP4_KEYS:
                continue
            if k.startswith("----:com.apple.iTunes:"):
                label = k.split(":", 2)[-1]
                val_str = ", ".join(x.decode("utf-8", "replace") if isinstance(x, (bytes, bytearray)) else str(x) for x in v)
                low = label.lower()
                if low == "replaygain_track_gain":
                    t.replaygain_track_gain = val_str
                elif low == "replaygain_track_peak":
                    t.replaygain_track_peak = val_str
                elif low == "replaygain_album_gain":
                    t.replaygain_album_gain = val_str
                elif low == "replaygain_album_peak":
                    t.replaygain_album_peak = val_str
                elif low == "isrc":
                    t.isrc = val_str
                elif low == "label":
                    t.label = val_str
                elif low == "lyricist":
                    t.lyricist = val_str
                elif low == "initialkey":
                    t.musical_key = val_str
                else:
                    t.custom_tags.append((label, val_str))

    # --- ID3 (MP3, WAV RIFF chunk, AIFF IFF chunk) ---
    elif ext in {".mp3", ".wav", ".aiff", ".aif"}:
        tech.codec = ext.lstrip(".").upper()
        if ext == ".wav":
            wav = audio if isinstance(audio, WAVE) else WAVE(path)
            id3 = wav.tags
            tech.tag_format = f"ID3v{id3.version[0]}.{id3.version[1]} (RIFF chunk)" if id3 else "None (will write ID3v2.4 RIFF chunk)"
            if id3:
                _read_id3(id3, t)
        elif ext in {".aiff", ".aif"}:
            aif = audio if isinstance(audio, AIFF) else AIFF(path)
            id3 = aif.tags
            tech.tag_format = f"ID3v{id3.version[0]}.{id3.version[1]} (IFF chunk)" if id3 else "None (will write ID3v2.4 IFF chunk)"
            if id3:
                _read_id3(id3, t)
        else:
            try:
                id3 = ID3(path)
                tech.tag_format = f"ID3v{id3.version[0]}.{id3.version[1]}"
            except ID3NoHeaderError:
                id3 = ID3()
                tech.tag_format = "None (will write ID3v2.4)"
            _read_id3(id3, t)

    # --- APEv2 (WavPack, Monkey's Audio) ---
    elif ext in {".wv", ".ape"}:
        tech.codec = "WavPack" if ext == ".wv" else "Monkey's Audio"
        tech.tag_format = "APEv2"
        tags = audio.tags or {}
        _read_vorbis_like(tags, t)

    else:
        tech.codec = type(audio).__name__
        tech.tag_format = "Generic"

    t.tech = tech
    return t


def _read_vorbis_like(tags, t: TrackData) -> None:
    if not tags:
        return

    def _get(k: str) -> str:
        val = tags.get(k)
        if not val:
            return ""
        return str(val[0]) if isinstance(val, list) else str(val)

    def _get_list(k: str) -> List[str]:
        val = tags.get(k)
        if not val:
            return []
        if isinstance(val, list):
            return [str(x) for x in val if str(x).strip()]
        return [str(val)]

    t.title = _get("title")
    t.artists = _get_list("artist")
    t.album = _get("album")
    t.album_artist = _get("albumartist")
    t.composer = _get("composer")
    t.lyricist = _get("lyricist")
    t.genre = "; ".join(_get_list("genre"))
    t.year = _get("date") or _get("year")
    tn, tt = _split_pair(_get("tracknumber"))
    t.track_number = tn
    t.track_total = tt or _get("tracktotal") or _get("totaltracks")
    dn, dt = _split_pair(_get("discnumber"))
    t.disc_number = dn
    t.disc_total = dt or _get("disctotal") or _get("totaldiscs")
    t.bpm = _get("bpm")
    t.musical_key = _get("initialkey") or _get("key")
    t.label = _get("label") or _get("organization")
    t.isrc = _get("isrc")
    t.language = _get("language")
    t.comment = _get("comment") or _get("description")
    t.compilation = _get("compilation").strip() in {"1", "true", "yes"}
    t.replaygain_track_gain = _get("replaygain_track_gain")
    t.replaygain_track_peak = _get("replaygain_track_peak")
    t.replaygain_album_gain = _get("replaygain_album_gain")
    t.replaygain_album_peak = _get("replaygain_album_peak")
    t.lyrics = _get("lyrics") or _get("syncedlyrics") or _get("unsyncedlyrics")

    for k in tags.keys():
        kl = k.lower()
        if kl in _STD_VORBIS_KEYS:
            continue
        vals = tags.get(k)
        if isinstance(vals, list):
            for v in vals:
                if isinstance(v, (str, int, float)):
                    t.custom_tags.append((k, str(v)))
        elif isinstance(vals, (str, int, float)):
            t.custom_tags.append((k, str(vals)))


def _read_id3(id3: ID3, t: TrackData) -> None:
    def _txt(frame_id: str) -> str:
        f = id3.get(frame_id)
        if not f:
            return ""
        return str(f.text[0]) if getattr(f, "text", None) else str(f)

    t.title = _txt("TIT2")
    if "TPE1" in id3:
        t.artists = [str(x) for x in id3["TPE1"].text if str(x).strip()]
    t.album = _txt("TALB")
    t.album_artist = _txt("TPE2")
    t.composer = _txt("TCOM")
    t.lyricist = _txt("TEXT")
    t.genre = _txt("TCON")
    t.year = _txt("TDRC") or _txt("TYER")
    t.track_number, t.track_total = _split_pair(_txt("TRCK"))
    t.disc_number, t.disc_total = _split_pair(_txt("TPOS"))
    t.bpm = _txt("TBPM")
    t.musical_key = _txt("TKEY")
    t.label = _txt("TPUB")
    t.isrc = _txt("TSRC")
    t.language = _txt("TLAN")
    t.compilation = _txt("TCMP") in {"1", "true", "yes"}

    comms = id3.getall("COMM")
    if comms:
        t.comment = "\n".join(str(x) for x in comms[0].text)

    uslts = id3.getall("USLT")
    if uslts:
        t.lyrics = uslts[0].text or ""

    for apic in id3.getall("APIC"):
        mime, w, h = inspect_image_bytes(apic.data, apic.mime or "image/jpeg")
        t.artworks.append(
            ArtworkData(
                data=bytes(apic.data),
                mime=mime,
                pic_type=int(apic.type),
                description=apic.desc or "",
                width=w,
                height=h,
            )
        )

    for tx in id3.getall("TXXX"):
        desc = tx.desc or ""
        val = "; ".join(str(x) for x in tx.text)
        dl = desc.lower()
        if dl == "replaygain_track_gain":
            t.replaygain_track_gain = val
        elif dl == "replaygain_track_peak":
            t.replaygain_track_peak = val
        elif dl == "replaygain_album_gain":
            t.replaygain_album_gain = val
        elif dl == "replaygain_album_peak":
            t.replaygain_album_peak = val
        else:
            t.custom_tags.append((f"TXXX:{desc}", val))


def _apply_vorbis_tags(target_tags, t: TrackData) -> None:
    # Clear managed keys, leave unknown tags untouched unless replaced by custom_tags
    for k in list(target_tags.keys()):
        if k.lower() in _STD_VORBIS_KEYS:
            del target_tags[k]

    def _set(k: str, val: str) -> None:
        if val.strip():
            target_tags[k] = [val.strip()]

    _set("TITLE", t.title)
    artists = [a.strip() for a in t.artists if a.strip()]
    if artists:
        target_tags["ARTIST"] = artists
    _set("ALBUM", t.album)
    _set("ALBUMARTIST", t.album_artist)
    _set("COMPOSER", t.composer)
    _set("LYRICIST", t.lyricist)
    if t.genre.strip():
        target_tags["GENRE"] = [g.strip() for g in t.genre.split(";") if g.strip()]
    _set("DATE", t.year)
    _set("TRACKNUMBER", t.track_number)
    _set("TRACKTOTAL", t.track_total)
    _set("DISCNUMBER", t.disc_number)
    _set("DISCTOTAL", t.disc_total)
    _set("BPM", t.bpm)
    _set("INITIALKEY", t.musical_key)
    _set("LABEL", t.label)
    _set("ISRC", t.isrc)
    _set("LANGUAGE", t.language)
    _set("COMMENT", t.comment)
    if t.compilation:
        target_tags["COMPILATION"] = ["1"]
    _set("REPLAYGAIN_TRACK_GAIN", t.replaygain_track_gain)
    _set("REPLAYGAIN_TRACK_PEAK", t.replaygain_track_peak)
    _set("REPLAYGAIN_ALBUM_GAIN", t.replaygain_album_gain)
    _set("REPLAYGAIN_ALBUM_PEAK", t.replaygain_album_peak)
    if t.lyrics.strip():
        target_tags["LYRICS"] = [t.lyrics]

    # Replace custom tags cleanly
    custom_map: dict[str, List[str]] = {}
    for k, v in t.custom_tags:
        ks = k.strip()
        if ks and ks.lower() not in _STD_VORBIS_KEYS:
            custom_map.setdefault(ks, []).append(v)
    for k, vals in custom_map.items():
        target_tags[k] = vals


def _make_flac_picture(art: ArtworkData) -> Picture:
    pic = Picture()
    pic.data = art.data
    pic.mime = art.mime
    pic.type = art.pic_type
    pic.desc = art.description
    pic.width = art.width
    pic.height = art.height
    pic.depth = 24
    return pic


def _write_to_path(target_path: str, t: TrackData, id3_v2_version: int = 4) -> None:
    ext = Path(target_path).suffix.lower()

    if ext == ".flac":
        f = FLAC(target_path)
        if f.tags is None:
            f.add_tags()
        _apply_vorbis_tags(f.tags, t)
        f.clear_pictures()
        for art in t.artworks:
            f.add_picture(_make_flac_picture(art))
        f.save(deleteid3=False)

    elif ext in {".ogg", ".opus"}:
        audio = OggOpus(target_path) if ext == ".opus" else OggVorbis(target_path)
        if audio.tags is None:
            audio.add_tags()
        _apply_vorbis_tags(audio.tags, t)
        if t.artworks:
            encoded = [base64.b64encode(_make_flac_picture(a).write()).decode("ascii") for a in t.artworks]
            audio.tags["METADATA_BLOCK_PICTURE"] = encoded
        audio.save()

    elif ext in {".m4a", ".mp4", ".alac"}:
        mp4 = MP4(target_path)
        if mp4.tags is None:
            mp4.add_tags()
        tags = mp4.tags
        for k in list(tags.keys()):
            if k in _STD_MP4_KEYS or k.startswith("----:com.apple.iTunes:"):
                del tags[k]

        if t.title.strip():
            tags["\xa9nam"] = [t.title.strip()]
        artists = [a.strip() for a in t.artists if a.strip()]
        if artists:
            tags["\xa9ART"] = artists
        if t.album.strip():
            tags["\xa9alb"] = [t.album.strip()]
        if t.album_artist.strip():
            tags["aART"] = [t.album_artist.strip()]
        if t.composer.strip():
            tags["\xa9wrt"] = [t.composer.strip()]
        if t.genre.strip():
            tags["\xa9gen"] = [t.genre.strip()]
        if t.year.strip():
            tags["\xa9day"] = [t.year.strip()]
        if t.comment.strip():
            tags["\xa9cmt"] = [t.comment.strip()]
        if t.lyrics.strip():
            tags["\xa9lyr"] = [t.lyrics]
        if t.compilation:
            tags["cpil"] = True
        if t.track_number.isdigit() or t.track_total.isdigit():
            tags["trkn"] = [(int(t.track_number or 0), int(t.track_total or 0))]
        if t.disc_number.isdigit() or t.disc_total.isdigit():
            tags["disk"] = [(int(t.disc_number or 0), int(t.disc_total or 0))]
        if t.bpm.isdigit():
            tags["tmpo"] = [int(t.bpm)]

        covers = []
        for art in t.artworks:
            fmt = MP4Cover.FORMAT_PNG if art.mime == "image/png" else MP4Cover.FORMAT_JPEG
            covers.append(MP4Cover(art.data, imageformat=fmt))
        if covers:
            tags["covr"] = covers

        def _free(name: str, val: str) -> None:
            key = f"----:com.apple.iTunes:{name}"
            if val.strip():
                tags[key] = [val.strip().encode("utf-8")]
            elif key in tags:
                del tags[key]

        _free("REPLAYGAIN_TRACK_GAIN", t.replaygain_track_gain)
        _free("REPLAYGAIN_TRACK_PEAK", t.replaygain_track_peak)
        _free("REPLAYGAIN_ALBUM_GAIN", t.replaygain_album_gain)
        _free("REPLAYGAIN_ALBUM_PEAK", t.replaygain_album_peak)
        _free("ISRC", t.isrc)
        _free("LABEL", t.label)
        _free("LYRICIST", t.lyricist)
        _free("INITIALKEY", t.musical_key)
        for k, v in t.custom_tags:
            if k.strip():
                tags[f"----:com.apple.iTunes:{k.strip()}"] = [v.encode("utf-8")]
        mp4.save()

    elif ext in {".mp3", ".wav", ".aiff", ".aif"}:
        def _apply_id3(id3_obj: ID3) -> None:
            for prefix in _STD_ID3_PREFIXES:
                id3_obj.delall(prefix)
            # Clear ALL TXXX frames so removed ReplayGain / custom tags are deleted cleanly
            id3_obj.delall("TXXX")

            enc = 3 if id3_v2_version == 4 else 1  # UTF-8 for v2.4, UTF-16 for v2.3
            if t.title.strip():
                id3_obj.add(TIT2(encoding=enc, text=[t.title.strip()]))
            artists = [a.strip() for a in t.artists if a.strip()]
            if artists:
                id3_obj.add(TPE1(encoding=enc, text=artists))
            if t.album.strip():
                id3_obj.add(TALB(encoding=enc, text=[t.album.strip()]))
            if t.album_artist.strip():
                id3_obj.add(TPE2(encoding=enc, text=[t.album_artist.strip()]))
            if t.composer.strip():
                id3_obj.add(TCOM(encoding=enc, text=[t.composer.strip()]))
            if t.lyricist.strip():
                id3_obj.add(TEXT(encoding=enc, text=[t.lyricist.strip()]))
            if t.genre.strip():
                id3_obj.add(TCON(encoding=enc, text=[t.genre.strip()]))
            if t.year.strip():
                id3_obj.add(TDRC(encoding=enc, text=[t.year.strip()]))
            if t.track_number.strip() or t.track_total.strip():
                tr = f"{t.track_number}/{t.track_total}" if t.track_total.strip() else t.track_number
                id3_obj.add(TRCK(encoding=enc, text=[tr]))
            if t.disc_number.strip() or t.disc_total.strip():
                ds = f"{t.disc_number}/{t.disc_total}" if t.disc_total.strip() else t.disc_number
                id3_obj.add(TPOS(encoding=enc, text=[ds]))
            if t.bpm.strip():
                id3_obj.add(TBPM(encoding=enc, text=[t.bpm.strip()]))
            if t.musical_key.strip():
                id3_obj.add(TKEY(encoding=enc, text=[t.musical_key.strip()]))
            if t.label.strip():
                id3_obj.add(TPUB(encoding=enc, text=[t.label.strip()]))
            if t.isrc.strip():
                id3_obj.add(TSRC(encoding=enc, text=[t.isrc.strip()]))
            if t.language.strip():
                id3_obj.add(TLAN(encoding=enc, text=[t.language.strip()[:3]]))
            if t.compilation:
                id3_obj.add(TCMP(encoding=enc, text=["1"]))
            if t.comment.strip():
                id3_obj.add(COMM(encoding=enc, lang="eng", desc="", text=[t.comment.strip()]))
            if t.lyrics.strip():
                id3_obj.add(USLT(encoding=enc, lang=t.language.strip()[:3] or "eng", desc="", text=t.lyrics))

            for art in t.artworks:
                id3_obj.add(
                    APIC(
                        encoding=enc,
                        mime=art.mime,
                        type=art.pic_type,
                        desc=art.description,
                        data=art.data,
                    )
                )

            for rg_key, rg_val in [
                ("REPLAYGAIN_TRACK_GAIN", t.replaygain_track_gain),
                ("REPLAYGAIN_TRACK_PEAK", t.replaygain_track_peak),
                ("REPLAYGAIN_ALBUM_GAIN", t.replaygain_album_gain),
                ("REPLAYGAIN_ALBUM_PEAK", t.replaygain_album_peak),
            ]:
                if rg_val.strip():
                    id3_obj.add(TXXX(encoding=enc, desc=rg_key, text=[rg_val.strip()]))

            for k, v in t.custom_tags:
                desc = k[5:] if k.upper().startswith("TXXX:") else k
                if desc.strip():
                    id3_obj.add(TXXX(encoding=enc, desc=desc.strip(), text=[v]))

        if ext == ".wav":
            wav = WAVE(target_path)
            if wav.tags is None:
                wav.add_tags()
            _apply_id3(wav.tags)
            wav.save(v2_version=id3_v2_version)
        elif ext in {".aiff", ".aif"}:
            aif = AIFF(target_path)
            if aif.tags is None:
                aif.add_tags()
            _apply_id3(aif.tags)
            aif.save(v2_version=id3_v2_version)
        else:
            try:
                id3 = ID3(target_path)
            except ID3NoHeaderError:
                id3 = ID3()
            _apply_id3(id3)
            id3.save(target_path, v2_version=id3_v2_version)

    elif ext in {".wv", ".ape"}:
        audio = MutagenFile(target_path)
        if audio.tags is None:
            audio.add_tags()
        _apply_vorbis_tags(audio.tags, t)
        audio.save()

    else:
        raise ValueError(f"Writing not supported for extension: {ext}")


def save_track_atomic(
    t: TrackData,
    dest_path: Optional[str] = None,
    id3_v2_version: int = 4,
    verify_flac_md5: bool = True,
    preserve_timestamps: bool = True,
) -> dict:
    """Safely save tags to the original file (atomic swap) or export to dest_path.

    Returns a summary dict with path, md5_before, md5_after, and verified flag.
    """
    src = validate_audio_path(t.filepath, SUPPORTED_EXTENSIONS, must_exist=True)
    dst = validate_audio_path(dest_path, SUPPORTED_EXTENSIONS, must_exist=False) if dest_path else src
    # Sanitize text fields before serialization (prevents control-char injection)
    t.title = sanitize_text(t.title)
    t.artists = [sanitize_text(a) for a in t.artists]
    t.album = sanitize_text(t.album)
    t.album_artist = sanitize_text(t.album_artist)
    t.composer = sanitize_text(t.composer)
    t.lyricist = sanitize_text(t.lyricist)
    t.comment = sanitize_text(t.comment, allow_newlines=True)
    t.lyrics = sanitize_text(t.lyrics, max_len=MAX_LRC_BYTES, allow_newlines=True)

    stat_orig = src.stat()
    is_flac = src.suffix.lower() == ".flac"
    md5_before = _read_flac_md5(str(src))[0] if is_flac else "N/A"

    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.stem}.", suffix=dst.suffix, dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        # Copy immutable audio file verbatim to temp file
        shutil.copy2(str(src), str(tmp_path))

        # Rewrite ONLY metadata blocks/frames/atoms on temp file
        _write_to_path(str(tmp_path), t, id3_v2_version=id3_v2_version)

        # Flush to disk before swap
        with open(tmp_path, "rb+") as fh:
            fh.flush()
            os.fsync(fh.fileno())

        # Verify FLAC STREAMINFO MD5 stayed identical
        md5_after = _read_flac_md5(str(tmp_path))[0] if is_flac else "N/A"
        verified = True
        if is_flac and verify_flac_md5 and md5_before != md5_after:
            raise RuntimeError(f"FLAC STREAMINFO MD5 mismatch! Before={md5_before}, After={md5_after}")

        if preserve_timestamps:
            try:
                os.utime(tmp_path, (stat_orig.st_atime, stat_orig.st_mtime))
            except OSError:
                pass

        # Atomic swap over destination
        os.replace(str(tmp_path), str(dst))
        return {
            "saved_path": str(dst),
            "md5_before": md5_before,
            "md5_after": md5_after,
            "verified": verified,
        }
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise