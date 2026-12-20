"""Windows 11 entry point for MediaDownloader (PySide6 + Fluent Design)."""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from pathlib import Path

from mediadownloader import APP_ID, APP_NAME, VERSION
from mediadownloader.engine import activate_managed_ytdlp
from mediadownloader.utils import extract_urls_from_text

SINGLE_INSTANCE_KEY = "MediaDownloader_Win11_SingleInstance"


def _set_windows_app_user_model_id() -> None:
    """Set explicit AppUserModelID so Windows 11 taskbar pins/groups our icon properly."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _prepend_bundled_bin_to_path() -> None:
    """Ensure bundled ffmpeg.exe, ffprobe.exe, and deno.exe are found first on PATH."""
    candidates: list[Path] = []
    home_env = os.environ.get("MEDIADOWNLOADER_HOME")
    if home_env:
        candidates.append(Path(home_env) / "bin")
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "bin")
    candidates.append(Path(__file__).resolve().parent.parent / "bin")
    for c in candidates:
        if c.exists():
            c_str = str(c)
            cur = os.environ.get("PATH", "")
            if c_str not in cur.split(os.pathsep):
                os.environ["PATH"] = c_str + os.pathsep + cur


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mediadownloader", description=f"{APP_NAME} for Windows 11")
    parser.add_argument("-v", "--version", action="store_true", help="Show version and exit")
    parser.add_argument("-m", "--minimized", action="store_true", help="Start hidden in the system tray")
    parser.add_argument("urls", nargs="*", help="Optional URLs to enqueue on launch")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.version:
        print(f"{APP_NAME} {VERSION}")
        return 0

    _prepend_bundled_bin_to_path()
    activate_managed_ytdlp()
    _set_windows_app_user_model_id()

    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from mediadownloader.config import ConfigManager
    from mediadownloader.database import Database
    from mediadownloader.ui_win.fluent_theme import apply_fluent_theme, load_app_icon
    from mediadownloader.ui_win.main_window import WinMainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setQuitOnLastWindowClosed(False)
    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    apply_fluent_theme(app)

    # Single-instance check: hand off URLs or bring existing window to front
    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(250):
        payload = "\n".join(args.urls) if args.urls else "__SHOW__"
        probe.write(payload.encode("utf-8"))
        probe.flush()
        probe.waitForBytesWritten(500)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    server.listen(SINGLE_INSTANCE_KEY)

    cfg_mgr = ConfigManager()
    db = Database()
    win = WinMainWindow(config_manager=cfg_mgr, db=db)

    def on_new_instance() -> None:
        conn = server.nextPendingConnection()
        if not conn:
            return
        if conn.waitForReadyRead(500):
            data = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
            if data and data != "__SHOW__":
                urls = extract_urls_from_text(data)
                if urls:
                    win.add_urls(urls)
        win.show_and_raise()
        conn.close()

    server.newConnection.connect(on_new_instance)

    initial_urls: list[str] = []
    for raw in args.urls:
        initial_urls.extend(extract_urls_from_text(raw))

    want_hidden = (
        not initial_urls
        and (args.minimized or cfg_mgr.config.start_hidden_to_tray)
        and cfg_mgr.config.tray_enabled
        and QSystemTrayIcon.isSystemTrayAvailable()
    )

    if want_hidden:
        win.hide()
        win._refresh_tray_menu()
    else:
        win.show()

    if initial_urls:
        win.add_urls(initial_urls)

    rc = app.exec()
    server.close()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
