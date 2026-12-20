"""Channel & Playlist Tracking dialog for MediaDownloader."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from mediadownloader.config import AppConfig
from mediadownloader.database import Database
from mediadownloader.downloader import ProbedEntry, check_tracked_source
from mediadownloader.models import AUDIO_FORMATS, TrackedSource, VIDEO_FORMATS
from mediadownloader.utils import is_valid_http_url, normalize_url


class TrackingDialog(Adw.Dialog):
    """Track YouTube channels & playlists and automatically catch new uploads."""

    def __init__(
        self,
        *,
        db: Database,
        config_getter: Callable[[], AppConfig],
        on_enqueue_entries: Callable[[TrackedSource, list[ProbedEntry]], None],
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.set_title("Channel & Playlist Tracking")
        self.set_content_width(680)
        self.set_content_height(540)

        self._db = db
        self._get_config = config_getter
        self._on_enqueue_entries = on_enqueue_entries
        self._on_toast = on_toast

        tv = Adw.ToolbarView()
        self.set_child(tv)

        header = Adw.HeaderBar()
        self._check_all_btn = Gtk.Button(label="Check All")
        self._check_all_btn.add_css_class("suggested-action")
        self._check_all_btn.connect("clicked", self._on_check_all)
        header.pack_start(self._check_all_btn)
        tv.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(12)
        body.set_margin_bottom(12)
        body.set_margin_start(14)
        body.set_margin_end(14)
        tv.set_content(body)

        # ── Add new tracked source bar ───────────────────────────────────
        add_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_card.add_css_class("card")
        add_card.set_margin_bottom(4)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        inner.set_margin_top(10)
        inner.set_margin_bottom(10)
        inner.set_margin_start(12)
        inner.set_margin_end(12)
        add_card.append(inner)

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._url_entry = Gtk.Entry()
        self._url_entry.set_placeholder_text("Channel or playlist URL (e.g. https://youtube.com/@channel/videos)")
        self._url_entry.set_hexpand(True)
        self._url_entry.connect("activate", self._on_add_clicked)
        row1.append(self._url_entry)

        self._add_btn = Gtk.Button(label="Track")
        self._add_btn.add_css_class("suggested-action")
        self._add_btn.connect("clicked", self._on_add_clicked)
        row1.append(self._add_btn)
        inner.append(row1)

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._type_dd = Gtk.DropDown.new_from_strings(["Video", "Audio Only"])
        self._type_dd.connect("notify::selected", self._on_type_changed)
        row2.append(self._type_dd)

        self._fmt_dd = Gtk.DropDown.new_from_strings([f.upper() for f in VIDEO_FORMATS])
        row2.append(self._fmt_dd)

        self._auto_chk = Gtk.CheckButton(label="Auto-download new uploads")
        self._auto_chk.set_active(True)
        row2.append(self._auto_chk)

        self._seed_chk = Gtk.CheckButton(label="Only future uploads")
        self._seed_chk.set_active(True)
        self._seed_chk.set_tooltip_text("Mark existing videos as already seen so only new future uploads get queued")
        row2.append(self._seed_chk)
        inner.append(row2)
        body.append(add_card)

        self._status_lbl = Gtk.Label(xalign=0)
        self._status_lbl.add_css_class("caption")
        self._status_lbl.add_css_class("dim-label")
        self._status_lbl.set_visible(False)
        body.append(self._status_lbl)

        # ── Tracked sources list ─────────────────────────────────────────
        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        body.append(self._stack)

        empty = Adw.StatusPage(
            icon_name="starred-symbolic",
            title="No Tracked Channels or Playlists",
            description="Add a YouTube channel or playlist above to automatically detect and download new uploads.",
        )
        self._stack.add_named(empty, "empty")

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self._listbox = Gtk.ListBox()
        self._listbox.add_css_class("boxed-list")
        self._listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(self._listbox)
        self._stack.add_named(scroll, "list")

        self._reload_list()

    def _on_type_changed(self, dd: Gtk.DropDown, _pspec) -> None:
        is_audio = dd.get_selected() == 1
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        self._fmt_dd.set_model(Gtk.StringList.new([f.upper() for f in fmts]))
        self._fmt_dd.set_selected(0)

    def _on_add_clicked(self, *_args) -> None:
        url = normalize_url(self._url_entry.get_text())
        if not is_valid_http_url(url):
            self._set_status("Please enter a valid http/https channel or playlist URL.")
            return

        is_audio = self._type_dd.get_selected() == 1
        fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
        fmt = fmts[self._fmt_dd.get_selected()]
        cfg = self._get_config()
        qual = cfg.audio_quality if is_audio else cfg.video_quality
        auto_dl = self._auto_chk.get_active()
        seed_only = self._seed_chk.get_active()

        src_id = self._db.add_tracked_source(
            url=url,
            title=url,
            media_type="audio" if is_audio else "video",
            output_format=fmt,
            quality=qual,
            auto_download=auto_dl,
        )
        self._url_entry.set_text("")
        self._reload_list()

        src = self._db.get_tracked_source(src_id)
        if src:
            self._check_source_async(src, seed_only=seed_only)

    def _on_check_all(self, _btn: Gtk.Button) -> None:
        sources = [s for s in self._db.list_tracked_sources() if s.enabled]
        if not sources:
            self._set_status("No enabled sources to check.")
            return
        self._check_all_btn.set_sensitive(False)
        self._set_status(f"Checking {len(sources)} tracked source(s)...")

        def worker() -> None:
            total_new = 0
            cfg = self._get_config()
            for src in sources:
                new_entries, _title, err = check_tracked_source(src, cfg, self._db, seed_only=False)
                if not err and new_entries:
                    total_new += len(new_entries)
                    GLib.idle_add(self._on_enqueue_entries, src, new_entries)
            GLib.idle_add(self._finish_check_all, total_new)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_check_all(self, total_new: int) -> bool:
        self._check_all_btn.set_sensitive(True)
        self._reload_list()
        msg = f"Found {total_new} new video(s) across tracked sources." if total_new else "All tracked sources are up to date."
        self._set_status(msg)
        self._on_toast(msg)
        return False

    def _check_source_async(self, src: TrackedSource, *, seed_only: bool = False) -> None:
        self._set_status(f"Checking {src.title}...")

        def worker() -> None:
            new_entries, resolved_title, err = check_tracked_source(
                src,
                self._get_config(),
                self._db,
                seed_only=seed_only,
            )
            GLib.idle_add(self._finish_single_check, src, resolved_title, new_entries, err, seed_only)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_single_check(
        self,
        src: TrackedSource,
        resolved_title: str,
        new_entries: list[ProbedEntry],
        err: str,
        seed_only: bool,
    ) -> bool:
        self._reload_list()
        if err:
            self._set_status(f"Check failed for {resolved_title}: {err[:100]}")
            return False
        if seed_only:
            self._set_status(f"Now tracking '{resolved_title}' — existing videos indexed.")
        elif new_entries:
            self._set_status(f"Found {len(new_entries)} new video(s) from '{resolved_title}'.")
            self._on_enqueue_entries(src, new_entries)
        else:
            self._set_status(f"No new uploads from '{resolved_title}'.")
        return False

    def _set_status(self, text: str) -> None:
        self._status_lbl.set_text(text)
        self._status_lbl.set_visible(bool(text))

    def _reload_list(self) -> None:
        while True:
            child = self._listbox.get_first_child()
            if child is None:
                break
            self._listbox.remove(child)

        sources = self._db.list_tracked_sources()
        if not sources:
            self._stack.set_visible_child_name("empty")
            return
        self._stack.set_visible_child_name("list")

        for src in sources:
            last = src.last_checked.replace("T", " ").replace("+00:00", " UTC") if src.last_checked else "Never checked"
            sub = f"{src.media_type.title()} · {src.output_format.upper()} · {src.seen_count} indexed · Last: {last}"
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(src.title or src.url)
            row.set_subtitle(sub)

            en_switch = Gtk.Switch()
            en_switch.set_valign(Gtk.Align.CENTER)
            en_switch.set_active(src.enabled)
            en_switch.set_tooltip_text("Enable or pause tracking")
            en_switch.connect("state-set", self._on_toggle_enabled, src.id)
            row.add_suffix(en_switch)

            check_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
            check_btn.add_css_class("flat")
            check_btn.set_valign(Gtk.Align.CENTER)
            check_btn.set_tooltip_text("Check for new uploads now")
            check_btn.connect("clicked", lambda _b, s=src: self._check_source_async(s, seed_only=False))
            row.add_suffix(check_btn)

            del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.set_tooltip_text("Stop tracking")
            del_btn.connect("clicked", lambda _b, sid=src.id: self._delete_source(sid))
            row.add_suffix(del_btn)

            self._listbox.append(row)

    def _on_toggle_enabled(self, _sw: Gtk.Switch, state: bool, source_id: int) -> bool:
        self._db.update_tracked_source(source_id, enabled=state)
        return False

    def _delete_source(self, source_id: int) -> None:
        self._db.delete_tracked_source(source_id)
        self._reload_list()
