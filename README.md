<img width="1280" height="520" alt="tagforge_banner" src="https://github.com/user-attachments/assets/15f5587c-4afa-40f0-a298-643c72515d5a" />

# TagForge — Lossless Music Tag & LRC Studio

A lightweight, **zero-database Windows desktop music tag & synced LRC editor** built with **PySide6 (Qt6)**, **`mutagen`**, and **`Pillow`** — designed as the official companion tag editor for **[EQ Player](https://github.com/Pokemonarmy360/EQ-Player)**. Edit metadata, multi-role artwork (**Song, Album, Artist, Composer**), custom raw tags, and **millisecond-precise synced `.lrc` lyrics** across **FLAC, MP3, M4A/MP4/ALAC, OGG Vorbis, Opus, WAV, AIFF, WavPack, and APE** without ever decoding or re-encoding your audio stream.

> ⚡ **Don't want to mess with Python or `.py` files?**
> Skip all setup and head straight to the **[Releases (V1.0.1)](https://github.com/Pokemonarmy360/TagForge/releases/tag/V1.0.1)** page to download the standalone **`TagForge`** build — ready to use right out of the box!

---

## 🎯 Project Goal

The goal of **TagForge** is to make music tagging fast, safe, and effortless — **one file in, one lossless atomically saved file out**, with zero database clutter and zero audio re-encoding. Drop in a file, auto-fill missing details, grab crisp artwork and synced lyrics with **iTunes-first** lookup, tweak timestamps down to the exact millisecond while listening live, and save cleanly.

This is an independent, **solo-created open-source project** built by [@Pokemonarmy360](https://github.com/Pokemonarmy360) with **Google Antigravity** *(Paid)*.

---

## ✨ Key Features (v1.0.1)

- **🔒 Lossless, Atomic Tag Engine (`core/tagger.py`):** Edits **only** metadata blocks/frames/atoms via **`mutagen`** — audio frames are never re-encoded. Writes safely to a temp file, flushes with `fsync()`, verifies **FLAC `STREAMINFO` MD5** integrity, and swaps atomically with `os.replace()`. Supports **Save (In Place)** and **Export As…** across **FLAC, MP3 (ID3v2.3/2.4), M4A/MP4/ALAC, OGG Vorbis, Opus, WAV (`RIFF id3` chunk), AIFF (`IFF ID3` chunk), WavPack, and APE**.
- **🧠 Smart Filename Recognition (`core/parser.py`):** Automatically parses industry-standard filenames (e.g., `IBDY - Who's Ready for Tomorrow.flac`, `01 - Artist - Title.flac`, `1-04. Simon & Garfunkel - The Sound of Silence.flac`) to fill blank **Title**, **Artist**, **Track #**, and **Disc #** fields without ever overwriting real embedded tags or breaking `&` / `,`.
- **🌐 iTunes-First Multi-Source Online Lookup (`core/lookup.py`):** Free, no-API-key dropdown selectors for every lookup:
  - **Fetch Details** *(in the metadata panel)*: `Auto (iTunes → Deezer → MusicBrainz)` — fills **only empty fields** (title, artist, album, album artist, composer, genre, year/date, track/disc totals, BPM, label, ISRC).
  - **Artwork** (`Song`, `Album`, `Artist`, `Composer`): `iTunes` → `Deezer` → `Cover Art Archive` / `Wikipedia` / `MusicBrainz + Wikimedia`.
  - **Lyrics**: `LRCLIB (Exact Synced)` → `LRCLIB (Search Synced)` → `lyrics.ovh (Plain)` → `LRCLIB (Plain Only)`.
- **🎤 Dual-Panel Lyrics & LRC Studio (`core/lrc.py` + `app.py`):** Draggable split view pairing a **copy-pasteable Raw LRC editor** (left) with **live Editable Timeline Rows** (right). Includes built-in **Play / Pause** preview player (`QtMultimedia`), **40 Hz millisecond seek bar (`mm:ss.xxx`)**, **live theme-colored active row highlight + auto-scroll**, **`Stamp Row`**, per-line **`-0.5 / -0.1 / +0.1 / +0.5`** nudge buttons, global offset shifter (baked into lines), `Auto Headers`, `Strip Timestamps`, `Validate LRC`, `Sort by Time`, and `.lrc` import/export.
- **↩️ Revert to Original Controls (`app.py`):** Dedicated **Revert to Original** buttons in all three editing panels — **Metadata / Tags**, **Artwork (`Song`, `Album`, `Artist`, `Composer`)**, and **Lyrics / LRC Studio** — restore the exact embedded values loaded from the file (and refresh automatically after an in-place save).
- **🖼️ Multi-Role Artwork Manager & Adaptive Themes (`theme.py`):** Rounded/circular dashed drag-and-drop preview with **EQ Player-style color-coded status pill badges** (`Searching…`, `Failed`, `From iTunes`, `Embedded`, `New Local Image`) and **5 themes** tucked neatly under the **`⚙` Settings** menu (**Black Glass**, **White Glass**, **Black Neon Green**, **Black Neon Orange**, **Low Performance**) with cover-adaptive accents.
- **🛡️ Security Hardening (`core/security.py`):** HTTPS-only **TLS 1.2+** with strict domain allowlist checked across every HTTP redirect hop, hard download size caps (2 MB JSON, 1 MB LRC, 15 MB image), **64 MP Pillow decompression-bomb guard** + format verification, symlink & path-traversal protection, and ASCII control-character sanitization. Zero `eval`, `exec`, `pickle`, `subprocess`, or embedded secret keys.
- **🔬 Custom Tags & Tech / FLAC MD5 Inspector:** Editable raw key-value tag table (Vorbis comments, ID3 `TXXX`, MP4 freeform atoms) plus read-only codec, sample rate, bit depth, bitrate, duration, `PADDING` size, and **FLAC `STREAMINFO` MD5** checksum view.

---

## 📁 Repository Structure

<details open>
<summary><b>📦 <code>V1.0.1/</code></b> — Revert to Original buttons, WAV/AIFF chunk fix &amp; custom tag deletion (<code>v1.0.1</code>)</summary>

<br />

| File | Description |
| :--- | :--- |
| [`V1.0.1/app.py`](V1.0.1/app.py) | Main PySide6 glass UI, dual-panel LRC Studio, built-in `mm:ss.xxx` audio preview player, **Revert to Original** buttons in Metadata, Artwork &amp; Lyrics panels, `⚙` theme menu, Windows taskbar AppUserModelID &amp; frozen-EXE icon lookup |
| [`V1.0.1/theme.py`](V1.0.1/theme.py) | 5 EQ Player-inspired themes (**Black Glass**, tuned **White Glass**, **Black Neon Green**, **Black Neon Orange**, **Low**), WCAG contrast-checked adaptive accents &amp; stylesheet builder |
| [`V1.0.1/core/tagger.py`](V1.0.1/core/tagger.py) | Lossless, atomic `mutagen` tag reader/writer for FLAC, MP3, M4A/MP4/ALAC, OGG, Opus, WAV (`RIFF id3` chunk), AIFF (`IFF ID3` chunk), WV &amp; APE with FLAC `STREAMINFO` MD5 verification &amp; **Export As…** |
| [`V1.0.1/core/lookup.py`](V1.0.1/core/lookup.py) | iTunes-first multi-source online fetcher for Track Details, Song/Album/Artist/Composer Artwork &amp; Synced/Plain Lyrics |
| [`V1.0.1/core/lrc.py`](V1.0.1/core/lrc.py) | Standard &amp; Enhanced (A2) LRC parser (`.`/`:`/`,`/whole-sec/`hh:mm:ss.xx` + UTF-8 BOM), validator, baked offset shifter, header auto-filler &amp; timestamp stripper |
| [`V1.0.1/core/parser.py`](V1.0.1/core/parser.py) | Industry-standard filename recognition parser (`Artist - Title`, `01 - Artist - Title`, `1-04. Artist - Title`, etc.) |
| [`V1.0.1/core/security.py`](V1.0.1/core/security.py) | TLS 1.2+ context, HTTPS + host allowlist redirect guard, byte/pixel-bomb limits, symlink/path-traversal guards &amp; input sanitization |
| [`V1.0.1/core/models.py`](V1.0.1/core/models.py) | Shared dataclasses (`TrackData`, `ArtworkData`, `TechInfo`) &amp; standard ID3/FLAC picture type mappings |
| [`V1.0.1/tests/test_core.py`](V1.0.1/tests/test_core.py) | Automated unit tests for LRC parsing/shifting/validation, filename recognition &amp; security guards |
| [`V1.0.1/requirements.txt`](V1.0.1/requirements.txt) | Python dependencies (`PySide6`, `mutagen`, `Pillow`) |
| [`V1.0.1/version_info.txt`](V1.0.1/version_info.txt) | Windows EXE version metadata (`1.0.1.0`) |
| [`V1.0.1/build_v1.ps1`](V1.0.1/build_v1.ps1) | Clean PyInstaller `--onedir --noupx` build script with `icon.ico` &amp; SHA-256 checksum output |
| [`V1.0.1/icon.ico`](V1.0.1/icon.ico) / [`icon.png`](V1.0.1/icon.png) | Ultra-minimalist black squircle companion icon matching **EQ Player** *(put your local icon files here before building)* |

</details>

<details>
<summary><b>📦 <code>V1.0.0/</code></b> — Initial modular lossless music tag &amp; LRC studio (<code>v1.0.0</code>)</summary>

<br />

| File | Description |
| :--- | :--- |
| [`V1.0.0/app.py`](V1.0.0/app.py) | Main PySide6 glass UI, dual-panel LRC Studio, built-in `mm:ss.xxx` audio preview player, `⚙` theme menu, Windows taskbar AppUserModelID &amp; frozen-EXE icon lookup |
| [`V1.0.0/theme.py`](V1.0.0/theme.py) | 5 EQ Player-inspired themes (**Black Glass**, tuned **White Glass**, **Black Neon Green**, **Black Neon Orange**, **Low**), WCAG contrast-checked adaptive accents &amp; stylesheet builder |
| [`V1.0.0/core/tagger.py`](V1.0.0/core/tagger.py) | Lossless, atomic `mutagen` tag reader/writer with FLAC `STREAMINFO` MD5 verification &amp; **Export As…** |
| [`V1.0.0/core/lookup.py`](V1.0.0/core/lookup.py) | iTunes-first multi-source online fetcher for Track Details, Song/Album/Artist/Composer Artwork &amp; Synced/Plain Lyrics |
| [`V1.0.0/core/lrc.py`](V1.0.0/core/lrc.py) | Standard &amp; Enhanced (A2) LRC parser, validator, baked offset shifter, header auto-filler &amp; timestamp stripper |
| [`V1.0.0/core/parser.py`](V1.0.0/core/parser.py) | Industry-standard filename recognition parser |
| [`V1.0.0/core/security.py`](V1.0.0/core/security.py) | TLS 1.2+ context, HTTPS + host allowlist redirect guard, byte/pixel-bomb limits &amp; input sanitization |
| [`V1.0.0/core/models.py`](V1.0.0/core/models.py) | Shared dataclasses (`TrackData`, `ArtworkData`, `TechInfo`) &amp; picture type mappings |
| [`V1.0.0/tests/test_core.py`](V1.0.0/tests/test_core.py) | Automated unit tests for LRC parsing/shifting/validation, filename recognition &amp; security guards |
| [`V1.0.0/requirements.txt`](V1.0.0/requirements.txt) | Python dependencies (`PySide6`, `mutagen`, `Pillow`) |
| [`V1.0.0/version_info.txt`](V1.0.0/version_info.txt) | Windows EXE version metadata (`1.0.0.0`) |
| [`V1.0.0/build_v1.ps1`](V1.0.0/build_v1.ps1) | Clean PyInstaller `--onedir --noupx` build script with `icon.ico` &amp; SHA-256 checksum output |

</details>

---

## 📦 Versions

### **v1.0.1 (`V1.0.1/`) — Revert to Original Controls & Container Safety Fixes**

#### ✨ Added
- **Revert to Original — Metadata / Tags Panel:** Restores all 21 tag fields, `Part of compilation`, and `Comment` back to the true embedded values loaded from the file (before any filename auto-parse), cancels pending `Fetch Details` requests, and resets the status pill to `Idle`.
- **Revert to Original — Artwork Panel (`Song`, `Album`, `Artist`, `Composer`):** Restores the active artwork role back to the original embedded picture (or clears it if none was embedded), updates the cover-adaptive accent when reverting `Song`, and only cancels an in-flight fetch if it belongs to the tab being reverted.
- **Revert to Original — Lyrics / LRC Studio Panel:** Restores both the Raw LRC editor and live Editable Timeline Rows back to the original embedded lyrics, cancels pending lyrics fetches, and restores badge & mode readout.
- **In-Place Save Original Refresh:** Re-snapshots normalized tag values (no trailing `;`), artwork, lyrics, and header `Embedded:` summary after saving in place.

#### 🐛 Fixed
- **WAV / AIFF Header Preservation (`core/tagger.py`):** Switched `.wav` and `.aiff`/`.aif` tagging from raw `ID3().save()` (which overwrote `RIFF`/`FORM` at byte 0) to `mutagen.wave.WAVE` and `mutagen.aiff.AIFF` chunk-based ID3 tagging.
- **Custom Tag Deletion (`core/tagger.py`):** Removed custom `----:com.apple.iTunes:` atoms (MP4/M4A/ALAC) and non-ReplayGain `TXXX` frames (ID3) are now properly deleted before rewriting.

#### How to Install / Run v1.0.1
- **Option 1 — Windows `.exe`:** Download from **[GitHub Releases (`V1.0.1`)](https://github.com/Pokemonarmy360/TagForge/releases/tag/V1.0.1)** *(no Python required)*.
- **Option 2 — Run from Python Source:**
  *(Keep all files inside `V1.0.1/` together in the same folder.)*
```powershell
python -m pip install -r V1.0.1/requirements.txt
python V1.0.1/app.py
```

#### Build Windows Executable (Optional)
```powershell
cd V1.0.1
.\build_v1.ps1
```

---

### **v1.0.0 (`V1.0.0/`) — Base Release: Lossless Tag Engine, Dual-Panel LRC Studio, Multi-Source Lookup & Glass UI**

#### ✨ Features Added
- **Modular 9-File Python Architecture (`V1.0.0/`):** Cleanly separated into `app.py`, `theme.py`, `core/tagger.py`, `core/lookup.py`, `core/lrc.py`, `core/parser.py`, `core/security.py`, `core/models.py`, and `tests/test_core.py` with zero database required.
- **Full Cross-Format Lossless Tagging (`V1.0.0/core/tagger.py`):** Reads & writes core metadata, multi-value artists/genres, album artist, composer, lyricist, track/disc totals, BPM, musical key, label/publisher, ISRC, language, compilation flag, ReplayGain, comments, custom/raw tags, multi-role artwork (`type=3/4/7/8/11`), and lyrics across **FLAC, MP3 (`ID3v2.3` / `ID3v2.4`), M4A/MP4/ALAC, OGG Vorbis, Opus, WAV, AIFF, WavPack, and APE**.
- **Atomic Safe Writes & FLAC MD5 Verification:** Copies to a same-directory temp file, rewrites only metadata, calls `fsync()`, checks **FLAC `STREAMINFO` MD5** is unchanged, preserves file timestamps, and swaps atomically via `os.replace()`. Supports both **Save (In Place)** and **Export As…** (tagged copy).
- **Smart Filename Recognition & `Embedded:` Banner (`V1.0.0/core/parser.py`):** Auto-fills missing Title, Artist, Track #, and Disc # from patterns like `IBDY - Who's Ready for Tomorrow.flac` while clearly displaying which tags, artwork, and lyrics are already embedded in the file. Includes a one-click **`From Filename`** button.
- **iTunes-First Online Auto-Lookup (`V1.0.0/core/lookup.py`):**
  - **`Fetch Details`** inside the metadata card with source dropdown (`Auto (iTunes → Deezer → MB)`, `iTunes`, `Deezer`, `MusicBrainz`) — fills **only empty fields**.
  - **Multi-Role Artwork** (`Song`, `Album`, `Artist`, `Composer`) with editable query box, source dropdown, and color-coded status pill badges (`Searching…`, `Failed` + `Retry`, `From iTunes`, `Embedded`, `New Local Image`).
  - **Lyrics Search** (`Auto`, `LRCLIB Exact`, `LRCLIB Search`, `lyrics.ovh`, `LRCLIB Plain`) with one-click sidecar `.lrc` export.
- **Dual-Panel LRC Studio with Live Millisecond Preview (`V1.0.0/core/lrc.py` + `app.py`):**
  - Side-by-side copy-pasteable **Raw LRC** (`Paste LRC` / `Copy LRC`) synced live with **Editable Timeline Rows** (`-0.5 / -0.1 / +0.1 / +0.5` per-line nudges, inline time/text editing, `+ Add Line`, `Sort by Time`, `Validate LRC`, `Auto Headers`, `Strip Timestamps`).
  - Built-in **Play / Pause** preview player (`QtMultimedia`) with **40 Hz `mm:ss.xxx` seek bar**, **live theme-colored active row highlight + auto-scroll**, **`Stamp Row`**, and automatic Windows file-lock handoff during in-place save.
- **5 EQ Player Glass Themes & `⚙` Settings Menu (`V1.0.0/theme.py`):** Features **Black Glass**, refined high-contrast **White Glass**, **Black Neon Green**, **Black Neon Orange**, and **Low (Performance)** with adaptive accents from cover art.
- **Security Hardening (`V1.0.0/core/security.py`):** Strict TLS 1.2+, HTTPS-only domain allowlist validated on redirects, hard JSON/LRC/image size caps, 64 MP Pillow pixel-bomb protection, path-traversal/symlink guards, and control-character sanitization.

#### How to Install / Run v1.0.0
- **Option 1 — Windows `.exe`:** Download from **[GitHub Releases (`V1.0.0`)](https://github.com/Pokemonarmy360/TagForge/releases/tag/V1.0.0)** *(no Python required)*.
- **Option 2 — Run from Python Source:**
  *(Keep all files inside `V1.0.0/` together in the same folder.)*
```powershell
python -m pip install -r V1.0.0/requirements.txt
python V1.0.0/app.py
```

#### Build Windows Executable (Optional)
```powershell
cd V1.0.0
.\build_v1.ps1
```

---

## 👨‍💻 Creator & Tools

- **Solo Creator:** [@Pokemonarmy360](https://github.com/Pokemonarmy360) — Concept, design, testing, and direction.
- **AI Tool Used:**
  - **Google Antigravity** *(Paid)* ([Google on GitHub](https://github.com/google)) — Primary agentic coding environment

---

## 💖 Support / Contact

Want to test builds, share feedback, or support this project? Connect directly:

[![GitHub](https://img.shields.io/badge/GitHub-Pokemonarmy360-%23121011.svg?style=flat&logo=github&logoColor=white)](https://github.com/Pokemonarmy360) [![Instagram](https://img.shields.io/badge/Instagram-Pokemonarmy360-%23E4405F.svg?style=flat&logo=instagram&logoColor=white)](https://www.instagram.com/pokemonarmy360/) [![Discord](https://img.shields.io/badge/Discord-Pokemonarmy360%20Server-%235865F2.svg?style=flat&logo=discord&logoColor=white)](https://discord.gg/gxNmbHDCXB)

- 🐙 **GitHub:** [@Pokemonarmy360](https://github.com/Pokemonarmy360)
- 📸 **Instagram:** [Pokemonarmy360](https://www.instagram.com/pokemonarmy360/)
- 💬 **Discord Server:** [Pokemonarmy360](https://discord.gg/gxNmbHDCXB)
