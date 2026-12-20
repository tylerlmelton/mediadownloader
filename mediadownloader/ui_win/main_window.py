"""Windows 11 Fluent Design Main Window & System Tray for MediaDownloader."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QObject, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from mediadownloader import APP_NAME
from mediadownloader.config import ConfigManager
from mediadownloader.database import Database
from mediadownloader.downloader import (
    DownloadManager,
    ProbedEntry,
    ProbeResult,
    check_tracked_source,
    probe_url,
)
from mediadownloader.models import (
    AUDIO_FORMATS,
    AUDIO_QUALITIES,
    COMPLETE_ACTIONS,
    DownloadStatus,
    MediaType,
    QueueItem,
    VIDEO_FORMATS,
    VIDEO_QUALITIES,
)
from mediadownloader.ui_win.dialogs import (
    AboutDialog,
    AddMultipleUrlsDialog,
    HistoryDialog,
    PlaylistSelectionDialog,
    PreferencesDialog,
    TagEditorDialog,
    TrackingDialog,
)
from mediadownloader.ui_win.fluent_theme import (
    FluentIcon,
    apply_win11_dwm,
    is_windows_dark_mode,
    load_app_icon,
    make_fluent_icon_font,
)
from mediadownloader.ui_win.queue_card import QueueCard
from mediadownloader.utils import (
    download_thumbnail,
    extract_urls_from_text,
    format_speed,
    is_known_media_url,
    normalize_url,
    open_path,
    play_completion_sound,
    reveal_in_file_manager,
    run_system_complete_action,
)


class _UiBridge(QObject):
    item_updated = Signal(str)
    queue_idle = Signal(int, int)
    single_probe_done = Signal(object, object, str, bool)
    playlist_probe_done = Signal(object, object, bool)
    tracked_entries_found = Signal(object, list)


class WinMainWindow(QMainWindow):
    def __init__(
        self,
        config_manager: ConfigManager,
        db: Database,
    ) -> None:
        super().__init__()
        self._cfg_mgr = config_manager
        self._db = db
        self._syncing = False
        self._quitting = False
        self._cards: dict[str, QueueCard] = {}
        self._last_clip_text = ""

        self.setWindowTitle(APP_NAME)
        self._app_icon = load_app_icon()
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)
        self.resize(self.config.window_width, self.config.window_height)
        self.setMinimumSize(780, 520)
        self.setAcceptDrops(True)
        apply_win11_dwm(self, is_windows_dark_mode())

        self._bridge = _UiBridge()
        self._bridge.item_updated.connect(self._refresh_card_by_id)
        self._bridge.queue_idle.connect(self._handle_queue_idle)
        self._bridge.single_probe_done.connect(self._apply_single_probe)
        self._bridge.playlist_probe_done.connect(self._apply_probe_result)
        self._bridge.tracked_entries_found.connect(self._on_tracked_entries_found)

        self._manager = DownloadManager(
            config_getter=lambda: self.config,
            db=self._db,
            on_item_updated=lambda item: self._bridge.item_updated.emit(item.item_id),
            on_queue_idle=lambda c, f: self._bridge.queue_idle.emit(c, f),
        )

        self._build_ui()
        self._setup_shortcuts()
        self._init_tray()
        self._sync_toolbar_from_config()
        self._restore_saved_queue()
        self._start_timers()

    @property
    def config(self):
        return self._cfg_mgr.config

    # ── UI Layout ────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("DropZone")
        self._drop_zone = central
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        icon_font = make_fluent_icon_font(11)

        # ── Top Command Bar ──────────────────────────────────────────────
        cmd_bar = QWidget()
        cmd_bar.setObjectName("CommandBar")
        cmd_lay = QHBoxLayout(cmd_bar)
        cmd_lay.setContentsMargins(14, 8, 14, 8)
        cmd_lay.setSpacing(8)

        paste_btn = QPushButton("  Paste Link")
        paste_btn.setProperty("accent", True)
        paste_btn.setToolTip("Paste URL from clipboard (Ctrl+V)")
        paste_btn.clicked.connect(self.paste_from_clipboard)
        cmd_lay.addWidget(paste_btn)

        add_btn = QPushButton(FluentIcon.ADD)
        add_btn.setFont(icon_font)
        add_btn.setProperty("iconOnly", True)
        add_btn.setToolTip("Add Multiple URLs (Ctrl+N)")
        add_btn.clicked.connect(self.open_add_multiple_dialog)
        cmd_lay.addWidget(add_btn)

        self._clip_btn = QPushButton(FluentIcon.CLIPBOARD)
        self._clip_btn.setFont(icon_font)
        self._clip_btn.setCheckable(True)
        self._clip_btn.setProperty("subtle", True)
        self._clip_btn.setProperty("iconOnly", True)
        self._clip_btn.setToolTip("Auto-add media links copied to clipboard")
        self._clip_btn.toggled.connect(self._on_clipboard_toggled)
        cmd_lay.addWidget(self._clip_btn)

        cmd_lay.addStretch()

        track_btn = QPushButton(FluentIcon.STAR)
        track_btn.setFont(icon_font)
        track_btn.setProperty("subtle", True)
        track_btn.setProperty("iconOnly", True)
        track_btn.setToolTip("Channel & Playlist Tracking (Ctrl+T)")
        track_btn.clicked.connect(self.open_tracking_dialog)
        cmd_lay.addWidget(track_btn)

        hist_btn = QPushButton(FluentIcon.HISTORY)
        hist_btn.setFont(icon_font)
        hist_btn.setProperty("subtle", True)
        hist_btn.setProperty("iconOnly", True)
        hist_btn.setToolTip("Download History (Ctrl+H)")
        hist_btn.clicked.connect(self.open_history_dialog)
        cmd_lay.addWidget(hist_btn)

        self._limit_btn = QPushButton(FluentIcon.SPEED)
        self._limit_btn.setFont(icon_font)
        self._limit_btn.setCheckable(True)
        self._limit_btn.setProperty("subtle", True)
        self._limit_btn.setProperty("iconOnly", True)
        self._limit_btn.setToolTip("Toggle Download Speed Limit")
        self._limit_btn.toggled.connect(self._on_speed_limit_toggled)
        cmd_lay.addWidget(self._limit_btn)

        prefs_btn = QPushButton(FluentIcon.SETTINGS)
        prefs_btn.setFont(icon_font)
        prefs_btn.setProperty("subtle", True)
        prefs_btn.setProperty("iconOnly", True)
        prefs_btn.setToolTip("Settings (Ctrl+,)")
        prefs_btn.clicked.connect(self.open_preferences_dialog)
        cmd_lay.addWidget(prefs_btn)

        about_btn = QPushButton(FluentIcon.INFO)
        about_btn.setFont(icon_font)
        about_btn.setProperty("subtle", True)
        about_btn.setProperty("iconOnly", True)
        about_btn.setToolTip("About MediaDownloader")
        about_btn.clicked.connect(self.open_about_dialog)
        cmd_lay.addWidget(about_btn)

        root.addWidget(cmd_bar)

        # ── Format & Batch Action Bar ────────────────────────────────────
        fmt_bar = QWidget()
        fmt_bar.setObjectName("FormatBar")
        fmt_lay = QHBoxLayout(fmt_bar)
        fmt_lay.setContentsMargins(14, 8, 14, 8)
        fmt_lay.setSpacing(8)

        seg_lay = QHBoxLayout()
        seg_lay.setSpacing(0)
        self._vid_btn = QPushButton("Video")
        self._vid_btn.setCheckable(True)
        self._vid_btn.setProperty("segment", "left")
        self._vid_btn.clicked.connect(lambda: self._apply_media_mode("video"))
        self._aud_btn = QPushButton("Audio Only")
        self._aud_btn.setCheckable(True)
        self._aud_btn.setProperty("segment", "right")
        self._aud_btn.clicked.connect(lambda: self._apply_media_mode("audio"))
        seg_lay.addWidget(self._vid_btn)
        seg_lay.addWidget(self._aud_btn)
        fmt_lay.addLayout(seg_lay)

        self._fmt_cb = QComboBox()
        self._fmt_cb.setMinimumWidth(92)
        self._fmt_cb.currentIndexChanged.connect(self._on_format_selected)
        fmt_lay.addWidget(self._fmt_cb)

        self._qual_cb = QComboBox()
        self._qual_cb.setMinimumWidth(135)
        self._qual_cb.currentIndexChanged.connect(self._on_quality_selected)
        fmt_lay.addWidget(self._qual_cb)

        dir_lay = QHBoxLayout()
        dir_lay.setSpacing(2)
        self._folder_btn = QPushButton()
        self._folder_btn.clicked.connect(self._on_pick_output_folder)
        open_dir_btn = QPushButton(FluentIcon.FOLDER_OPEN)
        open_dir_btn.setFont(icon_font)
        open_dir_btn.setProperty("iconOnly", True)
        open_dir_btn.setToolTip("Open output folder in File Explorer")
        open_dir_btn.clicked.connect(self._on_open_output_folder)
        dir_lay.addWidget(self._folder_btn)
        dir_lay.addWidget(open_dir_btn)
        fmt_lay.addLayout(dir_lay)

        fmt_lay.addStretch()

        start_all_btn = QPushButton("Start All")
        start_all_btn.setProperty("accent", True)
        start_all_btn.clicked.connect(self._manager.start_all)
        fmt_lay.addWidget(start_all_btn)

        pause_all_btn = QPushButton(FluentIcon.PAUSE)
        pause_all_btn.setFont(icon_font)
        pause_all_btn.setProperty("iconOnly", True)
        pause_all_btn.setToolTip("Pause All Downloads")
        pause_all_btn.clicked.connect(self._manager.pause_all)
        fmt_lay.addWidget(pause_all_btn)

        clear_btn = QPushButton(FluentIcon.CLEAR)
        clear_btn.setFont(icon_font)
        clear_btn.setProperty("iconOnly", True)
        clear_btn.setToolTip("Clear Completed Downloads")
        clear_btn.clicked.connect(self.clear_completed)
        fmt_lay.addWidget(clear_btn)

        root.addWidget(fmt_bar)

        # ── Main Queue / Empty State Stack ───────────────────────────────
        self._stack = QStackedWidget()
        root.addWidget(self._stack, 1)

        # Empty state
        empty = QWidget()
        e_lay = QVBoxLayout(empty)
        e_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_lay.setSpacing(12)

        e_ico = QLabel(FluentIcon.DOWNLOAD)
        e_ico.setFont(make_fluent_icon_font(36))
        e_ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_ico.setObjectName("DimLabel")
        e_lay.addWidget(e_ico)

        e_title = QLabel("Ready to Download")
        e_title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_lay.addWidget(e_title)

        e_desc = QLabel(
            "Paste a link (Ctrl+V), drag & drop URLs here, or enable Clipboard Monitor.\n"
            "Supports YouTube, playlists, channels, Vimeo, SoundCloud, Bandcamp, Twitch, and 1,000+ sites."
        )
        e_desc.setObjectName("DimLabel")
        e_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_lay.addWidget(e_desc)

        e_btns = QHBoxLayout()
        e_btns.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_btns.setSpacing(10)
        ep = QPushButton("Paste Link from Clipboard")
        ep.setProperty("accent", True)
        ep.clicked.connect(self.paste_from_clipboard)
        em = QPushButton("Add Multiple URLs")
        em.clicked.connect(self.open_add_multiple_dialog)
        e_btns.addWidget(ep)
        e_btns.addWidget(em)
        e_lay.addLayout(e_btns)
        self._stack.addWidget(empty)

        # Queue scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._queue_host = QWidget()
        self._queue_lay = QVBoxLayout(self._queue_host)
        self._queue_lay.setContentsMargins(14, 12, 14, 12)
        self._queue_lay.setSpacing(8)
        self._queue_lay.addStretch()
        scroll.setWidget(self._queue_host)
        self._stack.addWidget(scroll)

        # ── Bottom Status Bar ────────────────────────────────────────────
        st_bar = QWidget()
        st_bar.setObjectName("StatusBar")
        st_lay = QHBoxLayout(st_bar)
        st_lay.setContentsMargins(14, 6, 14, 6)
        st_lay.setSpacing(12)

        self._summary_lbl = QLabel("0 items")
        self._summary_lbl.setObjectName("DimLabel")
        st_lay.addWidget(self._summary_lbl)

        self._speed_lbl = QLabel()
        self._speed_lbl.setStyleSheet("font-weight: 600;")
        self._speed_lbl.setVisible(False)
        st_lay.addWidget(self._speed_lbl)

        self._limit_pill = QLabel()
        self._limit_pill.setObjectName("DupPill")
        self._limit_pill.setVisible(False)
        st_lay.addWidget(self._limit_pill)

        st_lay.addStretch()

        self._auto_dl_chk = QCheckBox("Auto-download")
        self._auto_dl_chk.toggled.connect(self._on_auto_dl_toggled)
        st_lay.addWidget(self._auto_dl_chk)

        st_lay.addWidget(QLabel("When done:"))
        self._done_cb = QComboBox()
        self._done_cb.addItems([lbl for _, lbl in COMPLETE_ACTIONS])
        keys = [k for k, _ in COMPLETE_ACTIONS]
        self._done_cb.setCurrentIndex(keys.index(self.config.on_complete_action) if self.config.on_complete_action in keys else 1)
        self._done_cb.currentIndexChanged.connect(self._on_complete_action_changed)
        st_lay.addWidget(self._done_cb)

        root.addWidget(st_bar)

        # Floating toast pill
        self._toast_lbl = QLabel(self)
        self._toast_lbl.setObjectName("ToastBanner")
        self._toast_lbl.setVisible(False)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self._toast_lbl.setVisible(False))

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+V"), self, activated=self.paste_from_clipboard)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.open_add_multiple_dialog)
        QShortcut(QKeySequence("Ctrl+H"), self, activated=self.open_history_dialog)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.open_tracking_dialog)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_preferences_dialog)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.quit_application)

    # ── Drag & Drop ──────────────────────────────────────────────────────

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasText() or event.mimeData().hasUrls():
            self._drop_zone.setProperty("dragOver", True)
            self._drop_zone.style().unpolish(self._drop_zone)
            self._drop_zone.style().polish(self._drop_zone)
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:
        self._drop_zone.setProperty("dragOver", False)
        self._drop_zone.style().unpolish(self._drop_zone)
        self._drop_zone.style().polish(self._drop_zone)

    def dropEvent(self, event: QDropEvent) -> None:
        self.dragLeaveEvent(event)
        urls: list[str] = []
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                urls.extend(extract_urls_from_text(u.toString()))
        if not urls and event.mimeData().hasText():
            urls = extract_urls_from_text(event.mimeData().text())
        if urls:
            self.add_urls(urls)
            event.acceptProposedAction()

    # ── Native Windows 11 System Tray ────────────────────────────────────

    def _init_tray(self) -> None:
        self._tray = QSystemTrayIcon(self._app_icon, self)
        self._tray.setToolTip(APP_NAME)
        self._tray.activated.connect(self._on_tray_activated)

        menu = QMenu(self)
        self._tray_toggle_act = QAction("Hide MediaDownloader", self)
        self._tray_toggle_act.triggered.connect(self.toggle_window_visibility)
        menu.addAction(self._tray_toggle_act)
        menu.addSeparator()

        act_paste = QAction("Paste Link from Clipboard", self)
        act_paste.triggered.connect(self.paste_from_clipboard)
        menu.addAction(act_paste)

        self._tray_start_act = QAction("Start All Downloads", self)
        self._tray_start_act.triggered.connect(self._manager.start_all)
        menu.addAction(self._tray_start_act)

        self._tray_pause_act = QAction("Pause All Downloads", self)
        self._tray_pause_act.triggered.connect(self._manager.pause_all)
        menu.addAction(self._tray_pause_act)
        menu.addSeparator()

        self._tray_clip_act = QAction("Clipboard Monitor", self)
        self._tray_clip_act.setCheckable(True)
        self._tray_clip_act.triggered.connect(lambda checked: self._clip_btn.setChecked(checked))
        menu.addAction(self._tray_clip_act)

        self._tray_limit_act = QAction("Speed Limit", self)
        self._tray_limit_act.setCheckable(True)
        self._tray_limit_act.triggered.connect(lambda checked: self._limit_btn.setChecked(checked))
        menu.addAction(self._tray_limit_act)
        menu.addSeparator()

        act_prefs = QAction("Settings", self)
        act_prefs.triggered.connect(self._open_prefs_from_tray)
        menu.addAction(act_prefs)

        act_quit = QAction("Quit MediaDownloader", self)
        act_quit.triggered.connect(self.quit_application)
        menu.addAction(act_quit)

        self._tray.setContextMenu(menu)
        self._sync_tray_visibility()

    def _sync_tray_visibility(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and self.config.tray_enabled:
            self._tray.show()
        else:
            self._tray.hide()
        self._refresh_tray_menu()

    def _refresh_tray_menu(self, tooltip: Optional[str] = None) -> None:
        self._tray_toggle_act.setText("Hide MediaDownloader" if self.isVisible() else "Show MediaDownloader")
        self._tray_clip_act.setChecked(self.config.clipboard_monitor)
        self._tray_limit_act.setChecked(self.config.speed_limit_enabled)
        self._tray_limit_act.setText(f"Speed Limit ({self.config.speed_limit_kbps} KB/s)")

        items = self._manager.get_items()
        has_active = any(
            i.status in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED)
            for i in items
        )
        has_pending = any(
            i.status in (DownloadStatus.PAUSED, DownloadStatus.QUEUED, DownloadStatus.ERROR, DownloadStatus.CANCELLED)
            for i in items
        )
        self._tray_start_act.setEnabled(has_pending)
        self._tray_pause_act.setEnabled(has_active)
        if tooltip is not None:
            self._tray.setToolTip(f"{APP_NAME} — {tooltip}")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_window_visibility()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.paste_from_clipboard()

    def toggle_window_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show_and_raise()
        self._refresh_tray_menu()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._refresh_tray_menu()

    def _open_prefs_from_tray(self) -> None:
        self.show_and_raise()
        self.open_preferences_dialog()

    # ── Toolbar & Config Sync ────────────────────────────────────────────

    def _sync_toolbar_from_config(self) -> None:
        self._syncing = True
        try:
            is_audio = self.config.media_type == "audio"
            self._vid_btn.setChecked(not is_audio)
            self._aud_btn.setChecked(is_audio)

            fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
            quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
            self._fmt_cb.clear()
            self._fmt_cb.addItems([f.upper() for f in fmts])
            cur_fmt = self.config.current_format()
            self._fmt_cb.setCurrentIndex(fmts.index(cur_fmt) if cur_fmt in fmts else 0)

            self._qual_cb.clear()
            self._qual_cb.addItems([lbl for _, lbl in quals])
            q_keys = [k for k, _ in quals]
            cur_qual = self.config.current_quality()
            self._qual_cb.setCurrentIndex(q_keys.index(cur_qual) if cur_qual in q_keys else 0)

            out_dir = self.config.current_output_dir()
            self._folder_btn.setText(os.path.basename(out_dir.rstrip("/\\")) or out_dir)
            self._folder_btn.setToolTip(f"Output folder: {out_dir}\nClick to change")

            self._clip_btn.setChecked(self.config.clipboard_monitor)
            self._limit_btn.setChecked(self.config.speed_limit_enabled)
            self._auto_dl_chk.setChecked(self.config.auto_download)
            if self.config.speed_limit_enabled:
                self._limit_pill.setText(f"Limit: {self.config.speed_limit_kbps} KB/s")
                self._limit_pill.setVisible(True)
            else:
                self._limit_pill.setVisible(False)
            self._refresh_tray_menu()
            self._update_status_bar()
        finally:
            self._syncing = False

    def _apply_media_mode(self, mode: str) -> None:
        if self._syncing:
            return
        self.config.media_type = mode
        self._cfg_mgr.save()
        self._sync_toolbar_from_config()
        self._apply_defaults_to_pending()

    def _apply_defaults_to_pending(self) -> None:
        m_type = MediaType(self.config.media_type)
        fmt = self.config.current_format()
        qual = self.config.current_quality()
        out_dir = self.config.current_output_dir()
        changed = False
        for item in self._manager.get_items():
            if item.status in (DownloadStatus.PAUSED, DownloadStatus.QUEUED, DownloadStatus.ERROR, DownloadStatus.CANCELLED):
                item.media_type = m_type
                item.output_format = fmt
                item.quality = qual
                item.output_dir = out_dir
                card = self._cards.get(item.item_id)
                if card:
                    card.refresh()
                changed = True
        if changed:
            self._persist_queue_now()

    def _on_format_selected(self, idx: int) -> None:
        if self._syncing or idx < 0:
            return
        if self.config.media_type == "audio":
            if idx < len(AUDIO_FORMATS):
                self.config.audio_format = AUDIO_FORMATS[idx]
        else:
            if idx < len(VIDEO_FORMATS):
                self.config.video_format = VIDEO_FORMATS[idx]
        self._cfg_mgr.save()
        self._apply_defaults_to_pending()

    def _on_quality_selected(self, idx: int) -> None:
        if self._syncing or idx < 0:
            return
        if self.config.media_type == "audio":
            if idx < len(AUDIO_QUALITIES):
                self.config.audio_quality = AUDIO_QUALITIES[idx][0]
        else:
            if idx < len(VIDEO_QUALITIES):
                self.config.video_quality = VIDEO_QUALITIES[idx][0]
        self._cfg_mgr.save()
        self._apply_defaults_to_pending()

    def _on_clipboard_toggled(self, active: bool) -> None:
        if self._syncing:
            return
        self.config.clipboard_monitor = active
        self._cfg_mgr.save()
        self._refresh_tray_menu()
        self.show_toast("Clipboard monitor enabled" if active else "Clipboard monitor disabled")

    def _on_speed_limit_toggled(self, active: bool) -> None:
        if self._syncing:
            return
        self.config.speed_limit_enabled = active
        self._cfg_mgr.save()
        self._sync_toolbar_from_config()
        self.show_toast(
            f"Speed limit enabled ({self.config.speed_limit_kbps} KB/s)" if active else "Speed limit disabled"
        )

    def _on_auto_dl_toggled(self, active: bool) -> None:
        if self._syncing:
            return
        self.config.auto_download = active
        self._cfg_mgr.save()

    def _on_complete_action_changed(self, idx: int) -> None:
        if self._syncing or idx < 0 or idx >= len(COMPLETE_ACTIONS):
            return
        self.config.on_complete_action = COMPLETE_ACTIONS[idx][0]
        self._cfg_mgr.save()

    def _on_pick_output_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Output Folder", self.config.current_output_dir())
        if folder:
            if self.config.media_type == "audio":
                self.config.audio_output_dir = folder
            else:
                self.config.video_output_dir = folder
            self._cfg_mgr.save()
            self._sync_toolbar_from_config()

    def _on_open_output_folder(self) -> None:
        out_dir = Path(self.config.current_output_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        open_path(str(out_dir))

    # ── Adding & Probing URLs ────────────────────────────────────────────

    def paste_from_clipboard(self) -> None:
        text = QApplication.clipboard().text() or ""
        urls = extract_urls_from_text(text)
        if not urls:
            self.show_toast("No valid URL found in clipboard.")
            return
        self._last_clip_text = text
        self.add_urls(urls)

    def add_urls(
        self,
        urls: list[str],
        *,
        media_type: Optional[MediaType] = None,
        output_format: Optional[str] = None,
        quality: Optional[str] = None,
        force_auto_start: Optional[bool] = None,
    ) -> None:
        clean = [normalize_url(u) for u in urls if u and u.strip()]
        if not clean:
            return
        m_type = media_type or MediaType(self.config.media_type)
        fmt = output_format or (self.config.audio_format if m_type == MediaType.AUDIO else self.config.video_format)
        qual = quality or (self.config.audio_quality if m_type == MediaType.AUDIO else self.config.video_quality)
        auto_start = self.config.auto_download if force_auto_start is None else force_auto_start

        for url in clean:
            if any(
                it.url == url and it.media_type == m_type and it.output_format == fmt
                and it.status != DownloadStatus.ERROR
                for it in self._manager.get_items()
            ):
                self.show_toast("Link is already in the queue.")
                continue

            placeholder = QueueItem(
                url=url,
                title=url,
                media_type=m_type,
                output_format=fmt,
                quality=qual,
                output_dir=self.config.output_dir_for(m_type.value),
                status=DownloadStatus.FETCHING,
                status_detail="Fetching metadata...",
                subtitles=self.config.download_subtitles and m_type == MediaType.VIDEO,
            )
            self._insert_queue_item(placeholder)
            threading.Thread(
                target=self._probe_worker,
                args=(placeholder, auto_start),
                daemon=True,
            ).start()

    def _probe_worker(self, placeholder: QueueItem, auto_start: bool) -> None:
        res = probe_url(placeholder.url, self.config)
        if not res.error and res.entries and not res.is_playlist:
            first = res.entries[0]
            thumb_local = download_thumbnail(first.thumbnail_url, first.video_id or first.url) if first.thumbnail_url else ""
            self._bridge.single_probe_done.emit(placeholder, first, thumb_local, auto_start)
        else:
            self._bridge.playlist_probe_done.emit(placeholder, res, auto_start)

    def _apply_single_probe(self, item: QueueItem, entry: ProbedEntry, thumb_local: str, auto_start: bool) -> None:
        if item.item_id not in self._cards:
            return
        item.url = entry.url or item.url
        item.video_id = entry.video_id
        item.title = entry.title or item.url
        item.uploader = entry.uploader
        item.extractor = entry.extractor
        item.duration = entry.duration
        item.thumbnail_url = entry.thumbnail_url
        item.thumbnail_path = thumb_local
        item.is_duplicate = self._db.has_downloaded(url=item.url, video_id=item.video_id)

        if item.is_duplicate and self.config.skip_duplicates and not auto_start:
            item.status = DownloadStatus.PAUSED
            item.status_detail = "Already in history — click Start to re-download"
        else:
            item.status = DownloadStatus.PAUSED if not auto_start else DownloadStatus.QUEUED
            item.status_detail = "Ready" if not auto_start else "Queued"

        self._cards[item.item_id].refresh()
        self._update_status_bar()
        self._persist_queue_now()

        if auto_start and not (item.is_duplicate and self.config.skip_duplicates):
            self._manager.start_item(item.item_id)

    def _apply_probe_result(self, placeholder: QueueItem, res: ProbeResult, auto_start: bool) -> None:
        if placeholder.item_id not in self._cards:
            return
        if res.error:
            placeholder.status = DownloadStatus.ERROR
            placeholder.error_message = res.error
            placeholder.status_detail = f"Metadata error: {res.error[:100]}"
            self._cards[placeholder.item_id].refresh()
            self._update_status_bar()
            return

        if res.is_playlist and len(res.entries) > 1:
            m_type = placeholder.media_type
            fmt = placeholder.output_format
            qual = placeholder.quality
            out_dir = placeholder.output_dir
            self._remove_item_ui(placeholder)

            dlg = PlaylistSelectionDialog(
                res,
                on_confirm=lambda chosen: self._enqueue_probed_entries(
                    chosen,
                    media_type=m_type,
                    output_format=fmt,
                    quality=qual,
                    output_dir=out_dir,
                    auto_start=auto_start,
                ),
                parent=self,
            )
            dlg.exec()

    def _enqueue_probed_entries(
        self,
        entries: list[ProbedEntry],
        *,
        media_type: MediaType,
        output_format: str,
        quality: str,
        output_dir: str,
        auto_start: bool,
    ) -> None:
        added_ids: list[str] = []
        for entry in entries:
            is_dup = self._db.has_downloaded(url=entry.url, video_id=entry.video_id)
            item = QueueItem(
                url=entry.url,
                video_id=entry.video_id,
                title=entry.title or entry.url,
                uploader=entry.uploader,
                extractor=entry.extractor,
                duration=entry.duration,
                thumbnail_url=entry.thumbnail_url,
                media_type=media_type,
                output_format=output_format,
                quality=quality,
                output_dir=output_dir,
                status=DownloadStatus.QUEUED if auto_start else DownloadStatus.PAUSED,
                status_detail="Queued" if auto_start else "Ready",
                playlist_title=entry.playlist_title,
                playlist_index=entry.playlist_index,
                subtitles=self.config.download_subtitles and media_type == MediaType.VIDEO,
                is_duplicate=is_dup,
            )
            self._insert_queue_item(item)
            added_ids.append(item.item_id)
            if item.thumbnail_url:
                threading.Thread(target=self._fetch_thumb_async, args=(item,), daemon=True).start()

        self._persist_queue_now()
        self.show_toast(f"Added {len(added_ids)} item(s) to queue.")
        if auto_start:
            for item_id in added_ids:
                it = self._manager.get_item(item_id)
                if it and not (it.is_duplicate and self.config.skip_duplicates):
                    self._manager.start_item(item_id)

    def _fetch_thumb_async(self, item: QueueItem) -> None:
        path = download_thumbnail(item.thumbnail_url, item.video_id or item.url)
        if path:
            item.thumbnail_path = path
            self._bridge.item_updated.emit(item.item_id)

    # ── Queue Management ─────────────────────────────────────────────────

    def _insert_queue_item(self, item: QueueItem) -> None:
        self._manager.register_item(item)
        card = QueueCard(
            item,
            on_start=lambda it: self._manager.start_item(it.item_id),
            on_pause=lambda it: self._manager.pause_item(it.item_id),
            on_open_file=self._on_open_item_file,
            on_reveal_folder=self._on_reveal_item_folder,
            on_edit_tags=self._on_edit_item_tags,
            on_copy_url=self._on_copy_item_url,
            on_remove=self._remove_item_ui,
            on_format_changed=lambda _it: self._persist_queue_now(),
        )
        self._cards[item.item_id] = card
        # Insert before trailing stretch
        self._queue_lay.insertWidget(self._queue_lay.count() - 1, card)
        self._stack.setCurrentIndex(1)
        self._update_status_bar()
        self._refresh_tray_menu()

    def _remove_item_ui(self, item: QueueItem) -> None:
        self._manager.remove_item(item.item_id)
        card = self._cards.pop(item.item_id, None)
        if card is not None:
            self._queue_lay.removeWidget(card)
            card.deleteLater()
        self._stack.setCurrentIndex(1 if self._cards else 0)
        self._update_status_bar()
        self._refresh_tray_menu()
        self._persist_queue_now()

    def clear_completed(self) -> None:
        done = [it for it in self._manager.get_items() if it.status == DownloadStatus.COMPLETED]
        for it in done:
            self._remove_item_ui(it)
        if done:
            self.show_toast(f"Cleared {len(done)} completed item(s).")

    def _refresh_card_by_id(self, item_id: str) -> None:
        card = self._cards.get(item_id)
        if card:
            card.refresh()
        self._update_status_bar()
        self._refresh_tray_menu()

    def _handle_queue_idle(self, completed: int, failed: int) -> None:
        self._persist_queue_now()
        self._update_status_bar()
        self._refresh_tray_menu()
        if completed == 0 and failed == 0:
            return

        msg = f"Finished {completed} download(s)"
        if failed:
            msg += f" ({failed} failed)"
        self.show_toast(msg)

        if self.config.sound_on_complete and completed > 0:
            play_completion_sound()

        if self.config.desktop_notifications and self._tray.isVisible():
            self._tray.showMessage(f"{APP_NAME} — Downloads Complete", msg, self._app_icon, 4000)

        action = self.config.on_complete_action
        if action == "quit" and failed == 0:
            QTimer.singleShot(2000, self.quit_application)
        elif action in ("suspend", "shutdown") and failed == 0:
            run_system_complete_action(action)

    # ── Item Actions & Dialogs ───────────────────────────────────────────

    def _on_open_item_file(self, item: QueueItem) -> None:
        if not item.filepath or not open_path(item.filepath):
            self.show_toast("Could not open file — it may have been moved or deleted.")

    def _on_reveal_item_folder(self, item: QueueItem) -> None:
        target = item.filepath or item.output_dir or self.config.output_dir_for(item.media_type.value)
        if not reveal_in_file_manager(target):
            self.show_toast("Could not open containing folder.")

    def _on_edit_item_tags(self, item: QueueItem) -> None:
        dlg = TagEditorDialog(
            item,
            on_saved=lambda msg: (self._persist_queue_now(), self.show_toast(msg)),
            parent=self,
        )
        dlg.exec()

    def _on_copy_item_url(self, item: QueueItem) -> None:
        QApplication.clipboard().setText(item.url)
        self._last_clip_text = item.url
        self.show_toast("Copied URL to clipboard.")

    def open_add_multiple_dialog(self) -> None:
        AddMultipleUrlsDialog(on_add=self.add_urls, parent=self).exec()

    def open_history_dialog(self) -> None:
        HistoryDialog(
            db=self._db,
            on_redownload=lambda url, mtype, fmt, qual: self.add_urls(
                [url],
                media_type=MediaType(mtype) if mtype in ("video", "audio") else None,
                output_format=fmt or None,
                quality=qual or None,
                force_auto_start=True,
            ),
            on_toast=self.show_toast,
            parent=self,
        ).exec()

    def open_tracking_dialog(self) -> None:
        TrackingDialog(
            db=self._db,
            config_getter=lambda: self.config,
            on_enqueue_entries=self._on_tracked_entries_found,
            on_toast=self.show_toast,
            parent=self,
        ).exec()

    def _on_tracked_entries_found(self, source, entries: list[ProbedEntry]) -> None:
        if not entries:
            return
        m_type = MediaType(source.media_type) if source.media_type in ("video", "audio") else MediaType.VIDEO
        self._enqueue_probed_entries(
            entries,
            media_type=m_type,
            output_format=source.output_format,
            quality=source.quality,
            output_dir=self.config.output_dir_for(m_type.value),
            auto_start=source.auto_download,
        )

    def open_preferences_dialog(self) -> None:
        PreferencesDialog(
            config_manager=self._cfg_mgr,
            on_changed=self._on_preferences_changed,
            parent=self,
        ).exec()

    def _on_preferences_changed(self) -> None:
        self._sync_toolbar_from_config()
        self._sync_tray_visibility()
        self._restart_tracking_timer()

    def open_about_dialog(self) -> None:
        AboutDialog(parent=self).exec()

    # ── Timers & Status Bar ──────────────────────────────────────────────

    def _start_timers(self) -> None:
        self._clip_timer = QTimer(self)
        self._clip_timer.timeout.connect(self._poll_clipboard)
        self._clip_timer.start(1200)

        self._speed_timer = QTimer(self)
        self._speed_timer.timeout.connect(self._update_status_bar)
        self._speed_timer.start(700)

        self._track_timer = QTimer(self)
        self._track_timer.timeout.connect(self._background_tracking_check)
        self._restart_tracking_timer()

    def _restart_tracking_timer(self) -> None:
        self._track_timer.stop()
        if self.config.tracking_auto_check:
            interval_ms = max(5, int(self.config.tracking_interval_minutes)) * 60 * 1000
            self._track_timer.start(interval_ms)

    def _poll_clipboard(self) -> None:
        if not self.config.clipboard_monitor:
            return
        text = QApplication.clipboard().text() or ""
        if not text or text == self._last_clip_text:
            return
        self._last_clip_text = text
        urls = [u for u in extract_urls_from_text(text) if is_known_media_url(u)]
        if urls:
            self.show_toast(f"Captured {len(urls)} media link(s) from clipboard.")
            self.add_urls(urls)

    def _background_tracking_check(self) -> None:
        if not self.config.tracking_auto_check:
            return

        def worker() -> None:
            sources = [s for s in self._db.list_tracked_sources() if s.enabled]
            for src in sources:
                new_entries, _title, err = check_tracked_source(src, self.config, self._db)
                if not err and new_entries:
                    self._bridge.tracked_entries_found.emit(src, new_entries)

        threading.Thread(target=worker, daemon=True).start()

    def _update_status_bar(self) -> None:
        items = self._manager.get_items()
        total = len(items)
        active = sum(1 for i in items if i.status in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING))
        done = sum(1 for i in items if i.status == DownloadStatus.COMPLETED)
        queued = sum(1 for i in items if i.status == DownloadStatus.QUEUED)

        parts = [f"{total} item{'s' if total != 1 else ''}"]
        if active:
            parts.append(f"{active} active")
        if queued:
            parts.append(f"{queued} queued")
        if done:
            parts.append(f"{done} completed")
        summary = " · ".join(parts)
        self._summary_lbl.setText(summary)

        spd = self._manager.total_speed_bps()
        if spd > 0:
            spd_txt = f"↓ {format_speed(spd)}"
            self._speed_lbl.setText(spd_txt)
            self._speed_lbl.setVisible(True)
            self._refresh_tray_menu(tooltip=f"{summary} · {spd_txt}")
        else:
            self._speed_lbl.setVisible(False)
            self._refresh_tray_menu(tooltip=summary)

    # ── Toast, Persistence & Shutdown ────────────────────────────────────

    def show_toast(self, message: str) -> None:
        self._toast_lbl.setText(message)
        self._toast_lbl.adjustSize()
        x = max(16, (self.width() - self._toast_lbl.width()) // 2)
        y = max(60, self.height() - self._toast_lbl.height() - 48)
        self._toast_lbl.move(x, y)
        self._toast_lbl.raise_()
        self._toast_lbl.setVisible(True)
        self._toast_timer.start(3000)

    def _restore_saved_queue(self) -> None:
        if not self.config.persist_queue:
            return
        for item in self._db.load_queue():
            self._insert_queue_item(item)

    def _persist_queue_now(self) -> None:
        if self.config.persist_queue:
            self._db.save_queue(self._manager.get_items())
        else:
            self._db.save_queue([])

    def quit_application(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        if self.width() > 300 and self.height() > 300:
            self.config.window_width = self.width()
            self.config.window_height = self.height()
            self._cfg_mgr.save()
        self._persist_queue_now()
        self._manager.shutdown()
        self._tray.hide()
        self._db.close()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            not self._quitting
            and self.config.tray_enabled
            and self.config.minimize_to_tray_on_close
            and self._tray.isVisible()
        ):
            self.hide()
            self._refresh_tray_menu()
            event.ignore()
            return
        if not self._quitting:
            self.quit_application()
        event.accept()
