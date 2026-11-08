#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集中式扁平主题（增强版）"""
from pathlib import Path


_ARROW_ICON = (
    Path(__file__).resolve().parent.parent / "assets" / "chevron_down.svg"
).as_posix()


class Palette:
    BG = "#0a0a0c"
    BG_INPUT = "#141416"
    SURFACE = "#161618"
    SURFACE_HOVER = "#1e1e22"
    SELECTION = "#2a2a30"
    BORDER = "#333338"
    BORDER_STRONG = "#4a4a52"
    BORDER_SOFT = "#1a1a1e"
    FOCUS = "#505058"

    TEXT = "#e4e4e7"
    TEXT_STRONG = "#fafafa"
    TEXT_MUTED = "#71717a"
    TEXT_DISABLED = "#404040"

    PRIMARY = "#fafafa"
    PRIMARY_HOVER = "#e4e4e7"
    PRIMARY_PRESSED = "#d4d4d8"
    PRIMARY_TEXT = "#0a0a0c"

    DANGER = "#dc2626"
    DANGER_HOVER = "#ef4444"

    RUNNING = "#22c55e"
    RUNNING_BG = "#0a2e1a"
    PAUSED = "#eab308"
    PAUSED_BG = "#2e2a0a"
    STOPPED = "#52525b"
    STOPPED_BG = "#1a1a1e"

    LOG_BG = "#08080a"
    LOG_TEXT = "#a1a1aa"

    ACCENT = "#3b82f6"
    ACCENT_LIGHT = "#60a5fa"
    ACCENT_BG = "#0a1a2e"

    CYAN = "#06b6d4"
    CYAN_BG = "#0a2428"
    PURPLE = "#a855f7"
    PURPLE_BG = "#1a0a2e"
    ORANGE = "#f97316"
    ORANGE_BG = "#2e1a0a"
    PINK = "#ec4899"
    PINK_BG = "#2e0a1a"

    THEME = "#52525b"


FONT_FAMILIES = [
    "Noto Sans SC", "Noto Sans",
    "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI",
]
_FONT = ", ".join(f"'{f}'" for f in FONT_FAMILIES) + ", sans-serif"


