#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""录制回放页面"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSpinBox, QSplitter,
    QVBoxLayout, QWidget, QTextEdit, QScrollArea, QSizePolicy,
)
from gui.theme import Palette, button_stylesheet
from gui.widgets import UnitSpinBox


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
        self._recording = False
        self._playing = False
        self._paused = False
        self._operation_count = 0
        self._operations = []
        self._recorder = None
        self.recorder = None
        self._updating_list = False
        self._list_signature = None
        self._on_log = None
        self._build_ui()
        self._sync_buttons()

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
        self.status_dot.setStyleSheet(f"QLabel {{ color: {Palette.STOPPED}; font-size: 12px; }}")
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
        self._stat_records = self._make_stat_card(stats_row, "事件数量", "0", Palette.ORANGE)
        self._stat_duration = self._make_stat_card(stats_row, "录制时长", "00:00", Palette.RUNNING)
        self._stat_replays = self._make_stat_card(stats_row, "回放次数", "0", Palette.ACCENT)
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
        self.repeat_spin.setRange(0, 9999)
        self.repeat_spin.setValue(1)
        self.repeat_spin.setSpecialValueText("无限")
        self.repeat_spin.setToolTip("设置为 0 时无限循环，直到手动停止")
        self.repeat_spin.setFixedWidth(100)
        row2.addWidget(self.repeat_spin)
        lbl3 = QLabel("回放速度")
        lbl3.setObjectName("fieldLabel")
        lbl3.setFixedWidth(80)
        row2.addWidget(lbl3)
        self.speed_spin = UnitSpinBox("%")
        self.speed_spin.setRange(10, 500)
        self.speed_spin.setValue(100)
        self.speed_spin.setFixedWidth(120)
        row2.addWidget(self.speed_spin)
        row2.addStretch(1)
        cl.addLayout(row2)
        root.addWidget(card)

        # 主操作固定在页面底部：录制/回放开关需要随时可点，不能被内容滚动挤走。
        action_bar = QFrame()
        action_bar.setObjectName("actionBar")
        action_root = QVBoxLayout(action_bar)
        action_root.setContentsMargins(20, 10, 20, 10)
        action_root.setSpacing(8)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        self.rec_btn = QPushButton("  ●  开始录制")
        self.rec_btn.setStyleSheet(button_stylesheet("accent"))
        self.rec_btn.setMinimumHeight(38)
        self.rec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rec_btn.clicked.connect(self.startRecord.emit)
        btn_layout.addWidget(self.rec_btn)
        self.stop_rec_btn = QPushButton("  ⏹  停止录制")
        self.stop_rec_btn.setStyleSheet(button_stylesheet("danger"))
        self.stop_rec_btn.setMinimumHeight(38)
        self.stop_rec_btn.setEnabled(False)
        self.stop_rec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_rec_btn.clicked.connect(self.stopRecord.emit)
        btn_layout.addWidget(self.stop_rec_btn)
        self.play_btn = QPushButton("  ▶  开始回放")
        self.play_btn.setStyleSheet(button_stylesheet("success"))
        self.play_btn.setMinimumHeight(38)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self._on_play_clicked)
        btn_layout.addWidget(self.play_btn)
        self.stop_play_btn = QPushButton("  ⏹  停止回放")
        self.stop_play_btn.setStyleSheet(button_stylesheet("danger"))
        self.stop_play_btn.setMinimumHeight(38)
        self.stop_play_btn.setEnabled(False)
        self.stop_play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_play_btn.clicked.connect(self.stopPlay.emit)
        btn_layout.addWidget(self.stop_play_btn)
        action_root.addLayout(btn_layout)

        btn_layout3 = QHBoxLayout()
        btn_layout3.setSpacing(10)
        self.save_btn = QPushButton("  保存录制")
        self.save_btn.setStyleSheet(button_stylesheet("ghost"))
        self.save_btn.setMinimumHeight(32)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self.saveRecord.emit)
        btn_layout3.addWidget(self.save_btn)
        self.load_btn = QPushButton("  加载录制")
        self.load_btn.setStyleSheet(button_stylesheet("ghost"))
        self.load_btn.setMinimumHeight(32)
        self.load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.load_btn.clicked.connect(self.loadRecord.emit)
        btn_layout3.addWidget(self.load_btn)
        self.clear_btn = QPushButton("  清空录制")
        self.clear_btn.setStyleSheet(button_stylesheet("ghost"))
        self.clear_btn.setMinimumHeight(32)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clearRecord.emit)
        btn_layout3.addWidget(self.clear_btn)
        btn_layout3.addStretch(1)
        action_root.addLayout(btn_layout3)

        # ── 事件列表（双击可修改点击 / 滚动 / 移动位置） ──
        event_card = QFrame()
        event_card.setObjectName("card")
        event_layout = QVBoxLayout(event_card)
        event_layout.setContentsMargins(16, 12, 16, 12)
        event_layout.setSpacing(8)

        event_header = QHBoxLayout()
        event_header.setSpacing(8)
        event_title = QLabel("事件列表")
        event_title.setObjectName("sectionTitle")
        event_header.addWidget(event_title)
        self.event_summary = QLabel("暂无事件，录制后每次鼠标 / 键盘操作会显示在这里")
        self.event_summary.setObjectName("caption")
        event_header.addWidget(self.event_summary)
        event_header.addStretch(1)
        self.edit_event_btn = QPushButton("编辑事件")
        self.edit_event_btn.setStyleSheet(button_stylesheet("ghost"))
        self.edit_event_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_event_btn.setToolTip("修改选中操作的位置 / 按键（也可双击列表项）")
        self.edit_event_btn.clicked.connect(lambda: self._edit_selected_operation())
        self.edit_event_btn.setEnabled(False)
        event_header.addWidget(self.edit_event_btn)

        self.add_event_btn = QPushButton("新增操作")
        self.add_event_btn.setStyleSheet(button_stylesheet("ghost"))
        self.add_event_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_event_btn.setToolTip("手动添加一次点击 / 移动 / 按键 / 滚动")
        self.add_event_btn.clicked.connect(self._add_operation_dialog)
        event_header.addWidget(self.add_event_btn)

        self.remove_event_btn = QPushButton("删除")
        self.remove_event_btn.setStyleSheet(button_stylesheet("danger"))
        self.remove_event_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_event_btn.setToolTip("删除选中的操作")
        self.remove_event_btn.clicked.connect(self._remove_selected_operation)
        self.remove_event_btn.setEnabled(False)
        event_header.addWidget(self.remove_event_btn)
        event_layout.addLayout(event_header)

        self.event_list = QListWidget()
        self.event_list.setMinimumHeight(120)
        self.event_list.setAlternatingRowColors(False)
        self.event_list.setToolTip("双击一条操作即可修改它的鼠标位置或按键")
        self.event_list.itemDoubleClicked.connect(self._on_event_double_clicked)
        self.event_list.itemSelectionChanged.connect(self._update_event_buttons)
        event_layout.addWidget(self.event_list)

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

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(event_card)
        splitter.addWidget(log_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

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

    def set_recording(self, recording):
        self._recording = bool(recording)
        self._sync_buttons()

    def set_playing(self, playing, paused=False):
        self._playing = bool(playing)
        self._paused = bool(paused)
        if paused:
            self.play_btn.setText("  ▶  继续回放")
            self.play_btn.setStyleSheet(button_stylesheet("accent"))
        elif self._playing:
            self.play_btn.setText("  ⏸  暂停回放")
            self.play_btn.setStyleSheet(button_stylesheet("warning"))
        else:
            self.play_btn.setText("  ▶  开始回放")
            self.play_btn.setStyleSheet(button_stylesheet("success"))
        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)
        self._sync_buttons()

    def _on_play_clicked(self):
        if self._paused:
            # 暂停中再点“开始/暂停”应该继续回放，而不是再调一次 pause
            self.startPlay.emit()
        elif self._playing:
            self.pausePlay.emit()
        else:
            self.startPlay.emit()

    def _sync_buttons(self):
        rec_active = self._recording
        play_active = self._playing
        busy = rec_active or play_active
        self.rec_btn.setEnabled(not busy)
        self.stop_rec_btn.setEnabled(rec_active)
        # 回放中保持按钮可用，用于暂停/继续
        self.play_btn.setEnabled(play_active or not busy)
        self.stop_play_btn.setEnabled(play_active)
        has_events = self._operation_count > 0
        self.save_btn.setEnabled(has_events and not busy)
        self.load_btn.setEnabled(not busy)
        self.clear_btn.setEnabled(has_events and not busy)
        self.edit_event_btn.setEnabled(
            self.event_list.currentItem() is not None and not busy
        )
        if hasattr(self, "add_event_btn"):
            self.add_event_btn.setEnabled(not busy)
        # 同步事件列表显示（内部会按签名去重，不会重复重建）
        self._update_event_list()

    def set_events(self, _n):
        """兼容旧接口：刷新操作列表与统计（参数仅用于兼容旧调用）。

        不要强制重建列表：主窗口每秒都会调用一次，强制重建会让列表每秒
        闪烁一次并丢失滚动位置。内容是否变化由 _update_event_list 内部
        的签名（操作数 / revision / 末尾时间戳）判断。
        """
        self._update_event_list()
        self._stat_records.setText(str(self._operation_count))
        self._sync_buttons()

    def edit_event(self, event_index):
        """打开编辑框修改指定索引的原始事件（旧接口，保留兼容）。

        新的事件列表按“一次操作”展示，推荐使用 _edit_selected_operation。
        """
        if not self.recorder:
            return
        events = self.recorder.events
        if event_index < 0 or event_index >= len(events):
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("编辑事件（单条原始记录）")
        dlg.setFixedSize(320, 160)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(8)

        event = events[event_index]
        type_label = QLabel(f"事件类型: {event.event_type}")
        layout.addWidget(type_label)

        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("X:"))
        x_spin = QSpinBox()
        x_spin.setRange(-100000, 100000)
        x_spin.setValue(event.x)
        pos_row.addWidget(x_spin)
        pos_row.addWidget(QLabel("Y:"))
        y_spin = QSpinBox()
        y_spin.setRange(-100000, 100000)
        y_spin.setValue(event.y)
        pos_row.addWidget(y_spin)
        layout.addLayout(pos_row)

        btn_layout = QHBoxLayout()

        def _apply():
            event.x = x_spin.value()
            event.y = y_spin.value()
            self.recorder._revision += 1
            self._update_event_list(force=True)
            dlg.accept()

        save_btn = QPushButton("保存")
        save_btn.clicked.connect(_apply)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(dlg.reject)
        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        dlg.exec()

    def show_play_visualization(self, evt=None):
        """在回放过程中可视化显示正在执行的原始事件。"""
        if evt is None or not hasattr(evt, "event_type"):
            return
        labels = {"move": "移动", "click": "点击", "scroll": "滚动", "key": "按键"}
        label = labels.get(evt.event_type, evt.event_type)
        if evt.event_type in ("move", "click", "scroll"):
            detail = f"({evt.x}, {evt.y})"
        elif evt.event_type == "key":
            detail = f"{evt.key} {evt.action}"
        else:
            detail = ""
        self.status_label.setText(f"正在回放: {label} {detail}".strip())

    def set_duration(self, t):
        self._stat_duration.setText(t)

    def set_replays(self, n):
        self._stat_replays.setText(str(n))

    def set_rec_status(self, text, color=Palette.STOPPED):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 12px;")

    # ─── 事件列表相关 ────────────────────────────────────
    # ─── 事件列表相关 ────────────────────────────────────
    def _update_event_list(self, force=False):
        """根据当前操作列表刷新事件列表控件。

        录制时每秒都会刷新，用 force 控制是否强制重建；内容没变时跳过，
        避免列表闪烁和选中项丢失。
        """
        ops = self.recorder.operations if self.recorder else []
        signature = (
            len(ops),
            self.recorder.revision if self.recorder else 0,
            ops[-1].get("timestamp") if ops else 0,
        )
        if not force and signature == self._list_signature:
            return
        self._list_signature = signature

        # 记录当前选中项，重建后尽量恢复
        current = None
        item = self.event_list.currentItem()
        if item is not None:
            current = item.data(Qt.ItemDataRole.UserRole)

        self._updating_list = True
        try:
            self.event_list.clear()
            self._operations = ops
            self._operation_count = len(ops)

            if not ops:
                self.event_summary.setText(
                    "暂无事件，录制后每次鼠标 / 键盘操作会显示在这里"
                )
                self.edit_event_btn.setEnabled(False)
                return

            counts = {"click": 0, "move": 0, "key": 0, "scroll": 0}
            for op in ops:
                counts[op.get("kind")] = counts.get(op.get("kind"), 0) + 1
            parts = [f"共 {len(ops)} 个操作"]
            for kind, label in (
                ("click", "点击"), ("move", "移动"), ("key", "键盘"), ("scroll", "滚动")
            ):
                if counts.get(kind):
                    parts.append(f"{label} {counts[kind]}")
            self.event_summary.setText(" · ".join(parts))

            for i, op in enumerate(ops):
                item = QListWidgetItem(self._operation_text(i, op))
                item.setData(Qt.ItemDataRole.UserRole, i)
                item.setToolTip("双击编辑这条操作的位置 / 按键")
                self.event_list.addItem(item)
                if current == i:
                    self.event_list.setCurrentItem(item)

            self.edit_event_btn.setEnabled(
                self.event_list.currentItem() is not None and not self._playing
            )
        finally:
            self._updating_list = False

    @staticmethod
    def _pretty_key(key):
        if not key:
            return "?"
        if key == " ":
            return "空格"
        if key.startswith("Key."):
            return key[4:].replace("_", " ").title()
        return key

    @staticmethod
    def _scroll_text(raw):
        try:
            dx, dy = [int(v) for v in str(raw).split(",")]
        except (ValueError, TypeError):
            return str(raw)
        parts = []
        if dy:
            parts.append(("向上" if dy > 0 else "向下") + (f" {abs(dy)}" if abs(dy) > 1 else ""))
        if dx:
            parts.append(("向右" if dx > 0 else "向左") + (f" {abs(dx)}" if abs(dx) > 1 else ""))
        return " ".join(parts) or "滚动"

    def _operation_text(self, index, op):
        kind = op.get("kind")
        start = op.get("start_time", op.get("timestamp", 0.0)) or 0.0
        pos = f"({op.get('x', 0)}, {op.get('y', 0)})"
        if kind == "move":
            name, detail = "移动", pos
        elif kind == "click":
            label = {"left": "左键", "right": "右键", "middle": "中键",
                     "x1": "侧键1", "x2": "侧键2"}.get(op.get("button"), op.get("button"))
            name, detail = f"{label}单击", pos
        elif kind == "key":
            name, detail = f"按键 {self._pretty_key(op.get('key'))}", ""
        elif kind == "scroll":
            name, detail = f"滚轮 {self._scroll_text(op.get('scroll'))}", pos
        else:
            name, detail = str(kind), ""
        text = f"{index + 1:>3}. {name:<10} {detail}"
        return f"{text}  ·  {start:.2f}s"

    def _on_event_double_clicked(self, item):
        index = item.data(Qt.ItemDataRole.UserRole)
        if index is None:
            return
        self._edit_selected_operation(index)

    def _update_event_buttons(self):
        has_selection = self.event_list.currentItem() is not None
        can_edit = has_selection and not self._playing and not self._recording
        self.edit_event_btn.setEnabled(can_edit)
        self.remove_event_btn.setEnabled(can_edit)

    def _selected_operation_index(self):
        item = self.event_list.currentItem()
        if item is None:
            return None
        index = item.data(Qt.ItemDataRole.UserRole)
        return index if isinstance(index, int) else None

    def _edit_selected_operation(self, op_index=None):
        """打开编辑对话框修改一条操作的位置 / 按键。"""
        if self._playing or self._recording or not self.recorder:
            return
        if op_index is None:
            op_index = self._selected_operation_index()
        if op_index is None:
            return
        ops = self.recorder.operations
        if not (0 <= op_index < len(ops)):
            return
        operation = ops[op_index]
        kind = operation.get("kind")

        dlg = QDialog(self)
        dlg.setWindowTitle(f"编辑操作 {op_index + 1}")
        dlg.setMinimumWidth(380)
        dlg.setStyleSheet(f"QDialog {{ background: {Palette.BG}; }}")
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        title = QLabel(self._operation_text(op_index, operation).strip())
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        # 坐标编辑（点击 / 移动 / 滚动）
        x_spin = y_spin = None
        if kind in ("click", "move", "scroll"):
            pos_row = QHBoxLayout()
            pos_row.setSpacing(8)
            pos_row.addWidget(QLabel("X"))
            x_spin = QSpinBox()
            x_spin.setRange(-100000, 100000)
            x_spin.setValue(int(operation.get("x", 0)))
            x_spin.setFixedWidth(110)
            pos_row.addWidget(x_spin)
            pos_row.addWidget(QLabel("Y"))
            y_spin = QSpinBox()
            y_spin.setRange(-100000, 100000)
            y_spin.setValue(int(operation.get("y", 0)))
            y_spin.setFixedWidth(110)
            pos_row.addWidget(y_spin)
            pick_btn = QPushButton("取当前光标")
            pick_btn.setStyleSheet(button_stylesheet("ghost"))
            pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)

            def _pick():
                pos = QCursor.pos()
                x_spin.setValue(pos.x())
                y_spin.setValue(pos.y())

            pick_btn.clicked.connect(_pick)
            pos_row.addWidget(pick_btn)
            pos_row.addStretch(1)
            layout.addLayout(pos_row)

        btn_combo = None
        if kind == "click":
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(QLabel("按钮"))
            btn_combo = QComboBox()
            for key, label in (("left", "左键"), ("right", "右键"),
                               ("middle", "中键"), ("x1", "侧键1"), ("x2", "侧键2")):
                btn_combo.addItem(label, key)
            idx = btn_combo.findData(operation.get("button", "left"))
            btn_combo.setCurrentIndex(max(0, idx))
            btn_combo.setFixedWidth(140)
            row.addWidget(btn_combo)
            row.addStretch(1)
            layout.addLayout(row)

        key_edit = None
        if kind == "key":
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(QLabel("按键"))
            key_edit = QLineEdit(operation.get("key", "") or "")
            key_edit.setPlaceholderText("例如 a、Key.enter、空格")
            row.addWidget(key_edit)
            layout.addLayout(row)
            hint = QLabel("特殊键请使用 pynput 名称，例如 Key.enter、Key.f5。")
            hint.setObjectName("caption")
            hint.setWordWrap(True)
            layout.addWidget(hint)

        dx_spin = dy_spin = None
        if kind == "scroll":
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(QLabel("横向"))
            dx_spin = QSpinBox()
            dx_spin.setRange(-20, 20)
            dx_spin.setFixedWidth(80)
            row.addWidget(dx_spin)
            row.addWidget(QLabel("纵向"))
            dy_spin = QSpinBox()
            dy_spin.setRange(-20, 20)
            dy_spin.setFixedWidth(80)
            row.addWidget(dy_spin)
            row.addStretch(1)
            try:
                dx, dy = [int(v) for v in str(operation.get("scroll", "0,0")).split(",")]
            except (ValueError, TypeError):
                dx, dy = 0, 0
            dx_spin.setValue(dx)
            dy_spin.setValue(dy)
            layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(dlg.reject)
        buttons.addWidget(cancel_btn)
        save_btn = QPushButton("保存")
        save_btn.setStyleSheet(button_stylesheet("accent"))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

        def _save():
            kwargs = {}
            if x_spin is not None:
                kwargs["x"] = x_spin.value()
                kwargs["y"] = y_spin.value()
            if btn_combo is not None:
                kwargs["button"] = btn_combo.currentData()
            if key_edit is not None:
                kwargs["key"] = key_edit.text().strip() or " "
            if dx_spin is not None:
                kwargs["scroll"] = f"{dx_spin.value()},{dy_spin.value()}"
            if self.recorder.update_operation(operation, **kwargs):
                self._log(f"操作 {op_index + 1} 已修改")
            self._update_event_list(force=True)
            self._sync_buttons()
            dlg.accept()

        save_btn.clicked.connect(_save)
        dlg.exec()


    def _add_operation_dialog(self):
        if self._recording or self._playing or not self.recorder:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('新增操作')
        dlg.setMinimumWidth(380)
        dlg.setStyleSheet('QDialog { background: %s; }' % Palette.BG)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel('操作类型'))
        kind_combo = QComboBox()
        for key, label in (('click', '点击'), ('move', '移动'),
                           ('scroll', '滚轮'), ('key', '按键')):
            kind_combo.addItem(label, key)
        kind_combo.setFixedWidth(140)
        kind_row.addWidget(kind_combo)
        kind_row.addStretch(1)
        layout.addLayout(kind_row)

        pos_row = QHBoxLayout()
        pos_row.setSpacing(8)
        pos_row.addWidget(QLabel('X'))
        x_spin = QSpinBox()
        x_spin.setRange(-100000, 100000)
        x_spin.setFixedWidth(110)
        pos_row.addWidget(x_spin)
        pos_row.addWidget(QLabel('Y'))
        y_spin = QSpinBox()
        y_spin.setRange(-100000, 100000)
        y_spin.setFixedWidth(110)
        pos_row.addWidget(y_spin)
        pick_btn = QPushButton('取当前光标')
        pick_btn.setStyleSheet(button_stylesheet('ghost'))

        def _pick():
            pos = QCursor.pos()
            x_spin.setValue(pos.x())
            y_spin.setValue(pos.y())

        pick_btn.clicked.connect(_pick)
        pos_row.addWidget(pick_btn)
        pos_row.addStretch(1)
        layout.addLayout(pos_row)

        btn_row = QHBoxLayout()
        btn_row.addWidget(QLabel('鼠标按钮'))
        btn_combo = QComboBox()
        for key, label in (('left', '左键'), ('right', '右键'),
                           ('middle', '中键'), ('x1', '侧键1'), ('x2', '侧键2')):
            btn_combo.addItem(label, key)
        btn_combo.setFixedWidth(140)
        btn_row.addWidget(btn_combo)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        key_row = QHBoxLayout()
        key_row.addWidget(QLabel('按键'))
        key_edit = QLineEdit()
        key_edit.setPlaceholderText('例如 a、Key.enter')
        key_row.addWidget(key_edit)
        layout.addLayout(key_row)

        scroll_row = QHBoxLayout()
        scroll_row.addWidget(QLabel('横向'))
        dx_spin = QSpinBox()
        dx_spin.setRange(-20, 20)
        dx_spin.setFixedWidth(80)
        scroll_row.addWidget(dx_spin)
        scroll_row.addWidget(QLabel('纵向'))
        dy_spin = QSpinBox()
        dy_spin.setRange(-20, 20)
        dy_spin.setValue(-1)
        dy_spin.setFixedWidth(80)
        scroll_row.addWidget(dy_spin)
        scroll_row.addStretch(1)
        layout.addLayout(scroll_row)

        key_row_widget = key_edit

        def _sync_rows(_index=None):
            kind = kind_combo.currentData()
            pos_row.setEnabled(kind in ('click', 'move', 'scroll'))
            btn_combo.setEnabled(kind == 'click')
            key_row_widget.setEnabled(kind == 'key')
            dx_spin.setEnabled(kind == 'scroll')
            dy_spin.setEnabled(kind == 'scroll')

        kind_combo.currentIndexChanged.connect(_sync_rows)
        _sync_rows()

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton('取消')
        cancel_btn.clicked.connect(dlg.reject)
        buttons.addWidget(cancel_btn)
        add_btn = QPushButton('添加')
        add_btn.setStyleSheet(button_stylesheet('accent'))
        buttons.addWidget(add_btn)
        layout.addLayout(buttons)

        def _add():
            kind = kind_combo.currentData()
            ok = self.recorder.add_operation(
                kind,
                x=x_spin.value(),
                y=y_spin.value(),
                button=btn_combo.currentData(),
                key=key_edit.text().strip(),
                scroll='%d,%d' % (dx_spin.value(), dy_spin.value()),
            )
            if not ok:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(dlg, '提示', '该操作需要填写有效内容。')
                return
            self._log('已新增一个操作')
            self._update_event_list(force=True)
            self._sync_buttons()
            dlg.accept()

        add_btn.clicked.connect(_add)
        dlg.exec()

    def _remove_selected_operation(self):
        if self._recording or self._playing or not self.recorder:
            return
        index = self._selected_operation_index()
        if index is None:
            return
        ops = self.recorder.operations
        if not (0 <= index < len(ops)):
            return
        if self.recorder.remove_operation(ops[index]):
            self._log('已删除选中的操作')
        self._list_signature = None
        self._update_event_list(force=True)
        self._sync_buttons()

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)
