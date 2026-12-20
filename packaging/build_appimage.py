#!/usr/bin/env python3
"""Build a self-contained MediaDownloader x86_64 AppImage with bundled dependencies.

Bundles:
- Python 3 runtime + stdlib + PyGObject (gi) + PyCairo (cairo)
- GTK 4 + Libadwaita + GObject Introspection typelibs + GLib schemas + Pixbuf loaders + Adwaita symbolic icons
- ffmpeg + ffprobe + their non-system shared libraries
- Latest official yt-dlp (with yt-dlp-ejs)
- Official Deno JavaScript runtime (for YouTube JS challenges)
- Official AppImage Type 2 runtime (runtime-x86_64) + zstd SquashFS image
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import stat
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
ARCH = "x86_64"

CACHE_DIR = ROOT_DIR / "build" / "appimage_cache"
APPDIR = ROOT_DIR / "build" / "AppDir"
SQUASHFS_PATH = ROOT_DIR / "build" / f"{APP_NAME}-{VERSION}-{ARCH}.squashfs"
DIST_DIR = ROOT_DIR / "dist"
OUT_APPIMAGE = DIST_DIR / f"{APP_NAME}-{VERSION}-{ARCH}.AppImage"

# Official AppImage excludelist (core glibc, GPU/Mesa/Vulkan/DRM, X11/Wayland, base system libs
# that must come from the host to avoid driver / dynamic-linker ABI conflicts).
EXCLUDED_LIB_PREFIXES = (
    "ld-linux",
    "libc.so",
    "libm.so",
    "libmvec.so",
    "libdl.so",
    "librt.so",
    "libpthread.so",
    "libresolv.so",
    "libutil.so",
    "libanl.so",
    "libcrypt.so",
    "libnsl.so",
    "libnss_",
    "libgcc_s.so",
    "libstdc++.so",
    "libGL.so",
    "libGLX.so",
    "libGLdispatch.so",
    "libOpenGL.so",
    "libEGL.so",
    "libGLESv",
    "libvulkan.so",
    "libdrm.so",
    "libdrm_",
    "libgbm.so",
    "libwayland-client.so",
    "libwayland-cursor.so",
    "libwayland-egl.so",
    "libwayland-server.so",
    "libX11.so",
    "libX11-xcb.so",
    "libXau.so",
    "libXdmcp.so",
    "libxcb",
    "libXext.so",
    "libXrender.so",
    "libXfixes.so",
    "libXdamage.so",
    "libXrandr.so",
    "libXi.so",
    "libXcursor.so",
    "libXinerama.so",
    "libXcomposite.so",
    "libxkbcommon.so",
    "libasound.so",
    "libfontconfig.so",
    "libfreetype.so",
    "libexpat.so",
    "libuuid.so",
    "libgpg-error.so",
    "libz.so",
    "libgmp.so",
    "libthai.so",
    "libcom_err.so",
    "libkeyutils.so",
    "libk5crypto.so",
    "libkrb5",
    "libgssapi_krb5.so",
    "libsystemd.so",
    "libdbus-1.so",
    "libudev.so",
    "libmount.so",
    "libblkid.so",
    "libselinux.so",
    "libsepol.so",
    "libcap.so",
    "libaudit.so",
    "libpam.so",
    "libpipewire-0.3.so",
    "libpulse",
    "libjack.so",
)

REQUIRED_TYPELIBS = [
    "Adw-1.typelib",
    "Atk-1.0.typelib",
    "cairo-1.0.typelib",
    "DBus-1.0.typelib",
    "DBusGLib-1.0.typelib",
    "fontconfig-2.0.typelib",
    "freetype2-2.0.typelib",
    "Gdk-4.0.typelib",
    "GdkPixbuf-2.0.typelib",
    "GdkPixdata-2.0.typelib",
    "GdkWayland-4.0.typelib",
    "GdkX11-4.0.typelib",
    "Gio-2.0.typelib",
    "GioUnix-2.0.typelib",
    "GIRepository-2.0.typelib",
    "GIRepository-3.0.typelib",
    "GL-1.0.typelib",
    "GLib-2.0.typelib",
    "GLibUnix-2.0.typelib",
    "GModule-2.0.typelib",
    "GObject-2.0.typelib",
    "Graphene-1.0.typelib",
    "Gsk-4.0.typelib",
    "Gtk-4.0.typelib",
    "HarfBuzz-0.0.typelib",
    "Pango-1.0.typelib",
    "PangoCairo-1.0.typelib",
    "PangoFT2-1.0.typelib",
    "PangoOT-1.0.typelib",
    "PangoXft-1.0.typelib",
    "Rsvg-2.0.typelib",
    "Vulkan-1.0.typelib",
    "xfixes-4.0.typelib",
    "xft-2.0.typelib",
    "xlib-2.0.typelib",
    "xrandr-1.3.typelib",
]

CORE_SHARED_LIBS = [
    "libgtk-4.so.1",
    "libadwaita-1.so.0",
    "libgirepository-1.0.so.1",
    "libgirepository-2.0.so.0",
    "libgdk_pixbuf-2.0.so.0",
    "librsvg-2.so.2",
    "libgraphene-1.0.so.0",
    "libpango-1.0.so.0",
    "libpangocairo-1.0.so.0",
    "libpangoft2-1.0.so.0",
    "libcairo.so.2",
    "libcairo-gobject.so.2",
    "libcairo-script-interpreter.so.2",
    "libharfbuzz.so.0",
    "libharfbuzz-subset.so.0",
    "libepoxy.so.0",
    "libgio-2.0.so.0",
    "libglib-2.0.so.0",
    "libgobject-2.0.so.0",
    "libgmodule-2.0.so.0",
    "libgthread-2.0.so.0",
    "libffi.so.8",
    "libpng16.so.16",
    "libjpeg.so.8",
    "libwebp.so.7",
    "libtiff.so.6",
    "libglycin-2.so.0",
    "libglycin-gtk4-2.so.0",
]

STDLIB_SKIP_DIRS = {
    "__pycache__",
    "test",
    "tests",
    "idlelib",
    "tkinter",
    "turtledemo",
    "ensurepip",
    "venv",
    "pydoc_data",
}

APPRUN_SCRIPT = """#!/usr/bin/env bash
set -e

