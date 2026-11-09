#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集中式深色设计系统。

设计原则：
1. 单一配色来源：所有颜色只在 ``Palette`` 定义，页面不写死色值。
2. 全局 QSS 用 ``objectName`` 精确控制组件；页面里若必须调用 setStyleSheet，
   **一定要带选择器**（如 ``QFrame#statCard { ... }``）。Qt 会把无选择器的
   局部样式表传播给该控件的全部子孙，曾经导致统计卡里的每个 QLabel 都长出
   彩色左边框、徽标变成深底深字而消失。
3. 层次靠「背景亮度 + 边框 + 留白」建立，而不是靠高饱和纯色块。
"""
from core.config import resource_path

_ARROW_ICON = resource_path("assets/chevron_down.svg").as_posix()


class Palette:
    # ── 背景层级（由深到浅）──
    BG_DEEP = "#080a10"
    BG = "#0b0e14"
    BG_INPUT = "#0f131c"
    SURFACE_ALT = "#11161f"
    SURFACE = "#141922"
    SURFACE_HOVER = "#1b2230"
    SELECTION = "#232c3e"

    # ── 描边 ──
    BORDER = "#252c3a"
    BORDER_STRONG = "#3a4457"
    BORDER_SOFT = "#1b212c"
    FOCUS = "#4a5870"

    # ── 文字 ──
    TEXT = "#dbe2ee"
    TEXT_STRONG = "#f5f8ff"
    TEXT_MUTED = "#8a94a8"
    TEXT_DISABLED = "#505969"

    # ── 中性主按钮 ──
    PRIMARY = "#fafafa"
    PRIMARY_HOVER = "#e9edf5"
    PRIMARY_PRESSED = "#d5dbe8"
    PRIMARY_TEXT = "#0b0e14"

    # ── 品牌强调色（靛蓝）──
    ACCENT = "#5b8cff"
    ACCENT_DARK = "#3f6fe0"
    ACCENT_LIGHT = "#93b4ff"
    ACCENT_BG = "#141f39"

    # ── 语义色 ──
    DANGER = "#e5484d"
    DANGER_HOVER = "#f0656a"
    RUNNING = "#2fbf71"
    RUNNING_BG = "#0d2a1c"
    PAUSED = "#e5a50a"
    PAUSED_BG = "#2a210a"
    STOPPED = "#5b6478"
    STOPPED_BG = "#171c26"

    LOG_BG = "#080b11"
    LOG_TEXT = "#9aa5b8"

    # ── 数据可视化辅助色（统计卡 / 标记）──
    CYAN = "#22b8cf"
    CYAN_BG = "#0c262c"
    PURPLE = "#a78bfa"
    PURPLE_BG = "#1c1533"
    ORANGE = "#f59e42"
    ORANGE_BG = "#2b1c0d"
    PINK = "#f472b6"
    PINK_BG = "#2c1222"

    THEME = "#5b6478"


FONT_FAMILIES = [
    "Noto Sans SC", "Noto Sans",
    "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI",
]
_FONT = ", ".join(f"'{f}'" for f in FONT_FAMILIES) + ", sans-serif"

# 统一渐变，避免在 QSS 里反复拼写
_GRAD_SURFACE = (
    "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
    "stop:0 #171d28, stop:1 #12171f)"
)
_GRAD_STAT = (
    "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
    "stop:0 #171d28, stop:1 #11161f)"
)


def build_stylesheet() -> str:
    p = Palette
    return f"""
* {{ font-family: {_FONT}; }}

QWidget {{
    color: {p.TEXT};
    font-size: 14px;
    background: transparent;
}}

/* ─── 窗口 / 视图底色 ───
   qfluentwidgets 的标题栏与导航栏本身不画背景（交给 DWM 合成），在浅色系统
   主题下会透出白底；这里统一刷成不透明深色，保证任何系统主题下观感一致。 */
