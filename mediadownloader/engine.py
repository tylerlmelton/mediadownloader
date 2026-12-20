"""yt-dlp engine bootstrap, self-updater, and JavaScript runtime discovery/installer."""

from __future__ import annotations

import os
import platform
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from mediadownloader.config import get_data_dir

YTDLP_RELEASE_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
DENO_RELEASE_BASE = "https://github.com/denoland/deno/releases/latest/download"


def get_engine_dir() -> Path:
    d = get_data_dir() / "engine"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_managed_ytdlp_path() -> Path:
    return get_engine_dir() / "yt-dlp"


def get_bundled_ytdlp_path() -> Optional[Path]:
    appdir = os.environ.get("APPDIR")
    if appdir:
        cand = Path(appdir) / "usr" / "share" / "mediadownloader" / "engine" / "yt-dlp"
        if cand.exists():
            return cand
    home_env = os.environ.get("MEDIADOWNLOADER_HOME")
    if home_env:
        cand = Path(home_env) / "engine" / "yt-dlp"
        if cand.exists():
            return cand
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "engine" / "yt-dlp"
        if cand.exists():
            return cand
    local = Path(__file__).resolve().parent.parent / "engine" / "yt-dlp"
    if local.exists():
        return local
    return None


def get_managed_deno_path() -> Path:
    exe = "deno.exe" if sys.platform == "win32" else "deno"
    return get_engine_dir() / "bin" / exe


def activate_managed_ytdlp() -> bool:
    """Prepend user-updated (or AppImage-bundled) yt-dlp zipapp to sys.path before importing yt_dlp."""
    candidates: list[Path] = [get_managed_ytdlp_path()]
    bundled = get_bundled_ytdlp_path()
    if bundled is not None:
        candidates.append(bundled)
    for p in candidates:
        if p.exists() and p.stat().st_size > 100_000 and zipfile.is_zipfile(p):
            p_str = str(p)
            if p_str not in sys.path:
                sys.path.insert(0, p_str)
            return True
    return False


def get_ytdlp_version_info() -> tuple[str, str]:
    """Return (version_string, source_label) for the active yt_dlp module."""
    activate_managed_ytdlp()
    try:
        import yt_dlp

        ver = getattr(yt_dlp.version, "__version__", "unknown")
        mod_file = str(getattr(yt_dlp, "__file__", ""))
        bundled = get_bundled_ytdlp_path()
        if str(get_managed_ytdlp_path()) in mod_file:
            src = "Managed (self-updated)"
        elif bundled is not None and str(bundled) in mod_file:
            src = "Bundled"
        else:
            src = "System package"
        return str(ver), src
    except Exception:
        return "unknown", "Unavailable"


def detect_js_runtimes() -> dict[str, dict[str, Optional[str]]]:
    """Discover installed JavaScript runtimes (deno, node, quickjs, bun) for yt-dlp."""
    found: dict[str, dict[str, Optional[str]]] = {}

    # 1. Deno (check managed bin, AppImage/Windows bundled bin, ~/.deno/bin, and PATH)
    deno_exe = "deno.exe" if sys.platform == "win32" else "deno"
    deno_candidates: list[Path] = [get_managed_deno_path()]
    appdir = os.environ.get("APPDIR")
    if appdir:
        deno_candidates.append(Path(appdir) / "usr" / "bin" / deno_exe)
    home_env = os.environ.get("MEDIADOWNLOADER_HOME")
    if home_env:
        deno_candidates.append(Path(home_env) / "bin" / deno_exe)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        deno_candidates.append(Path(meipass) / "bin" / deno_exe)
    deno_candidates.append(Path.home() / ".deno" / "bin" / deno_exe)
    deno_path = next((str(c) for c in deno_candidates if c.exists() and (sys.platform == "win32" or os.access(c, os.X_OK))), None)
    if not deno_path:
        deno_path = shutil.which("deno")
    if deno_path:
        found["deno"] = {"path": deno_path}

    # 2. Node.js
    node_path = shutil.which("node") or shutil.which("nodejs")
    if node_path:
        found["node"] = {"path": node_path}

    # 3. QuickJS
    qjs_path = shutil.which("qjs") or shutil.which("quickjs")
    if qjs_path:
        found["quickjs"] = {"path": qjs_path}

    # 4. Bun
    bun_candidates = [Path.home() / ".bun" / "bin" / "bun"]
    bun_path = next((str(c) for c in bun_candidates if c.exists() and os.access(c, os.X_OK)), None) or shutil.which("bun")
    if bun_path:
        found["bun"] = {"path": bun_path}

    return found


