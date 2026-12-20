"""Preferences dialog for MediaDownloader (General, Output & Media, Network & Auth)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from mediadownloader.config import ConfigManager
from mediadownloader.engine import (
    detect_js_runtimes,
    get_ytdlp_version_info,
    install_managed_deno,
    js_runtime_summary,
    update_ytdlp_engine,
)
from mediadownloader.models import FILENAME_TEMPLATES, SUPPORTED_BROWSERS
from mediadownloader.utils import sync_autostart_entry


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(
        self,
        *,
        config_manager: ConfigManager,
        on_changed: Callable[[], None],
    ) -> None:
        super().__init__()
        self.set_title("Preferences")
        self._cfg_mgr = config_manager
        self._on_changed = on_changed

        self._build_general_page()
        self._build_output_page()
        self._build_network_page()

        self.connect("closed", lambda _d: self._on_changed())

    @property
    def config(self):
        return self._cfg_mgr.config

    def _save(self) -> None:
        self._cfg_mgr.save()

    # ── Page 1: General ──────────────────────────────────────────────────

    def _build_general_page(self) -> None:
        page = Adw.PreferencesPage(title="General", icon_name="preferences-system-symbolic")
        self.add(page)

        queue_grp = Adw.PreferencesGroup(title="Queue &amp; Clipboard")
        page.add(queue_grp)

        auto_row = Adw.SwitchRow(
            title="Auto-download on paste",
            subtitle="Start downloading immediately when URLs are pasted or dropped",
        )
        auto_row.set_active(self.config.auto_download)
        auto_row.connect("notify::active", self._bind_bool("auto_download"))
        queue_grp.add(auto_row)

        clip_row = Adw.SwitchRow(
            title="Monitor clipboard automatically",
            subtitle="Detect YouTube, Vimeo, SoundCloud, and other media URLs when copied",
        )
        clip_row.set_active(self.config.clipboard_monitor)
        clip_row.connect("notify::active", self._bind_bool("clipboard_monitor"))
        queue_grp.add(clip_row)

        persist_row = Adw.SwitchRow(
            title="Remember queue across restarts",
            subtitle="Save unfinished and completed items when closing MediaDownloader",
        )
        persist_row.set_active(self.config.persist_queue)
        persist_row.connect("notify::active", self._bind_bool("persist_queue"))
        queue_grp.add(persist_row)

        dup_row = Adw.SwitchRow(
            title="Skip duplicates already in history",
            subtitle="Pause instead of auto-downloading videos found in your history",
        )
        dup_row.set_active(self.config.skip_duplicates)
        dup_row.connect("notify::active", self._bind_bool("skip_duplicates"))
        queue_grp.add(dup_row)

        # Notifications
        notif_grp = Adw.PreferencesGroup(title="Notifications &amp; Sound")
        page.add(notif_grp)

        sound_row = Adw.SwitchRow(
            title="Play chime when downloads finish",
            subtitle="Play a subtle completion sound when the queue completes",
        )
        sound_row.set_active(self.config.sound_on_complete)
        sound_row.connect("notify::active", self._bind_bool("sound_on_complete"))
        notif_grp.add(sound_row)

        dnotif_row = Adw.SwitchRow(
            title="Desktop notifications",
            subtitle="Show a system notification when downloads complete",
        )
        dnotif_row.set_active(self.config.desktop_notifications)
        dnotif_row.connect("notify::active", self._bind_bool("desktop_notifications"))
        notif_grp.add(dnotif_row)

        # System Tray & Startup
        tray_grp = Adw.PreferencesGroup(title="System Tray &amp; Startup")
        page.add(tray_grp)

        self._tray_row = Adw.SwitchRow(
            title="Show system tray indicator",
            subtitle="Keep a MediaDownloader icon in your panel for quick controls",
        )
        self._tray_row.set_active(self.config.tray_enabled)
        self._tray_row.connect("notify::active", self._on_tray_enabled_changed)
        tray_grp.add(self._tray_row)

        min_tray_row = Adw.SwitchRow(
            title="Minimize to tray when closing window",
            subtitle="Hide to the system tray instead of quitting when clicking the close button",
        )
        min_tray_row.set_active(self.config.minimize_to_tray_on_close)
        min_tray_row.connect("notify::active", self._bind_bool("minimize_to_tray_on_close"))
        tray_grp.add(min_tray_row)

        self._autostart_row = Adw.SwitchRow(
            title="Start on system startup",
            subtitle="Launch MediaDownloader automatically when you log in",
        )
        self._autostart_row.set_active(self.config.start_on_login)
        self._autostart_row.connect("notify::active", self._on_autostart_changed)
        tray_grp.add(self._autostart_row)

        self._start_hidden_row = Adw.SwitchRow(
            title="Start hidden in system tray",
            subtitle="Start silently in the background without opening the main window",
        )
        self._start_hidden_row.set_active(self.config.start_hidden_to_tray)
        self._start_hidden_row.connect("notify::active", self._on_start_hidden_changed)
        tray_grp.add(self._start_hidden_row)

        # Channel Tracking
        track_grp = Adw.PreferencesGroup(title="Channel &amp; Playlist Tracking")
        page.add(track_grp)

        track_auto = Adw.SwitchRow(
            title="Check tracked sources in background",
            subtitle="Periodically scan enabled channels and playlists for new uploads",
        )
        track_auto.set_active(self.config.tracking_auto_check)
        track_auto.connect("notify::active", self._bind_bool("tracking_auto_check"))
        track_grp.add(track_auto)

        interval_row = Adw.SpinRow.new_with_range(5, 1440, 5)
        interval_row.set_title("Check interval (minutes)")
        interval_row.set_value(self.config.tracking_interval_minutes)
        interval_row.connect("notify::value", self._bind_int("tracking_interval_minutes"))
        track_grp.add(interval_row)

    # ── Page 2: Output & Media ───────────────────────────────────────────

    def _build_output_page(self) -> None:
        page = Adw.PreferencesPage(title="Output & Media", icon_name="folder-download-symbolic")
        self.add(page)

        dirs_grp = Adw.PreferencesGroup(title="Output Folders &amp; Naming")
        page.add(dirs_grp)

        self._vid_dir_row = Adw.ActionRow()
        self._vid_dir_row.set_use_markup(False)
        self._vid_dir_row.set_title("Video Output Folder")
        self._vid_dir_row.set_subtitle(self.config.video_output_dir)
        vid_btn = Gtk.Button(label="Browse...")
        vid_btn.set_valign(Gtk.Align.CENTER)
        vid_btn.connect("clicked", lambda _b: self._pick_dir("video_output_dir", self._vid_dir_row))
        self._vid_dir_row.add_suffix(vid_btn)
        dirs_grp.add(self._vid_dir_row)

        self._aud_dir_row = Adw.ActionRow()
        self._aud_dir_row.set_use_markup(False)
        self._aud_dir_row.set_title("Audio / Music Output Folder")
        self._aud_dir_row.set_subtitle(self.config.audio_output_dir)
        aud_btn = Gtk.Button(label="Browse...")
        aud_btn.set_valign(Gtk.Align.CENTER)
        aud_btn.connect("clicked", lambda _b: self._pick_dir("audio_output_dir", self._aud_dir_row))
        self._aud_dir_row.add_suffix(aud_btn)
        dirs_grp.add(self._aud_dir_row)

        pl_sub_row = Adw.SwitchRow(
            title="Create subfolder for playlists",
            subtitle="Save playlist items inside a subfolder named after the playlist",
        )
        pl_sub_row.set_active(self.config.create_playlist_subfolder)
        pl_sub_row.connect("notify::active", self._bind_bool("create_playlist_subfolder"))
        dirs_grp.add(pl_sub_row)

        # Filename template preset + custom entry
        preset_row = Adw.ComboRow(title="Filename Template Preset")
        preset_row.set_model(Gtk.StringList.new([lbl for _, lbl in FILENAME_TEMPLATES]))
        tmpl_keys = [k for k, _ in FILENAME_TEMPLATES]
        if self.config.filename_template in tmpl_keys:
            preset_row.set_selected(tmpl_keys.index(self.config.filename_template))
        dirs_grp.add(preset_row)

        self._tmpl_entry = Adw.EntryRow(title="Filename Template (yt-dlp syntax)")
        self._tmpl_entry.set_text(self.config.filename_template)
        self._tmpl_entry.connect("changed", self._on_template_changed)
        dirs_grp.add(self._tmpl_entry)

        def on_preset_changed(row: Adw.ComboRow, _pspec) -> None:
            idx = row.get_selected()
            if 0 <= idx < len(FILENAME_TEMPLATES):
                val = FILENAME_TEMPLATES[idx][0]
                self._tmpl_entry.set_text(val)

        preset_row.connect("notify::selected", on_preset_changed)

        # Metadata, thumbnails & subtitles
        enrich_grp = Adw.PreferencesGroup(title="Metadata, Artwork &amp; Subtitles")
        page.add(enrich_grp)

        meta_row = Adw.SwitchRow(
            title="Embed metadata tags",
            subtitle="Write title, artist/uploader, upload date, and description tags",
        )
        meta_row.set_active(self.config.embed_metadata)
        meta_row.connect("notify::active", self._bind_bool("embed_metadata"))
        enrich_grp.add(meta_row)

        thumb_row = Adw.SwitchRow(
            title="Embed thumbnail as cover art",
            subtitle="Attach video thumbnail to MP3, M4A, FLAC, OPUS, MP4, and MKV files",
        )
        thumb_row.set_active(self.config.embed_thumbnail)
        thumb_row.connect("notify::active", self._bind_bool("embed_thumbnail"))
        enrich_grp.add(thumb_row)

        chap_row = Adw.SwitchRow(
            title="Embed video chapters",
            subtitle="Include chapter markers when available",
        )
        chap_row.set_active(self.config.embed_chapters)
        chap_row.connect("notify::active", self._bind_bool("embed_chapters"))
        enrich_grp.add(chap_row)

        subs_row = Adw.SwitchRow(
            title="Download subtitles by default",
            subtitle="Fetch manual or auto-generated subtitles for video downloads",
        )
        subs_row.set_active(self.config.download_subtitles)
        subs_row.connect("notify::active", self._bind_bool("download_subtitles"))
        enrich_grp.add(subs_row)

        embed_subs_row = Adw.SwitchRow(
            title="Embed subtitles into video file",
            subtitle="Mux subtitle tracks into MP4, MKV, or WebM containers",
        )
        embed_subs_row.set_active(self.config.embed_subtitles)
        embed_subs_row.connect("notify::active", self._bind_bool("embed_subtitles"))
        enrich_grp.add(embed_subs_row)

        lang_row = Adw.EntryRow(title="Subtitle Languages (comma-separated, e.g. en,es)")
        lang_row.set_text(self.config.subtitle_langs)
        lang_row.connect("changed", lambda r: self._set_str("subtitle_langs", r.get_text()))
        enrich_grp.add(lang_row)

        sb_row = Adw.SwitchRow(
            title="Remove SponsorBlock sponsor segments",
            subtitle="Automatically cut sponsored segments from downloaded YouTube videos",
        )
        sb_row.set_active(self.config.sponsorblock_remove)
        sb_row.connect("notify::active", self._bind_bool("sponsorblock_remove"))
        enrich_grp.add(sb_row)

    # ── Page 3: Downloads & Network ──────────────────────────────────────

    def _build_network_page(self) -> None:
        page = Adw.PreferencesPage(title="Downloads & Network", icon_name="network-workgroup-symbolic")
        self.add(page)

        # Downloader Engine & YouTube JS Runtime
        engine_grp = Adw.PreferencesGroup(
            title="Downloader Engine &amp; YouTube Support",
            description="Keep yt-dlp up to date and install Deno to prevent YouTube HTTP 403 errors.",
        )
        page.add(engine_grp)

        ver, src = get_ytdlp_version_info()
        self._ytdlp_row = Adw.ActionRow()
        self._ytdlp_row.set_use_markup(False)
        self._ytdlp_row.set_title("yt-dlp Engine")
        self._ytdlp_row.set_subtitle(f"Version {ver} ({src})")

        self._update_ytdlp_btn = Gtk.Button(label="Update yt-dlp")
        self._update_ytdlp_btn.add_css_class("suggested-action")
        self._update_ytdlp_btn.set_valign(Gtk.Align.CENTER)
        self._update_ytdlp_btn.connect("clicked", self._on_update_ytdlp)
        self._ytdlp_row.add_suffix(self._update_ytdlp_btn)
        engine_grp.add(self._ytdlp_row)

        self._js_row = Adw.ActionRow()
        self._js_row.set_use_markup(False)
        self._js_row.set_title("JavaScript Runtime (for YouTube)")
        self._js_row.set_subtitle(js_runtime_summary())

        self._install_deno_btn = Gtk.Button(
            label="Reinstall Deno" if "deno" in detect_js_runtimes() else "Install Deno"
        )
        self._install_deno_btn.set_valign(Gtk.Align.CENTER)
        self._install_deno_btn.connect("clicked", self._on_install_deno)
        self._js_row.add_suffix(self._install_deno_btn)
        engine_grp.add(self._js_row)

        perf_grp = Adw.PreferencesGroup(title="Concurrency &amp; Speed Limit")
        page.add(perf_grp)

        conc_row = Adw.SpinRow.new_with_range(1, 8, 1)
        conc_row.set_title("Simultaneous downloads")
        conc_row.set_subtitle("Maximum number of active parallel downloads")
        conc_row.set_value(self.config.max_concurrent)
        conc_row.connect("notify::value", self._bind_int("max_concurrent"))
        perf_grp.add(conc_row)

        lim_en_row = Adw.SwitchRow(
            title="Enable download speed limit",
            subtitle="Cap bandwidth per active download",
        )
        lim_en_row.set_active(self.config.speed_limit_enabled)
        lim_en_row.connect("notify::active", self._bind_bool("speed_limit_enabled"))
        perf_grp.add(lim_en_row)

        lim_val_row = Adw.SpinRow.new_with_range(64, 102400, 128)
        lim_val_row.set_title("Speed limit (KB/s)")
        lim_val_row.set_value(self.config.speed_limit_kbps)
        lim_val_row.connect("notify::value", self._bind_int("speed_limit_kbps"))
        perf_grp.add(lim_val_row)

        retry_row = Adw.SpinRow.new_with_range(1, 20, 1)
        retry_row.set_title("Automatic retries")
        retry_row.set_value(self.config.retries)
        retry_row.connect("notify::value", self._bind_int("retries"))
        perf_grp.add(retry_row)

        # Network & Cookies
        net_grp = Adw.PreferencesGroup(
            title="Proxy &amp; Authorization",
            description="Use browser cookies to access age-restricted, private, or member-only videos.",
        )
        page.add(net_grp)

        proxy_row = Adw.EntryRow(title="Proxy URL (http:// or socks5://)")
        proxy_row.set_text(self.config.proxy_url)
        proxy_row.connect("changed", lambda r: self._set_str("proxy_url", r.get_text().strip()))
        net_grp.add(proxy_row)

        browser_row = Adw.ComboRow(title="Load Cookies from Browser")
        browser_row.set_model(Gtk.StringList.new([lbl for _, lbl in SUPPORTED_BROWSERS]))
        b_keys = [k for k, _ in SUPPORTED_BROWSERS]
        browser_row.set_selected(b_keys.index(self.config.cookies_browser) if self.config.cookies_browser in b_keys else 0)

        def on_browser_changed(r: Adw.ComboRow, _pspec) -> None:
            idx = r.get_selected()
            if 0 <= idx < len(SUPPORTED_BROWSERS):
                self.config.cookies_browser = SUPPORTED_BROWSERS[idx][0]
                self._save()

        browser_row.connect("notify::selected", on_browser_changed)
        net_grp.add(browser_row)

        self._cookie_file_row = Adw.ActionRow()
        self._cookie_file_row.set_use_markup(False)
        self._cookie_file_row.set_title("Custom cookies.txt File (optional)")
        self._cookie_file_row.set_subtitle(
            self.config.cookies_file or "Not set (takes precedence over browser cookies)"
        )
        cf_btn = Gtk.Button(label="Select...")
        cf_btn.set_valign(Gtk.Align.CENTER)
        cf_btn.connect("clicked", self._on_pick_cookie_file)
        self._cookie_file_row.add_suffix(cf_btn)

        cf_clear = Gtk.Button.new_from_icon_name("edit-clear-symbolic")
        cf_clear.set_valign(Gtk.Align.CENTER)
        cf_clear.set_tooltip_text("Clear cookies file")
        cf_clear.connect("clicked", self._on_clear_cookie_file)
        self._cookie_file_row.add_suffix(cf_clear)
        net_grp.add(self._cookie_file_row)

    # ── Binding helpers ──────────────────────────────────────────────────

    def _on_tray_enabled_changed(self, row: Adw.SwitchRow, _pspec) -> None:
        active = bool(row.get_active())
        self.config.tray_enabled = active
        if not active and self.config.start_hidden_to_tray:
            self.config.start_hidden_to_tray = False
            self._start_hidden_row.set_active(False)
            if self.config.start_on_login:
                sync_autostart_entry(True, start_hidden=False)
        self._save()

    def _on_autostart_changed(self, row: Adw.SwitchRow, _pspec) -> None:
        active = bool(row.get_active())
        self.config.start_on_login = active
        self._save()
        sync_autostart_entry(active, start_hidden=self.config.start_hidden_to_tray)

    def _on_start_hidden_changed(self, row: Adw.SwitchRow, _pspec) -> None:
        active = bool(row.get_active())
        self.config.start_hidden_to_tray = active
        if active and not self.config.tray_enabled:
            self.config.tray_enabled = True
            self._tray_row.set_active(True)
        self._save()
        if self.config.start_on_login:
            sync_autostart_entry(True, start_hidden=active)

    def _bind_bool(self, attr: str):
        def handler(row: Adw.SwitchRow, _pspec) -> None:
            setattr(self.config, attr, bool(row.get_active()))
            self._save()

        return handler

    def _bind_int(self, attr: str):
        def handler(row: Adw.SpinRow, _pspec) -> None:
            setattr(self.config, attr, int(row.get_value()))
            self._save()

        return handler

    def _set_str(self, attr: str, value: str) -> None:
        setattr(self.config, attr, value)
        self._save()

    def _on_template_changed(self, row: Adw.EntryRow) -> None:
        val = row.get_text().strip()
        if val:
            self.config.filename_template = val
            self._save()

    def _pick_dir(self, attr: str, row: Adw.ActionRow) -> None:
        dlg = Gtk.FileDialog(title="Choose Output Folder")
        cur = Path(getattr(self.config, attr))
        if cur.exists():
            dlg.set_initial_folder(Gio.File.new_for_path(str(cur)))

        def on_done(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                folder = d.select_folder_finish(res)
                if folder and folder.get_path():
                    setattr(self.config, attr, folder.get_path())
                    row.set_subtitle(folder.get_path())
                    self._save()
            except GLib.Error:
                pass

        dlg.select_folder(self.get_root(), None, on_done)

    def _on_pick_cookie_file(self, _btn: Gtk.Button) -> None:
        dlg = Gtk.FileDialog(title="Select Netscape cookies.txt File")

        def on_done(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = d.open_finish(res)
                if f and f.get_path():
                    self.config.cookies_file = f.get_path()
                    self._cookie_file_row.set_subtitle(f.get_path())
                    self._save()
            except GLib.Error:
                pass

        dlg.open(self.get_root(), None, on_done)

    def _on_clear_cookie_file(self, _btn: Gtk.Button) -> None:
        self.config.cookies_file = ""
        self._cookie_file_row.set_subtitle("Not set (takes precedence over browser cookies)")
        self._save()

    def _on_update_ytdlp(self, _btn: Gtk.Button) -> None:
        self._update_ytdlp_btn.set_sensitive(False)
        self._update_ytdlp_btn.set_label("Updating...")
        self._ytdlp_row.set_subtitle("Downloading latest yt-dlp from GitHub...")

        def worker() -> None:
            ok, msg = update_ytdlp_engine()
            GLib.idle_add(self._finish_update_ytdlp, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_update_ytdlp(self, ok: bool, msg: str) -> bool:
        self._update_ytdlp_btn.set_sensitive(True)
        self._update_ytdlp_btn.set_label("Update yt-dlp")
        if ok:
            ver, src = get_ytdlp_version_info()
            self._ytdlp_row.set_subtitle(f"Version {ver} ({src}) — {msg}")
        else:
            self._ytdlp_row.set_subtitle(msg)
        return False

    def _on_install_deno(self, _btn: Gtk.Button) -> None:
        self._install_deno_btn.set_sensitive(False)
        self._install_deno_btn.set_label("Installing...")
        self._js_row.set_subtitle("Downloading official Deno runtime from GitHub...")

        def worker() -> None:
            ok, msg = install_managed_deno()
            GLib.idle_add(self._finish_install_deno, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_install_deno(self, ok: bool, msg: str) -> bool:
        self._install_deno_btn.set_sensitive(True)
        self._install_deno_btn.set_label("Reinstall Deno" if "deno" in detect_js_runtimes() else "Install Deno")
        if ok:
            self._js_row.set_subtitle(js_runtime_summary())
        else:
            self._js_row.set_subtitle(msg)
        return False