HERE="$(dirname "$(readlink -f "$0")")"
export APPDIR="$HERE"

export PATH="$HERE/usr/bin:$PATH"
export PYTHONHOME="$HERE/usr"
export PYTHONPATH="$HERE/usr/lib/mediadownloader:$HERE/usr/lib/python{py_ver}/site-packages"
export PYTHONNOUSERSITE=1
export LD_LIBRARY_PATH="$HERE/usr/lib${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"
export GI_TYPELIB_PATH="$HERE/usr/lib/girepository-1.0${{GI_TYPELIB_PATH:+:$GI_TYPELIB_PATH}}"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$HERE/usr/share:${{XDG_DATA_DIRS:-/usr/local/share:/usr/share}}"

# Generate runtime GDK-Pixbuf loaders.cache pointing into mounted $APPDIR
if [ -f "$HERE/usr/lib/gdk-pixbuf-2.0/loaders.cache.in" ]; then
    CACHE_BASE="${{XDG_RUNTIME_DIR:-/tmp}}"
    PIXBUF_CACHE="$CACHE_BASE/mediadownloader-pixbuf-loaders-$$.cache"
    sed "s|@APPDIR@|$HERE|g" "$HERE/usr/lib/gdk-pixbuf-2.0/loaders.cache.in" > "$PIXBUF_CACHE"
    export GDK_PIXBUF_MODULE_FILE="$PIXBUF_CACHE"
    trap 'rm -f "$PIXBUF_CACHE"' EXIT
fi

