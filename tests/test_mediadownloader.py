"""Comprehensive test suite for MediaDownloader."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mediadownloader.config import AppConfig, ConfigManager
from mediadownloader.database import Database
from mediadownloader.downloader import (
    DownloadManager,
    ProbedEntry,
    ProbeResult,
    _is_retryable_youtube_403,
    _is_youtube_url,
    build_download_ydl_opts,
    check_tracked_source,
)
from mediadownloader.engine import detect_js_runtimes, get_ytdlp_version_info
from mediadownloader.metadata import read_tags, write_tags
from mediadownloader.models import DownloadStatus, MediaTags, MediaType, QueueItem
from mediadownloader.utils import (
    extract_urls_from_text,
    format_bytes,
    format_duration,
    format_eta,
    format_speed,
    get_autostart_desktop_path,
    is_known_media_url,
    normalize_url,
    sync_autostart_entry,
)


class TestUtils(unittest.TestCase):
    def test_formatting(self) -> None:
        self.assertEqual(format_bytes(0), "—")
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(5 * 1024 * 1024), "5.0 MB")
        self.assertEqual(format_duration(65), "1:05")
        self.assertEqual(format_duration(3661), "1:01:01")
        self.assertEqual(format_eta(45), "45s")
        self.assertEqual(format_eta(125), "2m 05s")
        self.assertEqual(format_speed(2048), "2.0 KB/s")

    def test_url_extraction_and_normalization(self) -> None:
        text = "Check this: https://youtu.be/dQw4w9WgXcQ and ytd://www.youtube.com/watch?v=abc123!"
        urls = extract_urls_from_text(text)
        self.assertEqual(len(urls), 2)
        self.assertEqual(urls[0], "https://youtu.be/dQw4w9WgXcQ")
        self.assertTrue(urls[1].startswith("https://www.youtube.com/watch?v=abc123"))
        self.assertEqual(normalize_url("ytd://vimeo.com/12345"), "https://vimeo.com/12345")

    def test_known_media_domains(self) -> None:
        self.assertTrue(is_known_media_url("https://www.youtube.com/watch?v=test"))
        self.assertTrue(is_known_media_url("https://youtu.be/test"))
        self.assertTrue(is_known_media_url("https://soundcloud.com/artist/track"))
        self.assertFalse(is_known_media_url("https://example.com/article"))
        self.assertFalse(is_known_media_url("not-a-url"))

    def test_autostart_desktop_entry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": td}):
                ok, err = sync_autostart_entry(True, start_hidden=False)
                self.assertTrue(ok, err)
                p = get_autostart_desktop_path()
                self.assertTrue(p.exists())
                txt = p.read_text(encoding="utf-8")
                self.assertIn("X-GNOME-Autostart-enabled=true", txt)
                self.assertNotIn("--minimized", txt)

                ok, err = sync_autostart_entry(True, start_hidden=True)
                self.assertTrue(ok, err)
                self.assertIn("--minimized", p.read_text(encoding="utf-8"))

                ok, err = sync_autostart_entry(False)
                self.assertTrue(ok, err)
                self.assertFalse(p.exists())

    def test_win32_backend_paths_and_autostart_mock(self) -> None:
        from mediadownloader.config import get_config_dir, get_data_dir
        from mediadownloader.engine import get_managed_deno_path
        from mediadownloader.utils import subprocess_no_window_kwargs

        with tempfile.TemporaryDirectory() as td:
            with mock.patch("sys.platform", "win32"), mock.patch.dict(
                os.environ, {"APPDATA": td, "LOCALAPPDATA": td}, clear=False
            ):
                self.assertEqual(get_config_dir().name, "MediaDownloader")
                self.assertEqual(get_data_dir().name, "Data")
                self.assertTrue(str(get_managed_deno_path()).endswith("deno.exe"))
                self.assertIn("creationflags", subprocess_no_window_kwargs())


class TestConfigAndDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_config_roundtrip(self) -> None:
        cfg_path = self.tmp_dir / "config.json"
        mgr = ConfigManager(cfg_path)
        mgr.config.media_type = "audio"
        mgr.config.audio_format = "flac"
        mgr.config.speed_limit_enabled = True
        mgr.config.speed_limit_kbps = 2048
        mgr.config.cookies_browser = "firefox"
        mgr.save()

        mgr2 = ConfigManager(cfg_path)
        self.assertEqual(mgr2.config.media_type, "audio")
        self.assertEqual(mgr2.config.audio_format, "flac")
        self.assertTrue(mgr2.config.speed_limit_enabled)
        self.assertEqual(mgr2.config.speed_limit_kbps, 2048)
        self.assertEqual(mgr2.config.cookies_browser, "firefox")

    def test_history_crud_and_export(self) -> None:
        db = Database(self.tmp_dir / "test.db")
        try:
            hid = db.add_history(
                url="https://youtu.be/vid1",
                video_id="vid1",
                title="Sample Video",
                uploader="TestChannel",
                media_type="video",
                output_format="mp4",
                quality="1080",
                filepath="/tmp/sample.mp4",
                filesize=123456,
                duration=90.0,
            )
            self.assertGreater(hid, 0)
            self.assertTrue(db.has_downloaded(video_id="vid1"))
            self.assertTrue(db.has_downloaded(url="https://youtu.be/vid1"))
            self.assertFalse(db.has_downloaded(video_id="missing"))

            found = db.list_history(search="Sample", media_type="video")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].title, "Sample Video")
            self.assertEqual(len(db.list_history(media_type="audio")), 0)

            csv_out = self.tmp_dir / "hist.csv"
            json_out = self.tmp_dir / "hist.json"
            txt_out = self.tmp_dir / "hist.txt"
            self.assertEqual(db.export_history(csv_out, "csv"), 1)
            self.assertEqual(db.export_history(json_out, "json"), 1)
            self.assertEqual(db.export_history(txt_out, "txt"), 1)
            self.assertEqual(len(json.loads(json_out.read_text())), 1)

            db.delete_history(hid)
            self.assertEqual(len(db.list_history()), 0)
        finally:
            db.close()

    def test_queue_persistence(self) -> None:
        db = Database(self.tmp_dir / "queue.db")
        try:
            item = QueueItem(
                url="https://youtu.be/q1",
                video_id="q1",
                title="Queued Song",
                media_type=MediaType.AUDIO,
                output_format="mp3",
                quality="320",
                status=DownloadStatus.DOWNLOADING,
                tags=MediaTags(title="Custom Title", artist="Custom Artist"),
            )
            db.save_queue([item])
            restored = db.load_queue()
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0].status, DownloadStatus.PAUSED)
            self.assertEqual(restored[0].tags.artist, "Custom Artist")
        finally:
            db.close()

    def test_channel_tracking_diff(self) -> None:
        db = Database(self.tmp_dir / "track.db")
        try:
            sid = db.add_tracked_source(
                url="https://youtube.com/@demo/videos",
                title="Demo",
                media_type="video",
                output_format="mp4",
                quality="1080",
            )
            src = db.get_tracked_source(sid)
            assert src is not None

            initial_probe = ProbeResult(
                source_url=src.url,
                is_playlist=True,
                playlist_title="Demo Channel",
                entries=[
                    ProbedEntry(url="https://youtu.be/v1", video_id="v1", title="Video 1"),
                    ProbedEntry(url="https://youtu.be/v2", video_id="v2", title="Video 2"),
                ],
            )
            cfg = AppConfig()
            with mock.patch("mediadownloader.downloader.probe_url", return_value=initial_probe):
                new_entries, title, err = check_tracked_source(src, cfg, db, seed_only=True)
            self.assertEqual(err, "")
            self.assertEqual(title, "Demo Channel")
            self.assertEqual(len(new_entries), 0)

            updated_probe = ProbeResult(
                source_url=src.url,
                is_playlist=True,
                playlist_title="Demo Channel",
                entries=[
                    ProbedEntry(url="https://youtu.be/v3", video_id="v3", title="Video 3"),
                    ProbedEntry(url="https://youtu.be/v2", video_id="v2", title="Video 2"),
                ],
            )
            with mock.patch("mediadownloader.downloader.probe_url", return_value=updated_probe):
                new_entries, _title, err = check_tracked_source(src, cfg, db, seed_only=False)
            self.assertEqual(err, "")
            self.assertEqual([e.video_id for e in new_entries], ["v3"])
        finally:
            db.close()


class TestDownloaderOptionsAndMetadata(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_build_video_and_audio_ydl_opts(self) -> None:
        cfg = AppConfig(
            video_output_dir=str(self.tmp_dir / "vids"),
            audio_output_dir=str(self.tmp_dir / "music"),
            speed_limit_enabled=True,
            speed_limit_kbps=500,
            proxy_url="socks5://127.0.0.1:9050",
            cookies_browser="firefox",
            download_subtitles=True,
            subtitle_langs="en,fr",
            sponsorblock_remove=True,
        )
        v_item = QueueItem(
            url="https://youtu.be/test1",
            media_type=MediaType.VIDEO,
            output_format="mp4",
            quality="1080",
            playlist_title="My Playlist",
        )
        v_opts = build_download_ydl_opts(v_item, cfg)
        self.assertEqual(v_opts["merge_output_format"], "mp4")
        self.assertIn("height<=1080", v_opts["format"])
        self.assertEqual(v_opts["ratelimit"], 500 * 1024)
        self.assertEqual(v_opts["proxy"], "socks5://127.0.0.1:9050")
        self.assertEqual(v_opts["cookiesfrombrowser"], ("firefox",))
        self.assertTrue(v_opts["writesubtitles"])
        self.assertEqual(v_opts["subtitleslangs"], ["en", "fr"])
        self.assertIn("My Playlist", v_opts["outtmpl"])
        pp_keys = [p["key"] for p in v_opts["postprocessors"]]
        self.assertIn("SponsorBlock", pp_keys)
        self.assertIn("FFmpegEmbedSubtitle", pp_keys)

        a_item = QueueItem(
            url="https://youtu.be/test2",
            media_type=MediaType.AUDIO,
            output_format="mp3",
            quality="320",
        )
        a_opts = build_download_ydl_opts(a_item, cfg)
        self.assertEqual(a_opts["format"], "bestaudio/best")
        a_keys = [p["key"] for p in a_opts["postprocessors"]]
        self.assertIn("FFmpegExtractAudio", a_keys)
        self.assertIn("EmbedThumbnail", a_keys)

    def test_ffmpeg_metadata_read_write_roundtrip(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")
        # Generate a tiny 1-second test MP3 with ffmpeg
        mp3_path = self.tmp_dir / "tone.mp3"
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                "-c:a",
                "libmp3lame",
                str(mp3_path),
            ],
            check=True,
        )
        ok, err = write_tags(
            str(mp3_path),
            MediaTags(
                title="Synthetic Chime",
                artist="MediaDownloader Test",
                album="Unit Tests",
                track="1",
                year="2026",
                genre="Electronic",
                comment="Roundtrip check",
            ),
        )
        self.assertTrue(ok, err)
        tags = read_tags(str(mp3_path))
        self.assertEqual(tags.title, "Synthetic Chime")
        self.assertEqual(tags.artist, "MediaDownloader Test")
        self.assertEqual(tags.album, "Unit Tests")
        self.assertEqual(tags.year, "2026")
        self.assertEqual(tags.genre, "Electronic")

    def test_youtube_403_detection_and_fallback_retry(self) -> None:
        self.assertTrue(_is_youtube_url("https://music.youtube.com/watch?v=abc123"))
        self.assertTrue(_is_youtube_url("https://youtu.be/abc123"))
        self.assertFalse(_is_youtube_url("https://vimeo.com/12345"))
        self.assertTrue(_is_retryable_youtube_403(RuntimeError("unable to download video data: HTTP Error 403: Forbidden")))

        ver, src = get_ytdlp_version_info()
        self.assertNotEqual(ver, "")
        self.assertIsInstance(detect_js_runtimes(), dict)

        # Verify DownloadManager retries with fallback YouTube player_client on HTTP 403
        db = Database(self.tmp_dir / "retry.db")
        try:
            cfg = AppConfig(video_output_dir=str(self.tmp_dir / "vids"))
            done_file = self.tmp_dir / "vids" / "test.mp4"
            done_file.parent.mkdir(parents=True, exist_ok=True)
            done_file.write_bytes(b"fake-mp4-data")

            calls: list[dict] = []

            class FakeCache:
                def remove(self) -> None:
                    pass

            class FakeYDL:
                def __init__(self, opts):
                    self.opts = opts
                    self.cache = FakeCache()

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def extract_info(self, url, download=True):
                    calls.append(self.opts)
                    if len(calls) == 1:
                        raise RuntimeError("unable to download video data: HTTP Error 403: Forbidden")
                    return {
                        "id": "abc123",
                        "title": "Man of Valor",
                        "uploader": "TUFCLC",
                        "duration": 180,
                        "requested_downloads": [{"filepath": str(done_file)}],
                    }

            fake_mod = mock.MagicMock()
            fake_mod.YoutubeDL = FakeYDL

            item = QueueItem(url="https://music.youtube.com/watch?v=abc123", media_type=MediaType.VIDEO, output_format="mp4")
            mgr = DownloadManager(config_getter=lambda: cfg, db=db)
            mgr.register_item(item)
            with mock.patch("mediadownloader.downloader._get_yt_dlp", return_value=fake_mod):
                mgr._run_download(item)

            self.assertEqual(len(calls), 2)
            self.assertIn("extractor_args", calls[1])
            self.assertEqual(item.status, DownloadStatus.COMPLETED)
            self.assertEqual(item.filepath, str(done_file))
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