FluentWindow, QStackedWidget {{ background-color: {p.BG}; }}
FluentTitleBar, TitleBar, FluentWidgetTitleBar {{
    background-color: {p.BG_DEEP};
    border-bottom: 1px solid {p.BORDER_SOFT};
}}
CaptionLabel#titleLabel {{
    color: {p.TEXT_MUTED};
    font-size: 12px;
    letter-spacing: 0.4px;
}}
NavigationInterface, NavigationPanel {{
    background-color: {p.SURFACE_ALT};
}}
NavigationInterface {{ border-right: 1px solid {p.BORDER_SOFT}; }}
QScrollArea {{ background-color: {p.BG}; border: none; }}
QWidget#qt_scrollarea_viewport {{ background-color: {p.BG}; }}
QWidget#pageInner {{ background-color: {p.BG}; }}

QToolTip {{
    background: {p.SURFACE};
    color: {p.TEXT};
    border: 1px solid {p.BORDER_STRONG};
    padding: 7px 11px;
    border-radius: 8px;
    font-size: 13px;
}}

#homePage, #clickerPage, #matcherPage, #recorderPage,
#keyboardPage, #settingsPage {{ background: {p.BG}; }}

/* ─── 卡片 ─── */
QFrame#card {{
    background: {_GRAD_SURFACE};
    border: 1px solid {p.BORDER};
    border-radius: 14px;
}}
QFrame#card:hover {{ border-color: {p.BORDER_STRONG}; }}
QFrame#statCard {{
    background: {_GRAD_STAT};
    border: 1px solid {p.BORDER};
    border-radius: 13px;
    padding: 12px;
}}
QFrame#statCard:hover {{ border-color: {p.BORDER_STRONG}; }}
QFrame#accentCard {{
    background: {p.ACCENT_BG};
    border: 1px solid rgba(91, 140, 255, 0.22);
    border-radius: 14px;
}}
QFrame#actionBar {{
    background: {p.SURFACE_ALT};
    border-top: 1px solid {p.BORDER};
}}
QFrame#segmented {{
    background: {p.BG_INPUT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
}}

/* ─── 文字层级 ─── */
QLabel#pageTitle {{
    color: {p.TEXT_STRONG};
    font-size: 25px;
    font-weight: 700;
    letter-spacing: 0.6px;
}}
QLabel#pageSubtitle {{ color: {p.TEXT_MUTED}; font-size: 13px; }}
QLabel#sectionTitle {{
    color: {p.TEXT_STRONG};
    font-size: 14px;
    font-weight: 600;
    padding-left: 10px;
    border-left: 3px solid {p.ACCENT};
}}
QLabel#fieldLabel {{ color: {p.TEXT}; font-size: 13px; }}
QLabel#statTitle {{
    color: {p.TEXT_MUTED};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.8px;
}}
QLabel#statValue {{
    color: {p.TEXT_STRONG};
    font-size: 24px;
    font-weight: 700;
    font-family: "Consolas", monospace;
}}
QLabel#statValueSmall {{
    color: {p.TEXT_STRONG};
    font-size: 18px;
    font-weight: 600;
    font-family: "Consolas", monospace;
}}
QLabel#caption {{ color: {p.TEXT_MUTED}; font-size: 12px; }}
QLabel#hint {{ color: {p.ACCENT_LIGHT}; font-size: 12px; }}
QLabel#badge {{
    color: #ffffff;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #6b98ff, stop:1 #4a78ec);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.2px;
}}
QLabel#badgeGreen {{
    color: {p.RUNNING}; background: {p.RUNNING_BG};
    border: 1px solid rgba(47,191,113,0.28);
    border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;
}}
QLabel#badgeYellow {{
    color: {p.PAUSED}; background: {p.PAUSED_BG};
    border: 1px solid rgba(229,165,10,0.28);
    border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;
}}
QLabel#badgeRed {{
    color: {p.DANGER}; background: rgba(229,72,77,0.10);
    border: 1px solid rgba(229,72,77,0.28);
    border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;
}}