exec "$HERE/usr/bin/python3" -s "$HERE/usr/bin/mediadownloader" "$@"
"""


def _is_excluded_lib(soname: str) -> bool:
    return any(soname.startswith(p) for p in EXCLUDED_LIB_PREFIXES)


def _find_system_lib(soname: str) -> Path | None:
    for base in ("/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu", "/usr/lib"):
        cand = Path(base) / soname
        if cand.exists():
            return cand
    return None


def _collect_ldd_deps(targets: list[Path]) -> dict[str, Path]:
    """Recursively collect shared libraries required by targets via ldd."""
    collected: dict[str, Path] = {}
    queue: list[Path] = list(targets)
    visited: set[str] = set()
    ldd_re = re.compile(r"^\s*(\S+)\s+=>\s+(\S+)\s+\(0x[0-9a-fA-F]+\)")

    while queue:
        cur = queue.pop()
        real = os.path.realpath(cur)
        if real in visited or not os.path.exists(real):
            continue
        visited.add(real)
        res = subprocess.run(["ldd", real], capture_output=True, text=True, check=False)
        if res.returncode != 0:
            continue
        for line in res.stdout.splitlines():
            m = ldd_re.match(line)
            if not m:
                continue
            soname, path_str = m.group(1), m.group(2)
            if _is_excluded_lib(soname):
                continue
            p = Path(path_str)
            if not p.exists():
                continue
            if soname not in collected:
                collected[soname] = p
                queue.append(p)
    return collected


def _copy_python_tree(dst_stdlib: Path, dst_site: Path) -> list[Path]:
    """Copy Python stdlib (trimmed of tests/GUI-tk) and gi/cairo packages."""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    src_stdlib = Path(os.path.dirname(os.__file__))
    elf_extensions: list[Path] = []

    def ignore_stdlib(directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for n in names:
            if n in STDLIB_SKIP_DIRS or n.endswith(".pyc") or n.startswith("config-"):
                ignored.add(n)
        return ignored

    shutil.copytree(src_stdlib, dst_stdlib, ignore=ignore_stdlib, symlinks=True)

    # Copy gi and cairo from system dist-packages
    import cairo
    import gi

    dst_site.mkdir(parents=True, exist_ok=True)
    for mod in (gi, cairo):
        mod_dir = Path(mod.__file__).resolve().parent
        target = dst_site / mod_dir.name
        shutil.copytree(
            mod_dir,
            target,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            symlinks=True,
        )

    for root_dir in (dst_stdlib, dst_site):
        for so in root_dir.rglob("*.so*"):
            if so.is_file() and not so.is_symlink():
                elf_extensions.append(so)

    print(f"    Bundled Python {py_ver} stdlib + gi/cairo ({len(elf_extensions)} C extensions)")
    return elf_extensions


def main() -> None:
    runtime_path = CACHE_DIR / f"runtime-{ARCH}"
    ytdlp_path = CACHE_DIR / "yt-dlp"
    deno_zip = CACHE_DIR / "deno.zip"

    for req_file, desc in (
        (runtime_path, "AppImage Type 2 runtime"),
        (ytdlp_path, "yt-dlp standalone zipapp"),
        (deno_zip, "Deno runtime archive"),
    ):
        if not req_file.exists():
            raise SystemExit(f"Missing cached {desc}: {req_file}")

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"

    print("==> Generating MediaDownloader icons & chime...")
    subprocess.run([sys.executable, str(ROOT_DIR / "assets" / "generate_assets.py")], check=True)

    print(f"==> Staging AppDir at {APPDIR}...")
    if APPDIR.exists():
        shutil.rmtree(APPDIR)

    usr_bin = APPDIR / "usr" / "bin"
    usr_lib = APPDIR / "usr" / "lib"
    usr_share = APPDIR / "usr" / "share"
    for d in (
        usr_bin,
        usr_lib / "mediadownloader",
        usr_lib / "girepository-1.0",
        usr_lib / "gdk-pixbuf-2.0" / "loaders",
        usr_share / "applications",
        usr_share / "mediadownloader" / "engine",
        usr_share / "glib-2.0" / "schemas",
        usr_share / "icons" / "hicolor",
    ):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Copy MediaDownloader Python package & launcher (exclude Windows-only UI)
    shutil.copytree(
        ROOT_DIR / "mediadownloader",
        usr_lib / "mediadownloader" / "mediadownloader",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "ui_win", "win_main.py"),
    )
    shutil.copy2(ROOT_DIR / "bin" / "mediadownloader", usr_bin / "mediadownloader")
    (usr_bin / "mediadownloader").chmod(0o755)
    shutil.copy2(ROOT_DIR / "assets" / "chime.wav", usr_share / "mediadownloader" / "chime.wav")
    shutil.copy2(ROOT_DIR / "LICENSE", usr_share / "mediadownloader" / "LICENSE")
    shutil.copy2(ROOT_DIR / "THIRD-PARTY-LICENSES.md", usr_share / "mediadownloader" / "THIRD-PARTY-LICENSES.md")

    # 2. Bundle Python interpreter + stdlib + gi + cairo
    real_py = Path(os.path.realpath(sys.executable))
    py_dst = usr_bin / f"python{py_ver}"
    shutil.copy2(real_py, py_dst)
    py_dst.chmod(0o755)
    os.symlink(f"python{py_ver}", usr_bin / "python3")

    ext_sos = _copy_python_tree(
        usr_lib / f"python{py_ver}",
        usr_lib / f"python{py_ver}" / "site-packages",
    )

    # 3. Bundle ffmpeg + ffprobe
    bundled_bins: list[Path] = [py_dst]
    for tool in ("ffmpeg", "ffprobe"):
        src_bin = shutil.which(tool)
        if not src_bin:
            raise SystemExit(f"Required binary not found: {tool}")
        dst_bin = usr_bin / tool
        shutil.copy2(os.path.realpath(src_bin), dst_bin)
        dst_bin.chmod(0o755)
        bundled_bins.append(dst_bin)

    # 4. Bundle latest official yt-dlp + Deno JS runtime
    ytdlp_dst = usr_share / "mediadownloader" / "engine" / "yt-dlp"
    shutil.copy2(ytdlp_path, ytdlp_dst)
    ytdlp_dst.chmod(0o755)
    os.symlink("../share/mediadownloader/engine/yt-dlp", usr_bin / "yt-dlp")

    with zipfile.ZipFile(deno_zip, "r") as zf:
        with zf.open("deno") as src, (usr_bin / "deno").open("wb") as dst:
            shutil.copyfileobj(src, dst)
    (usr_bin / "deno").chmod(0o755)
    print("    Bundled ffmpeg, ffprobe, yt-dlp, and deno")

    # 5. Bundle GObject Introspection typelibs
    typelib_dirs = [
        Path("/usr/lib/x86_64-linux-gnu/girepository-1.0"),
        Path("/usr/lib/girepository-1.0"),
    ]
    copied_typelibs = 0
    for tl in REQUIRED_TYPELIBS:
        for td in typelib_dirs:
            cand = td / tl
            if cand.exists():
                shutil.copy2(cand, usr_lib / "girepository-1.0" / tl)
                copied_typelibs += 1
                break
    print(f"    Bundled {copied_typelibs} GObject Introspection typelibs")

    # 6. Bundle GLib compiled schemas
    gschemas = Path("/usr/share/glib-2.0/schemas/gschemas.compiled")
    if gschemas.exists():
        shutil.copy2(gschemas, usr_share / "glib-2.0" / "schemas" / "gschemas.compiled")

    # 7. Bundle GDK-Pixbuf loaders & relocatable loaders.cache template
    pixbuf_loader_sos: list[Path] = []
    loader_dirs = glob.glob("/usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/*/loaders")
    if loader_dirs:
        ldir = Path(loader_dirs[0])
        for so in ldir.glob("*.so"):
            dst = usr_lib / "gdk-pixbuf-2.0" / "loaders" / so.name
            shutil.copy2(so, dst)
            pixbuf_loader_sos.append(dst)
        cache_src = ldir.parent / "loaders.cache"
        if cache_src.exists():
            txt = cache_src.read_text(encoding="utf-8")
            reloc = txt.replace(str(ldir), "@APPDIR@/usr/lib/gdk-pixbuf-2.0/loaders")
            (usr_lib / "gdk-pixbuf-2.0" / "loaders.cache.in").write_text(reloc, encoding="utf-8")

    # 8. Collect & copy all required non-system shared libraries (GTK4, Adw, FFmpeg, Python, Pixbuf)
    seed_targets: list[Path] = list(bundled_bins) + ext_sos + pixbuf_loader_sos
    for soname in CORE_SHARED_LIBS:
        p = _find_system_lib(soname)
        if p is not None:
            seed_targets.append(p)
            dst = usr_lib / soname
            if not dst.exists():
                shutil.copy2(os.path.realpath(p), dst)

    deps = _collect_ldd_deps(seed_targets)
    for soname, src_path in sorted(deps.items()):
        dst = usr_lib / soname
        if not dst.exists():
            shutil.copy2(os.path.realpath(src_path), dst)
    print(f"    Bundled {len(list(usr_lib.glob('*.so*')))} shared libraries into AppDir/usr/lib")

    # 9. Bundle icons (MediaDownloader hicolor + Adwaita symbolic fallback)
    shutil.copytree(ROOT_DIR / "assets" / "icons" / "hicolor", usr_share / "icons" / "hicolor", dirs_exist_ok=True)
    adw_sym = Path("/usr/share/icons/Adwaita/symbolic")
    if adw_sym.exists():
        shutil.copytree(adw_sym, usr_share / "icons" / "Adwaita" / "symbolic")
        adw_theme = Path("/usr/share/icons/Adwaita/index.theme")
        if adw_theme.exists():
            shutil.copy2(adw_theme, usr_share / "icons" / "Adwaita" / "index.theme")
    hicolor_theme = Path("/usr/share/icons/hicolor/index.theme")
    if hicolor_theme.exists():
        shutil.copy2(hicolor_theme, usr_share / "icons" / "hicolor" / "index.theme")

    # 10. AppImage top-level metadata (.desktop, icon, .DirIcon, AppRun)
    desktop_src = (ROOT_DIR / "packaging" / "mediadownloader.desktop").read_text(encoding="utf-8")
    desktop_appimage = desktop_src.replace("Exec=/usr/bin/mediadownloader %U", "Exec=mediadownloader %U")
    (APPDIR / f"{APP_ID}.desktop").write_text(desktop_appimage, encoding="utf-8")
    (usr_share / "applications" / f"{APP_ID}.desktop").write_text(desktop_appimage, encoding="utf-8")

    icon_256 = ROOT_DIR / "assets" / "icons" / "hicolor" / "256x256" / "apps" / f"{APP_ID}.png"
    shutil.copy2(icon_256, APPDIR / f"{APP_ID}.png")
    os.symlink(f"{APP_ID}.png", APPDIR / ".DirIcon")

    apprun = APPDIR / "AppRun"
    apprun.write_text(APPRUN_SCRIPT.format(py_ver=py_ver), encoding="utf-8")
    apprun.chmod(0o755)

    # 11. Build SquashFS image (zstd compression supported natively by type2-runtime)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    if SQUASHFS_PATH.exists():
        SQUASHFS_PATH.unlink()

    print("==> Compressing AppDir into zstd SquashFS image...")
    subprocess.run(
        [
            "mksquashfs",
            str(APPDIR),
            str(SQUASHFS_PATH),
            "-root-owned",
            "-noappend",
            "-comp",
            "zstd",
            "-Xcompression-level",
            "15",
            "-quiet",
        ],
        check=True,
    )

    # 12. Concatenate AppImage Type 2 runtime + SquashFS
    print(f"==> Assembling {OUT_APPIMAGE.name}...")
    with OUT_APPIMAGE.open("wb") as out:
        out.write(runtime_path.read_bytes())
        with SQUASHFS_PATH.open("rb") as sq:
            shutil.copyfileobj(sq, out, length=1024 * 1024)
    OUT_APPIMAGE.chmod(OUT_APPIMAGE.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    SQUASHFS_PATH.unlink()

    size_mb = OUT_APPIMAGE.stat().st_size / (1024 * 1024)
    print(f"==> Built AppImage: {OUT_APPIMAGE} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
