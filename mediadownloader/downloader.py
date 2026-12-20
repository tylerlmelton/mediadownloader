"""Thread-safe yt-dlp + ffmpeg download engine, metadata prober, and channel tracker."""

from __future__ import annotations

import os
import threading
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from mediadownloader.config import AppConfig
from mediadownloader.database import Database
from mediadownloader.engine import activate_managed_ytdlp, detect_js_runtimes
from mediadownloader.metadata import write_tags
from mediadownloader.models import DownloadStatus, MediaType, QueueItem, TrackedSource
from mediadownloader.utils import download_thumbnail, get_domain_label, normalize_url


def _get_yt_dlp():
    activate_managed_ytdlp()
    import yt_dlp

    return yt_dlp


YOUTUBE_FALLBACK_CLIENTS: list[Optional[list[str]]] = [
    None,  # Attempt 1: yt-dlp default clients (uses JS runtime when available)
    ["web_safari", "tv", "mweb"],
    ["tv_simply", "ios", "android"],
]


def _is_youtube_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return any(
            host == d or host.endswith("." + d)
            for d in ("youtube.com", "youtu.be", "youtube-nocookie.com")
        )
    except Exception:
        return False


def _is_retryable_youtube_403(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "http error 403",
            "403: forbidden",
            "forbidden",
            "requested format is not available",
            "nsig extraction failed",
            "signature extraction failed",
        )
    )


class _DownloadPaused(Exception):
    pass


class _DownloadCancelled(Exception):
    pass


class _QuietLogger:
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


@dataclass
class ProbedEntry:
    url: str
    video_id: str = ""
    title: str = ""
    uploader: str = ""
    duration: float = 0.0
    thumbnail_url: str = ""
    extractor: str = ""
    playlist_title: str = ""
    playlist_index: Optional[int] = None


@dataclass
class ProbeResult:
    source_url: str
    is_playlist: bool = False
    playlist_title: str = ""
    uploader: str = ""
    entries: list[ProbedEntry] = field(default_factory=list)
    error: str = ""


def _base_ydl_opts(config: AppConfig) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "logger": _QuietLogger(),
        "retries": max(1, int(config.retries)),
        "fragment_retries": max(1, int(config.retries)),
        "no_color": True,
    }
    js_runtimes = detect_js_runtimes()
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes
        opts["remote_components"] = ["ejs:github"]
    if config.proxy_url.strip():
        opts["proxy"] = config.proxy_url.strip()
    if config.cookies_file.strip() and Path(config.cookies_file.strip()).exists():
        opts["cookiefile"] = config.cookies_file.strip()
    elif config.cookies_browser and config.cookies_browser != "none":
        opts["cookiesfrombrowser"] = (config.cookies_browser,)
    return opts


