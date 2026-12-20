"""Data models for MediaDownloader."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Optional


class MediaType(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"


class DownloadStatus(str, Enum):
    FETCHING = "fetching"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    POSTPROCESSING = "postprocessing"
    PAUSED = "paused"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"


VIDEO_FORMATS = ["mp4", "mkv", "webm", "original"]
AUDIO_FORMATS = ["mp3", "m4a", "opus", "ogg", "flac", "wav"]

VIDEO_QUALITIES = [
    ("best", "Best Available"),
    ("2160", "4K (2160p)"),
    ("1440", "2K (1440p)"),
    ("1080", "Full HD (1080p)"),
    ("720", "HD (720p)"),
    ("480", "SD (480p)"),
    ("360", "Low (360p)"),
]

AUDIO_QUALITIES = [
    ("0", "Best Available"),
    ("320", "320 kbps"),
    ("256", "256 kbps"),
    ("192", "192 kbps"),
    ("128", "128 kbps"),
    ("96", "96 kbps"),
]

FILENAME_TEMPLATES = [
    ("%(title)s.%(ext)s", "Title"),
    ("%(uploader)s - %(title)s.%(ext)s", "Uploader - Title"),
    ("%(upload_date)s - %(title)s.%(ext)s", "Date - Title"),
    ("%(playlist_index)02d - %(title)s.%(ext)s", "Playlist Index - Title"),
    ("%(uploader)s/%(title)s.%(ext)s", "Uploader Folder / Title"),
]

SUPPORTED_BROWSERS = [
    ("none", "None (No Cookies)"),
    ("firefox", "Firefox"),
    ("chrome", "Google Chrome"),
    ("chromium", "Chromium"),
    ("brave", "Brave"),
    ("edge", "Microsoft Edge"),
    ("vivaldi", "Vivaldi"),
    ("opera", "Opera"),
]

COMPLETE_ACTIONS = [
    ("none", "Do Nothing"),
    ("notify", "Notify & Chime"),
    ("quit", "Quit MediaDownloader"),
    ("suspend", "Suspend Computer"),
    ("shutdown", "Shutdown Computer"),
]


@dataclass
class MediaTags:
    title: str = ""
    artist: str = ""
    album: str = ""
    track: str = ""
    year: str = ""
    genre: str = ""
    comment: str = ""
    cover_path: str = ""

    def has_overrides(self) -> bool:
        return any(
            bool(v.strip())
            for v in (
                self.title,
                self.artist,
                self.album,
                self.track,
                self.year,
                self.genre,
                self.comment,
                self.cover_path,
            )
        )

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "MediaTags":
        if not data:
            return cls()
        return cls(
            title=str(data.get("title", "")),
            artist=str(data.get("artist", "")),
            album=str(data.get("album", "")),
            track=str(data.get("track", "")),
            year=str(data.get("year", "")),
            genre=str(data.get("genre", "")),
            comment=str(data.get("comment", "")),
            cover_path=str(data.get("cover_path", "")),
        )


@dataclass
class QueueItem:
    url: str
    item_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    video_id: str = ""
    title: str = ""
    uploader: str = ""
    extractor: str = ""
    duration: float = 0.0
    thumbnail_url: str = ""
    thumbnail_path: str = ""
    media_type: MediaType = MediaType.VIDEO
    output_format: str = "mp4"
    quality: str = "best"
    output_dir: str = ""
    status: DownloadStatus = DownloadStatus.QUEUED
    progress: float = 0.0  # 0.0 to 1.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    speed_bps: float = 0.0
    eta_seconds: float = 0.0
    status_detail: str = ""
    error_message: str = ""
    filepath: str = ""
    playlist_title: str = ""
    playlist_index: Optional[int] = None
    subtitles: bool = False
    tags: MediaTags = field(default_factory=MediaTags)
    is_duplicate: bool = False

    def display_title(self) -> str:
        return self.title.strip() or self.url

    def to_persist_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "url": self.url,
            "video_id": self.video_id,
            "title": self.title,
            "uploader": self.uploader,
            "extractor": self.extractor,
            "duration": self.duration,
            "thumbnail_url": self.thumbnail_url,
            "thumbnail_path": self.thumbnail_path,
            "media_type": self.media_type.value,
            "output_format": self.output_format,
            "quality": self.quality,
            "output_dir": self.output_dir,
            "status": (
                DownloadStatus.PAUSED.value
                if self.status in (DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING, DownloadStatus.FETCHING)
                else self.status.value
            ),
            "progress": self.progress if self.status == DownloadStatus.COMPLETED else 0.0,
            "filepath": self.filepath,
            "playlist_title": self.playlist_title,
            "playlist_index": self.playlist_index,
            "subtitles": self.subtitles,
            "tags": self.tags.to_dict(),
        }

    @classmethod
    def from_persist_dict(cls, data: dict[str, Any]) -> "QueueItem":
        status_str = data.get("status", DownloadStatus.QUEUED.value)
        try:
            status = DownloadStatus(status_str)
        except ValueError:
            status = DownloadStatus.QUEUED
        media_str = data.get("media_type", MediaType.VIDEO.value)
        try:
            media_type = MediaType(media_str)
        except ValueError:
            media_type = MediaType.VIDEO
        return cls(
            item_id=str(data.get("item_id") or uuid.uuid4().hex[:12]),
            url=str(data.get("url", "")),
            video_id=str(data.get("video_id", "")),
            title=str(data.get("title", "")),
            uploader=str(data.get("uploader", "")),
            extractor=str(data.get("extractor", "")),
            duration=float(data.get("duration") or 0.0),
            thumbnail_url=str(data.get("thumbnail_url", "")),
            thumbnail_path=str(data.get("thumbnail_path", "")),
            media_type=media_type,
            output_format=str(data.get("output_format", "mp4")),
            quality=str(data.get("quality", "best")),
            output_dir=str(data.get("output_dir", "")),
            status=status,
            progress=float(data.get("progress") or 0.0),
            filepath=str(data.get("filepath", "")),
            playlist_title=str(data.get("playlist_title", "")),
            playlist_index=data.get("playlist_index"),
            subtitles=bool(data.get("subtitles", False)),
            tags=MediaTags.from_dict(data.get("tags")),
        )


@dataclass
class HistoryEntry:
    id: int
    url: str
    video_id: str
    title: str
    uploader: str
    media_type: str
    output_format: str
    quality: str
    filepath: str
    filesize: int
    duration: float
    downloaded_at: str
    thumbnail_url: str = ""


@dataclass
class TrackedSource:
    id: int
    url: str
    title: str
    media_type: str = "video"
    output_format: str = "mp4"
    quality: str = "best"
    auto_download: bool = True
    enabled: bool = True
    last_checked: str = ""
    new_count: int = 0
    seen_count: int = 0
