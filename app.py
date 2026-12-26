"""VPlayer — Simple desktop TV show and movie player (Python + PySide6)."""

import argparse
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGraphicsRectItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QPushButton, QSlider, QSplitter, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from organizer import PREFS_FILE, load_json, parse_subtitles, save_json, scan_library

STYLE = """
QMainWindow, QWidget { background: #0d1017; color: #f2f4f8; font-family: "Segoe UI", Arial; font-size: 13px; }
QFrame#Sidebar { background: #131823; border-right: 1px solid #242c3d; }
QFrame#Card { background: #141925; border: 1px solid #242c3d; border-radius: 10px; padding: 8px; }
QFrame#DropBox { background: #141925; border: 2px dashed #7c5cff; border-radius: 14px; padding: 28px; }
QLabel#Title { font-size: 18px; font-weight: bold; }
QLabel#Muted { color: #94a0b8; font-size: 12px; }
QPushButton { background: #1e2536; border: 1px solid #2f384f; border-radius: 6px; padding: 7px 12px; font-weight: 600; }
QPushButton:hover { background: #29334a; }
QPushButton#Primary { background: #7c5cff; border-color: #7c5cff; color: #fff; }
QLineEdit, QComboBox { background: #0a0d13; border: 1px solid #2b3449; border-radius: 6px; padding: 5px 8px; }
QListWidget { background: #141925; border: 1px solid #242c3d; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 7px 9px; border-radius: 5px; }
QListWidget::item:selected { background: #2c2459; color: #fff; }
QTabBar::tab { background: #1a2030; padding: 6px 14px; border-radius: 5px; margin-right: 4px; }
QTabBar::tab:selected { background: #7c5cff; color: #fff; font-weight: bold; }
"""


def default_prefs():
    return {"enabled": True, "language": "auto", "delay": 0.0, "size": 24, "color": "#ffffff", "bg": 185}


