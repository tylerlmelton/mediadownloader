"""Download History browser & exporter dialog for MediaDownloader."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from mediadownloader.database import Database
from mediadownloader.models import HistoryEntry
from mediadownloader.utils import format_bytes, format_duration, open_path, reveal_in_file_manager


class HistoryDialog(Adw.Dialog):
    """Search, filter, open, re-download, or export past downloads."""

    def __init__(
        self,
        *,
        db: Database,
        on_redownload: Callable[[str, str, str, str], None],
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.set_title("Download History")
        self.set_content_width(720)
        self.set_content_height(560)

        self._db = db
        self._on_redownload = on_redownload
        self._on_toast = on_toast

        tv = Adw.ToolbarView()
        self.set_child(tv)

        header = Adw.HeaderBar()

        export_btn = Gtk.Button(label="Export")
        export_btn.set_tooltip_text("Export download history to CSV, JSON, or TXT")
        export_btn.connect("clicked", self._on_export)
        header.pack_start(export_btn)

        clear_btn = Gtk.Button(label="Clear All")
        clear_btn.add_css_class("destructive-action")
        clear_btn.connect("clicked", self._on_clear_all)
        header.pack_end(clear_btn)
        tv.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_margin_top(10)
        body.set_margin_bottom(12)
        body.set_margin_start(14)
        body.set_margin_end(14)
        tv.set_content(body)

        # Search + media type filter
        filter_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._search = Gtk.SearchEntry()
        self._search.set_placeholder_text("Search title, uploader, URL, or format...")
        self._search.set_hexpand(True)
        self._search.connect("search-changed", lambda _e: self._reload())
        filter_bar.append(self._search)

        self._type_dd = Gtk.DropDown.new_from_strings(["All Media", "Video", "Audio"])
        self._type_dd.connect("notify::selected", lambda *_a: self._reload())
        filter_bar.append(self._type_dd)
        body.append(filter_bar)

        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        body.append(self._stack)

        empty = Adw.StatusPage(
            icon_name="document-open-recent-symbolic",
            title="No Matching History",
            description="Completed downloads will appear here automatically.",
        )
        self._stack.add_named(empty, "empty")

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self._listbox = Gtk.ListBox()
        self._listbox.add_css_class("boxed-list")
        self._listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(self._listbox)
        self._stack.add_named(scroll, "list")

        self._reload()

    def _reload(self) -> None:
        while True:
            child = self._listbox.get_first_child()
            if child is None:
                break
            self._listbox.remove(child)

        query = self._search.get_text()
        idx = self._type_dd.get_selected()
        mtype = "all" if idx == 0 else ("video" if idx == 1 else "audio")
        entries = self._db.list_history(search=query, media_type=mtype)

        if not entries:
            self._stack.set_visible_child_name("empty")
            return
        self._stack.set_visible_child_name("list")

        for entry in entries:
            self._listbox.append(self._build_row(entry))

    def _build_row(self, entry: HistoryEntry) -> Adw.ActionRow:
        date_txt = entry.downloaded_at.replace("T", " ").replace("+00:00", "")
        parts = [entry.output_format.upper()]
        if entry.uploader:
            parts.append(entry.uploader)
        if entry.filesize:
            parts.append(format_bytes(entry.filesize))
        if entry.duration:
            parts.append(format_duration(entry.duration))
        parts.append(date_txt)

        row = Adw.ActionRow()
        row.set_use_markup(False)
        row.set_title(entry.title or entry.url)
        row.set_subtitle(" · ".join(parts))
        row.set_title_lines(1)
        row.set_subtitle_lines(1)

        exists = bool(entry.filepath and os.path.exists(entry.filepath))

        if exists:
            play_btn = Gtk.Button.new_from_icon_name("media-playback-start-symbolic")
            play_btn.add_css_class("flat")
            play_btn.set_valign(Gtk.Align.CENTER)
            play_btn.set_tooltip_text("Open / Play File")
            play_btn.connect("clicked", lambda _b, p=entry.filepath: open_path(p))
            row.add_suffix(play_btn)

            folder_btn = Gtk.Button.new_from_icon_name("folder-open-symbolic")
            folder_btn.add_css_class("flat")
            folder_btn.set_valign(Gtk.Align.CENTER)
            folder_btn.set_tooltip_text("Show in Folder")
            folder_btn.connect("clicked", lambda _b, p=entry.filepath: reveal_in_file_manager(p))
            row.add_suffix(folder_btn)

        redl_btn = Gtk.Button.new_from_icon_name("folder-download-symbolic")
        redl_btn.add_css_class("flat")
        redl_btn.set_valign(Gtk.Align.CENTER)
        redl_btn.set_tooltip_text("Re-download")
        redl_btn.connect(
            "clicked",
            lambda _b, e=entry: self._trigger_redownload(e),
        )
        row.add_suffix(redl_btn)

        copy_btn = Gtk.Button.new_from_icon_name("edit-copy-symbolic")
        copy_btn.add_css_class("flat")
        copy_btn.set_valign(Gtk.Align.CENTER)
        copy_btn.set_tooltip_text("Copy URL")
        copy_btn.connect("clicked", lambda _b, u=entry.url: self._copy_url(u))
        row.add_suffix(copy_btn)

        del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.set_valign(Gtk.Align.CENTER)
        del_btn.set_tooltip_text("Delete from History")
        del_btn.connect("clicked", lambda _b, eid=entry.id: self._delete_entry(eid))
        row.add_suffix(del_btn)

        return row

    def _trigger_redownload(self, entry: HistoryEntry) -> None:
        self._on_redownload(entry.url, entry.media_type, entry.output_format, entry.quality)
        self._on_toast(f"Queued '{entry.title[:40]}' for re-download.")
        self.close()

    def _copy_url(self, url: str) -> None:
        Gdk.Display.get_default().get_clipboard().set(url)
        self._on_toast("Copied URL to clipboard.")

    def _delete_entry(self, entry_id: int) -> None:
        self._db.delete_history(entry_id)
        self._reload()

    def _on_clear_all(self, _btn: Gtk.Button) -> None:
        alert = Adw.AlertDialog(
            heading="Clear Download History?",
            body="This removes all records from MediaDownloader's history database. Your downloaded media files on disk will not be deleted.",
        )
        alert.add_response("cancel", "Cancel")
        alert.add_response("clear", "Clear History")
        alert.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        alert.set_default_response("cancel")
        alert.set_close_response("cancel")

        def on_resp(_dlg: Adw.AlertDialog, resp: str) -> None:
            if resp == "clear":
                self._db.clear_history()
                self._reload()
                self._on_toast("Download history cleared.")

        alert.connect("response", on_resp)
        alert.present(self)

    def _on_export(self, _btn: Gtk.Button) -> None:
        dlg = Gtk.FileDialog(title="Export Download History")
        dlg.set_initial_name("mediadownloader-history.csv")

        def on_done(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = d.save_finish(res)
                if f and f.get_path():
                    p = Path(f.get_path())
                    ext = p.suffix.lower().lstrip(".")
                    fmt = ext if ext in ("csv", "json", "txt") else "csv"
                    count = self._db.export_history(p, fmt=fmt)
                    self._on_toast(f"Exported {count} history record(s) to {p.name}.")
            except GLib.Error:
                pass

        dlg.save(self.get_root(), None, on_done)
