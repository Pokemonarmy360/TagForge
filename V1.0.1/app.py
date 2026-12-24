"""TagForge — Standalone Lossless Music Tag & LRC Editor (PySide6).

Styled directly after EQPlayer V5.5's glass theme system with:
  - No database required (one file in, one lossless atomically saved file out)
  - 5 EQPlayer themes (Black Glass, White Glass, Neon Green, Neon Orange, Low)
  - Adaptive accent color extracted from the track's cover art
  - Drag-and-drop rounded/circular artwork preview (Song, Album, Artist, Composer)
  - Proven multi-source online fetch (iTunes, Deezer, Cover Art Archive, Wikipedia,
    MusicBrainz/Wikimedia, LRCLIB Exact/Search/Plain, lyrics.ovh)
  - Full Lyrics & LRC Studio (shift, auto-headers, strip, validate, import/export .lrc)
  - Custom/raw tags + Read-only Tech & FLAC STREAMINFO MD5 integrity inspector
"""

from __future__ import annotations

import io
import os
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional

from PIL import Image
from PySide6.QtCore import QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core import lrc, lookup, parser, tagger
from core.models import ArtworkData, TrackData
from theme import THEMES, Palette

_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_ART_TAB_TYPES = {
    "song": (3, "Front Cover", False),
    "album": (4, "Back Cover", False),
    "artist": (8, "Artist", True),
    "composer": (11, "Composer", True),
}


def _fmt_duration(sec: float) -> str:
    s = max(0, int(round(sec)))
    return f"{s // 60}:{s % 60:02d}"


def _fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def _dominant_rgb(image_bytes: bytes) -> Optional[tuple[int, int, int]]:
    try:
        im = Image.open(io.BytesIO(image_bytes)).convert("RGB").resize((24, 24))
        pixels = list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())
        if not pixels:
            return None
        r = sum(p[0] for p in pixels) // len(pixels)
        g = sum(p[1] for p in pixels) // len(pixels)
        b = sum(p[2] for p in pixels) // len(pixels)
        return (r, g, b)
    except Exception:
        return None


