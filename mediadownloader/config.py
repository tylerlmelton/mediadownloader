"""Persistent configuration manager for MediaDownloader."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any


def migrate_legacy_tubevault_data() -> None:
    """One-time non-destructive copy of legacy TubeVault config, DB, and engine files (Linux)."""
    if sys.platform == "win32":
        return
    cfg_base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    data_base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))

    old_cfg_dir = cfg_base / "tubevault"
    new_cfg_dir = cfg_base / "mediadownloader"
    old_cfg_file = old_cfg_dir / "config.json"
    new_cfg_file = new_cfg_dir / "config.json"

    if old_cfg_file.exists() and not new_cfg_file.exists():
        try:
            new_cfg_dir.mkdir(parents=True, exist_ok=True)
            raw = json.loads(old_cfg_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, old_tail, new_tail in (
                    ("video_output_dir", "Videos/TubeVault", "Videos/MediaDownloader"),
                    ("audio_output_dir", "Music/TubeVault", "Music/MediaDownloader"),
                ):
                    if isinstance(raw.get(key), str) and raw[key].endswith(old_tail):
                        raw[key] = raw[key][: -len(old_tail)] + new_tail
                new_cfg_file.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        except Exception:
            pass

    old_data_dir = data_base / "tubevault"
    new_data_dir = data_base / "mediadownloader"
    if old_data_dir.exists():
        try:
            new_data_dir.mkdir(parents=True, exist_ok=True)
            old_db = old_data_dir / "tubevault.db"
            new_db = new_data_dir / "mediadownloader.db"
            if old_db.exists() and not new_db.exists():
                shutil.copy2(old_db, new_db)

            old_engine = old_data_dir / "engine"
            new_engine = new_data_dir / "engine"
            if old_engine.exists() and not new_engine.exists():
                shutil.copytree(old_engine, new_engine)
        except Exception:
            pass

    # Clean up legacy autostart entry if present so both don't launch on login
    old_autostart = cfg_base / "autostart" / "io.github.tubevault.TubeVault.desktop"
    if old_autostart.exists():
        try:
            old_autostart.unlink()
        except OSError:
            pass


def get_config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        d = base / "MediaDownloader"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        d = base / "mediadownloader"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        d = base / "MediaDownloader" / "Data"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        d = base / "mediadownloader"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cache_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        d = base / "MediaDownloader" / "Cache"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        d = base / "mediadownloader"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _default_video_dir() -> str:
    videos = Path.home() / "Videos" / "MediaDownloader"
    return str(videos)


def _default_audio_dir() -> str:
    music = Path.home() / "Music" / "MediaDownloader"
    return str(music)


@dataclass
class AppConfig:
    # Default mode & format
    media_type: str = "video"            # "video" or "audio"
    video_format: str = "mp4"
    video_quality: str = "best"
    audio_format: str = "mp3"
    audio_quality: str = "320"

    # Output directories & naming
    video_output_dir: str = ""
    audio_output_dir: str = ""
    filename_template: str = "%(title)s.%(ext)s"
    create_playlist_subfolder: bool = True

    # Media enrichment
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    embed_chapters: bool = True
    download_subtitles: bool = False
    embed_subtitles: bool = True
    subtitle_langs: str = "en"
    sponsorblock_remove: bool = False

    # Queue & Automation
    auto_download: bool = False
    clipboard_monitor: bool = False
    persist_queue: bool = True
    skip_duplicates: bool = True
    sound_on_complete: bool = True
    desktop_notifications: bool = True
    on_complete_action: str = "notify"
    tray_enabled: bool = True
    minimize_to_tray_on_close: bool = True
    start_on_login: bool = False
    start_hidden_to_tray: bool = False

    # Downloads & Network
    max_concurrent: int = 3
    speed_limit_enabled: bool = False
    speed_limit_kbps: int = 1024
    retries: int = 5
    proxy_url: str = ""
    cookies_browser: str = "none"
    cookies_file: str = ""

    # Tracking
    tracking_interval_minutes: int = 30
    tracking_auto_check: bool = True

    # Window geometry
    window_width: int = 1060
    window_height: int = 700

    def __post_init__(self) -> None:
        if not self.video_output_dir:
            self.video_output_dir = _default_video_dir()
        if not self.audio_output_dir:
            self.audio_output_dir = _default_audio_dir()

    def current_format(self) -> str:
        return self.audio_format if self.media_type == "audio" else self.video_format

    def current_quality(self) -> str:
        return self.audio_quality if self.media_type == "audio" else self.video_quality

    def current_output_dir(self) -> str:
        return self.audio_output_dir if self.media_type == "audio" else self.video_output_dir

    def output_dir_for(self, media_type: str) -> str:
        return self.audio_output_dir if media_type == "audio" else self.video_output_dir


class ConfigManager:
    def __init__(self, config_path: Path | None = None) -> None:
        self.path = config_path or (get_config_dir() / "config.json")
        self.config = self.load()

    def load(self) -> AppConfig:
        if not self.path.exists():
            cfg = AppConfig()
            self.save(cfg)
            return cfg
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return AppConfig()
            valid_fields = set(AppConfig.__dataclass_fields__.keys())
            filtered: dict[str, Any] = {k: v for k, v in raw.items() if k in valid_fields}
            return AppConfig(**filtered)
        except Exception:
            return AppConfig()

    def save(self, config: AppConfig | None = None) -> None:
        if config is not None:
            self.config = config
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(self.config), indent=2), encoding="utf-8")
        tmp.replace(self.path)
