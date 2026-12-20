# MediaDownloader

[![CI](https://github.com/tylerlmelton/mediadownloader/actions/workflows/ci.yml/badge.svg)](https://github.com/tylerlmelton/mediadownloader/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Third-Party Licenses](https://img.shields.io/badge/Third--Party-Licenses-informational.svg)](THIRD-PARTY-LICENSES.md)
[![Download](https://img.shields.io/badge/Download-v1.0.0-brightgreen.svg)](#download-prebuilt-releases)

A clean-room, open-source desktop video and audio downloader powered by **`yt-dlp`** and **`ffmpeg`**, with native UIs for **Linux (GTK 4 + Libadwaita)** and **Windows 11 (Fluent Design Qt 6 / PySide6)**.

## Screenshots

| Video Formats | Video Quality |
| :---: | :---: |
| ![Video Formats](screenshots/screenshot1.png) | ![Video Quality](screenshots/screenshot2.png) |

| Audio-Only Formats | Audio Bitrate |
| :---: | :---: |
| ![Audio-Only Formats](screenshots/screenshot3.png) | ![Audio Bitrate](screenshots/screenshot4.png) |

### System Tray Indicator & Quick Controls
![System Tray Indicator](screenshots/screenshot5.png)

## Features

- **1,000+ Supported Sites**: YouTube, YouTube Music, Vimeo, SoundCloud, Bandcamp, Twitch, TikTok, Instagram, Twitter/X, Reddit, Facebook, Dailymotion, Rumble, Kick, Bilibili, Odysee, and any other site supported by `yt-dlp`.
- **Effortless Queue Workflow**: Paste URLs (`Ctrl+V`), batch-add multiple URLs (`Ctrl+N`), drag & drop links directly onto the window, or enable **Clipboard Monitor** to auto-capture media links.
- **Video & Audio-Only Modes**: Switch between Video (`MP4`, `MKV`, `WebM`, `Original` from 360p up to 4K/Best) and Audio Only (`MP3`, `M4A`, `OPUS`, `OGG`, `FLAC`, `WAV` from 96–320 kbps / Best), plus per-item format overrides right on each queue card.
- **Playlist Picker**: Search and check/uncheck specific entries before queuing, with optional playlist subfolder creation.
- **Channel & Playlist Tracking**: Automatically poll tracked channels and playlists on a schedule and download new uploads.
- **Download History**: SQLite-backed searchable history with duplicate badges, open/reveal file, one-click re-download, and CSV/JSON/TXT export.
- **Tag & Cover Art Editor**: Edit title, artist, album, track, year, genre, comment, and custom cover art via `ffmpeg` before or after download.
- **Built-in Engine Management & YouTube 403 Protection**: One-click in-app **Update yt-dlp** and **Install Deno** JS runtime, plus automatic YouTube fallback client retries.
- **System Tray & Startup**: Native system tray icon (D-Bus `StatusNotifierItem` on Linux, `QSystemTrayIcon` on Windows 11), minimize-to-tray on close, start on system startup, and start hidden in tray (`--minimized`).
- **Power Controls & Auth**: Concurrent downloads (1–8), live speed limiter toggle, subtitle/chapter/thumbnail/metadata embedding, SponsorBlock segment removal, HTTP/SOCKS proxy, browser cookies (`Firefox`, `Chrome`, `Chromium`, `Brave`, `Edge`, `Vivaldi`, `Opera`) or `cookies.txt`, completion chime, desktop notifications, and post-queue actions.

## Download Prebuilt Releases

Grab the latest builds from the [Releases](https://github.com/tylerlmelton/mediadownloader/releases) page:

- **Debian / Ubuntu / Linux Mint (`.deb`)**:
  ```bash
  sudo apt install ./mediadownloader_1.0.0_all.deb
  ```
- **Any Linux Distro (Self-Contained `.AppImage`)**:
  ```bash
  chmod +x ./MediaDownloader-1.0.0-x86_64.AppImage
  ./MediaDownloader-1.0.0-x86_64.AppImage
  ```
- **Windows 11 64-bit Installer (`.exe`, recommended)**:
  Download and run `MediaDownloader-1.0.0-Setup.exe` — installs per-user with Start Menu/Desktop shortcuts, optional launch-on-startup, Apps & Features registration, and an uninstaller (no admin prompt required).
- **Windows 11 64-bit Portable (`.zip`)**:
  Unzip `MediaDownloader-1.0.0-win64.zip` and double-click `MediaDownloader.exe` (or run `Create Shortcuts.vbs` to add Desktop and Start Menu shortcuts).

## Running from Source

### Linux (GTK 4 + Libadwaita)
Requires `python3`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `yt-dlp`, and `ffmpeg`.

```bash
./bin/mediadownloader
```

### Windows 11 (Qt 6 / PySide6)
```powershell
pip install PySide6-Essentials yt-dlp
python -m mediadownloader.win_main
```

## Building Packages

- **Linux `.deb`**:
  ```bash
  ./packaging/build_deb.sh
  ```
- **Linux self-contained `.AppImage`** (bundles Python, GTK 4, Libadwaita, `ffmpeg`, `ffprobe`, latest `yt-dlp`, and `deno`):
  ```bash
  ./packaging/build_appimage.sh
  ```
- **Windows 11 installer (`Setup.exe`) & portable `.zip`** (built from Linux; install `gcc-mingw-w64-x86-64` and `nsis`):
  ```bash
  python3 ./packaging/fetch_win64_deps.py
  python3 ./packaging/build_win64.py
  ```
- **Windows 11 standalone PyInstaller `.exe`** (run on Windows 11):
  ```powershell
  .\packaging\build_windows.ps1
  ```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[GNU General Public License v3.0 or later (GPLv3+)](LICENSE) © 2026 Tyler Melton.  
See [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md) for licenses of bundled open-source components (`yt-dlp`, `FFmpeg`, `Deno`, `GTK 4`, `Libadwaita`, `PySide6`, `Python`, and `AppImage runtime`).
