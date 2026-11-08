#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置页面"""
import sys
import os
import logging
import threading
import winreg
from PySide6.QtCore import Qt, Signal, QThread
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QProgressBar, QPushButton, QVBoxLayout, QWidget, QTextEdit, QScrollArea,
)

APP_NAME = "Function Mouse"
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

from core import ocr_models
from gui.theme import Palette
from gui.widgets import FlatCheckBox

OCR_AUTO_LABEL = "自动（RapidOCR 默认）"
OCR_CUSTOM_LABEL = "自定义（本地导入）"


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
        self.version_label = QLabel("v1.1.0")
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

        root.addWidget(card1)

        root.addWidget(self._build_ocr_card())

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
        self._add_combo_row(c2, "hk_capture_pos", "捕获光标坐标（连点器固定位置）", ["F9", "F2", "F4", "F12", "禁用"])
        self._add_combo_row(c2, "hk_jump_pos", "光标跳转到固定位置", ["F11", "F2", "F4", "F12", "禁用"])

        self.hotkey_warning = QLabel("")
        self.hotkey_warning.setObjectName("caption")
        self.hotkey_warning.setStyleSheet("color: #dc2626; background: transparent;")
        self.hotkey_warning.setWordWrap(True)
        self.hotkey_warning.hide()
        c2.addWidget(self.hotkey_warning)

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
            "color: #a1a1aa; font-size: 13px; background: transparent;"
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
        self.ocr_detect_btn.setMinimumHeight(36)
        self.ocr_detect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_detect_btn.clicked.connect(self._detect_ocr_models)
        btn_row.addWidget(self.ocr_detect_btn)

        self.ocr_download_btn = QPushButton("下载模型")
        self.ocr_download_btn.setProperty("kind", "accent")
        self.ocr_download_btn.setMinimumHeight(36)
        self.ocr_download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_download_btn.clicked.connect(self._toggle_ocr_download)
        btn_row.addWidget(self.ocr_download_btn)

        self.ocr_import_btn = QPushButton("导入本地模型...")
        self.ocr_import_btn.setProperty("kind", "ghost")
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
                + "\nRapidOCR 未安装，将使用较慢的 EasyOCR（模型首次使用时会自动下载）"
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
        self._combo_labels[key] = t
        if key.startswith("hk_"):
            # 快捷键下拉变化时立即重新检测冲突
            combo.currentIndexChanged.connect(self._refresh_hotkey_warning)
        parent.addWidget(row)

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
        normal = "font-size: 14px; font-weight: 500; background: transparent;"
        danger = "font-size: 14px; font-weight: 500; color: #dc2626; background: transparent;"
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
