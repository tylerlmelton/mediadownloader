"""Windows 11 Fluent dialogs: Batch URLs, Playlist Picker, Tag Editor, Tracking, History, Preferences."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mediadownloader import APP_NAME, DESCRIPTION, HOMEPAGE, VERSION
from mediadownloader.config import AppConfig, ConfigManager
from mediadownloader.database import Database
from mediadownloader.downloader import ProbedEntry, ProbeResult, check_tracked_source
from mediadownloader.engine import (
    detect_js_runtimes,
    get_ytdlp_version_info,
    install_managed_deno,
    js_runtime_summary,
    update_ytdlp_engine,
)
from mediadownloader.metadata import read_tags, write_tags
from mediadownloader.models import (
    AUDIO_FORMATS,
    DownloadStatus,
    FILENAME_TEMPLATES,
    HistoryEntry,
    MediaTags,
    QueueItem,
    SUPPORTED_BROWSERS,
    TrackedSource,
    VIDEO_FORMATS,
)
from mediadownloader.ui_win.fluent_theme import (
    FluentIcon,
    apply_win11_dwm,
    is_windows_dark_mode,
    make_fluent_icon_font,
)
from mediadownloader.utils import (
    extract_urls_from_text,
    format_bytes,
    format_duration,
    is_valid_http_url,
    normalize_url,
    open_path,
    reveal_in_file_manager,
    sync_autostart_entry,
)


class _WorkerSignals(QObject):
    done = Signal(object)


class AddMultipleUrlsDialog(QDialog):
    def __init__(self, *, on_add: Callable[[list[str]], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Multiple URLs")
        self.resize(540, 380)
        self._on_add = on_add
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hint = QLabel("Paste one or more video, audio, playlist, or channel URLs below (one per line):")
        hint.setObjectName("DimLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self._edit = QPlainTextEdit()
        self._edit.setPlaceholderText("https://www.youtube.com/watch?v=...\nhttps://vimeo.com/...")
        self._edit.textChanged.connect(self._on_changed)
        lay.addWidget(self._edit, 1)

        bottom = QHBoxLayout()
        self._count_lbl = QLabel("0 valid URLs detected")
        self._count_lbl.setObjectName("DimLabel")
        bottom.addWidget(self._count_lbl)
        bottom.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self._add_btn = QPushButton("Add to Queue")
        self._add_btn.setProperty("accent", True)
        self._add_btn.setEnabled(False)
        self._add_btn.clicked.connect(self._on_submit)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(self._add_btn)
        lay.addLayout(bottom)

    def _get_urls(self) -> list[str]:
        return extract_urls_from_text(self._edit.toPlainText())

    def _on_changed(self) -> None:
        n = len(self._get_urls())
        self._count_lbl.setText(f"{n} valid URL{'s' if n != 1 else ''} detected")
        self._add_btn.setEnabled(n > 0)

    def _on_submit(self) -> None:
        urls = self._get_urls()
        if urls:
            self._on_add(urls)
        self.accept()


class PlaylistSelectionDialog(QDialog):
    def __init__(
        self,
        probe_result: ProbeResult,
        *,
        on_confirm: Callable[[list[ProbedEntry]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(probe_result.playlist_title or "Select Playlist Items")
        self.resize(620, 520)
        self._entries = probe_result.entries
        self._on_confirm = on_confirm
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Filter playlist entries...")
        self._search.textChanged.connect(self._on_filter)
        top.addWidget(self._search, 1)

        all_btn = QPushButton("Select All")
        all_btn.clicked.connect(lambda: self._set_all(True))
        none_btn = QPushButton("None")
        none_btn.clicked.connect(lambda: self._set_all(False))
        top.addWidget(all_btn)
        top.addWidget(none_btn)
        lay.addLayout(top)

        self._list = QListWidget()
        self._list.itemChanged.connect(lambda _i: self._update_count())
        for idx, entry in enumerate(self._entries, start=1):
            dur = format_duration(entry.duration)
            label = f"{idx:02d}. {entry.title or entry.url}" + (f"  ({dur})" if dur else "")
            lw = QListWidgetItem(label)
            lw.setFlags(lw.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            lw.setCheckState(Qt.CheckState.Checked)
            lw.setData(Qt.ItemDataRole.UserRole, entry)
            self._list.addItem(lw)
        lay.addWidget(self._list, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self._ok_btn = QPushButton(f"Add ({len(self._entries)})")
        self._ok_btn.setProperty("accent", True)
        self._ok_btn.clicked.connect(self._on_submit)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(self._ok_btn)
        lay.addLayout(bottom)

    def _on_filter(self, text: str) -> None:
        q = text.strip().lower()
        for i in range(self._list.count()):
            it = self._list.item(i)
            entry: ProbedEntry = it.data(Qt.ItemDataRole.UserRole)
            vis = not q or q in (entry.title or "").lower() or q in (entry.uploader or "").lower()
            it.setHidden(not vis)

    def _set_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self._list.count()):
            it = self._list.item(i)
            if not it.isHidden():
                it.setCheckState(state)
        self._update_count()

    def _update_count(self) -> None:
        n = sum(
            1
            for i in range(self._list.count())
            if self._list.item(i).checkState() == Qt.CheckState.Checked
        )
        self._ok_btn.setText(f"Add ({n})")
        self._ok_btn.setEnabled(n > 0)

    def _on_submit(self) -> None:
        chosen = [
            self._list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self._list.count())
            if self._list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if chosen:
            self._on_confirm(chosen)
        self.accept()


class TagEditorDialog(QDialog):
    def __init__(
        self,
        item: QueueItem,
        *,
        on_saved: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tag Editor")
        self.resize(480, 440)
        self._item = item
        self._on_saved = on_saved
        self._cover_path = item.tags.cover_path
        self._sig = _WorkerSignals()
        self._sig.done.connect(self._on_write_done)
        apply_win11_dwm(self, is_windows_dark_mode())

        initial = MediaTags(
            title=item.tags.title or item.title,
            artist=item.tags.artist or item.uploader,
            album=item.tags.album or item.playlist_title,
            track=item.tags.track or (str(item.playlist_index) if item.playlist_index else ""),
            year=item.tags.year,
            genre=item.tags.genre,
            comment=item.tags.comment,
            cover_path=item.tags.cover_path,
        )
        if item.status == DownloadStatus.COMPLETED and item.filepath and os.path.exists(item.filepath):
            existing = read_tags(item.filepath)
            initial = MediaTags(
                title=item.tags.title or existing.title or item.title,
                artist=item.tags.artist or existing.artist or item.uploader,
                album=item.tags.album or existing.album or item.playlist_title,
                track=item.tags.track or existing.track,
                year=item.tags.year or existing.year,
                genre=item.tags.genre or existing.genre,
                comment=item.tags.comment or existing.comment,
                cover_path=item.tags.cover_path,
            )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        desc = QLabel(
            "Changes will be written directly to the downloaded file."
            if item.status == DownloadStatus.COMPLETED and item.filepath
            else "Tags will be embedded automatically when this item finishes downloading."
        )
        desc.setObjectName("DimLabel")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(8)
        self._title = QLineEdit(initial.title)
        self._artist = QLineEdit(initial.artist)
        self._album = QLineEdit(initial.album)
        self._track = QLineEdit(initial.track)
        self._year = QLineEdit(initial.year)
        self._genre = QLineEdit(initial.genre)
        self._comment = QLineEdit(initial.comment)
        form.addRow("Title:", self._title)
        form.addRow("Artist / Uploader:", self._artist)
        form.addRow("Album / Playlist:", self._album)
        form.addRow("Track:", self._track)
        form.addRow("Year:", self._year)
        form.addRow("Genre:", self._genre)
        form.addRow("Comment:", self._comment)

        cover_row = QHBoxLayout()
        self._cover_lbl = QLabel(os.path.basename(self._cover_path) if self._cover_path else "Default video thumbnail")
        self._cover_lbl.setObjectName("DimLabel")
        pick_btn = QPushButton("Choose...")
        pick_btn.clicked.connect(self._pick_cover)
        clr_btn = QPushButton("Clear")
        clr_btn.clicked.connect(self._clear_cover)
        cover_row.addWidget(self._cover_lbl, 1)
        cover_row.addWidget(pick_btn)
        cover_row.addWidget(clr_btn)
        form.addRow("Cover Art:", cover_row)
        lay.addLayout(form)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self._save_btn = QPushButton("Save Tags")
        self._save_btn.setProperty("accent", True)
        self._save_btn.clicked.connect(self._on_save)
        btns.addWidget(cancel_btn)
        btns.addWidget(self._save_btn)
        lay.addLayout(btns)

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Cover Image",
            "",
            "Images (*.jpg *.jpeg *.png *.webp)",
        )
        if path:
            self._cover_path = path
            self._cover_lbl.setText(os.path.basename(path))

    def _clear_cover(self) -> None:
        self._cover_path = ""
        self._cover_lbl.setText("Default video thumbnail")

    def _on_save(self) -> None:
        tags = MediaTags(
            title=self._title.text().strip(),
            artist=self._artist.text().strip(),
            album=self._album.text().strip(),
            track=self._track.text().strip(),
            year=self._year.text().strip(),
            genre=self._genre.text().strip(),
            comment=self._comment.text().strip(),
            cover_path=self._cover_path,
        )
        self._item.tags = tags
        if self._item.status == DownloadStatus.COMPLETED and self._item.filepath and Path(self._item.filepath).exists():
            self._save_btn.setEnabled(False)
            self._save_btn.setText("Writing...")

            def worker() -> None:
                res = write_tags(self._item.filepath, tags)
                self._sig.done.emit(res)

            threading.Thread(target=worker, daemon=True).start()
        else:
            self._on_saved("Saved tag overrides for upcoming download.")
            self.accept()

    def _on_write_done(self, result: tuple[bool, str]) -> None:
        ok, err = result
        self._on_saved("Tags written to file." if ok else f"Failed to write tags: {err[:100]}")
        self.accept()


class TrackingDialog(QDialog):
    def __init__(
        self,
        *,
        db: Database,
        config_getter: Callable[[], AppConfig],
        on_enqueue_entries: Callable[[TrackedSource, list[ProbedEntry]], None],
        on_toast: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Channel & Playlist Tracking")
        self.resize(700, 540)
        self._db = db
        self._get_config = config_getter
        self._on_enqueue_entries = on_enqueue_entries
        self._on_toast = on_toast
        self._sig = _WorkerSignals()
        self._sig.done.connect(self._on_worker_done)
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        hdr = QLabel("Track channels & playlists to automatically catch new uploads.")
        hdr.setObjectName("DimLabel")
        top.addWidget(hdr, 1)
        self._check_all_btn = QPushButton("Check All")
        self._check_all_btn.setProperty("accent", True)
        self._check_all_btn.clicked.connect(self._on_check_all)
        top.addWidget(self._check_all_btn)
        lay.addLayout(top)

        add_card = QFrame()
        add_card.setObjectName("FluentCard")
        ac_lay = QVBoxLayout(add_card)
        ac_lay.setContentsMargins(12, 10, 12, 10)
        ac_lay.setSpacing(8)

        r1 = QHBoxLayout()
        self._url_edit = QLineEdit()
        self._url_edit.setPlaceholderText("Channel or playlist URL (e.g. https://youtube.com/@channel/videos)")
        self._url_edit.returnPressed.connect(self._on_add)
        add_btn = QPushButton("Track")
        add_btn.setProperty("accent", True)
        add_btn.clicked.connect(self._on_add)
        r1.addWidget(self._url_edit, 1)
        r1.addWidget(add_btn)
        ac_lay.addLayout(r1)

        r2 = QHBoxLayout()
        self._type_cb = QComboBox()
        self._type_cb.addItems(["Video", "Audio Only"])
        self._type_cb.currentIndexChanged.connect(self._on_type_changed)
        self._fmt_cb = QComboBox()
        self._fmt_cb.addItems([f.upper() for f in VIDEO_FORMATS])
        self._auto_chk = QCheckBox("Auto-download new uploads")
        self._auto_chk.setChecked(True)
        self._seed_chk = QCheckBox("Only future uploads")
        self._seed_chk.setChecked(True)
        r2.addWidget(self._type_cb)
        r2.addWidget(self._fmt_cb)
        r2.addWidget(self._auto_chk)
        r2.addWidget(self._seed_chk)
        r2.addStretch()
        ac_lay.addLayout(r2)
        lay.addWidget(add_card)

        self._status_lbl = QLabel()
        self._status_lbl.setObjectName("DimLabel")
        self._status_lbl.setVisible(False)
        lay.addWidget(self._status_lbl)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._list_host = QWidget()
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 0, 0, 0)
        self._list_lay.setSpacing(8)
        self._scroll.setWidget(self._list_host)
        lay.addWidget(self._scroll, 1)

        self._reload()

    def _on_type_changed(self, idx: int) -> None:
        fmts = AUDIO_FORMATS if idx == 1 else VIDEO_FORMATS
        self._fmt_cb.clear()
        self._fmt_cb.addItems([f.upper() for f in fmts])

    def _set_status(self, txt: str) -> None:
        self._status_lbl.setText(txt)
        self._status_lbl.setVisible(bool(txt))

    def _on_add(self) -> None:
        url = normalize_url(self._url_edit.text())
        if not is_valid_http_url(url):
            self._set_status("Please enter a valid http/https channel or playlist URL.")
            return
        is_audio = self._type_cb.currentIndex() == 1
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        fmt = fmts[max(0, self._fmt_cb.currentIndex())]
        cfg = self._get_config()
        qual = cfg.audio_quality if is_audio else cfg.video_quality
        sid = self._db.add_tracked_source(
            url=url,
            title=url,
            media_type="audio" if is_audio else "video",
            output_format=fmt,
            quality=qual,
            auto_download=self._auto_chk.isChecked(),
        )
        self._url_edit.clear()
        self._reload()
        src = self._db.get_tracked_source(sid)
        if src:
            self._check_one(src, seed_only=self._seed_chk.isChecked())

    def _check_one(self, src: TrackedSource, *, seed_only: bool = False) -> None:
        self._set_status(f"Checking {src.title}...")

        def worker() -> None:
            new_entries, resolved, err = check_tracked_source(
                src, self._get_config(), self._db, seed_only=seed_only
            )
            self._sig.done.emit(("one", src, resolved, new_entries, err, seed_only))

        threading.Thread(target=worker, daemon=True).start()

    def _on_check_all(self) -> None:
        sources = [s for s in self._db.list_tracked_sources() if s.enabled]
        if not sources:
            self._set_status("No enabled sources to check.")
            return
        self._check_all_btn.setEnabled(False)
        self._set_status(f"Checking {len(sources)} tracked source(s)...")

        def worker() -> None:
            found_pairs: list[tuple[TrackedSource, list[ProbedEntry]]] = []
            cfg = self._get_config()
            for src in sources:
                new_entries, _title, err = check_tracked_source(src, cfg, self._db, seed_only=False)
                if not err and new_entries:
                    found_pairs.append((src, new_entries))
            self._sig.done.emit(("all", found_pairs))

        threading.Thread(target=worker, daemon=True).start()

    def _on_worker_done(self, payload: tuple) -> None:
        kind = payload[0]
        if kind == "one":
            _, src, resolved, new_entries, err, seed_only = payload
            self._reload()
            if err:
                self._set_status(f"Check failed for {resolved}: {err[:100]}")
            elif seed_only:
                self._set_status(f"Now tracking '{resolved}' — existing videos indexed.")
            elif new_entries:
                self._set_status(f"Found {len(new_entries)} new video(s) from '{resolved}'.")
                self._on_enqueue_entries(src, new_entries)
            else:
                self._set_status(f"No new uploads from '{resolved}'.")
        elif kind == "all":
            _, found_pairs = payload
            self._check_all_btn.setEnabled(True)
            self._reload()
            total = 0
            for src, entries in found_pairs:
                total += len(entries)
                self._on_enqueue_entries(src, entries)
            msg = f"Found {total} new video(s) across tracked sources." if total else "All tracked sources are up to date."
            self._set_status(msg)
            self._on_toast(msg)

    def _reload(self) -> None:
        while self._list_lay.count():
            item = self._list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        sources = self._db.list_tracked_sources()
        if not sources:
            empty = QLabel("No tracked channels or playlists yet.")
            empty.setObjectName("DimLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._list_lay.addWidget(empty)
            self._list_lay.addStretch()
            return

        icon_font = make_fluent_icon_font(11)
        for src in sources:
            card = QFrame()
            card.setObjectName("FluentCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 8, 12, 8)
            row.setSpacing(10)

            info = QVBoxLayout()
            t_lbl = QLabel(src.title or src.url)
            t_lbl.setObjectName("CardTitle")
            last = src.last_checked.replace("T", " ").replace("+00:00", " UTC") if src.last_checked else "Never checked"
            s_lbl = QLabel(f"{src.media_type.title()} · {src.output_format.upper()} · {src.seen_count} indexed · Last: {last}")
            s_lbl.setObjectName("DimLabel")
            info.addWidget(t_lbl)
            info.addWidget(s_lbl)
            row.addLayout(info, 1)

            en_chk = QCheckBox("Active")
            en_chk.setChecked(src.enabled)
            en_chk.toggled.connect(lambda val, sid=src.id: self._db.update_tracked_source(sid, enabled=val))
            row.addWidget(en_chk)

            chk_btn = QPushButton(FluentIcon.REFRESH)
            chk_btn.setFont(icon_font)
            chk_btn.setProperty("subtle", True)
            chk_btn.setProperty("iconOnly", True)
            chk_btn.setToolTip("Check now")
            chk_btn.clicked.connect(lambda _c=False, s=src: self._check_one(s, seed_only=False))
            row.addWidget(chk_btn)

            del_btn = QPushButton(FluentIcon.DELETE)
            del_btn.setFont(icon_font)
            del_btn.setProperty("subtle", True)
            del_btn.setProperty("iconOnly", True)
            del_btn.setToolTip("Stop tracking")
            del_btn.clicked.connect(lambda _c=False, sid=src.id: self._delete(sid))
            row.addWidget(del_btn)
            self._list_lay.addWidget(card)
        self._list_lay.addStretch()

    def _delete(self, sid: int) -> None:
        self._db.delete_tracked_source(sid)
        self._reload()


class HistoryDialog(QDialog):
    def __init__(
        self,
        *,
        db: Database,
        on_redownload: Callable[[str, str, str, str], None],
        on_toast: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Download History")
        self.resize(740, 560)
        self._db = db
        self._on_redownload = on_redownload
        self._on_toast = on_toast
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search title, uploader, URL, or format...")
        self._search.textChanged.connect(lambda _: self._reload())
        bar.addWidget(self._search, 1)

        self._type_cb = QComboBox()
        self._type_cb.addItems(["All Media", "Video", "Audio"])
        self._type_cb.currentIndexChanged.connect(lambda _: self._reload())
        bar.addWidget(self._type_cb)

        exp_btn = QPushButton("Export...")
        exp_btn.clicked.connect(self._on_export)
        bar.addWidget(exp_btn)

        clr_btn = QPushButton("Clear All")
        clr_btn.setProperty("danger", True)
        clr_btn.clicked.connect(self._on_clear_all)
        bar.addWidget(clr_btn)
        lay.addLayout(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._host = QWidget()
        self._list_lay = QVBoxLayout(self._host)
        self._list_lay.setContentsMargins(0, 0, 0, 0)
        self._list_lay.setSpacing(6)
        scroll.setWidget(self._host)
        lay.addWidget(scroll, 1)

        self._reload()

    def _reload(self) -> None:
        while self._list_lay.count():
            it = self._list_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        idx = self._type_cb.currentIndex()
        mtype = "all" if idx == 0 else ("video" if idx == 1 else "audio")
        entries = self._db.list_history(search=self._search.text(), media_type=mtype)
        if not entries:
            empty = QLabel("No matching history entries.")
            empty.setObjectName("DimLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._list_lay.addWidget(empty)
            self._list_lay.addStretch()
            return

        icon_font = make_fluent_icon_font(11)
        for e in entries:
            self._list_lay.addWidget(self._make_row(e, icon_font))
        self._list_lay.addStretch()

    def _make_row(self, entry: HistoryEntry, icon_font) -> QFrame:
        card = QFrame()
        card.setObjectName("FluentCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        info = QVBoxLayout()
        t = QLabel(entry.title or entry.url)
        t.setObjectName("CardTitle")
        date_txt = entry.downloaded_at.replace("T", " ").replace("+00:00", "")
        parts = [entry.output_format.upper()]
        if entry.uploader:
            parts.append(entry.uploader)
        if entry.filesize:
            parts.append(format_bytes(entry.filesize))
        if entry.duration:
            parts.append(format_duration(entry.duration))
        parts.append(date_txt)
        s = QLabel(" · ".join(parts))
        s.setObjectName("DimLabel")
        info.addWidget(t)
        info.addWidget(s)
        row.addLayout(info, 1)

        if entry.filepath and os.path.exists(entry.filepath):
            play_b = QPushButton(FluentIcon.PLAY)
            play_b.setFont(icon_font)
            play_b.setProperty("subtle", True)
            play_b.setProperty("iconOnly", True)
            play_b.setToolTip("Open / Play File")
            play_b.clicked.connect(lambda _c=False, p=entry.filepath: open_path(p))
            row.addWidget(play_b)

            dir_b = QPushButton(FluentIcon.FOLDER_OPEN)
            dir_b.setFont(icon_font)
            dir_b.setProperty("subtle", True)
            dir_b.setProperty("iconOnly", True)
            dir_b.setToolTip("Show in File Explorer")
            dir_b.clicked.connect(lambda _c=False, p=entry.filepath: reveal_in_file_manager(p))
            row.addWidget(dir_b)

        dl_b = QPushButton(FluentIcon.DOWNLOAD)
        dl_b.setFont(icon_font)
        dl_b.setProperty("subtle", True)
        dl_b.setProperty("iconOnly", True)
        dl_b.setToolTip("Re-download")
        dl_b.clicked.connect(lambda _c=False, ent=entry: self._redownload(ent))
        row.addWidget(dl_b)

        cp_b = QPushButton(FluentIcon.COPY)
        cp_b.setFont(icon_font)
        cp_b.setProperty("subtle", True)
        cp_b.setProperty("iconOnly", True)
        cp_b.setToolTip("Copy URL")
        cp_b.clicked.connect(lambda _c=False, u=entry.url: self._copy(u))
        row.addWidget(cp_b)

        del_b = QPushButton(FluentIcon.DELETE)
        del_b.setFont(icon_font)
        del_b.setProperty("subtle", True)
        del_b.setProperty("iconOnly", True)
        del_b.setToolTip("Remove from History")
        del_b.clicked.connect(lambda _c=False, eid=entry.id: self._delete(eid))
        row.addWidget(del_b)
        return card

    def _redownload(self, entry: HistoryEntry) -> None:
        self._on_redownload(entry.url, entry.media_type, entry.output_format, entry.quality)
        self._on_toast(f"Queued '{entry.title[:40]}' for re-download.")
        self.accept()

    def _copy(self, url: str) -> None:
        QApplication.clipboard().setText(url)
        self._on_toast("Copied URL to clipboard.")

    def _delete(self, eid: int) -> None:
        self._db.delete_history(eid)
        self._reload()

    def _on_clear_all(self) -> None:
        resp = QMessageBox.question(
            self,
            "Clear Download History?",
            "Remove all records from history? Your downloaded files on disk will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            self._db.clear_history()
            self._reload()
            self._on_toast("Download history cleared.")

    def _on_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Download History",
            "mediadownloader-history.csv",
            "CSV (*.csv);;JSON (*.json);;Text (*.txt)",
        )
        if path:
            p = Path(path)
            ext = p.suffix.lower().lstrip(".")
            fmt = ext if ext in ("csv", "json", "txt") else "csv"
            count = self._db.export_history(p, fmt=fmt)
            self._on_toast(f"Exported {count} record(s) to {p.name}.")


class PreferencesDialog(QDialog):
    def __init__(
        self,
        *,
        config_manager: ConfigManager,
        on_changed: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(620, 560)
        self._cfg_mgr = config_manager
        self._on_changed = on_changed
        self._sig = _WorkerSignals()
        self._sig.done.connect(self._on_engine_worker_done)
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)

        tabs = QTabWidget()
        tabs.addTab(self._build_general_tab(), "General")
        tabs.addTab(self._build_output_tab(), "Output & Media")
        tabs.addTab(self._build_network_tab(), "Downloads & Network")
        lay.addWidget(tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        close_btn = QPushButton("Done")
        close_btn.setProperty("accent", True)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        lay.addLayout(bottom)

    @property
    def config(self) -> AppConfig:
        return self._cfg_mgr.config

    def _save(self) -> None:
        self._cfg_mgr.save()
        self._on_changed()

    def _section(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("FluentCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        hdr = QLabel(title)
        hdr.setObjectName("CardTitle")
        v.addWidget(hdr)
        return card, v

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(inner)
        return sc

    def _build_general_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 4, 4)
        v.setSpacing(10)

        c1, l1 = self._section("Queue & Clipboard")
        self._add_chk(l1, "Auto-download on paste or drop", "auto_download")
        self._add_chk(l1, "Monitor clipboard automatically for media URLs", "clipboard_monitor")
        self._add_chk(l1, "Remember queue across restarts", "persist_queue")
        self._add_chk(l1, "Skip duplicates already in history", "skip_duplicates")
        v.addWidget(c1)

        c2, l2 = self._section("Notifications & Sound")
        self._add_chk(l2, "Play completion chime when downloads finish", "sound_on_complete")
        self._add_chk(l2, "Show Windows tray notifications on completion", "desktop_notifications")
        v.addWidget(c2)

        c3, l3 = self._section("System Tray & Windows Startup")
        self._tray_chk = QCheckBox("Show system tray icon")
        self._tray_chk.setChecked(self.config.tray_enabled)
        self._tray_chk.toggled.connect(self._on_tray_toggled)
        l3.addWidget(self._tray_chk)

        self._add_chk(l3, "Minimize to system tray when closing window", "minimize_to_tray_on_close")

        self._startup_chk = QCheckBox("Start MediaDownloader on Windows startup")
        self._startup_chk.setChecked(self.config.start_on_login)
        self._startup_chk.toggled.connect(self._on_startup_toggled)
        l3.addWidget(self._startup_chk)

        self._hidden_chk = QCheckBox("Start hidden in system tray")
        self._hidden_chk.setChecked(self.config.start_hidden_to_tray)
        self._hidden_chk.toggled.connect(self._on_hidden_toggled)
        l3.addWidget(self._hidden_chk)
        v.addWidget(c3)

        c4, l4 = self._section("Channel & Playlist Tracking")
        self._add_chk(l4, "Check tracked sources automatically in background", "tracking_auto_check")
        row = QHBoxLayout()
        row.addWidget(QLabel("Check interval (minutes):"))
        sp = QSpinBox()
        sp.setRange(5, 1440)
        sp.setSingleStep(5)
        sp.setValue(self.config.tracking_interval_minutes)
        sp.valueChanged.connect(lambda val: self._set_attr("tracking_interval_minutes", int(val)))
        row.addWidget(sp)
        row.addStretch()
        l4.addLayout(row)
        v.addWidget(c4)
        v.addStretch()
        return self._wrap_scroll(w)

    def _build_output_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 4, 4)
        v.setSpacing(10)

        c1, l1 = self._section("Output Folders & Naming")
        self._vid_dir = QLineEdit(self.config.video_output_dir)
        self._vid_dir.setReadOnly(True)
        r_v = QHBoxLayout()
        r_v.addWidget(QLabel("Video Folder:"))
        r_v.addWidget(self._vid_dir, 1)
        b_v = QPushButton("Browse...")
        b_v.clicked.connect(lambda: self._pick_folder("video_output_dir", self._vid_dir))
        r_v.addWidget(b_v)
        l1.addLayout(r_v)

        self._aud_dir = QLineEdit(self.config.audio_output_dir)
        self._aud_dir.setReadOnly(True)
        r_a = QHBoxLayout()
        r_a.addWidget(QLabel("Audio Folder:"))
        r_a.addWidget(self._aud_dir, 1)
        b_a = QPushButton("Browse...")
        b_a.clicked.connect(lambda: self._pick_folder("audio_output_dir", self._aud_dir))
        r_a.addWidget(b_a)
        l1.addLayout(r_a)

        self._add_chk(l1, "Create subfolder for playlists", "create_playlist_subfolder")

        preset_cb = QComboBox()
        preset_cb.addItems([lbl for _, lbl in FILENAME_TEMPLATES])
        tmpl_keys = [k for k, _ in FILENAME_TEMPLATES]
        if self.config.filename_template in tmpl_keys:
            preset_cb.setCurrentIndex(tmpl_keys.index(self.config.filename_template))
        self._tmpl_edit = QLineEdit(self.config.filename_template)
        self._tmpl_edit.textChanged.connect(lambda t: self._set_attr("filename_template", t.strip() or "%(title)s.%(ext)s"))
        preset_cb.currentIndexChanged.connect(lambda idx: self._tmpl_edit.setText(FILENAME_TEMPLATES[idx][0]))

        form = QFormLayout()
        form.addRow("Template Preset:", preset_cb)
        form.addRow("Filename Template:", self._tmpl_edit)
        l1.addLayout(form)
        v.addWidget(c1)

        c2, l2 = self._section("Metadata, Artwork & Subtitles")
        self._add_chk(l2, "Embed metadata tags", "embed_metadata")
        self._add_chk(l2, "Embed thumbnail as cover art", "embed_thumbnail")
        self._add_chk(l2, "Embed video chapters", "embed_chapters")
        self._add_chk(l2, "Download subtitles by default", "download_subtitles")
        self._add_chk(l2, "Embed subtitles into video container", "embed_subtitles")
        r_sub = QHBoxLayout()
        r_sub.addWidget(QLabel("Subtitle languages:"))
        sub_edit = QLineEdit(self.config.subtitle_langs)
        sub_edit.textChanged.connect(lambda t: self._set_attr("subtitle_langs", t))
        r_sub.addWidget(sub_edit, 1)
        l2.addLayout(r_sub)
        self._add_chk(l2, "Remove SponsorBlock sponsor segments", "sponsorblock_remove")
        v.addWidget(c2)
        v.addStretch()
        return self._wrap_scroll(w)

    def _build_network_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 4, 4)
        v.setSpacing(10)

        c0, l0 = self._section("Downloader Engine & YouTube Support")
        ver, src = get_ytdlp_version_info()
        r_y = QHBoxLayout()
        self._ytdlp_lbl = QLabel(f"yt-dlp Engine: Version {ver} ({src})")
        self._ytdlp_lbl.setWordWrap(True)
        self._upd_ytdlp_btn = QPushButton("Update yt-dlp")
        self._upd_ytdlp_btn.setProperty("accent", True)
        self._upd_ytdlp_btn.clicked.connect(self._on_update_ytdlp)
        r_y.addWidget(self._ytdlp_lbl, 1)
        r_y.addWidget(self._upd_ytdlp_btn)
        l0.addLayout(r_y)

        r_d = QHBoxLayout()
        self._js_lbl = QLabel(f"JavaScript Runtime: {js_runtime_summary()}")
        self._js_lbl.setWordWrap(True)
        self._deno_btn = QPushButton("Reinstall Deno" if "deno" in detect_js_runtimes() else "Install Deno")
        self._deno_btn.clicked.connect(self._on_install_deno)
        r_d.addWidget(self._js_lbl, 1)
        r_d.addWidget(self._deno_btn)
        l0.addLayout(r_d)
        v.addWidget(c0)

        c1, l1 = self._section("Concurrency & Speed Limit")
        f1 = QFormLayout()
        sp_conc = QSpinBox()
        sp_conc.setRange(1, 8)
        sp_conc.setValue(self.config.max_concurrent)
        sp_conc.valueChanged.connect(lambda val: self._set_attr("max_concurrent", int(val)))
        f1.addRow("Simultaneous downloads:", sp_conc)

        self._add_chk(l1, "Enable download speed limit", "speed_limit_enabled")
        sp_lim = QSpinBox()
        sp_lim.setRange(64, 102400)
        sp_lim.setSingleStep(128)
        sp_lim.setValue(self.config.speed_limit_kbps)
        sp_lim.valueChanged.connect(lambda val: self._set_attr("speed_limit_kbps", int(val)))
        f1.addRow("Speed limit (KB/s):", sp_lim)

        sp_ret = QSpinBox()
        sp_ret.setRange(1, 20)
        sp_ret.setValue(self.config.retries)
        sp_ret.valueChanged.connect(lambda val: self._set_attr("retries", int(val)))
        f1.addRow("Automatic retries:", sp_ret)
        l1.addLayout(f1)
        v.addWidget(c1)

        c2, l2 = self._section("Proxy & Browser Cookies")
        f2 = QFormLayout()
        proxy_edit = QLineEdit(self.config.proxy_url)
        proxy_edit.setPlaceholderText("http://host:port or socks5://host:port")
        proxy_edit.textChanged.connect(lambda t: self._set_attr("proxy_url", t.strip()))
        f2.addRow("Proxy URL:", proxy_edit)

        b_cb = QComboBox()
        b_cb.addItems([lbl for _, lbl in SUPPORTED_BROWSERS])
        b_keys = [k for k, _ in SUPPORTED_BROWSERS]
        b_cb.setCurrentIndex(b_keys.index(self.config.cookies_browser) if self.config.cookies_browser in b_keys else 0)
        b_cb.currentIndexChanged.connect(lambda idx: self._set_attr("cookies_browser", SUPPORTED_BROWSERS[idx][0]))
        f2.addRow("Load Cookies from Browser:", b_cb)

        cf_row = QHBoxLayout()
        self._cf_edit = QLineEdit(self.config.cookies_file)
        self._cf_edit.setPlaceholderText("Optional Netscape cookies.txt")
        self._cf_edit.setReadOnly(True)
        cf_pick = QPushButton("Select...")
        cf_pick.clicked.connect(self._pick_cookie_file)
        cf_clr = QPushButton("Clear")
        cf_clr.clicked.connect(self._clear_cookie_file)
        cf_row.addWidget(self._cf_edit, 1)
        cf_row.addWidget(cf_pick)
        cf_row.addWidget(cf_clr)
        f2.addRow("cookies.txt File:", cf_row)
        l2.addLayout(f2)
        v.addWidget(c2)
        v.addStretch()
        return self._wrap_scroll(w)

    def _add_chk(self, layout: QVBoxLayout, label: str, attr: str) -> QCheckBox:
        chk = QCheckBox(label)
        chk.setChecked(bool(getattr(self.config, attr)))
        chk.toggled.connect(lambda val: self._set_attr(attr, bool(val)))
        layout.addWidget(chk)
        return chk

    def _set_attr(self, attr: str, value) -> None:
        setattr(self.config, attr, value)
        self._save()

    def _on_tray_toggled(self, active: bool) -> None:
        self.config.tray_enabled = active
        if not active and self.config.start_hidden_to_tray:
            self.config.start_hidden_to_tray = False
            self._hidden_chk.setChecked(False)
            if self.config.start_on_login:
                sync_autostart_entry(True, start_hidden=False)
        self._save()

    def _on_startup_toggled(self, active: bool) -> None:
        self.config.start_on_login = active
        self._save()
        sync_autostart_entry(active, start_hidden=self.config.start_hidden_to_tray)

    def _on_hidden_toggled(self, active: bool) -> None:
        self.config.start_hidden_to_tray = active
        if active and not self.config.tray_enabled:
            self.config.tray_enabled = True
            self._tray_chk.setChecked(True)
        self._save()
        if self.config.start_on_login:
            sync_autostart_entry(True, start_hidden=active)

    def _pick_folder(self, attr: str, edit: QLineEdit) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Output Folder", getattr(self.config, attr))
        if folder:
            edit.setText(folder)
            self._set_attr(attr, folder)

    def _pick_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select cookies.txt", "", "Text Files (*.txt);;All Files (*)")
        if path:
            self._cf_edit.setText(path)
            self._set_attr("cookies_file", path)

    def _clear_cookie_file(self) -> None:
        self._cf_edit.clear()
        self._set_attr("cookies_file", "")

    def _on_update_ytdlp(self) -> None:
        self._upd_ytdlp_btn.setEnabled(False)
        self._upd_ytdlp_btn.setText("Updating...")
        self._ytdlp_lbl.setText("yt-dlp Engine: Downloading latest release from GitHub...")
        threading.Thread(
            target=lambda: self._sig.done.emit(("ytdlp", *update_ytdlp_engine())),
            daemon=True,
        ).start()

    def _on_install_deno(self) -> None:
        self._deno_btn.setEnabled(False)
        self._deno_btn.setText("Installing...")
        self._js_lbl.setText("JavaScript Runtime: Downloading official Deno for Windows...")
        threading.Thread(
            target=lambda: self._sig.done.emit(("deno", *install_managed_deno())),
            daemon=True,
        ).start()

    def _on_engine_worker_done(self, payload: tuple) -> None:
        kind, ok, msg = payload
        if kind == "ytdlp":
            self._upd_ytdlp_btn.setEnabled(True)
            self._upd_ytdlp_btn.setText("Update yt-dlp")
            if ok:
                ver, src = get_ytdlp_version_info()
                self._ytdlp_lbl.setText(f"yt-dlp Engine: Version {ver} ({src}) — {msg}")
            else:
                self._ytdlp_lbl.setText(f"yt-dlp Engine: {msg}")
        elif kind == "deno":
            self._deno_btn.setEnabled(True)
            self._deno_btn.setText("Reinstall Deno" if "deno" in detect_js_runtimes() else "Install Deno")
            self._js_lbl.setText(f"JavaScript Runtime: {js_runtime_summary() if ok else msg}")


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setFixedWidth(400)
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)

        t = QLabel(f"{APP_NAME} {VERSION}")
        t.setStyleSheet("font-size: 16pt; font-weight: 700;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(t)

        d = QLabel(DESCRIPTION)
        d.setObjectName("DimLabel")
        d.setWordWrap(True)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(d)

        ver, src = get_ytdlp_version_info()
        eng = QLabel(f"Engine: yt-dlp {ver} ({src})\nLicense: GPLv3 · {HOMEPAGE}")
        eng.setObjectName("DimLabel")
        eng.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(eng)

        ok_btn = QPushButton("Close")
        ok_btn.setProperty("accent", True)
        ok_btn.clicked.connect(self.accept)
        lay.addWidget(ok_btn, alignment=Qt.AlignmentFlag.AlignCenter)
