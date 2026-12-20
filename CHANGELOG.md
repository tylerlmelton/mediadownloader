# Changelog

All notable changes to **MediaDownloader** will be documented in this file.

## [1.0.0] - 2026-12-20

### Added
- **Linux Desktop App (GTK 4 + Libadwaita)**:
  - Batch download queue with Video / Audio-Only modes, format & quality selectors, per-item format overrides, thumbnails with duration badges, progress/speed/ETA, drag & drop, Paste Link (`Ctrl+V`), Add Multiple URLs (`Ctrl+N`), and Clipboard Monitor.
  - Searchable Playlist Picker, automated Channel & Playlist Tracking (`Ctrl+T`), SQLite Download History (`Ctrl+H`) with duplicate badges and CSV/JSON/TXT export, and `ffmpeg`/`ffprobe` Tag & Cover Art Editor.
  - Native D-Bus `StatusNotifierItem` + `DBusMenu` system tray indicator, minimize-to-tray on close, XDG autostart on login, and start hidden to tray (`--minimized`).
  - Built-in `yt-dlp` self-updater, one-click Deno JS runtime installer, and automatic YouTube HTTP 403 fallback client retries.
  - Debian `.deb` package builder (`packaging/build_deb.sh`) and self-contained Linux x86_64 AppImage builder (`packaging/build_appimage.sh`).
- **Windows 11 Desktop App (Qt 6 / PySide6 Fluent Design)**:
  - Dedicated `mediadownloader/ui_win/` frontend using Qt 6's `windows11` style, Win32 DWM dark/light titlebar & rounded corners, automatic Windows Light/Dark mode and accent color, Segoe UI Variable typography, and Segoe Fluent Icons.
  - Native Windows system tray (`QSystemTrayIcon`), single-instance handoff (`QLocalServer`), Windows Registry startup (`HKCU\...\Run`), `explorer /select`, `os.startfile`, and `winsound` completion chime.
  - Cross-compiled native 64-bit Windows GUI launcher (`MediaDownloader.exe`) with embedded multi-resolution `.ico`, Windows 11 `PerMonitorV2` DPI manifest, and self-contained portable Win64 ZIP builder (`packaging/build_win64.py`) plus optional PyInstaller script (`packaging/build_windows.ps1`).