/* ─── 按钮 ─── */
QPushButton {{
    background: rgba(255, 255, 255, 0.035);
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 9px 20px;
    font-size: 14px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {p.SURFACE_HOVER}; border-color: {p.BORDER_STRONG};
}}
QPushButton:pressed {{ background: {p.BG_INPUT}; border-color: {p.FOCUS}; }}
QPushButton:disabled {{
    color: {p.TEXT_DISABLED};
    background: rgba(255, 255, 255, 0.02);
    border-color: {p.BORDER_SOFT};
}}
QPushButton:focus {{ outline: none; }}

QPushButton[kind="primary"], QPushButton[kind="accent"] {{
    background: {p.ACCENT}; border-color: {p.ACCENT};
    color: #ffffff; font-weight: 600;
}}
QPushButton[kind="danger"] {{
    background: {p.DANGER}; border-color: {p.DANGER};
    color: #ffffff; font-weight: 600;
}}
QPushButton[kind="ghost"] {{ background: transparent; }}
QPushButton[kind="success"] {{
    background: {p.RUNNING}; border-color: {p.RUNNING};
    color: #ffffff; font-weight: 600;
}}
QPushButton[kind="warning"] {{
    background: {p.PAUSED}; border-color: {p.PAUSED};
    color: #241a05; font-weight: 600;
}}

QPushButton#segment {{
    background: transparent; border: none; border-radius: 8px;
    padding: 8px 20px; color: {p.TEXT_MUTED}; font-size: 13px;
}}
QPushButton#segment:hover {{ color: {p.TEXT}; }}
QPushButton#segment:checked {{
    background: {p.SELECTION}; color: {p.TEXT_STRONG}; font-weight: 600;
}}

/* ─── 输入框 / 下拉 / 文本区 ─── */
QLineEdit, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{
    background: {p.BG_INPUT};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 9px;
    padding: 8px 12px;
    font-size: 14px;
    selection-background-color: {p.SELECTION};
    selection-color: {p.TEXT_STRONG};
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QTextEdit:hover, QPlainTextEdit:hover {{ border-color: {p.BORDER_STRONG}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {p.ACCENT};
    background: {p.SURFACE_ALT};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {p.TEXT_DISABLED}; background: {p.BG_DEEP};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 22px; border: none; background: transparent;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background: {p.SURFACE_HOVER};
}}

QComboBox {{
    background: {p.BG_INPUT};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 9px;
    padding: 8px 12px;
    min-height: 20px;
}}
QComboBox:hover {{ border-color: {p.BORDER_STRONG}; }}
QComboBox:focus, QComboBox:on {{ border-color: {p.ACCENT}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    border: none; background: transparent; width: 28px;
}}
QComboBox::down-arrow {{
    image: url("{_ARROW_ICON}"); width: 12px; height: 12px;
}}
QComboBox QAbstractItemView {{
    background: {p.SURFACE};
    color: {p.TEXT};
    border: 1px solid {p.BORDER_STRONG};
    border-radius: 10px;
    padding: 6px;
    selection-background-color: {p.SELECTION};
    selection-color: {p.TEXT_STRONG};
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    background: transparent; color: {p.TEXT};
    padding: 6px 10px; border-radius: 6px; min-height: 26px;
}}
QComboBox QAbstractItemView::item:selected {{
    background: {p.SELECTION}; color: {p.TEXT_STRONG};
}}

QTextEdit, QPlainTextEdit {{
    background: {p.LOG_BG};
    font-size: 13px;
    font-family: "Consolas", monospace;
}}

/* ─── 列表 / 树 / 表格 ─── */
QListWidget, QTreeWidget, QTableWidget, QListView {{
    background: {p.BG_DEEP};
    color: {p.TEXT};
    border: 1px solid {p.BORDER};
    border-radius: 10px;
    padding: 6px;
    outline: none;
}}
QListWidget::item, QTreeWidget::item {{
    padding: 7px 9px; border-radius: 6px; color: {p.TEXT};
}}
QListWidget::item:hover, QTreeWidget::item:hover {{
    background: {p.SURFACE_HOVER};
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background: {p.ACCENT_BG}; color: {p.TEXT_STRONG};
}}
QSplitter::handle {{ background: {p.BORDER_SOFT}; }}

/* ─── 滑块 ─── */
QSlider::groove:horizontal {{
    background: {p.BORDER}; height: 6px; border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {p.ACCENT_LIGHT}; width: 18px; height: 18px;
    margin: -6px 0; border-radius: 9px; border: 2px solid {p.BG};
}}
QSlider::handle:horizontal:hover {{
    background: #ffffff; width: 20px; height: 20px;
    margin: -7px 0; border-radius: 10px;
}}
QSlider::sub-page:horizontal {{ background: {p.ACCENT}; border-radius: 3px; }}

/* ─── 复选框 / 单选按钮 ─── */
QCheckBox, QRadioButton {{ color: {p.TEXT}; spacing: 10px; font-size: 14px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 18px; height: 18px;
    border: 2px solid {p.BORDER_STRONG};
    border-radius: 5px;
    background: {p.BG_INPUT};
}}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {p.ACCENT};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {p.ACCENT}; border-color: {p.ACCENT};
}}

