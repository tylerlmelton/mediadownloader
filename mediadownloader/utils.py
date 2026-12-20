"""Utility helpers for MediaDownloader."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from mediadownloader import APP_ID, APP_NAME, DESCRIPTION
from mediadownloader.config import get_cache_dir

URL_REGEX = re.compile(r"(?:https?|ytd)://[^\s<>\"'\]\)]+", re.IGNORECASE)

CLIPBOARD_MEDIA_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "music.youtube.com",
    "vimeo.com",
    "soundcloud.com",
    "bandcamp.com",
    "twitch.tv",
    "dailymotion.com",
    "dai.ly",
    "tiktok.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "reddit.com",
    "v.redd.it",
    "facebook.com",
    "fb.watch",
    "rumble.com",
    "bilibili.com",
    "kick.com",
    "mixcloud.com",
    "audiomack.com",
    "odysee.com",
    "bitchute.com",
    "peer.tube",
    "rutube.ru",
    "vk.com",
)


def format_bytes(num: float | int) -> str:
    n = float(num or 0)
    if n <= 0:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024.0:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def format_speed(bps: float | int) -> str:
    if not bps or bps <= 0:
        return ""
    return f"{format_bytes(bps)}/s"


def format_duration(seconds: float | int) -> str:
    total = int(seconds or 0)
    if total <= 0:
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_eta(seconds: float | int) -> str:
    total = int(seconds or 0)
    if total <= 0:
        return ""
    if total < 60:
        return f"{total}s"
    m, s = divmod(total, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


def normalize_url(url: str) -> str:
    u = url.strip().strip(".,;)")
    if u.lower().startswith("ytd://"):
        u = "https://" + u[6:]
    return u


def extract_urls_from_text(text: str) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in URL_REGEX.findall(text):
        u = normalize_url(match)
        if u and u not in seen:
            seen.add(u)
            found.append(u)
    return found


def is_valid_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(normalize_url(url))
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def is_known_media_url(url: str) -> bool:
    """Used by automatic clipboard monitoring to avoid capturing arbitrary web links."""
    try:
        parsed = urllib.parse.urlparse(normalize_url(url))
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        if not host:
            return False
        for dom in CLIPBOARD_MEDIA_DOMAINS:
            if host == dom or host.endswith("." + dom):
                return True
        return False
    except Exception:
        return False


def get_domain_label(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        for prefix in ("www.", "m.", "music."):
            if host.startswith(prefix):
                host = host[len(prefix):]
        return host
    except Exception:
        return ""


def subprocess_no_window_kwargs() -> dict[str, Any]:
    """Return subprocess kwargs that suppress console windows on Windows."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def find_asset(relative_name: str) -> Optional[Path]:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / relative_name)
    home_env = os.environ.get("MEDIADOWNLOADER_HOME")
    if home_env:
        candidates.append(Path(home_env) / "assets" / relative_name)
    appdir = os.environ.get("APPDIR")
    if appdir:
        candidates.append(Path(appdir) / "usr" / "share" / "mediadownloader" / relative_name)
    candidates.extend(
        [
            Path(__file__).resolve().parent.parent / "assets" / relative_name,
            Path("/usr/share/mediadownloader") / relative_name,
            Path("/usr/local/share/mediadownloader") / relative_name,
        ]
    )
    for c in candidates:
        if c.exists():
            return c
    return None


def download_thumbnail(url: str, cache_key: str = "") -> str:
    """Download and cache a thumbnail locally; returns local path or empty string."""
    if not url or not is_valid_http_url(url):
        return ""
    thumbs_dir = get_cache_dir() / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256((cache_key or url).encode("utf-8")).hexdigest()[:20]
    ext = ".jpg"
    lower_path = urllib.parse.urlparse(url).path.lower()
    for cand in (".png", ".webp", ".jpeg", ".jpg"):
        if lower_path.endswith(cand):
            ext = ".jpg" if cand == ".jpeg" else cand
            break
    target = thumbs_dir / f"{digest}{ext}"
    if target.exists() and target.stat().st_size > 100:
        return str(target)
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) MediaDownloader/1.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read(2 * 1024 * 1024)
        if len(data) < 100:
            return ""
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return str(target)
    except Exception:
        return ""


