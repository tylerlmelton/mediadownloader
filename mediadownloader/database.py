"""SQLite database for download history, tracked channels/playlists, and session queue."""

from __future__ import annotations

import csv
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from mediadownloader.config import get_data_dir
from mediadownloader.models import HistoryEntry, QueueItem, TrackedSource


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.path = db_path or (get_data_dir() / "mediadownloader.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS download_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    video_id TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    uploader TEXT DEFAULT '',
                    media_type TEXT NOT NULL,
                    output_format TEXT NOT NULL,
                    quality TEXT DEFAULT '',
                    filepath TEXT DEFAULT '',
                    filesize INTEGER DEFAULT 0,
                    duration REAL DEFAULT 0,
                    thumbnail_url TEXT DEFAULT '',
                    downloaded_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_history_video_id ON download_history(video_id);
                CREATE INDEX IF NOT EXISTS idx_history_url ON download_history(url);

                CREATE TABLE IF NOT EXISTS tracked_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'video',
                    output_format TEXT NOT NULL DEFAULT 'mp4',
                    quality TEXT NOT NULL DEFAULT 'best',
                    auto_download INTEGER NOT NULL DEFAULT 1,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_checked TEXT DEFAULT '',
                    new_count INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS tracked_seen_videos (
                    source_id INTEGER NOT NULL,
                    video_id TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    seen_at TEXT NOT NULL,
                    PRIMARY KEY (source_id, video_id),
                    FOREIGN KEY (source_id) REFERENCES tracked_sources(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS saved_queue (
                    position INTEGER PRIMARY KEY,
                    item_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ── History ──────────────────────────────────────────────────────────

    def add_history(
        self,
        *,
        url: str,
        video_id: str,
        title: str,
        uploader: str,
        media_type: str,
        output_format: str,
        quality: str,
        filepath: str,
        filesize: int,
        duration: float,
        thumbnail_url: str = "",
    ) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO download_history
                (url, video_id, title, uploader, media_type, output_format, quality,
                 filepath, filesize, duration, thumbnail_url, downloaded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    url,
                    video_id or "",
                    title or url,
                    uploader or "",
                    media_type,
                    output_format,
                    quality or "",
                    filepath or "",
                    int(filesize or 0),
                    float(duration or 0.0),
                    thumbnail_url or "",
                    now,
                ),
            )
            return int(cur.lastrowid)

    def has_downloaded(self, url: str = "", video_id: str = "") -> bool:
        with self._lock:
            if video_id:
                row = self._conn.execute(
                    "SELECT 1 FROM download_history WHERE video_id = ? LIMIT 1",
                    (video_id,),
                ).fetchone()
                if row:
                    return True
            if url:
                row = self._conn.execute(
                    "SELECT 1 FROM download_history WHERE url = ? LIMIT 1",
                    (url,),
                ).fetchone()
                if row:
                    return True
            return False

    def list_history(
        self,
        search: str = "",
        media_type: str = "all",
        limit: int = 500,
    ) -> list[HistoryEntry]:
        clauses: list[str] = []
        params: list[object] = []
        if search.strip():
            q = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR uploader LIKE ? OR url LIKE ? OR output_format LIKE ?)")
            params.extend([q, q, q, q])
        if media_type in ("video", "audio"):
            clauses.append("media_type = ?")
            params.append(media_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM download_history {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
        return [
            HistoryEntry(
                id=r["id"],
                url=r["url"],
                video_id=r["video_id"],
                title=r["title"],
                uploader=r["uploader"],
                media_type=r["media_type"],
                output_format=r["output_format"],
                quality=r["quality"],
                filepath=r["filepath"],
                filesize=r["filesize"],
                duration=r["duration"],
                downloaded_at=r["downloaded_at"],
                thumbnail_url=r["thumbnail_url"],
            )
            for r in rows
        ]

    def delete_history(self, entry_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM download_history WHERE id = ?", (entry_id,))

    def clear_history(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM download_history")

    def export_history(self, dest_path: Path, fmt: str = "csv") -> int:
        entries = self.list_history(limit=10000)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        fmt_l = fmt.lower()
        if fmt_l == "json":
            payload = [e.__dict__ for e in entries]
            dest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        elif fmt_l == "txt":
            lines = [
                f"{e.downloaded_at} | {e.title} ({e.output_format}) | {e.url} | {e.filepath}"
                for e in entries
            ]
            dest_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        else:
            with dest_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(
                    [
                        "id",
                        "downloaded_at",
                        "title",
                        "uploader",
                        "media_type",
                        "output_format",
                        "quality",
                        "filesize",
                        "duration",
                        "url",
                        "filepath",
                    ]
                )
                for e in entries:
                    writer.writerow(
                        [
                            e.id,
                            e.downloaded_at,
                            e.title,
                            e.uploader,
                            e.media_type,
                            e.output_format,
                            e.quality,
                            e.filesize,
                            e.duration,
                            e.url,
                            e.filepath,
                        ]
                    )
        return len(entries)

    # ── Tracked Sources (Channels / Playlists) ───────────────────────────

    def add_tracked_source(
        self,
        *,
        url: str,
        title: str,
        media_type: str = "video",
        output_format: str = "mp4",
        quality: str = "best",
        auto_download: bool = True,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO tracked_sources
                (url, title, media_type, output_format, quality, auto_download, enabled)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(url) DO UPDATE SET
                    title = excluded.title,
                    media_type = excluded.media_type,
                    output_format = excluded.output_format,
                    quality = excluded.quality,
                    auto_download = excluded.auto_download
                """,
                (url.strip(), title.strip() or url.strip(), media_type, output_format, quality, int(auto_download)),
            )
            if cur.lastrowid:
                return int(cur.lastrowid)
            row = self._conn.execute("SELECT id FROM tracked_sources WHERE url = ?", (url.strip(),)).fetchone()
            return int(row["id"])

    def list_tracked_sources(self) -> list[TrackedSource]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT s.*, COUNT(v.video_id) AS seen_count
                FROM tracked_sources s
                LEFT JOIN tracked_seen_videos v ON v.source_id = s.id
                GROUP BY s.id
                ORDER BY s.id DESC
                """
            ).fetchall()
        return [
            TrackedSource(
                id=r["id"],
                url=r["url"],
                title=r["title"],
                media_type=r["media_type"],
                output_format=r["output_format"],
                quality=r["quality"],
                auto_download=bool(r["auto_download"]),
                enabled=bool(r["enabled"]),
                last_checked=r["last_checked"] or "",
                new_count=int(r["new_count"] or 0),
                seen_count=int(r["seen_count"] or 0),
            )
            for r in rows
        ]

    def get_tracked_source(self, source_id: int) -> Optional[TrackedSource]:
        for s in self.list_tracked_sources():
            if s.id == source_id:
                return s
        return None

    def update_tracked_source(
        self,
        source_id: int,
        *,
        title: Optional[str] = None,
        enabled: Optional[bool] = None,
        auto_download: Optional[bool] = None,
        last_checked: Optional[str] = None,
        new_count: Optional[int] = None,
    ) -> None:
        sets: list[str] = []
        params: list[object] = []
        if title is not None:
            sets.append("title = ?")
            params.append(title)
        if enabled is not None:
            sets.append("enabled = ?")
            params.append(int(enabled))
        if auto_download is not None:
            sets.append("auto_download = ?")
            params.append(int(auto_download))
        if last_checked is not None:
            sets.append("last_checked = ?")
            params.append(last_checked)
        if new_count is not None:
            sets.append("new_count = ?")
            params.append(int(new_count))
        if not sets:
            return
        params.append(source_id)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE tracked_sources SET {', '.join(sets)} WHERE id = ?", params)

    def delete_tracked_source(self, source_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM tracked_sources WHERE id = ?", (source_id,))

    def get_seen_video_ids(self, source_id: int) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT video_id FROM tracked_seen_videos WHERE source_id = ?",
                (source_id,),
            ).fetchall()
        return {r["video_id"] for r in rows}

    def mark_videos_seen(self, source_id: int, videos: Iterable[tuple[str, str]]) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        added = 0
        with self._lock, self._conn:
            for vid, title in videos:
                if not vid:
                    continue
                cur = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO tracked_seen_videos (source_id, video_id, title, seen_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (source_id, vid, title or "", now),
                )
                added += cur.rowcount
        return added

    # ── Session Queue Persistence ────────────────────────────────────────

    def save_queue(self, items: list[QueueItem]) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM saved_queue")
            for idx, item in enumerate(items):
                self._conn.execute(
                    "INSERT INTO saved_queue (position, item_id, payload_json) VALUES (?, ?, ?)",
                    (idx, item.item_id, json.dumps(item.to_persist_dict())),
                )

    def load_queue(self) -> list[QueueItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM saved_queue ORDER BY position ASC"
            ).fetchall()
        items: list[QueueItem] = []
        for r in rows:
            try:
                items.append(QueueItem.from_persist_dict(json.loads(r["payload_json"])))
            except Exception:
                continue
        return items