def build_stylesheet() -> str:
    p = Palette
    return f"""
* {{
    font-family: {_FONT};
}}
/* 只移除控件的虚线焦点框，键盘操作时仍然要能看出焦点在哪：
   输入框 / 下拉框 / 按钮各自已有边框或背景变化，这里补一条统一的焦点描边。 */
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {p.ACCENT};
}}
QWidget {{
    color: {p.TEXT};
    font-size: 14px;
    background: transparent;
}}
QToolTip {{
    background: {p.SURFACE};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 13px;
}}

#homePage, #clickerPage, #matcherPage, #recorderPage, #keyboardPage, #settingsPage {{
    background: {p.BG};
}}

/* ─── 卡片 ─── */
QFrame#card {{
    background: {p.SURFACE};
    border: 1px solid {p.BORDER};
    border-radius: 14px;
}}
QFrame#card:hover {{
    border-color: {p.BORDER_STRONG};
}}
QFrame#statCard {{
    background: transparent;
    border: 1px solid {p.BORDER};
    border-radius: 12px;
    padding: 12px;
}}
QFrame#statCard:hover {{
    border-color: {p.BORDER_STRONG};
}}
QFrame#accentCard {{
    background: {p.ACCENT_BG};
    border: 1px solid rgba(59, 130, 246, 0.2);
    border-radius: 14px;
}}

/* ─── 文字层级 ─── */
QLabel#pageTitle {{ color: {p.TEXT_STRONG}; font-size: 24px; font-weight: 700; letter-spacing: 0.5px; }}
QLabel#pageSubtitle {{ color: {p.TEXT_MUTED}; font-size: 13px; font-weight: 400; }}
QLabel#sectionTitle {{ color: {p.TEXT_STRONG}; font-size: 15px; font-weight: 600; }}
QLabel#fieldLabel {{ color: {p.TEXT}; font-size: 13px; }}
QLabel#statTitle {{ color: {p.TEXT_MUTED}; font-size: 11px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.5px; }}
QLabel#statValue {{ color: {p.TEXT_STRONG}; font-size: 22px; font-weight: 700; font-family: "Consolas", monospace; }}
QLabel#statValueSmall {{ color: {p.TEXT_STRONG}; font-size: 18px; font-weight: 600; font-family: "Consolas", monospace; }}
QLabel#caption {{ color: {p.TEXT_MUTED}; font-size: 12px; }}
QLabel#hint {{ color: {p.ACCENT_LIGHT}; font-size: 12px; font-style: italic; }}
QLabel#badge {{ color: {p.PRIMARY_TEXT}; background: {p.PRIMARY}; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}
QLabel#badgeGreen {{ color: {p.RUNNING}; background: {p.RUNNING_BG}; border: 1px solid rgba(34,197,94,0.2); border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }}
QLabel#badgeYellow {{ color: {p.PAUSED}; background: {p.PAUSED_BG}; border: 1px solid rgba(234,179,8,0.2); border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }}
QLabel#badgeRed {{ color: {p.DANGER}; background: rgba(220,38,38,0.1); border: 1px solid rgba(220,38,38,0.2); border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }}

/* ─── 按钮 ─── */
QPushButton {{
    background: {p.SURFACE};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 10px 20px;
    font-size: 14px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {p.SURFACE_HOVER}; border-color: {p.BORDER_STRONG}; }}
QPushButton:pressed {{ background: {p.BG}; border-color: {p.FOCUS}; }}
QPushButton:disabled {{ color: {p.TEXT_DISABLED}; background: {p.SURFACE}; border-color: {p.BORDER_SOFT}; }}

QPushButton[kind="primary"] {{
    background: {p.PRIMARY};
    border: 1px solid {p.PRIMARY};
    color: {p.PRIMARY_TEXT};
    font-weight: 600;
}}
QPushButton[kind="primary"]:hover {{ background: {p.PRIMARY_HOVER}; border-color: {p.PRIMARY_HOVER}; }}
QPushButton[kind="primary"]:pressed {{ background: {p.PRIMARY_PRESSED}; border-color: {p.PRIMARY_PRESSED}; }}
QPushButton[kind="primary"]:disabled {{ background: {p.SELECTION}; border-color: {p.SELECTION}; color: {p.TEXT_DISABLED}; }}

QPushButton[kind="danger"] {{
    background: {p.DANGER};
    border: 1px solid {p.DANGER};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton[kind="danger"]:hover {{ background: {p.DANGER_HOVER}; border-color: {p.DANGER_HOVER}; }}

QPushButton[kind="ghost"] {{
    background: transparent;
    border: 1px solid {p.BORDER};
}}
QPushButton[kind="ghost"]:hover {{ background: {p.SURFACE}; border-color: {p.BORDER_STRONG}; }}

QPushButton[kind="success"] {{
    background: {p.RUNNING};
    border: 1px solid {p.RUNNING};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton[kind="success"]:hover {{ background: #16a34a; border-color: #16a34a; }}

QPushButton[kind="warning"] {{
    background: {p.PAUSED};
    border: 1px solid {p.PAUSED};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton[kind="warning"]:hover {{ background: #ca8a04; border-color: #ca8a04; }}

QPushButton[kind="accent"] {{
    background: {p.ACCENT};
    border: 1px solid {p.ACCENT};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton[kind="accent"]:hover {{ background: #2563eb; border-color: #2563eb; }}

/* ─── 输入框 ─── */
QLineEdit, QSpinBox {{
    background: {p.BG_INPUT};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 8px 12px;
    font-size: 14px;
    selection-background-color: {p.SELECTION};
    selection-color: {p.TEXT_STRONG};
}}
QLineEdit:hover, QSpinBox:hover {{ border-color: {p.BORDER_STRONG}; }}
QLineEdit:focus, QSpinBox:focus {{ border: 1px solid {p.ACCENT}; background: {p.SURFACE}; }}
QLineEdit:disabled, QSpinBox:disabled {{ color: {p.TEXT_DISABLED}; }}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 22px;
    border: none;
    background: transparent;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background: {p.SURFACE_HOVER};
}}

/* ─── 下拉框 ─── */
QComboBox {{
    background: {p.BG_INPUT};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 8px 12px;
    min-height: 20px;
}}
QComboBox:hover {{ border-color: {p.BORDER_STRONG}; }}
QComboBox:focus, QComboBox:on {{ border-color: {p.ACCENT}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    background: transparent;
    width: 28px;
}}
QComboBox::down-arrow {{
    /* 用一张 SVG 折线箭头；Qt 的 ::down-arrow 不支持 CSS 三角形 hack
       （透明左右边框 + 实心上边框会被画成一个实心小方块）。 */
    image: url({_ARROW_ICON});
    width: 12px;
    height: 12px;
}}
QComboBox QAbstractItemView {{
    background: {p.SURFACE};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 6px;
    selection-background-color: {p.SELECTION};
    selection-color: {p.TEXT_STRONG};
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    background: transparent;
    color: {p.TEXT};
    padding: 6px 10px;
    border-radius: 6px;
    min-height: 26px;
}}
QComboBox QAbstractItemView::item:selected {{
    background: {p.SELECTION};
    color: {p.TEXT_STRONG};
}}

/* ─── 文本区 ─── */
QTextEdit {{
    background: {p.BG_INPUT};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 10px;
    selection-background-color: {p.SELECTION};
    selection-color: {p.TEXT_STRONG};
    font-size: 13px;
    font-family: "Consolas", monospace;
}}
QTextEdit:focus {{ border: 1px solid {p.ACCENT}; }}

/* ─── 滑块 ─── */
QSlider::groove:horizontal {{
    background: {p.BORDER};
    height: 6px;
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {p.PRIMARY};
    width: 18px;
    height: 18px;
    margin: -6px 0;
    border-radius: 9px;
    border: 2px solid {p.BG};
}}
QSlider::handle:horizontal:hover {{
    background: {p.PRIMARY_HOVER};
    width: 20px;
    height: 20px;
    margin: -7px 0;
    border-radius: 10px;
}}
QSlider::sub-page:horizontal {{
    background: {p.ACCENT};
    border-radius: 3px;
}}

/* ─── 复选框 ─── */
QCheckBox {{
    color: {p.TEXT};
    spacing: 10px;
    font-size: 14px;
}}
QCheckBox::indicator {{
    width: 20px;
    height: 20px;
    border: 2px solid {p.BORDER_STRONG};
    border-radius: 6px;
    background: {p.BG_INPUT};
}}
QCheckBox::indicator:hover {{ border-color: {p.ACCENT}; }}
QCheckBox::indicator:checked {{
    background: {p.ACCENT};
    border-color: {p.ACCENT};
}}
QCheckBox::indicator:checked:hover {{
    background: #2563eb;
    border-color: #2563eb;
}}

/* ─── 单选按钮 ─── */
QRadioButton {{
    color: {p.TEXT};
    spacing: 10px;
    font-size: 14px;
}}
QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border: 2px solid {p.BORDER_STRONG};
    border-radius: 9px;
    background: {p.BG_INPUT};
}}
QRadioButton::indicator:hover {{ border-color: {p.ACCENT}; }}
QRadioButton::indicator:checked {{
    background: {p.ACCENT};
    border-color: {p.ACCENT};
}}

/* ─── 滚动条 ─── */
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px;
}}
QScrollBar::handle:vertical {{
    background: {p.BORDER};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p.BORDER_STRONG};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 4px;
}}
QScrollBar::handle:horizontal {{
    background: {p.BORDER};
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {p.BORDER_STRONG};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ─── 分段按钮 ─── */
QFrame#segmented {{
    background: {p.BG_INPUT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
}}
QPushButton#segment {{
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 8px 20px;
    color: {p.TEXT_MUTED};
    font-size: 13px;
}}
QPushButton#segment:hover {{ color: {p.TEXT}; }}
QPushButton#segment:checked {{
    background: {p.SELECTION};
    color: {p.TEXT_STRONG};
    font-weight: 600;
}}

/* ─── 进度条 ─── */
QProgressBar {{
    background: {p.BORDER};
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}
QProgressBar::chunk {{
    background: {p.ACCENT};
    border-radius: 4px;
}}
"""


def apply_theme(app, window=None):
    from PySide6.QtGui import QFont
    from qfluentwidgets import Theme, setTheme, setThemeColor

    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)

    setTheme(Theme.DARK)
    setThemeColor(Palette.ACCENT)
    app.setStyleSheet(build_stylesheet())
    if window is not None:
        try:
            window.setMicaEffectEnabled(False)
        except Exception:
            pass
