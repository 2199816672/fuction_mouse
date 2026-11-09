#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""键盘模拟页面"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget, QSpinBox, QLineEdit, QTextEdit,
    QScrollArea, QSizePolicy,
)
from gui.theme import Palette, button_stylesheet
from gui.widgets import UnitSpinBox


class KeyboardPage(QWidget):
    startClicked = Signal()
    stopClicked = Signal()
    pauseClicked = Signal()
    addKeys = Signal(str)
    clearKeys = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("keyboardPage")
        self._build_ui()

    def _build_ui(self):
        inner = QWidget()
        inner.setObjectName("pageInner")
        root = QVBoxLayout(inner)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(4)
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        title = QLabel("键盘模拟")
        title.setObjectName("pageTitle")
        top_row.addWidget(title)
        self.badge = QLabel("KEYBOARD")
        self.badge.setObjectName("badge")
        top_row.addWidget(self.badge)
        top_row.addStretch(1)
        status_layout = QHBoxLayout()
        status_layout.setSpacing(6)
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"QLabel {{ color: {Palette.STOPPED}; font-size: 12px; }}")
        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("fieldLabel")
        status_layout.addWidget(self.status_dot)
        status_layout.addWidget(self.status_label)
        top_row.addLayout(status_layout)
        header.addLayout(top_row)
        subtitle = QLabel("模拟键盘输入，支持按键序列")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)
        root.addLayout(header)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_keys = self._make_stat_card(stats_row, "已按键数", "0", Palette.DANGER)
        self._stat_repeats = self._make_stat_card(stats_row, "循环次数", "0", Palette.CYAN)
        self._stat_errors = self._make_stat_card(stats_row, "错误数", "0", Palette.ORANGE)
        root.addLayout(stats_row)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(10)

        cl.addWidget(self._section("键盘设置"))
        row1 = QHBoxLayout()
        row1.setSpacing(12)
        lbl = QLabel("输入模式")
        lbl.setObjectName("fieldLabel")
        lbl.setFixedWidth(80)
        row1.addWidget(lbl)
        self.input_mode = QComboBox()
        self.input_mode.addItems(["直接输入", "按键序列", "文本粘贴"])
        self.input_mode.setFixedWidth(140)
        row1.addWidget(self.input_mode)
        row1.addStretch(1)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(12)
        lbl2 = QLabel("按键间隔")
        lbl2.setObjectName("fieldLabel")
        lbl2.setFixedWidth(80)
        row2.addWidget(lbl2)
        self.interval_spin = UnitSpinBox("ms")
        self.interval_spin.setRange(1, 5000)
        self.interval_spin.setValue(50)
        self.interval_spin.setFixedWidth(120)
        row2.addWidget(self.interval_spin)
        lbl3 = QLabel("循环次数")
        lbl3.setObjectName("fieldLabel")
        row2.addWidget(lbl3)
        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(1, 99999)
        self.repeat_spin.setValue(1)
        self.repeat_spin.setFixedWidth(100)
        row2.addWidget(self.repeat_spin)
        row2.addStretch(1)
        cl.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(12)
        lbl4 = QLabel("输入内容")
        lbl4.setObjectName("fieldLabel")
        lbl4.setFixedWidth(80)
        row3.addWidget(lbl4)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("输入要模拟的文字...")
        row3.addWidget(self.input_edit, 1)
        cl.addLayout(row3)

        row4 = QHBoxLayout()
        row4.setSpacing(12)
        lbl5 = QLabel("快捷键")
        lbl5.setObjectName("fieldLabel")
        lbl5.setFixedWidth(80)
        row4.addWidget(lbl5)
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("如: ctrl+c, enter, f5")
        self.key_input.returnPressed.connect(lambda: self.addKeys.emit(self.key_input.text()))
        row4.addWidget(self.key_input, 1)
        self.add_key_btn = QPushButton("添加")
        self.add_key_btn.setStyleSheet(button_stylesheet("accent"))
        self.add_key_btn.setFixedWidth(70)
        self.add_key_btn.clicked.connect(lambda: self.addKeys.emit(self.key_input.text()))
        row4.addWidget(self.add_key_btn)
        self.clear_key_btn = QPushButton("清空")
        self.clear_key_btn.setStyleSheet(button_stylesheet("danger"))
        self.clear_key_btn.setFixedWidth(70)
        self.clear_key_btn.clicked.connect(self.clearKeys.emit)
        row4.addWidget(self.clear_key_btn)
        cl.addLayout(row4)

        row5 = QHBoxLayout()
        row5.setSpacing(12)
        lbl6 = QLabel("当前序列")
        lbl6.setObjectName("fieldLabel")
        lbl6.setFixedWidth(80)
        row5.addWidget(lbl6)
        self.sequence_label = QLabel("无")
        self.sequence_label.setObjectName("fieldLabel")
        self.sequence_label.setStyleSheet(f"QLabel {{ color: {Palette.TEXT_MUTED}; background: transparent; }}")
        row5.addWidget(self.sequence_label, 1)
        cl.addLayout(row5)
        root.addWidget(card)

        action_bar = QFrame()
        action_bar.setObjectName("actionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(20, 12, 20, 12)
        action_layout.setSpacing(10)
        self.start_btn = QPushButton("  ▶  开始模拟")
        self.start_btn.setStyleSheet(button_stylesheet("success"))
        self.start_btn.setMinimumHeight(38)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.startClicked.emit)
        action_layout.addWidget(self.start_btn)
        # 原代码里 pauseClicked 从未被发射：暂停只能靠“开始/暂停”按钮���
        # 而按钮文字在暂停态显示的是“继续”。这里补一个独立的暂停按钮，
        # 让暂停/继续各自有明确的入口。
        self.pause_btn = QPushButton("  ⏸  暂停")
        self.pause_btn.setStyleSheet(button_stylesheet("warning"))
        self.pause_btn.setMinimumHeight(38)
        self.pause_btn.setEnabled(False)
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.pauseClicked.emit)
        action_layout.addWidget(self.pause_btn)
        self.stop_btn = QPushButton("  ⏹  停止")
        self.stop_btn.setStyleSheet(button_stylesheet("danger"))
        self.stop_btn.setMinimumHeight(38)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(self.stopClicked.emit)
        action_layout.addWidget(self.stop_btn)

        log_card = QFrame()
        log_card.setObjectName("card")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 12, 16, 12)
        log_layout.setSpacing(8)
        log_title = QLabel("运行日志")
        log_title.setObjectName("sectionTitle")
        log_layout.addWidget(log_title)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(60)
        log_layout.addWidget(self.log_text)
        root.addWidget(log_card, 1)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll, 1)
        outer.addWidget(action_bar)

    @staticmethod
    def _section(text):
        lbl = QLabel(text)
        lbl.setObjectName("sectionTitle")
        return lbl

    def _make_stat_card(self, parent, title, value, color):
        card = QFrame()
        card.setObjectName("statCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.setStyleSheet(f"QFrame#statCard {{ border-left: 3px solid {color}; }}")
        layout = QVBoxLayout(card)
        layout.setSpacing(4)
        layout.setContentsMargins(14, 12, 14, 12)
        t = QLabel(title)
        t.setObjectName("statTitle")
        layout.addWidget(t)
        v = QLabel(value)
        v.setObjectName("statValue")
        v.setStyleSheet(f"QLabel {{ color: {color}; }}")
        layout.addWidget(v)
        parent.addWidget(card)
        return v

    def set_status(self, text, color=Palette.STOPPED):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 12px;")

    def set_running(self, running, paused=False):
        running = bool(running)
        if paused:
            self.start_btn.setText("  ▶  继续")
            self.start_btn.setStyleSheet(button_stylesheet("accent"))
        elif running:
            self.start_btn.setText("  ⏸  暂停")
            self.start_btn.setStyleSheet(button_stylesheet("warning"))
        else:
            self.start_btn.setText("  ▶  开始模拟")
            self.start_btn.setStyleSheet(button_stylesheet("success"))
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)
        # 运行/暂停时保持开始按钮可用，用于暂停或继续
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(running and not paused)
        self.pause_btn.setText("  ⏸  暂停" if not paused else "  ⏸  已暂停")
        self.stop_btn.setEnabled(running)
        self.add_key_btn.setEnabled(not running)
        self.clear_key_btn.setEnabled(not running)
        self.input_edit.setEnabled(not running)
        self.key_input.setEnabled(not running)
        self.input_mode.setEnabled(not running)
        self.interval_spin.setEnabled(not running)
        self.repeat_spin.setEnabled(not running)

    def set_keys(self, n):
        self._stat_keys.setText(str(n))

    def set_repeats(self, n):
        self._stat_repeats.setText(str(n))

    def set_errors(self, n):
        """显示本次运行的按键发送失败次数。

        用错误数卡片代替原先永远为 0 的占位数字：SendInput 被拒绝
        （例如目标以管理员权限运行）或虚拟键无法解析时都会计数。
        """
        self._stat_errors.setText(str(n))

    def set_sequence(self, text):
        self.sequence_label.setText(text if text else "无")
