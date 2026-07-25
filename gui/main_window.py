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
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon, QAction
from qfluentwidgets import FluentWindow, FluentIcon, InfoBar, InfoBarPosition

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))

from core.clicker import MouseClicker, ClickState
from core.image_matcher import ImageMatcher, MatchState
from core.recorder import Recorder, RecordState
from core.keyboard_emulator import KeyboardEmulator, KeyboardState
from core.config import Config, APP_VERSION, TEMPLATES_DIR, RECORDS_DIR

from gui.clicker_page import ClickerPage
from gui.matcher_page import MatcherPage
from gui.recorder_page import RecorderPage
from gui.keyboard_page import KeyboardPage
from gui.settings_page import SettingsPage
from gui.theme import apply_theme, Palette


class LogHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self._pages = []

    def add_page(self, page):
        self._pages.append(page)

    def emit(self, record):
        msg = self.format(record)
        for page in self._pages:
            if hasattr(page, "log_text"):
                page.log_text.append(msg)


class MainWindow(FluentWindow):
    _ICON_PATH = str(Path(__file__).parent.parent / "assets" / "icons.png")

    def __init__(self):
        super().__init__()
        self.config = Config()
        self.clicker = MouseClicker()
        self.matcher = ImageMatcher()
        self.recorder = Recorder()
        self.keyboard = KeyboardEmulator()

        self._log_handler = LogHandler()
        self._log_handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S"))
        self._start_time = None
        self._last_click_count = 0
        self._last_toggle_time = 0.0

        self.setWindowIcon(QIcon(self._ICON_PATH))

        self._build_pages()
        self._setup_logging()
        self._setup_hotkeys()
        self._setup_tray()
        self._tick()

        self.setWindowTitle(f"Function Mouse v{APP_VERSION}")
        self.resize(900, 560)

    def _build_pages(self):
        self.clicker_page = ClickerPage()
        self.matcher_page = MatcherPage()
        self.recorder_page = RecorderPage()
        self.keyboard_page = KeyboardPage()
        self.settings_page = SettingsPage()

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
        self.clicker_page.stopClicked.connect(self._act_stop)
        self.clicker_page.clearCount.connect(self._clear_click_count)
        self.clicker_page.getCursorPos.connect(self._get_cursor_pos)

        self.matcher_page.startClicked.connect(self._act_toggle)
        self.matcher_page.pauseClicked.connect(self._act_toggle)
        self.matcher_page.stopClicked.connect(self._act_stop)
        self.matcher_page.browseDir.connect(self._browse_tpl)
        self.matcher_page.loadTemplates.connect(self._load_tpl)

        self.recorder_page.startPlay.connect(self._act_toggle)
        self.recorder_page.pausePlay.connect(self._act_toggle)
        self.recorder_page.stopPlay.connect(self._act_stop)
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
        self.settings_page.set_version(APP_VERSION)
        self._load_settings()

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
        if now - self._last_toggle_time < 0.6:
            return
        self._last_toggle_time = now
        func = self._current_func()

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
                on_count=lambda c: QTimer.singleShot(0, lambda: self.clicker_page.set_clicks(c)),
                on_state=lambda s: QTimer.singleShot(0, self._refresh_ui)
            )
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

            self.matcher.configure(
                threshold=self.matcher_page.threshold_slider.value() / 100,
                interval_ms=self.matcher_page.interval_spin.value()
            )
            self.matcher.set_callbacks(
                on_match=lambda t,p: QTimer.singleShot(0, lambda: self.matcher_page.set_matches(self.matcher.match_count)),
                on_state=lambda s: QTimer.singleShot(0, self._refresh_ui),
                on_log=lambda m: logging.info(m)
            )
            self.matcher.start()

        elif func == "recorder":
            state = self.recorder.state
            if state in (RecordState.PLAYING, RecordState.PAUSED):
                if state == RecordState.PLAYING:
                    self.recorder.pause()
                else:
                    self.recorder.pause()
                self._refresh_ui()
                return

            if self.recorder.event_count == 0:
                logging.warning("请先录制操作")
                return
            spd = self.recorder_page.speed_spin.value() / 10
            self.recorder.start_play(self.recorder_page.repeat_spin.value(), spd)

        elif func == "keyboard":
            state = self.keyboard.state
            if state == KeyboardState.RUNNING:
                self.keyboard.pause()
                self._refresh_ui()
                return
            elif state == KeyboardState.PAUSED:
                self.keyboard.resume()
                self._refresh_ui()
                return

            self.keyboard.configure(
                repeat=self.keyboard_page.repeat_spin.value(),
                interval_ms=self.keyboard_page.interval_spin.value()
            )
            self.keyboard.set_callbacks(
                on_state=lambda s: QTimer.singleShot(0, self._refresh_ui),
                on_log=lambda m: logging.info(m)
            )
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
    def _rec_start(self):
        self.recorder.set_callbacks(
            on_state=lambda s: QTimer.singleShot(0, self._refresh_ui),
            on_event=lambda c: QTimer.singleShot(0, self._refresh_ui),
            on_log=lambda m: logging.info(m)
        )
        self.recorder.start_record()
        self._refresh_ui()

    def _rec_stop(self):
        self.recorder.stop_record()
        self._refresh_ui()

    def _rec_save(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, "保存录制", str(RECORDS_DIR), "JSON (*.json)")
        if path:
            self.recorder.save(path)

    def _rec_load(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "加载录制", str(RECORDS_DIR), "JSON (*.json)")
        if path:
            self.recorder.load(path)
            self._refresh_ui()

    def _rec_clear(self):
        self.recorder.clear()
        self._refresh_ui()

    # ─── 鼠标坐标 ────────────────────────────────────
    def _get_cursor_pos(self):
        from core.clicker import MouseClicker
        x, y = MouseClicker.get_cursor_pos()
        self.clicker_page.set_cursor_pos(x, y)
        logging.info(f"获取光标坐标: ({x}, {y})")

    # ─── 模板 ────────────────────────────────────────
    def _browse_tpl(self):
        from PySide6.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, "选择模板目录", str(TEMPLATES_DIR))
        if d:
            self.matcher_page.dir_edit.setText(d)

    def _load_tpl(self):
        d = self.matcher_page.dir_edit.text()
        if d:
            self.matcher.load_templates(d)
            n = len(self.matcher._templates)
            self.matcher_page.set_templates(n)
            logging.info(f"加载模板: {n} 个")

    # ─── 键盘 ────────────────────────────────────────
    def _key_add(self, text):
        for k in text.split():
            self.keyboard.add_key(k)
        seq = " → ".join(s["key"] for s in self.keyboard._sequence)
        self.keyboard_page.set_sequence(seq)
        self.keyboard_page.key_input.clear()

    def _key_clear(self):
        self.keyboard.clear_sequence()
        self.keyboard_page.set_sequence("")

    # ─── 设置 ────────────────────────────────────────
    def _load_settings(self):
        from core.config import asdict
        from gui.settings_page import get_autostart
        cfg_dict = asdict(self.config.data)
        cfg_dict["auto_start_boot"] = get_autostart()
        self.settings_page.load_config(cfg_dict)

    def _save_settings(self):
        from gui.settings_page import set_autostart
        new_cfg = self.settings_page.get_config()
        autostart = new_cfg.pop("auto_start_boot", False)
        set_autostart(autostart)
        self.config.update(**new_cfg)
        self.config.data.auto_start_boot = autostart
        self._apply_settings()
        from qfluentwidgets import InfoBar
        InfoBar.success(title="保存成功", content="设置已保存", parent=self)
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
        self._apply_settings()
        from qfluentwidgets import InfoBar
        InfoBar.info(title="已恢复默认", content="所有设置已恢复为默认值", parent=self)
        logging.info("设置已恢复默认")

    def _apply_settings(self):
        cfg = self.config.data
        if hasattr(self, "_tray") and self._tray is not None:
            self._tray.setVisible(cfg.close_to_tray)
        try:
            import keyboard as kb
            kb.unhook_all()
        except Exception:
            pass
        for listener in self._mouse_listeners:
            try:
                listener.stop()
            except Exception:
                pass
        self._mouse_listeners.clear()
        self._setup_hotkeys()

    def _check_update(self):
        from qfluentwidgets import InfoBar
        import urllib.request
        import json

        def _do_check():
            try:
                url = "https://api.github.com/repos/2199816672/fuction_mouse/releases/latest"
                req = urllib.request.Request(url, headers={"User-Agent": "FunctionMouse"})
                resp = urllib.request.urlopen(req, timeout=10)
                data = json.loads(resp.read().decode())
                remote_ver = data.get("tag_name", "").lstrip("v")
                if remote_ver and remote_ver != APP_VERSION:
                    msg = f"发现新版本 v{remote_ver}"
                    QTimer.singleShot(0, lambda: InfoBar.warning(
                        title="有新版本", content=msg, parent=self))
                else:
                    QTimer.singleShot(0, lambda: InfoBar.success(
                        title="检查更新", content=f"当前版本 v{APP_VERSION}，已是最新。",
                        parent=self))
            except Exception:
                QTimer.singleShot(0, lambda: InfoBar.info(
                    title="检查更新", content=f"当前版本 v{APP_VERSION}，无法连接服务器。",
                    parent=self))

        threading.Thread(target=_do_check, daemon=True).start()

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
        clicker_running = self.clicker.state == ClickState.RUNNING
        clicker_paused = self.clicker.state == ClickState.PAUSED
        is_running = any(
            m.state in s for m, s in [
                (self.clicker, (ClickState.RUNNING,)),
                (self.matcher, (MatchState.RUNNING,)),
                (self.recorder, (RecordState.PLAYING,)),
                (self.keyboard, (KeyboardState.RUNNING,)),
            ]
        )
        is_paused = any(
            m.state in s for m, s in [
                (self.clicker, (ClickState.PAUSED,)),
                (self.matcher, (MatchState.PAUSED,)),
                (self.recorder, (RecordState.PAUSED,)),
                (self.keyboard, (KeyboardState.PAUSED,)),
            ]
        )
        is_recording = self.recorder.state == RecordState.RECORDING

        for page in [self.clicker_page, self.matcher_page, self.recorder_page, self.keyboard_page]:
            if is_recording:
                page.set_status("录制中...", Palette.RUNNING)
            elif is_running:
                page.set_status("运行中", Palette.RUNNING)
            elif is_paused:
                page.set_status("已暂停", Palette.PAUSED)
            else:
                page.set_status("就绪", Palette.STOPPED)

        if clicker_running:
            self.clicker_page.start_btn.setText("  ⏸  暂停")
            self.clicker_page.start_btn.setProperty("kind", "warning")
            self.clicker_page.stop_btn.setEnabled(True)
        elif clicker_paused:
            self.clicker_page.start_btn.setText("  ▶  继续")
            self.clicker_page.start_btn.setProperty("kind", "accent")
            self.clicker_page.stop_btn.setEnabled(True)
        else:
            self.clicker_page.start_btn.setText("  ▶  开始")
            self.clicker_page.start_btn.setProperty("kind", "success")
            self.clicker_page.stop_btn.setEnabled(False)
        self.clicker_page.start_btn.style().unpolish(self.clicker_page.start_btn)
        self.clicker_page.start_btn.style().polish(self.clicker_page.start_btn)

        self.matcher_page.set_running(is_running or is_paused)
        self.keyboard_page.set_running(is_running or is_paused)

        self.clicker_page.set_clicks(self.clicker.click_count)
        self.matcher_page.set_matches(self.matcher.match_count)
        self.keyboard_page.set_keys(self.keyboard.key_count)
        self.recorder_page.set_events(self.recorder.event_count)

        self.recorder_page.set_recording(is_recording)
        self.recorder_page.set_playing(is_running and self._current_func() == "recorder")

        if is_recording:
            self.recorder_page.set_rec_status(f"● 录制中... {self.recorder.event_count} 个事件", Palette.RUNNING)
        else:
            n = self.recorder.event_count
            self.recorder_page.set_rec_status(f"● {n} 个事件已录制" if n else "● 未录制",
                                               Palette.RUNNING if n else Palette.STOPPED)

    # ─── 定时器 ──────────────────────────────────────
    def _tick(self):
        any_on = any(
            m.state in s for m, s in [
                (self.clicker, (ClickState.RUNNING,)),
                (self.matcher, (MatchState.RUNNING,)),
                (self.recorder, (RecordState.PLAYING, RecordState.RECORDING)),
                (self.keyboard, (KeyboardState.RUNNING,)),
            ]
        )
        if any_on:
            if self._start_time is None:
                self._start_time = time.time()
                self._last_click_count = self.clicker.click_count
            e = int(time.time() - self._start_time)
            t = f"{e//3600:02d}:{(e%3600)//60:02d}:{e%60:02d}"
            self.clicker_page.set_time(t)
            cps = self.clicker.click_count - self._last_click_count
            self.clicker_page.set_cps(float(cps))
            self._last_click_count = self.clicker.click_count
        else:
            self._start_time = None
            self._last_click_count = 0
        QTimer.singleShot(1000, self._tick)

    # ─── 快捷键 ──────────────────────────────────────
    def _setup_hotkeys(self):
        self._hotkey_registered = False
        self._mouse_listeners = []
        cfg = self.config.data

        key_map = {
            "hk_clicker": 0,
            "hk_matcher": 1,
            "hk_recorder": 2,
            "hk_keyboard": 3,
        }
        for cfg_key, page_idx in key_map.items():
            val = getattr(cfg, cfg_key, "F6")
            if val == "鼠标中键":
                self._start_mouse_hotkey(page_idx)
            else:
                try:
                    import keyboard as kb
                    kb.add_hotkey(val.lower(), lambda idx=page_idx: self._hotkey_toggle_by_idx(idx))
                except Exception as e:
                    logging.warning(f"注册快捷键 {val} 失败: {e}")

        stop_val = cfg.hk_stop
        if stop_val == "鼠标中键":
            self._start_mouse_hotkey(-1)
        else:
            try:
                import keyboard as kb
                kb.add_hotkey(stop_val.lower(), self._act_stop)
            except Exception as e:
                logging.warning(f"注册停止快捷键 {stop_val} 失败: {e}")

        self._hotkey_registered = True
        logging.info(f"快捷键: 连点器={cfg.hk_clicker} 识图={cfg.hk_matcher} "
                     f"录制={cfg.hk_recorder} 键盘={cfg.hk_keyboard} 停止={cfg.hk_stop}")

    def _start_mouse_hotkey(self, page_idx):
        from pynput import mouse as pynput_mouse
        def on_click(x, y, button, pressed):
            if pressed and button == pynput_mouse.Button.middle:
                if page_idx == -1:
                    QTimer.singleShot(0, self._act_stop)
                else:
                    QTimer.singleShot(0, lambda idx=page_idx: self._hotkey_toggle_by_idx(idx))
        listener = pynput_mouse.Listener(on_click=on_click)
        listener.daemon = True
        listener.start()
        self._mouse_listeners.append(listener)

    def _hotkey_toggle_by_idx(self, page_idx):
        self.stackedWidget.setCurrentIndex(page_idx)
        self._act_toggle()

    # ─── 托盘 ────────────────────────────────────────
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self._tray = QSystemTrayIcon(QIcon(self._ICON_PATH), self)
        self._tray.setToolTip(f"Function Mouse v{APP_VERSION}")
        menu = QMenu()
        menu.setStyleSheet(f"background: {Palette.SURFACE}; color: {Palette.TEXT}; border: 1px solid {Palette.BORDER};")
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
        for mod in [self.clicker, self.matcher, self.recorder, self.keyboard]:
            mod.stop()
        self._tray.hide()
        QApplication.quit()

    def _setup_logging(self):
        root_logger = logging.getLogger()
        for old in root_logger.handlers[:]:
            root_logger.removeHandler(old)
        root_logger.addHandler(self._log_handler)
        root_logger.setLevel(logging.DEBUG)
        logging.info(f"Function Mouse v{APP_VERSION} 已就绪")

    def closeEvent(self, event):
        if self.config.data.close_to_tray:
            self._tray.showMessage(
                f"Function Mouse v{APP_VERSION}",
                "已最小化到托盘",
                QSystemTrayIcon.Information, 1500,
            )
            event.ignore()
            self.hide()
        else:
            self._quit()