def play_completion_sound() -> None:
    sound = find_asset("chime.wav")
    if not sound:
        return
    if sys.platform == "win32":
        try:
            import winsound

            winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception:
            pass
        return
    for player in ("pw-play", "paplay", "aplay"):
        exe = shutil.which(player)
        if exe:
            try:
                subprocess.Popen(
                    [exe, str(sound)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                continue


def open_path(path: str) -> bool:
    if not path or not os.path.exists(path):
        return False
    if sys.platform == "win32":
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False
    exe = shutil.which("xdg-open")
    if not exe:
        return False
    try:
        subprocess.Popen([exe, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def reveal_in_file_manager(filepath: str) -> bool:
    if not filepath:
        return False
    p = Path(filepath)
    if sys.platform == "win32":
        try:
            if p.exists():
                subprocess.Popen(["explorer", f"/select,{os.path.normpath(str(p.resolve()))}"])
                return True
            if p.parent.exists():
                os.startfile(str(p.parent))  # type: ignore[attr-defined]
                return True
        except Exception:
            return False
        return False
    if p.exists():
        # Try D-Bus ShowItems to highlight the exact file in Nemo/Nautilus/Dolphin
        dbus_send = shutil.which("dbus-send")
        if dbus_send:
            try:
                uri = p.resolve().as_uri()
                res = subprocess.run(
                    [
                        dbus_send,
                        "--session",
                        "--dest=org.freedesktop.FileManager1",
                        "--type=method_call",
                        "/org/freedesktop/FileManager1",
                        "org.freedesktop.FileManager1.ShowItems",
                        f"array:string:{uri}",
                        "string:",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )
                if res.returncode == 0:
                    return True
            except Exception:
                pass
        return open_path(str(p.parent))
    if p.parent.exists():
        return open_path(str(p.parent))
    return False


def run_system_complete_action(action: str) -> bool:
    """Run power action when queue completes (suspend/shutdown)."""
    if sys.platform == "win32":
        if action == "suspend":
            cmd = ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
        elif action == "shutdown":
            cmd = ["shutdown", "/s", "/t", "0"]
        else:
            return False
        try:
            subprocess.Popen(cmd, **subprocess_no_window_kwargs())
            return True
        except Exception:
            return False
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return False
    if action == "suspend":
        cmd = [systemctl, "suspend"]
    elif action == "shutdown":
        cmd = [systemctl, "poweroff"]
    else:
        return False
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def get_autostart_desktop_path() -> Path:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return cfg_home / "autostart" / f"{APP_ID}.desktop"


def resolve_executable_path() -> str:
    """Resolve AppImage/Windows launcher, installed /usr/bin/mediadownloader, or local checkout."""
    if sys.platform == "win32":
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        home_env = os.environ.get("MEDIADOWNLOADER_HOME")
        if home_env:
            exe = Path(home_env) / f"{APP_NAME}.exe"
            if exe.exists():
                return f'"{exe}"'
            pyw = Path(home_env) / "python" / "pythonw.exe"
            launcher = Path(home_env) / "launch_win.pyw"
            if pyw.exists() and launcher.exists():
                return f'"{pyw}" "{launcher}"'
        return f'"{sys.executable}" -m mediadownloader.win_main'
    appimage = os.environ.get("APPIMAGE")
    if appimage and Path(appimage).exists():
        return appimage
    installed = Path("/usr/bin/mediadownloader")
    if installed.exists():
        return str(installed)
    local = Path(__file__).resolve().parent.parent / "bin" / "mediadownloader"
    if local.exists():
        return str(local)
    return "mediadownloader"


def sync_autostart_entry(enabled: bool, *, start_hidden: bool = False) -> tuple[bool, str]:
    """Create, update, or remove startup registration (Windows Registry Run key or XDG autostart)."""
    if sys.platform == "win32":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    cmd = resolve_executable_path()
                    if start_hidden:
                        cmd = f"{cmd} --minimized"
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, APP_NAME)
                    except FileNotFoundError:
                        pass
            return True, ""
        except Exception as exc:
            return False, str(exc)

    path = get_autostart_desktop_path()
    try:
        if not enabled:
            if path.exists():
                path.unlink()
            return True, ""

        path.parent.mkdir(parents=True, exist_ok=True)
        exe = resolve_executable_path()
        exec_line = f"{exe} --minimized" if start_hidden else exe
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            f"Comment={DESCRIPTION}\n"
            f"Exec={exec_line}\n"
            f"Icon={APP_ID}\n"
            "Terminal=false\n"
            "Categories=Network;FileTransfer;\n"
            "StartupNotify=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        path.write_text(content, encoding="utf-8")
        return True, ""
    except Exception as exc:
        return False, str(exc)
