#!/usr/bin/env python3
"""Download official Win64 runtime bundles (Python 3.12 embed, PySide6, shiboken6, ffmpeg, deno)."""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / "build" / "win64_cache"

PYTHON_EMBED_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
DENO_WIN_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
FFMPEG_WIN_URL = "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"


def _download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 10_000:
        print(f"    [cached] {dest.name}")
        return
    print(f"    Downloading {dest.name} from {url}...")
    req = urllib.request.Request(url, headers={"User-Agent": "MediaDownloader-Builder/1.0"})
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)
    tmp.replace(dest)
    print(f"    Saved {dest.name} ({dest.stat().st_size / (1024 * 1024):.1f} MB)")


def _find_pypi_win64_wheel(package: str, version: str | None = None) -> tuple[str, str, str]:
    api_url = f"https://pypi.org/pypi/{package}/{version}/json" if version else f"https://pypi.org/pypi/{package}/json"
    req = urllib.request.Request(api_url, headers={"User-Agent": "MediaDownloader-Builder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    ver = data["info"]["version"]
    for file_info in data["urls"]:
        fn = file_info["filename"]
        if fn.endswith("-win_amd64.whl") and ("abi3" in fn or "cp312" in fn):
            return ver, fn, file_info["url"]
    raise RuntimeError(f"Could not find win_amd64 wheel for {package} {ver}")


def main() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # Reuse yt-dlp from appimage_cache if present
    appimg_ytdlp = ROOT_DIR / "build" / "appimage_cache" / "yt-dlp"
    ytdlp_dst = CACHE_DIR / "yt-dlp"
    if appimg_ytdlp.exists() and not ytdlp_dst.exists():
        shutil.copy2(appimg_ytdlp, ytdlp_dst)
        print("    [reused] yt-dlp from appimage_cache")
    else:
        _download(YTDLP_URL, ytdlp_dst)

    _download(PYTHON_EMBED_URL, CACHE_DIR / "python-3.12-embed-amd64.zip")
    _download(DENO_WIN_URL, CACHE_DIR / "deno-win64.zip")
    _download(FFMPEG_WIN_URL, CACHE_DIR / "ffmpeg-win64.zip")

    ps_ver, ps_fn, ps_url = _find_pypi_win64_wheel("PySide6-Essentials")
    _download(ps_url, CACHE_DIR / "PySide6_Essentials-win_amd64.whl")
    sh_ver, sh_fn, sh_url = _find_pypi_win64_wheel("shiboken6", version=ps_ver)
    _download(sh_url, CACHE_DIR / "shiboken6-win_amd64.whl")

    manifest = {
        "python": "3.12.10",
        "pyside6": ps_ver,
        "pyside6_wheel": ps_fn,
        "shiboken6": sh_ver,
        "shiboken6_wheel": sh_fn,
    }
    (CACHE_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"==> Win64 cache ready (Python 3.12.10, PySide6 {ps_ver}, ffmpeg, deno, yt-dlp).")


if __name__ == "__main__":
    main()
