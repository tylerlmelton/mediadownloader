"""Windows 11 Fluent Design theme, Win32 DWM titlebar styling, and Segoe Fluent Icons."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget

from mediadownloader import APP_ID
from mediadownloader.utils import find_asset


# Built-in Windows 11 Segoe Fluent Icons glyphs
class FluentIcon:
    PASTE = "\uE77F"
    ADD = "\uE710"
    CLIPBOARD = "\uE774"
    STAR = "\uE734"
    HISTORY = "\uE81C"
    SPEED = "\uE945"
    SETTINGS = "\uE713"
    INFO = "\uE946"
    VIDEO = "\uE714"
    AUDIO = "\uE8D6"
    FOLDER = "\uE8B7"
    FOLDER_OPEN = "\uE838"
    PLAY = "\uE768"
    PAUSE = "\uE769"
    DOWNLOAD = "\uE896"
    REFRESH = "\uE72C"
    EDIT = "\uE70F"
    COPY = "\uE8C8"
    DELETE = "\uE74D"
    CLEAR = "\uE75C"
    CHECK = "\uE73E"


@dataclass
class FluentPalette:
    dark: bool
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    bg_window: str
    bg_bar: str
    bg_card: str
    bg_card_hover: str
    bg_input: str
    bg_control: str
    bg_control_hover: str
    bg_control_pressed: str
    border_subtle: str
    border_control: str
    text_primary: str
    text_secondary: str
    text_disabled: str
    success: str
    warning: str
    error: str
    audio_pill_bg: str
    audio_pill_fg: str


def is_windows_dark_mode() -> bool:
    """Read Windows 11 Light/Dark app preference from the registry."""
    if sys.platform != "win32":
        return True
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return True


def _adjust_hex(hex_color: str, factor: float) -> str:
    c = QColor(hex_color)
    if not c.isValid():
        return hex_color
    if factor >= 1.0:
        c = c.lighter(int(factor * 100))
    else:
        c = c.darker(int((1.0 / max(0.1, factor)) * 100))
    return c.name()


def get_windows_accent_color(dark: bool) -> str:
    """Read Windows 11 user accent color from DWM registry, adjusted for contrast."""
    fallback = "#60CDFF" if dark else "#0067C0"
    if sys.platform != "win32":
        return fallback
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\DWM",
        ) as key:
            abgr, _ = winreg.QueryValueEx(key, "AccentColor")
            r = abgr & 0xFF
            g = (abgr >> 8) & 0xFF
            b = (abgr >> 16) & 0xFF
            c = QColor(r, g, b)
            if not c.isValid():
                return fallback
            # Ensure good legibility in dark mode
            if dark and c.lightness() < 120:
                c = c.lighter(145)
            elif not dark and c.lightness() > 165:
                c = c.darker(135)
            return c.name()
    except Exception:
        return fallback


def build_palette(dark: bool) -> FluentPalette:
    accent = get_windows_accent_color(dark)
    c_acc = QColor(accent)
    accent_text = "#000000" if c_acc.lightness() > 155 else "#FFFFFF"

    if dark:
        return FluentPalette(
            dark=True,
            accent=accent,
            accent_hover=_adjust_hex(accent, 1.08),
            accent_pressed=_adjust_hex(accent, 0.90),
            accent_text=accent_text,
            bg_window="#202020",
            bg_bar="#272727",
            bg_card="#2B2B2B",
            bg_card_hover="#313131",
            bg_input="#2D2D2D",
            bg_control="#343434",
            bg_control_hover="#3D3D3D",
            bg_control_pressed="#2B2B2B",
            border_subtle="rgba(255, 255, 255, 0.08)",
            border_control="rgba(255, 255, 255, 0.12)",
            text_primary="#F3F3F3",
            text_secondary="#B4B4B4",
            text_disabled="#787878",
            success="#6CCB5F",
            warning="#FCE100",
            error="#FF99A4",
            audio_pill_bg="rgba(167, 139, 250, 0.18)",
            audio_pill_fg="#C4B5FD",
        )

    return FluentPalette(
        dark=False,
        accent=accent,
        accent_hover=_adjust_hex(accent, 1.08),
        accent_pressed=_adjust_hex(accent, 0.88),
        accent_text=accent_text,
        bg_window="#F3F3F3",
        bg_bar="#FAFAFA",
        bg_card="#FFFFFF",
        bg_card_hover="#FBFBFB",
        bg_input="#FFFFFF",
        bg_control="#FBFBFB",
        bg_control_hover="#F3F3F3",
        bg_control_pressed="#EAEAEA",
        border_subtle="rgba(0, 0, 0, 0.08)",
        border_control="rgba(0, 0, 0, 0.14)",
        text_primary="#1A1A1A",
        text_secondary="#5D5D5D",
        text_disabled="#9A9A9A",
        success="#0F7B0F",
        warning="#9D5D00",
        error="#C42B1C",
        audio_pill_bg="rgba(124, 58, 237, 0.12)",
        audio_pill_fg="#6D28D9",
    )


def apply_win11_dwm(widget: QWidget, dark: bool) -> None:
    """Apply native Windows 11 dark/light titlebar and rounded corners via dwmapi."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        dwmapi = ctypes.windll.dwmapi

        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        val_dark = ctypes.c_int(1 if dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val_dark), ctypes.sizeof(val_dark))

        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 -> DWMWCP_ROUND = 2
        val_round = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(val_round), ctypes.sizeof(val_round))
    except Exception:
        pass


