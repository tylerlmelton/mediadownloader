"""Windows 11 Fluent Design queue card widget for MediaDownloader."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mediadownloader.models import (
    AUDIO_FORMATS,
    AUDIO_QUALITIES,
    DownloadStatus,
    MediaType,
    QueueItem,
    VIDEO_FORMATS,
    VIDEO_QUALITIES,
)
from mediadownloader.ui_win.fluent_theme import (
    FluentIcon,
    apply_win11_dwm,
    is_windows_dark_mode,
    make_fluent_icon_font,
)
from mediadownloader.utils import (
    format_bytes,
    format_duration,
    format_eta,
    format_speed,
    get_domain_label,
)


def _quality_label(media_type: MediaType, quality: str) -> str:
    choices = AUDIO_QUALITIES if media_type == MediaType.AUDIO else VIDEO_QUALITIES
    for k, lbl in choices:
        if k == quality:
            return lbl
    return quality


class ItemFormatDialog(QDialog):
    """Compact Fluent popover dialog for overriding an item's format, quality, and subtitles."""

    def __init__(self, item: QueueItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Item Format Override")
        self.setFixedWidth(320)
        self._item = item
        apply_win11_dwm(self, is_windows_dark_mode())

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(16, 14, 16, 14)

        title = QLabel("Output Format for This Item")
        title.setObjectName("CardTitle")
        lay.addWidget(title)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(0)
        self._vid_btn = QPushButton("Video")
        self._vid_btn.setCheckable(True)
        self._vid_btn.setProperty("segment", "left")
        self._aud_btn = QPushButton("Audio Only")
        self._aud_btn.setCheckable(True)
        self._aud_btn.setProperty("segment", "right")
        mode_row.addWidget(self._vid_btn)
        mode_row.addWidget(self._aud_btn)
        lay.addLayout(mode_row)

        self._fmt_cb = QComboBox()
        self._qual_cb = QComboBox()
        self._subs_chk = QCheckBox("Download subtitles")
        lay.addWidget(self._fmt_cb)
        lay.addWidget(self._qual_cb)
        lay.addWidget(self._subs_chk)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("Apply")
        apply_btn.setProperty("accent", True)
        apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(apply_btn)
        lay.addLayout(btn_row)

        self._vid_btn.clicked.connect(lambda: self._switch_mode(False))
        self._aud_btn.clicked.connect(lambda: self._switch_mode(True))

        is_audio = item.media_type == MediaType.AUDIO
        self._vid_btn.setChecked(not is_audio)
        self._aud_btn.setChecked(is_audio)
        self._populate(is_audio, item.output_format, item.quality)
        self._subs_chk.setChecked(item.subtitles)

    def _switch_mode(self, is_audio: bool) -> None:
        self._vid_btn.setChecked(not is_audio)
        self._aud_btn.setChecked(is_audio)
        self._populate(is_audio, "mp3" if is_audio else "mp4", "320" if is_audio else "best")

    def _populate(self, is_audio: bool, cur_fmt: str, cur_qual: str) -> None:
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
        self._fmt_cb.clear()
        self._fmt_cb.addItems([f.upper() for f in fmts])
        self._fmt_cb.setCurrentIndex(fmts.index(cur_fmt) if cur_fmt in fmts else 0)

        self._qual_cb.clear()
        self._qual_cb.addItems([lbl for _, lbl in quals])
        q_keys = [k for k, _ in quals]
        self._qual_cb.setCurrentIndex(q_keys.index(cur_qual) if cur_qual in q_keys else 0)
        self._subs_chk.setVisible(not is_audio)

    def _on_apply(self) -> None:
        is_audio = self._aud_btn.isChecked()
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
        self._item.media_type = MediaType.AUDIO if is_audio else MediaType.VIDEO
        self._item.output_format = fmts[max(0, self._fmt_cb.currentIndex())]
        self._item.quality = quals[max(0, self._qual_cb.currentIndex())][0]
        self._item.subtitles = self._subs_chk.isChecked() and not is_audio
        self.accept()


class RoundedThumbLabel(QLabel):
    """124x70 rounded 16:9 thumbnail with bottom-right duration overlay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(124, 70)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("background-color: rgba(128,128,128,0.16); border-radius: 7px;")
        self._loaded_path = ""

        self._dur = QLabel(self)
        self._dur.setObjectName("DurationBadge")
        self._dur.setVisible(False)

    def set_duration(self, text: str) -> None:
        if text:
            self._dur.setText(text)
            self._dur.adjustSize()
            self._dur.move(self.width() - self._dur.width() - 5, self.height() - self._dur.height() - 5)
            self._dur.setVisible(True)
        else:
            self._dur.setVisible(False)

    def set_placeholder(self, is_audio: bool) -> None:
        if self._loaded_path:
            return
        self.setFont(make_fluent_icon_font(18))
        self.setText(FluentIcon.AUDIO if is_audio else FluentIcon.VIDEO)

    def load_image(self, path: str) -> None:
        if not path or path == self._loaded_path or not os.path.exists(path):
            return
        pm = QPixmap(path)
        if pm.isNull():
            return
        scaled = pm.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = max(0, (scaled.width() - self.width()) // 2)
        y = max(0, (scaled.height() - self.height()) // 2)
        cropped = scaled.copy(x, y, self.width(), self.height())

        rounded = QPixmap(self.size())
        rounded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, self.width(), self.height(), 7, 7)
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, cropped)
        painter.end()

        self.setText("")
        self.setPixmap(rounded)
        self._loaded_path = path


class QueueCard(QFrame):
    """Fluent card representing a single media download item."""

    def __init__(
        self,
        item: QueueItem,
        *,
        on_start: Callable[[QueueItem], None],
        on_pause: Callable[[QueueItem], None],
        on_open_file: Callable[[QueueItem], None],
        on_reveal_folder: Callable[[QueueItem], None],
        on_edit_tags: Callable[[QueueItem], None],
        on_copy_url: Callable[[QueueItem], None],
        on_remove: Callable[[QueueItem], None],
        on_format_changed: Callable[[QueueItem], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("QueueCard")
        self.item = item
        self._on_start = on_start
        self._on_pause = on_pause
        self._on_open_file = on_open_file
        self._on_reveal_folder = on_reveal_folder
        self._on_edit_tags = on_edit_tags
        self._on_copy_url = on_copy_url
        self._on_remove = on_remove
        self._on_format_changed = on_format_changed

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(12)

        self._thumb = RoundedThumbLabel()
        root.addWidget(self._thumb)

        center = QVBoxLayout()
        center.setSpacing(4)
        root.addLayout(center, 1)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._title_lbl = QLabel()
        self._title_lbl.setObjectName("CardTitle")
        self._title_lbl.setWordWrap(False)
        title_row.addWidget(self._title_lbl, 1)

        self._dup_lbl = QLabel("In History")
        self._dup_lbl.setObjectName("DupPill")
        self._dup_lbl.setVisible(False)
        title_row.addWidget(self._dup_lbl)
        center.addLayout(title_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self._meta_lbl = QLabel()
        self._meta_lbl.setObjectName("DimLabel")
        meta_row.addWidget(self._meta_lbl)

        self._fmt_pill = QPushButton()
        self._fmt_pill.setObjectName("FormatPill")
        self._fmt_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fmt_pill.setToolTip("Click to customize format & quality for this item")
        self._fmt_pill.clicked.connect(self._on_edit_format)
        meta_row.addWidget(self._fmt_pill)

        self._size_lbl = QLabel()
        self._size_lbl.setObjectName("DimLabel")
        meta_row.addWidget(self._size_lbl)
        meta_row.addStretch()
        center.addLayout(meta_row)

        self._progress = QProgressBar()
        self._progress.setRange(0, 1000)
        self._progress.setTextVisible(False)
        center.addWidget(self._progress)

        self._status_lbl = QLabel()
        self._status_lbl.setObjectName("StatusLabel")
        center.addWidget(self._status_lbl)

        # Action icon buttons
        actions = QHBoxLayout()
        actions.setSpacing(4)
        icon_font = make_fluent_icon_font(11)

        self._primary_btn = QPushButton()
        self._primary_btn.setFont(icon_font)
        self._primary_btn.setProperty("iconOnly", True)
        self._primary_btn.clicked.connect(self._on_primary_clicked)
        actions.addWidget(self._primary_btn)

        self._folder_btn = QPushButton(FluentIcon.FOLDER_OPEN)
        self._folder_btn.setFont(icon_font)
        self._folder_btn.setProperty("subtle", True)
        self._folder_btn.setProperty("iconOnly", True)
        self._folder_btn.setToolTip("Show in File Explorer")
        self._folder_btn.clicked.connect(lambda: self._on_reveal_folder(self.item))
        actions.addWidget(self._folder_btn)

        self._tags_btn = QPushButton(FluentIcon.EDIT)
        self._tags_btn.setFont(icon_font)
        self._tags_btn.setProperty("subtle", True)
        self._tags_btn.setProperty("iconOnly", True)
        self._tags_btn.setToolTip("Edit Tags & Cover Art")
        self._tags_btn.clicked.connect(lambda: self._on_edit_tags(self.item))
        actions.addWidget(self._tags_btn)

        self._copy_btn = QPushButton(FluentIcon.COPY)
        self._copy_btn.setFont(icon_font)
        self._copy_btn.setProperty("subtle", True)
        self._copy_btn.setProperty("iconOnly", True)
        self._copy_btn.setToolTip("Copy Source URL")
        self._copy_btn.clicked.connect(lambda: self._on_copy_url(self.item))
        actions.addWidget(self._copy_btn)

        self._remove_btn = QPushButton(FluentIcon.DELETE)
        self._remove_btn.setFont(icon_font)
        self._remove_btn.setProperty("subtle", True)
        self._remove_btn.setProperty("iconOnly", True)
        self._remove_btn.setToolTip("Remove from Queue")
        self._remove_btn.clicked.connect(lambda: self._on_remove(self.item))
        actions.addWidget(self._remove_btn)

        root.addLayout(actions)
        self.refresh()

    def _on_edit_format(self) -> None:
        dlg = ItemFormatDialog(self.item, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self._on_format_changed(self.item)

    def _on_primary_clicked(self) -> None:
        st = self.item.status
        if st == DownloadStatus.COMPLETED:
            self._on_open_file(self.item)
        elif st in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED):
            self._on_pause(self.item)
        else:
            self._on_start(self.item)

    @staticmethod
    def _repolish(w: QWidget) -> None:
        w.style().unpolish(w)
        w.style().polish(w)

    def refresh(self) -> None:
        item = self.item

        if item.thumbnail_path and os.path.exists(item.thumbnail_path):
            self._thumb.load_image(item.thumbnail_path)
        else:
            self._thumb.set_placeholder(item.media_type == MediaType.AUDIO)
        self._thumb.set_duration(format_duration(item.duration))

        title = item.display_title()
        self._title_lbl.setText(title if len(title) <= 88 else title[:85] + "...")
        self._title_lbl.setToolTip(title)
        self._dup_lbl.setVisible(item.is_duplicate and item.status != DownloadStatus.COMPLETED)

        parts: list[str] = []
        if item.uploader:
            parts.append(item.uploader)
        dom = item.extractor or get_domain_label(item.url)
        if dom:
            parts.append(dom)
        if item.playlist_title:
            parts.append(f"Playlist: {item.playlist_title}")
        self._meta_lbl.setText(" · ".join(parts) if parts else item.url[:65])

        pill = f"{item.output_format.upper()} · {_quality_label(item.media_type, item.quality)}"
        if item.subtitles and item.media_type == MediaType.VIDEO:
            pill += " · CC"
        self._fmt_pill.setText(pill)
        self._fmt_pill.setProperty("audio", item.media_type == MediaType.AUDIO)
        self._repolish(self._fmt_pill)
        self._fmt_pill.setEnabled(
            item.status not in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.COMPLETED)
        )

        if item.total_bytes > 0:
            if item.status == DownloadStatus.DOWNLOADING and item.downloaded_bytes > 0:
                self._size_lbl.setText(f"{format_bytes(item.downloaded_bytes)} / {format_bytes(item.total_bytes)}")
            else:
                self._size_lbl.setText(format_bytes(item.total_bytes))
            self._size_lbl.setVisible(True)
        else:
            self._size_lbl.setVisible(False)

        st = item.status
        if st in (DownloadStatus.FETCHING, DownloadStatus.POSTPROCESSING):
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, 1000)
            self._progress.setValue(int(max(0.0, min(1.0, item.progress)) * 1000))

        state_prop = ""
        if st == DownloadStatus.FETCHING:
            self._status_lbl.setText("Fetching video metadata...")
        elif st == DownloadStatus.QUEUED:
            self._status_lbl.setText("Queued — waiting for worker slot")
        elif st == DownloadStatus.DOWNLOADING:
            pct = int(item.progress * 100)
            s_parts = [f"Downloading {pct}%"]
            spd = format_speed(item.speed_bps)
            if spd:
                s_parts.append(spd)
            eta = format_eta(item.eta_seconds)
            if eta:
                s_parts.append(f"ETA {eta}")
            self._status_lbl.setText(" · ".join(s_parts))
        elif st == DownloadStatus.POSTPROCESSING:
            self._status_lbl.setText(item.status_detail or "Converting & embedding metadata...")
        elif st == DownloadStatus.PAUSED:
            state_prop = "paused"
            self._status_lbl.setText("Paused")
        elif st == DownloadStatus.COMPLETED:
            state_prop = "completed"
            fname = os.path.basename(item.filepath) if item.filepath else "Done"
            self._status_lbl.setText(f"Completed — {fname}")
        elif st == DownloadStatus.ERROR:
            state_prop = "error"
            self._status_lbl.setText(item.status_detail or f"Error: {item.error_message}")
            self._status_lbl.setToolTip(item.error_message)
        else:
            self._status_lbl.setText("Cancelled")

        for w in (self, self._status_lbl, self._progress):
            w.setProperty("state", state_prop)
            self._repolish(w)

        if st == DownloadStatus.COMPLETED:
            self._primary_btn.setText(FluentIcon.PLAY)
            self._primary_btn.setToolTip("Play / Open File")
            self._primary_btn.setProperty("accent", False)
            self._folder_btn.setVisible(True)
        elif st in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED):
            self._primary_btn.setText(FluentIcon.PAUSE)
            self._primary_btn.setToolTip("Pause Download")
            self._primary_btn.setProperty("accent", False)
            self._folder_btn.setVisible(False)
        elif st == DownloadStatus.ERROR:
            self._primary_btn.setText(FluentIcon.REFRESH)
            self._primary_btn.setToolTip("Retry Download")
            self._primary_btn.setProperty("accent", True)
            self._folder_btn.setVisible(False)
        else:
            self._primary_btn.setText(FluentIcon.DOWNLOAD)
            self._primary_btn.setToolTip("Start Download")
            self._primary_btn.setProperty("accent", True)
            self._folder_btn.setVisible(False)
        self._repolish(self._primary_btn)