/* ─── 滚动条 ─── */
QScrollBar:vertical {{
    background: transparent; width: 8px; margin: 3px;
}}
QScrollBar::handle:vertical {{
    background: rgba(138, 148, 168, 0.38); border-radius: 4px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba(138, 148, 168, 0.75); }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{
    background: transparent; height: 8px; margin: 3px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(138, 148, 168, 0.38); border-radius: 4px; min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: rgba(138, 148, 168, 0.75); }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ─── 进度条 ─── */
QProgressBar {{
    background: {p.BORDER}; border: none; border-radius: 4px;
    height: 8px; text-align: center; color: {p.TEXT_MUTED};
}}
QProgressBar::chunk {{ background: {p.ACCENT}; border-radius: 4px; }}

/* ─── 设置页：顶部栏 / 分类导航 / 底部操作栏 ─── */
QFrame#settingsTopBar {{
    background: {p.SURFACE_ALT};
    border-bottom: 1px solid {p.BORDER};
}}
QLabel#searchIcon {{ color: {p.TEXT_MUTED}; font-size: 15px; }}
QLineEdit#settingsSearch {{
    background: transparent; border: none;
    padding: 6px 4px; font-size: 14px; color: {p.TEXT};
}}
QLineEdit#settingsSearch:focus {{ border: none; background: transparent; }}
QWidget#settingsNav {{
    background: {_GRAD_SURFACE};
    border: 1px solid {p.BORDER};
    border-radius: 14px;
    padding: 8px;
}}
QLabel#navHint {{
    color: {p.TEXT_MUTED}; font-size: 12px; font-weight: 600;
    padding: 4px 10px 8px; letter-spacing: 0.6px;
}}
QPushButton#settingsNavItem {{
    background: transparent; border: none; border-radius: 9px;
    padding: 11px 14px; color: {p.TEXT_MUTED};
    font-size: 14px; font-weight: 500; text-align: left; outline: none;
}}
QPushButton#settingsNavItem:hover {{
    background: {p.SURFACE_HOVER}; color: {p.TEXT};
}}
QPushButton#settingsNavItem[active="true"] {{
    background: {p.ACCENT_BG}; color: {p.ACCENT_LIGHT}; font-weight: 600;
}}
QFrame#settingsBottomBar {{
    background: {p.SURFACE_ALT};
    border-top: 1px solid {p.BORDER};
}}

/* ─── 菜单 ─── */
QMenu {{
    background: {p.SURFACE}; color: {p.TEXT};
    border: 1px solid {p.BORDER_STRONG}; border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p.ACCENT_BG}; color: {p.TEXT_STRONG}; }}