def load_app_icon() -> QIcon:
    for rel in (
        f"icons/mediadownloader.ico",
        f"icons/hicolor/256x256/apps/{APP_ID}.png",
        f"icons/hicolor/128x128/apps/{APP_ID}.png",
        f"icons/hicolor/64x64/apps/{APP_ID}.png",
    ):
        p = find_asset(rel)
        if p and p.exists():
            icon = QIcon(str(p))
            if not icon.isNull():
                return icon
    return QIcon()


def make_fluent_icon_font(point_size: int = 12) -> QFont:
    f = QFont("Segoe Fluent Icons", point_size)
    f.setStyleHint(QFont.StyleHint.SansSerif)
    return f


def build_qss(p: FluentPalette) -> str:
    return f"""
    QWidget {{
        font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
        font-size: 10pt;
        color: {p.text_primary};
    }}

    QMainWindow, QDialog {{
        background-color: {p.bg_window};
    }}

    QWidget#CommandBar {{
        background-color: {p.bg_bar};
        border-bottom: 1px solid {p.border_subtle};
    }}

    QWidget#FormatBar {{
        background-color: {p.bg_window};
        border-bottom: 1px solid {p.border_subtle};
    }}

    QWidget#StatusBar {{
        background-color: {p.bg_bar};
        border-top: 1px solid {p.border_subtle};
    }}

    QWidget#DropZone[dragOver="true"] {{
        border: 2px dashed {p.accent};
        border-radius: 10px;
        background-color: rgba(96, 205, 255, 0.08);
    }}

    QFrame#QueueCard {{
        background-color: {p.bg_card};
        border: 1px solid {p.border_subtle};
        border-radius: 10px;
    }}
    QFrame#QueueCard:hover {{
        background-color: {p.bg_card_hover};
        border-color: {p.border_control};
    }}
    QFrame#QueueCard[state="completed"] {{
        border-color: {p.success};
    }}
    QFrame#QueueCard[state="error"] {{
        border-color: {p.error};
    }}

    QFrame#FluentCard {{
        background-color: {p.bg_card};
        border: 1px solid {p.border_subtle};
        border-radius: 8px;
    }}

    QPushButton {{
        background-color: {p.bg_control};
        color: {p.text_primary};
        border: 1px solid {p.border_control};
        border-radius: 6px;
        padding: 5px 12px;
        min-height: 22px;
    }}
    QPushButton:hover {{
        background-color: {p.bg_control_hover};
    }}
    QPushButton:pressed {{
        background-color: {p.bg_control_pressed};
    }}
    QPushButton:disabled {{
        color: {p.text_disabled};
        border-color: {p.border_subtle};
    }}

    QPushButton[accent="true"] {{
        background-color: {p.accent};
        color: {p.accent_text};
        border: 1px solid {p.accent};
        font-weight: 600;
    }}
    QPushButton[accent="true"]:hover {{
        background-color: {p.accent_hover};
        border-color: {p.accent_hover};
    }}
    QPushButton[accent="true"]:pressed {{
        background-color: {p.accent_pressed};
    }}

    QPushButton[danger="true"] {{
        background-color: {p.error};
        color: #FFFFFF;
        border: 1px solid {p.error};
        font-weight: 600;
    }}

    QPushButton[subtle="true"] {{
        background-color: transparent;
        border: 1px solid transparent;
        padding: 5px 8px;
    }}
    QPushButton[subtle="true"]:hover {{
        background-color: {p.bg_control_hover};
        border-color: {p.border_subtle};
    }}
    QPushButton[subtle="true"]:checked {{
        background-color: {p.bg_control};
        border-color: {p.accent};
        color: {p.accent};
    }}

    QPushButton[segment="left"] {{
        border-top-right-radius: 0px;
        border-bottom-right-radius: 0px;
        border-right: none;
    }}
    QPushButton[segment="right"] {{
        border-top-left-radius: 0px;
        border-bottom-left-radius: 0px;
    }}
    QPushButton[segment="left"]:checked, QPushButton[segment="right"]:checked {{
        background-color: {p.accent};
        color: {p.accent_text};
        border-color: {p.accent};
        font-weight: 600;
    }}

    QPushButton[iconOnly="true"] {{
        min-width: 30px;
        max-width: 34px;
        min-height: 30px;
        max-height: 34px;
        padding: 0px;
        border-radius: 6px;
    }}

    QPushButton#FormatPill {{
        background-color: rgba(96, 205, 255, 0.16);
        color: {p.accent};
        border: none;
        border-radius: 10px;
        padding: 2px 9px;
        font-size: 8.5pt;
        font-weight: 700;
        min-height: 16px;
    }}
    QPushButton#FormatPill:hover {{
        background-color: rgba(96, 205, 255, 0.28);
    }}
    QPushButton#FormatPill[audio="true"] {{
        background-color: {p.audio_pill_bg};
        color: {p.audio_pill_fg};
    }}

    QLabel#DurationBadge {{
        background-color: rgba(15, 17, 21, 0.85);
        color: #FFFFFF;
        border-radius: 4px;
        padding: 1px 5px;
        font-size: 8pt;
        font-weight: 700;
    }}

    QLabel#DupPill {{
        background-color: rgba(252, 225, 0, 0.18);
        color: {p.warning};
        border-radius: 9px;
        padding: 1px 8px;
        font-size: 8pt;
        font-weight: 700;
    }}

    QLabel#DimLabel {{
        color: {p.text_secondary};
        font-size: 9pt;
    }}

    QLabel#CardTitle {{
        font-size: 10.5pt;
        font-weight: 600;
    }}

    QLabel#StatusLabel[state="completed"] {{
        color: {p.success};
        font-weight: 600;
    }}
    QLabel#StatusLabel[state="error"] {{
        color: {p.error};
        font-weight: 600;
    }}
    QLabel#StatusLabel[state="paused"] {{
        color: {p.warning};
        font-weight: 600;
    }}

    QLabel#ToastBanner {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        border: 1px solid {p.accent};
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}

    QComboBox, QLineEdit, QPlainTextEdit, QSpinBox {{
        background-color: {p.bg_input};
        color: {p.text_primary};
        border: 1px solid {p.border_control};
        border-radius: 6px;
        padding: 4px 10px;
        min-height: 22px;
    }}
    QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{
        border-color: {p.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 22px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        border: 1px solid {p.border_control};
        selection-background-color: {p.accent};
        selection-color: {p.accent_text};
        outline: 0;
    }}

    QProgressBar {{
        background-color: {p.border_subtle};
        border: none;
        border-radius: 3px;
        min-height: 5px;
        max-height: 5px;
    }}
    QProgressBar::chunk {{
        background-color: {p.accent};
        border-radius: 3px;
    }}
    QProgressBar[state="completed"]::chunk {{
        background-color: {p.success};
    }}
    QProgressBar[state="error"]::chunk {{
        background-color: {p.error};
    }}

    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.border_control};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}

    QTabWidget::pane {{
        border: none;
        background: transparent;
    }}
    QTabBar::tab {{
        background: transparent;
        color: {p.text_secondary};
        padding: 8px 16px;
        margin-right: 4px;
        border-bottom: 2px solid transparent;
        font-weight: 600;
    }}
    QTabBar::tab:selected {{
        color: {p.text_primary};
        border-bottom: 2px solid {p.accent};
    }}
    QTabBar::tab:hover {{
        color: {p.text_primary};
    }}

    QMenu {{
        background-color: {p.bg_card};
        color: {p.text_primary};
        border: 1px solid {p.border_control};
        border-radius: 8px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 6px 24px 6px 12px;
        border-radius: 5px;
    }}
    QMenu::item:selected {{
        background-color: {p.bg_control_hover};
    }}
    QMenu::separator {{
        height: 1px;
        background: {p.border_subtle};
        margin: 4px 8px;
    }}

    QCheckBox {{
        spacing: 8px;
    }}
    """


