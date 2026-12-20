"""Rich queue item row widget for MediaDownloader."""

from __future__ import annotations

import os
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk, Gtk, Pango

from mediadownloader.models import (
    AUDIO_FORMATS,
    AUDIO_QUALITIES,
    DownloadStatus,
    MediaType,
    QueueItem,
    VIDEO_FORMATS,
    VIDEO_QUALITIES,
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
    for key, label in choices:
        if key == quality:
            return label
    return quality


class QueueRow(Gtk.ListBoxRow):
    """Displays one media download item with thumbnail, metadata, format badge, progress, and controls."""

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
    ) -> None:
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)

        self.item = item
        self._on_start = on_start
        self._on_pause = on_pause
        self._on_open_file = on_open_file
        self._on_reveal_folder = on_reveal_folder
        self._on_edit_tags = on_edit_tags
        self._on_copy_url = on_copy_url
        self._on_remove = on_remove
        self._on_format_changed = on_format_changed
        self._loaded_thumb = ""

        self._card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._card.add_css_class("queue-card")
        self.set_child(self._card)

        # ── Thumbnail with duration overlay ──────────────────────────────
        thumb_overlay = Gtk.Overlay()
        thumb_overlay.add_css_class("thumb-frame")
        thumb_overlay.set_overflow(Gtk.Overflow.HIDDEN)
        thumb_overlay.set_size_request(124, 70)
        thumb_overlay.set_valign(Gtk.Align.CENTER)

        self._thumb_stack = Gtk.Stack()
        self._placeholder_icon = Gtk.Image.new_from_icon_name("video-x-generic-symbolic")
        self._placeholder_icon.set_pixel_size(28)
        self._placeholder_icon.add_css_class("dim-label")
        self._thumb_stack.add_named(self._placeholder_icon, "placeholder")

        self._thumb_picture = Gtk.Picture()
        self._thumb_picture.set_content_fit(Gtk.ContentFit.COVER)
        self._thumb_picture.set_size_request(124, 70)
        self._thumb_stack.add_named(self._thumb_picture, "image")
        thumb_overlay.set_child(self._thumb_stack)

        self._duration_label = Gtk.Label()
        self._duration_label.add_css_class("duration-badge")
        self._duration_label.set_halign(Gtk.Align.END)
        self._duration_label.set_valign(Gtk.Align.END)
        self._duration_label.set_visible(False)
        thumb_overlay.add_overlay(self._duration_label)

        self._card.append(thumb_overlay)

        # ── Center metadata + progress ───────────────────────────────────
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        center.set_hexpand(True)
        center.set_valign(Gtk.Align.CENTER)
        self._card.append(center)

        # Title line
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._title_label = Gtk.Label(xalign=0)
        self._title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._title_label.set_hexpand(True)
        self._title_label.add_css_class("heading")
        title_box.append(self._title_label)

        self._dup_badge = Gtk.Label(label="In History")
        self._dup_badge.add_css_class("dup-pill")
        self._dup_badge.set_tooltip_text("This video was previously downloaded.")
        self._dup_badge.set_visible(False)
        title_box.append(self._dup_badge)
        center.append(title_box)

        # Meta line (uploader · site · format pill · size)
        meta_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._meta_label = Gtk.Label(xalign=0)
        self._meta_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._meta_label.add_css_class("dim-label")
        self._meta_label.add_css_class("caption")
        meta_box.append(self._meta_label)

        # Clickable per-item format popover button
        self._format_btn = Gtk.MenuButton()
        self._format_btn.add_css_class("flat")
        self._format_btn.set_valign(Gtk.Align.CENTER)
        self._format_btn.set_tooltip_text("Click to customize format & quality for this item")
        self._format_pill = Gtk.Label()
        self._format_btn.set_child(self._format_pill)
        self._format_popover = self._build_format_popover()
        self._format_btn.set_popover(self._format_popover)
        meta_box.append(self._format_btn)

        self._size_label = Gtk.Label(xalign=0)
        self._size_label.add_css_class("dim-label")
        self._size_label.add_css_class("caption")
        meta_box.append(self._size_label)
        center.append(meta_box)

        # Progress bar
        self._progress = Gtk.ProgressBar()
        self._progress.add_css_class("queue-progress")
        center.append(self._progress)

        # Status text
        self._status_label = Gtk.Label(xalign=0)
        self._status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._status_label.add_css_class("caption")
        center.append(self._status_label)

        # ── Right action buttons ─────────────────────────────────────────
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        actions.set_valign(Gtk.Align.CENTER)
        self._card.append(actions)

        self._primary_btn = Gtk.Button()
        self._primary_btn.add_css_class("circular")
        self._primary_btn.connect("clicked", self._on_primary_clicked)
        actions.append(self._primary_btn)

        self._folder_btn = Gtk.Button.new_from_icon_name("folder-open-symbolic")
        self._folder_btn.add_css_class("flat")
        self._folder_btn.add_css_class("circular")
        self._folder_btn.set_tooltip_text("Show in Folder")
        self._folder_btn.connect("clicked", lambda _b: self._on_reveal_folder(self.item))
        actions.append(self._folder_btn)

        self._tags_btn = Gtk.Button.new_from_icon_name("document-edit-symbolic")
        self._tags_btn.add_css_class("flat")
        self._tags_btn.add_css_class("circular")
        self._tags_btn.set_tooltip_text("Edit Tags & Cover Art")
        self._tags_btn.connect("clicked", lambda _b: self._on_edit_tags(self.item))
        actions.append(self._tags_btn)

        self._copy_btn = Gtk.Button.new_from_icon_name("edit-copy-symbolic")
        self._copy_btn.add_css_class("flat")
        self._copy_btn.add_css_class("circular")
        self._copy_btn.set_tooltip_text("Copy Source URL")
        self._copy_btn.connect("clicked", lambda _b: self._on_copy_url(self.item))
        actions.append(self._copy_btn)

        self._remove_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
        self._remove_btn.add_css_class("flat")
        self._remove_btn.add_css_class("circular")
        self._remove_btn.set_tooltip_text("Remove from Queue")
        self._remove_btn.connect("clicked", lambda _b: self._on_remove(self.item))
        actions.append(self._remove_btn)

        self.refresh()

    def _build_format_popover(self) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        pop.set_child(box)

        lbl = Gtk.Label(label="Item Output Override", xalign=0)
        lbl.add_css_class("heading")
        box.append(lbl)

        mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_box.add_css_class("linked")
        self._pop_video_btn = Gtk.ToggleButton(label="Video")
        self._pop_audio_btn = Gtk.ToggleButton(label="Audio Only")
        self._pop_audio_btn.set_group(self._pop_video_btn)
        mode_box.append(self._pop_video_btn)
        mode_box.append(self._pop_audio_btn)
        box.append(mode_box)

        self._pop_fmt_dd = Gtk.DropDown()
        self._pop_qual_dd = Gtk.DropDown()
        box.append(self._pop_fmt_dd)
        box.append(self._pop_qual_dd)

        self._pop_subs_chk = Gtk.CheckButton(label="Download subtitles")
        box.append(self._pop_subs_chk)

        apply_btn = Gtk.Button(label="Apply")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", self._on_apply_popover_format)
        box.append(apply_btn)

        self._pop_syncing = False
        self._pop_video_btn.connect("toggled", self._on_pop_video_toggled)
        self._pop_audio_btn.connect("toggled", self._on_pop_audio_toggled)
        pop.connect("show", self._sync_popover_from_item)
        return pop

    def _populate_pop_dropdowns(self, is_audio: bool, cur_fmt: str, cur_qual: str) -> None:
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
        self._pop_fmt_dd.set_model(Gtk.StringList.new([f.upper() for f in fmts]))
        self._pop_qual_dd.set_model(Gtk.StringList.new([lbl for _, lbl in quals]))
        fmt_idx = fmts.index(cur_fmt) if cur_fmt in fmts else 0
        qual_keys = [k for k, _ in quals]
        qual_idx = qual_keys.index(cur_qual) if cur_qual in qual_keys else 0
        self._pop_fmt_dd.set_selected(fmt_idx)
        self._pop_qual_dd.set_selected(qual_idx)
        self._pop_subs_chk.set_visible(not is_audio)

    def _sync_popover_from_item(self, _pop: Gtk.Popover) -> None:
        self._pop_syncing = True
        try:
            is_audio = self.item.media_type == MediaType.AUDIO
            if is_audio:
                self._pop_audio_btn.set_active(True)
            else:
                self._pop_video_btn.set_active(True)
            self._populate_pop_dropdowns(is_audio, self.item.output_format, self.item.quality)
            self._pop_subs_chk.set_active(self.item.subtitles)
        finally:
            self._pop_syncing = False

    def _on_pop_video_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._pop_syncing or not btn.get_active():
            return
        self._populate_pop_dropdowns(False, "mp4", "best")

    def _on_pop_audio_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._pop_syncing or not btn.get_active():
            return
        self._populate_pop_dropdowns(True, "mp3", "320")

    def _on_apply_popover_format(self, _btn: Gtk.Button) -> None:
        is_audio = self._pop_audio_btn.get_active()
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
        self.item.media_type = MediaType.AUDIO if is_audio else MediaType.VIDEO
        self.item.output_format = fmts[self._pop_fmt_dd.get_selected()]
        self.item.quality = quals[self._pop_qual_dd.get_selected()][0]
        self.item.subtitles = self._pop_subs_chk.get_active() and not is_audio
        self._format_popover.popdown()
        self.refresh()
        self._on_format_changed(self.item)

    def _on_primary_clicked(self, _btn: Gtk.Button) -> None:
        st = self.item.status
        if st == DownloadStatus.COMPLETED:
            self._on_open_file(self.item)
        elif st in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED):
            self._on_pause(self.item)
        else:
            self._on_start(self.item)

    def refresh(self) -> None:
        item = self.item

        # Thumbnail
        if item.thumbnail_path and item.thumbnail_path != self._loaded_thumb and os.path.exists(item.thumbnail_path):
            try:
                tex = Gdk.Texture.new_from_filename(item.thumbnail_path)
                self._thumb_picture.set_paintable(tex)
                self._thumb_stack.set_visible_child_name("image")
                self._loaded_thumb = item.thumbnail_path
            except Exception:
                self._thumb_stack.set_visible_child_name("placeholder")
        elif not self._loaded_thumb:
            icon = "audio-x-generic-symbolic" if item.media_type == MediaType.AUDIO else "video-x-generic-symbolic"
            self._placeholder_icon.set_from_icon_name(icon)

        # Duration badge
        dur_txt = format_duration(item.duration)
        if dur_txt:
            self._duration_label.set_text(dur_txt)
            self._duration_label.set_visible(True)
        else:
            self._duration_label.set_visible(False)

        # Title & duplicate badge
        title = item.display_title()
        self._title_label.set_text(title)
        self._title_label.set_tooltip_text(title)
        self._dup_badge.set_visible(item.is_duplicate and item.status != DownloadStatus.COMPLETED)

        # Meta string
        meta_parts: list[str] = []
        if item.uploader:
            meta_parts.append(item.uploader)
        domain = item.extractor or get_domain_label(item.url)
        if domain:
            meta_parts.append(domain)
        if item.playlist_title:
            meta_parts.append(f"Playlist: {item.playlist_title}")
        self._meta_label.set_text(" · ".join(meta_parts) if meta_parts else item.url)

        # Format pill
        q_lbl = _quality_label(item.media_type, item.quality)
        pill_text = f"{item.output_format.upper()} · {q_lbl}"
        if item.subtitles and item.media_type == MediaType.VIDEO:
            pill_text += " · CC"
        self._format_pill.set_text(pill_text)
        self._format_pill.remove_css_class("format-pill")
        self._format_pill.remove_css_class("audio-pill")
        self._format_pill.add_css_class("audio-pill" if item.media_type == MediaType.AUDIO else "format-pill")
        self._format_btn.set_sensitive(
            item.status not in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.COMPLETED)
        )

        # File size
        if item.total_bytes > 0:
            if item.status == DownloadStatus.DOWNLOADING and item.downloaded_bytes > 0:
                self._size_label.set_text(f"{format_bytes(item.downloaded_bytes)} / {format_bytes(item.total_bytes)}")
            else:
                self._size_label.set_text(format_bytes(item.total_bytes))
            self._size_label.set_visible(True)
        else:
            self._size_label.set_visible(False)

        # Progress bar
        if item.status in (DownloadStatus.FETCHING, DownloadStatus.POSTPROCESSING):
            self._progress.pulse()
        else:
            self._progress.set_fraction(max(0.0, min(1.0, item.progress)))

        # Card & Status styling
        for cls in ("queue-card-completed", "queue-card-error"):
            self._card.remove_css_class(cls)
        for cls in ("status-completed", "status-error", "status-paused", "dim-label"):
            self._status_label.remove_css_class(cls)

        st = item.status
        if st == DownloadStatus.FETCHING:
            self._status_label.set_text("Fetching video metadata...")
            self._status_label.add_css_class("dim-label")
        elif st == DownloadStatus.QUEUED:
            self._status_label.set_text("Queued — waiting for worker slot")
            self._status_label.add_css_class("dim-label")
        elif st == DownloadStatus.DOWNLOADING:
            pct = int(item.progress * 100)
            parts = [f"Downloading {pct}%"]
            spd = format_speed(item.speed_bps)
            if spd:
                parts.append(spd)
            eta = format_eta(item.eta_seconds)
            if eta:
                parts.append(f"ETA {eta}")
            self._status_label.set_text(" · ".join(parts))
            self._status_label.add_css_class("dim-label")
        elif st == DownloadStatus.POSTPROCESSING:
            self._status_label.set_text(item.status_detail or "Converting & embedding metadata...")
            self._status_label.add_css_class("dim-label")
        elif st == DownloadStatus.PAUSED:
            self._status_label.set_text("Paused")
            self._status_label.add_css_class("status-paused")
        elif st == DownloadStatus.COMPLETED:
            self._card.add_css_class("queue-card-completed")
            fname = os.path.basename(item.filepath) if item.filepath else "Done"
            self._status_label.set_text(f"Completed — {fname}")
            self._status_label.add_css_class("status-completed")
        elif st == DownloadStatus.ERROR:
            self._card.add_css_class("queue-card-error")
            self._status_label.set_text(item.status_detail or f"Error: {item.error_message}")
            self._status_label.set_tooltip_text(item.error_message)
            self._status_label.add_css_class("status-error")
        else:
            self._status_label.set_text("Cancelled")
            self._status_label.add_css_class("dim-label")

        # Action buttons
        self._primary_btn.remove_css_class("suggested-action")
        if st == DownloadStatus.COMPLETED:
            self._primary_btn.set_icon_name("media-playback-start-symbolic")
            self._primary_btn.set_tooltip_text("Play / Open File")
            self._folder_btn.set_visible(True)
        elif st in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED):
            self._primary_btn.set_icon_name("media-playback-pause-symbolic")
            self._primary_btn.set_tooltip_text("Pause Download")
            self._folder_btn.set_visible(False)
        elif st == DownloadStatus.ERROR:
            self._primary_btn.set_icon_name("view-refresh-symbolic")
            self._primary_btn.set_tooltip_text("Retry Download")
            self._primary_btn.add_css_class("suggested-action")
            self._folder_btn.set_visible(False)
        else:
            self._primary_btn.set_icon_name("folder-download-symbolic")
            self._primary_btn.set_tooltip_text("Start Download")
            self._primary_btn.add_css_class("suggested-action")
            self._folder_btn.set_visible(False)
