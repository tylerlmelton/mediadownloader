#!/usr/bin/env python3
"""Assemble self-contained portable Windows 11 x64 MediaDownloader ZIP directly from Linux.

Bundles:
- Official Python 3.12 embeddable (win_amd64)
- Official PySide6-Essentials + shiboken6 (win_amd64, including Qt 6.12 windows11 style plugin)
- Official yt-dlp/FFmpeg-Builds ffmpeg.exe + ffprobe.exe
- Official Deno for Windows (deno.exe)
- Latest official yt-dlp standalone zipapp
- MediaDownloader backend + native Windows 11 Fluent UI + multi-res .ico + chime.wav
- Zero-console launcher (MediaDownloader.vbs), CLI launcher (MediaDownloader.bat),
  and one-click Desktop/Start Menu shortcut creator (Create Shortcuts.vbs)
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import mediadownloader  # noqa: E402

APP_ID = mediadownloader.APP_ID
APP_NAME = mediadownloader.APP_NAME
VERSION = mediadownloader.VERSION

CACHE_DIR = ROOT_DIR / "build" / "win64_cache"
STAGE_DIR = ROOT_DIR / "build" / "win64_stage" / APP_NAME
DIST_DIR = ROOT_DIR / "dist"
OUT_ZIP = DIST_DIR / f"{APP_NAME}-{VERSION}-win64.zip"
OUT_SETUP = DIST_DIR / f"{APP_NAME}-{VERSION}-Setup.exe"

LAUNCH_PYW = """\"\"\"Zero-console Windows 11 entry script for portable MediaDownloader.\"\"\"

import os
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent
os.environ["MEDIADOWNLOADER_HOME"] = str(HOME)
os.environ["PATH"] = str(HOME / "bin") + os.pathsep + os.environ.get("PATH", "")

if str(HOME) not in sys.path:
    sys.path.insert(0, str(HOME))

from mediadownloader.win_main import main

if __name__ == "__main__":
    raise SystemExit(main())
"""

LAUNCHER_VBS = '''' Launch MediaDownloader on Windows 11 with no console window
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = dir & "\\python\\pythonw.exe"
script = dir & "\\launch_win.pyw"

args = ""
For i = 0 To WScript.Arguments.Count - 1
    args = args & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next

sh.CurrentDirectory = dir
sh.Run Chr(34) & pyw & Chr(34) & " " & Chr(34) & script & Chr(34) & args, 0, False
'''

LAUNCHER_BAT = """@echo off
setlocal
set "APP_HOME=%~dp0"
if "%APP_HOME:~-1%"=="\\" set "APP_HOME=%APP_HOME:~0,-1%"
set "MEDIADOWNLOADER_HOME=%APP_HOME%"
set "PATH=%APP_HOME%\\bin;%PATH%"
"%APP_HOME%\\python\\python.exe" "%APP_HOME%\\launch_win.pyw" %*
"""

CREATE_SHORTCUTS_VBS = '''' Creates Desktop and Start Menu shortcuts for MediaDownloader.exe
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
exe = dir & "\\MediaDownloader.exe"

Sub MakeShortcut(lnkPath)
    Set lnk = sh.CreateShortcut(lnkPath)
    lnk.TargetPath = exe
    lnk.WorkingDirectory = dir
    lnk.IconLocation = exe & ",0"
    lnk.Description = "MediaDownloader - Video & Audio Downloader"
    lnk.Save
End Sub

desktopDir = sh.SpecialFolders("Desktop")
MakeShortcut desktopDir & "\\MediaDownloader.lnk"

programsDir = sh.SpecialFolders("Programs")
MakeShortcut programsDir & "\\MediaDownloader.lnk"

MsgBox "Created MediaDownloader shortcuts on your Desktop and Start Menu!", vbInformation, "MediaDownloader"
'''

README_WIN = f"""{APP_NAME} {VERSION} for Windows 11 (Portable 64-bit)
=====================================================

Quick Start
-----------
1. Extract this entire "{APP_NAME}" folder to a permanent location
   (for example: C:\\Users\\<you>\\Apps\\{APP_NAME}).
2. Double-click "MediaDownloader.exe" to launch (you can also pin it
   directly to your Windows 11 taskbar or Start Menu).
3. Optional: Double-click "Create Shortcuts.vbs" to add Desktop and
   Start Menu shortcuts automatically.

What's Bundled Inside
---------------------
- Native 64-bit MediaDownloader.exe launcher (zero console window, embedded icon)
- Python 3.12 (embeddable Windows x64 runtime)
- Qt 6 / PySide6 with native Windows 11 Fluent Design & dark/light titlebar
- Latest yt-dlp (and you can update it anytime in Settings -> Downloads & Network)
- Deno JavaScript runtime (deno.exe) for YouTube compatibility
- FFmpeg & FFprobe (ffmpeg.exe, ffprobe.exe)

