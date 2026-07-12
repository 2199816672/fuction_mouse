#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""键盘模拟页面"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget, QSpinBox, QLineEdit, QTextEdit,
)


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
        root = QVBoxLayout(self)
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
        self.status_dot.setStyleSheet("color: #52525b; font-size: 12px;")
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
        self._stat_keys = self._make_stat_card(stats_row, "已按键数", "0", "#ef4444")
        self._stat_repeats = self._make_stat_card(stats_row, "循环次数", "0", "#06b6d4")
        self._stat_errors = self._make_stat_card(stats_row, "错误数", "0", "#f97316")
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
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 5000)
        self.interval_spin.setValue(50)
        self.interval_spin.setSuffix(" ms")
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
        row4.addWidget(self.key_input, 1)
        cl.addLayout(row4)

        row5 = QHBoxLayout()
        row5.setSpacing(12)
        lbl6 = QLabel("当前序列")
        lbl6.setObjectName("fieldLabel")
        lbl6.setFixedWidth(80)
        row5.addWidget(lbl6)
        self.sequence_label = QLabel("无")
        self.sequence_label.setObjectName("fieldLabel")
        self.sequence_label.setStyleSheet("color: #a1a1aa; background: transparent;")
        row5.addWidget(self.sequence_label, 1)
        cl.addLayout(row5)
        root.addWidget(card)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        self.start_btn = QPushButton("  ▶  开始模拟")
        self.start_btn.setProperty("kind", "success")
        self.start_btn.setMinimumHeight(38)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.startClicked.emit)
        btn_layout.addWidget(self.start_btn)
        self.stop_btn = QPushButton("  ⏹  停止")
        self.stop_btn.setProperty("kind", "danger")
        self.stop_btn.setMinimumHeight(38)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(self.stopClicked.emit)
        btn_layout.addWidget(self.stop_btn)
        root.addLayout(btn_layout)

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

    @staticmethod
    def _section(text):
        lbl = QLabel(text)
        lbl.setObjectName("sectionTitle")
        return lbl

    def _make_stat_card(self, parent, title, value, color):
        card = QFrame()
        card.setObjectName("statCard")
        layout = QVBoxLayout(card)
        layout.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("statTitle")
        layout.addWidget(t)
        v = QLabel(value)
        v.setObjectName("statValue")
        v.setStyleSheet(f"color: {color};")
        layout.addWidget(v)
        parent.addWidget(card)
        return v

    def set_status(self, text, color="#52525b"):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 12px;")

    def set_running(self, running):
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def set_keys(self, n):
        self._stat_keys.setText(str(n))

    def set_repeats(self, n):
        self._stat_repeats.setText(str(n))

    def set_errors(self, n):
        self._stat_errors.setText(str(n))

    def set_sequence(self, text):
        self.sequence_label.setText(text if text else "无")
