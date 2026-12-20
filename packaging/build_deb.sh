#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_NAME="mediadownloader"
APP_ID="io.github.mediadownloader.MediaDownloader"
VERSION="$(python3 -c "import sys; sys.path.insert(0, '$ROOT_DIR'); import mediadownloader; print(mediadownloader.VERSION)")"
ARCH="all"
BUILD_ROOT="$ROOT_DIR/build/deb_stage"
DIST_DIR="$ROOT_DIR/dist"
OUT_DEB="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

echo "==> Generating icons & audio assets..."
python3 "$ROOT_DIR/assets/generate_assets.py"

echo "==> Staging Debian package tree (${PKG_NAME} ${VERSION} ${ARCH})..."
rm -rf "$BUILD_ROOT"
mkdir -p "$BUILD_ROOT/DEBIAN"
mkdir -p "$BUILD_ROOT/usr/bin"
mkdir -p "$BUILD_ROOT/usr/lib/$PKG_NAME"
mkdir -p "$BUILD_ROOT/usr/share/applications"
mkdir -p "$BUILD_ROOT/usr/share/$PKG_NAME"
mkdir -p "$BUILD_ROOT/usr/share/doc/$PKG_NAME"
mkdir -p "$BUILD_ROOT/usr/share/icons/hicolor"
mkdir -p "$DIST_DIR"

# Install Python package into /usr/lib/mediadownloader (exclude Windows-only UI)
cp -r "$ROOT_DIR/mediadownloader" "$BUILD_ROOT/usr/lib/$PKG_NAME/"
rm -rf "$BUILD_ROOT/usr/lib/$PKG_NAME/mediadownloader/ui_win" "$BUILD_ROOT/usr/lib/$PKG_NAME/mediadownloader/win_main.py"
find "$BUILD_ROOT/usr/lib/$PKG_NAME" -name "__pycache__" -type d -exec rm -rf {} +
find "$BUILD_ROOT/usr/lib/$PKG_NAME" -name "*.pyc" -delete

# Install executable launcher
install -m 0755 "$ROOT_DIR/bin/mediadownloader" "$BUILD_ROOT/usr/bin/mediadownloader"

# Install desktop entry
install -m 0644 "$ROOT_DIR/packaging/mediadownloader.desktop" "$BUILD_ROOT/usr/share/applications/${APP_ID}.desktop"

# Install icons
cp -r "$ROOT_DIR/assets/icons/hicolor/." "$BUILD_ROOT/usr/share/icons/hicolor/"
find "$BUILD_ROOT/usr/share/icons/hicolor" -type d -exec chmod 0755 {} +
find "$BUILD_ROOT/usr/share/icons/hicolor" -type f -exec chmod 0644 {} +

# Install runtime audio asset
install -m 0644 "$ROOT_DIR/assets/chime.wav" "$BUILD_ROOT/usr/share/$PKG_NAME/chime.wav"

# Install docs & copyright
install -m 0644 "$ROOT_DIR/LICENSE" "$BUILD_ROOT/usr/share/doc/$PKG_NAME/copyright"
install -m 0644 "$ROOT_DIR/THIRD-PARTY-LICENSES.md" "$BUILD_ROOT/usr/share/doc/$PKG_NAME/THIRD-PARTY-LICENSES.md"
install -m 0644 "$ROOT_DIR/README.md" "$BUILD_ROOT/usr/share/doc/$PKG_NAME/README.md"

# Compute Installed-Size (in KiB)
INSTALLED_SIZE="$(du -sk "$BUILD_ROOT/usr" | awk '{print $1}')"

# Write DEBIAN/control
cat > "$BUILD_ROOT/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: net
Priority: optional
Architecture: ${ARCH}
Maintainer: Tyler Melton <tylerlmelton@gmail.com>
Installed-Size: ${INSTALLED_SIZE}
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, yt-dlp, ffmpeg
Recommends: pulseaudio-utils | pipewire-bin, xdg-utils
Conflicts: tubevault
Replaces: tubevault
Homepage: https://github.com/tylerlmelton/mediadownloader
Description: Desktop video and audio downloader powered by yt-dlp and ffmpeg
 MediaDownloader is a native GTK 4 / Libadwaita desktop downloader inspired by
 MediaHuman YouTube Downloader. It supports batch video and audio downloads,
 playlists, automatic channel/playlist tracking, clipboard monitoring,
 metadata/ID3 tag editing, browser cookie authentication, proxy settings,
 speed limiting, and searchable download history.
EOF

# Write DEBIAN/postinst
cat > "$BUILD_ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/bash
set -e
if [ "$1" = "configure" ]; then
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
fi
exit 0
EOF
chmod 0755 "$BUILD_ROOT/DEBIAN/postinst"

# Write DEBIAN/postrm
cat > "$BUILD_ROOT/DEBIAN/postrm" <<'EOF'
#!/bin/bash
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
fi
exit 0
EOF
chmod 0755 "$BUILD_ROOT/DEBIAN/postrm"

# Generate DEBIAN/md5sums
(
    cd "$BUILD_ROOT"
    find usr -type f -print0 | sort -z | xargs -0 md5sum > DEBIAN/md5sums
)

# Normalize permissions regardless of ambient umask
find "$BUILD_ROOT" -type d -exec chmod 0755 {} +
chmod 0644 "$BUILD_ROOT/DEBIAN/control" "$BUILD_ROOT/DEBIAN/md5sums"
chmod 0755 "$BUILD_ROOT/DEBIAN/postinst" "$BUILD_ROOT/DEBIAN/postrm" "$BUILD_ROOT/usr/bin/mediadownloader"
find "$BUILD_ROOT/usr/lib/$PKG_NAME" -type f -exec chmod 0644 {} +

# Build .deb with normalized root ownership
dpkg-deb --root-owner-group --build "$BUILD_ROOT" "$OUT_DEB"

echo "==> Built package: $OUT_DEB"
ls -lh "$OUT_DEB"
