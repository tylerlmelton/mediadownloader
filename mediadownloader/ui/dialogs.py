"""Core dialogs: AddMultipleUrlsDialog, PlaylistSelectionDialog, TagEditorDialog."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango

from mediadownloader.downloader import ProbedEntry, ProbeResult
from mediadownloader.metadata import read_tags, write_tags
from mediadownloader.models import DownloadStatus, MediaTags, QueueItem
from mediadownloader.utils import extract_urls_from_text, format_duration


class AddMultipleUrlsDialog(Adw.Dialog):
    """Paste or type multiple URLs (one per line) to add in batch."""

    def __init__(self, *, on_add: Callable[[list[str]], None]) -> None:
        super().__init__()
        self.set_title("Add Multiple URLs")
        self.set_content_width(540)
        self.set_content_height(380)
        self._on_add = on_add

        tv = Adw.ToolbarView()
        self.set_child(tv)

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel_btn)

        self._add_btn = Gtk.Button(label="Add to Queue")
        self._add_btn.add_css_class("suggested-action")
        self._add_btn.connect("clicked", self._on_confirm)
        header.pack_end(self._add_btn)
        tv.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_margin_top(12)
        body.set_margin_bottom(12)
        body.set_margin_start(14)
        body.set_margin_end(14)
        tv.set_content(body)

        hint = Gtk.Label(
            label="Paste one or more video, audio, playlist, or channel URLs below (one per line):",
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        body.append(hint)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_has_frame(True)
        self._text_view = Gtk.TextView()
        self._text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._text_view.set_top_margin(8)
        self._text_view.set_bottom_margin(8)
        self._text_view.set_left_margin(8)
        self._text_view.set_right_margin(8)
        scroll.set_child(self._text_view)
        body.append(scroll)

        self._count_label = Gtk.Label(label="0 valid URLs detected", xalign=0)
        self._count_label.add_css_class("caption")
        self._count_label.add_css_class("dim-label")
        body.append(self._count_label)

        self._text_view.get_buffer().connect("changed", self._on_text_changed)

    def _get_urls(self) -> list[str]:
        buf = self._text_view.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        return extract_urls_from_text(text)

    def _on_text_changed(self, _buf: Gtk.TextBuffer) -> None:
        urls = self._get_urls()
        self._count_label.set_text(f"{len(urls)} valid URL{'s' if len(urls) != 1 else ''} detected")
        self._add_btn.set_sensitive(len(urls) > 0)

    def _on_confirm(self, _btn: Gtk.Button) -> None:
        urls = self._get_urls()
        if urls:
            self._on_add(urls)
        self.close()


class PlaylistSelectionDialog(Adw.Dialog):
    """Lets the user pick which entries from a playlist or channel to enqueue."""

    def __init__(
        self,
        probe_result: ProbeResult,
        *,
        on_confirm: Callable[[list[ProbedEntry]], None],
    ) -> None:
        super().__init__()
        self.set_title(probe_result.playlist_title or "Select Playlist Items")
        self.set_content_width(620)
        self.set_content_height(520)

        self._entries = probe_result.entries
        self._on_confirm = on_confirm
        self._checks: list[tuple[Gtk.CheckButton, ProbedEntry, Gtk.ListBoxRow]] = []

        tv = Adw.ToolbarView()
        self.set_child(tv)

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel_btn)

        self._confirm_btn = Gtk.Button(label=f"Add ({len(self._entries)})")
        self._confirm_btn.add_css_class("suggested-action")
        self._confirm_btn.connect("clicked", self._on_submit)
        header.pack_end(self._confirm_btn)
        tv.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.set_margin_top(10)
        body.set_margin_bottom(10)
        body.set_margin_start(12)
        body.set_margin_end(12)
        tv.set_content(body)

        # Filter + Select All / None bar
        top_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._search = Gtk.SearchEntry()
        self._search.set_placeholder_text("Filter playlist entries...")
        self._search.set_hexpand(True)
        self._search.connect("search-changed", self._on_filter_changed)
        top_controls.append(self._search)

        sel_all = Gtk.Button(label="All")
        sel_all.connect("clicked", lambda _b: self._set_all(True))
        top_controls.append(sel_all)

        sel_none = Gtk.Button(label="None")
        sel_none.connect("clicked", lambda _b: self._set_all(False))
        top_controls.append(sel_none)
        body.append(top_controls)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_has_frame(True)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        listbox.add_css_class("boxed-list")
        scroll.set_child(listbox)
        body.append(scroll)

        for idx, entry in enumerate(self._entries, start=1):
            row = Gtk.ListBoxRow()
            row.set_activatable(False)
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hbox.set_margin_top(6)
            hbox.set_margin_bottom(6)
            hbox.set_margin_start(10)
            hbox.set_margin_end(10)

            chk = Gtk.CheckButton()
            chk.set_active(True)
            chk.connect("toggled", lambda _c: self._update_count())
            hbox.append(chk)

            num_lbl = Gtk.Label(label=f"{idx:02d}")
            num_lbl.add_css_class("dim-label")
            num_lbl.add_css_class("caption")
            hbox.append(num_lbl)

            title_lbl = Gtk.Label(label=entry.title or entry.url, xalign=0)
            title_lbl.set_hexpand(True)
            title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hbox.append(title_lbl)

            dur = format_duration(entry.duration)
            if dur:
                dur_lbl = Gtk.Label(label=dur)
                dur_lbl.add_css_class("dim-label")
                dur_lbl.add_css_class("caption")
                hbox.append(dur_lbl)

            row.set_child(hbox)
            listbox.append(row)
            self._checks.append((chk, entry, row))

    def _on_filter_changed(self, entry: Gtk.SearchEntry) -> None:
        q = entry.get_text().strip().lower()
        for _chk, item, row in self._checks:
            visible = not q or q in (item.title or "").lower() or q in (item.uploader or "").lower()
            row.set_visible(visible)

    def _set_all(self, active: bool) -> None:
        for chk, _entry, row in self._checks:
            if row.get_visible():
                chk.set_active(active)
        self._update_count()

    def _update_count(self) -> None:
        n = sum(1 for chk, _e, _r in self._checks if chk.get_active())
        self._confirm_btn.set_label(f"Add ({n})")
        self._confirm_btn.set_sensitive(n > 0)

    def _on_submit(self, _btn: Gtk.Button) -> None:
        chosen = [entry for chk, entry, _r in self._checks if chk.get_active()]
        if chosen:
            self._on_confirm(chosen)
        self.close()


class TagEditorDialog(Adw.Dialog):
    """Edit ID3/media metadata tags & cover art for a queue item (before or after download)."""

    def __init__(
        self,
        item: QueueItem,
        *,
        on_saved: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.set_title("Tag Editor")
        self.set_content_width(500)
        self.set_content_height(520)

        self._item = item
        self._on_saved = on_saved
        self._cover_path = item.tags.cover_path

        # Pre-populate tags from existing file (if downloaded) or item metadata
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

        tv = Adw.ToolbarView()
        self.set_child(tv)

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel_btn)

        self._save_btn = Gtk.Button(label="Save Tags")
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.connect("clicked", self._on_save)
        header.pack_end(self._save_btn)
        tv.add_top_bar(header)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        tv.set_content(scroll)

        page = Adw.PreferencesPage()
        scroll.set_child(page)

        group = Adw.PreferencesGroup(
            title="Media Metadata",
            description=(
                "Changes will be written directly to the downloaded file."
                if item.status == DownloadStatus.COMPLETED and item.filepath
                else "Tags will be embedded automatically when this item finishes downloading."
            ),
        )
        page.add(group)

        self._title_row = Adw.EntryRow(title="Title")
        self._title_row.set_text(initial.title)
        group.add(self._title_row)

        self._artist_row = Adw.EntryRow(title="Artist / Uploader")
        self._artist_row.set_text(initial.artist)
        group.add(self._artist_row)

        self._album_row = Adw.EntryRow(title="Album / Playlist")
        self._album_row.set_text(initial.album)
        group.add(self._album_row)

        self._track_row = Adw.EntryRow(title="Track Number")
        self._track_row.set_text(initial.track)
        group.add(self._track_row)

        self._year_row = Adw.EntryRow(title="Year")
        self._year_row.set_text(initial.year)
        group.add(self._year_row)

        self._genre_row = Adw.EntryRow(title="Genre")
        self._genre_row.set_text(initial.genre)
        group.add(self._genre_row)

        self._comment_row = Adw.EntryRow(title="Comment")
        self._comment_row.set_text(initial.comment)
        group.add(self._comment_row)

        cover_group = Adw.PreferencesGroup(title="Cover Art")
        page.add(cover_group)

        self._cover_row = Adw.ActionRow(
            title="Custom Cover Image",
            subtitle=os.path.basename(self._cover_path) if self._cover_path else "Using default video thumbnail",
        )
        pick_btn = Gtk.Button(label="Choose...")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_cover)
        self._cover_row.add_suffix(pick_btn)

        clear_btn = Gtk.Button.new_from_icon_name("edit-clear-symbolic")
        clear_btn.set_valign(Gtk.Align.CENTER)
        clear_btn.set_tooltip_text("Clear custom cover")
        clear_btn.connect("clicked", self._on_clear_cover)
        self._cover_row.add_suffix(clear_btn)
        cover_group.add(self._cover_row)

    def _on_pick_cover(self, _btn: Gtk.Button) -> None:
        dlg = Gtk.FileDialog(title="Choose Cover Image")
        img_filter = Gtk.FileFilter()
        img_filter.set_name("Images (JPG, PNG, WebP)")
        img_filter.add_mime_type("image/jpeg")
        img_filter.add_mime_type("image/png")
        img_filter.add_mime_type("image/webp")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(img_filter)
        dlg.set_filters(filters)

        def on_done(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = d.open_finish(res)
                if f and f.get_path():
                    self._cover_path = f.get_path()
                    self._cover_row.set_subtitle(os.path.basename(self._cover_path))
            except GLib.Error:
                pass

        dlg.open(self.get_root(), None, on_done)

    def _on_clear_cover(self, _btn: Gtk.Button) -> None:
        self._cover_path = ""
        self._cover_row.set_subtitle("Using default video thumbnail")

    def _on_save(self, _btn: Gtk.Button) -> None:
        tags = MediaTags(
            title=self._title_row.get_text().strip(),
            artist=self._artist_row.get_text().strip(),
            album=self._album_row.get_text().strip(),
            track=self._track_row.get_text().strip(),
            year=self._year_row.get_text().strip(),
            genre=self._genre_row.get_text().strip(),
            comment=self._comment_row.get_text().strip(),
            cover_path=self._cover_path,
        )
        self._item.tags = tags

        if self._item.status == DownloadStatus.COMPLETED and self._item.filepath and Path(self._item.filepath).exists():
            self._save_btn.set_sensitive(False)
            self._save_btn.set_label("Writing...")

            def worker() -> None:
                ok, err = write_tags(self._item.filepath, tags)
                GLib.idle_add(self._finish_write, ok, err)

            threading.Thread(target=worker, daemon=True).start()
        else:
            self._on_saved("Saved tag overrides for upcoming download.")
            self.close()

    def _finish_write(self, ok: bool, err: str) -> bool:
        if ok:
            self._on_saved("Tags written to file.")
        else:
            self._on_saved(f"Failed to write tags: {err[:100]}")
        self.close()
        return False
