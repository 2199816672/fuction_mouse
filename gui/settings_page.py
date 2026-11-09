#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置页面"""
import sys
import os
import logging
import threading
import winreg
from PySide6.QtCore import Qt, Signal, QThread, QEvent
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget, QTextEdit,
    QScrollArea,
)

APP_NAME = "Function Mouse"
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

from core import ocr_models
from core.config import APP_VERSION
from gui.theme import Palette, button_stylesheet
from gui.widgets import FlatCheckBox

OCR_AUTO_LABEL = "自动（RapidOCR 默认）"
OCR_CUSTOM_LABEL = "自定义（本地导入）"

# 搜索框获得 / 失去焦点时的外框样式（运行时切换，不依赖 qfluentwidgets 焦点态）
_SEARCH_NORMAL = (
    f"QFrame#searchBox {{ background: {Palette.BG_INPUT}; "
    f"border: 1px solid {Palette.BORDER}; border-radius: 10px; "
    f"padding: 4px 10px; }}"
)
_SEARCH_FOCUS = (
    f"QFrame#searchBox {{ background: {Palette.SURFACE}; "
    f"border: 1px solid {Palette.ACCENT}; border-radius: 10px; "
    f"padding: 4px 10px; }}"
)


class _OCRDownloadWorker(QThread):
    """在后台下载 OCR 模型，避免设置页卡死。"""

    progress = Signal(int, int, str)
    done = Signal(bool, str)

    def __init__(self, preset, stop_event, parent=None):
        super().__init__(parent)
        self.preset = preset
        self._stop_event = stop_event

    def run(self):
        try:
            folder = ocr_models.download_preset(
                self.preset,
                ocr_models.MODELS_DIR,
                progress=lambda done, total, label: self.progress.emit(
                    done, total, label
                ),
                stop_event=self._stop_event,
            )
            self.done.emit(True, str(folder))
        except ocr_models.DownloadCancelled:
            self.done.emit(False, "已取消下载")
        except Exception as exc:  # 网络错误、校验失败等
            self.done.emit(False, f"下载失败: {exc}")



def set_autostart(enable):
    if getattr(sys, "frozen", False):
        command = f'"{sys.executable}" --minimized'
    else:
        script = os.path.abspath(sys.argv[0])
        python = sys.executable
        pythonw = os.path.join(os.path.dirname(python), "pythonw.exe")
        if os.name == "nt" and os.path.exists(pythonw):
            python = pythonw
        command = f'"{python}" "{script}" --minimized'
    key = None
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                             winreg.KEY_SET_VALUE)
        if enable:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        return True
    except Exception:
        return False
    finally:
        # SetValueEx 可能被安全软件拦截并抛异常，句柄必须照常关闭
        if key is not None:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass


def get_autostart():
    key = None
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                             winreg.KEY_READ)
        winreg.QueryValueEx(key, APP_NAME)
        return True
    except Exception:
        return False
    finally:
        if key is not None:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass


class SettingsPage(QWidget):
    saveClicked = Signal()
    resetClicked = Signal()
    checkUpdate = Signal()
    openAbout = Signal()
    ocrModelChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self._switches = {}
        self._combo_labels = {}
        self._ocr_det_path = ""
        self._ocr_rec_path = ""
        self._ocr_worker = None
        self._ocr_stop = None
        self._ocr_busy = False
        self._suppress_ocr_change = False
        self._shutting_down = False
        # 前端布局 / 搜索 / 导航状态
        self._search_rows = []   # (控件, 所属卡片, 关键词)
        self._all_cards = []     # 所有参与搜索显隐的卡片
        self._nav_items = []     # (导航按钮, 目标卡片)
        self._nav_spec = []      # (分类名, 卡片)
        self._current_card = None
        self._scroll = None
        self._search_box = None
        self._search_edit = None
        self._no_results = None
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── 顶部栏：标题 + 搜索 ──
        outer.addWidget(self._build_top_bar())

        # ── 卡片（按导航顺序构建）──
        general_card, gc = self._make_card("通用设置")
        self._current_card = general_card
        self._add_switch_row(gc, "close_to_tray", "关闭时最小化到托盘",
                             "关闭窗口后程序将在系统托盘中继续运行")
        self._add_switch_row(gc, "auto_start_boot", "开机自启动",
                             "系统启动时自动运行 Function Mouse（写入注册表）")
        self._add_switch_row(gc, "auto_check_update", "自动检测更新",
                             "启动时自动检查新版本；私有仓库需本机已登录 GitHub CLI 或设置 GITHUB_TOKEN")

        ocr_card = self._build_ocr_card()

        hotkey_card, hc = self._make_card("快捷键（按功能）")
        self._current_card = hotkey_card
        mouse_opt = ["鼠标中键"]
        self._add_combo_row(hc, "hk_clicker", "连点器 开始/暂停", ["F6", "F5", "F7", "F10", "F11"] + mouse_opt)
        self._add_combo_row(hc, "hk_matcher", "识图点击 开始/暂停", ["F7", "F5", "F6", "F10", "F11"] + mouse_opt)
        self._add_combo_row(hc, "hk_recorder", "录制回放 开始/暂停", ["F5", "F6", "F7", "F10", "F11"] + mouse_opt)
        self._add_combo_row(hc, "hk_keyboard", "键盘模拟 开始/暂停", ["F10", "F5", "F6", "F7", "F11"] + mouse_opt)
        self._add_combo_row(hc, "hk_stop", "紧急停止（所有功能）", ["F8", "F3", "F9", "F12", "Esc"] + mouse_opt)
        self._add_combo_row(hc, "hk_capture_pos", "捕获光标坐标（连点器固定位置）", ["F9", "F2", "F4", "F12", "禁用"])
        self._add_combo_row(hc, "hk_jump_pos", "光标跳转到固定位置", ["F11", "F2", "F4", "F12", "禁用"])

        self.hotkey_warning = QLabel("")
        self.hotkey_warning.setObjectName("caption")
        self.hotkey_warning.setStyleSheet(f"QLabel {{ color: {Palette.DANGER}; background: transparent; }}")
        self.hotkey_warning.setWordWrap(True)
        self.hotkey_warning.hide()
        hc.addWidget(self.hotkey_warning)

        log_card, lc = self._make_card("日志设置")
        self._current_card = log_card
        self._add_combo_row(lc, "log_max_lines", "最大日志行数",
                            ["200", "500", "1000", "2000", "5000"])

        about_card, ac = self._make_card("关于")
        about_row = QHBoxLayout()
        about_row.setSpacing(12)
        self.about_btn = QPushButton("  关于 Function Mouse")
        self.about_btn.setStyleSheet(button_stylesheet("ghost"))
        self.about_btn.setMinimumHeight(38)
        self.about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.about_btn.clicked.connect(self.openAbout.emit)
        about_row.addWidget(self.about_btn, 1)
        self.update_btn = QPushButton("  检查更新")
        self.update_btn.setStyleSheet(button_stylesheet("accent"))
        self.update_btn.setMinimumHeight(38)
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.clicked.connect(self.checkUpdate.emit)
        about_row.addWidget(self.update_btn, 1)
        ac.addLayout(about_row)
        self._search_rows.append(
            (about_card, about_card, "关于 关于 function mouse 检查更新 更新 版本".lower()))

        # 导航规格（分类名 → 卡片）
        self._nav_spec = [
            ("通用", general_card),
            ("文字识别", ocr_card),
            ("快捷键", hotkey_card),
            ("日志", log_card),
            ("关于", about_card),
        ]

        # ── 导航（左侧）──
        nav = self._build_nav()

        # ── 滚动内容（右侧）──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self._scroll = scroll

        container = QWidget()
        container.setObjectName("pageInner")
        content = QVBoxLayout(container)
        content.setContentsMargins(20, 8, 20, 16)
        content.setSpacing(16)
        content.addWidget(general_card)
        content.addWidget(ocr_card)
        content.addWidget(hotkey_card)
        content.addWidget(log_card)
        content.addWidget(about_card)

        self._no_results = QLabel("未找到匹配的设置项")
        self._no_results.setObjectName("caption")
        self._no_results.setAlignment(Qt.AlignCenter)
        self._no_results.hide()
        content.addWidget(self._no_results)

        # 操作日志（始终在底部，占满剩余高度）
        logview_card = QFrame()
        logview_card.setObjectName("card")
        logview_layout = QVBoxLayout(logview_card)
        logview_layout.setContentsMargins(16, 12, 16, 12)
        logview_layout.setSpacing(10)
        log_title = QLabel("操作日志")
        log_title.setObjectName("sectionTitle")
        logview_layout.addWidget(log_title)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(80)
        logview_layout.addWidget(self.log_text)
        self._all_cards.append(logview_card)
        self._search_rows.append((logview_card, logview_card, "操作日志 日志 log".lower()))
        content.addWidget(logview_card, 1)

        scroll.setWidget(container)

        # ── 主体：内容（左）+ 分类导航（右）──
        body_widget = QWidget()
        body = QHBoxLayout(body_widget)
        body.setContentsMargins(16, 12, 16, 0)
        body.setSpacing(16)
        body.addWidget(scroll, 1)
        body.addWidget(nav)
        outer.addWidget(body_widget, 1)

        # ── 底部固定操作栏 ──
        outer.addWidget(self._build_bottom_bar())

        # 滚动联动导航高亮
        self._scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        if self._nav_items:
            self._set_active_nav(self._nav_items[0][0])

    # ─── 布局构件 ──────────────────────────────
    def _make_card(self, title_text):
        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(20, 16, 20, 16)
        inner.setSpacing(4)
        if title_text:
            inner.addWidget(self._section(title_text))
        self._all_cards.append(card)
        return card, inner

    def _build_top_bar(self):
        top = QFrame()
        top.setObjectName("settingsTopBar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(24, 18, 24, 18)
        tl.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(2)
        trow = QHBoxLayout()
        trow.setSpacing(10)
        title = QLabel("设置")
        title.setObjectName("pageTitle")
        trow.addWidget(title)
        self.badge = QLabel("SETTINGS")
        self.badge.setObjectName("badge")
        trow.addWidget(self.badge)
        trow.addStretch(1)
        left.addLayout(trow)
        subtitle = QLabel("应用配置与偏好设置")
        subtitle.setObjectName("pageSubtitle")
        left.addWidget(subtitle)
        tl.addLayout(left)

        tl.addStretch(1)

        self._search_box = QFrame()
        self._search_box.setObjectName("searchBox")
        sl = QHBoxLayout(self._search_box)
        sl.setContentsMargins(10, 4, 10, 4)
        sl.setSpacing(8)
        icon = QLabel("🔍")
        icon.setObjectName("searchIcon")
        sl.addWidget(icon)
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("settingsSearch")
        self._search_edit.setPlaceholderText("搜索设置...")
        self._search_edit.textChanged.connect(self._apply_search)
        sl.addWidget(self._search_edit, 1)
        self._search_box.setFixedWidth(300)
        self._search_box.setStyleSheet(_SEARCH_NORMAL)
        self._search_edit.installEventFilter(self)
        tl.addWidget(self._search_box)

        self.version_label = QLabel(f"v{APP_VERSION}")
        self.version_label.setStyleSheet(
            f"QLabel {{ color: {Palette.TEXT_MUTED}; font-size: 13px; background: transparent; }}")
        tl.addWidget(self.version_label)
        return top

    def _build_nav(self):
        nav = QFrame()
        nav.setObjectName("settingsNav")
        nav.setFixedWidth(190)
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(8, 12, 8, 12)
        nl.setSpacing(4)

        hint = QLabel("设置分类")
        hint.setObjectName("navHint")
        nl.addWidget(hint)

        for title, card in self._nav_spec:
            btn = QPushButton(title)
            btn.setObjectName("settingsNavItem")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, c=card: self._on_nav_clicked(c))
            nl.addWidget(btn)
            self._nav_items.append((btn, card))
        nl.addStretch(1)
        return nav

    def _build_bottom_bar(self):
        bottom = QFrame()
        bottom.setObjectName("settingsBottomBar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(24, 14, 24, 14)
        bl.setSpacing(12)

        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setStyleSheet(button_stylesheet("ghost"))
        self.reset_btn.setMinimumHeight(40)
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self.resetClicked.emit)
        bl.addWidget(self.reset_btn)
        bl.addStretch(1)
        self.save_btn = QPushButton("保存设置")
        self.save_btn.setStyleSheet(button_stylesheet("primary"))
        self.save_btn.setMinimumHeight(40)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self.saveClicked.emit)
        bl.addWidget(self.save_btn)
        return bottom

    # ─── 搜索 / 导航交互 ────────────────────────
    def _apply_search(self, text):
        q = text.strip().lower()
        if not q:
            for w, _card, _kw in self._search_rows:
                w.setVisible(True)
            for card in self._all_cards:
                card.setVisible(True)
            self._no_results.hide()
            return
        matched = set()
        for w, card, kw in self._search_rows:
            ok = q in kw
            w.setVisible(ok)
            if ok:
                matched.add(card)
        for card in self._all_cards:
            card.setVisible(card in matched)
        self._no_results.setVisible(len(matched) == 0)

    def _on_nav_clicked(self, card):
        # 点击导航时清空搜索，确保目标卡片可见再滚动过去
        if self._search_edit.text().strip():
            self._search_edit.blockSignals(True)
            self._search_edit.setText("")
            self._search_edit.blockSignals(False)
            self._apply_search("")
        self._scroll_to_card(card)

    def _scroll_to_card(self, card):
        if card is None or self._scroll is None:
            return
        self._scroll.verticalScrollBar().setValue(card.y())
        active = next((b for b, c in self._nav_items if c is card), None)
        if active is not None:
            self._set_active_nav(active)

    def _set_active_nav(self, active_btn):
        for btn, _ in self._nav_items:
            btn.setProperty("active", btn is active_btn)
        for btn, _ in self._nav_items:
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_scroll_changed(self, value):
        current = None
        for btn, card in self._nav_items:
            if not card.isVisible():
                continue
            if card.y() <= value + 60:
                current = btn
        if current is not None:
            self._set_active_nav(current)

    def eventFilter(self, obj, event):
        if obj is self._search_edit:
            if event.type() == QEvent.Type.FocusIn:
                self._search_box.setStyleSheet(_SEARCH_FOCUS)
            elif event.type() == QEvent.Type.FocusOut:
                self._search_box.setStyleSheet(_SEARCH_NORMAL)
        return super().eventFilter(obj, event)

    def _build_ocr_card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(self._section("文字识别模型（OCR）"))

        desc = QLabel(
            "只用于识图页面里的“文字识别”任务；图片 / 特征点匹配使用 OpenCV 算法，"
            "不需要额外模型。自动模式优先使用已检测到的 RapidOCR 模型，"
            "也可以下载固定版本或导入本地模型。"
        )
        desc.setObjectName("caption")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        combo_row = QHBoxLayout()
        combo_row.setSpacing(12)
        label = QLabel("识别模型")
        label.setObjectName("fieldLabel")
        label.setStyleSheet(
            "font-size: 14px; font-weight: 500; background: transparent;"
        )
        combo_row.addWidget(label)
        self.ocr_combo = QComboBox()
        self.ocr_combo.setMinimumWidth(320)
        self.ocr_combo.addItem(OCR_AUTO_LABEL, "auto")
        for preset in ocr_models.PRESETS:
            self.ocr_combo.addItem(preset.name, preset.id)
        self.ocr_combo.addItem(OCR_CUSTOM_LABEL, "custom")
        self.ocr_combo.currentIndexChanged.connect(self._on_ocr_selection_changed)
        combo_row.addWidget(self.ocr_combo)
        combo_row.addStretch(1)
        layout.addLayout(combo_row)

        self.ocr_status = QLabel("")
        self.ocr_status.setWordWrap(True)
        self.ocr_status.setStyleSheet(
            f"QLabel {{ color: {Palette.TEXT_MUTED}; font-size: 13px; background: transparent; }}"
        )
        layout.addWidget(self.ocr_status)

        self.ocr_path = QLabel("")
        self.ocr_path.setObjectName("caption")
        self.ocr_path.setWordWrap(True)
        self.ocr_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.ocr_path)

        self.ocr_engine_label = QLabel("")
        self.ocr_engine_label.setWordWrap(True)
        layout.addWidget(self.ocr_engine_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.ocr_detect_btn = QPushButton("检测模型")
        self.ocr_detect_btn.setStyleSheet(button_stylesheet("ghost"))
        self.ocr_detect_btn.setMinimumHeight(36)
        self.ocr_detect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_detect_btn.clicked.connect(self._detect_ocr_models)
        btn_row.addWidget(self.ocr_detect_btn)

        self.ocr_download_btn = QPushButton("下载模型")
        self.ocr_download_btn.setStyleSheet(button_stylesheet("accent"))
        self.ocr_download_btn.setMinimumHeight(36)
        self.ocr_download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_download_btn.clicked.connect(self._toggle_ocr_download)
        btn_row.addWidget(self.ocr_download_btn)

        self.ocr_import_btn = QPushButton("导入本地模型...")
        self.ocr_import_btn.setStyleSheet(button_stylesheet("ghost"))
        self.ocr_import_btn.setMinimumHeight(36)
        self.ocr_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_import_btn.clicked.connect(self._import_ocr_models)
        btn_row.addWidget(self.ocr_import_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        self.ocr_progress_label = QLabel("")
        self.ocr_progress_label.setObjectName("caption")
        self.ocr_progress_label.setVisible(False)
        layout.addWidget(self.ocr_progress_label)

        self.ocr_progress = QProgressBar()
        self.ocr_progress.setTextVisible(False)
        self.ocr_progress.setFixedHeight(8)
        self.ocr_progress.setVisible(False)
        layout.addWidget(self.ocr_progress)

        self._refresh_ocr_status()
        self._all_cards.append(card)
        self._search_rows.append(
            (card, card,
             "文字识别 ocr 模型 识别 下载 导入 检测 引擎 方向分类 设置".lower()))
        return card

    # ─── OCR 模型 ──────────────────────────────────
    def _selected_ocr(self):
        return self.ocr_combo.currentData() or "auto"

    def _selected_preset(self):
        return ocr_models.PRESET_BY_ID.get(self._selected_ocr())

    def _active_ocr_preset(self):
        """当前选择实际要检测 / 下载的模型；自动模式对应 RapidOCR 默认组合。"""
        if self._selected_ocr() == "auto":
            return ocr_models.DEFAULT_PRESET
        return ocr_models.PRESET_BY_ID.get(self._selected_ocr())

    @staticmethod
    def _model_source(location):
        try:
            location.resolve().relative_to(ocr_models.MODELS_DIR.resolve())
            return "本程序目录"
        except (OSError, ValueError):
            return "RapidOCR 默认目录"

    @staticmethod
    def _format_model_paths(status):
        lines = []
        if status.det_path is not None:
            lines.append(f"检测：{status.det_path}")
        if status.rec_path is not None:
            lines.append(f"识别：{status.rec_path}")
        if status.cls_path is not None:
            lines.append(f"方向分类：{status.cls_path}")
        return "\n".join(lines)

    def _refresh_engine_status(self):
        rapid, easy = ocr_models.engine_status()
        parts = [
            "RapidOCR 引擎：已安装" if rapid else "RapidOCR 引擎：未安装",
            "EasyOCR 后备：已安装" if easy else "EasyOCR 后备：未安装（可选）",
        ]
        if not rapid and not easy:
            text = (
                " · ".join(parts)
                + "\n未检测到文字识别引擎，请运行 pip install -r requirements.txt"
            )
            color = Palette.DANGER
        elif not rapid:
            text = (
                " · ".join(parts)
                + "\nRapidOCR 未安装，将使用较慢的 EasyOCR。"
                "注意：本程序不会在后台自动下载识别模型，"
                "若 EasyOCR 缺少模型请在设置页下载 RapidOCR 模型（推荐）后再用文字识别。"
            )
            color = Palette.PAUSED
        else:
            text = " · ".join(parts)
            color = Palette.TEXT_MUTED
        self.ocr_engine_label.setText(text)
        self.ocr_engine_label.setStyleSheet(
            f"color: {color}; font-size: 13px; background: transparent;"
        )

    def _on_ocr_selection_changed(self, *_args):
        self._refresh_ocr_status()
        if not self._suppress_ocr_change:
            self.ocrModelChanged.emit()

    def _refresh_ocr_status(self, *_args):
        self._refresh_engine_status()
        selection = self._selected_ocr()
        busy = self._ocr_busy
        download_enabled = False
        self.ocr_path.setToolTip("")

        if selection == "auto":
            preset = ocr_models.DEFAULT_PRESET
            status = ocr_models.locate_preset(preset)
            if status.installed:
                text = (
                    f"已安装 · {ocr_models.human_size(status.total_size)}"
                    f" · {self._model_source(status.location)}"
                )
                if preset.cls_file and status.cls_path is None:
                    text += " · 方向分类模型待首次运行自动下载"
                self._set_ocr_status(text, Palette.RUNNING)
                self.ocr_path.setText(self._format_model_paths(status))
            else:
                download_enabled = True
                detail = f"（{status.reason}）" if status.reason else ""
                self._set_ocr_status(
                    f"未安装 · 需要下载约 {ocr_models.human_size(preset.total_size)}"
                    f"{detail}；首次识别时 RapidOCR 也会尝试自动下载",
                    Palette.PAUSED,
                )
                self.ocr_path.setText(
                    f"保存位置：{ocr_models.MODELS_DIR / preset.id}"
                )
            self.ocr_path.setToolTip(preset.desc)
        elif selection == "custom":
            model = ocr_models.resolve_model(
                "custom", self._ocr_det_path, self._ocr_rec_path
            )
            if model is not None:
                size = 0
                for path in (model["det"], model["rec"]):
                    try:
                        size += path.stat().st_size
                    except OSError:
                        pass
                self._set_ocr_status(
                    f"已导入本地模型 · {ocr_models.human_size(size)}", Palette.RUNNING
                )
                self.ocr_path.setText(
                    f"检测：{model['det']}\n识别：{model['rec']}"
                )
            else:
                self._set_ocr_status(
                    "尚未导入本地模型，请点击“导入本地模型...”选择 det + rec 两个 ONNX 文件",
                    Palette.PAUSED,
                )
                self.ocr_path.setText("")
        else:
            preset = self._selected_preset()
            if preset is None:
                self._set_ocr_status("未知模型，已回退到自动模式", Palette.PAUSED)
                self.ocr_path.setText("")
            else:
                status = ocr_models.locate_preset(preset)
                if status.installed:
                    self._set_ocr_status(
                        f"已安装 · {ocr_models.human_size(status.total_size)}"
                        f" · {self._model_source(status.location)}",
                        Palette.RUNNING,
                    )
                    self.ocr_path.setText(self._format_model_paths(status))
                else:
                    download_enabled = True
                    detail = f"（{status.reason}）" if status.reason else ""
                    self._set_ocr_status(
                        f"未安装 · 需要下载约 {ocr_models.human_size(preset.total_size)}"
                        f"{detail}",
                        Palette.PAUSED,
                    )
                    self.ocr_path.setText(
                        f"保存位置：{ocr_models.MODELS_DIR / preset.id}"
                    )
                self.ocr_path.setToolTip(preset.desc)

        if busy:
            self.ocr_download_btn.setEnabled(True)
            self.ocr_download_btn.setText("取消下载")
        else:
            self.ocr_download_btn.setText("下载模型")
            self.ocr_download_btn.setEnabled(download_enabled)

    def _set_ocr_status(self, text, color):
        self.ocr_status.setText(text)
        self.ocr_status.setStyleSheet(
            f"color: {color}; font-size: 13px; background: transparent;"
        )

    def _set_ocr_busy(self, busy, refresh=True):
        self._ocr_busy = busy
        self.ocr_combo.setEnabled(not busy)
        self.ocr_detect_btn.setEnabled(not busy)
        self.ocr_import_btn.setEnabled(not busy)
        self.ocr_progress.setVisible(busy)
        self.ocr_progress_label.setVisible(busy)
        if busy:
            self.ocr_download_btn.setEnabled(True)
            self.ocr_download_btn.setText("取消下载")
        else:
            self.ocr_download_btn.setText("下载模型")
            if refresh:
                self._refresh_ocr_status()

    def _detect_ocr_models(self):
        self._refresh_ocr_status()
        preset = self._active_ocr_preset()
        if preset is not None:
            status = ocr_models.locate_preset(preset)
            if status.installed:
                logging.info(
                    f"OCR 模型检测：{preset.name} 已安装（{status.location}）"
                )
            else:
                logging.info(f"OCR 模型检测：{preset.name} 未安装")
        else:
            logging.info("OCR 模型检测完成")

    def _toggle_ocr_download(self):
        if self._ocr_busy:
            if self._ocr_stop is not None:
                self._ocr_stop.set()
            self.ocr_download_btn.setEnabled(False)
            self.ocr_download_btn.setText("正在取消...")
            return

        preset = self._active_ocr_preset()
        if preset is None:
            return
        if ocr_models.locate_preset(preset).installed:
            self._detect_ocr_models()
            return

        self._ocr_stop = threading.Event()
        worker = _OCRDownloadWorker(preset, self._ocr_stop, self)
        worker.progress.connect(self._on_ocr_download_progress)
        worker.done.connect(self._on_ocr_download_done)
        worker.finished.connect(worker.deleteLater)
        self._ocr_worker = worker
        self._set_ocr_busy(True)
        self.ocr_progress.setRange(0, max(1, preset.total_size))
        self.ocr_progress.setValue(0)
        self.ocr_progress_label.setText(f"准备下载 {preset.name} ...")
        logging.info(f"开始下载 OCR 模型：{preset.name}")
        worker.start()

    def _on_ocr_download_progress(self, done, total, label):
        total = max(1, int(total))
        self.ocr_progress.setRange(0, total)
        self.ocr_progress.setValue(min(int(done), total))
        self.ocr_progress_label.setText(
            f"下载中 {min(int(done), total) * 100 // total}% · {label}"
        )

    def _on_ocr_download_done(self, ok, message):
        # 窗口已在退出流程中：不再触碰控件，也不要在页面销毁后发信号
        if getattr(self, "_shutting_down", False):
            self._ocr_worker = None
            self._ocr_stop = None
            return
        preset = self._active_ocr_preset()
        was_auto = self._selected_ocr() == "auto"
        self._ocr_worker = None
        self._ocr_stop = None

        # 指定预设下载完成后先静默切换选择，最后统一刷新一次并只发一次保存信号，
        # 避免“刷新两次 + 保存两次”的重复信号。
        if ok and not was_auto and preset is not None:
            index = self.ocr_combo.findData(preset.id)
            if index >= 0 and index != self.ocr_combo.currentIndex():
                self._suppress_ocr_change = True
                try:
                    self.ocr_combo.setCurrentIndex(index)
                finally:
                    self._suppress_ocr_change = False

        self._set_ocr_busy(False, refresh=False)
        if ok:
            self.ocr_progress.setValue(self.ocr_progress.maximum())
            if was_auto:
                self.ocr_progress_label.setText("下载完成，自动模式会优先使用刚下载的模型")
            else:
                self.ocr_progress_label.setText("下载完成，已自动切换到该模型")
            logging.info(f"OCR 模型下载完成: {message}")
        else:
            self.ocr_progress_label.setText(message)
            logging.warning(f"OCR 模型下载未完成: {message}")
        # 下载结束后进度条隐藏，但结果文字保留给用户看
        self.ocr_progress_label.setVisible(True)
        self._refresh_ocr_status()
        if ok:
            # 立即持久化选择，避免用户没点“保存设置”就启动识图仍在用旧模型。
            self.ocrModelChanged.emit()

    def _import_ocr_models(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择本地 OCR 模型（检测 det + 识别 rec）",
            "",
            "ONNX 模型 (*.onnx)",
        )
        if not paths:
            return
        try:
            model = ocr_models.import_model_files(paths)
        except Exception as exc:
            logging.warning(f"导入 OCR 模型失败: {exc}")
            QMessageBox.warning(self, "导入失败", str(exc))
            return

        self._ocr_det_path = ocr_models.to_config_path(model.det_path)
        self._ocr_rec_path = ocr_models.to_config_path(model.rec_path)
        index = self.ocr_combo.findData("custom")
        if index >= 0:
            # 抑制 currentIndexChanged 里的自动保存，下面统一刷新并只发一次信号
            self._suppress_ocr_change = True
            try:
                self.ocr_combo.setCurrentIndex(index)
            finally:
                self._suppress_ocr_change = False
        self._refresh_ocr_status()
        logging.info(f"已导入本地 OCR 模型: {model.directory}")
        self.ocrModelChanged.emit()

    def shutdown(self):
        """退出程序时结束下载线程，避免 QThread 在运行中被销毁。"""
        self._shutting_down = True
        worker = getattr(self, "_ocr_worker", None)
        if worker is not None and worker.isRunning():
            if self._ocr_stop is not None:
                self._ocr_stop.set()
            if not worker.wait(15000):
                # 网络卡死时最多再等 15 秒；退出阶段只能强制结束线程。
                # 下载写入的是 .part 临时文件，正常/强制结束都会在 finally 清理，
                # 不会把半截文件当成正式模型。
                worker.terminate()
                worker.wait(2000)

    @staticmethod
    def _section(text):
        lbl = QLabel(text)
        lbl.setObjectName("sectionTitle")
        return lbl

    def _add_switch_row(self, parent, key, title, desc):
        row = QFrame()
        row.setStyleSheet("QFrame { background: transparent; border: none; }")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(0)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("fieldLabel")
        t.setStyleSheet("QLabel { font-size: 14px; font-weight: 500; background: transparent; }")
        text_col.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("caption")
            d.setStyleSheet("QLabel { background: transparent; }")
            text_col.addWidget(d)
        layout.addLayout(text_col, 1)

        cb = FlatCheckBox()
        layout.addWidget(cb)
        self._switches[key] = cb
        parent.addWidget(row)
        self._search_rows.append(
            (row, self._current_card, (title + " " + (desc or "")).lower()))

    def _add_combo_row(self, parent, key, title, options):
        row = QFrame()
        row.setStyleSheet("QFrame { background: transparent; border: none; }")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(0)

        t = QLabel(title)
        t.setObjectName("fieldLabel")
        t.setStyleSheet("QLabel { font-size: 14px; font-weight: 500; background: transparent; }")
        layout.addWidget(t)
        layout.addStretch(1)

        combo = QComboBox()
        combo.addItems(options)
        combo.setFixedWidth(150)
        layout.addWidget(combo)
        self._switches[key] = combo
        self._combo_labels[key] = t
        if key.startswith("hk_"):
            # 快捷键下拉变化时立即重新检测冲突
            combo.currentIndexChanged.connect(self._refresh_hotkey_warning)
        parent.addWidget(row)
        self._search_rows.append((row, self._current_card, title.lower()))

    # ─── 快捷键冲突检测 ───────────────────────────
    _HOTKEY_DISABLED = ("", "禁用")

    def hotkey_conflicts(self):
        """返回快捷键冲突 {键: [功能标题, ...]}；「禁用」/空值不参与。"""
        by_value = {}
        for key, w in self._switches.items():
            if not key.startswith("hk_") or not isinstance(w, QComboBox):
                continue
            val = w.currentText().strip()
            if val in self._HOTKEY_DISABLED:
                continue
            title = self._combo_labels[key].text()
            by_value.setdefault(val, []).append(title)
        return {val: names for val, names in by_value.items() if len(names) > 1}

    def _refresh_hotkey_warning(self):
        conflicts = self.hotkey_conflicts()
        normal = ("QLabel { font-size: 14px; font-weight: 500; "
                  "background: transparent; }")
        danger = ("QLabel { font-size: 14px; font-weight: 500; "
                  f"color: {Palette.DANGER}; background: transparent; }}")
        for lbl in self._combo_labels.values():
            lbl.setStyleSheet(normal)
        if conflicts:
            detail = "；".join(f"{'、'.join(names)} 都是 {val}" for val, names in conflicts.items())
            self.hotkey_warning.setText(f"⚠ 快捷键冲突：{detail}，按键会同时触发这些功能，请修改后再保存")
            self.hotkey_warning.show()
            conflict_keys = {
                key for key, w in self._switches.items()
                if key.startswith("hk_") and isinstance(w, QComboBox)
                and w.currentText().strip() in conflicts
            }
            for key in conflict_keys:
                self._combo_labels[key].setStyleSheet(danger)
        else:
            self.hotkey_warning.hide()

    def load_config(self, cfg_dict):
        for key, w in self._switches.items():
            val = cfg_dict.get(key, None)
            if val is None:
                continue
            if isinstance(w, FlatCheckBox):
                w.setChecked(bool(val))
            elif isinstance(w, QComboBox):
                text = str(val)
                idx = w.findText(text)
                if idx < 0:
                    # 兼容旧配置/手工编辑的取值，避免静默退回第一项。
                    # 先按数据查找一次：_load_settings 和 _reset_settings 都会调用
                    # 这里，没有去重的话每次重载都会多出一条重复项。
                    idx = w.findData(text)
                if idx < 0:
                    w.addItem(text, text)
                    idx = w.count() - 1
                w.setCurrentIndex(idx)

        self._ocr_det_path = str(cfg_dict.get("ocr_det_path") or "")
        self._ocr_rec_path = str(cfg_dict.get("ocr_rec_path") or "")
        self._suppress_ocr_change = True
        try:
            idx = self.ocr_combo.findData(str(cfg_dict.get("ocr_model") or "auto"))
            if idx < 0:
                idx = self.ocr_combo.findData("auto")
            self.ocr_combo.setCurrentIndex(max(0, idx))
        finally:
            self._suppress_ocr_change = False
        self._refresh_ocr_status()
        self._refresh_hotkey_warning()

    def get_config(self):
        result = {}
        for key, w in self._switches.items():
            if isinstance(w, FlatCheckBox):
                result[key] = w.isChecked()
            elif isinstance(w, QComboBox):
                val = w.currentText()
                try:
                    result[key] = int(val)
                except ValueError:
                    result[key] = val
        result["ocr_model"] = self.ocr_combo.currentData() or "auto"
        result["ocr_det_path"] = self._ocr_det_path
        result["ocr_rec_path"] = self._ocr_rec_path
        return result

    def set_version(self, ver):
        self.version_label.setText(f"v{ver}")

    def set_update_hint(self, version):
        """自动检查发现新版后，给「检查更新」留一个不会 15 秒消失的入口。"""
        self._update_hint_version = str(version or "")
        if self._update_hint_version:
            self.update_btn.setText(f"  发现新版 v{self._update_hint_version}")
            self.update_btn.setStyleSheet(button_stylesheet("success"))
        else:
            self.clear_update_hint()

    def has_update_hint(self):
        return bool(getattr(self, "_update_hint_version", ""))

    def clear_update_hint(self):
        self._update_hint_version = ""
        self.update_btn.setText("  检查更新")
        self.update_btn.setStyleSheet(button_stylesheet("accent"))
