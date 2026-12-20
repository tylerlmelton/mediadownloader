#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE_DIR="$ROOT_DIR/build/appimage_cache"
mkdir -p "$CACHE_DIR"

if [ ! -f "$CACHE_DIR/runtime-x86_64" ]; then
    echo "==> Downloading AppImage Type 2 runtime..."
    curl -fsSL -o "$CACHE_DIR/runtime-x86_64" \
        "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"
fi

if [ ! -f "$CACHE_DIR/yt-dlp" ]; then
    echo "==> Downloading latest yt-dlp..."
    curl -fsSL -o "$CACHE_DIR/yt-dlp" \
        "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
fi

if [ ! -f "$CACHE_DIR/deno.zip" ]; then
    echo "==> Downloading Deno JS runtime..."
    curl -fsSL -o "$CACHE_DIR/deno.zip" \
        "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip"
fi

exec python3 "$ROOT_DIR/packaging/build_appimage.py"
