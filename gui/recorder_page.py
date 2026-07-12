#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""录制回放页面"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget, QSpinBox, QTextEdit,
)


class RecorderPage(QWidget):
    startRecord = Signal()
    stopRecord = Signal()
    startPlay = Signal()
    pausePlay = Signal()
    stopPlay = Signal()
    saveRecord = Signal()
    loadRecord = Signal()
    clearRecord = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("recorderPage")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(4)
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        title = QLabel("录制回放")
        title.setObjectName("pageTitle")
        top_row.addWidget(title)
        self.badge = QLabel("RECORDER")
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
        subtitle = QLabel("录制鼠标键盘操作并回放")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)
        root.addLayout(header)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_records = self._make_stat_card(stats_row, "事件数量", "0", "#f59e0b")
        self._stat_duration = self._make_stat_card(stats_row, "录制时长", "00:00", "#22c55e")
        self._stat_replays = self._make_stat_card(stats_row, "回放次数", "0", "#3b82f6")
        root.addLayout(stats_row)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(10)

        cl.addWidget(self._section("录制设置"))
        row1 = QHBoxLayout()
        row1.setSpacing(12)
        lbl = QLabel("记录模式")
        lbl.setObjectName("fieldLabel")
        lbl.setFixedWidth(80)
        row1.addWidget(lbl)
        self.record_mode = QComboBox()
        self.record_mode.addItems(["鼠标 + 键盘", "仅鼠标", "仅键盘"])
        self.record_mode.setFixedWidth(140)
        row1.addWidget(self.record_mode)
        row1.addStretch(1)
        cl.addLayout(row1)

        cl.addWidget(self._section("回放设置"))
        row2 = QHBoxLayout()
        row2.setSpacing(12)
        lbl2 = QLabel("回放次数")
        lbl2.setObjectName("fieldLabel")
        lbl2.setFixedWidth(80)
        row2.addWidget(lbl2)
        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(1, 9999)
        self.repeat_spin.setValue(1)
        self.repeat_spin.setFixedWidth(100)
        row2.addWidget(self.repeat_spin)
        lbl3 = QLabel("回放速度")
        lbl3.setObjectName("fieldLabel")
        lbl3.setFixedWidth(80)
        row2.addWidget(lbl3)
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(10, 500)
        self.speed_spin.setValue(100)
        self.speed_spin.setSuffix(" %")
        self.speed_spin.setFixedWidth(120)
        row2.addWidget(self.speed_spin)
        row2.addStretch(1)
        cl.addLayout(row2)
        root.addWidget(card)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        self.rec_btn = QPushButton("  ●  开始录制")
        self.rec_btn.setProperty("kind", "accent")
        self.rec_btn.setMinimumHeight(38)
        self.rec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rec_btn.clicked.connect(self.startRecord.emit)
        btn_layout.addWidget(self.rec_btn)
        self.stop_rec_btn = QPushButton("  ⏹  停止录制")
        self.stop_rec_btn.setProperty("kind", "danger")
        self.stop_rec_btn.setMinimumHeight(38)
        self.stop_rec_btn.setEnabled(False)
        self.stop_rec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_rec_btn.clicked.connect(self.stopRecord.emit)
        btn_layout.addWidget(self.stop_rec_btn)
        root.addLayout(btn_layout)

        btn_layout2 = QHBoxLayout()
        btn_layout2.setSpacing(10)
        self.play_btn = QPushButton("  ▶  开始回放")
        self.play_btn.setProperty("kind", "success")
        self.play_btn.setMinimumHeight(38)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self.startPlay.emit)
        btn_layout2.addWidget(self.play_btn)
        self.stop_play_btn = QPushButton("  ⏹  停止回放")
        self.stop_play_btn.setProperty("kind", "danger")
        self.stop_play_btn.setMinimumHeight(38)
        self.stop_play_btn.setEnabled(False)
        self.stop_play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_play_btn.clicked.connect(self.stopPlay.emit)
        btn_layout2.addWidget(self.stop_play_btn)
        root.addLayout(btn_layout2)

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

    def set_recording(self, recording):
        self.rec_btn.setEnabled(not recording)
        self.stop_rec_btn.setEnabled(recording)
        self.play_btn.setEnabled(not recording)

    def set_playing(self, playing):
        self.play_btn.setEnabled(not playing)
        self.stop_play_btn.setEnabled(playing)
        self.rec_btn.setEnabled(not playing)

    def set_events(self, n):
        self._stat_records.setText(str(n))

    def set_duration(self, t):
        self._stat_duration.setText(t)

    def set_replays(self, n):
        self._stat_replays.setText(str(n))

    def set_rec_status(self, text, color="#52525b"):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 12px;")