def js_runtime_summary() -> str:
    runtimes = detect_js_runtimes()
    if not runtimes:
        return "None found (recommended for YouTube)"
    parts = [f"{name} ({info['path']})" for name, info in runtimes.items()]
    return ", ".join(parts)


def reload_ytdlp_module() -> str:
    """Reload yt_dlp in-process so a freshly downloaded engine takes effect immediately."""
    activate_managed_ytdlp()
    to_remove = [name for name in list(sys.modules) if name == "yt_dlp" or name.startswith("yt_dlp.") or name == "yt_dlp_ejs" or name.startswith("yt_dlp_ejs.")]
    for name in to_remove:
        sys.modules.pop(name, None)
    import yt_dlp

    return str(getattr(yt_dlp.version, "__version__", "unknown"))


def update_ytdlp_engine() -> tuple[bool, str]:
    """Download the latest official yt-dlp standalone zipapp into MediaDownloader's engine directory."""
    target = get_managed_ytdlp_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ytdlp_dl_", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        req = urllib.request.Request(
            YTDLP_RELEASE_URL,
            headers={"User-Agent": "MediaDownloader/1.0 (+https://github.com/tylerlmelton/mediadownloader)"},
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            with tmp_path.open("wb") as out:
                shutil.copyfileobj(resp, out)

        if tmp_path.stat().st_size < 500_000 or not zipfile.is_zipfile(tmp_path):
            return False, "Downloaded file is not a valid yt-dlp archive."

        tmp_path.chmod(tmp_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp_path, target)

        new_ver = reload_ytdlp_module()
        return True, f"Updated yt-dlp to {new_ver}."
    except Exception as exc:
        return False, f"Failed to update yt-dlp: {exc}"
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def install_managed_deno() -> tuple[bool, str]:
    """Download the official Deno binary into MediaDownloader's private engine bin dir."""
    machine = platform.machine().lower()
    if sys.platform == "win32":
        if machine in ("amd64", "x86_64"):
            asset = "deno-x86_64-pc-windows-msvc.zip"
            inner_name = "deno.exe"
        else:
            return False, f"Unsupported Windows architecture for automatic Deno install: {machine}"
    elif machine in ("x86_64", "amd64"):
        asset = "deno-x86_64-unknown-linux-gnu.zip"
        inner_name = "deno"
    elif machine in ("aarch64", "arm64"):
        asset = "deno-aarch64-unknown-linux-gnu.zip"
        inner_name = "deno"
    else:
        return False, f"Unsupported CPU architecture for automatic Deno install: {machine}"

    target = get_managed_deno_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_zip_name = tempfile.mkstemp(prefix=".deno_dl_", suffix=".zip", dir=str(target.parent))
    os.close(fd)
    tmp_zip = Path(tmp_zip_name)
    tmp_bin = target.with_suffix(".tmp")

    try:
        req = urllib.request.Request(
            f"{DENO_RELEASE_BASE}/{asset}",
            headers={"User-Agent": "MediaDownloader/1.0 (+https://github.com/tylerlmelton/mediadownloader)"},
        )
        with urllib.request.urlopen(req, timeout=90) as resp:
            with tmp_zip.open("wb") as out:
                shutil.copyfileobj(resp, out)

        with zipfile.ZipFile(tmp_zip, "r") as zf:
            if inner_name not in zf.namelist():
                return False, f"{inner_name} not found inside downloaded archive."
            with zf.open(inner_name) as src, tmp_bin.open("wb") as dst:
                shutil.copyfileobj(src, dst)

        if sys.platform != "win32":
            tmp_bin.chmod(0o755)
        os.replace(tmp_bin, target)
        return True, f"Installed Deno JS runtime to {target}."
    except Exception as exc:
        return False, f"Failed to install Deno: {exc}"
    finally:
        for p in (tmp_zip, tmp_bin):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
