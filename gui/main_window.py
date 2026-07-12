#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import ctypes

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QSpinBox, QPushButton, QFrame, QStackedWidget,
    QSlider, QCheckBox, QLineEdit, QSystemTrayIcon, QMenu, QMessageBox
)
from PySide6.QtCore import Qt, QTimer, Signal, QSize, QThread
from PySide6.QtGui import QFont, QColor, QIcon, QPixmap, QPainter, QAction

try:
    from qfluentwidgets import (
        setTheme, Theme, FluentIcon as FIcon,
        PrimaryPushButton, PushButton, ToggleButton, ToggleSwitch,
        CardWidget, TitleLabel, SubtitleLabel, BodyLabel, CaptionLabel,
        ComboBox, SpinBox, Slider, CheckBox, LineEdit,
        SmoothScrollArea, InfoBar, InfoBarPosition,
        NavigationInterface, NavigationItemPosition, NavigationWidget,
        setCustomStyleSheet
    )
    HAS_FLUENT = True
except ImportError:
    HAS_FLUENT = False

from core.clicker import MouseClicker, ClickState
from core.config import Config


DARK_COLORS = {
    "bg": "#1a1a2e",
    "surface": "#16213e",
    "card": "#1f2940",
    "accent": "#4f8cff",
    "accent_hover": "#6ba0ff",
    "accent_pressed": "#3a6fd8",
    "text": "#e8e8e8",
    "text_sec": "#8892a4",
    "border": "#2a3550",
    "success": "#4ecdc4",
    "warning": "#f7b731",
    "danger": "#ff6b6b",
    "log_bg": "#0f1422",
}


def make_icon(char, bg_color, size=32):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(bg_color))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(0, 0, size, size, 6, 6)
    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", int(size * 0.45), QFont.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, char)
    painter.end()
    return QIcon(pixmap)


class ClickCountThread(QThread):
    count_changed = Signal(int)


class LogWidget(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("logWidget")
        self.setStyleSheet("""
            #logWidget {
                background: %s;
                border: 1px solid %s;
                border-radius: 8px;
            }
        """ % (DARK_COLORS["log_bg"], DARK_COLORS["border"]))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)

        header = QHBoxLayout()
        title = BodyLabel("运行日志")
        title.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["text_sec"])
        header.addWidget(title)
        header.addStretch()

        clear_btn = PushButton("清空") if HAS_FLUENT else QPushButton("清空")
        clear_btn.setFixedWidth(60)
        clear_btn.clicked.connect(self.clear)
        header.addWidget(clear_btn)
        layout.addLayout(header)

        self._log_area = SmoothScrollArea() if HAS_FLUENT else QFrame()
        self._log_content = QWidget()
        self._log_layout = QVBoxLayout(self._log_content)
        self._log_layout.setAlignment(Qt.AlignTop)
        self._log_layout.setSpacing(2)

        if HAS_FLUENT:
            self._log_area.setWidget(self._log_content)
            self._log_area.setWidgetResizable(True)
            self._log_area.setStyleSheet("""
                SmoothScrollArea {
                    background: transparent;
                    border: none;
                }
            """)
        else:
            self._log_area = QFrame()
            log_scroll_layout = QVBoxLayout(self._log_area)
            log_scroll_layout.setContentsMargins(0, 0, 0, 0)
            log_scroll_layout.addWidget(self._log_content)

        layout.addWidget(self._log_area)
        self._messages = []

    def append(self, text, level="info"):
        color_map = {
            "info": DARK_COLORS["success"],
            "warning": DARK_COLORS["warning"],
            "error": DARK_COLORS["danger"],
            "debug": DARK_COLORS["text_sec"],
        }
        color = color_map.get(level, DARK_COLORS["text"])

        label = CaptionLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet("color: %s; background: transparent; padding: 2px 0;" % color)
        self._log_layout.addWidget(label)
        self._messages.append((text, level))

        if len(self._messages) > 200:
            old = self._log_layout.takeAt(0)
            if old.widget():
                old.widget().deleteLater()
            self._messages.pop(0)

        if HAS_FLUENT:
            sb = self._log_area.verticalScrollBar()
            if sb:
                sb.setValue(sb.maximum())

    def clear(self):
        while self._log_layout.count():
            item = self._log_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._messages.clear()


