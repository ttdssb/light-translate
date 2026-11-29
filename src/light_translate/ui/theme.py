from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

LIGHT_TOKENS: dict[str, str] = {
    "bg": "#F4F6FA",
    "surface": "#FFFFFF",
    "surface_alt": "#F7FAFF",
    "surface_subtle": "#F3F6FA",
    "border": "#E3E8F2",
    "border_accent": "#CFE0FC",
    "text": "#1F2329",
    "text_secondary": "#5C677D",
    "text_muted": "#8A94A6",
    "accent": "#2468F2",
    "accent_hover": "#1B57D6",
    "accent_pressed": "#1648B5",
    "accent_soft": "#EEF4FF",
    "accent_soft_border": "#C6D9FC",
    "badge_ok_bg": "#EAF7EE",
    "badge_ok_text": "#18864B",
    "badge_ok_border": "#C8EBD4",
    "badge_warn_bg": "#FFF4E5",
    "badge_warn_text": "#B25E09",
    "badge_warn_border": "#FFD8A8",
    "hover_bg": "#EBF1FC",
    "selection_bg": "#D6E4FF",
    "scroll_handle": "#CBD5E1",
    "scroll_handle_hover": "#94A3B8",
    "menu_bg": "#FFFFFF",
    "menu_border": "#DCE3EE",
    "menu_hover": "#EEF4FF",
    "menu_sep": "#E7ECF3",
}

DARK_TOKENS: dict[str, str] = {
    "bg": "#131720",
    "surface": "#1C222E",
    "surface_alt": "#1A2333",
    "surface_subtle": "#242C3B",
    "border": "#2C3547",
    "border_accent": "#2C4570",
    "text": "#E6ECF5",
    "text_secondary": "#A7B4C9",
    "text_muted": "#7A88A1",
    "accent": "#3B82F6",
    "accent_hover": "#2563EB",
    "accent_pressed": "#1D4ED8",
    "accent_soft": "#1E304D",
    "accent_soft_border": "#2E4E80",
    "badge_ok_bg": "#143024",
    "badge_ok_text": "#4ADE80",
    "badge_ok_border": "#1F513A",
    "badge_warn_bg": "#332614",
    "badge_warn_text": "#FBBF24",
    "badge_warn_border": "#573E1C",
    "hover_bg": "#283347",
    "selection_bg": "#264373",
    "scroll_handle": "#39455B",
    "scroll_handle_hover": "#52627F",
    "menu_bg": "#1F2633",
    "menu_border": "#333E52",
    "menu_hover": "#2B3952",
    "menu_sep": "#2E384B",
}


def is_system_dark() -> bool:
    """Detect Windows Dark Mode via Qt colorScheme with Win32 registry fallback."""
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except Exception:
            pass
    return False


def resolve_is_dark(theme_pref: str) -> bool:
    if theme_pref == "dark":
        return True
    if theme_pref == "light":
        return False
    return is_system_dark()


def apply_windows_titlebar_theme(widget: QWidget, dark: bool) -> None:
    """Sync native Windows 10/11 title bar color with current light/dark theme."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        value = ctypes.c_int(1 if dark else 0)
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 20H1+), fallback 19
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def build_stylesheet(dark: bool) -> str:
    t = DARK_TOKENS if dark else LIGHT_TOKENS
    return f"""
QWidget {{
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: {t["text"]};
    font-size: 13px;
}}

QMainWindow, QDialog, QWidget#CentralBody, QWidget#ScrollHost {{
    background-color: {t["bg"]};
}}

QScrollArea {{
    background-color: {t["bg"]};
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background-color: {t["bg"]};
}}

QLabel {{
    background-color: transparent;
    color: {t["text"]};
}}

QLabel#BrandTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {t["text"]};
}}

QLabel#SectionTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {t["text"]};
}}

QLabel#CardTitle {{
    font-size: 13.5px;
    font-weight: 700;
    color: {t["text"]};
}}

QLabel#AccentLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {t["accent"]};
}}

QLabel#SubtleLabel {{
    font-size: 12px;
    color: {t["text_secondary"]};
}}

QLabel#MutedLabel {{
    font-size: 11.5px;
    color: {t["text_muted"]};
}}

QLabel#StatusOkLabel {{
    font-size: 11.5px;
    color: {t["badge_ok_text"]};
    font-weight: 600;
}}

QLabel#LogoBadge {{
    background-color: {t["accent"]};
    color: #FFFFFF;
    border-radius: 8px;
    font-weight: 700;
    font-size: 14px;
}}

QLabel#OfflineBadge {{
    background-color: {t["badge_ok_bg"]};
    color: {t["badge_ok_text"]};
    border: 1px solid {t["badge_ok_border"]};
    border-radius: 12px;
    padding: 2px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}

QLabel#OfflineBadgeWarn {{
    background-color: {t["badge_warn_bg"]};
    color: {t["badge_warn_text"]};
    border: 1px solid {t["badge_warn_border"]};
    border-radius: 12px;
    padding: 2px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}

/* Header & Cards */
QFrame#TopBar {{
    background-color: {t["surface"]};
    border-bottom: 1px solid {t["border"]};
}}

QFrame#LangBar {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
}}

QFrame#PaneCard {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 14px;
}}

QFrame#ResultCard {{
    background-color: {t["surface_alt"]};
    border: 1px solid {t["border_accent"]};
    border-radius: 14px;
}}

QFrame#FloatingCard, QFrame#MinimalCard {{
    background-color: {t["surface"]};
    border: 1px solid {t["border_accent"]};
    border-radius: 14px;
}}

QFrame#MinimalResultBox {{
    background-color: {t["surface_alt"]};
    border-top: 1px solid {t["border"]};
    border-radius: 10px;
}}

