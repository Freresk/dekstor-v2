"""Dark/light QSS themes with a user-selectable accent."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True, slots=True)
class Palette:
    bg: str
    bg_soft: str
    panel: str
    panel_strong: str
    text: str
    muted: str
    border: str
    border_strong: str
    input_bg: str
    hover: str
    danger: str
    success: str
    warning: str


DARK = Palette(
    bg="#070b12",
    bg_soft="#0b111c",
    panel="rgba(17, 26, 41, 215)",
    panel_strong="rgba(22, 33, 52, 242)",
    text="#e9f5ff",
    muted="#8194ad",
    border="rgba(126, 214, 255, 34)",
    border_strong="rgba(126, 214, 255, 70)",
    input_bg="rgba(6, 13, 23, 190)",
    hover="rgba(49, 214, 255, 18)",
    danger="#ff6b7a",
    success="#42f5a7",
    warning="#ffbf5a",
)

LIGHT = Palette(
    bg="#eef4fa",
    bg_soft="#e6eef7",
    panel="rgba(255, 255, 255, 232)",
    panel_strong="rgba(255, 255, 255, 250)",
    text="#122033",
    muted="#65788f",
    border="rgba(24, 98, 140, 30)",
    border_strong="rgba(24, 98, 140, 70)",
    input_bg="rgba(244, 249, 255, 240)",
    hover="rgba(20, 130, 180, 16)",
    danger="#d9364c",
    success="#0e9f6e",
    warning="#b7791f",
)


def rgba(hex_color: str, alpha: int) -> str:
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {max(0, min(255, alpha))})"


def resolve_theme(theme: str) -> str:
    """Resolve ``system`` using the Windows personalisation setting."""
    if theme != "system":
        return "light" if theme == "light" else "dark"
    if sys.platform == "win32":
        try:
            import winreg

            path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(value) else "dark"
        except Exception:
            pass
    return "dark"


def palette_for(theme: str) -> Palette:
    return LIGHT if resolve_theme(theme) == "light" else DARK


def build_stylesheet(theme: str = "dark", accent: str = "#31d6ff") -> str:
    theme = resolve_theme(theme)
    p = palette_for(theme)
    a = QColor(accent)
    accent = a.name()
    accent_soft = rgba(accent, 34)
    accent_glow = rgba(accent, 80)
    on_accent = "#04131d" if a.lightness() > 150 else "#ffffff"
    return f"""