class StatCard(QFrame):
    def __init__(self, title, value="0", icon_char="●", color=None, parent=None):
        super().__init__(parent)
        self.color = color or DARK_COLORS["accent"]
        self.setFixedHeight(90)
        self.setStyleSheet("""
            QFrame {
                background: %s;
                border: 1px solid %s;
                border-radius: 10px;
            }
            QFrame:hover {
                border: 1px solid %s;
            }
        """ % (DARK_COLORS["card"], DARK_COLORS["border"], self.color))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)

        icon_label = QLabel(icon_char)
        icon_label.setFixedSize(40, 40)
        icon_label.setStyleSheet("""
            QLabel {
                background: %s;
                color: white;
                border-radius: 20px;
                font-size: 16px;
                font-weight: bold;
            }
        """ % self.color)
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)

        self._title_label = CaptionLabel(title)
        self._title_label.setStyleSheet("color: %s; background: transparent;" % DARK_COLORS["text_sec"])
        text_layout.addWidget(self._title_label)

        self._value_label = QLabel(value)
        self._value_label.setStyleSheet("""
            QLabel {
                color: %s;
                font-size: 24px;
                font-weight: bold;
                background: transparent;
            }
        """ % DARK_COLORS["text"])
        text_layout.addWidget(self._value_label)

        layout.addLayout(text_layout)
        layout.addStretch()

    def set_value(self, value):
        self._value_label.setText(str(value))