def build_download_ydl_opts(
    item: QueueItem,
    config: AppConfig,
    *,
    progress_hook: Optional[Callable[[dict[str, Any]], None]] = None,
    postprocessor_hook: Optional[Callable[[dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """Build complete yt-dlp options dict for a given QueueItem and AppConfig."""
    out_dir = Path(item.output_dir or config.output_dir_for(item.media_type.value))
    if item.playlist_title and config.create_playlist_subfolder:
        safe_pl = "".join(c if c not in '/\\:*?"<>|' else "_" for c in item.playlist_title).strip()
        if safe_pl:
            out_dir = out_dir / safe_pl
    out_dir.mkdir(parents=True, exist_ok=True)

    template = config.filename_template.strip() or "%(title)s.%(ext)s"
    if "%(ext)s" not in template:
        template += ".%(ext)s"

    opts = _base_ydl_opts(config)
    opts.update(
        {
            "outtmpl": str(out_dir / template),
            "noplaylist": True,
            "continuedl": True,
            "overwrites": False,
            "windowsfilenames": False,
            "restrictfilenames": False,
        }
    )

    if config.speed_limit_enabled and config.speed_limit_kbps > 0:
        opts["ratelimit"] = int(config.speed_limit_kbps) * 1024

    postprocessors: list[dict[str, Any]] = []

    if item.media_type == MediaType.AUDIO:
        fmt = item.output_format.lower()
        quality = item.quality or "0"
        opts["format"] = "bestaudio/best"
        postprocessors.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": fmt if fmt in ("mp3", "m4a", "opus", "ogg", "flac", "wav") else "mp3",
                "preferredquality": quality,
            }
        )
        if config.embed_metadata:
            postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": config.embed_chapters})
        if config.embed_thumbnail and fmt in ("mp3", "m4a", "opus", "ogg", "flac"):
            opts["writethumbnail"] = True
            postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
    else:
        fmt = item.output_format.lower()
        q = item.quality
        if q and q != "best" and q.isdigit():
            h = int(q)
            if fmt == "mp4":
                opts["format"] = (
                    f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                )
            elif fmt == "webm":
                opts["format"] = (
                    f"bestvideo[height<={h}][ext=webm]+bestaudio[ext=webm]/"
                    f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                )
            else:
                opts["format"] = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
        else:
            if fmt == "mp4":
                opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
            elif fmt == "webm":
                opts["format"] = "bestvideo[ext=webm]+bestaudio[ext=webm]/bestvideo+bestaudio/best"
            else:
                opts["format"] = "bestvideo+bestaudio/best"

        if fmt in ("mp4", "mkv", "webm"):
            opts["merge_output_format"] = fmt

        if config.embed_metadata:
            postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": config.embed_chapters})

        if config.embed_thumbnail and fmt in ("mp4", "mkv"):
            opts["writethumbnail"] = True
            postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

        want_subs = item.subtitles or config.download_subtitles
        if want_subs:
            langs = [x.strip() for x in (config.subtitle_langs or "en").split(",") if x.strip()]
            opts["writesubtitles"] = True
            opts["writeautomaticsub"] = True
            opts["subtitleslangs"] = langs or ["en"]
            if config.embed_subtitles and fmt in ("mp4", "mkv", "webm"):
                postprocessors.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False})

    if config.sponsorblock_remove:
        postprocessors.insert(
            0,
            {
                "key": "SponsorBlock",
                "categories": ["sponsor"],
                "when": "after_filter",
            },
        )
        postprocessors.append(
            {
                "key": "ModifyChapters",
                "remove_sponsor_segments": ["sponsor"],
            }
        )

    if postprocessors:
        opts["postprocessors"] = postprocessors
    if progress_hook:
        opts["progress_hooks"] = [progress_hook]
    if postprocessor_hook:
        opts["postprocessor_hooks"] = [postprocessor_hook]

    return opts


def _extract_entry_url(entry: dict[str, Any], fallback_url: str) -> str:
    url = entry.get("webpage_url") or entry.get("url") or ""
    if url and url.startswith(("http://", "https://")):
        return url
    vid = entry.get("id") or ""
    ie_key = (entry.get("ie_key") or "").lower()
    if vid and ("youtube" in ie_key or "youtube.com" in fallback_url or "youtu.be" in fallback_url):
        return f"https://www.youtube.com/watch?v={vid}"
    return url or fallback_url


def _pick_thumbnail(entry: dict[str, Any]) -> str:
    if entry.get("thumbnail"):
        return str(entry["thumbnail"])
    thumbs = entry.get("thumbnails") or []
    if thumbs:
        best = thumbs[-1]
        if isinstance(best, dict) and best.get("url"):
            return str(best["url"])
    return ""