/* Splitter - no ugly dark bar */
QSplitter::handle {{
    background-color: transparent;
    width: 10px;
    height: 10px;
}}

/* Inputs */
QPlainTextEdit {{
    background-color: transparent;
    border: none;
    font-size: 15px;
    color: {t["text"]};
    selection-background-color: {t["selection_bg"]};
}}

QPlainTextEdit#SourcePreview {{
    background-color: {t["surface_subtle"]};
    border-radius: 8px;
    padding: 6px 8px;
    font-size: 12.5px;
    color: {t["text_secondary"]};
}}

QLineEdit {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 5px 10px;
    color: {t["text"]};
    selection-background-color: {t["selection_bg"]};
}}

QLineEdit:focus {{
    border-color: {t["accent"]};
}}

QLineEdit#MinimalInput {{
    border: none;
    background: transparent;
    font-size: 14px;
    color: {t["text"]};
    padding: 4px;
}}

QCheckBox {{
    spacing: 6px;
    color: {t["text"]};
    background-color: transparent;
}}

/* ComboBox */
QComboBox {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 5px 12px;
    min-width: 104px;
    font-weight: 600;
    color: {t["text"]};
}}

QComboBox:hover {{
    border-color: {t["accent"]};
    background-color: {t["surface"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {t["menu_bg"]};
    color: {t["text"]};
    border: 1px solid {t["menu_border"]};
    border-radius: 8px;
    selection-background-color: {t["accent_soft"]};
    selection-color: {t["accent"]};
    padding: 4px;
    outline: none;
}}

/* Buttons */
QPushButton {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 6px 12px;
    color: {t["text"]};
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {t["hover_bg"]};
    border-color: {t["accent_soft_border"]};
    color: {t["accent"]};
}}

QPushButton:pressed {{
    background-color: {t["accent_soft"]};
}}

QPushButton:disabled {{
    opacity: 0.55;
    color: {t["text_muted"]};
}}

QPushButton#PrimaryBtn {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: #FFFFFF;
    font-weight: 600;
    padding: 6px 16px;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {t["accent_hover"]};
    border-color: {t["accent_hover"]};
    color: #FFFFFF;
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: {t["accent_pressed"]};
    color: #FFFFFF;
}}

QPushButton#PrimaryBtn:disabled {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["border"]};
    color: {t["text_muted"]};
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t["text_secondary"]};
    padding: 5px 10px;
}}

QPushButton#GhostBtn:hover {{
    background-color: {t["hover_bg"]};
    color: {t["accent"]};
}}

QPushButton#GhostBtn[active="true"] {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent_soft_border"]};
    color: {t["accent"]};
    font-weight: 600;
}}

QPushButton#SwapBtn {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["border"]};
    border-radius: 15px;
    min-width: 30px;
    max-width: 30px;
    min-height: 30px;
    max-height: 30px;
    padding: 0px;
    font-size: 15px;
    font-weight: 700;
    color: {t["accent"]};
}}

QPushButton#SwapBtn:hover {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
}}

/* Context / Tray Menu */
QMenu {{
    background-color: {t["menu_bg"]};
    color: {t["text"]};
    border: 1px solid {t["menu_border"]};
    border-radius: 10px;
    padding: 6px;
}}

QMenu::item {{
    padding: 7px 22px 7px 14px;
    border-radius: 6px;
    color: {t["text"]};
    background-color: transparent;
}}

QMenu::item:selected {{
    background-color: {t["menu_hover"]};
    color: {t["accent"]};
}}

QMenu::separator {{
    height: 1px;
    background-color: {t["menu_sep"]};
    margin: 5px 8px;
}}

/* History List */
QListWidget {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    padding: 6px;
    outline: none;
    color: {t["text"]};
}}

QListWidget::item {{
    border-radius: 8px;
    padding: 8px 10px;
    margin-bottom: 4px;
    border-bottom: 1px solid {t["border"]};
    color: {t["text"]};
}}

QListWidget::item:hover {{
    background-color: {t["hover_bg"]};
}}

QListWidget::item:selected {{
    background-color: {t["accent_soft"]};
    color: {t["text"]};
}}

/* ProgressBar */
QProgressBar {{
    background-color: {t["surface_subtle"]};
    border: none;
    border-radius: 3px;
}}

QProgressBar::chunk {{
    background-color: {t["accent"]};
    border-radius: 3px;
}}

/* Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}
"""


APP_STYLESHEET = build_stylesheet(False)


def _render_icon_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    # Full-bleed bright luminous blue gradient with subtle light border so it pops in Windows Dark Mode
    margin = 0.5 if size <= 24 else max(1.0, size * 0.03)
    rect_size = size - 2 * margin
    radius = rect_size * 0.24

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#60A5FA"))
    grad.setColorAt(0.45, QColor("#3B82F6"))
    grad.setColorAt(1.0, QColor("#2563EB"))

    painter.setBrush(grad)
    border_pen_color = QColor("#BFDBFE") if size <= 32 else QColor("#93C5FD")
    painter.setPen(border_pen_color)
    painter.drawRoundedRect(margin, margin, rect_size, rect_size, radius, radius)

    # Bold pure-white '译' scaled for legibility even at 16x16 tray size
    painter.setPen(QColor("#FFFFFF"))
    font_px = max(10, int(size * (0.64 if size <= 24 else 0.56)))
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(font_px)
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "译")
    painter.end()
    return pixmap


def create_app_icon(size: int = 64) -> QIcon:
    """Render a crisp, high-contrast multi-size '译' icon legible in both Dark and Light modes."""
    icon = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_render_icon_pixmap(s))
    if size not in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_render_icon_pixmap(size))
    return icon
