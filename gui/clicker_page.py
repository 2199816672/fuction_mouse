#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""连点器页面"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget, QSpinBox, QTextEdit, QScrollArea, QSizePolicy,
)
from gui.theme import Palette, button_stylesheet
from gui.widgets import FlatCheckBox, UnitSpinBox


class ClickerPage(QWidget):
    startClicked = Signal()
    stopClicked = Signal()
    clearCount = Signal()
    getCursorPos = Signal()
    jumpClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("clickerPage")
        self._build_ui()

    def _build_ui(self):
        inner = QWidget()
        # 背景统一交给全局 QSS（QWidget#pageInner），这里若直接 setStyleSheet
        # 无选择器规则，会被 Qt 传播到所有子控件并覆盖 QLabel#badge 等样式。
        inner.setObjectName("pageInner")
        root = QVBoxLayout(inner)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(4)
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        title = QLabel("连点器")
        title.setObjectName("pageTitle")
        top_row.addWidget(title)
        self.badge = QLabel("AUTO CLICKER")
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
        subtitle = QLabel("自动化鼠标点击，支持双击/按住/固定位置")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)
        root.addLayout(header)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"QFrame {{ background: {Palette.BORDER_SOFT}; }}")
        root.addWidget(divider)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_clicks = self._make_stat_card(stats_row, "点击次数", "0", Palette.ACCENT)
        self._stat_cps = self._make_stat_card(stats_row, "每秒点击", "0.0", Palette.RUNNING)
        time_card = QFrame()
        time_card.setObjectName("statCard")
        # 与另外两张卡保持一致：等宽铺满 + 左侧蓝色强调条，避免被右侧裁切
        time_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        time_card.setStyleSheet(
            f"QFrame#statCard {{ border-left: 3px solid {Palette.ACCENT}; }}"
        )
        time_layout = QVBoxLayout(time_card)
        time_layout.setSpacing(4)
        time_layout.setContentsMargins(14, 12, 14, 12)
        time_title = QLabel("运行时长")
        time_title.setObjectName("statTitle")
        time_layout.addWidget(time_title)
        self.time_var = QLabel("00:00:00")
        self.time_var.setObjectName("statValue")
        self.time_var.setStyleSheet(f"QLabel {{ color: {Palette.ACCENT}; }}")
        time_layout.addWidget(self.time_var)
        stats_row.addWidget(time_card)
        # 三张卡片等宽
        stats_row.setStretch(0, 1)
        stats_row.setStretch(1, 1)
        stats_row.setStretch(2, 1)
        root.addLayout(stats_row)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(10)
        cl.addWidget(self._section("点击设置"))

        row1 = QHBoxLayout()
        row1.setSpacing(12)
        lbl1 = QLabel("点击类型")
        lbl1.setObjectName("fieldLabel")
        lbl1.setFixedWidth(80)
        row1.addWidget(lbl1)
        self.click_type = QComboBox()
        self.click_type.addItems(["左键", "右键", "中键"])
        self.click_type.setFixedWidth(110)
        row1.addWidget(self.click_type)
        lbl_mode = QLabel("点击模式")
        lbl_mode.setObjectName("fieldLabel")
        row1.addWidget(lbl_mode)
        self.click_mode = QComboBox()
        self.click_mode.addItems(["单击", "双击", "按住"])
        self.click_mode.setFixedWidth(110)
        row1.addWidget(self.click_mode)
        row1.addStretch(1)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(12)
        lbl2 = QLabel("点击间隔")
        lbl2.setObjectName("fieldLabel")
        lbl2.setFixedWidth(80)
        row2.addWidget(lbl2)
        self.interval_spin = UnitSpinBox("ms")
        self.interval_spin.setRange(1, 10000)
        self.interval_spin.setValue(100)
        self.interval_spin.setFixedWidth(120)
        row2.addWidget(self.interval_spin)
        rand_label = QLabel("随机偏移")
        rand_label.setObjectName("fieldLabel")
        row2.addWidget(rand_label)
        self.random_spin = UnitSpinBox("ms")
        self.random_spin.setRange(0, 5000)
        self.random_spin.setValue(0)
        self.random_spin.setFixedWidth(120)
        row2.addWidget(self.random_spin)
        row2.addStretch(1)
        cl.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(12)
        lbl3 = QLabel("点击次数")
        lbl3.setObjectName("fieldLabel")
        lbl3.setFixedWidth(80)
        row3.addWidget(lbl3)
        self.unlimited_check = FlatCheckBox("无限点击")
        self.unlimited_check.setChecked(True)
        row3.addWidget(self.unlimited_check)
        self.total_spin = QSpinBox()
        self.total_spin.setRange(1, 9999999)
        self.total_spin.setValue(100)
        self.total_spin.setFixedWidth(120)
        self.total_spin.setEnabled(False)
        row3.addWidget(self.total_spin)
        row3.addStretch(1)
        self.unlimited_check.toggled.connect(lambda v: self.total_spin.setEnabled(not v))
        cl.addLayout(row3)

        cl.addWidget(self._section("点击位置"))

        row4 = QHBoxLayout()
        row4.setSpacing(12)
        lbl4 = QLabel("位置模式")
        lbl4.setObjectName("fieldLabel")
        lbl4.setFixedWidth(80)
        row4.addWidget(lbl4)
        self.pos_mode = QComboBox()
        self.pos_mode.addItems(["当前光标位置", "固定位置"])
        self.pos_mode.setFixedWidth(140)
        row4.addWidget(self.pos_mode)
        row4.addStretch(1)
        # 实时显示当前光标位置：设置固定坐标时可对照参考
        self.live_pos_label = QLabel("当前鼠标: (0, 0)")
        self.live_pos_label.setObjectName("caption")
        self.live_pos_label.setStyleSheet(f"QLabel {{ color: {Palette.TEXT_MUTED}; }}")
        row4.addWidget(self.live_pos_label)
        cl.addLayout(row4)

        row5 = QHBoxLayout()
        row5.setSpacing(8)
        spacer = QLabel("")
        spacer.setFixedWidth(80)
        row5.addWidget(spacer)
        self.pos_x_label = QLabel("X")
        self.pos_x_label.setObjectName("fieldLabel")
        row5.addWidget(self.pos_x_label)
        self.pos_x_spin = QSpinBox()
        self.pos_x_spin.setRange(-100000, 100000)
        self.pos_x_spin.setValue(0)
        self.pos_x_spin.setFixedWidth(90)
        self.pos_x_spin.setEnabled(False)
        row5.addWidget(self.pos_x_spin)
        self.pos_y_label = QLabel("Y")
        self.pos_y_label.setObjectName("fieldLabel")
        row5.addWidget(self.pos_y_label)
        self.pos_y_spin = QSpinBox()
        self.pos_y_spin.setRange(-100000, 100000)
        self.pos_y_spin.setValue(0)
        self.pos_y_spin.setFixedWidth(90)
        self.pos_y_spin.setEnabled(False)
        row5.addWidget(self.pos_y_spin)
        self.get_pos_btn = QPushButton("捕获坐标")
        self.get_pos_btn.setStyleSheet(button_stylesheet("accent"))
        self.get_pos_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.get_pos_btn.setEnabled(False)
        self.get_pos_btn.setToolTip(
            "点击后把当前光标坐标填入输入框；\n"
            "更推荐直接按快捷键捕获（默认 F9，可在设置页修改），鼠标不用移动。"
        )
        self.get_pos_btn.clicked.connect(self.getCursorPos.emit)
        row5.addWidget(self.get_pos_btn)
        self.jump_btn = QPushButton("跳转")
        self.jump_btn.setStyleSheet(button_stylesheet("ghost"))
        self.jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.jump_btn.setEnabled(False)
        self.jump_btn.setToolTip(
            "让鼠标立即移动到上面输入的坐标，用于确认位置是否正确；\n"
            "也可按快捷键触发（默认 F11，可在设置页修改）。"
        )
        self.jump_btn.clicked.connect(self.jumpClicked.emit)
        row5.addWidget(self.jump_btn)
        row5.addStretch(1)
        cl.addLayout(row5)
        self.pos_mode.currentIndexChanged.connect(self._on_pos_mode_changed)
        root.addWidget(card)

        # 主操作固定在页面底部，不随内容滚动：默认窗口尺寸下也能一眼看到「开始」。
        action_bar = QFrame()
        action_bar.setObjectName("actionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(20, 12, 20, 12)
        action_layout.setSpacing(10)
        self.start_btn = QPushButton("  ▶  开始")
        self.start_btn.setStyleSheet(button_stylesheet("success"))
        self.start_btn.setMinimumHeight(38)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.startClicked.emit)
        action_layout.addWidget(self.start_btn)
        self.stop_btn = QPushButton("  ⏹  停止")
        self.stop_btn.setStyleSheet(button_stylesheet("danger"))
        self.stop_btn.setMinimumHeight(38)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(self.stopClicked.emit)
        action_layout.addWidget(self.stop_btn)
        self.clear_btn = QPushButton("  ↺  清空计数")
        self.clear_btn.setStyleSheet(button_stylesheet("ghost"))
        self.clear_btn.setMinimumHeight(38)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clearCount.emit)
        action_layout.addWidget(self.clear_btn)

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

        # 内容可能高于窗口：用滚动区包裹，避免被窗口底部裁切，并把滚动条染成深色。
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
        # 等宽铺满 + 左侧彩色强调条，让三张卡片视觉一致、信息层级更清晰
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.setStyleSheet(f"QFrame#statCard {{ border-left: 3px solid {color}; }}")
        layout = QVBoxLayout(card)
        layout.setSpacing(4)
        layout.setContentsMargins(14, 12, 14, 12)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("statTitle")
        layout.addWidget(title_lbl)
        value_lbl = QLabel(value)
        value_lbl.setObjectName("statValue")
        value_lbl.setStyleSheet(f"QLabel {{ color: {color}; }}")
        layout.addWidget(value_lbl)
        parent.addWidget(card)
        return value_lbl

    def _on_pos_mode_changed(self, idx):
        fixed = idx == 1
        self.pos_x_spin.setEnabled(fixed)
        self.pos_y_spin.setEnabled(fixed)
        self.get_pos_btn.setEnabled(fixed)
        self.jump_btn.setEnabled(fixed)

    def capture_pos(self, x, y):
        """捕获坐标：自动切到固定位置模式并填入，鼠标不用移动。"""
        self.pos_mode.setCurrentIndex(1)
        self.set_cursor_pos(x, y)

    def set_live_cursor_pos(self, x, y):
        self.live_pos_label.setText(f"当前鼠标: ({x}, {y})")

    def get_fixed_pos(self):
        return self.pos_x_spin.value(), self.pos_y_spin.value()

    def set_status(self, text, color=Palette.STOPPED):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"QLabel {{ color: {color}; font-size: 12px; }}")

    def set_clicks(self, n):
        self._stat_clicks.setText(f"{n:,}")

    def set_cps(self, s):
        self._stat_cps.setText(f"{s:.1f}")

    def set_time(self, t):
        self.time_var.setText(t)

    def set_cursor_pos(self, x, y):
        self.pos_x_spin.setValue(x)
        self.pos_y_spin.setValue(y)
