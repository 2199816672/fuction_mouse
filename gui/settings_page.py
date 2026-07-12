#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置页面"""
import sys
import os
import winreg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget, QTextEdit, QScrollArea,
)

APP_NAME = "Function Mouse"
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

from gui.widgets import FlatCheckBox


def set_autostart(enable):
    exe = os.path.abspath(sys.argv[0])
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                             winreg.KEY_SET_VALUE)
        if enable:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{exe}" --minimized')
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def get_autostart():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                             winreg.KEY_READ)
        winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


class SettingsPage(QWidget):
    saveClicked = Signal()
    resetClicked = Signal()
    checkUpdate = Signal()
    openAbout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self._switches = {}
        self._build_ui()

    def _build_ui(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        root = QVBoxLayout(container)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(6)
        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        title = QLabel("设置")
        title.setObjectName("pageTitle")
        top_row.addWidget(title)
        self.badge = QLabel("SETTINGS")
        self.badge.setObjectName("badge")
        top_row.addWidget(self.badge)
        top_row.addStretch(1)
        self.version_label = QLabel("v1.0.0")
        self.version_label.setStyleSheet(
            "color: #52525b; font-size: 13px; background: transparent;")
        top_row.addWidget(self.version_label)
        header.addLayout(top_row)
        subtitle = QLabel("应用配置与偏好设置")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)
        root.addLayout(header)

        card1 = QFrame()
        card1.setObjectName("card")
        c1 = QVBoxLayout(card1)
        c1.setContentsMargins(20, 16, 20, 16)
        c1.setSpacing(4)
        c1.addWidget(self._section("通用设置"))

        self._add_switch_row(c1, "close_to_tray", "关闭时最小化到托盘",
                             "关闭窗口后程序将在系统托盘中继续运行")
        self._add_switch_row(c1, "auto_start_boot", "开机自启动",
                             "系统启动时自动运行 Function Mouse（写入注册表）")
        self._add_switch_row(c1, "auto_check_update", "自动检测更新",
                             "启动时自动检查是否有新版本")
        self._add_switch_row(c1, "show_click_feedback", "点击时显示视觉反馈",
                             "执行点击操作时在屏幕上显示视觉提示")

        root.addWidget(card1)

        card2 = QFrame()
        card2.setObjectName("card")
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(20, 16, 20, 16)
        c2.setSpacing(4)
        c2.addWidget(self._section("快捷键（按功能）"))

        mouse_opt = ["鼠标中键"]
        self._add_combo_row(c2, "hk_clicker", "连点器 开始/暂停", ["F6", "F5", "F7", "F10", "F11"] + mouse_opt)
        self._add_combo_row(c2, "hk_matcher", "识图点击 开始/暂停", ["F7", "F5", "F6", "F10", "F11"] + mouse_opt)
        self._add_combo_row(c2, "hk_recorder", "录制回放 开始/暂停", ["F5", "F6", "F7", "F10", "F11"] + mouse_opt)
        self._add_combo_row(c2, "hk_keyboard", "键盘模拟 开始/暂停", ["F10", "F5", "F6", "F7", "F11"] + mouse_opt)
        self._add_combo_row(c2, "hk_stop", "紧急停止（所有功能）", ["F8", "F3", "F9", "F12", "Esc"] + mouse_opt)

        root.addWidget(card2)

        card3 = QFrame()
        card3.setObjectName("card")
        c3 = QVBoxLayout(card3)
        c3.setContentsMargins(20, 16, 20, 16)
        c3.setSpacing(4)
        c3.addWidget(self._section("日志设置"))

        self._add_combo_row(c3, "log_max_lines", "最大日志行数",
                            ["200", "500", "1000", "2000", "5000"])

        root.addWidget(card3)

        card4 = QFrame()
        card4.setObjectName("card")
        c4 = QVBoxLayout(card4)
        c4.setContentsMargins(20, 16, 20, 16)
        c4.setSpacing(12)
        c4.addWidget(self._section("关于"))

        about_row = QHBoxLayout()
        about_row.setSpacing(12)
        self.about_btn = QPushButton("  关于 Function Mouse")
        self.about_btn.setMinimumHeight(38)
        self.about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.about_btn.clicked.connect(self.openAbout.emit)
        about_row.addWidget(self.about_btn)

        self.update_btn = QPushButton("  检查更新")
        self.update_btn.setProperty("kind", "accent")
        self.update_btn.setMinimumHeight(38)
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.clicked.connect(self.checkUpdate.emit)
        about_row.addWidget(self.update_btn)
        c4.addLayout(about_row)

        root.addWidget(card4)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        self.reset_btn = QPushButton("  恢复默认")
        self.reset_btn.setProperty("kind", "ghost")
        self.reset_btn.setMinimumHeight(38)
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self.resetClicked.emit)
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch(1)
        self.save_btn = QPushButton("  保存设置")
        self.save_btn.setProperty("kind", "primary")
        self.save_btn.setMinimumHeight(38)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self.saveClicked.emit)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

        log_card = QFrame()
        log_card.setObjectName("card")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 12, 16, 12)
        log_layout.setSpacing(10)
        log_title = QLabel("操作日志")
        log_title.setObjectName("sectionTitle")
        log_layout.addWidget(log_title)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(60)
        log_layout.addWidget(self.log_text)
        root.addWidget(log_card, 1)

        scroll.setWidget(container)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    @staticmethod
    def _section(text):
        lbl = QLabel(text)
        lbl.setObjectName("sectionTitle")
        return lbl

    def _add_switch_row(self, parent, key, title, desc):
        row = QFrame()
        row.setStyleSheet("background: transparent; border: none;")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(0)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("fieldLabel")
        t.setStyleSheet("font-size: 14px; font-weight: 500; background: transparent;")
        text_col.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("caption")
            d.setStyleSheet("background: transparent;")
            text_col.addWidget(d)
        layout.addLayout(text_col, 1)

        cb = FlatCheckBox()
        layout.addWidget(cb)
        self._switches[key] = cb
        parent.addWidget(row)

    def _add_combo_row(self, parent, key, title, options):
        row = QFrame()
        row.setStyleSheet("background: transparent; border: none;")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(0)

        t = QLabel(title)
        t.setObjectName("fieldLabel")
        t.setStyleSheet("font-size: 14px; font-weight: 500; background: transparent;")
        layout.addWidget(t)
        layout.addStretch(1)

        combo = QComboBox()
        combo.addItems(options)
        combo.setFixedWidth(150)
        layout.addWidget(combo)
        self._switches[key] = combo
        parent.addWidget(row)

    def load_config(self, cfg_dict):
        for key, w in self._switches.items():
            val = cfg_dict.get(key, None)
            if val is None:
                continue
            if isinstance(w, FlatCheckBox):
                w.setChecked(bool(val))
            elif isinstance(w, QComboBox):
                idx = w.findText(str(val))
                if idx >= 0:
                    w.setCurrentIndex(idx)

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
        return result

    def set_version(self, ver):
        self.version_label.setText(f"v{ver}")
