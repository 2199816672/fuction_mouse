#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Function Mouse - 多功能自动化工具
Fluent Design 风格 GUI
"""
import sys
import time
import logging
import threading

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QUrl
from PySide6.QtWidgets import (
    QApplication, QMessageBox, QPushButton, QSystemTrayIcon, QMenu,
)
from PySide6.QtGui import QIcon, QAction, QDesktopServices
from qfluentwidgets import FluentWindow, FluentIcon

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))

from core.clicker import MouseClicker, ClickState
from core.image_matcher import ImageMatcher, MatchState
from core.recorder import Recorder, RecordState
from core.keyboard_emulator import KeyboardEmulator, KeyboardState
from core.config import APP_VERSION, Config, RECORDS_DIR, resource_path
from core import updater

from gui.clicker_page import ClickerPage
from gui.matcher_page import MatcherPage
from gui.recorder_page import RecorderPage
from gui.keyboard_page import KeyboardPage
from gui.settings_page import SettingsPage
from gui.theme import Palette, button_stylesheet, setup_window_chrome
from gui.update_dialog import (
    UpdateDialog, DownloadDialog, UPGRADE, OPEN_PAGE, LATER,
)


class _LogEmitter(QObject):
    message = Signal(str)


class _MatcherBridge(QObject):
    matched = Signal(object, object)
    progress = Signal(int, int, int)
    stateChanged = Signal()
    ocrIssue = Signal(str)


class _UiBridge(QObject):
    """工作线程通过信号回到 GUI 线程，避免跨线程直接操作控件。"""
    refreshed = Signal()
    clickCount = Signal(int)
    hotkeyToggle = Signal(int)
    hotkeyStop = Signal()
    updateResult = Signal(str, str, str)
    # 应用内升级：发现新版 / 下载进度 / 下载结果都必须回到 GUI 线程
    updateFound = Signal(object, bool)
    # 末尾的 generation 用来丢弃「已取消但线程还没退出」的旧任务迟到信号，
    # 否则旧任务的失败结果会覆盖新一次下载的完成状态。
    updateProgress = Signal(int, int, int)
    updateFinished = Signal(bool, str, str, int)
    # 回放线程要驱动界面上的“正在回放”提示；必须经过信号回到 GUI 线程，
    # 直接在播放线程里 setText 会导致 Qt 控件跨线程访问（偶发崩溃 / 花屏）。
    playEvent = Signal(object)
    # keyboard 库的回调跑在它自己的监听线程里，必须经信号回到 GUI 线程
    # 才能读写 QSpinBox / QComboBox，否则属于跨线程访问 Qt 控件。
    hotkeyCall = Signal(object)


class LogHandler(logging.Handler):
    def __init__(self, emitter):
        super().__init__()
        self._emitter = emitter
        self._pages = []

    def add_page(self, page):
        self._pages.append(page)

    def emit(self, record):
        # 通过 Qt 信号切回 GUI 线程，避免工作线程直接操作控件
        self._emitter.message.emit(self.format(record))


class MainWindow(FluentWindow):
    _ICON_PATH = str(resource_path("assets/icons.png"))

    def __init__(self):
        super().__init__()
        self.config = Config()
        self.clicker = MouseClicker()
        self.matcher = ImageMatcher()
        self.recorder = Recorder()
        self.keyboard = KeyboardEmulator()
        self._matcher_bridge = _MatcherBridge(self)
        self._ui_bridge = _UiBridge(self)

        self._log_emitter = _LogEmitter(self)
        self._log_emitter.message.connect(self._append_log)
        self._log_handler = LogHandler(self._log_emitter)
        self._log_handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S"))
        self._start_time = None
        self._run_accum = 0.0
        self._last_click_count = 0
        # 防抖按功能分桶：0.6 秒内连续启动"连点器 + 识图"是合法操作，
        # 全局单时间戳会静默吞掉第二个快捷键。
        self._last_toggle_times = {}
        self._update_stop = threading.Event()
        self._update_thread = None
        self._is_quitting = False
        # “文本粘贴”模式会临时覆盖剪贴板，记录原始内容以便粘贴完成后还原。
        self._clipboard_restore = None
        self._paste_pending = False

        self.setWindowIcon(QIcon(self._ICON_PATH))

        self._build_pages()
        self._load_tool_settings()

        self._ui_bridge.refreshed.connect(self._refresh_ui)
        self._ui_bridge.clickCount.connect(self.clicker_page.set_clicks)
        self._ui_bridge.hotkeyToggle.connect(self._hotkey_toggle_by_idx)
        self._ui_bridge.hotkeyStop.connect(self._act_stop)
        self._ui_bridge.updateResult.connect(self._on_update_result)
        self._ui_bridge.updateFound.connect(self._on_update_found)
        self._ui_bridge.updateProgress.connect(self._on_update_progress)
        self._ui_bridge.updateFinished.connect(self._on_update_finished)
        self._ui_bridge.playEvent.connect(self.recorder_page.show_play_visualization)
        self._ui_bridge.hotkeyCall.connect(self._on_hotkey_call)
        self._upgrade_dialog = None       # 当前打开的升级对话框（含确认框）
        self._upgrade_cancel = None
        self._upgrade_info = None
        self._upgrade_busy = False        # 确认框 / 下载任一阶段都算忙，防止叠加
        self._upgrade_generation = 0     # 每次下载递增，隔离旧任务的迟到信号
        self._upgrade_worker = None
        self._pending_install_path = None

        # 录制器在“保存/加载/清空”时也要能输出日志；回放可视化回调必须
        # 一开始就装好，否则"只加载录像、从未录制过"时界面不会显示正在回放。
        self.recorder.set_callbacks(
            on_state=lambda s: self._ui_bridge.refreshed.emit(),
            on_event=lambda c: self._ui_bridge.refreshed.emit(),
            on_log=lambda m: logging.info(m),
            on_play_event=lambda evt: self._ui_bridge.playEvent.emit(evt),
        )

        self._setup_logging()
        self._setup_hotkeys()
        self._setup_tray()

        # 持有 QTimer 实例而不是递归 singleShot：退出时能显式停止，
        # 避免窗口销毁后定时器仍去访问正在析构的控件。
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._tick)
        self._tick()
        self._tick_timer.start()

        # 连点器页实时光标显示（250ms 刷新；页面不可见时跳过查询，不占资源）
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(250)
        self._cursor_timer.timeout.connect(self._update_live_cursor)
        self._cursor_timer.start()

        # 持有实例而不是静态 singleShot：退出时可以显式停止，避免退出窗口期
        # 又启动一次最多 10 秒的联网检查线程。
        self._auto_check_timer = QTimer(self)
        self._auto_check_timer.setSingleShot(True)
        self._auto_check_timer.timeout.connect(self._auto_check_update)
        self._auto_check_timer.start(2500)

        self.setWindowTitle(f"Function Mouse v{APP_VERSION}")
        self.resize(1200, 720)
        # 关闭 Mica、展开左侧导航，让窗口 chrome 与内容区保持同一套深色语言。
        setup_window_chrome(self)

    def _build_pages(self):
        self.clicker_page = ClickerPage()
        self.matcher_page = MatcherPage()
        self.recorder_page = RecorderPage()
        self.keyboard_page = KeyboardPage()
        self.settings_page = SettingsPage()

        # 录制页面直接持有 recorder，便于在事件列表里编辑操作
        self.recorder_page.recorder = self.recorder
        self.recorder_page._on_log = logging.info

        self.addSubInterface(self.clicker_page, FluentIcon.GAME, "连点器")
        self.addSubInterface(self.matcher_page, FluentIcon.SEARCH, "识图点击")
        self.addSubInterface(self.recorder_page, FluentIcon.CAMERA, "录制回放")
        self.addSubInterface(self.keyboard_page, FluentIcon.FONT, "键盘模拟")
        self.addSubInterface(self.settings_page, FluentIcon.SETTING, "设置")

        self._log_handler.add_page(self.clicker_page)
        self._log_handler.add_page(self.matcher_page)
        self._log_handler.add_page(self.recorder_page)
        self._log_handler.add_page(self.keyboard_page)
        self._log_handler.add_page(self.settings_page)

        self.clicker_page.startClicked.connect(self._act_toggle)
        self.clicker_page.jumpClicked.connect(self._jump_to_fixed_pos)
        self.clicker_page.stopClicked.connect(self._act_stop)
        self.clicker_page.clearCount.connect(self._clear_click_count)
        self.clicker_page.getCursorPos.connect(self._get_cursor_pos)

        self.matcher_page.startClicked.connect(self._act_toggle)
        # 识图页的暂停由 start_btn 兼任（startClicked 会走 _act_toggle），
        # pauseClicked 从未 emit，不再连接一个死信号。
        self.matcher_page.stopClicked.connect(self._act_stop)
        self.matcher_page.tasksChanged.connect(self._save_matcher_settings)
        self.matcher_page.settingsChanged.connect(self._save_matcher_settings)
        self._matcher_bridge.matched.connect(self._on_matcher_matched)
        self._matcher_bridge.progress.connect(self.matcher_page.set_progress)
        self._matcher_bridge.stateChanged.connect(self._refresh_ui)
        self._matcher_bridge.ocrIssue.connect(self._on_ocr_issue)

        self.recorder_page.startPlay.connect(self._act_toggle)
        self.recorder_page.pausePlay.connect(self._act_toggle)
        self.recorder_page.stopPlay.connect(self._rec_stop_play)
        self.recorder_page.startRecord.connect(self._rec_start)
        self.recorder_page.stopRecord.connect(self._rec_stop)
        self.recorder_page.saveRecord.connect(self._rec_save)
        self.recorder_page.loadRecord.connect(self._rec_load)
        self.recorder_page.clearRecord.connect(self._rec_clear)

        self.keyboard_page.startClicked.connect(self._act_toggle)
        self.keyboard_page.pauseClicked.connect(self._act_toggle)
        self.keyboard_page.stopClicked.connect(self._act_stop)
        self.keyboard_page.addKeys.connect(self._key_add)
        self.keyboard_page.clearKeys.connect(self._key_clear)

        self.settings_page.saveClicked.connect(self._save_settings)
        self.settings_page.resetClicked.connect(self._reset_settings)
        self.settings_page.checkUpdate.connect(self._check_update)
        self.settings_page.openAbout.connect(self._show_about)
        self.settings_page.ocrModelChanged.connect(self._save_ocr_settings)
        self.settings_page.set_version(APP_VERSION)
        self._load_settings()
        self._load_matcher_settings()

    def _get_current_page(self):
        idx = self.stackedWidget.currentIndex()
        pages = [self.clicker_page, self.matcher_page, self.recorder_page, self.keyboard_page, self.settings_page]
        if 0 <= idx < len(pages):
            return pages[idx]
        return self.clicker_page

    def _current_func(self):
        idx = self.stackedWidget.currentIndex()
        funcs = ["clicker", "matcher", "recorder", "keyboard", "settings"]
        return funcs[idx] if idx < len(funcs) else "clicker"

    # ─── 操作逻辑 ────────────────────────────────────
    def _act_toggle(self):
        now = time.time()
        func = self._current_func()
        if now - self._last_toggle_times.get(func, 0.0) < 0.6:
            return
        self._last_toggle_times[func] = now

        # 录制期间不允许启动其他模块，否则模拟产生的鼠标/键盘也会被录进文件
        if self.recorder.state == RecordState.RECORDING and func != "recorder":
            logging.warning("正在录制操作，请先停止录制再启动其他功能")
            return

        if func == "clicker":
            state = self.clicker.state
            if state == ClickState.RUNNING:
                self.clicker.pause()
                logging.info("连点器已暂停")
                self._refresh_ui()
                return
            elif state == ClickState.PAUSED:
                self.clicker.resume()
                logging.info("连点器已继续")
                self._refresh_ui()
                return

            type_map = {0: "left", 1: "right", 2: "middle"}
            ct = type_map.get(self.clicker_page.click_type.currentIndex(), "left")
            mode_map = {0: "single", 1: "double", 2: "hold"}
            cm = mode_map.get(self.clicker_page.click_mode.currentIndex(), "single")
            total = 0 if self.clicker_page.unlimited_check.isChecked() else self.clicker_page.total_spin.value()
            pos = "current" if self.clicker_page.pos_mode.currentIndex() == 0 else "fixed"
            fixed = (self.clicker_page.pos_x_spin.value(), self.clicker_page.pos_y_spin.value())
            self.clicker.configure(
                self.clicker_page.interval_spin.value(),
                total,
                self.clicker_page.random_spin.value(),
                ct,
                click_mode=cm,
                pos_mode=pos,
                fixed_pos=fixed,
            )
            self.clicker.set_callbacks(
                on_count=lambda c: self._ui_bridge.clickCount.emit(c),
                on_state=lambda s: self._ui_bridge.refreshed.emit(),
            )
            self._save_tool_settings()
            self.clicker.start()
            logging.info(f"连点器启动 | {ct}键 | {cm} | {pos} | {self.clicker_page.interval_spin.value()}ms")

        elif func == "matcher":
            state = self.matcher.state
            if state == MatchState.RUNNING:
                self.matcher.pause()
                self._refresh_ui()
                return
            elif state == MatchState.PAUSED:
                self.matcher.resume()
                self._refresh_ui()
                return

            tasks = self.matcher_page.get_tasks()
            if not any(t.get("enabled", True) for t in tasks):
                logging.warning("请先添加并启用识别任务")
                return

            hwnd = self.matcher_page.ensure_window_valid()
            if not hwnd:
                logging.warning("请先选择要识别的目标窗口（窗口可能已关闭）")
                return
            if not self.matcher.configure(
                tasks=tasks,
                interval_ms=self.matcher_page.get_interval(),
                loops=self.matcher_page.get_loops(),
                hwnd=hwnd,
                capture_method=self.matcher_page.get_capture_method(),
                click_method=self.matcher_page.get_click_method(),
                ocr_model=getattr(self.config.data, "ocr_model", "auto"),
                ocr_det_path=getattr(self.config.data, "ocr_det_path", ""),
                ocr_rec_path=getattr(self.config.data, "ocr_rec_path", ""),
            ):
                logging.warning("目标窗口不可用，请刷新窗口列表后重新选择")
                return
            loops = self.matcher_page.get_loops()
            self.matcher_page.reset_task_counts()
            self.matcher_page.set_progress(0, loops, 0)
            self.matcher.set_callbacks(
                on_match=lambda task, pos: self._matcher_bridge.matched.emit(task, pos),
                on_state=lambda s: self._matcher_bridge.stateChanged.emit(),
                on_log=lambda m: logging.info(m),
                on_progress=lambda cur, total, matches:
                self._matcher_bridge.progress.emit(cur, total, matches),
                on_need_model=lambda m: self._matcher_bridge.ocrIssue.emit(m),
            )
            self._flush_matcher_settings()
            self.matcher.start()

        elif func == "recorder":
            if self.recorder.state == RecordState.RECORDING:
                # 录制中按快捷键应结束录制，而不是立刻回放
                self.recorder.stop_record()
                self._refresh_ui()
                return
            if self.recorder.state in (RecordState.PLAYING, RecordState.PAUSED):
                # pause() 在播放中表示暂停、暂停中表示继续
                self.recorder.pause()
                self._refresh_ui()
                return

            if self.recorder.operation_count == 0:
                logging.warning("请先录制操作")
                return
            # 回放次数为 0 时表示无限循环
            play_times = self.recorder_page.repeat_spin.value()
            spd = self.recorder_page.speed_spin.value() / 100.0
            self._save_tool_settings()
            self.recorder.start_play(play_times, spd)

        elif func == "keyboard":
            state = self.keyboard.state
            if state == KeyboardState.RUNNING:
                self.keyboard.pause()
                logging.info("键盘模拟已暂停")
                self._refresh_ui()
                return
            elif state == KeyboardState.PAUSED:
                self.keyboard.resume()
                logging.info("键盘模拟已继续")
                self._refresh_ui()
                return

            interval = self.keyboard_page.interval_spin.value()
            mode_idx = self.keyboard_page.input_mode.currentIndex()
            text = self.keyboard_page.input_edit.text()
            sequence = []

            if mode_idx == 0:          # 直接输入
                if text:
                    sequence = self.keyboard.make_text_sequence(text, interval)
                else:
                    sequence = list(self.keyboard._sequence)
            elif mode_idx == 1:        # 按键序列
                sequence = list(self.keyboard._sequence)
            elif mode_idx == 2:        # 文本粘贴
                if text:
                    # 先备份用户原有剪贴板（含图片 / 富文本等），粘贴完成后还原，
                    # 避免覆盖用户正在使用的剪贴板内容。
                    clipboard = QApplication.clipboard()
                    if not self._paste_pending:
                        self._clipboard_restore = clipboard.mimeData()
                    clipboard.setText(text)
                    self._paste_pending = True
                    sequence = [
                        {"key": "ctrl", "action": "down", "duration": 50},
                        {"key": "v", "action": "press", "duration": 50},
                        {"key": "ctrl", "action": "up", "duration": 50},
                    ]
                else:
                    sequence = list(self.keyboard._sequence)

            if not sequence:
                logging.warning("请输入内容或先添加快捷键")
                self._refresh_ui()
                return

            self.keyboard.configure(
                sequence=sequence,
                repeat=self.keyboard_page.repeat_spin.value(),
                interval_ms=interval,
                transient=True,
            )
            self.keyboard.set_callbacks(
                on_state=lambda s: self._ui_bridge.refreshed.emit(),
                on_log=lambda m: logging.info(m),
            )
            self._save_tool_settings()
            self.keyboard.start()

        self._refresh_ui()

    def _act_stop(self):
        for mod in [self.clicker, self.matcher, self.recorder, self.keyboard]:
            mod.stop()
        self._refresh_ui()

    def _clear_click_count(self):
        self.clicker._click_count = 0
        self.clicker_page.set_clicks(0)
        logging.info("计数已清空")

    # ─── 录制 ────────────────────────────────────────
    def _confirm_action(self, title, content, yes_text="确定"):
        """清空录像等不可撤销操作的统一确认框。"""
        from qfluentwidgets import MessageBox
        box = MessageBox(title, content, self)
        box.yesButton.setText(yes_text)
        box.cancelButton.setText("取消")
        return box.exec() == 1

    def _rec_start(self):
        # 其他模块正在模拟鼠标/键盘时开始录制，会把自动操作也录进文件。
        if (
            self.clicker.state != ClickState.IDLE
            or self.matcher.state != MatchState.IDLE
            or self.keyboard.state != KeyboardState.IDLE
        ):
            logging.warning("其他功能正在运行，请先停止后再开始录制")
            self._refresh_ui()
            return
        # start_record() 会 clear() 掉内存里的全部事件；加载过录像或刚录完
        # 还没保存时再点一次「开始录制」必须先确认，否则数据不可恢复。
        if self.recorder.operation_count > 0 and not self._confirm_action(
                "开始新录制",
                f"当前已有 {self.recorder.operation_count} 个操作。\n"
                "开始新录制会清空它们且无法撤销，如需保留请先「保存录制」。",
                "清空并开始"):
            self._refresh_ui()
            return
        self.recorder.set_callbacks(
            on_state=lambda s: self._ui_bridge.refreshed.emit(),
            on_event=lambda c: self._ui_bridge.refreshed.emit(),
            on_log=lambda m: logging.info(m),
            # 回放线程 -> GUI 线程（不要在播放线程里直接操作 QLabel）
            on_play_event=lambda evt: self._ui_bridge.playEvent.emit(evt),
        )
        mode_map = {0: "both", 1: "mouse", 2: "keyboard"}
        mode = mode_map.get(self.recorder_page.record_mode.currentIndex(), "both")
        self._save_tool_settings()
        self.recorder.start_record(mode, overwrite=True)
        self._refresh_ui()

    def _rec_stop(self):
        self.recorder.stop_record()
        self._refresh_ui()

    def _rec_stop_play(self):
        # 只停止回放：之前复用“全部停止”会连带把正在运行的连点器 / 识别 / 键盘任务一起停掉
        self.recorder.stop_play()
        self._refresh_ui()

    def _rec_save(self):
        from PySide6.QtWidgets import QFileDialog
        # 空录像不能覆盖用户选中的已有文件（文件对话框只提示覆盖，不会拦空数据）
        if self.recorder.operation_count == 0:
            logging.warning("当前没有录制内容，已取消保存")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存录制", str(RECORDS_DIR), "JSON (*.json)")
        if path:
            if not path.lower().endswith(".json"):
                path += ".json"
            self.recorder.save(path)

    def _rec_load(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "加载录制", str(RECORDS_DIR), "JSON (*.json)")
        if path:
            self.recorder.load(path)
            self._refresh_ui()

    def _rec_clear(self):
        if self.recorder.operation_count > 0 and not self._confirm_action(
                "清空录制",
                f"将清空当前 {self.recorder.operation_count} 个操作，且无法撤销。",
                "清空"):
            return
        self.recorder.clear()
        self._refresh_ui()

    # ─── 鼠标坐标 ────────────────────────────────────
    def _get_cursor_pos(self):
        from core.clicker import MouseClicker
        x, y = MouseClicker.get_cursor_pos()
        self.clicker_page.set_cursor_pos(x, y)
        logging.info(f"获取光标坐标: ({x}, {y})")

    def _capture_cursor_pos(self):
        """快捷键捕获当前光标坐标到连点器固定位置，全程不用移动鼠标。"""
        from core.clicker import MouseClicker
        x, y = MouseClicker.get_cursor_pos()
        self.clicker_page.capture_pos(x, y)
        logging.info(f"快捷键捕获光标坐标: ({x}, {y})")

    def _jump_to_fixed_pos(self):
        """快捷键把光标跳转到固定位置输入框的坐标，便于确认位置是否正确。"""
        from core.clicker import MouseClicker
        x, y = self.clicker_page.get_fixed_pos()
        if MouseClicker.move_cursor(x, y):
            logging.info(f"光标已跳转到固定位置: ({x}, {y})")
        else:
            logging.warning(f"光标跳转失败: ({x}, {y})")

    def _update_live_cursor(self):
        """连点器页可见时实时刷新光标位置显示（页面不可见时不查询）。"""
        if not self.clicker_page.isVisible():
            return
        x, y = MouseClicker.get_cursor_pos()
        self.clicker_page.set_live_cursor_pos(x, y)

    # ─── 识图任务 ────────────────────────────────────
    def _load_matcher_settings(self):
        cfg = self.config.data
        tasks = getattr(cfg, "match_tasks", None)
        try:
            # 保留配置里的命中数：之前启动时一律清零，重启后统计永远回到 0
            self.matcher_page.set_tasks(tasks or [], keep_counts=True)
        except Exception as e:
            logging.warning(f"加载识图任务失败: {e}")
        self.matcher_page.set_interval(getattr(cfg, "match_interval_ms", 500))
        self.matcher_page.set_loops(getattr(cfg, "match_loops", 0))
        self.matcher_page.set_capture_method(getattr(cfg, "match_capture_method", "auto"))
        self.matcher_page.set_click_method(getattr(cfg, "match_click_method", "background"))
        try:
            self.matcher_page.refresh_windows()
            self.matcher_page.set_window_by_title(
                getattr(cfg, "match_window_title", ""),
                getattr(cfg, "match_window_class", ""),
            )
        except Exception as e:
            logging.warning(f"恢复识图窗口失败: {e}")

    def _save_matcher_settings(self):
        """把识图任务写回配置。

        「启用/禁用」勾选、导入方案、编辑任务都会触发这里，连续勾选多个任务
        时没必要每次都重写一遍完整配置文件，用单次定时器合并写入。
        """
        if getattr(self, "_matcher_save_timer", None) is None:
            self._matcher_save_timer = QTimer(self)
            self._matcher_save_timer.setSingleShot(True)
            self._matcher_save_timer.timeout.connect(self._flush_matcher_settings)
        self._matcher_save_timer.start(400)

    def _flush_matcher_settings(self):
        try:
            self.config.update(
                match_tasks=self.matcher_page.get_tasks(),
                match_interval_ms=self.matcher_page.get_interval(),
                match_loops=self.matcher_page.get_loops(),
                match_window_title=self.matcher_page.get_window_title(),
                match_window_class=self.matcher_page.get_window_class(),
                match_capture_method=self.matcher_page.get_capture_method(),
                match_click_method=self.matcher_page.get_click_method(),
            )
        except Exception as e:
            logging.warning(f"保存识图任务失败: {e}")

    # ─── 键盘 ────────────────────────────────────────
    def _key_add(self, text):
        import re
        tokens = [t for t in re.split(r"[\s,，]+", text.strip()) if t]
        if not tokens:
            return
        for token in tokens:
            if "+" in token:
                keys = [k for k in token.split("+") if k.strip()]
                self.keyboard.add_combo(keys)
            else:
                self.keyboard.add_key(token)
        parts = []
        for item in self.keyboard._sequence:
            key = item["key"]
            action = item.get("action", "press")
            if action == "down":
                parts.append(f"{key}↓")
            elif action == "up":
                parts.append(f"↑{key}")
            else:
                parts.append(key)
        self.keyboard_page.set_sequence(" → ".join(parts))
        self.keyboard_page.key_input.clear()

    def _key_clear(self):
        self.keyboard.clear_sequence()
        self.keyboard_page.set_sequence("")

    # ─── 设置 ────────────────────────────────────────
    def _load_tool_settings(self):
        """恢复连点器 / 录制 / 键盘页面的上次设置。"""
        cfg = self.config.data
        page = self.clicker_page
        try:
            page.interval_spin.setValue(max(1, int(cfg.click_interval_ms)))
            page.random_spin.setValue(max(0, int(cfg.click_random_ms)))
            total = max(0, int(cfg.click_total))
            if total > 0:
                page.unlimited_check.setChecked(False)
                page.total_spin.setValue(total)
            else:
                page.unlimited_check.setChecked(True)
            page.click_type.setCurrentIndex(
                {"left": 0, "right": 1, "middle": 2}.get(cfg.click_button, 0)
            )
            page.click_mode.setCurrentIndex(
                {"single": 0, "double": 1, "hold": 2}.get(
                    getattr(cfg, "click_mode", "single"), 0
                )
            )
            fixed = getattr(cfg, "click_pos_mode", "current") == "fixed"
            page.pos_mode.setCurrentIndex(1 if fixed else 0)
            page.pos_x_spin.setValue(int(getattr(cfg, "click_pos_x", 0)))
            page.pos_y_spin.setValue(int(getattr(cfg, "click_pos_y", 0)))
            page._on_pos_mode_changed(page.pos_mode.currentIndex())
        except (TypeError, ValueError):
            pass

        recorder = self.recorder_page
        try:
            repeat_value = int(cfg.play_repeat)
        except (TypeError, ValueError):
            repeat_value = 1
        recorder.repeat_spin.setValue(
            max(recorder.repeat_spin.minimum(),
                min(recorder.repeat_spin.maximum(), repeat_value))
        )
        recorder.speed_spin.setValue(
            max(recorder.speed_spin.minimum(),
                min(recorder.speed_spin.maximum(), int(round(cfg.play_speed * 100))))
        )
        recorder.record_mode.setCurrentIndex(
            {"both": 0, "mouse": 1, "keyboard": 2}.get(
                getattr(cfg, "record_mode", "both"), 0
            )
        )

        keyboard = self.keyboard_page
        keyboard.interval_spin.setValue(max(10, int(cfg.key_interval_ms)))
        keyboard.repeat_spin.setValue(max(1, int(cfg.key_repeat)))
        try:
            mode_index = int(getattr(cfg, "key_input_mode", 0))
        except (TypeError, ValueError):
            mode_index = 0
        keyboard.input_mode.setCurrentIndex(
            min(max(0, mode_index), keyboard.input_mode.count() - 1)
        )
        keyboard.input_edit.setText(str(getattr(cfg, "key_text", "") or ""))

    def _save_tool_settings(self):
        page = self.clicker_page
        cfg = self.config
        total = 0 if page.unlimited_check.isChecked() else page.total_spin.value()
        try:
            cfg.update(
                click_interval_ms=page.interval_spin.value(),
                click_total=total,
                click_random_ms=page.random_spin.value(),
                click_button=["left", "right", "middle"][page.click_type.currentIndex()],
                click_mode=["single", "double", "hold"][page.click_mode.currentIndex()],
                click_pos_mode="fixed" if page.pos_mode.currentIndex() == 1 else "current",
                click_pos_x=page.pos_x_spin.value(),
                click_pos_y=page.pos_y_spin.value(),
                play_repeat=self.recorder_page.repeat_spin.value(),
                play_speed=self.recorder_page.speed_spin.value() / 100.0,
                record_mode=["both", "mouse", "keyboard"][
                    self.recorder_page.record_mode.currentIndex()
                ],
                key_interval_ms=self.keyboard_page.interval_spin.value(),
                key_repeat=self.keyboard_page.repeat_spin.value(),
                key_input_mode=self.keyboard_page.input_mode.currentIndex(),
                key_text=self.keyboard_page.input_edit.text(),
            )
        except (TypeError, ValueError):
            pass

    def _load_settings(self):
        from core.config import asdict
        from gui.settings_page import get_autostart
        cfg_dict = asdict(self.config.data)
        cfg_dict["auto_start_boot"] = get_autostart()
        self.settings_page.load_config(cfg_dict)
        self._apply_log_limit(cfg_dict.get("log_max_lines", 500))

    def _save_ocr_settings(self):
        """模型选择/下载/导入后立即持久化，下一步启动识图就生效。"""
        try:
            cfg = self.settings_page.get_config()
            self.config.update(
                ocr_model=cfg.get("ocr_model", "auto"),
                ocr_det_path=cfg.get("ocr_det_path", ""),
                ocr_rec_path=cfg.get("ocr_rec_path", ""),
            )
        except Exception as e:
            logging.warning(f"保存 OCR 模型设置失败: {e}")

    def _save_settings(self):
        from gui.settings_page import set_autostart
        from qfluentwidgets import InfoBar

        # 快捷键冲突时不允许保存：否则一个按键会同时触发多个功能
        conflicts = self.settings_page.hotkey_conflicts()
        if conflicts:
            detail = "；".join(
                f"{'、'.join(names)} 都用了 {val}" for val, names in conflicts.items()
            )
            InfoBar.warning(
                title="快捷键冲突",
                content=f"{detail}，请修改快捷键后再保存",
                parent=self,
            )
            logging.warning(f"保存被阻止，快捷键冲突: {detail}")
            return

        new_cfg = self.settings_page.get_config()
        autostart = new_cfg.pop("auto_start_boot", False)
        autostart_ok = set_autostart(autostart)
        if not autostart_ok:
            logging.warning("开机自启动设置写入注册表失败（可能被安全软件拦截）")
        # 同一次写入带上开机自启值，避免 config.json 与内存状态长期不一致
        new_cfg["auto_start_boot"] = autostart
        self.config.update(**new_cfg)
        self._save_tool_settings()
        self._apply_settings()
        if autostart_ok:
            InfoBar.success(title="保存成功", content="设置已保存", parent=self)
        else:
            InfoBar.warning(
                title="部分设置未生效",
                content="开机自启动写入注册表失败（可能被安全软件拦截），其余设置已保存",
                parent=self,
            )
        logging.info("设置已保存")

    def _reset_settings(self):
        from core.config import AppConfig
        from core.config import asdict
        from gui.settings_page import set_autostart
        default = AppConfig()
        set_autostart(False)
        cfg_dict = asdict(default)
        cfg_dict["auto_start_boot"] = False
        self.settings_page.load_config(cfg_dict)
        self.config.update(**asdict(default))
        self.config.data.auto_start_boot = False
        self._load_matcher_settings()
        self._load_tool_settings()
        self._apply_settings()
        from qfluentwidgets import InfoBar
        InfoBar.info(title="已恢复默认", content="所有设置已恢复为默认值", parent=self)
        logging.info("设置已恢复默认")

    def _apply_settings(self):
        cfg = self.config.data
        if hasattr(self, "_tray") and self._tray is not None:
            self._tray.setVisible(cfg.close_to_tray)
        self._apply_log_limit(cfg.log_max_lines)
        try:
            import keyboard as kb
            kb.unhook_all()
        except Exception:
            pass
        for listener in getattr(self, "_mouse_listeners", []):
            try:
                listener.stop()
            except Exception:
                pass
        if hasattr(self, "_mouse_listeners"):
            self._mouse_listeners.clear()
        self._setup_hotkeys()

    def _apply_log_limit(self, lines):
        try:
            limit = max(50, int(lines))
        except (TypeError, ValueError):
            limit = 500
        for page in (
            self.clicker_page, self.matcher_page, self.recorder_page,
            self.keyboard_page, self.settings_page,
        ):
            log_text = getattr(page, "log_text", None)
            if log_text is not None:
                log_text.document().setMaximumBlockCount(limit)

    def _auto_check_update(self):
        if getattr(self, "_is_quitting", False):
            return
        if getattr(self.config.data, "auto_check_update", True):
            # 自动检查只在"确实有新版本"时提示，且用可点击的提示条，不打断启动
            self._check_update(silent=True)

    @staticmethod
    def _version_tuple(version):
        # 保留给回归测试与旧调用，实际比较统一走 core.updater
        return updater.version_tuple(version)

    def _emit_if_alive(self, signal, *args):
        """工作线程发射信号前确认窗口仍存活，避免退出后操作已销毁对象。"""
        if self._update_stop.is_set():
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def _check_update(self, silent=False):
        if getattr(self, "_is_quitting", False):
            return
        # 自动检查的提示条 15 秒后会消失；设置页按钮会保留「发现新版」状态，
        # 再点它直接重新打开升级确认框，不必重新联网查询一次。
        if not silent and self._upgrade_info and self.settings_page.has_update_hint():
            self._prompt_upgrade(self._upgrade_info)
            return
        thread = getattr(self, "_update_thread", None)
        if thread is not None and thread.is_alive():
            return  # 重复点击时不要叠加多个请求 / 提示条
        bridge = self._ui_bridge

        def _do_check():
            try:
                info = updater.fetch_latest_release()
            except Exception as exc:
                logging.info(f"检查更新失败: {exc}")
                if not silent:
                    self._emit_if_alive(
                        bridge.updateResult, "warning", "检查更新失败", str(exc),
                    )
                return
            if not updater.is_newer(info.version, APP_VERSION):
                if not silent:
                    self._emit_if_alive(
                        bridge.updateResult, "success", "检查更新",
                        f"当前版本 v{APP_VERSION}，已是最新。",
                    )
                return
            self._emit_if_alive(bridge.updateFound, info, silent)

        self._update_thread = threading.Thread(target=_do_check, daemon=True)
        self._update_thread.start()

    def _on_update_result(self, level, title, message):
        from qfluentwidgets import InfoBar
        duration = 8000 if level == "warning" else 4000
        if level == "warning":
            InfoBar.warning(title=title, content=message, duration=duration, parent=self)
        elif level == "success":
            InfoBar.success(title=title, content=message, duration=duration, parent=self)
        else:
            InfoBar.info(title=title, content=message, duration=duration, parent=self)

    # ── 应用内一键升级 ────────────────────────────────────────────────

    def _on_update_found(self, info, silent=False):
        """发现新版本：自动检查给可点击提示条，手动检查直接弹升级对话框。"""
        if getattr(self, "_is_quitting", False) or self._upgrade_busy:
            return
        self._upgrade_info = info
        # 提示条会消失，设置页留一个持久入口，避免用户错过 15 秒窗口后没处点。
        try:
            self.settings_page.set_update_hint(info.version)
        except Exception as exc:
            logging.warning(f"无法标记新版本入口: {exc}")
        if silent:
            from qfluentwidgets import InfoBar
            bar = InfoBar.warning(
                title=f"发现新版本 v{info.version}",
                content="点击右侧按钮即可下载并一键升级，也可到设置页点「发现新版」。",
                duration=15000, parent=self,
            )
            btn = QPushButton("立即升级")
            btn.setStyleSheet(button_stylesheet("accent"))
            # accent 样式是 9px 上下 padding + 14px 字，28px 会裁掉文字
            btn.setFixedHeight(34)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: self._on_update_found(info, False))
            bar.addWidget(btn)
            return
        self._prompt_upgrade(info)

    def _prompt_upgrade(self, info):
        if self._upgrade_busy:
            return
        self._upgrade_busy = True
        dlg = UpdateDialog(info, APP_VERSION, self)
        self._upgrade_dialog = dlg
        try:
            code = dlg.exec()
        finally:
            # 确认框也必须登记：退出时才能 close 掉它让嵌套事件循环返回
            self._upgrade_dialog = None
            self._upgrade_busy = False
        if code == OPEN_PAGE or (code == UPGRADE and not info.has_installer):
            self.settings_page.clear_update_hint()
            QDesktopServices.openUrl(QUrl(info.page_url or updater.RELEASES_URL))
        elif code == UPGRADE:
            self.settings_page.clear_update_hint()
            self._start_upgrade(info)
        elif code == LATER:
            # 用户已知晓，按钮恢复「检查更新」，下次点击会重新联网查询
            self.settings_page.clear_update_hint()

    def _start_upgrade(self, info):
        if not info.has_installer:
            QDesktopServices.openUrl(QUrl(info.page_url or updater.RELEASES_URL))
            return
        if self._upgrade_busy:
            return
        self._upgrade_busy = True
        self._upgrade_generation += 1
        generation = self._upgrade_generation
        cancel = threading.Event()
        dialog = DownloadDialog(info, cancel, self)
        self._upgrade_cancel = cancel
        self._upgrade_dialog = dialog
        bridge = self._ui_bridge

        def _worker():
            try:
                dest = updater.safe_download_path(info)
                # 上次下载过且校验值没变就直接复用，避免重复下载 100+ MB；
                # 发布方没给校验值时至少比对大小，半截文件不能复用。
                if dest.is_file():
                    if info.sha256 and updater.verify_download(dest, info.sha256) is True:
                        self._emit_if_alive(
                            bridge.updateFinished, True, "verified", str(dest), generation)
                        return
                    if not info.sha256 and info.setup_size > 0 \
                            and dest.stat().st_size == info.setup_size:
                        self._emit_if_alive(
                            bridge.updateFinished, True, "no-checksum", str(dest), generation)
                        return
                updater.download_file(
                    updater.installer_url(info), dest,
                    progress_cb=lambda done, total: self._emit_if_alive(
                        bridge.updateProgress, done, total, generation),
                    cancel=cancel,
                    headers=updater.download_headers(),
                    expected_size=info.setup_size,
                    expected_sha256=info.sha256,
                )
                if cancel.is_set():
                    raise updater.UpdateCancelled()
                self._emit_if_alive(
                    bridge.updateFinished, True,
                    "verified" if info.sha256 else "no-checksum",
                    str(dest), generation)
            except updater.UpdateCancelled:
                self._emit_if_alive(
                    bridge.updateFinished, False, "已取消下载", "", generation)
            except Exception as exc:
                logging.warning(f"下载更新失败: {exc}")
                self._emit_if_alive(
                    bridge.updateFinished, False, f"下载失败：{exc}", "", generation)

        worker = threading.Thread(target=_worker, daemon=True)
        self._upgrade_worker = worker
        worker.start()
        code = 0
        try:
            code = dialog.exec()
        finally:
            # 取消后线程可能还阻塞在 socket 读上。等一小段时间再放开 busy，
            # 配合唯一 .part 文件名和 generation，旧线程既不会写坏新包，
            # 它的迟到结果也不会覆盖新一次下载的对话框状态。
            if code != UPGRADE or dialog.installer_path is None:
                cancel.set()
            try:
                worker.join(2)
            except RuntimeError:
                pass
            self._upgrade_dialog = None
            self._upgrade_cancel = None
            self._upgrade_worker = None
            self._upgrade_busy = False
        if code == UPGRADE and dialog.installer_path is not None:
            self._queue_install(dialog.installer_path)

    def _on_update_progress(self, done, total, generation):
        if generation != self._upgrade_generation:
            return
        dlg = self._upgrade_dialog
        if dlg is not None and dlg.isVisible():
            dlg.set_progress(done, total)

    def _on_update_finished(self, ok, message, path, generation):
        if generation != self._upgrade_generation:
            return
        dlg = self._upgrade_dialog
        if dlg is None or not dlg.isVisible():
            return
        if ok:
            dlg.set_done(path, True if message == "verified" else None)
        else:
            dlg.show_error(message)

    def _queue_install(self, path):
        # 不能在 GUI 还在运行时启动 setup：CloseApplications 会和旧进程抢文件。
        # 登记推迟到 _quit() 确认事件循环即将退出时，main.py 在 app.exec()
        # 返回后才真正拉起安装包。
        self._pending_install_path = str(path)
        logging.info(f"准备升级，安装包: {path}")
        self._quit()

    def _show_about(self):
        from qfluentwidgets import MessageBox
        box = MessageBox(
            "关于 Function Mouse",
            f"Function Mouse v{APP_VERSION}\n\n"
            "多功能鼠标自动化工具\n"
            "支持连点器、识图点击、录制回放、键盘模拟\n\n"
            "技术栈：Python + PySide6 + qfluentwidgets\n"
            "GitHub：2199816672/fuction_mouse",
            self,
        )
        box.yesButton.setText("确定")
        box.cancelButton.hide()
        box.exec()

    # ─── UI 刷新 ─────────────────────────────────────
    def _refresh_ui(self):
        # “文本粘贴”完成后，把用户原来的剪贴板内容还原回来。
        # _refresh_ui 由工作线程经信号切回 GUI 线程后调用，这里操作剪贴板是安全的。
        if self._paste_pending and self.keyboard.state == KeyboardState.IDLE:
            self._paste_pending = False
            if self._clipboard_restore is not None:
                QApplication.clipboard().setMimeData(self._clipboard_restore)
                self._clipboard_restore = None

        clicker_running = self.clicker.state == ClickState.RUNNING
        clicker_paused = self.clicker.state == ClickState.PAUSED
        is_recording = self.recorder.state == RecordState.RECORDING

        status_specs = [
            (self.clicker_page,
             self.clicker.state == ClickState.RUNNING,
             self.clicker.state == ClickState.PAUSED, False),
            (self.matcher_page,
             self.matcher.state == MatchState.RUNNING,
             self.matcher.state == MatchState.PAUSED, False),
            (self.recorder_page,
             self.recorder.state == RecordState.PLAYING,
             self.recorder.state == RecordState.PAUSED, is_recording),
            (self.keyboard_page,
             self.keyboard.state == KeyboardState.RUNNING,
             self.keyboard.state == KeyboardState.PAUSED, False),
        ]
        for page, running, paused, recording in status_specs:
            if recording:
                page.set_status("录制中...", Palette.RUNNING)
            elif running:
                page.set_status("运行中", Palette.RUNNING)
            elif paused:
                page.set_status("已暂停", Palette.PAUSED)
            else:
                page.set_status("就绪", Palette.STOPPED)

        if clicker_running:
            self.clicker_page.start_btn.setText("  ⏸  暂停")
            self.clicker_page.start_btn.setStyleSheet(button_stylesheet("warning"))
            self.clicker_page.stop_btn.setEnabled(True)
        elif clicker_paused:
            self.clicker_page.start_btn.setText("  ▶  继续")
            self.clicker_page.start_btn.setStyleSheet(button_stylesheet("accent"))
            self.clicker_page.stop_btn.setEnabled(True)
        else:
            self.clicker_page.start_btn.setText("  ▶  开始")
            self.clicker_page.start_btn.setStyleSheet(button_stylesheet("success"))
            self.clicker_page.stop_btn.setEnabled(False)
        self.clicker_page.start_btn.style().unpolish(self.clicker_page.start_btn)
        self.clicker_page.start_btn.style().polish(self.clicker_page.start_btn)

        matcher_running = self.matcher.state == MatchState.RUNNING
        matcher_paused = self.matcher.state == MatchState.PAUSED
        self.matcher_page.set_running(matcher_running or matcher_paused, matcher_paused)
        kb_running = self.keyboard.state == KeyboardState.RUNNING
        kb_paused = self.keyboard.state == KeyboardState.PAUSED
        self.keyboard_page.set_running(kb_running or kb_paused, kb_paused)

        self.clicker_page.set_clicks(self.clicker.click_count)
        self.matcher_page.set_matches(self.matcher.match_count)
        self.keyboard_page.set_keys(self.keyboard.key_count)
        self.keyboard_page.set_repeats(self.keyboard.repeat_count)
        self.keyboard_page.set_errors(self.keyboard.error_count)
        self.recorder_page.set_events(self.recorder.operation_count)
        self.recorder_page.set_replays(self.recorder.play_count)
        self.recorder_page.set_duration(self._format_duration(self.recorder.duration))

        self.recorder_page.set_recording(is_recording)
        rec_playing = self.recorder.state == RecordState.PLAYING
        rec_paused = self.recorder.state == RecordState.PAUSED
        self.recorder_page.set_playing(rec_playing or rec_paused, rec_paused)

        if is_recording:
            self.recorder_page.set_rec_status(f"● 录制中... {self.recorder.operation_count} 个事件", Palette.RUNNING)
        else:
            n = self.recorder.operation_count
            self.recorder_page.set_rec_status(f"● {n} 个事件已录制" if n else "● 未录制",
                                               Palette.RUNNING if n else Palette.STOPPED)

    # ─── 定时器 ──────────────────────────────────────
    def _tick(self):
        running_states = (
            (self.clicker, (ClickState.RUNNING,)),
            (self.matcher, (MatchState.RUNNING,)),
            (self.recorder, (RecordState.PLAYING, RecordState.RECORDING)),
            (self.keyboard, (KeyboardState.RUNNING,)),
        )
        paused_states = (
            (self.clicker, (ClickState.PAUSED,)),
            (self.matcher, (MatchState.PAUSED,)),
            (self.recorder, (RecordState.PAUSED,)),
            (self.keyboard, (KeyboardState.PAUSED,)),
        )
        any_running = any(m.state in states for m, states in running_states)
        any_paused = any(m.state in states for m, states in paused_states)

        if any_running:
            if self._start_time is None:
                # 从暂停恢复时接着累计，而不是把计时清零。
                self._start_time = time.time()
                self._last_click_count = self.clicker.click_count
            e = int(self._run_accum + time.time() - self._start_time)
            t = f"{e//3600:02d}:{(e%3600)//60:02d}:{e%60:02d}"
            self.clicker_page.set_time(t)
            if self.clicker.state == ClickState.RUNNING:
                cps = self.clicker.click_count - self._last_click_count
            else:
                cps = 0
            self.clicker_page.set_cps(float(cps))
            self._last_click_count = self.clicker.click_count
        elif any_paused:
            # 暂停时冻结计时，避免只运行连点器时时间被重置为 00:00:00。
            if self._start_time is not None:
                self._run_accum += time.time() - self._start_time
                self._start_time = None
            e = int(self._run_accum)
            self.clicker_page.set_time(
                f"{e//3600:02d}:{(e%3600)//60:02d}:{e%60:02d}"
            )
            self.clicker_page.set_cps(0.0)
            self._last_click_count = self.clicker.click_count
        else:
            self._start_time = None
            self._run_accum = 0.0
            self._last_click_count = 0
            self.clicker_page.set_cps(0.0)
        self.recorder_page.set_events(self.recorder.operation_count)
        self.recorder_page.set_replays(self.recorder.play_count)
        self.recorder_page.set_duration(self._format_duration(self.recorder.duration))
        self.keyboard_page.set_keys(self.keyboard.key_count)
        self.keyboard_page.set_repeats(self.keyboard.repeat_count)
        self.keyboard_page.set_errors(self.keyboard.error_count)
        self.matcher_page.refresh_window_state()

    @staticmethod
    def _format_duration(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    # ─── 快捷键 ──────────────────────────────────────
    def _setup_hotkeys(self):
        self._hotkey_registered = False
        if not hasattr(self, "_mouse_listeners"):
            self._mouse_listeners = []
        cfg = self.config.data

        # 统一注册计划：(配置键, 触发动作)。动作:
        # ("toggle", 页面索引) / ("stop",) / ("call", 函数)
        page_map = {
            "hk_clicker": 0,
            "hk_matcher": 1,
            "hk_recorder": 2,
            "hk_keyboard": 3,
        }
        plan = [
            (cfg_key, ("toggle", idx)) for cfg_key, idx in page_map.items()
        ]
        plan.append(("hk_stop", ("stop",)))
        plan.append(("hk_capture_pos", ("call", self._capture_cursor_pos)))
        plan.append(("hk_jump_pos", ("call", self._jump_to_fixed_pos)))

        def _make_handler(action):
            """工厂函数避免 lambda 闭包捕获循环变量。

            所有分支都只发信号，绝不在 keyboard 的监听线程里直接调用
            会读写 Qt 控件的函数（F9 捕获坐标 / F11 跳转位置原本就漏了这层）。
            """
            if action[0] == "toggle":
                return lambda idx=action[1]: self._ui_bridge.hotkeyToggle.emit(idx)
            if action[0] == "stop":
                return lambda: self._ui_bridge.hotkeyStop.emit()
            return lambda fn=action[1]: self._ui_bridge.hotkeyCall.emit(fn)

        seen = {}  # 键值(小写) -> 配置键，重复键只让第一个生效
        for cfg_key, action in plan:
            raw = str(getattr(cfg, cfg_key, "") or "").strip()
            if not raw or raw == "禁用":
                continue
            key = raw.lower()
            if key in seen:
                logging.warning(
                    f"快捷键 {raw} 冲突：「{seen[key]}」已占用，"
                    f"「{cfg_key}」的快捷键不生效，请在设置中修改"
                )
                continue
            seen[key] = cfg_key

            if key == "鼠标中键":
                if action[0] == "toggle":
                    self._start_mouse_hotkey(action[1])
                elif action[0] == "stop":
                    self._start_mouse_hotkey(-1)
                else:
                    logging.warning(f"「{cfg_key}」不支持「鼠标中键」，已跳过")
                continue

            try:
                import keyboard as kb
                kb.add_hotkey(key, _make_handler(action))
            except Exception as e:
                logging.warning(f"注册快捷键 {raw} 失败: {e}")

        self._hotkey_registered = True
        logging.info(
            f"快捷键: 连点器={cfg.hk_clicker} 识图={cfg.hk_matcher} "
            f"录制={cfg.hk_recorder} 键盘={cfg.hk_keyboard} 停止={cfg.hk_stop} "
            f"捕获坐标={cfg.hk_capture_pos} 跳转位置={cfg.hk_jump_pos}"
        )

    def _start_mouse_hotkey(self, page_idx):
        try:
            from pynput import mouse as pynput_mouse

            def on_click(x, y, button, pressed):
                if pressed and button == pynput_mouse.Button.middle:
                    if page_idx == -1:
                        self._ui_bridge.hotkeyStop.emit()
                    else:
                        self._ui_bridge.hotkeyToggle.emit(page_idx)

            listener = pynput_mouse.Listener(on_click=on_click)
            listener.daemon = True
            listener.start()
            self._mouse_listeners.append(listener)
        except Exception as e:
            # pynput 可能因缺少依赖或权限不足而启动失败，不能影响其余快捷键注册
            logging.warning(f"注册鼠标中键快捷键失败: {e}")

    def _hotkey_toggle_by_idx(self, page_idx):
        pages = [self.clicker_page, self.matcher_page, self.recorder_page, self.keyboard_page]
        if 0 <= page_idx < len(pages):
            self.switchTo(pages[page_idx])
        self._act_toggle()

    def _on_hotkey_call(self, callback):
        """快捷键回调统一在这里（GUI 线程）执行。"""
        try:
            callback()
        except Exception as e:
            logging.warning(f"快捷键操作失败: {e}")

    # ─── 托盘 ────────────────────────────────────────
    def _setup_tray(self, attempt=0):
        if getattr(self, "_is_quitting", False):
            return
        self._tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            # Windows 开机自启阶段托盘可能尚未就绪，重试几次；最终仍不可用
            # 时不能让 --minimized 启动的程序既无窗口又无托盘图标。
            if attempt < 5:
                QTimer.singleShot(1000, lambda: self._setup_tray(attempt + 1))
            elif not self.isVisible():
                self.showNormal()
                logging.warning("系统托盘不可用，已恢复显示主窗口")
            return

        self._tray = QSystemTrayIcon(QIcon(self._ICON_PATH), self)
        self._tray.setToolTip(f"Function Mouse v{APP_VERSION}")
        menu = QMenu()
        menu.setStyleSheet(
            f"QMenu {{ background: {Palette.SURFACE}; color: {Palette.TEXT}; "
            f"border: 1px solid {Palette.BORDER_STRONG}; border-radius: 10px; padding: 6px; }}"
        )
        show_action = QAction("显示", self)
        show_action.triggered.connect(self._show_window)
        menu.addAction(show_action)
        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self._quit)
        menu.addAction(quit_action)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(lambda reason: self._show_window() if reason == QSystemTrayIcon.DoubleClick else None)
        self._tray.show()

    def _show_window(self):
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit(self):
        self._is_quitting = True
        self._update_stop.set()
        # 退出时取消正在下载的安装包，并关掉模态对话框让嵌套事件循环返回
        cancel = getattr(self, "_upgrade_cancel", None)
        if cancel is not None:
            cancel.set()
        dlg = getattr(self, "_upgrade_dialog", None)
        if dlg is not None:
            try:
                dlg.reject()
            except RuntimeError:
                pass
        timers = (getattr(self, "_tick_timer", None),
                  getattr(self, "_cursor_timer", None),
                  getattr(self, "_auto_check_timer", None),
                  getattr(self, "_matcher_save_timer", None))
        for timer in timers:
            if timer is not None:
                try:
                    timer.stop()
                except RuntimeError:
                    pass
        # 退出前把防抖中的识图设置立即落盘，避免最后几秒的修改丢失
        box = getattr(self, "_ocr_msgbox", None)
        if box is not None:
            try:
                box.close()
            except Exception:
                pass
            self._ocr_msgbox = None

        def _safe(label, fn):
            # 任一步清理失败都不能阻断退出：否则升级包已排队但程序没关，
            # 下一次正常退出会莫名其妙触发静默安装。
            try:
                fn()
            except Exception as exc:
                logging.warning(f"退出时{label}失败（已忽略）: {exc}")

        try:
            _safe("保存识图设置", self._flush_matcher_settings)
            _safe("保存工具设置", self._save_tool_settings)
            if hasattr(self, "settings_page"):
                _safe("关闭设置页", self.settings_page.shutdown)
            for mod in [self.clicker, self.matcher, self.recorder, self.keyboard]:
                _safe("停止模块", mod.stop)
            if getattr(self, "_tray", None) is not None:
                _safe("隐藏托盘", self._tray.hide)
        finally:
            pending = getattr(self, "_pending_install_path", None)
            if pending:
                updater.queue_install(pending)
            # 无论清理是否异常，都必须真正结束事件循环
            QApplication.quit()

    def _append_log(self, msg):
        for page in self._log_handler._pages:
            if hasattr(page, "log_text"):
                page.log_text.append(msg)

    def _on_matcher_matched(self, task, pos):
        self.matcher_page.mark_task_matched(task.get("id"))
        self.matcher_page.set_matches(self.matcher.match_count)

    def _on_ocr_issue(self, message):
        """识图线程发现缺模型时，弹出非阻塞提示并引导到设置页。"""
        logging.warning(message)
        old = getattr(self, "_ocr_msgbox", None)
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
            self._ocr_msgbox = None

        box = QMessageBox(self)
        box.setWindowTitle("缺少文字识别模型")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(message)
        box.setInformativeText(
            "可以到“设置 → 文字识别模型（OCR）”检测、下载或导入模型。"
            "图片 / 特征点匹配使用 OpenCV 算法，不需要额外模型。"
        )
        open_btn = box.addButton("前往设置", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("稍后", QMessageBox.ButtonRole.RejectRole)
        box.setWindowModality(Qt.WindowModality.NonModal)

        def _on_button(button):
            if button is open_btn:
                self._open_ocr_settings()

        box.buttonClicked.connect(_on_button)
        box.finished.connect(lambda _=0, b=box: self._clear_ocr_msgbox(b))
        self._ocr_msgbox = box
        box.open()

    def _clear_ocr_msgbox(self, box):
        """只清理自己这个提示框，避免旧提示关闭时误清掉新提示。"""
        if getattr(self, "_ocr_msgbox", None) is box:
            self._ocr_msgbox = None

    def _open_ocr_settings(self):
        self.showNormal()
        self.activateWindow()
        self.raise_()
        self.switchTo(self.settings_page)

    def _setup_logging(self):
        root_logger = logging.getLogger()
        for old in root_logger.handlers[:]:
            root_logger.removeHandler(old)
        root_logger.addHandler(self._log_handler)
        root_logger.setLevel(logging.DEBUG)
        logging.info(f"Function Mouse v{APP_VERSION} 已就绪")

    def _minimize_to_tray(self):
        """开机自启 --minimized 时的入口：托盘不可用则退回任务栏可见状态。"""
        if getattr(self, "_tray", None) is None:
            logging.warning("系统托盘不可用，改为最小化到任务栏")
            self.showMinimized()
        else:
            self.hide()

    def closeEvent(self, event):
        tray = getattr(self, "_tray", None)
        if self.config.data.close_to_tray and tray is not None:
            tray.showMessage(
                f"Function Mouse v{APP_VERSION}",
                "已最小化到托盘",
                QSystemTrayIcon.Information, 1500,
            )
            event.ignore()
            self.hide()
        elif self.config.data.close_to_tray and tray is None:
            # 托盘创建失败时不能把窗口藏成"完全不可见"且无法恢复
            event.ignore()
            self.showMinimized()
        else:
            event.accept()
            self._quit()