def probe_url(url: str, config: AppConfig, *, max_playlist_items: int = 200) -> ProbeResult:
    """Inspect a URL (single video, playlist, or channel) without downloading media."""
    norm = normalize_url(url)
    opts = _base_ydl_opts(config)
    opts.update(
        {
            "extract_flat": "in_playlist",
            "skip_download": True,
            "playlistend": max_playlist_items,
        }
    )
    try:
        yt_dlp = _get_yt_dlp()
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(norm, download=False)
        if not info:
            return ProbeResult(source_url=norm, error="No media information returned for URL.")

        if info.get("_type") in ("playlist", "multi_video") or "entries" in info:
            pl_title = str(info.get("title") or info.get("channel") or info.get("uploader") or "Playlist")
            pl_uploader = str(info.get("uploader") or info.get("channel") or "")
            raw_entries = [e for e in (info.get("entries") or []) if e]
            entries: list[ProbedEntry] = []
            for idx, e in enumerate(raw_entries, start=1):
                entry_url = _extract_entry_url(e, norm)
                entries.append(
                    ProbedEntry(
                        url=entry_url,
                        video_id=str(e.get("id") or ""),
                        title=str(e.get("title") or entry_url),
                        uploader=str(e.get("uploader") or e.get("channel") or pl_uploader),
                        duration=float(e.get("duration") or 0.0),
                        thumbnail_url=_pick_thumbnail(e),
                        extractor=str(e.get("ie_key") or info.get("extractor_key") or get_domain_label(entry_url)),
                        playlist_title=pl_title,
                        playlist_index=idx,
                    )
                )
            if not entries:
                return ProbeResult(source_url=norm, error="Playlist or channel has no downloadable entries.")
            return ProbeResult(
                source_url=norm,
                is_playlist=len(entries) > 1,
                playlist_title=pl_title,
                uploader=pl_uploader,
                entries=entries,
            )

        entry = ProbedEntry(
            url=str(info.get("webpage_url") or norm),
            video_id=str(info.get("id") or ""),
            title=str(info.get("title") or norm),
            uploader=str(info.get("uploader") or info.get("channel") or info.get("artist") or ""),
            duration=float(info.get("duration") or 0.0),
            thumbnail_url=_pick_thumbnail(info),
            extractor=str(info.get("extractor_key") or get_domain_label(norm)),
        )
        return ProbeResult(
            source_url=norm,
            is_playlist=False,
            uploader=entry.uploader,
            entries=[entry],
        )
    except Exception as exc:
        return ProbeResult(source_url=norm, error=str(exc))


def check_tracked_source(
    source: TrackedSource,
    config: AppConfig,
    db: Database,
    *,
    seed_only: bool = False,
    limit: int = 30,
) -> tuple[list[ProbedEntry], str, str]:
    """Check a tracked channel/playlist for new uploads.

    Returns (new_entries, resolved_title, error_message).
    When seed_only=True, marks all currently existing entries as seen without returning them as new.
    """
    result = probe_url(source.url, config, max_playlist_items=limit)
    if result.error:
        return [], source.title, result.error

    resolved_title = result.playlist_title or result.uploader or source.title
    seen = db.get_seen_video_ids(source.id)
    new_entries: list[ProbedEntry] = []
    to_mark: list[tuple[str, str]] = []

    for entry in result.entries:
        vid = entry.video_id or entry.url
        if vid not in seen:
            to_mark.append((vid, entry.title))
            if not seed_only:
                new_entries.append(entry)

    db.mark_videos_seen(source.id, to_mark)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.update_tracked_source(
        source.id,
        title=resolved_title,
        last_checked=now,
        new_count=len(new_entries),
    )
    return new_entries, resolved_title, ""


