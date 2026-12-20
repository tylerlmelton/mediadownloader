"""Main window for MediaDownloader."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from mediadownloader import APP_ID, APP_NAME, DESCRIPTION, HOMEPAGE, VERSION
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
from mediadownloader.ui.dialogs import (
    AddMultipleUrlsDialog,
    PlaylistSelectionDialog,
    TagEditorDialog,
)
from mediadownloader.ui.history_dialog import HistoryDialog
from mediadownloader.ui.preferences_dialog import PreferencesDialog
from mediadownloader.ui.queue_row import QueueRow
from mediadownloader.ui.tracking_dialog import TrackingDialog
from mediadownloader.ui.tray import TrayIndicator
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


class MainWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        application: Adw.Application,
        config_manager: ConfigManager,
        db: Database,
    ) -> None:
        super().__init__(application=application)
        self._app = application
        self._cfg_mgr = config_manager
        self._db = db
        self._syncing_controls = False

        self.set_title(APP_NAME)
        self.set_default_size(self.config.window_width, self.config.window_height)
        self.set_size_request(760, 520)

        self._rows: dict[str, QueueRow] = {}
        self._last_clipboard_text: str = ""
        self._clipboard_timer_id: int = 0
        self._tracking_timer_id: int = 0
        self._speed_timer_id: int = 0
        self._quitting: bool = False
        self._tray: Optional[TrayIndicator] = None

        self._manager = DownloadManager(
            config_getter=lambda: self.config,
            db=self._db,
            on_item_updated=self._on_manager_item_updated,
            on_queue_idle=self._on_manager_queue_idle,
        )

        self._build_ui()
        self._setup_shortcuts()
        self._setup_drag_and_drop()
        self._sync_toolbar_from_config()
        self._restore_saved_queue()
        self._init_tray()
        self._start_timers()

        self.connect("close-request", self._on_close_request)
        self.connect("notify::visible", lambda *_: self._refresh_tray(refresh_menu=True))

    @property
    def config(self):
        return self._cfg_mgr.config

    # ── UI Construction ──────────────────────────────────────────────────

    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)

        # ── Header Bar ───────────────────────────────────────────────────
        header = Adw.HeaderBar()
        toolbar_view.add_top_bar(header)

        # Left buttons
        paste_btn = Gtk.Button()
        paste_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        paste_box.append(Gtk.Image.new_from_icon_name("edit-paste-symbolic"))
        paste_box.append(Gtk.Label(label="Paste Link"))
        paste_btn.set_child(paste_box)
        paste_btn.add_css_class("suggested-action")
        paste_btn.set_tooltip_text("Paste video, audio, or playlist URL from clipboard (Ctrl+V)")
        paste_btn.connect("clicked", lambda _b: self.paste_from_clipboard())
        header.pack_start(paste_btn)

        add_multi_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add_multi_btn.set_tooltip_text("Add Multiple URLs (Ctrl+N)")
        add_multi_btn.connect("clicked", lambda _b: self.open_add_multiple_dialog())
        header.pack_start(add_multi_btn)

        self._clip_toggle = Gtk.ToggleButton()
        self._clip_toggle.set_icon_name("edit-find-replace-symbolic")
        self._clip_toggle.set_tooltip_text("Auto-add media links copied to clipboard")
        self._clip_toggle.set_active(self.config.clipboard_monitor)
        self._clip_toggle.connect("toggled", self._on_clipboard_toggle)
        header.pack_start(self._clip_toggle)

        # Right buttons
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu_btn.set_tooltip_text("Main Menu")
        menu = Gio.Menu()
        menu.append("Preferences", "win.preferences")
        menu.append("Clear Completed", "win.clear-completed")
        menu.append("Clear All Queue Items", "win.clear-all")
        menu.append("About MediaDownloader", "win.about")
        menu.append("Quit MediaDownloader", "win.quit")
        menu_btn.set_menu_model(menu)
        header.pack_end(menu_btn)

        self._speed_limit_btn = Gtk.ToggleButton()
        self._speed_limit_btn.set_icon_name("speedometer-symbolic")
        if not Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).has_icon("speedometer-symbolic"):
            self._speed_limit_btn.set_icon_name("network-transmit-receive-symbolic")
        self._speed_limit_btn.set_tooltip_text("Toggle Download Speed Limit")
        self._speed_limit_btn.set_active(self.config.speed_limit_enabled)
        self._speed_limit_btn.connect("toggled", self._on_speed_limit_toggled)
        header.pack_end(self._speed_limit_btn)

        history_btn = Gtk.Button.new_from_icon_name("document-open-recent-symbolic")
        history_btn.set_tooltip_text("Download History (Ctrl+H)")
        history_btn.connect("clicked", lambda _b: self.open_history_dialog())
        header.pack_end(history_btn)

        tracking_btn = Gtk.Button.new_from_icon_name("starred-symbolic")
        tracking_btn.set_tooltip_text("Channel & Playlist Tracking (Ctrl+T)")
        tracking_btn.connect("clicked", lambda _b: self.open_tracking_dialog())
        header.pack_end(tracking_btn)

        # ── MediaHuman-style Format & Queue Action Bar ───────────────────
        fmt_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        fmt_bar.add_css_class("format-toolbar")
        toolbar_view.add_top_bar(fmt_bar)

        # Video / Audio segmented buttons
        mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_box.add_css_class("linked")
        self._video_mode_btn = Gtk.ToggleButton()
        vb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        vb.append(Gtk.Image.new_from_icon_name("video-x-generic-symbolic"))
        vb.append(Gtk.Label(label="Video"))
        self._video_mode_btn.set_child(vb)

        self._audio_mode_btn = Gtk.ToggleButton()
        ab = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        ab.append(Gtk.Image.new_from_icon_name("audio-x-generic-symbolic"))
        ab.append(Gtk.Label(label="Audio Only"))
        self._audio_mode_btn.set_child(ab)
        self._audio_mode_btn.set_group(self._video_mode_btn)

        mode_box.append(self._video_mode_btn)
        mode_box.append(self._audio_mode_btn)
        fmt_bar.append(mode_box)

        self._video_mode_btn.connect("toggled", self._on_video_btn_toggled)
        self._audio_mode_btn.connect("toggled", self._on_audio_btn_toggled)

        # Format & Quality dropdowns
        self._format_dd = Gtk.DropDown()
        self._format_dd.set_tooltip_text("Output format")
        self._format_dd.connect("notify::selected", self._on_format_selected)
        fmt_bar.append(self._format_dd)

        self._quality_dd = Gtk.DropDown()
        self._quality_dd.set_tooltip_text("Target video resolution or audio bitrate")
        self._quality_dd.connect("notify::selected", self._on_quality_selected)
        fmt_bar.append(self._quality_dd)

        # Output folder quick picker + open folder button
        folder_group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        folder_group.add_css_class("linked")
        self._folder_btn = Gtk.Button()
        fb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fb.append(Gtk.Image.new_from_icon_name("folder-symbolic"))
        self._folder_label = Gtk.Label()
        self._folder_label.set_max_width_chars(18)
        fb.append(self._folder_label)
        self._folder_btn.set_child(fb)
        self._folder_btn.connect("clicked", self._on_pick_output_folder)
        folder_group.append(self._folder_btn)

        open_dir_btn = Gtk.Button.new_from_icon_name("folder-open-symbolic")
        open_dir_btn.set_tooltip_text("Open output folder")
        open_dir_btn.connect("clicked", self._on_open_output_folder)
        folder_group.append(open_dir_btn)
        fmt_bar.append(folder_group)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        fmt_bar.append(spacer)

        # Queue batch controls
        self._start_all_btn = Gtk.Button()
        sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        sb.append(Gtk.Image.new_from_icon_name("media-playback-start-symbolic"))
        sb.append(Gtk.Label(label="Start All"))
        self._start_all_btn.set_child(sb)
        self._start_all_btn.add_css_class("suggested-action")
        self._start_all_btn.connect("clicked", lambda _b: self._manager.start_all())
        fmt_bar.append(self._start_all_btn)

        self._pause_all_btn = Gtk.Button.new_from_icon_name("media-playback-pause-symbolic")
        self._pause_all_btn.set_tooltip_text("Pause All Downloads")
        self._pause_all_btn.connect("clicked", lambda _b: self._manager.pause_all())
        fmt_bar.append(self._pause_all_btn)

        self._clear_done_btn = Gtk.Button.new_from_icon_name("edit-clear-all-symbolic")
        self._clear_done_btn.set_tooltip_text("Clear Completed Downloads")
        self._clear_done_btn.connect("clicked", lambda _b: self.clear_completed())
        fmt_bar.append(self._clear_done_btn)

        # ── Main Queue / Empty State Stack ───────────────────────────────
        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        toolbar_view.set_content(self._content_stack)

        # Empty state
        empty = Adw.StatusPage()
        empty.set_icon_name("folder-download-symbolic")
        empty.set_title("Ready to Download")
        empty.set_description(
            "Paste a link (Ctrl+V), drop URLs onto this window, or enable Clipboard Monitor.\n"
            "Supports YouTube, playlists, channels, Vimeo, SoundCloud, Bandcamp, Twitch, and 1,000+ sites."
        )
        empty_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        empty_actions.set_halign(Gtk.Align.CENTER)

        empty_paste = Gtk.Button(label="Paste Link from Clipboard")
        empty_paste.add_css_class("pill")
        empty_paste.add_css_class("suggested-action")
        empty_paste.connect("clicked", lambda _b: self.paste_from_clipboard())
        empty_actions.append(empty_paste)

        empty_multi = Gtk.Button(label="Add Multiple URLs")
        empty_multi.add_css_class("pill")
        empty_multi.connect("clicked", lambda _b: self.open_add_multiple_dialog())
        empty_actions.append(empty_multi)

        empty.set_child(empty_actions)
        self._content_stack.add_named(empty, "empty")

        # Queue list
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self._queue_list = Gtk.ListBox()
        self._queue_list.add_css_class("queue-list")
        self._queue_list.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(self._queue_list)
        self._content_stack.add_named(scroll, "queue")

        # ── Bottom Status Bar ────────────────────────────────────────────
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        status_bar.add_css_class("status-bar")
        toolbar_view.add_bottom_bar(status_bar)

        self._status_summary = Gtk.Label(label="0 items", xalign=0)
        self._status_summary.add_css_class("dim-label")
        status_bar.append(self._status_summary)

        self._speed_label = Gtk.Label(label="", xalign=0)
        self._speed_label.add_css_class("accent")
        status_bar.append(self._speed_label)

        self._limit_pill = Gtk.Label()
        self._limit_pill.add_css_class("dup-pill")
        self._limit_pill.set_visible(False)
        status_bar.append(self._limit_pill)

        bottom_spacer = Gtk.Box()
        bottom_spacer.set_hexpand(True)
        status_bar.append(bottom_spacer)

        # Auto-download switch
        auto_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        auto_lbl = Gtk.Label(label="Auto-download")
        auto_lbl.add_css_class("dim-label")
        self._auto_dl_switch = Gtk.Switch()
        self._auto_dl_switch.set_valign(Gtk.Align.CENTER)
        self._auto_dl_switch.set_active(self.config.auto_download)
        self._auto_dl_switch.connect("state-set", self._on_auto_dl_toggled)
        auto_box.append(auto_lbl)
        auto_box.append(self._auto_dl_switch)
        status_bar.append(auto_box)

        # On-complete action selector
        done_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        done_lbl = Gtk.Label(label="When done:")
        done_lbl.add_css_class("dim-label")
        self._complete_dd = Gtk.DropDown.new_from_strings([lbl for _, lbl in COMPLETE_ACTIONS])
        keys = [k for k, _ in COMPLETE_ACTIONS]
        self._complete_dd.set_selected(keys.index(self.config.on_complete_action) if self.config.on_complete_action in keys else 1)
        self._complete_dd.connect("notify::selected", self._on_complete_action_changed)
        done_box.append(done_lbl)
        done_box.append(self._complete_dd)
        status_bar.append(done_box)

    def _setup_shortcuts(self) -> None:
        actions = [
            ("preferences", lambda *_: self.open_preferences_dialog()),
            ("history", lambda *_: self.open_history_dialog()),
            ("tracking", lambda *_: self.open_tracking_dialog()),
            ("paste", lambda *_: self.paste_from_clipboard()),
            ("add-multiple", lambda *_: self.open_add_multiple_dialog()),
            ("clear-completed", lambda *_: self.clear_completed()),
            ("clear-all", lambda *_: self.clear_all()),
            ("about", lambda *_: self.open_about_dialog()),
            ("quit", lambda *_: self.quit_application()),
        ]
        for name, cb in actions:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

        self._app.set_accels_for_action("win.paste", ["<Control>v"])
        self._app.set_accels_for_action("win.add-multiple", ["<Control>n"])
        self._app.set_accels_for_action("win.preferences", ["<Control>comma"])
        self._app.set_accels_for_action("win.history", ["<Control>h"])
        self._app.set_accels_for_action("win.tracking", ["<Control>t"])
        self._app.set_accels_for_action("win.quit", ["<Control>q"])

    def _setup_drag_and_drop(self) -> None:
        drop_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.COPY)
        drop_target.connect("enter", self._on_drop_enter)
        drop_target.connect("leave", self._on_drop_leave)
        drop_target.connect("drop", self._on_drop_value)
        self._toast_overlay.add_controller(drop_target)

    def _on_drop_enter(self, *_args):
        self._toast_overlay.add_css_class("drop-highlight")
        return Gdk.DragAction.COPY

    def _on_drop_leave(self, *_args):
        self._toast_overlay.remove_css_class("drop-highlight")

    def _on_drop_value(self, _target, value, _x, _y) -> bool:
        self._toast_overlay.remove_css_class("drop-highlight")
        if isinstance(value, str):
            urls = extract_urls_from_text(value)
            if urls:
                self.add_urls(urls)
                return True
        return False

    # ── Toolbar & Config Sync ────────────────────────────────────────────

    def _sync_toolbar_from_config(self) -> None:
        self._syncing_controls = True
        try:
            is_audio = self.config.media_type == "audio"
            if is_audio:
                self._audio_mode_btn.set_active(True)
            else:
                self._video_mode_btn.set_active(True)

            fmts = AUDIO_FORMATS if is_audio else VIDEO_FORMATS
            quals = AUDIO_QUALITIES if is_audio else VIDEO_QUALITIES
            self._format_dd.set_model(Gtk.StringList.new([f.upper() for f in fmts]))
            self._quality_dd.set_model(Gtk.StringList.new([lbl for _, lbl in quals]))

            cur_fmt = self.config.current_format()
            cur_qual = self.config.current_quality()
            self._format_dd.set_selected(fmts.index(cur_fmt) if cur_fmt in fmts else 0)
            q_keys = [k for k, _ in quals]
            self._quality_dd.set_selected(q_keys.index(cur_qual) if cur_qual in q_keys else 0)

            out_dir = self.config.current_output_dir()
            self._folder_label.set_text(os.path.basename(out_dir.rstrip("/")) or out_dir)
            self._folder_btn.set_tooltip_text(f"Output folder: {out_dir}\nClick to change")

            self._auto_dl_switch.set_active(self.config.auto_download)
            self._clip_toggle.set_active(self.config.clipboard_monitor)
            self._update_toggle_styles()
            self._update_status_bar()
        finally:
            self._syncing_controls = False

    def _update_toggle_styles(self) -> None:
        if self.config.clipboard_monitor:
            self._clip_toggle.add_css_class("clipboard-active")
        else:
            self._clip_toggle.remove_css_class("clipboard-active")

        if self.config.speed_limit_enabled:
            self._speed_limit_btn.add_css_class("speed-limit-active")
            self._limit_pill.set_text(f"Limit: {self.config.speed_limit_kbps} KB/s")
            self._limit_pill.set_visible(True)
        else:
            self._speed_limit_btn.remove_css_class("speed-limit-active")
            self._limit_pill.set_visible(False)

    def _on_video_btn_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._syncing_controls or not btn.get_active():
            return
        self._apply_media_mode("video")

    def _on_audio_btn_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._syncing_controls or not btn.get_active():
            return
        self._apply_media_mode("audio")

    def _apply_media_mode(self, mode: str) -> None:
        self.config.media_type = mode
        self._cfg_mgr.save()
        self._sync_toolbar_from_config()
        self._apply_toolbar_defaults_to_pending_items()

    def _apply_toolbar_defaults_to_pending_items(self) -> None:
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
                row = self._rows.get(item.item_id)
                if row is not None:
                    row.refresh()
                changed = True
        if changed:
            self._persist_queue_now()

    def _on_format_selected(self, dd: Gtk.DropDown, _pspec) -> None:
        if self._syncing_controls:
            return
        idx = dd.get_selected()
        if self.config.media_type == "audio":
            if 0 <= idx < len(AUDIO_FORMATS):
                self.config.audio_format = AUDIO_FORMATS[idx]
        else:
            if 0 <= idx < len(VIDEO_FORMATS):
                self.config.video_format = VIDEO_FORMATS[idx]
        self._cfg_mgr.save()
        self._apply_toolbar_defaults_to_pending_items()

    def _on_quality_selected(self, dd: Gtk.DropDown, _pspec) -> None:
        if self._syncing_controls:
            return
        idx = dd.get_selected()
        if self.config.media_type == "audio":
            if 0 <= idx < len(AUDIO_QUALITIES):
                self.config.audio_quality = AUDIO_QUALITIES[idx][0]
        else:
            if 0 <= idx < len(VIDEO_QUALITIES):
                self.config.video_quality = VIDEO_QUALITIES[idx][0]
        self._cfg_mgr.save()
        self._apply_toolbar_defaults_to_pending_items()

    def _on_clipboard_toggle(self, btn: Gtk.ToggleButton) -> None:
        if self._syncing_controls:
            return
        self.config.clipboard_monitor = btn.get_active()
        self._cfg_mgr.save()
        self._update_toggle_styles()
        self._refresh_tray(refresh_menu=True)
        self.show_toast(
            "Clipboard monitor enabled" if self.config.clipboard_monitor else "Clipboard monitor disabled"
        )

    def _on_speed_limit_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._syncing_controls:
            return
        self.config.speed_limit_enabled = btn.get_active()
        self._cfg_mgr.save()
        self._update_toggle_styles()
        self._refresh_tray(refresh_menu=True)
        if self.config.speed_limit_enabled:
            self.show_toast(f"Speed limit enabled ({self.config.speed_limit_kbps} KB/s)")
        else:
            self.show_toast("Speed limit disabled")

    def _on_auto_dl_toggled(self, _sw: Gtk.Switch, state: bool) -> bool:
        if self._syncing_controls:
            return False
        self.config.auto_download = state
        self._cfg_mgr.save()
        return False

    def _on_complete_action_changed(self, dd: Gtk.DropDown, _pspec) -> None:
        if self._syncing_controls:
            return
        idx = dd.get_selected()
        if 0 <= idx < len(COMPLETE_ACTIONS):
            self.config.on_complete_action = COMPLETE_ACTIONS[idx][0]
            self._cfg_mgr.save()

    def _on_pick_output_folder(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Choose Output Folder")
        cur_dir = Path(self.config.current_output_dir())
        if cur_dir.exists():
            dialog.set_initial_folder(Gio.File.new_for_path(str(cur_dir)))

        def on_done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                folder = dlg.select_folder_finish(res)
                if folder and folder.get_path():
                    path = folder.get_path()
                    if self.config.media_type == "audio":
                        self.config.audio_output_dir = path
                    else:
                        self.config.video_output_dir = path
                    self._cfg_mgr.save()
                    self._sync_toolbar_from_config()
            except GLib.Error:
                pass

        dialog.select_folder(self, None, on_done)

    def _on_open_output_folder(self, _btn: Gtk.Button) -> None:
        out_dir = Path(self.config.current_output_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        open_path(str(out_dir))

    # ── Adding & Probing URLs ────────────────────────────────────────────

    def paste_from_clipboard(self) -> None:
        clipboard = Gdk.Display.get_default().get_clipboard()

        def on_read(cb: Gdk.Clipboard, res: Gio.AsyncResult) -> None:
            try:
                text = cb.read_text_finish(res) or ""
            except GLib.Error:
                self.show_toast("Clipboard has no text.")
                return
            urls = extract_urls_from_text(text)
            if not urls:
                self.show_toast("No valid URL found in clipboard.")
                return
            self._last_clipboard_text = text
            self.add_urls(urls)

        clipboard.read_text_async(None, on_read)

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
            # Avoid duplicate active entries with same URL & format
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
            GLib.idle_add(self._apply_single_probe, placeholder, first, thumb_local, auto_start)
        else:
            GLib.idle_add(self._apply_probe_result, placeholder, res, auto_start)

    def _apply_single_probe(
        self,
        item: QueueItem,
        entry: ProbedEntry,
        thumb_local: str,
        auto_start: bool,
    ) -> bool:
        if item.item_id not in self._rows:
            return False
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

        self._rows[item.item_id].refresh()
        self._update_status_bar()
        self._persist_queue_now()

        if auto_start and not (item.is_duplicate and self.config.skip_duplicates):
            self._manager.start_item(item.item_id)
        return False

    def _apply_probe_result(
        self,
        placeholder: QueueItem,
        res: ProbeResult,
        auto_start: bool,
    ) -> bool:
        if placeholder.item_id not in self._rows:
            return False

        if res.error:
            placeholder.status = DownloadStatus.ERROR
            placeholder.error_message = res.error
            placeholder.status_detail = f"Metadata error: {res.error[:100]}"
            self._rows[placeholder.item_id].refresh()
            self._update_status_bar()
            return False

        if res.is_playlist and len(res.entries) > 1:
            # Remove the temporary placeholder row and show playlist picker
            m_type = placeholder.media_type
            fmt = placeholder.output_format
            qual = placeholder.quality
            out_dir = placeholder.output_dir
            self._remove_item_ui(placeholder)

            def on_selected(chosen: list[ProbedEntry]) -> None:
                self._enqueue_probed_entries(
                    chosen,
                    media_type=m_type,
                    output_format=fmt,
                    quality=qual,
                    output_dir=out_dir,
                    auto_start=auto_start,
                )

            dlg = PlaylistSelectionDialog(res, on_confirm=on_selected)
            dlg.present(self)
            return False

        return False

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
                threading.Thread(
                    target=self._fetch_thumb_async,
                    args=(item,),
                    daemon=True,
                ).start()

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
            GLib.idle_add(self._refresh_row_by_id, item.item_id)

    # ── Queue Row Management ─────────────────────────────────────────────

    def _insert_queue_item(self, item: QueueItem) -> None:
        self._manager.register_item(item)
        row = QueueRow(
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
        self._rows[item.item_id] = row
        self._queue_list.append(row)
        self._update_empty_state()
        self._update_status_bar()
        self._refresh_tray(refresh_menu=True)

    def _remove_item_ui(self, item: QueueItem) -> None:
        self._manager.remove_item(item.item_id)
        row = self._rows.pop(item.item_id, None)
        if row is not None:
            self._queue_list.remove(row)
        self._update_empty_state()
        self._update_status_bar()
        self._refresh_tray(refresh_menu=True)
        self._persist_queue_now()

    def clear_completed(self) -> None:
        done = [it for it in self._manager.get_items() if it.status == DownloadStatus.COMPLETED]
        for it in done:
            self._remove_item_ui(it)
        if done:
            self.show_toast(f"Cleared {len(done)} completed item(s).")

    def clear_all(self) -> None:
        items = list(self._manager.get_items())
        for it in items:
            self._remove_item_ui(it)
        if items:
            self.show_toast("Cleared download queue.")

    def _update_empty_state(self) -> None:
        self._content_stack.set_visible_child_name("queue" if self._rows else "empty")

    def _refresh_row_by_id(self, item_id: str) -> bool:
        row = self._rows.get(item_id)
        if row is not None:
            row.refresh()
        self._update_status_bar()
        return False

    # ── Manager Callbacks ────────────────────────────────────────────────

    def _on_manager_item_updated(self, item: QueueItem) -> None:
        GLib.idle_add(self._refresh_row_by_id, item.item_id)

    def _on_manager_queue_idle(self, completed: int, failed: int) -> None:
        GLib.idle_add(self._handle_queue_idle, completed, failed)

    def _handle_queue_idle(self, completed: int, failed: int) -> bool:
        self._persist_queue_now()
        self._update_status_bar()
        if completed == 0 and failed == 0:
            return False

        msg = f"Finished {completed} download(s)"
        if failed:
            msg += f" ({failed} failed)"
        self.show_toast(msg)

        if self.config.sound_on_complete and completed > 0:
            play_completion_sound()

        if self.config.desktop_notifications:
            notif = Gio.Notification.new(f"{APP_NAME} — Downloads Complete")
            notif.set_body(msg)
            try:
                self._app.send_notification("queue-complete", notif)
            except Exception:
                pass

        action = self.config.on_complete_action
        if action == "quit" and failed == 0:
            GLib.timeout_add_seconds(2, self.quit_application)
        elif action in ("suspend", "shutdown") and failed == 0:
            run_system_complete_action(action)

        return False

    # ── Item Actions ─────────────────────────────────────────────────────

    def _on_open_item_file(self, item: QueueItem) -> None:
        if not item.filepath or not open_path(item.filepath):
            self.show_toast("Could not open file — it may have been moved or deleted.")

    def _on_reveal_item_folder(self, item: QueueItem) -> None:
        target = item.filepath or item.output_dir or self.config.output_dir_for(item.media_type.value)
        if not reveal_in_file_manager(target):
            self.show_toast("Could not open containing folder.")

    def _on_edit_item_tags(self, item: QueueItem) -> None:
        def on_saved(msg: str) -> None:
            self._persist_queue_now()
            self.show_toast(msg)

        dlg = TagEditorDialog(item, on_saved=on_saved)
        dlg.present(self)

    def _on_copy_item_url(self, item: QueueItem) -> None:
        clipboard = Gdk.Display.get_default().get_clipboard()
        clipboard.set(item.url)
        self._last_clipboard_text = item.url
        self.show_toast("Copied URL to clipboard.")

    # ── Dialogs ──────────────────────────────────────────────────────────

    def open_add_multiple_dialog(self) -> None:
        dlg = AddMultipleUrlsDialog(on_add=lambda urls: self.add_urls(urls))
        dlg.present(self)

    def open_history_dialog(self) -> None:
        dlg = HistoryDialog(
            db=self._db,
            on_redownload=lambda url, mtype, fmt, qual: self.add_urls(
                [url],
                media_type=MediaType(mtype) if mtype in ("video", "audio") else None,
                output_format=fmt or None,
                quality=qual or None,
                force_auto_start=True,
            ),
            on_toast=self.show_toast,
        )
        dlg.present(self)

    def open_tracking_dialog(self) -> None:
        dlg = TrackingDialog(
            db=self._db,
            config_getter=lambda: self.config,
            on_enqueue_entries=self._on_tracked_entries_found,
            on_toast=self.show_toast,
        )
        dlg.present(self)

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
        dlg = PreferencesDialog(
            config_manager=self._cfg_mgr,
            on_changed=self._on_preferences_changed,
        )
        dlg.present(self)

    def _on_preferences_changed(self) -> None:
        self._sync_toolbar_from_config()
        self._restart_tracking_timer()
        self._sync_tray_enabled()
        self._refresh_tray(refresh_menu=True)

    def open_about_dialog(self) -> None:
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name="Tyler Melton",
            comments=DESCRIPTION,
            website=HOMEPAGE,
            license_type=Gtk.License.MIT_X11,
        )
        about.present(self)

    # ── Timers (Clipboard Monitor, Live Speed, Channel Tracking) ─────────

    def _start_timers(self) -> None:
        self._clipboard_timer_id = GLib.timeout_add(1200, self._poll_clipboard)
        self._speed_timer_id = GLib.timeout_add(700, self._tick_status_bar)
        self._restart_tracking_timer()

    def _restart_tracking_timer(self) -> None:
        if self._tracking_timer_id:
            GLib.source_remove(self._tracking_timer_id)
            self._tracking_timer_id = 0
        if self.config.tracking_auto_check:
            interval_sec = max(5, int(self.config.tracking_interval_minutes)) * 60
            self._tracking_timer_id = GLib.timeout_add_seconds(interval_sec, self._background_tracking_check)

    def _poll_clipboard(self) -> bool:
        if not self.config.clipboard_monitor:
            return True
        clipboard = Gdk.Display.get_default().get_clipboard()

        def on_read(cb: Gdk.Clipboard, res: Gio.AsyncResult) -> None:
            try:
                text = cb.read_text_finish(res) or ""
            except GLib.Error:
                return
            if not text or text == self._last_clipboard_text:
                return
            self._last_clipboard_text = text
            urls = [u for u in extract_urls_from_text(text) if is_known_media_url(u)]
            if urls:
                self.show_toast(f"Captured {len(urls)} media link(s) from clipboard.")
                self.add_urls(urls)

        clipboard.read_text_async(None, on_read)
        return True

    def _background_tracking_check(self) -> bool:
        if not self.config.tracking_auto_check:
            return True

        def worker() -> None:
            sources = [s for s in self._db.list_tracked_sources() if s.enabled]
            for src in sources:
                new_entries, _title, err = check_tracked_source(src, self.config, self._db)
                if not err and new_entries:
                    GLib.idle_add(self._on_tracked_entries_found, src, new_entries)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _tick_status_bar(self) -> bool:
        self._update_status_bar()
        return True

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
        self._status_summary.set_text(" · ".join(parts))

        spd = self._manager.total_speed_bps()
        if spd > 0:
            self._speed_label.set_text(f"↓ {format_speed(spd)}")
            self._speed_label.set_visible(True)
        else:
            self._speed_label.set_visible(False)

        tooltip = " · ".join(parts)
        if spd > 0:
            tooltip += f" · ↓ {format_speed(spd)}"
        self._refresh_tray(tooltip_body=tooltip, refresh_menu=False)

    # ── System Tray Indicator ────────────────────────────────────────────

    def _init_tray(self) -> None:
        self._tray = TrayIndicator(
            on_toggle_window=self.toggle_window_visibility,
            on_paste=self.paste_from_clipboard,
            on_start_all=self._manager.start_all,
            on_pause_all=self._manager.pause_all,
            on_toggle_clipboard=lambda: self._clip_toggle.set_active(not self._clip_toggle.get_active()),
            on_toggle_speed_limit=lambda: self._speed_limit_btn.set_active(not self._speed_limit_btn.get_active()),
            on_preferences=self._open_preferences_from_tray,
            on_quit=self.quit_application,
            get_state=self._get_tray_state,
        )
        self._sync_tray_enabled()

    def _sync_tray_enabled(self) -> None:
        if self._tray is None:
            return
        if self.config.tray_enabled:
            self._tray.start()
        else:
            self._tray.stop()

    def _get_tray_state(self) -> dict:
        items = self._manager.get_items()
        has_active = any(
            i.status in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.QUEUED)
            for i in items
        )
        has_pending = any(
            i.status in (DownloadStatus.PAUSED, DownloadStatus.QUEUED, DownloadStatus.ERROR, DownloadStatus.CANCELLED)
            for i in items
        )
        return {
            "window_visible": self.get_visible(),
            "clipboard_monitor": self.config.clipboard_monitor,
            "speed_limit_enabled": self.config.speed_limit_enabled,
            "speed_limit_kbps": self.config.speed_limit_kbps,
            "has_active": has_active,
            "has_pending": has_pending,
        }

    def _refresh_tray(self, *, tooltip_body: Optional[str] = None, refresh_menu: bool = False) -> None:
        if self._tray and self._tray.is_active:
            self._tray.update(tooltip_body=tooltip_body, refresh_menu=refresh_menu)

    def toggle_window_visibility(self) -> None:
        if self.get_visible():
            self.set_visible(False)
        else:
            self.set_visible(True)
            self.present()
        self._refresh_tray(refresh_menu=True)

    def _open_preferences_from_tray(self) -> None:
        if not self.get_visible():
            self.set_visible(True)
        self.present()
        self.open_preferences_dialog()

    # ── Session Persistence & Shutdown ───────────────────────────────────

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

    def show_toast(self, message: str) -> None:
        toast = Adw.Toast(title=message, timeout=3)
        self._toast_overlay.add_toast(toast)

    def quit_application(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._cleanup_and_save()
        self.destroy()
        self._app.quit()

    def _cleanup_and_save(self) -> None:
        w, h = self.get_default_size()
        if w > 300 and h > 300:
            self.config.window_width = w
            self.config.window_height = h
            self._cfg_mgr.save()
        self._persist_queue_now()
        self._manager.shutdown()
        if self._tray is not None:
            self._tray.stop()
        for tid in (self._clipboard_timer_id, self._tracking_timer_id, self._speed_timer_id):
            if tid:
                GLib.source_remove(tid)
        self._clipboard_timer_id = 0
        self._tracking_timer_id = 0
        self._speed_timer_id = 0
        self._db.close()

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        if (
            not self._quitting
            and self.config.tray_enabled
            and self.config.minimize_to_tray_on_close
            and self._tray is not None
            and self._tray.is_active
        ):
            self.set_visible(False)
            self._refresh_tray(refresh_menu=True)
            return True
        if not self._quitting:
            self._quitting = True
            self._cleanup_and_save()
        return False