"""


def _gradient(a: str, b: str) -> str:
    return (f"qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {a}, stop:1 {b})")


def button_stylesheet(kind="ghost"):
    """返回某个按钮种类的完整 QSS（含 hover / pressed / disabled）。

    必须直接 setStyleSheet 到按钮上：qfluentwidgets 深色主题下仅靠 app 级
    ``QPushButton[kind="..."]`` 上色不稳定（曾出现白底白字）。
    """
    p = Palette
    font = _FONT
    # (背景, 文字, hover 背景, pressed 背景, 边框, hover 边框)
    styles = {
        "primary": (_gradient("#6b98ff", "#4a78ec"), "#ffffff",
                    _gradient("#7ea6ff", "#5583f2"),
                    _gradient("#4a78ec", "#3b63c9"), "#6b98ff", "#8fb4ff"),
        "accent":  (_gradient("#6b98ff", "#4a78ec"), "#ffffff",
                    _gradient("#7ea6ff", "#5583f2"),
                    _gradient("#4a78ec", "#3b63c9"), "#6b98ff", "#8fb4ff"),
        "ghost":   ("rgba(255, 255, 255, 0.035)", p.TEXT,
                    "rgba(255, 255, 255, 0.09)", "rgba(255, 255, 255, 0.02)",
                    p.BORDER, p.BORDER_STRONG),
        "success": (_gradient("#3ad389", "#20a05d"), "#ffffff",
                    _gradient("#4ade95", "#25ad66"),
                    _gradient("#20a05d", "#18844c"), "#3ad389", "#4ade95"),
        "danger":  (_gradient("#ef5b60", "#cf3339"), "#ffffff",
                    _gradient("#f56e73", "#dc3f45"),
                    _gradient("#cf3339", "#b3282e"), "#ef5b60", "#f56e73"),
        "warning": (_gradient("#f0b429", "#d99408"), "#241a05",
                    _gradient("#f7c247", "#e5a011"),
                    _gradient("#d99408", "#bd7c06"), "#f0b429", "#f7c247"),
    }
    bg, fg, hover, pressed, border, hover_border = styles.get(kind, styles["ghost"])
    return f"""QPushButton {{
    background: {bg};
    color: {fg};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 9px 20px;
    font-size: 14px;
    font-weight: 600;
    font-family: {font};
}}
QPushButton:hover {{ background: {hover}; border-color: {hover_border}; }}
QPushButton:pressed {{ background: {pressed}; border-color: {border}; }}
QPushButton:focus {{ outline: none; }}
QPushButton:disabled {{
    color: {p.TEXT_DISABLED};
    background: rgba(255, 255, 255, 0.02);
    border-color: {p.BORDER_SOFT};
}}"""


def apply_theme(app, window=None):
    """应用全局字体、qfluentwidgets 深色主题与本项目设计系统。"""
    from PySide6.QtGui import QFont
    from qfluentwidgets import Theme, setTheme, setThemeColor

    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)

    setTheme(Theme.DARK)
    setThemeColor(Palette.ACCENT)
    # 追加而非替换：保留 qfluentwidgets 自带的窗口 chrome / 导航样式。
    existing = app.styleSheet()
    if existing and existing.strip():
        app.setStyleSheet(existing + "\n" + build_stylesheet())
    else:
        app.setStyleSheet(build_stylesheet())
    if window is not None:
        setup_window_chrome(window)


def setup_window_chrome(window):
    """窗口级外观初始化（必须在 MainWindow 构造完成后调用）。

    - 关闭 Mica：避免标题栏 / 导航栏透出系统浅色底，保证深色主题一致。
    - 展开左侧导航：只显示图标太单薄，展开后图标 + 文字一目了然。
    """
    try:
        window.setMicaEffectEnabled(False)
    except Exception:
        pass
    try:
        nav = window.navigationInterface
        nav.setExpandWidth(176)
        nav.expand()
        # 本应用没有多级页面栈，左上角的返回箭头点了没反应，直接隐藏更干净。
        try:
            nav.setReturnButtonVisible(False)
        except Exception:
            pass
    except Exception:
        pass