class DownloadManager:
    """Manages concurrent downloads, pausing/cancelling, progress notifications, and history."""

    def __init__(
        self,
        config_getter: Callable[[], AppConfig],
        db: Database,
        *,
        on_item_updated: Optional[Callable[[QueueItem], None]] = None,
        on_queue_idle: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        self._get_config = config_getter
        self._db = db
        self._on_item_updated = on_item_updated
        self._on_queue_idle = on_queue_idle

        self._lock = threading.RLock()
        self._items: dict[str, QueueItem] = {}
        self._order: list[str] = []
        self._active_ids: set[str] = set()
        self._pause_flags: dict[str, threading.Event] = {}
        self._cancel_flags: dict[str, threading.Event] = {}
        self._batch_completed = 0
        self._batch_failed = 0
        self._batch_active = False

    def register_item(self, item: QueueItem) -> None:
        with self._lock:
            self._items[item.item_id] = item
            if item.item_id not in self._order:
                self._order.append(item.item_id)

    def remove_item(self, item_id: str) -> None:
        self.cancel_item(item_id)
        with self._lock:
            self._items.pop(item_id, None)
            if item_id in self._order:
                self._order.remove(item_id)
            self._pause_flags.pop(item_id, None)
            self._cancel_flags.pop(item_id, None)

    def get_items(self) -> list[QueueItem]:
        with self._lock:
            return [self._items[i] for i in self._order if i in self._items]

    def get_item(self, item_id: str) -> Optional[QueueItem]:
        with self._lock:
            return self._items.get(item_id)

    def active_count(self) -> int:
        with self._lock:
            return len(self._active_ids)

    def total_speed_bps(self) -> float:
        with self._lock:
            return sum(
                self._items[i].speed_bps
                for i in self._active_ids
                if i in self._items and self._items[i].status == DownloadStatus.DOWNLOADING
            )

    def start_item(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item or item_id in self._active_ids:
                return
            if item.status == DownloadStatus.COMPLETED and item.filepath and Path(item.filepath).exists():
                return
            item.status = DownloadStatus.QUEUED
            item.error_message = ""
            item.status_detail = "Queued"
            self._pause_flags[item_id] = threading.Event()
            self._cancel_flags[item_id] = threading.Event()
            self._batch_active = True
        self._emit_update(item)
        self._dispatch()

    def start_all(self) -> None:
        with self._lock:
            targets = [
                self._items[i]
                for i in self._order
                if i in self._items
                and self._items[i].status in (
                    DownloadStatus.QUEUED,
                    DownloadStatus.PAUSED,
                    DownloadStatus.ERROR,
                    DownloadStatus.CANCELLED,
                )
            ]
            for item in targets:
                item.status = DownloadStatus.QUEUED
                item.error_message = ""
                item.status_detail = "Queued"
                self._pause_flags[item.item_id] = threading.Event()
                self._cancel_flags[item.item_id] = threading.Event()
            if targets:
                self._batch_active = True
        for item in targets:
            self._emit_update(item)
        self._dispatch()

    def pause_item(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item:
                return
            if item_id in self._active_ids:
                ev = self._pause_flags.setdefault(item_id, threading.Event())
                ev.set()
            elif item.status == DownloadStatus.QUEUED:
                item.status = DownloadStatus.PAUSED
                item.status_detail = "Paused"
                item.speed_bps = 0.0
                self._emit_update(item)

    def pause_all(self) -> None:
        with self._lock:
            ids = list(self._order)
        for item_id in ids:
            item = self.get_item(item_id)
            if item and item.status in (DownloadStatus.QUEUED, DownloadStatus.DOWNLOADING, DownloadStatus.POSTPROCESSING):
                self.pause_item(item_id)

    def cancel_item(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item:
                return
            if item_id in self._active_ids:
                ev = self._cancel_flags.setdefault(item_id, threading.Event())
                ev.set()
            elif item.status in (DownloadStatus.QUEUED, DownloadStatus.PAUSED):
                item.status = DownloadStatus.CANCELLED
                item.status_detail = "Cancelled"
                item.speed_bps = 0.0
                self._emit_update(item)

    def shutdown(self) -> None:
        with self._lock:
            for item_id in list(self._active_ids):
                ev = self._pause_flags.setdefault(item_id, threading.Event())
                ev.set()

    def _emit_update(self, item: QueueItem) -> None:
        if self._on_item_updated:
            self._on_item_updated(item)

    def _dispatch(self) -> None:
        config = self._get_config()
        limit = max(1, int(config.max_concurrent))
        to_start: list[QueueItem] = []

        with self._lock:
            if len(self._active_ids) >= limit:
                return
            for item_id in self._order:
                if len(self._active_ids) + len(to_start) >= limit:
                    break
                item = self._items.get(item_id)
                if not item or item_id in self._active_ids:
                    continue
                if item.status == DownloadStatus.QUEUED:
                    self._active_ids.add(item_id)
                    self._pause_flags[item_id] = threading.Event()
                    self._cancel_flags[item_id] = threading.Event()
                    to_start.append(item)

        for item in to_start:
            t = threading.Thread(target=self._run_download, args=(item,), daemon=True)
            t.start()

    def _run_download(self, item: QueueItem) -> None:
        config = self._get_config()
        pause_ev = self._pause_flags.setdefault(item.item_id, threading.Event())
        cancel_ev = self._cancel_flags.setdefault(item.item_id, threading.Event())

        final_filepath_box: list[str] = []

        def check_interrupt() -> None:
            if cancel_ev.is_set():
                raise _DownloadCancelled()
            if pause_ev.is_set():
                raise _DownloadPaused()

        def progress_hook(d: dict[str, Any]) -> None:
            check_interrupt()
            st = d.get("status")
            if st == "downloading":
                item.status = DownloadStatus.DOWNLOADING
                downloaded = int(d.get("downloaded_bytes") or 0)
                total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
                item.downloaded_bytes = downloaded
                item.total_bytes = total
                if total > 0:
                    item.progress = max(0.0, min(1.0, downloaded / total))
                item.speed_bps = float(d.get("speed") or 0.0)
                item.eta_seconds = float(d.get("eta") or 0.0)
                item.status_detail = "Downloading"
                self._emit_update(item)
            elif st == "finished":
                fn = d.get("filename")
                if fn:
                    final_filepath_box.append(str(fn))
                item.status = DownloadStatus.POSTPROCESSING
                item.progress = 0.99
                item.speed_bps = 0.0
                item.eta_seconds = 0.0
                item.status_detail = "Processing & converting..."
                self._emit_update(item)

        def postprocessor_hook(d: dict[str, Any]) -> None:
            check_interrupt()
            pp_name = str(d.get("postprocessor") or "Converting")
            st = d.get("status")
            info = d.get("info_dict") or {}
            fp = info.get("filepath") or info.get("_filename")
            if fp:
                final_filepath_box.append(str(fp))
            if st == "started":
                item.status = DownloadStatus.POSTPROCESSING
                item.status_detail = f"Running {pp_name}..."
                self._emit_update(item)

        try:
            item.status = DownloadStatus.DOWNLOADING
            item.status_detail = "Starting download..."
            item.error_message = ""
            self._emit_update(item)

            yt_dlp = _get_yt_dlp()
            is_yt = _is_youtube_url(item.url)
            client_attempts = YOUTUBE_FALLBACK_CLIENTS if is_yt else [None]
            info = None
            last_exc: Optional[Exception] = None

            for attempt_idx, clients in enumerate(client_attempts, start=1):
                check_interrupt()
                opts = build_download_ydl_opts(
                    item,
                    config,
                    progress_hook=progress_hook,
                    postprocessor_hook=postprocessor_hook,
                )
                if clients is not None:
                    ext_args = dict(opts.get("extractor_args") or {})
                    yt_args = dict(ext_args.get("youtube") or {})
                    yt_args["player_client"] = clients
                    ext_args["youtube"] = yt_args
                    opts["extractor_args"] = ext_args

                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        if attempt_idx > 1:
                            try:
                                ydl.cache.remove()
                            except Exception:
                                pass
                        info = ydl.extract_info(item.url, download=True)
                    last_exc = None
                    break
                except (_DownloadPaused, _DownloadCancelled):
                    raise
                except Exception as exc:
                    last_exc = exc
                    if is_yt and attempt_idx < len(client_attempts) and _is_retryable_youtube_403(exc):
                        item.status = DownloadStatus.DOWNLOADING
                        item.status_detail = (
                            f"YouTube returned 403 — retrying fallback client ({attempt_idx + 1}/{len(client_attempts)})..."
                        )
                        self._emit_update(item)
                        continue
                    raise

            if last_exc is not None:
                raise last_exc

            check_interrupt()

            # Resolve final output filepath reliably
            resolved_path = ""
            if info:
                if not item.title and info.get("title"):
                    item.title = str(info["title"])
                if not item.uploader and (info.get("uploader") or info.get("channel")):
                    item.uploader = str(info.get("uploader") or info.get("channel"))
                if not item.video_id and info.get("id"):
                    item.video_id = str(info["id"])
                if not item.duration and info.get("duration"):
                    item.duration = float(info["duration"])
                if not item.thumbnail_url and info.get("thumbnail"):
                    item.thumbnail_url = str(info["thumbnail"])

                req_dls = info.get("requested_downloads") or []
                if req_dls and isinstance(req_dls[0], dict) and req_dls[0].get("filepath"):
                    resolved_path = str(req_dls[0]["filepath"])
                elif info.get("filepath"):
                    resolved_path = str(info["filepath"])

            if not resolved_path or not os.path.exists(resolved_path):
                for cand in reversed(final_filepath_box):
                    if cand and os.path.exists(cand):
                        resolved_path = cand
                        break

            # Apply custom tag overrides from Tag Editor if present
            if resolved_path and os.path.exists(resolved_path) and item.tags.has_overrides():
                item.status = DownloadStatus.POSTPROCESSING
                item.status_detail = "Writing custom tags..."
                self._emit_update(item)
                write_tags(resolved_path, item.tags)

            # Download thumbnail into cache if still missing
            if item.thumbnail_url and not item.thumbnail_path:
                item.thumbnail_path = download_thumbnail(item.thumbnail_url, item.video_id or item.url)

            filesize = os.path.getsize(resolved_path) if resolved_path and os.path.exists(resolved_path) else item.total_bytes
            item.filepath = resolved_path
            item.total_bytes = filesize
            item.downloaded_bytes = filesize
            item.progress = 1.0
            item.speed_bps = 0.0
            item.eta_seconds = 0.0
            item.status = DownloadStatus.COMPLETED
            item.status_detail = "Completed"

            self._db.add_history(
                url=item.url,
                video_id=item.video_id,
                title=item.display_title(),
                uploader=item.uploader,
                media_type=item.media_type.value,
                output_format=item.output_format,
                quality=item.quality,
                filepath=resolved_path,
                filesize=filesize,
                duration=item.duration,
                thumbnail_url=item.thumbnail_url,
            )

            with self._lock:
                self._batch_completed += 1

        except _DownloadPaused:
            item.status = DownloadStatus.PAUSED
            item.speed_bps = 0.0
            item.eta_seconds = 0.0
            item.status_detail = "Paused"
        except _DownloadCancelled:
            item.status = DownloadStatus.CANCELLED
            item.speed_bps = 0.0
            item.eta_seconds = 0.0
            item.status_detail = "Cancelled"
        except Exception as exc:
            item.status = DownloadStatus.ERROR
            item.speed_bps = 0.0
            item.eta_seconds = 0.0
            msg = str(exc).replace("ERROR: ", "").strip()
            if _is_youtube_url(item.url) and _is_retryable_youtube_403(exc):
                hint = "Tip: Open Preferences → Downloads & Network to update yt-dlp and install Deno (or enable browser cookies)."
                item.error_message = f"{msg}\n\n{hint}"
                item.status_detail = "YouTube 403 Forbidden — update yt-dlp & install Deno in Preferences"
            else:
                item.error_message = msg
                item.status_detail = f"Error: {msg[:120]}"
            with self._lock:
                self._batch_failed += 1
        finally:
            self._emit_update(item)
            notify_idle: Optional[tuple[int, int]] = None
            with self._lock:
                self._active_ids.discard(item.item_id)
                still_queued = any(
                    self._items[i].status == DownloadStatus.QUEUED
                    for i in self._order
                    if i in self._items
                )
                if not self._active_ids and not still_queued and self._batch_active:
                    notify_idle = (self._batch_completed, self._batch_failed)
                    self._batch_completed = 0
                    self._batch_failed = 0
                    self._batch_active = False

            self._dispatch()
            if notify_idle and self._on_queue_idle:
                self._on_queue_idle(*notify_idle)
