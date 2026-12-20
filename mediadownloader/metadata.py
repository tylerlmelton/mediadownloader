"""FFmpeg/FFprobe metadata tag reader & writer for audio and video files."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from mediadownloader.models import MediaTags
from mediadownloader.utils import subprocess_no_window_kwargs


def read_tags(filepath: str) -> MediaTags:
    """Read embedded metadata tags from a media file using ffprobe."""
    p = Path(filepath)
    if not p.exists():
        return MediaTags()
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return MediaTags()
    try:
        res = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                str(p),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return MediaTags()
        info = json.loads(res.stdout)
        raw_tags = (info.get("format") or {}).get("tags") or {}
        lower = {k.lower(): str(v) for k, v in raw_tags.items()}
        return MediaTags(
            title=lower.get("title", ""),
            artist=lower.get("artist", lower.get("album_artist", "")),
            album=lower.get("album", ""),
            track=lower.get("track", ""),
            year=lower.get("date", lower.get("year", ""))[:4],
            genre=lower.get("genre", ""),
            comment=lower.get("comment", lower.get("description", "")),
        )
    except Exception:
        return MediaTags()


def write_tags(filepath: str, tags: MediaTags) -> tuple[bool, str]:
    """Write metadata tags (and optional cover art) to a media file via ffmpeg."""
    p = Path(filepath)
    if not p.exists():
        return False, "File does not exist."
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False, "ffmpeg is not installed."

    ext = p.suffix.lower()
    cover = Path(tags.cover_path) if tags.cover_path and Path(tags.cover_path).exists() else None
    supports_cover = ext in (".mp3", ".m4a", ".mp4", ".flac", ".mkv")

    fd, tmp_name = tempfile.mkstemp(prefix=".mediadownloader_tag_", suffix=ext, dir=str(p.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        cmd: list[str] = [ffmpeg, "-y", "-v", "error", "-i", str(p)]
        if cover and supports_cover:
            cmd.extend(["-i", str(cover)])

        if cover and supports_cover:
            if ext in (".mp3", ".flac"):
                cmd.extend(["-map", "0:a", "-map", "1:v", "-c", "copy", "-disposition:v:0", "attached_pic"])
                if ext == ".mp3":
                    cmd.extend(["-id3v2_version", "3", "-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"])
            elif ext in (".m4a", ".mp4"):
                cmd.extend(["-map", "0", "-map", "1:v", "-c", "copy", "-disposition:v:0", "attached_pic"])
            elif ext == ".mkv":
                cmd.extend(["-map", "0", "-c", "copy", "-attach", str(cover), "-metadata:s:t", "mimetype=image/jpeg"])
        else:
            cmd.extend(["-map", "0", "-c", "copy"])

        if ext == ".mp3":
            cmd.extend(["-id3v2_version", "3"])

        tag_pairs = [
            ("title", tags.title),
            ("artist", tags.artist),
            ("album", tags.album),
            ("track", tags.track),
            ("date", tags.year),
            ("genre", tags.genre),
            ("comment", tags.comment),
        ]
        for key, value in tag_pairs:
            if value.strip():
                cmd.extend(["-metadata", f"{key}={value.strip()}"])

        cmd.append(str(tmp_path))

        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, **subprocess_no_window_kwargs())
        if res.returncode != 0:
            err = (res.stderr or "ffmpeg failed to write tags").strip()
            return False, err

        os.replace(tmp_path, p)
        return True, ""
    except Exception as exc:
        return False, str(exc)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