class ConfigCard(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            QFrame {
                background: %s;
                border: 1px solid %s;
                border-radius: 10px;
            }
        """ % (DARK_COLORS["card"], DARK_COLORS["border"]))

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(20, 16, 20, 16)
        self._layout.setSpacing(12)

        label = SubtitleLabel(title)
        label.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["accent"])
        self._layout.addWidget(label)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Function Mouse - 多功能鼠标连点器")
        self.setMinimumSize(900, 620)
        self.resize(1000, 680)
        self.setStyleSheet("background: %s;" % DARK_COLORS["bg"])

        self.config = Config()
        self.clicker = MouseClicker()
        self.clicker.set_callbacks(
            on_count=self._on_click_count,
            on_state=self._on_state_change
        )

        self._setup_ui()
        self._setup_tray()
        self._setup_hotkeys()
        self._update_state()

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._update_runtime)
        self._status_timer.start(1000)
        self._start_time = None

    def _setup_ui(self):
        central = QWidget()
        central.setStyleSheet("background: transparent;")
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._setup_header(main_layout)
        self._setup_body(main_layout)
        self._setup_footer(main_layout)

    def _setup_header(self, parent_layout):
        header = QFrame()
        header.setFixedHeight(64)
        header.setStyleSheet("""
            QFrame {
                background: %s;
                border-bottom: 1px solid %s;
            }
        """ % (DARK_COLORS["surface"], DARK_COLORS["border"]))

        layout = QHBoxLayout(header)
        layout.setContentsMargins(24, 0, 24, 0)

        title = TitleLabel("⚡ Function Mouse")
        title.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["accent"])
        layout.addWidget(title)

        layout.addStretch()

        self._status_label = BodyLabel("● 已停止")
        self._status_label.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["text_sec"])
        layout.addWidget(self._status_label)

        self._runtime_label = BodyLabel("00:00:00")
        self._runtime_label.setStyleSheet("color: %s; font-family: Consolas;" % DARK_COLORS["text_sec"])
        layout.addWidget(self._runtime_label)

        parent_layout.addWidget(header)

    def _setup_body(self, parent_layout):
        body = QFrame()
        body.setStyleSheet("background: transparent;")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(20, 16, 20, 16)
        body_layout.setSpacing(16)

        left_panel = self._create_control_panel()
        body_layout.addWidget(left_panel, stretch=1)

        right_panel = self._create_config_panel()
        body_layout.addWidget(right_panel, stretch=1)

        parent_layout.addWidget(body, stretch=1)

    def _create_control_panel(self):
        panel = QFrame()
        panel.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        stats_title = SubtitleLabel("运行统计")
        stats_title.setStyleSheet("color: %s;" % DARK_COLORS["text"])
        layout.addWidget(stats_title)

        stats_row = QHBoxLayout()
        self._stat_clicks = StatCard("点击次数", "0", "🖱", DARK_COLORS["accent"])
        self._stat_speed = StatCard("每秒点击", "0", "⚡", DARK_COLORS["success"])
        stats_row.addWidget(self._stat_clicks)
        stats_row.addWidget(self._stat_speed)
        layout.addLayout(stats_row)

        self._stat_time = StatCard("运行时长", "00:00:00", "⏱", DARK_COLORS["warning"])
        layout.addWidget(self._stat_time)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._btn_start = PrimaryPushButton("▶ 开始") if HAS_FLUENT else QPushButton("▶ 开始")
        self._btn_start.setMinimumHeight(48)
        self._btn_start.setStyleSheet("""
            QPushButton, PrimaryPushButton {
                background: %s;
                color: white;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover, PrimaryPushButton:hover {
                background: %s;
            }
            QPushButton:pressed, PrimaryPushButton:pressed {
                background: %s;
            }
            QPushButton:disabled, PrimaryPushButton:disabled {
                background: %s;
                color: %s;
            }
        """ % (DARK_COLORS["accent"], DARK_COLORS["accent_hover"],
               DARK_COLORS["accent_pressed"], DARK_COLORS["card"], DARK_COLORS["text_sec"]))
        self._btn_start.clicked.connect(self._on_start)
        btn_row.addWidget(self._btn_start)

        self._btn_pause = PushButton("⏸ 暂停") if HAS_FLUENT else QPushButton("⏸ 暂停")
        self._btn_pause.setMinimumHeight(48)
        self._btn_pause.setEnabled(False)
        self._btn_pause.setStyleSheet("""
            QPushButton {
                background: %s;
                color: %s;
                border: 1px solid %s;
                border-radius: 8px;
                font-size: 14px;
            }
            QPushButton:hover { background: %s; }
            QPushButton:disabled { background: %s; color: %s; }
        """ % (DARK_COLORS["card"], DARK_COLORS["text"], DARK_COLORS["border"],
               DARK_COLORS["surface"], DARK_COLORS["card"], DARK_COLORS["text_sec"]))
        self._btn_pause.clicked.connect(self._on_pause)
        btn_row.addWidget(self._btn_pause)

        self._btn_stop = PushButton("⏹ 停止") if HAS_FLUENT else QPushButton("⏹ 停止")
        self._btn_stop.setMinimumHeight(48)
        self._btn_stop.setEnabled(False)
        self._btn_stop.setStyleSheet("""
            QPushButton {
                background: %s;
                color: %s;
                border: 1px solid %s;
                border-radius: 8px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background: %s; }
            QPushButton:disabled { background: %s; color: %s; }
        """ % (DARK_COLORS["danger"], "white", DARK_COLORS["danger"],
               "#ff5252", DARK_COLORS["card"], DARK_COLORS["text_sec"]))
        self._btn_stop.clicked.connect(self._on_stop)
        btn_row.addWidget(self._btn_stop)

        layout.addLayout(btn_row)

        log_card = QFrame()
        log_card.setStyleSheet("""
            QFrame {
                background: %s;
                border: 1px solid %s;
                border-radius: 10px;
            }
        """ % (DARK_COLORS["card"], DARK_COLORS["border"]))
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(12, 8, 12, 8)

        log_title = CaptionLabel("运行日志")
        log_title.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["text_sec"])
        log_layout.addWidget(log_title)

        self._log = LogWidget()
        log_layout.addWidget(self._log)

        layout.addWidget(log_card, stretch=1)

        return panel

    def _create_config_panel(self):
        panel = QFrame()
        panel.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        cfg = self.config.data.current_profile

        card1 = ConfigCard("点击设置")
        c1_layout = card1._layout

        row1 = QHBoxLayout()
        row1.addWidget(CaptionLabel("点击类型"))
        row1.addStretch()
        self._click_type_combo = QComboBox()
        self._click_type_combo.addItems(["左键", "右键", "中键"])
        self._click_type_combo.setCurrentIndex({"left": 0, "right": 1, "middle": 2}.get(cfg.click_type, 0))
        self._click_type_combo.setFixedWidth(120)
        self._click_type_combo.setStyleSheet(self._combo_style())
        self._click_type_combo.currentIndexChanged.connect(self._save_config)
        row1.addWidget(self._click_type_combo)
        c1_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(CaptionLabel("点击间隔"))
        row2.addStretch()
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(1, 10000)
        self._interval_spin.setValue(cfg.interval_ms)
        self._interval_spin.setSuffix(" ms")
        self._interval_spin.setFixedWidth(120)
        self._interval_spin.setStyleSheet(self._spin_style())
        self._interval_spin.valueChanged.connect(self._save_config)
        row2.addWidget(self._interval_spin)
        c1_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(CaptionLabel("随机偏移"))
        row3.addStretch()
        self._random_spin = QSpinBox()
        self._random_spin.setRange(0, 5000)
        self._random_spin.setValue(cfg.random_offset_ms)
        self._random_spin.setSuffix(" ms")
        self._random_spin.setFixedWidth(120)
        self._random_spin.setStyleSheet(self._spin_style())
        self._random_spin.valueChanged.connect(self._save_config)
        row3.addWidget(self._random_spin)
        c1_layout.addLayout(row3)

        layout.addWidget(card1)

        card2 = ConfigCard("点击次数")
        c2_layout = card2._layout

        row4 = QHBoxLayout()
        self._unlimited_check = QCheckBox("无限点击")
        self._unlimited_check.setChecked(cfg.total_clicks == 0)
        self._unlimited_check.setStyleSheet(self._check_style())
        self._unlimited_check.toggled.connect(self._on_unlimited_toggled)
        row4.addWidget(self._unlimited_check)
        row4.addStretch()
        c2_layout.addLayout(row4)

        row5 = QHBoxLayout()
        row5.addWidget(CaptionLabel("指定次数"))
        row5.addStretch()
        self._total_spin = QSpinBox()
        self._total_spin.setRange(1, 9999999)
        self._total_spin.setValue(cfg.total_clicks if cfg.total_clicks > 0 else 100)
        self._total_spin.setFixedWidth(120)
        self._total_spin.setEnabled(cfg.total_clicks > 0)
        self._total_spin.setStyleSheet(self._spin_style())
        self._total_spin.valueChanged.connect(self._save_config)
        row5.addWidget(self._total_spin)
        c2_layout.addLayout(row5)

        layout.addWidget(card2)

        card3 = ConfigCard("快捷键")
        c3_layout = card3._layout

        hotkeys = [
            ("开始/继续", "hotkey_start", cfg.hotkey_start),
            ("暂停", "hotkey_pause", cfg.hotkey_pause),
            ("停止", "hotkey_stop", cfg.hotkey_stop),
        ]
        self._hotkey_edits = {}
        for label, attr, value in hotkeys:
            row = QHBoxLayout()
            row.addWidget(CaptionLabel(label))
            row.addStretch()
            edit = QLineEdit(value)
            edit.setFixedWidth(120)
            edit.setStyleSheet(self._edit_style())
            edit.textChanged.connect(lambda t, a=attr: self._on_hotkey_change(a, t))
            self._hotkey_edits[attr] = edit
            row.addWidget(edit)
            c3_layout.addLayout(row)

        layout.addWidget(card3)

        card4 = ConfigCard("其他设置")
        c4_layout = card4._layout

        self._tray_check = QCheckBox("最小化到托盘")
        self._tray_check.setChecked(self.config.data.minimize_to_tray)
        self._tray_check.setStyleSheet(self._check_style())
        self._tray_check.toggled.connect(lambda v: self.config.update(minimize_to_tray=v))
        c4_layout.addWidget(self._tray_check)

        layout.addWidget(card4)
        layout.addStretch()

        return panel

    def _setup_footer(self, parent_layout):
        footer = QFrame()
        footer.setFixedHeight(36)
        footer.setStyleSheet("""
            QFrame {
                background: %s;
                border-top: 1px solid %s;
            }
        """ % (DARK_COLORS["surface"], DARK_COLORS["border"]))

        layout = QHBoxLayout(footer)
        layout.setContentsMargins(24, 0, 24, 0)

        tips = BodyLabel("快捷键: F6 开始 | F9 暂停 | F8 停止")
        tips.setStyleSheet("color: %s; font-size: 11px;" % DARK_COLORS["text_sec"])
        layout.addWidget(tips)

        layout.addStretch()

        version = CaptionLabel("v1.0.0")
        version.setStyleSheet("color: %s;" % DARK_COLORS["text_sec"])
        layout.addWidget(version)

        parent_layout.addWidget(footer)

    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self._tray = QSystemTrayIcon(self)
        pixmap = QPixmap(32, 32)
        pixmap.fill(QColor(DARK_COLORS["accent"]))
        painter = QPainter(pixmap)
        painter.setPen(QColor("white"))
        font = QFont("Arial", 14, QFont.Bold)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "⚡")
        painter.end()
        self._tray.setIcon(QIcon(pixmap))
        self._tray.setToolTip("Function Mouse - 多功能鼠标连点器")

        menu = QMenu()
        menu.setStyleSheet("""
            QMenu {
                background: %s;
                color: %s;
                border: 1px solid %s;
            }
            QMenu::item:selected {
                background: %s;
            }
        """ % (DARK_COLORS["surface"], DARK_COLORS["text"],
               DARK_COLORS["border"], DARK_COLORS["accent"]))

        show_action = QAction("显示窗口", self)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)

        menu.addSeparator()

        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self._quit_app)
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._tray_activated)
        self._tray.show()

    def _setup_hotkeys(self):
        try:
            import keyboard
            keyboard.add_hotkey("f6", self._on_start, suppress=True)
            keyboard.add_hotkey("f8", self._on_stop, suppress=True)
            keyboard.add_hotkey("f9", self._on_pause, suppress=True)
            self._log.append("全局快捷键已注册: F6=开始 F9=暂停 F8=停止", "info")
        except Exception as e:
            self._log.append(f"全局快捷键注册失败: {e}", "warning")
            self._log.append("可使用窗口内快捷键: F6/F8/F9", "info")

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_F6:
            self._on_start()
        elif key == Qt.Key_F8:
            self._on_stop()
        elif key == Qt.Key_F9:
            self._on_pause()
        else:
            super().keyPressEvent(event)

    def _on_start(self):
        if self.clicker.state == ClickState.IDLE:
            cfg = self.config.data.current_profile
            type_map = {0: "left", 1: "right", 2: "middle"}
            click_type = type_map.get(self._click_type_combo.currentIndex(), "left")
            total = 0 if self._unlimited_check.isChecked() else self._total_spin.value()
            self.clicker.configure(
                interval_ms=self._interval_spin.value(),
                total_clicks=total,
                random_offset_ms=self._random_spin.value(),
                click_type=click_type
            )
            self._log.append(f"开始点击 | 间隔: {cfg.interval_ms}ms | 类型: {click_type}", "info")
            self.clicker.start()
            self._start_time = __import__("time").time()
        elif self.clicker.state == ClickState.PAUSED:
            self.clicker.resume()
            self._log.append("继续运行", "info")

    def _on_pause(self):
        if self.clicker.state == ClickState.RUNNING:
            self.clicker.pause()
            self._log.append("已暂停", "warning")
        elif self.clicker.state == ClickState.PAUSED:
            self.clicker.resume()
            self._log.append("继续运行", "info")

    def _on_stop(self):
        if self.clicker.state != ClickState.IDLE:
            count = self.clicker.click_count
            self.clicker.stop()
            self._log.append(f"已停止 | 共点击 {count} 次", "error")
            self._start_time = None

    def _on_click_count(self, count):
        self._stat_clicks.set_value(f"{count:,}")

    def _on_state_change(self, state):
        QTimer.singleShot(0, self._update_state)

    def _update_state(self):
        state = self.clicker.state
        is_running = state == ClickState.RUNNING
        is_paused = state == ClickState.PAUSED
        is_idle = state == ClickState.IDLE

        self._btn_start.setEnabled(is_idle or is_paused)
        self._btn_pause.setEnabled(is_running or is_paused)
        self._btn_stop.setEnabled(not is_idle)

        if is_running:
            self._status_label.setText("● 运行中")
            self._status_label.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["success"])
            self._btn_pause.setText("⏸ 暂停")
        elif is_paused:
            self._status_label.setText("● 已暂停")
            self._status_label.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["warning"])
            self._btn_pause.setText("▶ 继续")
        else:
            self._status_label.setText("● 已停止")
            self._status_label.setStyleSheet("color: %s; font-weight: bold;" % DARK_COLORS["text_sec"])
            self._btn_pause.setText("⏸ 暂停")

    def _update_runtime(self):
        if self._start_time:
            import time
            elapsed = int(time.time() - self._start_time)
            h = elapsed // 3600
            m = (elapsed % 3600) // 60
            s = elapsed % 60
            time_str = f"{h:02d}:{m:02d}:{s:02d}"
            self._runtime_label.setText(time_str)
            self._stat_time.set_value(time_str)

            if elapsed > 0:
                speed = self.clicker.click_count / elapsed
                self._stat_speed.set_value(f"{speed:.1f}")

    def _on_unlimited_toggled(self, checked):
        self._total_spin.setEnabled(not checked)

    def _on_hotkey_change(self, attr, value):
        self.config.update(**{attr: value})

    def _save_config(self):
        type_map = {0: "left", 1: "right", 2: "middle"}
        click_type = type_map.get(self._click_type_combo.currentIndex(), "left")
        total = 0 if self._unlimited_check.isChecked() else self._total_spin.value()

        profiles = self.config.data.profiles
        if profiles:
            p = profiles[self.config.data.active_profile]
            p.click_type = click_type
            p.interval_ms = self._interval_spin.value()
            p.random_offset_ms = self._random_spin.value()
            p.total_clicks = total
        self.config.save()

    def _combo_style(self):
        return """
            QComboBox {
                background: %s;
                color: %s;
                border: 1px solid %s;
                border-radius: 6px;
                padding: 6px 12px;
            }
            QComboBox:hover { border: 1px solid %s; }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background: %s;
                color: %s;
                selection-background-color: %s;
            }
        """ % (DARK_COLORS["card"], DARK_COLORS["text"], DARK_COLORS["border"],
               DARK_COLORS["accent"], DARK_COLORS["surface"], DARK_COLORS["text"],
               DARK_COLORS["accent"])

    def _spin_style(self):
        return """
            QSpinBox {
                background: %s;
                color: %s;
                border: 1px solid %s;
                border-radius: 6px;
                padding: 6px 12px;
            }
            QSpinBox:hover { border: 1px solid %s; }
            QSpinBox:focus { border: 1px solid %s; }
            QSpinBox::up-button, QSpinBox::down-button {
                width: 20px;
                border: none;
                background: %s;
            }
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {
                background: %s;
            }
        """ % (DARK_COLORS["card"], DARK_COLORS["text"], DARK_COLORS["border"],
               DARK_COLORS["accent"], DARK_COLORS["accent"],
               DARK_COLORS["surface"], DARK_COLORS["accent"])

    def _edit_style(self):
        return """
            QLineEdit {
                background: %s;
                color: %s;
                border: 1px solid %s;
                border-radius: 6px;
                padding: 6px 12px;
            }
            QLineEdit:hover { border: 1px solid %s; }
            QLineEdit:focus { border: 1px solid %s; }
        """ % (DARK_COLORS["card"], DARK_COLORS["text"], DARK_COLORS["border"],
               DARK_COLORS["accent"], DARK_COLORS["accent"])

    def _check_style(self):
        return """
            QCheckBox {
                color: %s;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border: 2px solid %s;
                border-radius: 4px;
                background: %s;
            }
            QCheckBox::indicator:checked {
                background: %s;
                border-color: %s;
            }
            QCheckBox::indicator:hover {
                border-color: %s;
            }
        """ % (DARK_COLORS["text"], DARK_COLORS["border"], DARK_COLORS["card"],
               DARK_COLORS["accent"], DARK_COLORS["accent"], DARK_COLORS["accent"])

    def _show_window(self):
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self._show_window()

    def _quit_app(self):
        self.clicker.stop()
        self._tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if self.config.data.minimize_to_tray and self._tray:
            event.ignore()
            self.hide()
            self._tray.showMessage(
                "Function Mouse",
                "程序已最小化到系统托盘",
                QSystemTrayIcon.Information,
                1500
            )
        else:
            self.clicker.stop()
            event.accept()
