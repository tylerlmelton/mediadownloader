#!/usr/bin/env python3
"""Generate MediaDownloader scalable SVG icon, multi-size hicolor PNG icons, and chime.wav."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import cairo

APP_ID = "io.github.mediadownloader.MediaDownloader"
ROOT = Path(__file__).resolve().parent


SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#ff3b5c"/>
      <stop offset="100%" stop-color="#be123c"/>
    </linearGradient>
    <linearGradient id="shine" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.26"/>
      <stop offset="55%" stop-color="#ffffff" stop-opacity="0.0"/>
    </linearGradient>
  </defs>
  <rect x="16" y="16" width="224" height="224" rx="52" fill="url(#bg)"/>
  <rect x="16" y="16" width="224" height="224" rx="52" fill="url(#shine)"/>
  <rect x="20" y="20" width="216" height="216" rx="48" fill="none" stroke="#ffffff" stroke-opacity="0.18" stroke-width="3"/>
  <!-- Downward arrow -->
  <path d="M128 56 C136 56 142 62 142 70 L142 132 L166 108 C172 102 181 102 187 108 C193 114 193 123 187 129 L138 178 C132 184 124 184 118 178 L69 129 C63 123 63 114 69 108 C75 102 84 102 90 108 L114 132 L114 70 C114 62 120 56 128 56 Z" fill="#ffffff"/>
  <!-- Vault tray bar -->
  <rect x="64" y="186" width="128" height="20" rx="10" fill="#ffffff" fill-opacity="0.95"/>
</svg>
"""


def _rounded_rect(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def render_png(size: int, out_path: Path) -> None:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surface)
    scale = size / 256.0
    ctx.scale(scale, scale)

    # Background squircle gradient
    pat = cairo.LinearGradient(16, 16, 240, 240)
    pat.add_color_stop_rgb(0.0, 1.0, 0.231, 0.361)
    pat.add_color_stop_rgb(1.0, 0.745, 0.071, 0.235)
    _rounded_rect(ctx, 16, 16, 224, 224, 52)
    ctx.set_source(pat)
    ctx.fill()

    # Soft top gloss
    gloss = cairo.LinearGradient(0, 16, 0, 145)
    gloss.add_color_stop_rgba(0.0, 1, 1, 1, 0.26)
    gloss.add_color_stop_rgba(1.0, 1, 1, 1, 0.0)
    _rounded_rect(ctx, 16, 16, 224, 224, 52)
    ctx.set_source(gloss)
    ctx.fill()

    # Subtle inner border
    _rounded_rect(ctx, 20, 20, 216, 216, 48)
    ctx.set_source_rgba(1, 1, 1, 0.18)
    ctx.set_line_width(3)
    ctx.stroke()

    # Arrow shaft + head (crisp rounded strokes)
    ctx.set_source_rgba(1, 1, 1, 0.98)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_width(26)

    ctx.move_to(128, 68)
    ctx.line_to(128, 156)
    ctx.stroke()

    ctx.move_to(84, 118)
    ctx.line_to(128, 162)
    ctx.line_to(172, 118)
    ctx.stroke()

    # Bottom vault tray bar
    _rounded_rect(ctx, 64, 186, 128, 20, 10)
    ctx.set_source_rgba(1, 1, 1, 0.95)
    ctx.fill()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(out_path))


def generate_chime(out_path: Path) -> None:
    """Synthesize a clean, pleasant two-note completion chime WAV."""
    sample_rate = 44100
    duration = 0.55
    total_samples = int(sample_rate * duration)
    frames = bytearray()

    for i in range(total_samples):
        t = i / sample_rate
        # Note 1: C6 (1046.5 Hz) starting at t=0
        env1 = math.exp(-7.5 * t) * min(1.0, t / 0.008)
        s1 = 0.45 * env1 * (math.sin(2 * math.pi * 1046.5 * t) + 0.25 * math.sin(2 * math.pi * 2093.0 * t))

        # Note 2: G6 (1567.98 Hz) starting at t=0.11
        s2 = 0.0
        if t >= 0.11:
            t2 = t - 0.11
            env2 = math.exp(-6.2 * t2) * min(1.0, t2 / 0.008)
            s2 = 0.50 * env2 * (math.sin(2 * math.pi * 1567.98 * t2) + 0.20 * math.sin(2 * math.pi * 3135.96 * t2))

        val = max(-1.0, min(1.0, (s1 + s2) * 0.55))
        frames.extend(struct.pack("<h", int(val * 32767)))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


def generate_ico(out_path: Path) -> None:
    """Create a multi-resolution Windows .ico file from the rendered 256px PNG."""
    try:
        from PIL import Image
    except ImportError:
        return
    src_256 = ROOT / "icons" / "hicolor" / "256x256" / "apps" / f"{APP_ID}.png"
    if not src_256.exists():
        return
    img = Image.open(src_256).convert("RGBA")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


def main() -> None:
    svg_path = ROOT / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text(SVG_CONTENT, encoding="utf-8")

    for sz in (16, 32, 64, 128, 256):
        out = ROOT / "icons" / "hicolor" / f"{sz}x{sz}" / "apps" / f"{APP_ID}.png"
        render_png(sz, out)

    generate_ico(ROOT / "icons" / "mediadownloader.ico")
    generate_chime(ROOT / "chime.wav")
    print("Generated icons (.svg, .png, .ico) and chime.wav successfully.")


if __name__ == "__main__":
    main()