def _rounded_pixmap(src_pm: QPixmap, size_px: int, radius: int = 18, circular: bool = False) -> QPixmap:
    if src_pm.isNull():
        return QPixmap()
    scaled = src_pm.scaled(size_px, size_px, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    sx = max(0, (scaled.width() - size_px) // 2)
    sy = max(0, (scaled.height() - size_px) // 2)
    cropped = scaled.copy(sx, sy, size_px, size_px)
    out = QPixmap(size_px, size_px)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    if circular:
        path.addEllipse(QRectF(0, 0, size_px, size_px))
    else:
        path.addRoundedRect(QRectF(0, 0, size_px, size_px), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, cropped)
    p.end()
    return out


class DropArtworkPreview(QWidget):
    """EQPlayer V5.5 style dashed drag-and-drop rounded/circular artwork preview."""

    fileDropped = Signal(str)
    clicked = Signal()

    def __init__(self, size_px: int = 230, circular: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._size_px = size_px
        self._circular = circular
        self._pixmap = QPixmap()
        self._empty_text = "Drop image or click\nto attach artwork"
        self._drag_hover = False
        self._accent = QColor("#1DB9C3")
        self._is_dark = True
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size_px + 12, size_px + 12)

    def configure(self, circular: bool) -> None:
        self._circular = circular
        self.update()

    def set_theme(self, accent_hex: str, is_dark: bool) -> None:
        self._accent = QColor(accent_hex)
        self._is_dark = is_dark
        self.update()

    def set_pixmap(self, pm: QPixmap, empty_text: str = "Drop image or click\nto attach artwork") -> None:
        self._pixmap = pm
        self._empty_text = empty_text
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)

    def dragEnterEvent(self, e) -> None:
        md = e.mimeData()
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile() and u.toLocalFile().lower().endswith(_IMG_EXTS):
                    self._drag_hover = True
                    self.update()
                    e.acceptProposedAction()
                    return

    def dragLeaveEvent(self, _e) -> None:
        self._drag_hover = False
        self.update()

    def dropEvent(self, e) -> None:
        self._drag_hover = False
        self.update()
        for u in e.mimeData().urls():
            if u.isLocalFile():
                fp = u.toLocalFile()
                if fp.lower().endswith(_IMG_EXTS) and os.path.isfile(fp):
                    self.fileDropped.emit(fp)
                    e.acceptProposedAction()
                    return

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        outer = QRectF(2.0, 2.0, self.width() - 4.0, self.height() - 4.0)
        inner = QRectF(6.0, 6.0, self._size_px, self._size_px)
        rad = 18.0

        if self._drag_hover:
            pen_col = self._accent
            fill_col = QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 30)
        else:
            pen_col = QColor(255, 255, 255, 62) if self._is_dark else QColor(20, 26, 36, 56)
            fill_col = QColor(255, 255, 255, 10) if self._is_dark else QColor(20, 26, 36, 12)

        p.setBrush(fill_col)
        p.setPen(QPen(pen_col, 1.5, Qt.DashLine))
        if self._circular:
            p.drawEllipse(outer)
        else:
            p.drawRoundedRect(outer, rad + 3.0, rad + 3.0)

        if not self._pixmap.isNull():
            rnd = _rounded_pixmap(self._pixmap, self._size_px, radius=int(rad), circular=self._circular)
            p.drawPixmap(int(inner.x()), int(inner.y()), rnd)
            p.setBrush(Qt.NoBrush)
            ring_col = QColor(255, 255, 255, 48) if self._is_dark else QColor(20, 26, 36, 36)
            p.setPen(QPen(ring_col, 1.0))
            if self._circular:
                p.drawEllipse(inner)
            else:
                p.drawRoundedRect(inner, rad, rad)
        else:
            p.setPen(QColor("#b7c2ce") if self._is_dark else QColor("#4d5866"))
            f = p.font()
            f.setPointSize(10)
            f.setBold(True)
            p.setFont(f)
            p.drawText(inner, Qt.AlignCenter | Qt.TextWordWrap, self._empty_text)
        p.end()


class PyTagWindow(QMainWindow):
    artFetchDone = Signal(int, str, object, str)     # req_id, tab, ArtworkResult|None, err
    lyricsFetchDone = Signal(int, object, str)        # req_id, LyricsResult|None, err
    detailsFetchDone = Signal(int, object, str)       # req_id, DetailsResult|None, err

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("TagForge v1.0.1 — Lossless Music Tag & LRC Editor")
        self.resize(1120, 760)
        self.setMinimumSize(920, 620)
        self.setAcceptDrops(True)

        self.palette_mgr = Palette("black_glass", self)
        self.palette_mgr.changed.connect(self._apply_theme)

        self.track: Optional[TrackData] = None
        self._active_page = "info"
        self._active_art_tab = "song"
        self._art_slots: Dict[str, Optional[ArtworkData]] = {k: None for k in _ART_TAB_TYPES}
        self._art_badge_state: Dict[str, str] = {k: "None" for k in _ART_TAB_TYPES}
        self._orig_art_slots: Dict[str, Optional[ArtworkData]] = {k: None for k in _ART_TAB_TYPES}
        self._orig_art_badge_state: Dict[str, str] = {k: "None" for k in _ART_TAB_TYPES}
        self._orig_meta: Dict[str, str] = {}
        self._orig_compilation: bool = False
        self._orig_comment: str = ""
        self._orig_lyrics: str = ""
        self._src_combo_kind: Optional[str] = None
        self._art_fetch_seq = 0
        self._art_fetch_tab: Optional[str] = None
        self._lyr_fetch_seq = 0
        self._details_fetch_seq = 0
        self._edits: Dict[str, QLineEdit] = {}
        self._is_seeking = False
        self._active_lrc_row = -1
        self._lrc_row_times_ms: List[int] = []

        # Built-in lightweight audio player for millisecond-precise LRC editing
        self.audio_out = QAudioOutput(self)
        self.audio_out.setVolume(0.85)
        self.media_player = QMediaPlayer(self)
        self.media_player.setAudioOutput(self.audio_out)
        self.media_player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.media_player.durationChanged.connect(self._on_media_duration_changed)
        self._pos_timer = QTimer(self)
        self._pos_timer.setInterval(25)  # 40 Hz smooth mm:ss.xxx updates while playing
        self._pos_timer.timeout.connect(self._update_seek_readout)

        self.artFetchDone.connect(self._on_art_fetch_done)
        self.lyricsFetchDone.connect(self._on_lyrics_fetch_done)
        self.detailsFetchDone.connect(self._on_details_fetch_done)

        self._build_ui()
        self._apply_theme()
        self._refresh_art_source_combo()

        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.open_file)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save_file(export=False))

    # ------------------------------------------------------------ Drag & drop audio files
    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in tagger.SUPPORTED_EXTENSIONS:
                    e.acceptProposedAction()
                    return

    def dropEvent(self, e) -> None:
        for u in e.mimeData().urls():
            if u.isLocalFile():
                fp = u.toLocalFile()
                if Path(fp).suffix.lower() in tagger.SUPPORTED_EXTENSIONS:
                    self.load_path(fp)
                    e.acceptProposedAction()
                    return

    # ------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("rootCanvas")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(18, 14, 18, 14)
        main.setSpacing(12)

        # Header Card
        hdr_card = QFrame()
        hdr_card.setObjectName("glassCard")
        hdr = QHBoxLayout(hdr_card)
        hdr.setContentsMargins(16, 12, 16, 12)
        hdr.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.hdr_title = QLabel("TagForge")
        self.hdr_title.setObjectName("hdrTitle")
        self.hdr_sub = QLabel("Drop any FLAC, MP3, M4A, OGG, OPUS, WAV, AIFF, WV, or APE file — lossless, zero database.")
        self.hdr_sub.setObjectName("hdrSub")
        title_col.addWidget(self.hdr_title)
        title_col.addWidget(self.hdr_sub)
        hdr.addLayout(title_col, 1)

        # Settings icon button with popup theme menu (EQPlayer-style)
        self.settings_btn = QPushButton("\u2699")
        self.settings_btn.setFixedSize(36, 34)
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.setFocusPolicy(Qt.NoFocus)
        self.settings_btn.setToolTip("Settings & Theme")
        self.settings_btn.clicked.connect(self._open_settings_menu)
        hdr.addWidget(self.settings_btn)

        self.open_btn = QPushButton("Open File…")
        self.open_btn.setObjectName("accent")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self.open_file)
        hdr.addWidget(self.open_btn)

        self.from_fn_btn = QPushButton("From Filename")
        self.from_fn_btn.setCursor(Qt.PointingHandCursor)
        self.from_fn_btn.setToolTip("Parse Artist / Title / Track # from filename (e.g. IBDY - Who's Ready for Tomorrow.flac)")
        self.from_fn_btn.clicked.connect(lambda: self._apply_filename_parse(force=True))
        hdr.addWidget(self.from_fn_btn)

        self.save_btn = QPushButton("Save (In Place)")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(lambda: self.save_file(export=False))
        hdr.addWidget(self.save_btn)

        self.export_btn = QPushButton("Export As…")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(lambda: self.save_file(export=True))
        hdr.addWidget(self.export_btn)

        main.addWidget(hdr_card)

        # Segmented Main Navigation Bar
        nav_wrap = QFrame()
        nav_wrap.setObjectName("segBar")
        nav = QHBoxLayout(nav_wrap)
        nav.setContentsMargins(4, 4, 4, 4)
        nav.setSpacing(4)
        self._nav_btns: Dict[str, QPushButton] = {}
        for pid, plabel in (
            ("info", "Info & Artwork"),
            ("lyrics", "Lyrics & LRC Studio"),
            ("custom", "Custom Tags"),
            ("tech", "Tech & FLAC MD5"),
        ):
            b = QPushButton(plabel)
            b.setObjectName("tab")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=pid: self._select_page(k))
            self._nav_btns[pid] = b
            nav.addWidget(b, 1)
        main.addWidget(nav_wrap)

        # Stacked Pages
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_info_page())
        self.stack.addWidget(self._build_lyrics_page())
        self.stack.addWidget(self._build_custom_page())
        self.stack.addWidget(self._build_tech_page())
        main.addWidget(self.stack, 1)

        # Status Bar Card
        st_card = QFrame()
        st_card.setObjectName("glassCard")
        st = QHBoxLayout(st_card)
        st.setContentsMargins(14, 7, 14, 7)
        st.setSpacing(12)

        self.status_lbl = QLabel("Ready — Open or drag-and-drop an audio file to begin.")
        self.status_lbl.setObjectName("statusLbl")
        st.addWidget(self.status_lbl, 1)

        self.verify_md5_cb = QCheckBox("Verify FLAC MD5")
        self.verify_md5_cb.setChecked(True)
        st.addWidget(self.verify_md5_cb)

        id3_lbl = QLabel("ID3:")
        id3_lbl.setObjectName("hdrSub")
        st.addWidget(id3_lbl)
        self.id3_combo = QComboBox()
        self.id3_combo.addItems(["2.4", "2.3"])
        self.id3_combo.setFixedWidth(68)
        st.addWidget(self.id3_combo)

        main.addWidget(st_card)
        self._select_page("info")

    def _build_info_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)

        # Left Glass Card: Artwork + Online Fetch (EQPlayer V5.5 signature layout)
        art_card = QFrame()
        art_card.setObjectName("glassCard")
        art_card.setFixedWidth(320)
        ac = QVBoxLayout(art_card)
        ac.setContentsMargins(18, 16, 18, 16)
        ac.setSpacing(10)

        # Segmented artwork tabs: Song | Album | Artist | Composer
        tabs_wrap = QFrame()
        tabs_wrap.setObjectName("segBar")
        tlay = QHBoxLayout(tabs_wrap)
        tlay.setContentsMargins(3, 3, 3, 3)
        tlay.setSpacing(2)
        self._art_btns: Dict[str, QPushButton] = {}
        for tid, tlabel in (("song", "Song"), ("album", "Album"), ("artist", "Artist"), ("composer", "Composer")):
            b = QPushButton(tlabel)
            b.setObjectName("segTab")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=tid: self._select_art_tab(k))
            self._art_btns[tid] = b
            tlay.addWidget(b, 1)
        ac.addWidget(tabs_wrap)

        self.preview = DropArtworkPreview(size_px=230, circular=False)
        self.preview.clicked.connect(self._pick_local_art)
        self.preview.fileDropped.connect(self._attach_image_file)
        ac.addWidget(self.preview, 0, Qt.AlignHCenter)

        self.art_badge_pill = QLabel("None")
        self.art_badge_pill.setAlignment(Qt.AlignCenter)
        ac.addWidget(self.art_badge_pill, 0, Qt.AlignHCenter)

        self.art_badge = QLabel("No artwork")
        self.art_badge.setObjectName("hdrSub")
        self.art_badge.setAlignment(Qt.AlignCenter)
        self.art_badge.setWordWrap(True)
        ac.addWidget(self.art_badge)

        # Upload / Export / Remove
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        up_btn = QPushButton("Upload")
        up_btn.setObjectName("smallBtn")
        up_btn.clicked.connect(self._pick_local_art)
        ex_btn = QPushButton("Save Img")
        ex_btn.setObjectName("smallBtn")
        ex_btn.clicked.connect(self._export_active_art)
        rm_btn = QPushButton("Remove")
        rm_btn.setObjectName("smallBtn")
        rm_btn.clicked.connect(self._remove_active_art)
        btn_row.addWidget(up_btn)
        btn_row.addWidget(ex_btn)
        btn_row.addWidget(rm_btn)
        ac.addLayout(btn_row)

        self.revert_art_btn = QPushButton("Revert to Original")
        self.revert_art_btn.setObjectName("smallBtn")
        self.revert_art_btn.setCursor(Qt.PointingHandCursor)
        self.revert_art_btn.setFocusPolicy(Qt.NoFocus)
        self.revert_art_btn.setToolTip("Revert the active artwork role (Song/Album/Artist/Composer) back to the original embedded image")
        self.revert_art_btn.setEnabled(False)
        self.revert_art_btn.clicked.connect(self._revert_active_art)
        ac.addWidget(self.revert_art_btn)

        # Editable online search query box
        q_lbl = QLabel("Online Search Query (editable)")
        q_lbl.setObjectName("fieldLbl")
        ac.addWidget(q_lbl)
        self.art_query_edit = QLineEdit()
        self.art_query_edit.setObjectName("search")
        self.art_query_edit.setPlaceholderText("Auto-filled from tags or type manually…")
        self.art_query_edit.returnPressed.connect(self._start_art_fetch)
        ac.addWidget(self.art_query_edit)

        # Source selector + Fetch Online button
        src_row = QHBoxLayout()
        src_row.setSpacing(6)
        self.art_src_combo = QComboBox()
        self.art_src_combo.setFocusPolicy(Qt.NoFocus)
        src_row.addWidget(self.art_src_combo, 1)

        self.art_fetch_btn = QPushButton("Fetch Online")
        self.art_fetch_btn.setObjectName("accent")
        self.art_fetch_btn.setCursor(Qt.PointingHandCursor)
        self.art_fetch_btn.clicked.connect(self._start_art_fetch)
        src_row.addWidget(self.art_fetch_btn)
        ac.addLayout(src_row)

        self.art_fetch_status = QLabel("")
        self.art_fetch_status.setObjectName("hdrSub")
        self.art_fetch_status.setWordWrap(True)
        ac.addWidget(self.art_fetch_status)
        ac.addStretch(1)

        row.addWidget(art_card)

        # Right Glass Card: Scrollable Full Metadata Form
        meta_card = QFrame()
        meta_card.setObjectName("glassCard")
        mc = QVBoxLayout(meta_card)
        mc.setContentsMargins(18, 14, 18, 14)
        mc.setSpacing(10)

        # Fetch Details bar inside the right-hand metadata window
        det_bar = QHBoxLayout()
        det_bar.setSpacing(8)
        self.details_src_combo = QComboBox()
        self.details_src_combo.setFocusPolicy(Qt.NoFocus)
        self.details_src_combo.setMinimumWidth(210)
        for sid, slabel in lookup.DETAILS_SOURCES:
            self.details_src_combo.addItem(slabel, sid)
        det_bar.addWidget(self.details_src_combo)

        self.details_fetch_btn = QPushButton("Fetch Details")
        self.details_fetch_btn.setObjectName("accent")
        self.details_fetch_btn.setCursor(Qt.PointingHandCursor)
        self.details_fetch_btn.setToolTip("Auto-fill EMPTY tag fields without overwriting existing tags")
        self.details_fetch_btn.clicked.connect(self._start_details_fetch)
        det_bar.addWidget(self.details_fetch_btn)

        self.details_badge_pill = QLabel("Idle")
        self.details_badge_pill.setAlignment(Qt.AlignCenter)
        det_bar.addWidget(self.details_badge_pill)
        det_bar.addStretch(1)

        self.revert_meta_btn = QPushButton("Revert to Original")
        self.revert_meta_btn.setObjectName("smallBtn")
        self.revert_meta_btn.setCursor(Qt.PointingHandCursor)
        self.revert_meta_btn.setFocusPolicy(Qt.NoFocus)
        self.revert_meta_btn.setToolTip("Revert all tag fields back to the original embedded values loaded from the file")
        self.revert_meta_btn.setEnabled(False)
        self.revert_meta_btn.clicked.connect(self._revert_metadata)
        det_bar.addWidget(self.revert_meta_btn)
        mc.addLayout(det_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for c in range(4):
            grid.setColumnStretch(c, 1)

        def add_field(r: int, c: int, key: str, label: str, colspan: int = 1, placeholder: str = "") -> None:
            lbl = QLabel(label)
            lbl.setObjectName("fieldLbl")
            ed = QLineEdit()
            ed.setObjectName("search")
            ed.setPlaceholderText(placeholder)
            self._edits[key] = ed
            grid.addWidget(lbl, r * 2, c, 1, colspan)
            grid.addWidget(ed, r * 2 + 1, c, 1, colspan)

        add_field(0, 0, "title", "Title", colspan=2, placeholder="Song title")
        add_field(0, 2, "album_artist", "Album Artist", colspan=2, placeholder="Album artist")
        add_field(1, 0, "artists", "Artists (separate multiple with ; )", colspan=4, placeholder="Artist 1; Artist 2")
        add_field(2, 0, "album", "Album", colspan=2, placeholder="Album name")
        add_field(2, 2, "genre", "Genre (separate multiple with ; )", colspan=2, placeholder="Electronic; Ambient")
        add_field(3, 0, "track_number", "Track #", placeholder="01")
        add_field(3, 1, "track_total", "Total Tracks", placeholder="12")
        add_field(3, 2, "disc_number", "Disc #", placeholder="1")
        add_field(3, 3, "disc_total", "Total Discs", placeholder="1")
        add_field(4, 0, "year", "Year / Date", placeholder="2026")
        add_field(4, 1, "bpm", "BPM", placeholder="120")
        add_field(4, 2, "musical_key", "Key", placeholder="Am")
        add_field(4, 3, "language", "Language", placeholder="eng")
        add_field(5, 0, "composer", "Composer", colspan=2, placeholder="Composer name")
        add_field(5, 2, "lyricist", "Lyricist", colspan=2, placeholder="Lyricist name")
        add_field(6, 0, "label", "Label / Publisher", colspan=2)
        add_field(6, 2, "isrc", "ISRC")
        self.comp_cb = QCheckBox("Part of compilation")
        grid.addWidget(self.comp_cb, 13, 3, Qt.AlignVCenter)
        add_field(7, 0, "rg_track_gain", "ReplayGain Track Gain", placeholder="-6.50 dB")
        add_field(7, 1, "rg_track_peak", "ReplayGain Track Peak", placeholder="0.9850")
        add_field(7, 2, "rg_album_gain", "ReplayGain Album Gain", placeholder="-6.10 dB")
        add_field(7, 3, "rg_album_peak", "ReplayGain Album Peak", placeholder="1.0000")

        cmt_lbl = QLabel("Comment")
        cmt_lbl.setObjectName("fieldLbl")
        self.comment_edit = QPlainTextEdit()
        self.comment_edit.setObjectName("textArea")
        self.comment_edit.setFixedHeight(74)
        grid.addWidget(cmt_lbl, 16, 0, 1, 4)
        grid.addWidget(self.comment_edit, 17, 0, 1, 4)

        scroll.setWidget(host)
        mc.addWidget(scroll)
        row.addWidget(meta_card, 1)

        self._select_art_tab("song")
        return page

    def _build_lyrics_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        top_card = QFrame()
        top_card.setObjectName("glassCard")
        tc = QHBoxLayout(top_card)
        tc.setContentsMargins(14, 10, 14, 10)
        tc.setSpacing(8)

        self.lyr_src_combo = QComboBox()
        for sid, slabel in lookup.LYRICS_SOURCES:
            self.lyr_src_combo.addItem(slabel, sid)
        self.lyr_src_combo.setMinimumWidth(185)
        tc.addWidget(self.lyr_src_combo)

        self.lyr_fetch_btn = QPushButton("Fetch Lyrics Online")
        self.lyr_fetch_btn.setObjectName("accent")
        self.lyr_fetch_btn.clicked.connect(self._start_lyrics_fetch)
        tc.addWidget(self.lyr_fetch_btn)

        imp_btn = QPushButton("Import .lrc/.txt…")
        imp_btn.clicked.connect(self._import_lrc)
        tc.addWidget(imp_btn)

        exp_btn = QPushButton("Save Sidecar .lrc…")
        exp_btn.clicked.connect(self._export_lrc)
        tc.addWidget(exp_btn)

        self.revert_lyr_btn = QPushButton("Revert to Original")
        self.revert_lyr_btn.setObjectName("smallBtn")
        self.revert_lyr_btn.setCursor(Qt.PointingHandCursor)
        self.revert_lyr_btn.setFocusPolicy(Qt.NoFocus)
        self.revert_lyr_btn.setToolTip("Revert raw LRC text and timeline rows back to the original embedded lyrics from the file")
        self.revert_lyr_btn.setEnabled(False)
        self.revert_lyr_btn.clicked.connect(self._revert_lyrics)
        tc.addWidget(self.revert_lyr_btn)

        tc.addStretch(1)
        self.lyr_badge_pill = QLabel("None")
        self.lyr_badge_pill.setAlignment(Qt.AlignCenter)
        tc.addWidget(self.lyr_badge_pill)
        self.lyr_mode_lbl = QLabel("Mode: None")
        self.lyr_mode_lbl.setObjectName("hdrSub")
        tc.addWidget(self.lyr_mode_lbl)
        lay.addWidget(top_card)

        tools_card = QFrame()
        tools_card.setObjectName("glassCard")
        tl = QHBoxLayout(tools_card)
        tl.setContentsMargins(14, 8, 14, 8)
        tl.setSpacing(6)
        tl.addWidget(QLabel("Shift:"))
        self.shift_edit = QLineEdit("200")
        self.shift_edit.setObjectName("search")
        self.shift_edit.setFixedWidth(74)
        tl.addWidget(self.shift_edit)
        tl.addWidget(QLabel("ms"))
        b_minus = QPushButton("− Shift")
        b_minus.setObjectName("smallBtn")
        b_minus.clicked.connect(lambda: self._shift_lrc(-1))
        b_plus = QPushButton("+ Shift")
        b_plus.setObjectName("smallBtn")
        b_plus.clicked.connect(lambda: self._shift_lrc(1))
        b_hdr = QPushButton("Auto Headers")
        b_hdr.setObjectName("smallBtn")
        b_hdr.clicked.connect(self._auto_fill_lrc_headers)
        b_strip = QPushButton("Strip Timestamps")
        b_strip.setObjectName("smallBtn")
        b_strip.clicked.connect(self._strip_lrc_timestamps)
        b_val = QPushButton("Validate LRC")
        b_val.setObjectName("smallBtn")
        b_val.clicked.connect(self._validate_lrc)
        b_sort = QPushButton("Sort by Time")
        b_sort.setObjectName("smallBtn")
        b_sort.clicked.connect(self._sort_lrc_rows)
        b_add_line = QPushButton("+ Add Line")
        b_add_line.setObjectName("smallBtn")
        b_add_line.clicked.connect(self._add_lrc_row)
        b_paste = QPushButton("Paste LRC")
        b_paste.setObjectName("smallBtn")
        b_paste.setToolTip("Paste synced or plain lyrics directly from clipboard")
        b_paste.clicked.connect(self._paste_lrc_from_clipboard)
        b_copy = QPushButton("Copy LRC")
        b_copy.setObjectName("smallBtn")
        b_copy.clicked.connect(self._copy_lrc_to_clipboard)
        for btn in (b_paste, b_copy, b_minus, b_plus, b_hdr, b_strip, b_val, b_sort, b_add_line):
            tl.addWidget(btn)
        tl.addStretch(1)
        lay.addWidget(tools_card)

        self._lrc_headers: List[tuple[str, str]] = []
        self._lrc_sync_guard = False

        # Side-by-side Split View: Copy-Pasteable Raw LRC (Left) + Editable Timeline Rows (Right)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        ed_card = QFrame()
        ed_card.setObjectName("glassCard")
        el = QVBoxLayout(ed_card)
        el.setContentsMargins(10, 10, 10, 10)
        el.setSpacing(6)
        raw_lbl = QLabel("Raw LRC (Copy / Paste / Edit Directly)")
        raw_lbl.setObjectName("fieldLbl")
        el.addWidget(raw_lbl)
        self.lyrics_edit = QPlainTextEdit()
        self.lyrics_edit.setObjectName("lrcEditor")
        self.lyrics_edit.setPlaceholderText("Paste synced [mm:ss.xx] LRC lyrics here, type manually, or click Fetch Lyrics Online…")
        self.lyrics_edit.textChanged.connect(self._on_raw_lrc_changed)
        el.addWidget(self.lyrics_edit)
        splitter.addWidget(ed_card)

        tl_card = QFrame()
        tl_card.setObjectName("glassCard")
        tll = QVBoxLayout(tl_card)
        tll.setContentsMargins(10, 10, 10, 10)
        tll.setSpacing(6)
        tl_lbl = QLabel("Editable Timeline Rows (Live Synced with Raw LRC)")
        tl_lbl.setObjectName("fieldLbl")
        tll.addWidget(tl_lbl)
        self.lrc_table = QTableWidget(0, 4)
        self.lrc_table.setHorizontalHeaderLabels(["Time", "Nudge", "Lyric Text (Double-click)", "Del"])
        self.lrc_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.lrc_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.lrc_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.lrc_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.lrc_table.setColumnWidth(0, 104)
        self.lrc_table.setColumnWidth(1, 178)
        self.lrc_table.setColumnWidth(3, 46)
        self.lrc_table.verticalHeader().setDefaultSectionSize(34)
        self.lrc_table.itemChanged.connect(self._on_lrc_table_item_changed)
        tll.addWidget(self.lrc_table)
        splitter.addWidget(tl_card)

        splitter.setSizes([410, 650])
        lay.addWidget(splitter, 1)

        # Bottom Audio Preview & Millisecond Seek Bar (LRC Studio)
        player_card = QFrame()
        player_card.setObjectName("glassCard")
        pl = QHBoxLayout(player_card)
        pl.setContentsMargins(14, 10, 14, 10)
        pl.setSpacing(10)

        self.play_btn = QPushButton("\u25b6")
        self.play_btn.setObjectName("accent")
        self.play_btn.setFixedSize(38, 34)
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setToolTip("Play / Pause track for precise LRC syncing")
        self.play_btn.clicked.connect(self._toggle_play_pause)
        pl.addWidget(self.play_btn)

        self.cur_time_lbl = QLabel("00:00.000")
        self.cur_time_lbl.setObjectName("lrcClock")
        self.cur_time_lbl.setFixedWidth(84)
        pl.addWidget(self.cur_time_lbl)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setCursor(Qt.PointingHandCursor)
        self.seek_slider.sliderPressed.connect(self._on_seek_pressed)
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        self.seek_slider.sliderMoved.connect(self._on_seek_moved)
        pl.addWidget(self.seek_slider, 1)

        self.dur_time_lbl = QLabel("00:00.000")
        self.dur_time_lbl.setObjectName("lrcClockMuted")
        self.dur_time_lbl.setFixedWidth(84)
        pl.addWidget(self.dur_time_lbl)

        self.stamp_btn = QPushButton("Stamp Row")
        self.stamp_btn.setObjectName("smallBtn")
        self.stamp_btn.setCursor(Qt.PointingHandCursor)
        self.stamp_btn.setToolTip("Stamp the exact current timestamp onto the selected timeline row and advance")
        self.stamp_btn.clicked.connect(self._stamp_selected_lrc_row)
        pl.addWidget(self.stamp_btn)

        lay.addWidget(player_card)
        return page

    def _build_custom_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName("glassCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        self.custom_table = QTableWidget(0, 2)
        self.custom_table.setHorizontalHeaderLabels(["Tag Key", "Value"])
        self.custom_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.custom_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.custom_table.setColumnWidth(0, 260)
        cl.addWidget(self.custom_table, 1)

        add_row = QHBoxLayout()
        self.new_key_edit = QLineEdit()
        self.new_key_edit.setObjectName("search")
        self.new_key_edit.setPlaceholderText("KEY (e.g. MOOD, CATALOGNUMBER)")
        self.new_key_edit.setFixedWidth(250)
        self.new_val_edit = QLineEdit()
        self.new_val_edit.setObjectName("search")
        self.new_val_edit.setPlaceholderText("Value")
        add_btn = QPushButton("+ Add Tag")
        add_btn.clicked.connect(self._add_custom_tag)
        rm_btn = QPushButton("Remove Selected")
        rm_btn.clicked.connect(self._remove_custom_tag)
        add_row.addWidget(self.new_key_edit)
        add_row.addWidget(self.new_val_edit, 1)
        add_row.addWidget(add_btn)
        add_row.addWidget(rm_btn)
        cl.addLayout(add_row)
        lay.addWidget(card)
        return page

    def _build_tech_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName("glassCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        title = QLabel("Read-Only Technical Properties & FLAC Audio MD5 Integrity")
        title.setObjectName("hdrTitle")
        cl.addWidget(title)

        self.tech_edit = QPlainTextEdit()
        self.tech_edit.setObjectName("lrcEditor")
        self.tech_edit.setReadOnly(True)
        cl.addWidget(self.tech_edit, 1)
        lay.addWidget(card)
        return page

    # ------------------------------------------------------------ Theme Application
    def _open_settings_menu(self) -> None:
        menu = QMenu(self)
        sp = self.palette_mgr.spec
        menu.setStyleSheet(
            f"QMenu {{ background: {sp['popup_bg']}; color: {sp['text']}; border: 1px solid {sp['btn_border']}; border-radius: 10px; padding: 6px; }}"
            f"QMenu::item {{ padding: 6px 20px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background: {self.palette_mgr.accent.name()}; color: #051014; }}"
        )
        theme_menu = menu.addMenu("Theme")
        grp = QActionGroup(menu)
        grp.setExclusive(True)
        for tid, spec in THEMES.items():
            act = QAction(spec["label"], menu, checkable=True)
            act.setChecked(tid == self.palette_mgr.theme_id)
            act.triggered.connect(lambda _checked=False, t=tid: self.palette_mgr.set_theme(t))
            grp.addAction(act)
            theme_menu.addAction(act)
        menu.exec(self.settings_btn.mapToGlobal(self.settings_btn.rect().bottomLeft()))

    def _apply_theme(self) -> None:
        pm = self.palette_mgr
        sp = pm.spec
        r, g, b = sp["canvas"]
        pr, pg, pb, pa = sp["panel_solid"]
        br, bg, bb, ba = sp["panel_border"]
        acc_hex = pm.accent.name()

        base_css = pm.build_stylesheet()
        canvas_bg = (
            "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #cfd9e8, stop:0.5 #d8e1ee, stop:1 #c7d5e8)"
            if pm.is_white
            else f"rgb({r},{g},{b})"
        )
        tab_active_fg = "#06202a" if pm.is_white else sp["text"]
        tbl_grid = "rgba(71,85,105,65)" if pm.is_white else sp["groove"]
        hdr_bg = "rgba(203,213,225,190)" if pm.is_white else sp["btn_bg"]
        dis_fg = "rgba(15,23,42,90)" if pm.is_white else "rgba(255,255,255,75)"
        extra_css = f"""
            QWidget#rootCanvas {{ background: {canvas_bg}; }}
            QFrame#glassCard {{
                background: rgba({pr},{pg},{pb},{pa});
                border: 1px solid rgba({br},{bg},{bb},{ba});
                border-radius: 16px;
            }}
            QFrame#segBar {{
                background: {sp['list_bg']};
                border: 1px solid {sp['btn_border']};
                border-radius: 11px;
            }}
            QPushButton#tab[active="true"], QPushButton#segTab[active="true"] {{ color: {tab_active_fg}; }}
            QPushButton#smallBtn:disabled {{ color: {dis_fg}; }}
            QLabel#hdrTitle {{ font-size: 16px; font-weight: 700; color: {sp['text']}; background: transparent; }}
            QLabel#hdrSub {{ font-size: 11px; color: {sp['text_subtle']}; background: transparent; }}
            QLabel#fieldLbl {{ font-size: 11px; font-weight: 600; color: {sp['text_muted']}; background: transparent; margin-top: 3px; }}
            QLabel#statusLbl {{ font-size: 11.5px; color: {sp['text_muted']}; background: transparent; }}
            QLabel#lrcClock {{ font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12.5px; font-weight: 700; color: {acc_hex}; background: transparent; }}
            QLabel#lrcClockMuted {{ font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px; color: {sp['text_muted']}; background: transparent; }}
            QPlainTextEdit#textArea, QPlainTextEdit#lrcEditor {{
                background: {sp['input_bg']};
                color: {sp['text']};
                border: 1px solid {sp['btn_border']};
                border-radius: 10px;
                padding: 8px;
            }}
            QPlainTextEdit#lrcEditor {{ font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px; }}
            QPlainTextEdit#textArea:focus, QPlainTextEdit#lrcEditor:focus {{ border-color: {acc_hex}; }}
            QTableWidget {{
                background: {sp['input_bg']};
                color: {sp['text']};
                border: 1px solid {sp['btn_border']};
                border-radius: 10px;
                gridline-color: {tbl_grid};
            }}
            QHeaderView::section {{
                background: {hdr_bg};
                color: {sp['text_muted']};
                border: none;
                padding: 6px;
                font-weight: 600;
            }}
            QCheckBox {{ color: {sp['text']}; background: transparent; spacing: 6px; }}
        """
        self.setStyleSheet(base_css + extra_css)
        self.preview.set_theme(acc_hex, sp["is_dark"])
        self._style_badge_label(self.art_badge_pill, self._art_badge_state.get(self._active_art_tab, "None"))
        self._style_badge_label(self.lyr_badge_pill, self.lyr_badge_pill.text() or "None")
        self._style_badge_label(self.details_badge_pill, self.details_badge_pill.text() or "Idle")
        self._repaint_active_lrc_row()

    def _style_badge_label(self, lbl: QLabel, text: str) -> None:
        """EQPlayer V5.5 exact color-coded status pill badge."""
        pm = self.palette_mgr
        sp = pm.spec
        acc = pm.accent.name()
        if text.startswith("From ") or text in ("Found", "New Local Image", "Imported", "Exported", "Edited", "Synced LRC"):
            bg, fg, bd = acc, "#051014", acc
        elif text.startswith("Searching"):
            bg, fg, bd = "rgba(243,196,107,38)", "#f3c46b", "rgba(243,196,107,130)"
        elif text == "Failed":
            bg, fg, bd = "rgba(255,107,107,38)", "#ff8585", "rgba(255,107,107,140)"
        elif text in ("Embedded", "Online", "Plain Text"):
            bg = "rgba(255,255,255,28)" if sp["is_dark"] else "rgba(20,26,36,22)"
            fg = sp["text"]
            bd = sp["btn_border"]
        else:
            bg = "rgba(255,255,255,14)" if sp["is_dark"] else "rgba(20,26,36,12)"
            fg = sp["text_muted"]
            bd = sp["btn_border"]
        lbl.setText(text)
        lbl.setStyleSheet(
            f"background: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 10px; padding: 2px 10px; font-size: 10.5px; font-weight: 700;"
        )

    # ------------------------------------------------------------ Navigation
    def _select_page(self, page_id: str) -> None:
        self._active_page = page_id
        order = ["info", "lyrics", "custom", "tech"]
        self.stack.setCurrentIndex(order.index(page_id))
        for k, b in self._nav_btns.items():
            b.setProperty("active", "true" if k == page_id else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def _select_art_tab(self, tab_id: str) -> None:
        self._active_art_tab = tab_id
        for k, b in self._art_btns.items():
            b.setProperty("active", "true" if k == tab_id else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self._refresh_art_source_combo()
        self._refresh_art_preview()
        self._prefill_art_query()

    def _refresh_art_source_combo(self) -> None:
        kind = "person" if self._active_art_tab in ("artist", "composer") else "release"
        if kind == self._src_combo_kind:
            return
        self._src_combo_kind = kind
        self.art_src_combo.blockSignals(True)
        self.art_src_combo.clear()
        src_list = lookup.ART_SOURCES_PERSON if kind == "person" else lookup.ART_SOURCES_RELEASE
        for sid, slabel in src_list:
            self.art_src_combo.addItem(slabel, sid)
        self.art_src_combo.blockSignals(False)

    def _prefill_art_query(self) -> None:
        if not self.track:
            return
        tab = self._active_art_tab
        if tab == "artist":
            q = (self._edits["artists"].text().split(";")[0].strip() if self._edits["artists"].text().strip() else "")
        elif tab == "composer":
            q = self._edits["composer"].text().strip()
        elif tab == "album":
            q = f"{self._edits['artists'].text().split(';')[0].strip()} {self._edits['album'].text().strip()}".strip()
        else:
            q = f"{self._edits['artists'].text().split(';')[0].strip()} {self._edits['title'].text().strip()}".strip()
        self.art_query_edit.setText(q)

    # ------------------------------------------------------------ File Load / Save
    def open_file(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(tagger.SUPPORTED_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(self, "Open Audio File", "", f"Audio Files ({exts});;All Files (*.*)")
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        try:
            self.track = tagger.read_track(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open Failed", str(exc))
            return

        t = self.track
        # Snapshot true embedded values BEFORE filename auto-parse fills blank fields
        self._orig_meta = self._meta_dict_from_track(t)
        self._orig_compilation = bool(t.compilation)
        self._orig_comment = t.comment
        self._orig_lyrics = t.lyrics

        # Track which fields were already embedded in the file
        embedded_items = self._embedded_summary_items(t)

        # Auto-recognize Artist - Title from filename when embedded tags are blank
        parsed_fn = parser.parse_filename(t.filepath)
        filled_from_fn = []
        if not t.title and parsed_fn.title:
            t.title = parsed_fn.title
            filled_from_fn.append("Title")
        if not t.artists and parsed_fn.artist:
            t.artists = [parsed_fn.artist]
            filled_from_fn.append("Artist")
        if not t.track_number and parsed_fn.track_number:
            t.track_number = parsed_fn.track_number
            filled_from_fn.append("Track #")
        if not t.disc_number and parsed_fn.disc_number:
            t.disc_number = parsed_fn.disc_number
            filled_from_fn.append("Disc #")

        self.hdr_title.setText(t.title or Path(t.filepath).stem)
        emb_str = f"Embedded: {', '.join(embedded_items)}" if embedded_items else "No embedded tags"
        fn_str = f" • Auto-parsed from filename: {', '.join(filled_from_fn)}" if filled_from_fn else ""
        self.hdr_sub.setText(f"{t.tech.format_name} • {Path(t.filepath).name}  |  {emb_str}{fn_str}")

        values = {
            "title": t.title,
            "artists": "; ".join(t.artists),
            "album": t.album,
            "album_artist": t.album_artist,
            "composer": t.composer,
            "lyricist": t.lyricist,
            "genre": t.genre,
            "year": t.year,
            "track_number": t.track_number,
            "track_total": t.track_total,
            "disc_number": t.disc_number,
            "disc_total": t.disc_total,
            "bpm": t.bpm,
            "musical_key": t.musical_key,
            "label": t.label,
            "isrc": t.isrc,
            "language": t.language,
            "rg_track_gain": t.replaygain_track_gain,
            "rg_track_peak": t.replaygain_track_peak,
            "rg_album_gain": t.replaygain_album_gain,
            "rg_album_peak": t.replaygain_album_peak,
        }
        for k, v in values.items():
            self._edits[k].setText(v)
        self.comp_cb.setChecked(t.compilation)
        self.comment_edit.setPlainText(t.comment)
        self._lrc_sync_guard = True
        self.lyrics_edit.setPlainText(t.lyrics)
        self._lrc_sync_guard = False
        self._sync_timeline_from_raw()
        self._update_lrc_mode()

        # Map embedded artworks into the 4 tabs
        self._art_slots = {k: None for k in _ART_TAB_TYPES}
        self._art_badge_state = {k: "None" for k in _ART_TAB_TYPES}
        for art in t.artworks:
            if art.pic_type == 3 and self._art_slots["song"] is None:
                self._art_slots["song"] = art
                self._art_badge_state["song"] = "Embedded"
            elif art.pic_type == 4 and self._art_slots["album"] is None:
                self._art_slots["album"] = art
                self._art_badge_state["album"] = "Embedded"
            elif art.pic_type in (7, 8) and self._art_slots["artist"] is None:
                self._art_slots["artist"] = art
                self._art_badge_state["artist"] = "Embedded"
            elif art.pic_type == 11 and self._art_slots["composer"] is None:
                self._art_slots["composer"] = art
                self._art_badge_state["composer"] = "Embedded"
        if self._art_slots["song"] is None and t.artworks:
            self._art_slots["song"] = t.artworks[0]
            self._art_badge_state["song"] = "Embedded"

        self._orig_art_slots = dict(self._art_slots)
        self._orig_art_badge_state = dict(self._art_badge_state)
        self._set_revert_buttons_enabled(True)
        self._style_badge_label(self.details_badge_pill, "Idle")
        self.art_fetch_status.setText("")

        self._style_badge_label(self.lyr_badge_pill, "Embedded" if t.lyrics.strip() else "None")

        if self._art_slots["song"]:
            self.palette_mgr.set_cover_color(_dominant_rgb(self._art_slots["song"].data), animate=True)
        else:
            self.palette_mgr.set_cover_color(None, animate=True)

        self._refresh_art_preview()
        self._prefill_art_query()
        self._refresh_custom_table()
        self._refresh_tech()
        # Load audio file into LRC preview player (stopped)
        self.media_player.stop()
        self.media_player.setSource(QUrl.fromLocalFile(t.filepath))
        self.cur_time_lbl.setText("00:00.000")
        self.dur_time_lbl.setText(lrc.ms_to_timestamp(int(t.tech.duration_sec * 1000), milliseconds=True))
        self.status_lbl.setText(f"Loaded: {t.filepath}")

    def _collect_track(self) -> TrackData:
        assert self.track is not None
        t = self.track
        t.title = self._edits["title"].text().strip()
        t.artists = [a.strip() for a in self._edits["artists"].text().split(";") if a.strip()]
        t.album = self._edits["album"].text().strip()
        t.album_artist = self._edits["album_artist"].text().strip()
        t.composer = self._edits["composer"].text().strip()
        t.lyricist = self._edits["lyricist"].text().strip()
        t.genre = self._edits["genre"].text().strip()
        t.year = self._edits["year"].text().strip()
        t.track_number = self._edits["track_number"].text().strip()
        t.track_total = self._edits["track_total"].text().strip()
        t.disc_number = self._edits["disc_number"].text().strip()
        t.disc_total = self._edits["disc_total"].text().strip()
        t.bpm = self._edits["bpm"].text().strip()
        t.musical_key = self._edits["musical_key"].text().strip()
        t.label = self._edits["label"].text().strip()
        t.isrc = self._edits["isrc"].text().strip()
        t.language = self._edits["language"].text().strip()
        t.replaygain_track_gain = self._edits["rg_track_gain"].text().strip()
        t.replaygain_track_peak = self._edits["rg_track_peak"].text().strip()
        t.replaygain_album_gain = self._edits["rg_album_gain"].text().strip()
        t.replaygain_album_peak = self._edits["rg_album_peak"].text().strip()
        t.compilation = self.comp_cb.isChecked()
        t.comment = self.comment_edit.toPlainText()
        t.lyrics = self.lyrics_edit.toPlainText()
        t.artworks = [a for a in self._art_slots.values() if a is not None]

        # Collect custom tags table
        custom = []
        for r in range(self.custom_table.rowCount()):
            ki = self.custom_table.item(r, 0)
            vi = self.custom_table.item(r, 1)
            k = ki.text().strip() if ki else ""
            v = vi.text() if vi else ""
            if k:
                custom.append((k, v))
        t.custom_tags = custom
        return t

    def save_file(self, export: bool = False) -> None:
        if not self.track:
            QMessageBox.information(self, "No File", "Open an audio file first.")
            return
        t = self._collect_track()
        dest = None
        if export:
            p = Path(t.filepath)
            dest, _ = QFileDialog.getSaveFileName(
                self, "Export Tagged Copy", str(p.parent / f"{p.stem}_tagged{p.suffix}"), f"Audio (*{p.suffix})"
            )
            if not dest:
                return
        # Release Windows file handle on in-place save so atomic swap always succeeds
        was_playing = self.media_player.playbackState() == QMediaPlayer.PlayingState
        resume_ms = self.media_player.position()
        released_media = False
        if not export:
            self.media_player.stop()
            self.media_player.setSource(QUrl())
            released_media = True
        try:
            id3_ver = 3 if self.id3_combo.currentText() == "2.3" else 4
            res = tagger.save_track_atomic(
                t,
                dest_path=dest,
                id3_v2_version=id3_ver,
                verify_flac_md5=self.verify_md5_cb.isChecked(),
            )
            md5_msg = f" • FLAC MD5 Verified: {res['md5_after']}" if res["md5_after"] != "N/A" else ""
            if not export:
                self._snapshot_saved_originals(t)
            self.status_lbl.setText(f"Saved: {res['saved_path']}{md5_msg}")
            QMessageBox.information(self, "Saved Losslessly", f"File written safely:\n{res['saved_path']}{md5_msg}")
            if export:
                self.load_path(res["saved_path"])
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
        finally:
            if released_media and self.track:
                self.media_player.setSource(QUrl.fromLocalFile(self.track.filepath))
                if resume_ms > 0:
                    self.media_player.setPosition(resume_ms)
                if was_playing:
                    self.media_player.play()

    # ------------------------------------------------------------ Artwork & Online Fetch
    def _refresh_art_preview(self) -> None:
        pic_type, label, circular = _ART_TAB_TYPES[self._active_art_tab]
        self.preview.configure(circular=circular)
        art = self._art_slots.get(self._active_art_tab)
        pill_text = self._art_badge_state.get(self._active_art_tab, "Embedded" if art else "None")
        self._style_badge_label(self.art_badge_pill, pill_text)
        if art:
            pm = QPixmap()
            pm.loadFromData(art.data)
            self.preview.set_pixmap(pm)
            self.art_badge.setText(f"{label} • {art.width}×{art.height} • {art.mime} • {art.size_kb:.1f} KB")
        else:
            self.preview.set_pixmap(QPixmap(), f"No {label.lower()} art\nDrop image or Fetch Online")
            self.art_badge.setText(f"No {label.lower()} image attached")

    def _pick_local_art(self) -> None:
        if not self.track:
            return
        fp, _ = QFileDialog.getOpenFileName(self, "Select Artwork Image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if fp:
            self._attach_image_file(fp)

    def _attach_image_file(self, fp: str) -> None:
        raw = Path(fp).read_bytes()
        mime, w, h = tagger.inspect_image_bytes(raw)
        pic_type, label, _ = _ART_TAB_TYPES[self._active_art_tab]
        self._art_slots[self._active_art_tab] = ArtworkData(
            data=raw, mime=mime, pic_type=pic_type, description=Path(fp).name, width=w, height=h
        )
        self._art_badge_state[self._active_art_tab] = "New Local Image"
        if self._active_art_tab == "song":
            self.palette_mgr.set_cover_color(_dominant_rgb(raw), animate=True)
        self._refresh_art_preview()
        self.status_lbl.setText(f"Attached {label} image: {Path(fp).name}")

    def _meta_dict_from_track(self, t: TrackData) -> Dict[str, str]:
        return {
            "title": t.title,
            "artists": "; ".join(t.artists),
            "album": t.album,
            "album_artist": t.album_artist,
            "composer": t.composer,
            "lyricist": t.lyricist,
            "genre": t.genre,
            "year": t.year,
            "track_number": t.track_number,
            "track_total": t.track_total,
            "disc_number": t.disc_number,
            "disc_total": t.disc_total,
            "bpm": t.bpm,
            "musical_key": t.musical_key,
            "label": t.label,
            "isrc": t.isrc,
            "language": t.language,
            "rg_track_gain": t.replaygain_track_gain,
            "rg_track_peak": t.replaygain_track_peak,
            "rg_album_gain": t.replaygain_album_gain,
            "rg_album_peak": t.replaygain_album_peak,
        }

    def _embedded_summary_items(self, t: TrackData) -> List[str]:
        items: List[str] = []
        if t.title:
            items.append("Title")
        if t.artists:
            items.append("Artist")
        if t.album:
            items.append("Album")
        if t.composer:
            items.append("Composer")
        if t.artworks:
            items.append(f"Art ({len(t.artworks)})")
        if t.lyrics.strip():
            items.append(lrc.detect_lyrics_mode(t.lyrics))
        return items

    def _set_revert_buttons_enabled(self, enabled: bool) -> None:
        self.revert_meta_btn.setEnabled(enabled)
        self.revert_art_btn.setEnabled(enabled)
        self.revert_lyr_btn.setEnabled(enabled)

    def _snapshot_saved_originals(self, t: TrackData) -> None:
        """After a successful in-place save, the file on disk is the new original."""
        norm = self._meta_dict_from_track(t)
        self._orig_meta = norm
        # Keep artists input normalized to what was actually written (no trailing '; ')
        if self._edits["artists"].text() != norm["artists"]:
            self._edits["artists"].setText(norm["artists"])
        self._orig_compilation = bool(t.compilation)
        self._orig_comment = t.comment
        self._orig_lyrics = t.lyrics
        for k, art in self._art_slots.items():
            self._art_badge_state[k] = "Embedded" if art is not None else "None"
        self._orig_art_slots = dict(self._art_slots)
        self._orig_art_badge_state = dict(self._art_badge_state)
        self._style_badge_label(self.lyr_badge_pill, "Embedded" if t.lyrics.strip() else "None")
        self.hdr_title.setText(t.title or Path(t.filepath).stem)
        embedded_items = self._embedded_summary_items(t)
        emb_str = f"Embedded: {', '.join(embedded_items)}" if embedded_items else "No embedded tags"
        self.hdr_sub.setText(f"{t.tech.format_name} • {Path(t.filepath).name}  |  {emb_str}")
        self._refresh_art_preview()

    def _revert_metadata(self) -> None:
        if not self.track:
            return
        self._details_fetch_seq += 1
        self.details_fetch_btn.setEnabled(True)
        self.details_fetch_btn.setText("Fetch Details")
        self._style_badge_label(self.details_badge_pill, "Idle")
        for k, ed in self._edits.items():
            ed.setText(self._orig_meta.get(k, ""))
        self.comp_cb.setChecked(self._orig_compilation)
        self.comment_edit.setPlainText(self._orig_comment)
        self.hdr_title.setText(self._orig_meta.get("title") or Path(self.track.filepath).stem)
        self._prefill_art_query()
        self.status_lbl.setText("Reverted metadata tags to original embedded values.")

    def _revert_active_art(self) -> None:
        if not self.track:
            return
        tab = self._active_art_tab
        _, label, _ = _ART_TAB_TYPES[tab]
        # Only cancel an in-flight fetch if it belongs to the tab being reverted
        if self._art_fetch_tab == tab:
            self._art_fetch_seq += 1
            self._art_fetch_tab = None
            self.art_fetch_btn.setEnabled(True)
            self.art_fetch_btn.setText("Fetch Online")
        elif self._art_fetch_tab is None:
            self.art_fetch_btn.setText("Fetch Online")
        orig_art = self._orig_art_slots.get(tab)
        self._art_slots[tab] = orig_art
        self._art_badge_state[tab] = self._orig_art_badge_state.get(tab, "Embedded" if orig_art else "None")
        self.art_fetch_status.setText("")
        if tab == "song":
            if orig_art:
                self.palette_mgr.set_cover_color(_dominant_rgb(orig_art.data), animate=True)
            else:
                self.palette_mgr.set_cover_color(None, animate=True)
        self._refresh_art_preview()
        if orig_art:
            self.status_lbl.setText(f"Reverted {label} artwork to original embedded image.")
        else:
            self.status_lbl.setText(f"Reverted {label} artwork to original (none embedded).")

    def _revert_lyrics(self) -> None:
        if not self.track:
            return
        self._lyr_fetch_seq += 1
        self.lyr_fetch_btn.setEnabled(True)
        self.lyr_fetch_btn.setText("Fetch Lyrics Online")
        self._lrc_sync_guard = True
        self.lyrics_edit.setPlainText(self._orig_lyrics)
        self._lrc_sync_guard = False
        self._sync_timeline_from_raw()
        self._update_lrc_mode()
        self._style_badge_label(self.lyr_badge_pill, "Embedded" if self._orig_lyrics.strip() else "None")
        if self._orig_lyrics.strip():
            self.status_lbl.setText("Reverted lyrics to original embedded text.")
        else:
            self.status_lbl.setText("Reverted lyrics to original (none embedded).")

    def _remove_active_art(self) -> None:
        self._art_slots[self._active_art_tab] = None
        self._art_badge_state[self._active_art_tab] = "None"
        self._refresh_art_preview()

    def _export_active_art(self) -> None:
        art = self._art_slots.get(self._active_art_tab)
        if not art:
            return
        ext = ".png" if "png" in art.mime else ".webp" if "webp" in art.mime else ".jpg"
        dest, _ = QFileDialog.getSaveFileName(self, "Save Artwork", f"{self._active_art_tab}{ext}", f"Image (*{ext})")
        if dest:
            Path(dest).write_bytes(art.data)
            self.status_lbl.setText(f"Saved artwork: {dest}")

    def _start_details_fetch(self) -> None:
        title = self._edits["title"].text().strip()
        artist = self._edits["artists"].text().strip()
        album = self._edits["album"].text().strip()
        if not title and not artist and not album:
            self._style_badge_label(self.details_badge_pill, "Failed")
            self.status_lbl.setText("Enter at least a Title and Artist (or Album) before fetching details.")
            return
        self._details_fetch_seq += 1
        req_id = self._details_fetch_seq
        self.details_fetch_btn.setEnabled(False)
        self.details_fetch_btn.setText("Searching…")
        self._style_badge_label(self.details_badge_pill, "Searching…")
        source = self.details_src_combo.currentData() or "auto"
        self.status_lbl.setText(f"Searching online metadata ({self.details_src_combo.currentText()})…")

        def worker() -> None:
            res, err = lookup.fetch_online_details(title=title, artist=artist, album=album, source=source)
            self.detailsFetchDone.emit(req_id, res, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_details_fetch_done(self, req_id: int, res: Optional[lookup.DetailsResult], err: str) -> None:
        if req_id != self._details_fetch_seq:
            return
        self.details_fetch_btn.setEnabled(True)
        if res is None:
            self.details_fetch_btn.setText("Retry")
            self._style_badge_label(self.details_badge_pill, "Failed")
            self.status_lbl.setText(f"Details lookup failed: {err}")
            return
        self.details_fetch_btn.setText("Fetch Details")
        self._style_badge_label(self.details_badge_pill, f"From {res.source_label}")
        # ONLY fill empty fields — never overwrite what the user already has!
        candidates = {
            "title": res.title,
            "artists": res.artist,
            "album": res.album,
            "album_artist": res.album_artist,
            "composer": res.composer,
            "genre": res.genre,
            "year": res.year,
            "track_number": res.track_number,
            "track_total": res.track_total,
            "disc_number": res.disc_number,
            "disc_total": res.disc_total,
            "bpm": res.bpm,
            "musical_key": res.musical_key,
            "language": res.language,
            "label": res.label,
            "isrc": res.isrc,
        }
        filled = []
        for k, val in candidates.items():
            if val and not self._edits[k].text().strip():
                self._edits[k].setText(val)
                filled.append(k)
        self._prefill_art_query()
        if filled:
            self.status_lbl.setText(f"Fetched details from {res.source_label} — filled: {', '.join(filled)}")
        else:
            self.status_lbl.setText(f"Found on {res.source_label}, but all fields are already filled.")

    def _start_art_fetch(self) -> None:
        q = self.art_query_edit.text().strip()
        artist = self._edits["artists"].text().split(";")[0].strip() if self._edits["artists"].text().strip() else ""
        album = self._edits["album"].text().strip()
        title = self._edits["title"].text().strip()
        tab = self._active_art_tab
        source = self.art_src_combo.currentData() or "auto"

        if not q and not artist and not album and not title:
            self.art_fetch_status.setText("Enter a search query or open a tagged file first.")
            return

        self._art_fetch_seq += 1
        req_id = self._art_fetch_seq
        self._art_fetch_tab = tab
        self._art_badge_state[tab] = "Searching…"
        self._style_badge_label(self.art_badge_pill, "Searching…")
        self.art_fetch_btn.setEnabled(False)
        self.art_fetch_btn.setText("Searching…")
        self.art_fetch_status.setText(f"Searching {self.art_src_combo.currentText()}…")

        def worker() -> None:
            if tab in ("artist", "composer"):
                res, err = lookup.fetch_online_artwork(tab, name=q or artist, source=source)
            elif tab == "album":
                res, err = lookup.fetch_online_artwork("album", artist=artist, album=q or album, title=title, source=source)
            else:
                res, err = lookup.fetch_online_artwork("song", artist=artist, album=album, title=q or title, source=source)
            self.artFetchDone.emit(req_id, tab, res, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_art_fetch_done(self, req_id: int, tab: str, res: Optional[lookup.ArtworkResult], err: str) -> None:
        if req_id != self._art_fetch_seq:
            return
        self._art_fetch_tab = None
        self.art_fetch_btn.setEnabled(True)
        if res is None:
            self._art_badge_state[tab] = "Failed"
            if tab == self._active_art_tab:
                self._style_badge_label(self.art_badge_pill, "Failed")
            self.art_fetch_btn.setText("Retry")
            self.art_fetch_status.setText(f"Not found: {err}")
            self.status_lbl.setText(f"Artwork lookup failed: {err}")
            return
        self.art_fetch_btn.setText("Fetch Online")
        mime, w, h = tagger.inspect_image_bytes(res.data)
        pic_type, label, _ = _ART_TAB_TYPES[tab]
        self._art_slots[tab] = ArtworkData(
            data=res.data, mime=mime, pic_type=pic_type, description=f"{res.source_label} {label}", width=w, height=h
        )
        self._art_badge_state[tab] = f"From {res.source_label}"
        if tab == "song":
            self.palette_mgr.set_cover_color(_dominant_rgb(res.data), animate=True)
        if tab == self._active_art_tab:
            self._refresh_art_preview()
        self.art_fetch_status.setText(f"Found on {res.source_label} ({w}×{h}). Click Save / Export to embed.")
        self.status_lbl.setText(f"Fetched {label} artwork from {res.source_label}.")

    def _apply_filename_parse(self, force: bool = True) -> None:
        if not self.track:
            return
        pf = parser.parse_filename(self.track.filepath)
        applied = []
        if pf.artist and (force or not self._edits["artists"].text().strip()):
            self._edits["artists"].setText(pf.artist)
            applied.append(f"Artist='{pf.artist}'")
        if pf.title and (force or not self._edits["title"].text().strip()):
            self._edits["title"].setText(pf.title)
            applied.append(f"Title='{pf.title}'")
        if pf.track_number and (force or not self._edits["track_number"].text().strip()):
            self._edits["track_number"].setText(pf.track_number)
            applied.append(f"Track={pf.track_number}")
        if pf.disc_number and (force or not self._edits["disc_number"].text().strip()):
            self._edits["disc_number"].setText(pf.disc_number)
            applied.append(f"Disc={pf.disc_number}")
        self._prefill_art_query()
        if applied:
            self.hdr_title.setText(self._edits["title"].text().strip() or Path(self.track.filepath).stem)
            self.status_lbl.setText(f"Recognized ({pf.pattern_matched}): " + ", ".join(applied))
        else:
            self.status_lbl.setText("Could not extract tags from filename pattern.")

    # ------------------------------------------------------------ LRC Audio Preview Player
    def _toggle_play_pause(self) -> None:
        if not self.track:
            QMessageBox.information(self, "No File", "Open an audio file first.")
            return
        if self.media_player.source().isEmpty():
            self.media_player.setSource(QUrl.fromLocalFile(self.track.filepath))
        if self.media_player.playbackState() == QMediaPlayer.PlayingState:
            self.media_player.pause()
        else:
            self.media_player.play()

    def _on_playback_state_changed(self, state) -> None:
        if state == QMediaPlayer.PlayingState:
            self.play_btn.setText("\u23f8")  # Pause icon
            self._pos_timer.start()
        else:
            self.play_btn.setText("\u25b6")  # Play icon
            self._pos_timer.stop()
            self._update_seek_readout()

    def _on_media_duration_changed(self, dur_ms: int) -> None:
        if dur_ms > 0:
            self.seek_slider.setRange(0, dur_ms)
            self.dur_time_lbl.setText(lrc.ms_to_timestamp(dur_ms, milliseconds=True))

    def _update_seek_readout(self) -> None:
        if self._is_seeking:
            return
        pos_ms = int(self.media_player.position())
        self.seek_slider.setValue(pos_ms)
        self.cur_time_lbl.setText(lrc.ms_to_timestamp(pos_ms, milliseconds=True))
        self._highlight_lrc_for_pos(pos_ms)

    def _on_seek_pressed(self) -> None:
        self._is_seeking = True

    def _on_seek_moved(self, pos_ms: int) -> None:
        self.cur_time_lbl.setText(lrc.ms_to_timestamp(pos_ms, milliseconds=True))
        self._highlight_lrc_for_pos(pos_ms)

    def _on_seek_released(self) -> None:
        self._is_seeking = False
        target = self.seek_slider.value()
        self.media_player.setPosition(target)
        self.cur_time_lbl.setText(lrc.ms_to_timestamp(target, milliseconds=True))
        self._highlight_lrc_for_pos(target)

    def _highlight_lrc_for_pos(self, pos_ms: int) -> None:
        """Find the active lyric row for pos_ms and highlight it in the active theme color."""
        times = self._lrc_row_times_ms
        if not times or self.lrc_table.rowCount() == 0:
            self._set_active_lrc_row(-1)
            return
        active = -1
        for i, t_ms in enumerate(times):
            if t_ms <= pos_ms:
                active = i
            else:
                break
        self._set_active_lrc_row(active)

    def _set_active_lrc_row(self, row: int) -> None:
        if row == self._active_lrc_row:
            return
        prev = self._active_lrc_row
        self._active_lrc_row = row
        self._lrc_sync_guard = True
        try:
            if 0 <= prev < self.lrc_table.rowCount():
                self._apply_lrc_row_style(prev, active=False)
            if 0 <= row < self.lrc_table.rowCount():
                self._apply_lrc_row_style(row, active=True)
                target_item = self.lrc_table.item(row, 2) or self.lrc_table.item(row, 0)
                if target_item:
                    self.lrc_table.scrollToItem(target_item, QTableWidget.PositionAtCenter)
        finally:
            self._lrc_sync_guard = False

    def _apply_lrc_row_style(self, row: int, active: bool) -> None:
        pm = self.palette_mgr
        sp = pm.spec
        acc = pm.accent
        if active:
            alpha = 68 if sp["is_dark"] else 54
            bg = QBrush(QColor(acc.red(), acc.green(), acc.blue(), alpha))
            ts_fg = QBrush(pm.accent_text)
            txt_fg = QBrush(QColor(sp["text"]))
        else:
            bg = QBrush(Qt.transparent)
            ts_fg = QBrush(QColor(sp["text_muted"]))
            txt_fg = QBrush(QColor(sp["text"]))

        for col in (0, 2):
            item = self.lrc_table.item(row, col)
            if item is None:
                continue
            item.setBackground(bg)
            item.setForeground(ts_fg if col == 0 else txt_fg)
            f = item.font()
            f.setBold(active)
            item.setFont(f)

        # Tint the cell-widget containers (Nudge & Del) so the highlight spans full row width
        tint = f"rgba({acc.red()},{acc.green()},{acc.blue()},{68 if sp['is_dark'] else 54})" if active else "transparent"
        for col in (1, 3):
            w = self.lrc_table.cellWidget(row, col)
            if w is not None:
                w.setStyleSheet(f"background: {tint};")

    def _repaint_active_lrc_row(self) -> None:
        if 0 <= self._active_lrc_row < self.lrc_table.rowCount():
            self._lrc_sync_guard = True
            try:
                self._apply_lrc_row_style(self._active_lrc_row, active=True)
            finally:
                self._lrc_sync_guard = False

    def _stamp_selected_lrc_row(self) -> None:
        r = self.lrc_table.currentRow()
        if r < 0:
            if self.lrc_table.rowCount() == 0:
                return
            r = 0
        pos_ms = int(self.media_player.position())
        ts_str = lrc.ms_to_timestamp(pos_ms, milliseconds=True)
        ts_item = self.lrc_table.item(r, 0)
        if ts_item:
            self._lrc_sync_guard = True
            ts_item.setText(ts_str)
            self._lrc_sync_guard = False
            self._sync_raw_from_timeline()
            self.status_lbl.setText(f"Stamped row {r + 1} with [{ts_str}]")
            if r + 1 < self.lrc_table.rowCount():
                self.lrc_table.setCurrentCell(r + 1, 2)

    def closeEvent(self, event) -> None:
        self._pos_timer.stop()
        self.media_player.stop()
        self.media_player.setSource(QUrl())
        super().closeEvent(event)

    # ------------------------------------------------------------ Lyrics & LRC
    def _paste_lrc_from_clipboard(self) -> None:
        cb = QApplication.clipboard().text()
        if not cb or not cb.strip():
            self.status_lbl.setText("Clipboard is empty.")
            return
        self.lyrics_edit.setPlainText(cb)
        self._sync_timeline_from_raw()
        self._style_badge_label(self.lyr_badge_pill, "Imported")
        self.status_lbl.setText(f"Pasted {len(cb.splitlines())} line(s) from clipboard — edit timestamps freely.")

    def _copy_lrc_to_clipboard(self) -> None:
        txt = self.lyrics_edit.toPlainText()
        if txt:
            QApplication.clipboard().setText(txt)
            self.status_lbl.setText("Copied LRC text to clipboard.")

    def _on_raw_lrc_changed(self) -> None:
        self._update_lrc_mode()
        if not self._lrc_sync_guard:
            self._sync_timeline_from_raw()

    def _sync_timeline_from_raw(self) -> None:
        if self._lrc_sync_guard:
            return
        self._lrc_sync_guard = True
        try:
            raw = self.lyrics_edit.toPlainText()
            headers, entries, _ = lrc.parse_lrc(raw)
            self._lrc_headers = headers
            self._lrc_row_times_ms = [t_ms for t_ms, _ in entries]
            self._active_lrc_row = -1
            self.lrc_table.setRowCount(0)
            for idx, (t_ms, text) in enumerate(entries):
                self._insert_lrc_table_row(idx, lrc.ms_to_timestamp(t_ms), text)
        finally:
            self._lrc_sync_guard = False
        self._highlight_lrc_for_pos(int(self.media_player.position()))

    def _insert_lrc_table_row(self, row: int, ts_str: str, text: str) -> None:
        self.lrc_table.insertRow(row)
        ts_item = QTableWidgetItem(ts_str)
        ts_item.setTextAlignment(Qt.AlignCenter)
        self.lrc_table.setItem(row, 0, ts_item)

        # Per-line nudge buttons: -0.5s, -0.1s, +0.1s, +0.5s
        nudge_w = QWidget()
        nl = QHBoxLayout(nudge_w)
        nl.setContentsMargins(2, 2, 2, 2)
        nl.setSpacing(2)
        for lbl, delta in (("-0.5", -500), ("-0.1", -100), ("+0.1", 100), ("+0.5", 500)):
            b = QPushButton(lbl)
            b.setObjectName("smallBtn")
            b.setFixedWidth(42)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, d=delta, r_w=nudge_w: self._nudge_row_widget(r_w, d))
            nl.addWidget(b)
        self.lrc_table.setCellWidget(row, 1, nudge_w)

        txt_item = QTableWidgetItem(text)
        self.lrc_table.setItem(row, 2, txt_item)

        del_btn = QPushButton("×")
        del_btn.setObjectName("smallBtn")
        del_btn.setFixedWidth(36)
        del_btn.setFocusPolicy(Qt.NoFocus)
        del_btn.clicked.connect(lambda _=False, btn=del_btn: self._delete_row_widget(btn))
        act_w = QWidget()
        al = QHBoxLayout(act_w)
        al.setContentsMargins(2, 2, 2, 2)
        al.addWidget(del_btn)
        self.lrc_table.setCellWidget(row, 3, act_w)

    def _row_for_widget(self, w: QWidget) -> int:
        for r in range(self.lrc_table.rowCount()):
            if self.lrc_table.cellWidget(r, 1) is w or self.lrc_table.cellWidget(r, 3) is w:
                return r
        return -1

    def _nudge_row_widget(self, w: QWidget, delta_ms: int) -> None:
        r = self._row_for_widget(w)
        if r < 0:
            return
        ts_item = self.lrc_table.item(r, 0)
        if not ts_item:
            return
        parsed_ms = lrc.parse_single_timestamp(ts_item.text())
        cur_ms = parsed_ms if parsed_ms is not None else 0
        new_ms = max(0, cur_ms + delta_ms)
        self._lrc_sync_guard = True
        ts_item.setText(lrc.ms_to_timestamp(new_ms))
        self._lrc_sync_guard = False
        self._sync_raw_from_timeline()

    def _delete_row_widget(self, btn: QWidget) -> None:
        parent = btn.parentWidget()
        if not parent:
            return
        r = self._row_for_widget(parent)
        if r >= 0:
            self.lrc_table.removeRow(r)
            self._sync_raw_from_timeline()

    def _on_lrc_table_item_changed(self, _item: QTableWidgetItem) -> None:
        if not self._lrc_sync_guard:
            self._sync_raw_from_timeline()

    def _sync_raw_from_timeline(self) -> None:
        if self._lrc_sync_guard:
            return
        self._lrc_sync_guard = True
        try:
            lines = [f"[{k}:{v}]" for k, v in self._lrc_headers if k and v]
            if lines and self.lrc_table.rowCount() > 0:
                lines.append("")
            new_times: List[int] = []
            for r in range(self.lrc_table.rowCount()):
                ts = (self.lrc_table.item(r, 0).text().strip() if self.lrc_table.item(r, 0) else "00:00.00").strip("[]")
                txt = self.lrc_table.item(r, 2).text() if self.lrc_table.item(r, 2) else ""
                p_ms = lrc.parse_single_timestamp(ts)
                new_times.append(p_ms if p_ms is not None else 0)
                lines.append(f"[{ts}]{txt}")
            self._lrc_row_times_ms = new_times
            self.lyrics_edit.setPlainText("\n".join(lines))
            self._update_lrc_mode()
        finally:
            self._lrc_sync_guard = False
        self._highlight_lrc_for_pos(int(self.media_player.position()))

    def _add_lrc_row(self) -> None:
        row = self.lrc_table.rowCount()
        ts = "00:00.00"
        if row > 0 and self.lrc_table.item(row - 1, 0):
            prev_ms = lrc.parse_single_timestamp(self.lrc_table.item(row - 1, 0).text())
            if prev_ms is not None:
                ts = lrc.ms_to_timestamp(prev_ms + 3000)
        self._lrc_sync_guard = True
        self._insert_lrc_table_row(row, ts, "New lyric line")
        self._lrc_sync_guard = False
        self._sync_raw_from_timeline()

    def _sort_lrc_rows(self) -> None:
        raw = self.lyrics_edit.toPlainText()
        headers, entries, _ = lrc.parse_lrc(raw)
        entries.sort(key=lambda x: x[0])
        out = [f"[{k}:{v}]" for k, v in headers if k and v]
        if out and entries:
            out.append("")
        out.extend(f"[{lrc.ms_to_timestamp(ms)}]{txt}" for ms, txt in entries)
        self.lyrics_edit.setPlainText("\n".join(out))
        self._sync_timeline_from_raw()
        self.status_lbl.setText("Sorted LRC timeline chronologically.")

    def _update_lrc_mode(self) -> None:
        self.lyr_mode_lbl.setText(f"Mode: {lrc.detect_lyrics_mode(self.lyrics_edit.toPlainText())}")

    def _start_lyrics_fetch(self) -> None:
        title = self._edits["title"].text().strip()
        artist = self._edits["artists"].text().strip()
        album = self._edits["album"].text().strip()
        dur = self.track.tech.duration_sec if self.track else 0.0
        source = self.lyr_src_combo.currentData() or "auto"
        if not title:
            QMessageBox.information(self, "Missing Title", "Enter a song Title in the Info & Artwork tab first.")
            return

        self._lyr_fetch_seq += 1
        req_id = self._lyr_fetch_seq
        self._style_badge_label(self.lyr_badge_pill, "Searching…")
        self.lyr_fetch_btn.setEnabled(False)
        self.lyr_fetch_btn.setText("Searching…")
        self.status_lbl.setText(f"Searching lyrics on {self.lyr_src_combo.currentText()}…")

        def worker() -> None:
            res, err = lookup.fetch_online_lyrics(artist=artist, title=title, album=album, duration=dur, source=source)
            self.lyricsFetchDone.emit(req_id, res, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_lyrics_fetch_done(self, req_id: int, res: Optional[lookup.LyricsResult], err: str) -> None:
        if req_id != self._lyr_fetch_seq:
            return
        self.lyr_fetch_btn.setEnabled(True)
        if res is None:
            self._style_badge_label(self.lyr_badge_pill, "Failed")
            self.lyr_fetch_btn.setText("Retry")
            self.status_lbl.setText(f"Lyrics not found: {err}")
            QMessageBox.information(self, "No Lyrics Found", err or "No matching lyrics found.")
            return
        self.lyr_fetch_btn.setText("Fetch Lyrics Online")
        self._lrc_sync_guard = True
        self.lyrics_edit.setPlainText(res.text)
        self._lrc_sync_guard = False
        self._sync_timeline_from_raw()
        self._update_lrc_mode()
        self._style_badge_label(self.lyr_badge_pill, f"From {res.source_label}")
        kind = "Synced LRC" if res.is_synced else "Plain Text"
        self.status_lbl.setText(f"Fetched {kind} lyrics from {res.source_label}! Edit any line in Raw LRC or Timeline Rows.")

    def _import_lrc(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Import Lyrics", "", "Lyrics (*.lrc *.txt)")
        if fp:
            self.lyrics_edit.setPlainText(Path(fp).read_text(encoding="utf-8", errors="replace"))
            self._sync_timeline_from_raw()
            self.status_lbl.setText(f"Imported lyrics from {fp} — ready to edit line-by-line.")

    def _export_lrc(self) -> None:
        raw = self.lyrics_edit.toPlainText().strip()
        if not raw:
            return
        default = str(Path(self.track.filepath).with_suffix(".lrc")) if self.track else "lyrics.lrc"
        dest, _ = QFileDialog.getSaveFileName(self, "Save Sidecar .lrc", default, "LRC (*.lrc);;Text (*.txt)")
        if dest:
            Path(dest).write_text(raw + "\n", encoding="utf-8", newline="\n")
            self.status_lbl.setText(f"Saved sidecar lyrics: {dest}")

    def _shift_lrc(self, sign: int) -> None:
        try:
            delta = int(self.shift_edit.text()) * sign
        except ValueError:
            QMessageBox.warning(self, "Invalid Offset", "Enter an integer millisecond value.")
            return
        self.lyrics_edit.setPlainText(lrc.shift_lrc(self.lyrics_edit.toPlainText(), delta))
        self._sync_timeline_from_raw()
        self.status_lbl.setText(f"Shifted LRC timestamps by {delta:+d} ms (baked into lines).")

    def _auto_fill_lrc_headers(self) -> None:
        out = lrc.auto_fill_headers(
            self.lyrics_edit.toPlainText(),
            self._edits["title"].text().strip(),
            self._edits["artists"].text().strip(),
            self._edits["album"].text().strip(),
        )
        self.lyrics_edit.setPlainText(out)

    def _strip_lrc_timestamps(self) -> None:
        self.lyrics_edit.setPlainText(lrc.strip_timestamps(self.lyrics_edit.toPlainText()))

    def _validate_lrc(self) -> None:
        dur = self.track.tech.duration_sec if self.track else 0.0
        issues = lrc.validate_lrc(self.lyrics_edit.toPlainText(), dur)
        if not issues:
            QMessageBox.information(self, "LRC Valid", "No timestamp issues detected!")
        else:
            QMessageBox.warning(
                self,
                f"{len(issues)} LRC Issue(s)",
                "\n".join(f"Line {i.line_num} [{i.severity.upper()}]: {i.message}" for i in issues[:15]),
            )

    # ------------------------------------------------------------ Custom Tags & Tech
    def _refresh_custom_table(self) -> None:
        self.custom_table.setRowCount(0)
        if not self.track:
            return
        for k, v in self.track.custom_tags:
            r = self.custom_table.rowCount()
            self.custom_table.insertRow(r)
            self.custom_table.setItem(r, 0, QTableWidgetItem(k))
            self.custom_table.setItem(r, 1, QTableWidgetItem(v))

    def _add_custom_tag(self) -> None:
        k = self.new_key_edit.text().strip()
        v = self.new_val_edit.text()
        if not k:
            return
        r = self.custom_table.rowCount()
        self.custom_table.insertRow(r)
        self.custom_table.setItem(r, 0, QTableWidgetItem(k))
        self.custom_table.setItem(r, 1, QTableWidgetItem(v))
        self.new_key_edit.clear()
        self.new_val_edit.clear()

    def _remove_custom_tag(self) -> None:
        r = self.custom_table.currentRow()
        if r >= 0:
            self.custom_table.removeRow(r)

    def _refresh_tech(self) -> None:
        if not self.track:
            return
        ti = self.track.tech
        self.tech_edit.setPlainText(
            "\n".join(
                [
                    f"File Path       : {self.track.filepath}",
                    f"Format / Codec  : {ti.format_name} ({ti.codec})",
                    f"Tag Container   : {ti.tag_format}",
                    f"Sample Rate     : {ti.sample_rate} Hz",
                    f"Bit Depth       : {ti.bit_depth if ti.bit_depth else 'N/A (lossy)'}",
                    f"Channels        : {ti.channels}",
                    f"Bitrate         : {ti.bitrate_kbps} kbps",
                    f"Duration        : {_fmt_duration(ti.duration_sec)} ({ti.duration_sec:.2f} s)",
                    f"File Size       : {_fmt_bytes(ti.file_size_bytes)} ({ti.file_size_bytes:,} bytes)",
                    f"FLAC PADDING    : {_fmt_bytes(ti.padding_bytes) if ti.padding_bytes is not None else 'N/A'}",
                    f"FLAC Audio MD5  : {ti.audio_md5}",
                ]
            )
        )


def _resource_path(rel_path: str) -> Path:
    """Resolve bundled resource path for both source runs and frozen EXEs (PyInstaller/Nuitka)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / rel_path


def main() -> None:
    # Ensure Windows taskbar & Task Manager group under our own icon instead of python.exe
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EQStudio.TagForge.1")
        except Exception:
            pass

    app = QApplication(sys.argv)
    icon_path = _resource_path("icon.ico")
    if not icon_path.exists():
        icon_path = _resource_path("icon.png")
    app_icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win = PyTagWindow()
    if not app_icon.isNull():
        win.setWindowIcon(app_icon)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()