def fmt_time(ms):
    h, rem = divmod(max(0, ms // 1000), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_size(b):
    if b >= 1_000_000_000:
        return f"{b / 1_000_000_000:.1f} GB"
    return f"{max(1, b // 1_000_000)} MB" if b >= 1_000_000 else f"{b // 1024} KB"


def make_label(text, name=None, align=None):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    if align:
        lbl.setAlignment(align)
    return lbl


class VideoView(QGraphicsView):
    """Displays the video with a crisp subtitle text layer drawn right on top."""

    def __init__(self, on_double_click):
        super().__init__()
        self.on_double_click = on_double_click
        self.setScene(QGraphicsScene(self))
        self.setStyleSheet("background: #000; border: none;")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.video_item = QGraphicsVideoItem()
        self.video_item.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.sub_bg = QGraphicsRectItem()
        self.sub_bg.setPen(Qt.PenStyle.NoPen)
        self.sub_bg.setZValue(9)
        self.sub_text = QGraphicsTextItem()
        self.sub_text.setZValue(10)
        opt = self.sub_text.document().defaultTextOption()
        opt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub_text.document().setDefaultTextOption(opt)

        for item in (self.video_item, self.sub_bg, self.sub_text):
            self.scene().addItem(item)
        self.sub_bg.hide()
        self.sub_text.hide()
        self.bg_alpha = 185
        self.current_text = ""

    def mouseDoubleClickEvent(self, event):
        self.on_double_click()
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        rect = QRectF(0, 0, self.viewport().width(), self.viewport().height())
        self.scene().setSceneRect(rect)
        self.video_item.setSize(rect.size())
        self._place_subtitle()

    def set_style(self, size, color, bg_alpha):
        self.bg_alpha = int(bg_alpha)
        self.sub_text.setFont(QFont("Segoe UI", int(size), QFont.Weight.DemiBold))
        self.sub_text.setDefaultTextColor(QColor(color))
        self._place_subtitle()

    def set_text(self, text):
        if text == self.current_text:
            return
        self.current_text = text
        self.sub_text.setVisible(bool(text))
        if not text:
            self.sub_bg.hide()
            return
        self.sub_text.setPlainText(text)
        self._place_subtitle()

    def _place_subtitle(self):
        if not self.current_text:
            return
        w, h = max(200.0, self.viewport().width()), max(120.0, self.viewport().height())
        box_w = min(w * 0.84, 960.0)
        self.sub_text.setTextWidth(box_w)
        text_w = min(self.sub_text.document().idealWidth(), box_w)
        text_h = self.sub_text.boundingRect().height()
        y = h - text_h - max(22.0, h * 0.06)
        self.sub_text.setPos((w - box_w) / 2, y)

        if self.bg_alpha <= 0:
            self.sub_bg.hide()
        else:
            self.sub_bg.setBrush(QBrush(QColor(0, 0, 0, self.bg_alpha)))
            self.sub_bg.setRect((w - text_w) / 2 - 12, y - 5, text_w + 24, text_h + 10)
            self.sub_bg.show()


class VPlayer(QMainWindow):
    def __init__(self, data_file, start_paths=None):
        super().__init__()
        self.setWindowTitle("VPlayer — Desktop Video Player")
        self.resize(1180, 740)
        self.setAcceptDrops(True)

        self.data_file = Path(data_file)
        self.state = load_json(self.data_file, {"paths": [], "overrides": {}, "cached_prefs": {}})
        for p in start_paths or []:
            self._remember_path(p)
        save_json(self.data_file, self.state)

        self.library = {"tv_shows": [], "movies": []}
        self.prefs_map = {}       # show_key -> prefs dict
        self.sub_cache = {}       # subtitle_path -> (cues, starts, max_dur)
        self.cues = []            # active subtitle cues [(start, end, text), ...]
        self.cue_starts = []      # parallel list of start times for fast bisect lookup
        self.max_cue_dur = 0.0
        self.playing = None       # active episode or movie context
        self.seeking = False
        self.fullscreen = False

        # Qt's built-in audio/video player (uses FFmpeg under the hood)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.9)
        self.player.setAudioOutput(self.audio)

        self._build_ui()
        self.player.setVideoOutput(self.view.video_item)
        self._connect_events()
        self.refresh_library()

    # ---------- UI layout ----------

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame(objectName="Sidebar")
        self.sidebar.setFixedWidth(230)
        sb = QVBoxLayout(self.sidebar)
        sb.setContentsMargins(12, 14, 12, 12)
        sb.addWidget(make_label("▶ VPlayer", "Title"))

        self.btn_tv = QPushButton("TV Shows (0)")
        self.btn_movies = QPushButton("Movies (0)")
        self.btn_now = QPushButton("Now Playing", enabled=False)
        self.btn_add_dir = QPushButton("+ Add Folder", objectName="Primary")
        self.btn_add_files = QPushButton("+ Add Files")
        self.paths_list = QListWidget()
        self.btn_rm_path = QPushButton("Remove Selected")
        for w in (self.btn_tv, self.btn_movies, self.btn_now, self.btn_add_dir, self.btn_add_files):
            sb.addWidget(w)
        sb.addWidget(make_label("Saved Folders", "Muted"))
        sb.addWidget(self.paths_list, 1)
        sb.addWidget(self.btn_rm_path)
        shell.addWidget(self.sidebar)

        # Pages: 0=Welcome, 1=TV Shows, 2=Movies, 3=Player
        self.pages = QStackedWidget()
        shell.addWidget(self.pages, 1)

        # Page 0: Welcome drop zone
        welcome = QWidget()
        wl = QVBoxLayout(welcome)
        box = QFrame(objectName="DropBox")
        bl = QVBoxLayout(box)
        bl.addWidget(make_label("Drag & drop TV show folders or movies here", "Title", Qt.AlignmentFlag.AlignCenter))
        bl.addWidget(make_label("TV shows are sorted by Season & Episode. Movies stay separate.\nAdded folders are saved automatically for next time.", "Muted", Qt.AlignmentFlag.AlignCenter))
        row = QHBoxLayout()
        self.btn_hero_dir = QPushButton("Choose Folder", objectName="Primary")
        self.btn_hero_files = QPushButton("Choose Files")
        row.addStretch()
        row.addWidget(self.btn_hero_dir)
        row.addWidget(self.btn_hero_files)
        row.addStretch()
        bl.addLayout(row)
        wl.addStretch()
        wl.addWidget(box, 0, Qt.AlignmentFlag.AlignCenter)
        wl.addStretch()
        self.pages.addWidget(welcome)

        # Page 1: TV Shows
        tv_page = QWidget()
        tl = QVBoxLayout(tv_page)
        tv_top = QHBoxLayout()
        self.tv_search = QLineEdit(placeholderText="Search TV shows...")
        tv_top.addWidget(make_label("TV Shows", "Title"))
        tv_top.addStretch()
        tv_top.addWidget(self.tv_search)
        tl.addLayout(tv_top)

        split = QSplitter()
        self.shows_list = QListWidget()
        split.addWidget(self.shows_list)
        right = QWidget()
        rl = QVBoxLayout(right)
        rh = QHBoxLayout()
        self.lbl_show = make_label("Select a TV Show", "Title")
        self.lbl_show_info = make_label("", "Muted")
        self.btn_to_movies = QPushButton("Move to Movies")
        info_col = QVBoxLayout()
        info_col.addWidget(self.lbl_show)
        info_col.addWidget(self.lbl_show_info)
        rh.addLayout(info_col, 1)
        rh.addWidget(self.btn_to_movies)
        rl.addLayout(rh)
        self.season_tabs = QTabWidget()
        rl.addWidget(self.season_tabs, 1)
        split.addWidget(right)
        split.setSizes([270, 620])
        tl.addWidget(split, 1)
        self.pages.addWidget(tv_page)

        # Page 2: Movies
        mv_page = QWidget()
        ml = QVBoxLayout(mv_page)
        mv_top = QHBoxLayout()
        self.movie_search = QLineEdit(placeholderText="Search movies...")
        mv_top.addWidget(make_label("Movies", "Title"))
        mv_top.addStretch()
        mv_top.addWidget(self.movie_search)
        ml.addLayout(mv_top)
        self.movies_list = QListWidget()
        ml.addWidget(self.movies_list, 1)
        mv_btns = QHBoxLayout()
        self.btn_play_movie = QPushButton("▶ Play Selected", objectName="Primary")
        self.btn_to_tv = QPushButton("Move to TV Shows")
        mv_btns.addWidget(self.btn_play_movie)
        mv_btns.addWidget(self.btn_to_tv)
        mv_btns.addStretch()
        ml.addLayout(mv_btns)
        self.pages.addWidget(mv_page)

        # Page 3: Player + Subtitle Preferences
        pl_page = QWidget()
        pl = QVBoxLayout(pl_page)
        self.view = VideoView(self.toggle_fullscreen)
        pl.addWidget(self.view, 1)

        ctrl = QHBoxLayout()
        self.btn_play = QPushButton("⏸ Pause")
        self.btn_prev = QPushButton("⏮")
        self.btn_next = QPushButton("⏭")
        self.btn_rew = QPushButton("-10s")
        self.btn_fwd = QPushButton("+10s")
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.lbl_time = QLabel("00:00 / 00:00")
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(90)
        self.vol_slider.setMaximumWidth(90)
        self.chk_auto = QCheckBox("Auto-next")
        self.chk_auto.setChecked(True)
        self.btn_full = QPushButton("⛶")
        for w in (self.btn_play, self.btn_prev, self.btn_next, self.btn_rew, self.btn_fwd):
            ctrl.addWidget(w)
        ctrl.addWidget(self.seek_slider, 1)
        ctrl.addWidget(self.lbl_time)
        ctrl.addWidget(self.vol_slider)
        ctrl.addWidget(self.chk_auto)
        ctrl.addWidget(self.btn_full)
        pl.addLayout(ctrl)

        self.prefs_card = QFrame(objectName="Card")
        pc = QVBoxLayout(self.prefs_card)
        head = QHBoxLayout()
        self.lbl_playing = make_label("", "Title")
        self.lbl_err = QLabel("")
        self.lbl_err.setStyleSheet("color: #ff8e8e;")
        head.addWidget(self.lbl_playing)
        head.addStretch()
        head.addWidget(self.lbl_err)
        pc.addLayout(head)

        r1 = QHBoxLayout()
        self.cmb_track = QComboBox()
        self.btn_load_sub = QPushButton("+ Subtitle")
        self.chk_sub = QCheckBox("Subs On by Default")
        self.cmb_lang = QComboBox()
        for w in (QLabel("Track:"), self.cmb_track, self.btn_load_sub, self.chk_sub, QLabel("Pref Lang:"), self.cmb_lang):
            r1.addWidget(w)
        pc.addLayout(r1)

        r2 = QHBoxLayout()
        self.lbl_delay = QLabel("Sync: +0.0s")
        self.delay_btns = [(QPushButton(txt), val) for txt, val in (("-0.5s", -0.5), ("-0.1s", -0.1), ("0.0s", 0.0), ("+0.1s", 0.1), ("+0.5s", 0.5))]
        self.slider_size = QSlider(Qt.Orientation.Horizontal)
        self.slider_size.setRange(14, 44)
        self.slider_size.setValue(24)
        self.slider_size.setMaximumWidth(110)
        self.cmb_color = QComboBox()
        for name, hex_c in (("White", "#ffffff"), ("Yellow", "#ffe066"), ("Cyan", "#7ce8ff")):
            self.cmb_color.addItem(name, hex_c)
        self.cmb_bg = QComboBox()
        for name, alpha in (("Dark Box", 185), ("Solid Black", 235), ("None", 0)):
            self.cmb_bg.addItem(name, alpha)
        r2.addWidget(self.lbl_delay)
        for btn, _ in self.delay_btns:
            r2.addWidget(btn)
        r2.addWidget(QLabel("Size:"))
        r2.addWidget(self.slider_size)
        r2.addWidget(self.cmb_color)
        r2.addWidget(self.cmb_bg)
        pc.addLayout(r2)

        r3 = QHBoxLayout()
        self.btn_save = QPushButton("Save Subtitle Preferences to Show Folder", objectName="Primary")
        self.lbl_status = make_label("", "Muted")
        r3.addWidget(self.btn_save)
        r3.addWidget(self.lbl_status, 1)
        pc.addLayout(r3)
        pl.addWidget(self.prefs_card)
        self.pages.addWidget(pl_page)

    def _connect_events(self):
        self.btn_tv.clicked.connect(lambda: self.show_page(1))
        self.btn_movies.clicked.connect(lambda: self.show_page(2))
        self.btn_now.clicked.connect(lambda: self.show_page(3))
        self.btn_add_dir.clicked.connect(self.pick_folder)
        self.btn_hero_dir.clicked.connect(self.pick_folder)
        self.btn_add_files.clicked.connect(self.pick_files)
        self.btn_hero_files.clicked.connect(self.pick_files)
        self.btn_rm_path.clicked.connect(self.remove_path)

        self.tv_search.textChanged.connect(self.fill_shows)
        self.shows_list.currentRowChanged.connect(self.fill_seasons)
        self.btn_to_movies.clicked.connect(self.move_show_to_movies)
        self.movie_search.textChanged.connect(self.fill_movies)
        self.movies_list.itemDoubleClicked.connect(lambda: self.play_selected_movie())
        self.btn_play_movie.clicked.connect(self.play_selected_movie)
        self.btn_to_tv.clicked.connect(self.move_movie_to_tv)

        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_prev.clicked.connect(lambda: self.play_neighbor(-1))
        self.btn_next.clicked.connect(lambda: self.play_neighbor(1))
        self.btn_rew.clicked.connect(lambda: self.seek_by(-10_000))
        self.btn_fwd.clicked.connect(lambda: self.seek_by(10_000))
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek_slider.sliderReleased.connect(self.end_seek)
        self.vol_slider.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.btn_full.clicked.connect(self.toggle_fullscreen)

        self.player.positionChanged.connect(self.on_position)
        self.player.durationChanged.connect(lambda d: self.seek_slider.setRange(0, max(0, d)))
        self.player.playbackStateChanged.connect(lambda s: self.btn_play.setText("⏸ Pause" if s == QMediaPlayer.PlaybackState.PlayingState else "▶ Play"))
        self.player.mediaStatusChanged.connect(lambda st: self.play_neighbor(1) if st == QMediaPlayer.MediaStatus.EndOfMedia and self.chk_auto.isChecked() else None)
        self.player.errorOccurred.connect(lambda _e, msg: self.lbl_err.setText(msg))

        self.cmb_track.currentIndexChanged.connect(lambda: self.load_cue_file(self.cmb_track.currentData() or ""))
        self.btn_load_sub.clicked.connect(self.pick_subtitle)
        self.chk_sub.toggled.connect(self.on_sub_pref_change)
        self.cmb_lang.currentIndexChanged.connect(self.on_sub_pref_change)
        for btn, val in self.delay_btns:
            btn.clicked.connect(lambda _=False, v=val: self.set_delay(v))
        self.slider_size.valueChanged.connect(self.on_style_change)
        self.cmb_color.currentIndexChanged.connect(self.on_style_change)
        self.cmb_bg.currentIndexChanged.connect(self.on_style_change)
        self.btn_save.clicked.connect(self.save_prefs)

        QShortcut(QKeySequence("Space"), self).activated.connect(self._space_toggle)
        QShortcut(QKeySequence("Left"), self).activated.connect(lambda: self.seek_by(-5_000) if self.pages.currentIndex() == 3 else None)
        QShortcut(QKeySequence("Right"), self).activated.connect(lambda: self.seek_by(5_000) if self.pages.currentIndex() == 3 else None)
        QShortcut(QKeySequence("F"), self).activated.connect(lambda: self.toggle_fullscreen() if self.pages.currentIndex() == 3 else None)
        QShortcut(QKeySequence("Escape"), self).activated.connect(lambda: self.toggle_fullscreen(False) if self.fullscreen else None)

    # ---------- Drag & Drop + Saved Folders ----------

    def _remember_path(self, raw_path):
        p = Path(raw_path).expanduser()
        if not p.exists():
            return False
        s = str(p.resolve())
        if s not in self.state["paths"]:
            self.state["paths"].append(s)
            return True
        return False

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        added = sum(self._remember_path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile())
        if added:
            save_json(self.data_file, self.state)
            self.refresh_library(auto_open=True)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose TV Show or Movie Folder")
        if folder:
            self._remember_path(folder)
            save_json(self.data_file, self.state)
            self.refresh_library(auto_open=True)

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choose Videos", "", "Videos (*.mp4 *.m4v *.mkv *.webm *.mov *.avi *.ogv)")
        if files:
            for f in files:
                self._remember_path(f)
            save_json(self.data_file, self.state)
            self.refresh_library(auto_open=True)

    def remove_path(self):
        row = self.paths_list.currentRow()
        if 0 <= row < len(self.state["paths"]):
            self.state["paths"].pop(row)
            save_json(self.data_file, self.state)
            self.refresh_library()

    # ---------- Library Views ----------

    def refresh_library(self, auto_open=False):
        self.library = scan_library(self.state["paths"], self.state["overrides"])
        self.prefs_map.clear()
        for show in self.library["tv_shows"]:
            folder_prefs = next((load_json(Path(f) / PREFS_FILE, None) for f in show["folders"] if (Path(f) / PREFS_FILE).is_file()), None)
            raw = folder_prefs or self.state["cached_prefs"].get(show["key"]) or {}
            prefs = default_prefs()
            prefs.update(raw.get("subtitles", raw) if isinstance(raw, dict) else {})
            self.prefs_map[show["key"]] = prefs

        self.paths_list.clear()
        for p in self.state["paths"]:
            item = QListWidgetItem(f"📁 {Path(p).name}")
            item.setToolTip(p)
            self.paths_list.addItem(item)

        n_tv, n_mv = len(self.library["tv_shows"]), len(self.library["movies"])
        self.btn_tv.setText(f"TV Shows ({n_tv})")
        self.btn_movies.setText(f"Movies ({n_mv})")
        self.fill_shows()
        self.fill_movies()

        if self.pages.currentIndex() != 3:
            if not n_tv and not n_mv:
                self.pages.setCurrentIndex(0)
            elif auto_open or self.pages.currentIndex() == 0:
                self.pages.setCurrentIndex(1 if n_tv else 2)

    def show_page(self, idx):
        empty = not self.library["tv_shows"] and not self.library["movies"]
        self.pages.setCurrentIndex(0 if idx in (1, 2) and empty else idx)

    def fill_shows(self):
        q = self.tv_search.text().strip().lower()
        self.shows_list.clear()
        for show in self.library["tv_shows"]:
            if q and q not in show["title"].lower():
                continue
            saved = " ✓" if any((Path(f) / PREFS_FILE).is_file() for f in show["folders"]) else ""
            item = QListWidgetItem(f"{show['title']} ({len(show['seasons'])}S · {show['episode_count']}E){saved}")
            item.setData(Qt.ItemDataRole.UserRole, show)
            self.shows_list.addItem(item)
        if self.shows_list.count():
            self.shows_list.setCurrentRow(0)
        else:
            self.lbl_show.setText("No TV shows loaded")
            self.lbl_show_info.setText("")
            self.season_tabs.clear()

    def fill_seasons(self, row):
        self.season_tabs.clear()
        item = self.shows_list.item(row)
        if not item:
            return
        show = item.data(Qt.ItemDataRole.UserRole)
        self.lbl_show.setText(show["title"])
        self.lbl_show_info.setText(", ".join(show["folders"]) or "Loose files")
        for season in show["seasons"]:
            lst = QListWidget()
            for ep in season["episodes"]:
                sub_tag = f"  [{len(ep['subtitles'])} sub]" if ep["subtitles"] else ""
                li = QListWidgetItem(f"{ep['code']} — {ep['title']} ({fmt_size(ep['size'])}){sub_tag}")
                li.setData(Qt.ItemDataRole.UserRole, ep)
                lst.addItem(li)
            lst.itemDoubleClicked.connect(lambda clicked, s=show: self.play_item(clicked.data(Qt.ItemDataRole.UserRole), s))
            self.season_tabs.addTab(lst, f"{season['label']} ({len(season['episodes'])})")

    def fill_movies(self):
        q = self.movie_search.text().strip().lower()
        self.movies_list.clear()
        for m in self.library["movies"]:
            if q and q not in m["title"].lower():
                continue
            yr = f" ({m['year']})" if m["year"] else ""
            subs = f" · {len(m['subtitles'])} sub" if m["subtitles"] else ""
            li = QListWidgetItem(f"🎬 {m['title']}{yr} — {fmt_size(m['size'])}{subs}")
            li.setData(Qt.ItemDataRole.UserRole, m)
            self.movies_list.addItem(li)

    def play_selected_movie(self):
        if item := self.movies_list.currentItem():
            self.play_item(item.data(Qt.ItemDataRole.UserRole), None)

    def move_show_to_movies(self):
        if item := self.shows_list.currentItem():
            show = item.data(Qt.ItemDataRole.UserRole)
            for s in show["seasons"]:
                for ep in s["episodes"]:
                    self.state["overrides"][ep["path"]] = "movie"
            save_json(self.data_file, self.state)
            self.refresh_library()
            self.show_page(2)

    def move_movie_to_tv(self):
        if item := self.movies_list.currentItem():
            movie = item.data(Qt.ItemDataRole.UserRole)
            self.state["overrides"][movie["path"]] = "tv"
            save_json(self.data_file, self.state)
            self.refresh_library()
            self.show_page(1)

    # ---------- Playback & Subtitle Controls ----------

    def play_item(self, item, show=None):
        playlist = [e for s in show["seasons"] for e in s["episodes"]] if show else [item]
        idx = next((i for i, x in enumerate(playlist) if x["path"] == item["path"]), 0)
        key = show["key"] if show else f"movie::{item['path']}"
        self.playing = {"key": key, "item": item, "show": show, "playlist": playlist, "index": idx}

        self.lbl_err.setText("")
        self.lbl_status.setText("")
        self.btn_now.setEnabled(True)
        self.pages.setCurrentIndex(3)
        self.lbl_playing.setText(f"{show['title']} · {item['code']} — {item['title']}" if show else item["title"])
        self.btn_prev.setVisible(bool(show) and idx > 0)
        self.btn_next.setVisible(bool(show) and idx < len(playlist) - 1)
        self.btn_save.setText("Save Subtitle Preferences to Show Folder" if show else "Save Subtitle Preferences")

        self.load_subtitle_controls()
        self.player.setSource(QUrl.fromLocalFile(item["path"]))
        self.player.play()

    def play_neighbor(self, step):
        if not self.playing or not self.playing["show"]:
            return
        nxt = self.playing["index"] + step
        if 0 <= nxt < len(self.playing["playlist"]):
            self.play_item(self.playing["playlist"][nxt], self.playing["show"])

    def _prefs(self):
        key = self.playing["key"]
        if key not in self.prefs_map:
            saved = self.state["cached_prefs"].get(key) or {}
            prefs = default_prefs()
            prefs.update(saved.get("subtitles", saved) if isinstance(saved, dict) else {})
            self.prefs_map[key] = prefs
        return self.prefs_map[key]

    def load_subtitle_controls(self):
        prefs = self._prefs()
        subs = self.playing["item"]["subtitles"]
        show = self.playing["show"]

        self.cmb_track.blockSignals(True)
        self.cmb_track.clear()
        self.cmb_track.addItem("Off", "")
        for s in subs:
            self.cmb_track.addItem(f"{s['label']} ({s['name']})", s["path"])

        self.cmb_lang.blockSignals(True)
        self.cmb_lang.clear()
        self.cmb_lang.addItem("Auto", "auto")
        pool = [s for sn in show["seasons"] for ep in sn["episodes"] for s in ep["subtitles"]] if show else subs
        seen = {"auto"}
        for s in pool:
            if s["language"] not in seen:
                seen.add(s["language"])
                self.cmb_lang.addItem(s["label"], s["language"])
        self.cmb_lang.setCurrentIndex(max(0, self.cmb_lang.findData(prefs["language"])))
        self.cmb_lang.blockSignals(False)

        self.chk_sub.blockSignals(True)
        self.chk_sub.setChecked(prefs["enabled"])
        self.chk_sub.blockSignals(False)

        # Pick best matching subtitle file for this episode
        chosen = ""
        if prefs["enabled"] and subs:
            lang = prefs["language"]
            pick = (
                next((s for s in subs if s["language"] == lang and not s["is_forced"]), None)
                or next((s for s in subs if s["language"] == lang), None)
                or next((s for s in subs if s["language"] == "english" and not s["is_forced"]), None)
                or subs[0]
            )
            chosen = pick["path"]

        self.cmb_track.setCurrentIndex(max(0, self.cmb_track.findData(chosen)))
        self.cmb_track.blockSignals(False)
        self.lbl_delay.setText(f"Sync: {prefs['delay']:+.1f}s")
        for widget, setter, value in (
            (self.slider_size, self.slider_size.setValue, int(prefs["size"])),
            (self.cmb_color, self.cmb_color.setCurrentIndex, max(0, self.cmb_color.findData(prefs["color"]))),
            (self.cmb_bg, self.cmb_bg.setCurrentIndex, max(0, self.cmb_bg.findData(int(prefs["bg"])))),
        ):
            widget.blockSignals(True)
            setter(value)
            widget.blockSignals(False)
        self.view.set_style(prefs["size"], prefs["color"], prefs["bg"])
        self.load_cue_file(chosen)

    def load_cue_file(self, path):
        if not path:
            self.cues, self.cue_starts, self.max_cue_dur = [], [], 0.0
            self.view.set_text("")
            return
        if path not in self.sub_cache:
            cues = parse_subtitles(path)
            starts = [c[0] for c in cues]
            max_dur = max((c[1] - c[0] for c in cues), default=0.0)
            self.sub_cache[path] = (cues, starts, max_dur)
        self.cues, self.cue_starts, self.max_cue_dur = self.sub_cache[path]
        self.update_subtitle(self.player.position())

    def pick_subtitle(self):
        if not self.playing:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose Subtitle", "", "Subtitles (*.srt *.vtt *.ass *.ssa)")
        if path:
            self.cmb_track.addItem(f"Loaded: {Path(path).name}", path)
            self.cmb_track.setCurrentIndex(self.cmb_track.count() - 1)

    def on_sub_pref_change(self):
        if not self.playing:
            return
        prefs = self._prefs()
        prefs["enabled"] = self.chk_sub.isChecked()
        prefs["language"] = self.cmb_lang.currentData() or "auto"
        if not prefs["enabled"]:
            self.cmb_track.setCurrentIndex(0)

    def set_delay(self, value):
        if not self.playing:
            return
        prefs = self._prefs()
        prefs["delay"] = 0.0 if value == 0.0 else round(float(prefs["delay"]) + value, 1)
        self.lbl_delay.setText(f"Sync: {prefs['delay']:+.1f}s")
        self.update_subtitle(self.player.position())

    def on_style_change(self):
        if not self.playing:
            return
        prefs = self._prefs()
        prefs["size"] = self.slider_size.value()
        prefs["color"] = self.cmb_color.currentData()
        prefs["bg"] = self.cmb_bg.currentData()
        self.view.set_style(prefs["size"], prefs["color"], prefs["bg"])

    def save_prefs(self):
        if not self.playing:
            return
        prefs = self._prefs()
        self.state["cached_prefs"][self.playing["key"]] = prefs
        save_json(self.data_file, self.state)

        folders = self.playing["show"]["folders"] if self.playing["show"] else (
            [self.playing["item"]["folder"]] if self.playing["item"].get("folder") else []
        )
        saved = []
        for folder in folders:
            if Path(folder).is_dir():
                dest = Path(folder) / PREFS_FILE
                save_json(dest, prefs)
                saved.append(str(dest))
        self.lbl_status.setText(f"✓ Saved to {saved[0]}" if saved else "✓ Saved in app cache")
        if saved:
            self.fill_shows()

    # ---------- Playback helpers ----------

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _space_toggle(self):
        if self.pages.currentIndex() == 3:
            self.toggle_play()

    def seek_by(self, ms):
        dur = self.player.duration()
        if dur > 0:
            self.player.setPosition(max(0, min(dur, self.player.position() + ms)))

    def end_seek(self):
        self.seeking = False
        self.player.setPosition(self.seek_slider.value())

    def on_position(self, pos_ms):
        if not self.seeking:
            self.seek_slider.setValue(pos_ms)
        self.lbl_time.setText(f"{fmt_time(pos_ms)} / {fmt_time(self.player.duration())}")
        self.update_subtitle(pos_ms)

    def update_subtitle(self, pos_ms):
        """Fast binary-search subtitle lookup — checks only cues near current time."""
        if not self.cues or not self.playing:
            self.view.set_text("")
            return
        t = pos_ms / 1000.0 - float(self._prefs()["delay"])
        lo = bisect_left(self.cue_starts, t - self.max_cue_dur)
        hi = bisect_right(self.cue_starts, t)
        active = [self.cues[i][2] for i in range(lo, hi) if self.cues[i][0] <= t <= self.cues[i][1]]
        self.view.set_text("\n".join(active))

    def toggle_fullscreen(self, force=None):
        self.fullscreen = (not self.fullscreen) if force is None else force
        self.sidebar.setVisible(not self.fullscreen)
        self.prefs_card.setVisible(not self.fullscreen)
        self.showFullScreen() if self.fullscreen else self.showNormal()

    def closeEvent(self, event):
        self.player.stop()
        save_json(self.data_file, self.state)
        super().closeEvent(event)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", action="append", default=[])
    parser.add_argument("--data-file", default=str(Path.home() / ".vplayer" / "vplayer_data.json"))
    args = parser.parse_args(argv)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    win = VPlayer(args.data_file, args.library)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