* {{
    font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    outline: none;
}}
QMainWindow, QDialog {{
    background: {p.bg};
    color: {p.text};
}}
QWidget {{
    color: {p.text};
}}
QWidget#Root {{
    background: qradialgradient(cx:0.16, cy:0.10, radius:1.05,
        fx:0.10, fy:0.06, stop:0 {rgba(accent, 24)}, stop:0.38 {p.bg_soft}, stop:1 {p.bg});
}}
QWidget#Page {{
    background: transparent;
}}
QFrame#Sidebar {{
    background: {rgba('#0a1320', 225) if theme == 'dark' else rgba('#ffffff', 205)};
    border-right: 1px solid {p.border};
}}
QFrame[card="true"] {{
    background: {p.panel};
    border: 1px solid {p.border};
    border-radius: 18px;
}}
QFrame[card="true"][hover="true"]:hover {{
    border: 1px solid {p.border_strong};
    background: {p.panel_strong};
}}
QFrame#Composer {{
    background: {p.panel_strong};
    border: 1px solid {p.border_strong};
    border-radius: 20px;
}}
QFrame#BubbleUser {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {rgba(accent, 60)}, stop:1 {rgba(accent, 24)});
    border: 1px solid {accent_glow};
    border-radius: 16px;
}}
QFrame#BubbleAssistant {{
    background: {p.panel};
    border: 1px solid {p.border};
    border-radius: 16px;
}}
QFrame#BubbleSystem {{
    background: {rgba(p.warning, 18)};
    border: 1px solid {rgba(p.warning, 65)};
    border-radius: 12px;
}}
QLabel {{
    background: transparent;
}}
QLabel#Title {{
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 26px;
    font-weight: 600;
    letter-spacing: -0.4px;
}}
QLabel#Subtitle {{
    font-size: 18px;
    font-weight: 600;
}}
QLabel#Muted {{
    color: {p.muted};
}}
QLabel#Small {{
    color: {p.muted};
    font-size: 11px;
}}
QLabel#Brand {{
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 2px;
    color: {p.text};
}}
QLabel#BrandSub {{
    color: {p.muted};
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#Badge {{
    color: {accent};
    background: {accent_soft};
    border: 1px solid {accent_glow};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#Danger {{
    color: {p.danger};
}}
QLabel#Success {{
    color: {p.success};
}}
QPushButton {{
    background: transparent;
    border: 1px solid {p.border};
    border-radius: 10px;
    padding: 8px 14px;
    color: {p.text};
}}
QPushButton:hover {{
    background: {p.hover};
    border-color: {p.border_strong};
}}
QPushButton:pressed {{
    background: {rgba(accent, 28)};
}}
QPushButton:disabled {{
    color: {p.muted};
    border-color: {p.border};
    background: transparent;
}}
QPushButton[role="primary"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {accent}, stop:1 {rgba(accent, 190)});
    color: {on_accent};
    border: none;
    font-weight: 600;
    padding: 9px 18px;
}}
QPushButton[role="primary"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {rgba(accent, 230)}, stop:1 {accent});
}}
QPushButton[role="danger"] {{
    color: {p.danger};
    border-color: {rgba(p.danger, 80)};
}}
QPushButton[role="danger"]:hover {{
    background: {rgba(p.danger, 20)};
}}
QPushButton[role="ghost"] {{
    border-color: transparent;
    color: {p.muted};
}}
QPushButton[role="ghost"]:hover {{
    color: {p.text};
    background: {p.hover};
}}
QPushButton[iconButton="true"] {{
    border: none;
    border-radius: 9px;
    padding: 6px;
    background: transparent;
}}
QPushButton[iconButton="true"]:hover {{
    background: {p.hover};
}}
QPushButton#NavButton {{
    text-align: left;
    border: 1px solid transparent;
    border-radius: 11px;
    padding: 10px 12px;
    color: {p.muted};
    font-weight: 500;
}}
QPushButton#NavButton:hover {{
    color: {p.text};
    background: {p.hover};
}}
QPushButton#NavButton:checked {{
    color: {p.text};
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {rgba(accent, 40)}, stop:1 transparent);
    border-left: 2px solid {accent};
    border-top: 1px solid {p.border};
    border-right: 1px solid {p.border};
    border-bottom: 1px solid {p.border};
}}
QPushButton#MicButton {{
    background: {rgba(accent, 22)};
    border: 1px solid {accent_glow};
    border-radius: 18px;
    padding: 10px;
}}
QPushButton#MicButton:hover {{
    background: {rgba(accent, 40)};
}}
QPushButton#MicButton[recording="true"] {{
    background: {rgba('#42f5a7', 55)};
    border-color: {rgba('#42f5a7', 180)};
}}
QPushButton#SendButton {{
    background: {accent};
    border: none;
    border-radius: 17px;
    padding: 10px;
}}
QPushButton#SendButton:hover {{
    background: {rgba(accent, 220)};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {p.input_bg};
    color: {p.text};
    border: 1px solid {p.border};
    border-radius: 9px;
    padding: 7px 9px;
    selection-background-color: {rgba(accent, 90)};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {accent};
}}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {{
    color: {p.muted};
}}
QTextEdit#ComposerEdit {{
    background: transparent;
    border: none;
    padding: 2px 4px;
    font-size: 14px;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background: {p.panel_strong};
    color: {p.text};
    border: 1px solid {p.border_strong};
    selection-background-color: {rgba(accent, 50)};
    outline: none;
}}
QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {p.text};
    background: transparent;
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid {p.border_strong};
    background: {p.input_bg};
}}
QCheckBox::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked {{
    background: {accent};
    border-color: {accent};
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 1px solid {p.border_strong};
    background: {p.input_bg};
}}
QRadioButton::indicator:checked {{
    background: {accent};
    border-color: {accent};
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {p.border};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {accent};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: {accent};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget, QAbstractScrollArea::viewport {{
    background: transparent;
}}
QGroupBox {{
    background: {p.panel};
    border: 1px solid {p.border};
    border-radius: 12px;
    margin-top: 14px;
    padding: 10px 10px 6px 10px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: {p.text};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {p.border_strong};
    min-height: 28px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: {rgba(accent, 110)};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
}}
QScrollBar::handle:horizontal {{
    background: {p.border_strong};
    border-radius: 4px;
}}
QTabWidget::pane {{
    border: 1px solid {p.border};
    border-radius: 12px;
    background: {p.panel};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {p.muted};
    padding: 9px 16px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{
    color: {p.text};
    border-bottom: 2px solid {accent};
}}
QTabBar::tab:hover {{
    color: {p.text};
}}
QDialog#SettingsDialog {{
    background: {p.bg_soft};
}}
QFrame#SettingsHeader {{
    background: {p.panel_strong};
    border: none;
    border-bottom: 1px solid {p.border_strong};
}}
QLabel#SettingsHeading {{
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 24px;
    font-weight: 600;
    color: {p.text};
}}
QScrollArea#SettingsScroll {{
    background: transparent;
    border: none;
}}
QWidget#SettingsPage {{
    background: {p.panel};
    border: 1px solid {p.border_strong};
    border-radius: 18px;
}}
QWidget#SettingsPage QGroupBox {{
    background: {p.input_bg};
    border: 1px solid {p.border_strong};
}}
QListWidget#SettingsNav {{
    background: {p.bg_soft};
    border: none;
    border-right: 1px solid {p.border};
    border-radius: 0;
    padding: 14px 10px;
}}
QListWidget#SettingsNav::item {{
    padding: 11px 12px;
    margin: 2px 0;
    border-radius: 8px;
    color: {p.muted};
}}
QListWidget#SettingsNav::item:selected {{
    background: {accent_soft};
    color: {accent};
    border-left: 3px solid {accent};
    font-weight: 600;
}}
QListWidget#SettingsNav::item:hover {{
    background: {p.hover};
    color: {p.text};
}}
QFrame#DigestCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {rgba(accent, 34)}, stop:1 {p.panel_strong});
    border: 1px solid {p.border_strong};
    border-radius: 18px;
}}
QFrame#ActivityToast {{
    background: {p.panel_strong};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
}}
QListWidget, QTreeWidget, QTableWidget {{
    background: transparent;
    alternate-background-color: {p.hover};
    border: 1px solid {p.border};
    border-radius: 12px;
    gridline-color: {p.border};
    selection-background-color: {rgba(accent, 38)};
    selection-color: {p.text};
}}
QListWidget::item, QTreeWidget::item {{
    padding: 7px 8px;
    border-radius: 7px;
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background: {rgba(accent, 38)};
}}
QTableWidget::item {{
    padding: 7px;
}}
QHeaderView {{
    background: transparent;
    border: none;
}}
QHeaderView::section {{
    background-color: {p.bg_soft};
    color: {p.muted};
    border: none;
    border-bottom: 1px solid {p.border};
    padding: 8px;
    font-size: 11px;
    font-weight: 600;
}}
QTableView {{
    background: transparent;
    border: none;
}}
QTableCornerButton::section {{
    background: transparent;
    border: none;
}}
QMenu {{
    background: {p.panel_strong};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 22px 7px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {rgba(accent, 42)};
}}
QMenu::separator {{
    height: 1px;
    background: {p.border};
    margin: 5px 8px;
}}
QToolTip {{
    background: {p.panel_strong};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 5px 7px;
}}
QProgressBar {{
    background: {p.input_bg};
    border: none;
    border-radius: 3px;
    text-align: center;
    color: {p.text};
    height: 6px;
}}
QProgressBar::chunk {{
    background: {accent};
    border-radius: 3px;
}}
QSplitter::handle {{
    background: transparent;
}}
QTextBrowser {{
    background: transparent;
    border: none;
    selection-background-color: {rgba(accent, 90)};
}}
QTextBrowser a {{
    color: {accent};
    text-decoration: none;
}}
QTextBrowser code {{
    background: {rgba(accent, 18)};
    font-family: "Cascadia Code", "Consolas", monospace;
}}
QStatusBar {{
    background: transparent;
    color: {p.muted};
}}
QCalendarWidget QWidget {{
    alternate-background-color: {p.panel};
}}
"""


def apply_theme(app: QApplication, theme: str = "dark", accent: str = "#31d6ff") -> None:
    theme = resolve_theme(theme)
    p = palette_for(theme)
    app.setStyleSheet(build_stylesheet(theme, accent))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(p.bg))
    palette.setColor(QPalette.ColorRole.Base, QColor(p.bg_soft))
    palette.setColor(
        QPalette.ColorRole.AlternateBase,
        QColor(p.panel_strong if p.panel_strong.startswith("#") else p.bg_soft),
    )
    palette.setColor(QPalette.ColorRole.Text, QColor(p.text))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(p.text))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(p.text))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(accent))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#04131d"))
    app.setPalette(palette)
    font = QFont("Segoe UI Variable Text")
    if not font.exactMatch():
        font = QFont("Segoe UI")
    font.setPointSizeF(10.0)
    app.setFont(font)
