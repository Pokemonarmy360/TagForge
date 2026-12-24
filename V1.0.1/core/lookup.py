"""Multi-source online artwork & lyrics lookup (proven EQPlayer V5.5 endpoints).

Zero extra dependencies (pure Python urllib):
  - Release Art (Song/Album) : iTunes (1000x1000) -> Cover Art Archive -> Deezer (strict + fallback)
  - Person Art (Artist/Comp) : Deezer -> MusicBrainz/Wikidata/Wikimedia -> Wikipedia REST -> iTunes
  - Lyrics                   : LRCLIB Exact -> LRCLIB Search (scored) -> lyrics.ovh -> LRCLIB Plain
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import List, Tuple

from .security import (
    MAX_IMAGE_BYTES,
    MAX_JSON_BYTES,
    build_tls_context,
    safe_inspect_image,
    validate_remote_url,
)

_TLS_CTX = build_tls_context()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validates every HTTP redirect target against the HTTPS + host allowlist."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        validate_remote_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


_SAFE_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=_TLS_CTX),
    _SafeRedirectHandler(),
)

_MB_UA = "TagForge/1.0 (https://github.com/local/tagforge)"
_DEEZER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TagForge/1.0"
_MB_MIN_INTERVAL = 1.05
TIMEOUT_SEC = 8.0

ART_SOURCES_RELEASE: Tuple[Tuple[str, str], ...] = (
    ("auto", "Auto (All Sources)"),
    ("itunes", "iTunes"),
    ("deezer", "Deezer"),
    ("coverart", "Cover Art Archive"),
)

ART_SOURCES_PERSON: Tuple[Tuple[str, str], ...] = (
    ("auto", "Auto (All Sources)"),
    ("itunes", "iTunes"),
    ("deezer", "Deezer"),
    ("wikipedia", "Wikipedia"),
    ("musicbrainz", "MusicBrainz / Wikimedia"),
)

LYRICS_SOURCES: Tuple[Tuple[str, str], ...] = (
    ("auto", "Auto (All Sources)"),
    ("lrclib_exact", "LRCLIB (Exact Synced)"),
    ("lrclib_search", "LRCLIB (Search Synced)"),
    ("lyrics_ovh", "lyrics.ovh (Plain)"),
    ("lrclib_plain", "LRCLIB (Plain Only)"),
)

DETAILS_SOURCES: Tuple[Tuple[str, str], ...] = (
    ("auto", "Auto (iTunes → Deezer → MB)"),
    ("itunes", "iTunes"),
    ("deezer", "Deezer"),
    ("musicbrainz", "MusicBrainz"),
)


@dataclass
class ArtworkResult:
    data: bytes
    source_label: str
    url: str


@dataclass
class LyricsResult:
    text: str
    is_synced: bool
    source_label: str


@dataclass
class DetailsResult:
    source_label: str
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    composer: str = ""
    genre: str = ""
    year: str = ""
    track_number: str = ""
    track_total: str = ""
    disc_number: str = ""
    disc_total: str = ""
    bpm: str = ""
    musical_key: str = ""
    language: str = ""
    label: str = ""
    isrc: str = ""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _split_first_artist(artist_raw: str) -> List[str]:
    """Split strictly on ';' and NUL bytes (matching EQPlayer V5.5 — never splits '&' or ',')."""
    out: List[str] = []
    if not artist_raw or not artist_raw.strip():
        return [""]
    parts = [p.strip() for p in artist_raw.replace("\x00", ";").split(";") if p.strip()]
    if parts:
        out.append(parts[0])
    if artist_raw.strip() not in out:
        out.append(artist_raw.strip())
    return out


def _get_json(url: str, ua: str = _MB_UA, timeout: float = TIMEOUT_SEC) -> object:
    safe_url = validate_remote_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": ua, "Accept": "application/json"})
    with _SAFE_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("API response exceeded safety size limit")
    return json.loads(raw.decode("utf-8", errors="ignore"))


def _download_image(url: str, ua: str = _MB_UA, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    safe_url = validate_remote_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": ua})
    with _SAFE_OPENER.open(req, timeout=TIMEOUT_SEC) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Image exceeds 15 MB limit")
    if len(data) < 256:
        raise ValueError("Image response too small")
    # Verify real image format & decompression-bomb limits before returning bytes
    safe_inspect_image(data)
    return data


def _fetch_release_art_urls(artist: str, album: str, title: str, source: str) -> List[str]:
    q_parts = [p.strip() for p in (artist, album or title) if p and p.strip()]
    if not q_parts:
        return []
    term = " ".join(q_parts)
    norm_a = _norm(artist)

    if source == "itunes":
        entity = "album" if album.strip() else "song"
        u = f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&media=music&entity={entity}&limit=6"
        data = _get_json(u, _MB_UA)
        results = data.get("results") or [] if isinstance(data, dict) else []
        if norm_a:
            exact = [r for r in results if _norm(r.get("artistName", "")) == norm_a]
            if exact:
                results = exact
        urls = []
        for r in results:
            art = r.get("artworkUrl100") or ""
            if art.startswith("https://"):
                urls.append(art.replace("100x100bb", "1000x1000bb"))
        return urls

    if source == "deezer":
        kind_ep = "album" if album.strip() else "track"
        if album.strip() and artist.strip():
            q_expr = f'artist:"{artist.strip()}" album:"{album.strip()}"'
        elif title.strip() and artist.strip():
            q_expr = f'artist:"{artist.strip()}" track:"{title.strip()}"'
        else:
            q_expr = term
        u = f"https://api.deezer.com/search/{kind_ep}?q={urllib.parse.quote(q_expr)}&limit=5"
        data = _get_json(u, _DEEZER_UA)
        items = [it for it in (data.get("data") or []) if isinstance(it, dict)] if isinstance(data, dict) else []
        if not items:
            u2 = f"https://api.deezer.com/search/{kind_ep}?q={urllib.parse.quote(album.strip() or title.strip() or term)}&limit=5"
            data2 = _get_json(u2, _DEEZER_UA)
            items = [it for it in (data2.get("data") or []) if isinstance(data2, dict) else []] if isinstance(data2, dict) else []
        if norm_a:
            exact = [it for it in items if _norm((it.get("artist") or {}).get("name", "")) == norm_a]
            if exact:
                items = exact
        urls = []
        for it in items:
            obj = it if kind_ep == "album" else (it.get("album") or {})
            art = obj.get("cover_xl") or obj.get("cover_big") or obj.get("cover_medium") or ""
            if art:
                urls.append(art)
        if not urls and kind_ep == "album" and title.strip():
            return _fetch_release_art_urls(artist, "", title, "deezer")
        return urls

    if source == "coverart":
        rel_name = (album or title).strip()
        q = f'release:"{rel_name}"' + (f' AND artist:"{artist.strip()}"' if artist.strip() else "")
        mb_u = f"https://musicbrainz.org/ws/2/release/?query={urllib.parse.quote(q)}&fmt=json&limit=5"
        mb = _get_json(mb_u, _MB_UA)
        rels = mb.get("releases") or [] if isinstance(mb, dict) else []
        return [f"https://coverartarchive.org/release/{r['id']}/front-1200" for r in rels if r.get("id")][:4]

    return []


def _fetch_person_art_urls(name: str, source: str) -> List[str]:
    norm_q = _norm(name)
    if not norm_q:
        return []

    if source == "deezer":
        u = f"https://api.deezer.com/search/artist?q={urllib.parse.quote(name.strip())}&limit=5"
        data = _get_json(u, _DEEZER_UA)
        items = [it for it in (data.get("data") or []) if isinstance(it, dict)] if isinstance(data, dict) else []
        exact = [it for it in items if _norm(it.get("name", "")) == norm_q]
        cands = exact if exact else items[:2]
        if exact:
            cands.sort(key=lambda it: int(it.get("nb_fan") or 0), reverse=True)
        return [
            it.get("picture_xl") or it.get("picture_big") or it.get("picture_medium")
            for it in cands
            if (it.get("picture_xl") or it.get("picture_big") or it.get("picture_medium"))
        ]

    if source == "wikipedia":
        wiki_title = "_".join(name.strip().split())
        u = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(wiki_title)}"
        try:
            wdata = _get_json(u, _MB_UA)
            if isinstance(wdata, dict):
                orig = (wdata.get("originalimage") or {}).get("source") or ""
                thumb = (wdata.get("thumbnail") or {}).get("source") or ""
                if orig or thumb:
                    return [orig or thumb]
        except Exception:
            pass
        # Fallback to Wikipedia search API if exact title missed
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{name.strip()} music",
                "gsrlimit": "4",
                "prop": "pageimages",
                "piprop": "original|thumbnail",
                "pithumbsize": "700",
                "format": "json",
            }
        )
        sdata = _get_json(f"https://en.wikipedia.org/w/api.php?{params}", _MB_UA)
        pages = sdata.get("query", {}).get("pages", {}) if isinstance(sdata, dict) else {}
        urls = []
        for page in pages.values():
            src = (page.get("original") or {}).get("source") or (page.get("thumbnail") or {}).get("source")
            if src:
                urls.append(src)
        return urls

    if source == "musicbrainz":
        mb_u = f"https://musicbrainz.org/ws/2/artist/?query=artist:{urllib.parse.quote(name.strip())}&fmt=json&limit=3"
        mb = _get_json(mb_u, _MB_UA)
        match_id = ""
        for a in (mb.get("artists") or []) if isinstance(mb, dict) else []:
            if isinstance(a, dict) and _norm(a.get("name", "")) == norm_q:
                match_id = a.get("id") or ""
                break
        if not match_id:
            return []
        time.sleep(_MB_MIN_INTERVAL)
        rel_u = f"https://musicbrainz.org/ws/2/artist/{match_id}?inc=url-rels&fmt=json"
        rel_data = _get_json(rel_u, _MB_UA)
        wiki_id = ""
        for rel in (rel_data.get("relations") or []) if isinstance(rel_data, dict) else []:
            res_u = (rel.get("url") or {}).get("resource", "")
            if "wikidata.org/wiki/" in res_u:
                wiki_id = res_u.rsplit("/", 1)[-1]
                break
        if not wiki_id:
            return []
        wd = _get_json(f"https://www.wikidata.org/wiki/Special:EntityData/{wiki_id}.json", _MB_UA)
        ent = (wd.get("entities") or {}).get(wiki_id) or {} if isinstance(wd, dict) else {}
        p18 = ((ent.get("claims") or {}).get("P18") or [{}])[0]
        fname = (((p18.get("mainsnak") or {}).get("datavalue") or {}).get("value") or "")
        if fname:
            return [f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(fname.replace(' ', '_'))}?width=800"]
        return []

    if source == "itunes":
        it_u = f"https://itunes.apple.com/search?term={urllib.parse.quote(name.strip())}&entity=musicArtist&limit=3"
        it_data = _get_json(it_u, _MB_UA)
        for it in (it_data.get("results") or []) if isinstance(it_data, dict) else []:
            if _norm(it.get("artistName", "")) == norm_q and it.get("artistId"):
                alb_u = f"https://itunes.apple.com/lookup?id={it['artistId']}&entity=album&limit=1"
                adata = _get_json(alb_u, _MB_UA)
                for arow in (adata.get("results") or []) if isinstance(adata, dict) else []:
                    art = arow.get("artworkUrl100") or ""
                    if art:
                        return [art.replace("100x100bb", "800x800bb")]
        return []

    return []


def fetch_online_artwork(
    kind: str,
    name: str = "",
    artist: str = "",
    album: str = "",
    title: str = "",
    source: str = "auto",
) -> Tuple[ArtworkResult | None, str]:
    """Fetch artwork bytes from the chosen source (or full auto chain).

    Returns (ArtworkResult | None, error_message).
    """
    is_person = kind in ("artist", "composer")
    src_defs = ART_SOURCES_PERSON if is_person else ART_SOURCES_RELEASE
    label_map = dict(src_defs)
    order = [k for k, _ in src_defs if k != "auto"] if source == "auto" else ([source] if source in label_map else [])
    if not order:
        return None, "Unknown artwork source"

    last_err = ""
    for sid in order:
        try:
            urls = (
                _fetch_person_art_urls(name or artist, sid)
                if is_person
                else _fetch_release_art_urls(artist, album, title, sid)
            )
            if not urls:
                last_err = f"Not found on {label_map[sid]}"
                continue
            ua = _MB_UA if sid in ("musicbrainz", "wikipedia", "coverart") else _DEEZER_UA
            for url in urls:
                try:
                    raw = _download_image(url, ua=ua)
                    return ArtworkResult(data=raw, source_label=label_map[sid], url=url), ""
                except Exception as dl_exc:
                    last_err = f"{label_map[sid]}: {type(dl_exc).__name__}"
                    continue
        except Exception as exc:
            last_err = f"{label_map[sid]}: {type(exc).__name__}"
            continue
    return None, last_err or "No artwork found online"


def _fetch_lrclib_get(artist: str, title: str, album: str = "", duration: float = 0.0, plain_only: bool = False) -> Tuple[str, bool]:
    attempts = []
    if artist and (album or duration > 1.0):
        p = {"track_name": title, "artist_name": artist}
        if album:
            p["album_name"] = album
        if duration > 1.0:
            p["duration"] = str(int(round(duration)))
        attempts.append(p)
    p2 = {"track_name": title}
    if artist:
        p2["artist_name"] = artist
    attempts.append(p2)

    for params in attempts:
        url = f"https://lrclib.net/api/get?{urllib.parse.urlencode(params)}"
        try:
            data = _get_json(url, _MB_UA)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        if not isinstance(data, dict):
            continue
        synced = (data.get("syncedLyrics") or "").strip()
        plain = (data.get("plainLyrics") or "").strip()
        if plain_only:
            if plain:
                return plain, False
        else:
            if synced:
                return synced, True
            if plain:
                return plain, False
    return "", False


def _fetch_lrclib_search(artist: str, title: str, duration: float = 0.0, plain_only: bool = False) -> Tuple[str, bool]:
    q = f"{artist} {title}".strip() if artist else title.strip()
    if not q:
        return "", False
    items = _get_json(f"https://lrclib.net/api/search?{urllib.parse.urlencode({'q': q})}", _MB_UA)
    if not isinstance(items, list) or not items:
        return "", False
    norm_a = _norm(artist)
    scored = []
    for it in items:
        if not isinstance(it, dict):
            continue
        s_txt = (it.get("syncedLyrics") or "").strip()
        p_txt = (it.get("plainLyrics") or "").strip()
        if plain_only and not p_txt:
            continue
        if not plain_only and not s_txt and not p_txt:
            continue
        has_sync = 0 if (not plain_only and s_txt) else 1
        a_match = 0 if (norm_a and norm_a in _norm(it.get("artistName", ""))) else 1
        it_dur = float(it.get("duration") or 0.0)
        d_diff = abs(it_dur - duration) if (duration > 1.0 and it_dur > 0) else 999.0
        scored.append(((has_sync, a_match, d_diff), it))
    if not scored:
        return "", False
    scored.sort(key=lambda x: x[0])
    best = scored[0][1]
    if plain_only:
        return (best.get("plainLyrics") or "").strip(), False
    s_txt = (best.get("syncedLyrics") or "").strip()
    return (s_txt, True) if s_txt else ((best.get("plainLyrics") or "").strip(), False)


def _fetch_lyrics_ovh(artist: str, title: str) -> Tuple[str, bool]:
    if not artist or not title:
        return "", False
    url = f"https://api.lyrics.ovh/v1/{urllib.parse.quote(artist)}/{urllib.parse.quote(title)}"
    try:
        data = _get_json(url, _MB_UA)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return "", False
        raise
    txt = (data.get("lyrics") or "").replace("\r\n", "\n").strip() if isinstance(data, dict) else ""
    return (txt, False) if txt else ("", False)


def fetch_online_details(
    title: str = "",
    artist: str = "",
    album: str = "",
    source: str = "auto",
) -> Tuple[DetailsResult | None, str]:
    """Fetch track metadata details (iTunes -> Deezer -> MusicBrainz) to auto-fill empty fields."""
    title_c = (title or "").strip()
    artist_c = _split_first_artist(artist)[0] if artist else ""
    album_c = (album or "").strip()
    term = " ".join(p for p in (artist_c, title_c, album_c) if p).strip()
    if not term:
        return None, "Enter a Title and Artist first"

    norm_a = _norm(artist_c)
    norm_t = _norm(title_c)
    order = ["itunes", "deezer", "musicbrainz"] if source == "auto" else [source]
    last_err = ""

    for sid in order:
        if sid == "itunes":
            try:
                u = f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&media=music&entity=song&limit=6"
                data = _get_json(u, _MB_UA)
                items = data.get("results") or [] if isinstance(data, dict) else []
                if items:
                    items.sort(key=lambda it: (
                        0 if (norm_a and norm_a in _norm(it.get("artistName", ""))) else 1,
                        0 if (norm_t and norm_t in _norm(it.get("trackName", ""))) else 1,
                    ))
                    best = items[0]
                    return DetailsResult(
                        source_label="iTunes",
                        title=str(best.get("trackName") or ""),
                        artist=str(best.get("artistName") or ""),
                        album=str(best.get("collectionName") or ""),
                        album_artist=str(best.get("artistName") or ""),
                        genre=str(best.get("primaryGenreName") or ""),
                        year=str(best.get("releaseDate") or "")[:10],
                        track_number=str(best.get("trackNumber") or ""),
                        track_total=str(best.get("trackCount") or ""),
                        disc_number=str(best.get("discNumber") or ""),
                        disc_total=str(best.get("discCount") or ""),
                    ), ""
                last_err = "Not found on iTunes"
            except Exception as exc:
                last_err = f"iTunes: {type(exc).__name__}"

        elif sid == "deezer":
            try:
                q = f'artist:"{artist_c}" track:"{title_c}"' if (artist_c and title_c) else term
                u = f"https://api.deezer.com/search/track?q={urllib.parse.quote(q)}&limit=5"
                data = _get_json(u, _DEEZER_UA)
                items = [it for it in (data.get("data") or []) if isinstance(it, dict)] if isinstance(data, dict) else []
                if items:
                    best = items[0]
                    bpm = best.get("bpm")
                    alb = best.get("album") or {}
                    return DetailsResult(
                        source_label="Deezer",
                        title=str(best.get("title") or ""),
                        artist=str((best.get("artist") or {}).get("name") or ""),
                        album=str(alb.get("title") or ""),
                        album_artist=str((best.get("artist") or {}).get("name") or ""),
                        year=str(alb.get("release_date") or "")[:10],
                        track_number=str(best.get("track_position") or ""),
                        disc_number=str(best.get("disk_number") or ""),
                        bpm=str(int(round(bpm))) if bpm and bpm > 0 else "",
                        isrc=str(best.get("isrc") or ""),
                    ), ""
                last_err = "Not found on Deezer"
            except Exception as exc:
                last_err = f"Deezer: {type(exc).__name__}"

        elif sid == "musicbrainz":
            try:
                q_parts = []
                if title_c:
                    q_parts.append(f'recording:"{title_c}"')
                if artist_c:
                    q_parts.append(f'artist:"{artist_c}"')
                u = f"https://musicbrainz.org/ws/2/recording/?query={urllib.parse.quote(' AND '.join(q_parts))}&fmt=json&limit=3"
                data = _get_json(u, _MB_UA)
                recs = data.get("recordings") or [] if isinstance(data, dict) else []
                if recs:
                    best = recs[0]
                    rels = best.get("releases") or []
                    rel = rels[0] if rels else {}
                    isrcs = best.get("isrcs") or []
                    artists_list = [ac.get("name", "") for ac in (best.get("artist-credit") or []) if isinstance(ac, dict) and ac.get("name")]
                    label_name = ""
                    if rel.get("label-info"):
                        label_name = ((rel["label-info"][0] or {}).get("label") or {}).get("name", "")
                    return DetailsResult(
                        source_label="MusicBrainz",
                        title=str(best.get("title") or ""),
                        artist="; ".join(artists_list),
                        album=str(rel.get("title") or ""),
                        year=str(rel.get("date") or "")[:10],
                        label=str(label_name),
                        isrc=str(isrcs[0]) if isrcs else "",
                    ), ""
                last_err = "Not found on MusicBrainz"
            except Exception as exc:
                last_err = f"MusicBrainz: {type(exc).__name__}"

    return None, last_err or "No details found online"


def fetch_online_lyrics(
    artist: str = "",
    title: str = "",
    album: str = "",
    duration: float = 0.0,
    source: str = "auto",
) -> Tuple[LyricsResult | None, str]:
    """Fetch synced or plain lyrics from LRCLIB / lyrics.ovh using EQPlayer V5.5's exact scoring."""
    title_c = (title or "").strip()
    album_c = (album or "").strip()
    if not title_c:
        return None, "Enter a song title first"

    artist_cands = _split_first_artist(artist)
    order = ["lrclib_exact", "lrclib_search", "lyrics_ovh"] if source == "auto" else [source]
    short_labels = {
        "lrclib_exact": "LRCLIB Exact",
        "lrclib_search": "LRCLIB Search",
        "lyrics_ovh": "lyrics.ovh",
        "lrclib_plain": "LRCLIB Plain",
    }

    fallback_plain: Tuple[str, str] | None = None
    last_err = ""
    for sid in order:
        label = short_labels.get(sid, sid)
        for art in artist_cands:
            try:
                if sid == "lrclib_exact":
                    txt, is_sync = _fetch_lrclib_get(art, title_c, album_c, duration, plain_only=False)
                elif sid == "lrclib_search":
                    txt, is_sync = _fetch_lrclib_search(art, title_c, duration, plain_only=False)
                elif sid == "lrclib_plain":
                    txt, is_sync = _fetch_lrclib_search(art, title_c, duration, plain_only=True)
                elif sid == "lyrics_ovh":
                    txt, is_sync = _fetch_lyrics_ovh(art, title_c)
                else:
                    continue
                if txt:
                    if is_sync or source != "auto":
                        return LyricsResult(text=txt, is_synced=is_sync, source_label=label), ""
                    if fallback_plain is None:
                        fallback_plain = (txt, label)
                    break
            except Exception as exc:
                last_err = f"{label}: {type(exc).__name__}"
                continue
    if fallback_plain:
        return LyricsResult(text=fallback_plain[0], is_synced=False, source_label=fallback_plain[1]), ""
    return None, last_err or "No lyrics found online"