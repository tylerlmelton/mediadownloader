"""Application entry point for MediaDownloader."""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from mediadownloader import APP_ID, APP_NAME, VERSION
from mediadownloader.config import ConfigManager
from mediadownloader.database import Database
from mediadownloader.ui.main_window import MainWindow
from mediadownloader.utils import extract_urls_from_text


class MediaDownloaderApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._window: MainWindow | None = None
        self._cfg_mgr: ConfigManager | None = None
        self._db: Database | None = None
        self._pending_urls: list[str] = []
        self._start_minimized: bool = False

        self.add_main_option(
            "version",
            ord("v"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Show version and exit",
            None,
        )
        self.add_main_option(
            "minimized",
            ord("m"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Start hidden in the system tray",
            None,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        self._load_css()
        self._register_local_icons()

    def _load_css(self) -> None:
        css_path = Path(__file__).resolve().parent / "ui" / "style.css"
        if not css_path.exists():
            return
        display = Gdk.Display.get_default()
        if not display:
            return
        provider = Gtk.CssProvider()
        provider.load_from_path(str(css_path))
        Gtk.StyleContext.add_provider_for_display(
            display,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _register_local_icons(self) -> None:
        display = Gdk.Display.get_default()
        if not display:
            return
        theme = Gtk.IconTheme.get_for_display(display)
        local_icons = Path(__file__).resolve().parent.parent / "assets" / "icons"
        if local_icons.exists():
            theme.add_search_path(str(local_icons))

    def _ensure_window(self) -> MainWindow:
        if self._cfg_mgr is None:
            self._cfg_mgr = ConfigManager()
        if self._db is None:
            self._db = Database()
        if self._window is None:
            self._window = MainWindow(
                application=self,
                config_manager=self._cfg_mgr,
                db=self._db,
            )
            self._window.connect("destroy", self._on_window_destroyed)
        return self._window

    def _on_window_destroyed(self, _win: Gtk.Window) -> None:
        self._window = None

    def do_activate(self) -> None:
        first_launch = self._window is None
        win = self._ensure_window()
        want_hidden = (
            first_launch
            and not self._pending_urls
            and (self._start_minimized or win.config.start_hidden_to_tray)
            and win.config.tray_enabled
            and win._tray is not None
            and win._tray.is_active
        )
        self._start_minimized = False

        if want_hidden:
            win.set_visible(False)
            win._refresh_tray(refresh_menu=True)
        else:
            win.set_visible(True)
            win.present()

        if self._pending_urls:
            urls = list(self._pending_urls)
            self._pending_urls.clear()
            win.add_urls(urls)

    def do_open(self, files: list[Gio.File], _n_files: int, _hint: str) -> None:
        for f in files:
            uri = f.get_uri()
            if uri:
                self._pending_urls.extend(extract_urls_from_text(uri))
        self.activate()

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        if options.contains("version"):
            print(f"{APP_NAME} {VERSION}")
            return 0
        return -1

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        opts = command_line.get_options_dict().end().unpack()
        if "minimized" in opts:
            self._start_minimized = True
        args = command_line.get_arguments()[1:]
        for arg in args:
            self._pending_urls.extend(extract_urls_from_text(arg))
        self.activate()
        return 0


def main(argv: list[str] | None = None) -> int:
    app = MediaDownloaderApplication()
    return app.run(sys.argv if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