CLI / Debug Mode
----------------
Run "MediaDownloader.bat --version" or "MediaDownloader.bat --minimized"
from PowerShell or Command Prompt to pass flags or see console output.

Settings & Data Locations
-------------------------
- Settings:  %APPDATA%\\MediaDownloader\\config.json
- History:   %LOCALAPPDATA%\\MediaDownloader\\Data\\mediadownloader.db
- Defaults:  %USERPROFILE%\\Videos\\MediaDownloader and %USERPROFILE%\\Music\\MediaDownloader
"""

# Safe-to-skip PySide6 developer/QML files not used by our Widgets GUI
SKIP_PYSIDE_PREFIXES = (
    "PySide6/qml/",
    "PySide6/include/",
    "PySide6/typesystems/",
    "PySide6/translations/",
    "PySide6/examples/",
    "PySide6/scripts/",
    "PySide6/Qt6Designer",
    "PySide6/Qt6Qml",
    "PySide6/Qt6Quick",
    "PySide6/Qt6Help",
    "PySide6/Qt6Labs",
    "PySide6/Qt6Lottie",
)


def _should_skip_pyside_member(name: str) -> bool:
    if name.endswith(".exe") or name.endswith(".pyi") or ".dist-info/" in name:
        return True
    return any(name.startswith(p) for p in SKIP_PYSIDE_PREFIXES)


def main() -> None:
    required = [
        CACHE_DIR / "python-3.12-embed-amd64.zip",
        CACHE_DIR / "PySide6_Essentials-win_amd64.whl",
        CACHE_DIR / "shiboken6-win_amd64.whl",
        CACHE_DIR / "ffmpeg-win64.zip",
        CACHE_DIR / "deno-win64.zip",
        CACHE_DIR / "yt-dlp",
    ]
    for f in required:
        if not f.exists():
            raise SystemExit(f"Missing cached Win64 bundle: {f}. Run packaging/fetch_win64_deps.py first.")

    print("==> Generating icons (.ico, .png) & chime.wav...")
    subprocess.run([sys.executable, str(ROOT_DIR / "assets" / "generate_assets.py")], check=True)

    print(f"==> Staging Windows 11 portable tree at {STAGE_DIR}...")
    if STAGE_DIR.parent.exists():
        shutil.rmtree(STAGE_DIR.parent)

    py_dir = STAGE_DIR / "python"
    site_dir = py_dir / "Lib" / "site-packages"
    bin_dir = STAGE_DIR / "bin"
    engine_dir = STAGE_DIR / "engine"
    assets_dir = STAGE_DIR / "assets"
    for d in (py_dir, site_dir, bin_dir, engine_dir, assets_dir / "icons" / "hicolor" / "256x256" / "apps"):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Extract Python 3.12 embeddable & configure ._pth
    with zipfile.ZipFile(CACHE_DIR / "python-3.12-embed-amd64.zip", "r") as zf:
        zf.extractall(py_dir)
    pth_files = list(py_dir.glob("python*._pth"))
    if not pth_files:
        raise SystemExit("python*._pth not found in embeddable zip!")
    pth_files[0].write_text(
        "python312.zip\n.\nLib\\site-packages\n..\nimport site\n",
        encoding="utf-8",
    )

    # 2. Extract shiboken6 + PySide6_Essentials win_amd64 wheels into Lib/site-packages
    extracted_qt = 0
    with zipfile.ZipFile(CACHE_DIR / "shiboken6-win_amd64.whl", "r") as zf:
        for member in zf.namelist():
            if ".dist-info/" in member or member.endswith(".pyi"):
                continue
            zf.extract(member, site_dir)
            extracted_qt += 1

    with zipfile.ZipFile(CACHE_DIR / "PySide6_Essentials-win_amd64.whl", "r") as zf:
        for member in zf.namelist():
            if _should_skip_pyside_member(member):
                continue
            zf.extract(member, site_dir)
            extracted_qt += 1
    print(f"    Extracted PySide6 + shiboken6 ({extracted_qt} files)")

    # 3. Extract ffmpeg.exe + ffprobe.exe (skip ffplay.exe to save ~50MB)
    with zipfile.ZipFile(CACHE_DIR / "ffmpeg-win64.zip", "r") as zf:
        for member in zf.namelist():
            if member.endswith("/ffmpeg.exe") or member.endswith("/ffprobe.exe"):
                out_name = Path(member).name
                with zf.open(member) as src, (bin_dir / out_name).open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)

    # 4. Extract deno.exe and copy yt-dlp
    with zipfile.ZipFile(CACHE_DIR / "deno-win64.zip", "r") as zf:
        with zf.open("deno.exe") as src, (bin_dir / "deno.exe").open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
    shutil.copy2(CACHE_DIR / "yt-dlp", engine_dir / "yt-dlp")
    print("    Bundled ffmpeg.exe, ffprobe.exe, deno.exe, and yt-dlp")

    # 5. Copy MediaDownloader package (excluding Linux GTK4 ui/ and Linux main.py)
    shutil.copytree(
        ROOT_DIR / "mediadownloader",
        STAGE_DIR / "mediadownloader",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "ui", "main.py"),
    )

    # 6. Copy Windows assets (.ico, 256px PNG, chime.wav)
    shutil.copy2(ROOT_DIR / "assets" / "chime.wav", assets_dir / "chime.wav")
    shutil.copy2(ROOT_DIR / "assets" / "icons" / "mediadownloader.ico", assets_dir / "icons" / "mediadownloader.ico")
    shutil.copy2(
        ROOT_DIR / "assets" / "icons" / "hicolor" / "256x256" / "apps" / f"{APP_ID}.png",
        assets_dir / "icons" / "hicolor" / "256x256" / "apps" / f"{APP_ID}.png",
    )

    # 7. Cross-compile native 64-bit Windows MediaDownloader.exe launcher
    launcher_dir = ROOT_DIR / "packaging" / "win_launcher"
    mingw_gcc = shutil.which("x86_64-w64-mingw32-gcc")
    mingw_windres = shutil.which("x86_64-w64-mingw32-windres")
    if mingw_gcc and mingw_windres:
        print("==> Cross-compiling native 64-bit MediaDownloader.exe...")
        res_obj = ROOT_DIR / "build" / "launcher_res.o"
        exe_out = STAGE_DIR / f"{APP_NAME}.exe"
        subprocess.run(
            [mingw_windres, "launcher.rc", "-O", "coff", "-o", str(res_obj)],
            cwd=str(launcher_dir),
            check=True,
        )
        subprocess.run(
            [
                mingw_gcc,
                "-O2",
                "-Wall",
                "-Wextra",
                "-mwindows",
                "-municode",
                "-static-libgcc",
                "-s",
                "launcher.c",
                str(res_obj),
                "-o",
                str(exe_out),
            ],
            cwd=str(launcher_dir),
            check=True,
        )
        print(f"    Compiled {exe_out.name} ({exe_out.stat().st_size // 1024} KB)")
    else:
        print("    [warning] x86_64-w64-mingw32-gcc not found; falling back to MediaDownloader.vbs")
        (STAGE_DIR / "MediaDownloader.vbs").write_bytes(LAUNCHER_VBS.replace("\n", "\r\n").encode("utf-8"))

    # 8. Write Windows entry script, CLI launcher, licenses & README (CRLF line endings for .bat/.vbs/.txt)
    (STAGE_DIR / "launch_win.pyw").write_text(LAUNCH_PYW, encoding="utf-8")
    (STAGE_DIR / "MediaDownloader.bat").write_bytes(LAUNCHER_BAT.replace("\n", "\r\n").encode("utf-8"))
    (STAGE_DIR / "Create Shortcuts.vbs").write_bytes(CREATE_SHORTCUTS_VBS.replace("\n", "\r\n").encode("utf-8"))
    (STAGE_DIR / "README-Windows.txt").write_bytes(README_WIN.replace("\n", "\r\n").encode("utf-8"))
    shutil.copy2(ROOT_DIR / "LICENSE", STAGE_DIR / "LICENSE.txt")
    shutil.copy2(ROOT_DIR / "THIRD-PARTY-LICENSES.md", STAGE_DIR / "THIRD-PARTY-LICENSES.md")

    # 8. Compress into dist/MediaDownloader-1.0.0-win64.zip
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_ZIP.exists():
        OUT_ZIP.unlink()

    print(f"==> Compressing {OUT_ZIP.name}...")
    base_root = STAGE_DIR.parent
    file_count = 0
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(STAGE_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=str(path.relative_to(base_root)))
                file_count += 1

    size_mb = OUT_ZIP.stat().st_size / (1024 * 1024)
    print(f"==> Built Windows 11 portable bundle: {OUT_ZIP} ({size_mb:.1f} MB, {file_count} files)")

    # 9. Build Windows 11 Setup.exe installer via NSIS (if makensis is installed)
    makensis = shutil.which("makensis")
    nsi_script = ROOT_DIR / "packaging" / "installer.nsi"
    if makensis and nsi_script.exists():
        print(f"==> Building Windows 11 installer {OUT_SETUP.name} via NSIS (LZMA solid)...")
        if OUT_SETUP.exists():
            OUT_SETUP.unlink()
        subprocess.run(
            [
                makensis,
                f"-DVERSION={VERSION}",
                f"-DSTAGE_DIR={STAGE_DIR}",
                f"-DOUT_FILE={OUT_SETUP}",
                str(nsi_script),
            ],
            cwd=str(ROOT_DIR / "packaging"),
            check=True,
        )
        setup_mb = OUT_SETUP.stat().st_size / (1024 * 1024)
        print(f"==> Built Windows 11 installer: {OUT_SETUP} ({setup_mb:.1f} MB)")
    else:
        print("    [info] makensis (NSIS) not found; skipped Setup.exe installer build.")


if __name__ == "__main__":
    main()