def apply_fluent_theme(app: QApplication) -> FluentPalette:
    dark = is_windows_dark_mode()
    pal = build_palette(dark)
    styles = {s.lower(): s for s in QStyleFactory.keys()}
    if "windows11" in styles:
        app.setStyle(styles["windows11"])
    else:
        app.setStyle("Fusion")

    qpal = QPalette()
    qpal.setColor(QPalette.ColorRole.Window, QColor(pal.bg_window))
    qpal.setColor(QPalette.ColorRole.WindowText, QColor(pal.text_primary))
    qpal.setColor(QPalette.ColorRole.Base, QColor(pal.bg_input))
    qpal.setColor(QPalette.ColorRole.AlternateBase, QColor(pal.bg_card))
    qpal.setColor(QPalette.ColorRole.Text, QColor(pal.text_primary))
    qpal.setColor(QPalette.ColorRole.Button, QColor(pal.bg_control))
    qpal.setColor(QPalette.ColorRole.ButtonText, QColor(pal.text_primary))
    qpal.setColor(QPalette.ColorRole.Highlight, QColor(pal.accent))
    qpal.setColor(QPalette.ColorRole.HighlightedText, QColor(pal.accent_text))
    app.setPalette(qpal)

    app.setStyleSheet(build_qss(pal))
    return pal
