#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""识图点击页面 - 后台窗口多任务识别（图片 / 特征点 / 文字 / 像素点）"""
import copy
import base64
import json
import logging
import re
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QScrollArea, QSizeGrip, QSizePolicy, QSlider, QSpinBox, QTextEdit,
    QVBoxLayout, QWidget,
)

from core.image_matcher import (
    ACTION_LABELS, DEFAULT_PIXEL_TOL, DEFAULT_SCALES, MATCH_MODE_LABELS,
    MAX_PIXEL_POINTS, PIXEL_MODE_LABELS, TASK_TYPE_LABELS,
    TEXT_MODE_LABELS, normalize_task,
)
from core.config import TEMPLATES_DIR
from core.window_capture import (
    CAPTURE_METHODS, CLICK_METHODS, WindowCapture, is_window_valid, list_windows,
)
from gui.theme import Palette, button_stylesheet
from gui.widgets import FlatCheckBox, UnitSpinBox


def _to_qpixmap(image_or_pixmap):
    """把 numpy BGR 数组或 QPixmap 统一转换为 QPixmap。"""
    if isinstance(image_or_pixmap, QPixmap):
        return image_or_pixmap
    if hasattr(image_or_pixmap, "toImage"):
        return image_or_pixmap
    import numpy as np

    rgb = np.ascontiguousarray(image_or_pixmap[:, :, ::-1])
    height, width, channels = rgb.shape
    qimage = QImage(
        rgb.data, width, height, channels * width, QImage.Format.Format_RGB888
    ).copy()
    return QPixmap.fromImage(qimage)


def _is_file(path):
    """Path.is_file 的安全版本。

    手工编辑配置 / 粘贴带 NUL 的路径时 Path(...).is_file() 会抛
    ValueError（以及部分网络路径的 OSError），调用点通常只关心“是否可用”。
    """
    try:
        return bool(path) and Path(path).is_file()
    except (OSError, ValueError):
        return False


class ImagePreviewDialog(QDialog):
    """查看一次后台截图，用于确认目标窗口能否正常捕获。"""

    def __init__(self, image_or_pixmap, info, parent=None):
        super().__init__(parent)
        self.setWindowTitle("窗口截图预览")
        self.setMinimumSize(720, 520)
        self.setStyleSheet(f"QDialog {{ background: {Palette.BG}; }}")

        pixmap = _to_qpixmap(image_or_pixmap)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        caption = QLabel(info)
        caption.setObjectName("caption")
        layout.addWidget(caption)

        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(
            pixmap.scaled(
                1000, 700,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        layout.addWidget(label, 1)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)


class _ImagePreview(QLabel):
    """模板图片缩略图，点击可放大查看。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(220, 140)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QLabel { border: 1px solid #52525b; border-radius: 8px; "
            "background: #1a1a2e; color: #a1a1aa; }"
        )
        self._show_placeholder()

    def _show_placeholder(self):
        self.clear()
        self.setText("暂无图片预览")

    def set_source_path(self, path):
        path = (path or "").strip().strip('"')
        pixmap = QPixmap(path) if _is_file(path) else QPixmap()
        self._source = pixmap
        if pixmap.isNull():
            self._show_placeholder()
        else:
            self._refresh_pixmap()

    def _refresh_pixmap(self):
        if self._source.isNull():
            return
        self.clear()
        self.setPixmap(
            self._source.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def source_pixmap(self):
        return self._source

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_pixmap()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class _RegionCanvas(QWidget):
    """显示一张截图，并允许在其上拖拽框选矩形区域（结果按图片比例归一化）。"""

    selectionChanged = Signal(object)

    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self._pixmap = pixmap
        self._selection = None       # (x, y, w, h) 0~1
        self._previous_selection = None
        self._drag_start = None      # 归一化坐标
        self._drag_last = None
        self.setMinimumSize(560, 400)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

    def _image_rect(self):
        width, height = self.width(), self.height()
        pw = max(1, self._pixmap.width())
        ph = max(1, self._pixmap.height())
        scale = min(width / pw, height / ph)
        draw_w, draw_h = pw * scale, ph * scale
        return QRectF((width - draw_w) / 2, (height - draw_h) / 2, draw_w, draw_h)

    def _clamp_point(self, pos):
        rect = self._image_rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return (0.0, 0.0)
        x = (pos.x() - rect.left()) / rect.width()
        y = (pos.y() - rect.top()) / rect.height()
        return (min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))

    def _make_selection(self):
        if self._drag_start is None or self._drag_last is None:
            return None
        x1 = min(self._drag_start[0], self._drag_last[0])
        y1 = min(self._drag_start[1], self._drag_last[1])
        x2 = max(self._drag_start[0], self._drag_last[0])
        y2 = max(self._drag_start[1], self._drag_last[1])
        width, height = x2 - x1, y2 - y1
        if width < 0.005 or height < 0.005:
            return None
        return (x1, y1, width, height)

    def _selection_widget_rect(self):
        if not self._selection:
            return QRectF()
        image_rect = self._image_rect()
        x, y, w, h = self._selection
        return QRectF(
            image_rect.left() + x * image_rect.width(),
            image_rect.top() + y * image_rect.height(),
            w * image_rect.width(),
            h * image_rect.height(),
        )

    def set_region(self, region):
        if not region:
            self._selection = None
        else:
            x, y, w, h = [min(1.0, max(0.0, float(v))) for v in region]
            if w <= 0 or h <= 0:
                self._selection = None
            else:
                self._selection = (x, y, min(w, 1.0 - x), min(h, 1.0 - y))
        self.update()
        self.selectionChanged.emit(self._selection)

    def clear_region(self):
        self._selection = None
        self.update()
        self.selectionChanged.emit(None)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111118"))
        if self._pixmap.isNull():
            painter.end()
            return
        image_rect = self._image_rect()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(image_rect, self._pixmap, QRectF(self._pixmap.rect()))

        selection_rect = self._selection_widget_rect()
        if selection_rect.isValid() and not selection_rect.isNull():
            painter.setPen(QPen(QColor(Palette.ACCENT), 2))
            painter.setBrush(QColor(59, 130, 246, 55))
            painter.drawRect(selection_rect)
            painter.setBrush(QColor(Palette.ACCENT))
            handle = 7
            for hx, hy in (
                (selection_rect.left(), selection_rect.top()),
                (selection_rect.right(), selection_rect.top()),
                (selection_rect.left(), selection_rect.bottom()),
                (selection_rect.right(), selection_rect.bottom()),
            ):
                painter.drawRect(QRectF(hx - handle / 2, hy - handle / 2, handle, handle))
        else:
            painter.setPen(QColor("#d4d4d8"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "按住鼠标左键拖动，框选要识别的区域",
            )
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        # 记住旧的选框：一次误点（没有拖出有效区域）不应该把之前框好的区域清掉
        self._previous_selection = self._selection
        self._drag_start = self._clamp_point(event.position())
        self._drag_last = self._drag_start
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_start is None:
            return
        self._drag_last = self._clamp_point(event.position())
        self._selection = self._make_selection()
        self.update()
        self.selectionChanged.emit(self._selection)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._drag_start is None:
            return
        self._drag_last = self._clamp_point(event.position())
        self._selection = self._make_selection()
        if self._selection is None:
            # 拖动距离过短（相当于一次单击），保留原来的选框
            self._selection = self._previous_selection
        self._drag_start = None
        self._drag_last = None
        self.update()
        self.selectionChanged.emit(self._selection)
        event.accept()


class RegionSelectDialog(QDialog):
    """在目标窗口截图上框选区域，返回归一化后的 [x, y, 宽, 高]。"""

    def __init__(self, image_or_pixmap, info="框选识别区域", parent=None,
                 initial_region=None):
        super().__init__(parent)
        self.setWindowTitle("框选区域")
        self.resize(960, 700)
        self.setStyleSheet(f"QDialog {{ background: {Palette.BG}; }}")
        self._region = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        caption = QLabel(info)
        caption.setObjectName("caption")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self.canvas = _RegionCanvas(_to_qpixmap(image_or_pixmap))
        self.canvas.selectionChanged.connect(self._on_selection)
        layout.addWidget(self.canvas, 1)

        self.value_label = QLabel("区域: 未选择（在图上按住左键拖动）")
        self.value_label.setObjectName("fieldLabel")
        layout.addWidget(self.value_label)

        row = QHBoxLayout()
        row.setSpacing(8)
        select_all_btn = QPushButton("整个窗口")
        select_all_btn.clicked.connect(lambda: self.canvas.set_region([0, 0, 1, 1]))
        reset_btn = QPushButton("重置")
        reset_btn.setStyleSheet(button_stylesheet("ghost"))
        reset_btn.clicked.connect(self.canvas.clear_region)
        row.addWidget(select_all_btn)
        row.addWidget(reset_btn)
        row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("确定")
        ok_btn.setStyleSheet(button_stylesheet("accent"))
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        row.addWidget(cancel_btn)
        row.addWidget(ok_btn)
        layout.addLayout(row)

        if initial_region:
            self.canvas.set_region(initial_region)

    def _on_selection(self, region):
        self._region = region
        if region:
            x, y, w, h = region
            self.value_label.setText(
                "区域: X %.1f%% · Y %.1f%% · 宽 %.1f%% · 高 %.1f%%"
                % (x * 100, y * 100, w * 100, h * 100)
            )
        else:
            self.value_label.setText("区域: 未选择（在图上按住左键拖动）")

    def region(self):
        return self._region

    def accept(self):
        if not self._region:
            QMessageBox.information(self, "提示", "请先在图片上拖动框选一个区域。")
            return
        super().accept()


class _PixelCanvas(QWidget):
    """显示一张窗口截图，点击任意位置采样该像素的颜色。"""

    pointClicked = Signal(float, float)

    def __init__(self, pixmap, points=None, parent=None):
        super().__init__(parent)
        self._pixmap = pixmap
        self._points = list(points or [])
        self._hover = None
        self.setMinimumSize(560, 400)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

    def _image_rect(self):
        width, height = self.width(), self.height()
        pw = max(1, self._pixmap.width())
        ph = max(1, self._pixmap.height())
        scale = min(width / pw, height / ph)
        draw_w, draw_h = pw * scale, ph * scale
        return QRectF((width - draw_w) / 2, (height - draw_h) / 2, draw_w, draw_h)

    def _point_at(self, pos):
        rect = self._image_rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return None
        x = (pos.x() - rect.left()) / rect.width()
        y = (pos.y() - rect.top()) / rect.height()
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return (min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))

    def set_points(self, points):
        self._points = list(points or [])
        self.update()

    @staticmethod
    def _draw_marker(painter, rect, point, color, index=None):
        sx = int(rect.left() + point[0] * rect.width())
        sy = int(rect.top() + point[1] * rect.height())
        painter.setPen(QPen(QColor("#000000"), 3))
        painter.drawLine(QPoint(sx - 7, sy), QPoint(sx + 7, sy))
        painter.drawLine(QPoint(sx, sy - 7), QPoint(sx, sy + 7))
        painter.setPen(QPen(QColor(color), 1))
        painter.drawLine(QPoint(sx - 7, sy), QPoint(sx + 7, sy))
        painter.drawLine(QPoint(sx, sy - 7), QPoint(sx, sy + 7))
        if index is not None:
            painter.setPen(QColor(color))
            painter.drawText(QPoint(sx + 8, sy - 6), str(index))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111118"))
        if self._pixmap.isNull():
            painter.setPen(QColor(Palette.TEXT_MUTED))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "没有可用的窗口截图"
            )
            painter.end()
            return
        rect = self._image_rect()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(rect, self._pixmap, QRectF(self._pixmap.rect()))

        if self._hover is not None:
            self._draw_marker(painter, rect, self._hover, Palette.TEXT_MUTED)
        for index, point in enumerate(self._points, 1):
            self._draw_marker(painter, rect, point, Palette.PRIMARY, index)
        painter.end()

    def mouseMoveEvent(self, event):
        point = self._point_at(event.position())
        if point != self._hover:
            self._hover = point
            self.update()
        event.accept()

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self._point_at(event.position())
        if point is not None:
            self.pointClicked.emit(point[0], point[1])
        event.accept()


class PixelPickDialog(QDialog):
    """在目标窗口截图上点击采样像素点，返回带 RGB 与容差的规则列表。"""

    def __init__(self, image, points=None, tolerance=DEFAULT_PIXEL_TOL, parent=None):
        super().__init__(parent)
        self._image = image
        self._points = [
            dict(point) for point in (points or []) if isinstance(point, dict)
        ]
        try:
            self._tolerance = min(255, max(0, int(tolerance)))
        except (TypeError, ValueError):
            self._tolerance = DEFAULT_PIXEL_TOL

        self.setWindowTitle("像素点取色")
        self.resize(1000, 700)
        self.setStyleSheet(f"QDialog {{ background: {Palette.BG}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        caption = QLabel(
            "在截图上左键点击要检测的像素点，程序会记录该点的相对坐标与颜色。"
            "建议选颜色稳定、不会随动画变化的区域。"
        )
        caption.setObjectName("caption")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.canvas = _PixelCanvas(_to_qpixmap(image))
        self.canvas.pointClicked.connect(self._on_point)
        body.addWidget(self.canvas, 1)

        panel = QFrame()
        panel.setObjectName("card")
        panel.setFixedWidth(320)
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(14, 14, 14, 14)
        pv.setSpacing(8)

        title = QLabel("采样点")
        title.setObjectName("sectionTitle")
        pv.addWidget(title)
        self.list = QListWidget()
        self.list.setIconSize(QSize(18, 18))
        pv.addWidget(self.list, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        remove_btn = QPushButton("删除选中")
        remove_btn.setStyleSheet(button_stylesheet("ghost"))
        remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remove_btn.clicked.connect(self._remove_selected)
        clear_btn = QPushButton("清空")
        clear_btn.setStyleSheet(button_stylesheet("ghost"))
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear)
        btn_row.addWidget(remove_btn)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch(1)
        pv.addLayout(btn_row)

        hint = QLabel("命中后默认点击第 1 个采样点，可在任务里用点击偏移微调。")
        hint.setObjectName("caption")
        hint.setWordWrap(True)
        pv.addWidget(hint)
        body.addWidget(panel)
        layout.addLayout(body, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.status = QLabel("")
        self.status.setObjectName("caption")
        footer.addWidget(self.status, 1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("确定")
        ok_btn.setStyleSheet(button_stylesheet("accent"))
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        footer.addWidget(cancel_btn)
        footer.addWidget(ok_btn)
        layout.addLayout(footer)

        self._refresh()

    def _on_point(self, rx, ry):
        if len(self._points) >= MAX_PIXEL_POINTS:
            self.status.setText(f"最多支持 {MAX_PIXEL_POINTS} 个采样点")
            return
        height, width = self._image.shape[:2]
        if height <= 0 or width <= 0:
            return
        px = min(width - 1, max(0, int(round(rx * width))))
        py = min(height - 1, max(0, int(round(ry * height))))
        pixel = self._image[py, px]
        if self._image.ndim == 2:
            b = g = r = int(pixel)
        else:
            b, g, r = int(pixel[0]), int(pixel[1]), int(pixel[2])
        self._points.append(
            {
                "rx": round(rx, 4),
                "ry": round(ry, 4),
                "rgb": [r, g, b],
                "tol": self._tolerance,
            }
        )
        self._refresh()

    def _refresh(self):
        self.list.clear()
        for index, point in enumerate(self._points, 1):
            try:
                r, g, b = (int(c) for c in point.get("rgb", [])[:3])
            except (TypeError, ValueError):
                continue
            swatch = QPixmap(18, 18)
            swatch.fill(QColor(r, g, b))
            item = QListWidgetItem(
                f"#{index}  X {float(point.get('rx', 0)) * 100:.2f}%  "
                f"Y {float(point.get('ry', 0)) * 100:.2f}%\n"
                f"      RGB({r},{g},{b})  #{r:02X}{g:02X}{b:02X}"
            )
            item.setIcon(swatch)
            self.list.addItem(item)
        self.canvas.set_points(
            [(float(p.get("rx", 0)), float(p.get("ry", 0))) for p in self._points]
        )
        self.status.setText(f"已采样 {len(self._points)} 个点")

    def _remove_selected(self):
        rows = sorted({index.row() for index in self.list.selectedIndexes()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._points):
                del self._points[row]
        self._refresh()

    def _clear(self):
        self._points = []
        self._refresh()

    def points(self):
        return [dict(point) for point in self._points]

    def accept(self):
        if not self._points:
            QMessageBox.information(self, "提示", "请先在截图上点击采样至少 1 个像素点。")
            return
        super().accept()


class ZoomableImageLabel(QLabel):
    """图片显示标签：保存原始图像，按窗口自适应并支持滚轮缩放，缩放不损失清晰度。"""

    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setStyleSheet(
            "QLabel { border: 1px solid #52525b; background: #1a1a2e; }"
        )
        self._original = QPixmap()
        self._zoom = 1.0

    def set_original_pixmap(self, pixmap):
        self._original = pixmap
        self._apply_zoom()

    def set_zoom(self, zoom):
        zoom = max(0.1, min(5.0, float(zoom)))
        if abs(zoom - self._zoom) < 1e-6:
            return
        self._zoom = zoom
        self._apply_zoom()
        self.zoomChanged.emit(self._zoom)

    def zoom(self):
        return self._zoom

    def _apply_zoom(self):
        if self._original is None or self._original.isNull():
            self.setPixmap(QPixmap())
            return
        base = self._original.size()
        avail = self.size()
        # 1.0x 时让整张图刚好适配当前标签区域
        fit = min(
            avail.width() / max(1, base.width()),
            avail.height() / max(1, base.height()),
        )
        scale = max(fit, 0.0001) * self._zoom
        target_w = max(1, int(base.width() * scale))
        target_h = max(1, int(base.height() * scale))
        self.setPixmap(
            self._original.scaled(
                target_w,
                target_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_zoom()

    def wheelEvent(self, event):
        factor = 1.1 if event.angleDelta().y() > 0 else (1.0 / 1.1)
        self.set_zoom(self._zoom * factor)
        event.accept()


class _PreviewTitleBar(QWidget):
    """自定义标题栏：按住并拖动即可移动整个窗口。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._drag_offset = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint()
                - self._window.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._window._toggle_fullscreen()
            event.accept()


class RealTimePreviewWindow(QWidget):
    """实时预览窗口：可拖动、可缩放窗口、可滚轮缩放图像。

    交互方式：
      - 按住顶部标题栏拖动可移动窗口
      - 拖动右下角尺寸柄可缩放窗口
      - 在图像上滚动鼠标滚轮可放大 / 缩小（0.1x ~ 5.0x）
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # 先初始化缩放状态，避免构造过程中的 resizeEvent 访问未定义属性
        self._lock_aspect = True
        self._resizing = True
        self._fullscreen = False
        self._aspect = 760 / 580
        self._last_locked_size = self.size()
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("实时捕获预览")
        self.setMinimumSize(480, 360)
        self.resize(760, 580)
        self._resizing = False
        self._last_locked_size = self.size()
        self.setObjectName("realTimePreviewRoot")
        self.setStyleSheet("#realTimePreviewRoot { background: %s; }" % Palette.BG)

        self._timer = None
        self._running = False
        self._capture = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 自定义标题栏（按住可拖动窗口） ──
        self.title_bar = _PreviewTitleBar(self)
        self.title_bar.setObjectName("previewTitleBar")
        self.title_bar.setFixedHeight(38)
        self.title_bar.setStyleSheet(
            "#previewTitleBar { background: %s; border-bottom: 1px solid %s; }"
            % (Palette.SURFACE_ALT, Palette.BORDER)
        )
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(12, 0, 6, 0)
        title_layout.setSpacing(6)

        title_label = QLabel("实时捕获预览")
        title_label.setStyleSheet(
            "QLabel { color: %s; font-weight: 600; background: transparent; }"
            % Palette.TEXT_STRONG
        )
        title_layout.addWidget(title_label)
        title_layout.addStretch(1)

        self.start_btn = QPushButton("启动")
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self._toggle_preview)
        title_layout.addWidget(self.start_btn)

        # 等比例缩放开关：拖动窗口边缘时保持画面比例
        self.aspect_btn = QPushButton("等比例")
        self.aspect_btn.setCheckable(True)
        self.aspect_btn.setChecked(True)
        self.aspect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.aspect_btn.setToolTip("开启后缩放窗口时保持画面比例")
        self.aspect_btn.toggled.connect(self._set_lock_aspect)
        title_layout.addWidget(self.aspect_btn)

        # 全屏按钮（也可双击顶部标题栏切换）
        self.fullscreen_btn = QPushButton("全屏")
        self.fullscreen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fullscreen_btn.setToolTip("全屏查看（双击标题栏也可切换，Esc 退出）")
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        title_layout.addWidget(self.fullscreen_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFixedWidth(32)
        self.close_btn.clicked.connect(self.close)
        title_layout.addWidget(self.close_btn)

        root.addWidget(self.title_bar)

        # ── 图像区域（滚轮缩放） ──
        self.image_label = ZoomableImageLabel()
        self.image_label.zoomChanged.connect(self._on_zoom_changed)
        root.addWidget(self.image_label, 1)

        # ── 状态栏 ──
        status_row = QHBoxLayout()
        status_row.setContentsMargins(10, 4, 2, 2)
        status_row.setSpacing(10)

        self.status_label = QLabel("就绪 - 点击“启动”")
        self.status_label.setObjectName("caption")
        status_row.addWidget(self.status_label, 1)

        self.info_label = QLabel("缩放: 1.0x")
        self.info_label.setObjectName("caption")
        status_row.addWidget(self.info_label)

        self.fps_label = QLabel("帧率: --")
        self.fps_label.setObjectName("caption")
        status_row.addWidget(self.fps_label)

        # 右下角尺寸调节柄（拖动可缩放窗口）
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(18, 18)
        status_row.addWidget(
            self.size_grip,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
        )

        root.addLayout(status_row)

    # ─── 显示相关 ─────────────────────────────────
    def _on_zoom_changed(self, zoom):
        self.info_label.setText("缩放: %.1fx" % zoom)

    def _set_lock_aspect(self, enabled):
        self._lock_aspect = bool(enabled)
        if self._lock_aspect and not self._fullscreen:
            self._enforce_aspect()

    def _update_aspect(self, width, height):
        """根据最新一帧更新窗口比例，让窗口尽量贴合画面。"""
        if width <= 0 or height <= 0:
            return
        aspect = width / height
        if abs(aspect - self._aspect) < 0.01:
            return
        self._aspect = aspect
        if self._lock_aspect and not self._fullscreen:
            self._enforce_aspect()

    def _enforce_aspect(self):
        """在锁定比例时，把窗口尺寸校正为当前画面比例。"""
        if not self._lock_aspect or self._fullscreen or self._resizing:
            return
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        aspect = self._aspect if self._aspect > 0 else 1.0

        # 根据本次拖动中变化更明显的方向决定以谁为基准
        last_width = max(1, self._last_locked_size.width())
        last_height = max(1, self._last_locked_size.height())
        drive_by_width = (
            abs(width - last_width) / last_width
            >= abs(height - last_height) / last_height
        )

        if drive_by_width:
            new_height = max(self.minimumHeight(), int(round(width / aspect)))
            new_width = max(self.minimumWidth(), int(round(new_height * aspect)))
        else:
            new_width = max(self.minimumWidth(), int(round(height * aspect)))
            new_height = max(self.minimumHeight(), int(round(new_width / aspect)))

        if new_width != width or new_height != height:
            self._resizing = True
            try:
                self.resize(new_width, new_height)
            finally:
                self._resizing = False
        self._last_locked_size = self.size()

    def _toggle_fullscreen(self):
        if self._fullscreen:
            self._fullscreen = False
            self.showNormal()
            self.fullscreen_btn.setText("全屏")
            QTimer.singleShot(0, self._enforce_aspect)
        else:
            self._fullscreen = True
            self.fullscreen_btn.setText("还原")
            self.showFullScreen()
            self.activateWindow()
            self.setFocus()
        self._last_locked_size = self.size()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._lock_aspect and not self._fullscreen:
            self._enforce_aspect()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._fullscreen:
            self._toggle_fullscreen()
            event.accept()
            return
        super().keyPressEvent(event)

    def _capture_and_update(self):
        """捕获一帧并更新显示（保存原始图，缩放由标签维护，每帧不重置）。"""
        try:
            hwnd = self._get_window_hwnd()
            if not hwnd or not self._running or self._capture is None:
                return

            from core.window_capture import is_window_valid

            if not is_window_valid(hwnd):
                self._set_status("窗口已关闭", Palette.DANGER)
                self._stop_preview()
                return

            image = self._capture.capture()
            if image is None:
                # 之前的失败原因要显示出来，否则用户只看到“捕获失败”四个字。
                # Palette 里没有 WARNING，过去这里会抛 AttributeError 并被下面的
                # except 吞掉，导致任何失败都显示成 “错误: type object ...WARNING”。
                self._set_status(
                    self._capture.last_error or "捕获失败", Palette.ORANGE
                )
                return

            import numpy as np

            rgb = np.ascontiguousarray(image[:, :, ::-1])
            h, w, ch = rgb.shape
            qimage = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
            pixmap = QPixmap.fromImage(qimage)
            self.image_label.set_original_pixmap(pixmap)
            self._update_aspect(w, h)

            source = (
                "PrintWindow（后台）"
                if self._capture.last_capture == "printwindow"
                else "屏幕抓取"
            )
            self._set_status("%d × %d · %s" % (w, h, source), Palette.RUNNING)
            interval = self._timer.interval() if self._timer else 33
            self.fps_label.setText("帧率: %d" % int(1000 / max(1, interval)))

        except Exception as e:
            self._set_status("错误: " + str(e)[:30], Palette.DANGER)

    def _get_window_hwnd(self):
        parent = self.parent()
        if parent is not None and hasattr(parent, "get_window_hwnd"):
            return parent.get_window_hwnd()
        return None

    def _set_status(self, text, color=Palette.STOPPED):
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color: %s; font-size: 12px;" % color)

    # ─── 预览控制 ─────────────────────────────────
    def _toggle_preview(self):
        if self._running:
            self._stop_preview()
        else:
            self._start_preview()

    def _start_preview(self):
        hwnd = self._get_window_hwnd()
        if not hwnd:
            QMessageBox.information(self, "提示", "请先在匹配任务中选择目标窗口。")
            return

        if not is_window_valid(hwnd):
            QMessageBox.warning(self, "提示", "目标窗口已关闭，请刷新窗口列表。")
            return

        self._capture = WindowCapture(hwnd, self.get_capture_method())
        self._running = True
        self.start_btn.setText("停止")
        self._set_status("实时捕获中...", Palette.RUNNING)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._capture_and_update)
        self._timer.start(33)

    def _stop_preview(self):
        self._running = False
        if self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
            self._timer = None
        self._capture = None
        self.start_btn.setText("启动")
        self._set_status("就绪 - 点击“启动”", Palette.TEXT_MUTED)
        self.info_label.setText("缩放: %.1fx" % self.image_label.zoom())
        self.fps_label.setText("帧率: --")

    def get_capture_method(self):
        parent = self.parent()
        if parent is not None and hasattr(parent, "get_capture_method"):
            return parent.get_capture_method()
        return "auto"

    def closeEvent(self, event):
        self._stop_preview()
        # 关闭即销毁：否则下次“实时预览”会复用一个已关闭的窗口，
        # 并且 destroyed 回调会在页面销毁时才触发
        page = self.parent()
        if page is not None and hasattr(page, "_on_real_time_window_destroyed"):
            page._on_real_time_window_destroyed()
        super().closeEvent(event)
        self.deleteLater()


class TaskDialog(QDialog):
    """添加/编辑单个识别任务。"""

    def __init__(self, task, task_type, is_new=True, parent=None):
        super().__init__(parent)
        self.task_type = task_type
        self.task = copy.deepcopy(task)
        action_text = "添加" if is_new else "编辑"
        self.setWindowTitle(f"{action_text}{TASK_TYPE_LABELS.get(task_type, '')}任务")
        self.setMinimumWidth(600)
        self.setModal(True)
        self.setStyleSheet(f"QDialog {{ background: {Palette.BG}; }}")
        self._build_ui()
        self._load_task()

    # ─── 构建 ─────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        # 用 objectName + 全局 QSS 上背景；裸 setStyleSheet 会传播到子控件，
        # 曾让页头徽标变成深底深字而消失。
        content.setObjectName("pageInner")
        form = QVBoxLayout(content)
        form.setContentsMargins(4, 0, 4, 0)
        form.setSpacing(12)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        title = QLabel(f"{TASK_TYPE_LABELS.get(self.task_type, '')}识别任务")
        title.setObjectName("sectionTitle")
        form.addWidget(title)

        subtitle = QLabel(self._subtitle())
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        form.addWidget(subtitle)

        self.name_edit = QLineEdit()
        if self.task_type == "pixel":
            self.name_edit.setPlaceholderText("可选，留空自动命名为“像素点 N”")
        else:
            self.name_edit.setPlaceholderText("可选，留空自动使用图片 / 文字名称")
        self._add_row(form, "任务名称", [self.name_edit])

        if self.task_type in ("image", "feature"):
            self.file_edit = QLineEdit()
            self.file_edit.setPlaceholderText("选择或粘贴图片路径...")
            browse_btn = QPushButton("浏览")
            browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            browse_btn.clicked.connect(self._browse_file)
            crop_btn = QPushButton("从窗口截取")
            crop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            crop_btn.setToolTip("在目标窗口上直接框选一块区域作为模板图片，无需提前准备图片")
            crop_btn.clicked.connect(self._crop_from_window)
            self._add_row(
                form, "图片文件", [self.file_edit, browse_btn, crop_btn], [1, 0, 0]
            )

            # 模板图片预览（点击放大）
            self.preview_label = _ImagePreview()
            self.preview_label.clicked.connect(self._open_image_preview)
            self._add_row(form, "图片预览", [self.preview_label])
            hint = QLabel("点击预览图可放大查看，确认是否为要识别的目标。")
            hint.setObjectName("caption")
            hint.setWordWrap(True)
            form.addWidget(hint)

            self._preview_timer = QTimer(self)
            self._preview_timer.setSingleShot(True)
            self._preview_timer.timeout.connect(self._update_preview)
            self.file_edit.textChanged.connect(
                lambda _text: self._preview_timer.start(200)
            )

        if self.task_type == "image":
            self.image_mode_combo = QComboBox()
            self._fill_combo(self.image_mode_combo, MATCH_MODE_LABELS)
            self._add_row(form, "匹配方式", [self.image_mode_combo])

            self.canny_container = QWidget()
            canny_layout = QHBoxLayout(self.canny_container)
            canny_layout.setContentsMargins(0, 0, 0, 0)
            canny_layout.setSpacing(8)
            self.canny_low_spin = QSpinBox()
            self.canny_low_spin.setRange(0, 255)
            self.canny_low_spin.setFixedWidth(90)
            self.canny_high_spin = QSpinBox()
            self.canny_high_spin.setRange(0, 255)
            self.canny_high_spin.setFixedWidth(90)
            canny_layout.addWidget(QLabel("低"))
            canny_layout.addWidget(self.canny_low_spin)
            canny_layout.addWidget(QLabel("高"))
            canny_layout.addWidget(self.canny_high_spin)
            canny_layout.addStretch(1)
            self._add_row(form, "边缘阈值", [self.canny_container])
            # canny_container 创建后再接信号，避免初始化时访问未创建的控件
            self.image_mode_combo.currentIndexChanged.connect(self._update_mode_rows)

        if self.task_type in ("image", "text"):
            self.threshold_slider = QSlider(Qt.Orientation.Horizontal)
            # 两种任务都允许 0~100：低对比 / 半透明模板的分数可能只有 0.4，
            # 手工调过的任务也可能低于 0.1。曾经给图片任务锁了下限 50，
            # 后来又改成 10，编辑时仍会把 0.05 静默抬到下限。
            self.threshold_slider.setRange(0, 100)
            self.threshold_value = QLabel("0.80")
            self.threshold_value.setObjectName("fieldLabel")
            self.threshold_value.setFixedWidth(46)
            self.threshold_value.setAlignment(Qt.AlignmentFlag.AlignRight)
            self.threshold_slider.valueChanged.connect(
                lambda v: self.threshold_value.setText(f"{v / 100:.2f}")
            )
            label = "OCR 置信度" if self.task_type == "text" else "匹配阈值"
            self._add_row(
                form, label, [self.threshold_slider, self.threshold_value], [1, 0]
            )

        if self.task_type == "feature":
            self.min_matches_spin = UnitSpinBox("个")
            self.min_matches_spin.setRange(4, 500)
            self._add_row(form, "最小特征点", [self.min_matches_spin])

        if self.task_type == "text":
            self.text_edit = QLineEdit()
            self.text_edit.setPlaceholderText("要识别的文字...")
            self._add_row(form, "识别文字", [self.text_edit])

            self.text_mode_combo = QComboBox()
            self._fill_combo(self.text_mode_combo, TEXT_MODE_LABELS)
            self._add_row(form, "匹配方式", [self.text_mode_combo])

        if self.task_type == "pixel":
            hint = QLabel(
                "像素点检测用“相对坐标 + 颜色”判断画面，比图片匹配更快，"
                "适合按钮亮起、血条颜色等颜色稳定的目标。"
            )
            hint.setObjectName("caption")
            hint.setWordWrap(True)
            form.addWidget(hint)

            self._pixel_points = []
            self.pixel_list = QListWidget()
            self.pixel_list.setIconSize(QSize(18, 18))
            self.pixel_list.setFixedHeight(120)
            self._add_row(form, "采样点", [self.pixel_list])

            pick_row = QWidget()
            pick_layout = QHBoxLayout(pick_row)
            pick_layout.setContentsMargins(0, 0, 0, 0)
            pick_layout.setSpacing(8)
            self.pixel_pick_btn = QPushButton("从窗口截图取色")
            self.pixel_pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pixel_pick_btn.setToolTip("打开目标窗口截图，在图上点击要检测的像素点")
            self.pixel_pick_btn.clicked.connect(self._pick_pixels)
            self.pixel_remove_btn = QPushButton("删除选中")
            self.pixel_remove_btn.setStyleSheet(button_stylesheet("ghost"))
            self.pixel_remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pixel_remove_btn.clicked.connect(self._remove_pixel_points)
            self.pixel_clear_btn = QPushButton("清空")
            self.pixel_clear_btn.setStyleSheet(button_stylesheet("ghost"))
            self.pixel_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pixel_clear_btn.clicked.connect(self._clear_pixel_points)
            pick_layout.addWidget(self.pixel_pick_btn)
            pick_layout.addWidget(self.pixel_remove_btn)
            pick_layout.addWidget(self.pixel_clear_btn)
            pick_layout.addStretch(1)
            self._add_row(form, "采样操作", [pick_row])

            rule_row = QWidget()
            rule_layout = QHBoxLayout(rule_row)
            rule_layout.setContentsMargins(0, 0, 0, 0)
            rule_layout.setSpacing(8)
            self.pixel_tol_spin = QSpinBox()
            self.pixel_tol_spin.setRange(0, 255)
            self.pixel_tol_spin.setValue(DEFAULT_PIXEL_TOL)
            self.pixel_tol_spin.setFixedWidth(90)
            self.pixel_tol_spin.setToolTip("每个颜色通道允许的最大误差，画面偏色/压缩时可适当调大")
            self.pixel_mode_combo = QComboBox()
            self._fill_combo(self.pixel_mode_combo, PIXEL_MODE_LABELS)
            rule_layout.addWidget(QLabel("颜色容差 ±"))
            rule_layout.addWidget(self.pixel_tol_spin)
            rule_layout.addSpacing(16)
            rule_layout.addWidget(QLabel("判断方式"))
            rule_layout.addWidget(self.pixel_mode_combo)
            rule_layout.addStretch(1)
            self._add_row(form, "检测规则", [rule_row])

            rule_hint = QLabel(
                "全部满足：所有采样点颜色都对才命中；任一满足：任意一个点对就命中。"
                "命中后默认点击第 1 个采样点，可用下方点击偏移微调。"
                "若目标窗口有硬件加速导致截图偏色，请在页面上把“截图方式”改为屏幕抓取。"
            )
            rule_hint.setObjectName("caption")
            rule_hint.setWordWrap(True)
            form.addWidget(rule_hint)

        self.action_combo = QComboBox()
        self._fill_combo(self.action_combo, ACTION_LABELS)
        self.action_combo.currentIndexChanged.connect(self._update_hold_visible)
        self._add_row(form, "识别后动作", [self.action_combo])

        self.hold_container = QWidget()
        hold_layout = QHBoxLayout(self.hold_container)
        hold_layout.setContentsMargins(0, 0, 0, 0)
        hold_layout.setSpacing(8)
        hold_label = QLabel("长按时长")
        hold_label.setObjectName("fieldLabel")
        hold_label.setFixedWidth(100)
        self.hold_spin = UnitSpinBox("ms")
        self.hold_spin.setRange(100, 10000)
        self.hold_spin.setFixedWidth(120)
        hold_layout.addWidget(hold_label)
        hold_layout.addWidget(self.hold_spin)
        hold_layout.addStretch(1)
        form.addWidget(self.hold_container)

        self.offset_x_spin = UnitSpinBox("px")
        self.offset_x_spin.setRange(-4000, 4000)
        self.offset_y_spin = UnitSpinBox("px")
        self.offset_y_spin.setRange(-4000, 4000)
        self._add_row(
            form, "点击偏移",
            [QLabel("X"), self.offset_x_spin, QLabel("Y"), self.offset_y_spin],
            [0, 1, 0, 1],
        )

        if self.task_type != "pixel":
            advanced = QLabel("高级选项")
            advanced.setObjectName("sectionTitle")
            advanced.setStyleSheet("font-size: 14px; margin-top: 6px;")
            form.addWidget(advanced)

            # 搜索区域
            self.region_combo = QComboBox()
            self.region_combo.addItem("整个窗口", "full")
            self.region_combo.addItem("自定义区域", "custom")
            self.region_pick_btn = QPushButton("框选区域")
            self.region_pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.region_pick_btn.setToolTip("打开目标窗口截图，直接拖动框选识别区域")
            self.region_pick_btn.clicked.connect(self._pick_region)
            self._add_row(
                form, "搜索区域", [self.region_combo, self.region_pick_btn], [1, 0]
            )

            self.region_container = QWidget()
            region_layout = QHBoxLayout(self.region_container)
            region_layout.setContentsMargins(0, 0, 0, 0)
            region_layout.setSpacing(6)
            self.region_spins = []
            for tip in ("X", "Y", "宽", "高"):
                region_layout.addWidget(QLabel(tip))
                spin = UnitSpinBox("%")
                spin.setRange(0, 100)
                spin.setFixedWidth(78)
                region_layout.addWidget(spin)
                self.region_spins.append(spin)
            region_layout.addStretch(1)
            self._add_row(form, "区域范围", [self.region_container])
            # 等 region_container 创建后再接信号，避免初始化过程中回调访问未创建的控件
            self.region_combo.currentIndexChanged.connect(self._update_region_visible)

        # 多尺度
        if self.task_type == "image":
            scale_row = QWidget()
            scale_layout = QHBoxLayout(scale_row)
            scale_layout.setContentsMargins(0, 0, 0, 0)
            scale_layout.setSpacing(8)
            self.scale_check = FlatCheckBox("启用")
            self.scale_check.toggled.connect(self._update_scale_enabled)
            self.scales_edit = QLineEdit()
            self.scales_edit.setPlaceholderText("例如 0.9, 0.95, 1.0, 1.05, 1.1")
            scale_layout.addWidget(self.scale_check)
            scale_layout.addWidget(self.scales_edit, 1)
            self._add_row(form, "多尺度匹配", [scale_row])

            self.mask_check = FlatCheckBox("忽略图片透明区域")
            self._add_row(form, "透明蒙版", [self.mask_check])

        # 匹配全部
        if self.task_type in ("image", "text"):
            all_row = QWidget()
            all_layout = QHBoxLayout(all_row)
            all_layout.setContentsMargins(0, 0, 0, 0)
            all_layout.setSpacing(8)
            self.find_all_check = FlatCheckBox("点击全部命中")
            self.find_all_check.toggled.connect(self._update_find_all_enabled)
            self.max_matches_spin = UnitSpinBox("个")
            self.max_matches_spin.setRange(1, 50)
            self.max_matches_spin.setFixedWidth(100)
            all_layout.addWidget(self.find_all_check)
            all_layout.addWidget(self.max_matches_spin)
            all_layout.addStretch(1)
            self._add_row(form, "多个结果", [all_row])

        if self.task_type == "text":
            hint = QLabel(
                "提示：文字识别默认使用 RapidOCR（首次运行会加载中英文模型），"
                "未安装时自动回退到 EasyOCR。OCR 较耗时，建议适当增大检测间隔。"
            )
            hint.setObjectName("caption")
            hint.setWordWrap(True)
            form.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        save_btn = QPushButton("保存")
        save_btn.setStyleSheet(button_stylesheet("accent"))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save)
        buttons.addWidget(save_btn)
        root.addLayout(buttons)

    def _subtitle(self):
        if self.task_type == "image":
            return ("在目标窗口内匹配模板图片；边缘/梯度模式抗模糊，多尺度可适应窗口缩放，"
                    "透明蒙版可忽略 PNG 的透明区域。")
        if self.task_type == "feature":
            return "使用 ORB 特征点匹配图片，适合目标有轻微旋转、缩放或遮挡的场景。"
        if self.task_type == "pixel":
            return ("通过“相对坐标 + 颜色”判断画面状态；坐标按窗口比例保存，"
                    "窗口分辨率变化后规则依然可用。")
        return "识别目标窗口内的文字，命中后按设定动作点击文字中心。"

    def _add_row(self, parent, label, widgets, stretches=None):
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel(label)
        lbl.setObjectName("fieldLabel")
        lbl.setFixedWidth(100)
        row.addWidget(lbl)
        for index, widget in enumerate(widgets):
            stretch = stretches[index] if stretches else 1
            row.addWidget(widget, stretch)
        parent.addLayout(row)

    @staticmethod
    def _fill_combo(combo, labels):
        for key, label in labels.items():
            combo.addItem(label, key)

    @staticmethod
    def _combo_value(combo):
        return combo.currentData()

    # ─── 数据 ─────────────────────────────────────
    def _load_task(self):
        task = self.task
        if hasattr(self, "name_edit"):
            self.name_edit.setText(str(task.get("name") or ""))
        if self.task_type in ("image", "feature"):
            self.file_edit.setText(task.get("path", ""))
            self._update_preview()
        if self.task_type == "image":
            idx = self.image_mode_combo.findData(task.get("match_mode", "standard"))
            self.image_mode_combo.setCurrentIndex(max(0, idx))
            self.canny_low_spin.setValue(int(task.get("canny_low", 60)))
            self.canny_high_spin.setValue(int(task.get("canny_high", 160)))
            scales = str(task.get("scales", "1.0") or "1.0")
            enabled = scales.strip() not in ("1.0", "1", "1.00")
            self.scale_check.setChecked(enabled)
            self.scales_edit.setText(scales if enabled else DEFAULT_SCALES)
            self._update_scale_enabled(enabled)
            self.mask_check.setChecked(bool(task.get("use_mask", True)))
        if self.task_type in ("image", "text"):
            value = int(round(float(task.get("threshold", 0.8)) * 100))
            self.threshold_slider.setValue(
                min(self.threshold_slider.maximum(), max(self.threshold_slider.minimum(), value))
            )
            self.threshold_value.setText(f"{self.threshold_slider.value() / 100:.2f}")
            find_all = bool(task.get("find_all", False))
            self.find_all_check.setChecked(find_all)
            self.max_matches_spin.setValue(int(task.get("max_matches", 5)))
            self._update_find_all_enabled(find_all)
        if self.task_type == "feature":
            self.min_matches_spin.setValue(int(task.get("min_matches", 12)))
        if self.task_type == "text":
            self.text_edit.setText(task.get("text", ""))
            idx = self.text_mode_combo.findData(task.get("match_mode", "contains"))
            self.text_mode_combo.setCurrentIndex(max(0, idx))
        if self.task_type == "pixel":
            self._pixel_points = [
                dict(point) for point in (task.get("points") or [])
                if isinstance(point, dict)
            ]
            tolerances = []
            for point in self._pixel_points:
                try:
                    tolerances.append(int(point.get("tol", DEFAULT_PIXEL_TOL)))
                except (TypeError, ValueError):
                    tolerances.append(DEFAULT_PIXEL_TOL)
            self.pixel_tol_spin.setValue(
                tolerances[0] if tolerances else DEFAULT_PIXEL_TOL
            )
            idx = self.pixel_mode_combo.findData(task.get("pixel_mode", "all"))
            self.pixel_mode_combo.setCurrentIndex(max(0, idx))
            self._refresh_pixel_points()

        if hasattr(self, "region_combo"):
            region = list(task.get("search_region") or [0.0, 0.0, 1.0, 1.0])
            custom = region != [0.0, 0.0, 1.0, 1.0]
            self.region_combo.setCurrentIndex(1 if custom else 0)
            if custom:
                for spin, value in zip(self.region_spins, region):
                    spin.setValue(int(round(float(value) * 100)))
            else:
                for spin, value in zip(self.region_spins, (0, 0, 100, 100)):
                    spin.setValue(value)
            self._update_region_visible()

        idx = self.action_combo.findData(task.get("action", "left"))
        self.action_combo.setCurrentIndex(max(0, idx))
        self.hold_spin.setValue(int(task.get("hold_ms", 300)))
        self.offset_x_spin.setValue(int(task.get("offset_x", 0)))
        self.offset_y_spin.setValue(int(task.get("offset_y", 0)))
        self._update_hold_visible()
        self._update_mode_rows()

    def _update_hold_visible(self):
        self.hold_container.setVisible(self._combo_value(self.action_combo) == "hold")

    def _update_mode_rows(self):
        if self.task_type != "image":
            return
        is_edge = self._combo_value(self.image_mode_combo) == "edge"
        self.canny_container.setVisible(is_edge)

    def _update_region_visible(self):
        self.region_container.setVisible(self._combo_value(self.region_combo) == "custom")

    def _update_scale_enabled(self, enabled):
        self.scales_edit.setEnabled(enabled)

    def _update_find_all_enabled(self, enabled):
        self.max_matches_spin.setEnabled(enabled)

    # ─── 像素点采样 ───────────────────────────────
    def _refresh_pixel_points(self):
        if not hasattr(self, "pixel_list"):
            return
        self.pixel_list.clear()
        for index, point in enumerate(self._pixel_points, 1):
            try:
                r, g, b = (int(c) for c in point.get("rgb", [])[:3])
                rx = float(point.get("rx", 0.0))
                ry = float(point.get("ry", 0.0))
            except (TypeError, ValueError):
                continue
            swatch = QPixmap(18, 18)
            swatch.fill(QColor(r, g, b))
            item = QListWidgetItem(
                f"#{index}  X {rx * 100:.2f}%  Y {ry * 100:.2f}%  "
                f"RGB({r},{g},{b})  #{r:02X}{g:02X}{b:02X}"
            )
            item.setIcon(swatch)
            self.pixel_list.addItem(item)

    def _pick_pixels(self):
        image = self._capture_target_window()
        if image is None:
            return
        dialog = PixelPickDialog(
            image, self._pixel_points, self.pixel_tol_spin.value(), self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._pixel_points = dialog.points()
            self._refresh_pixel_points()

    def _remove_pixel_points(self):
        rows = sorted(
            {index.row() for index in self.pixel_list.selectedIndexes()}, reverse=True
        )
        for row in rows:
            if 0 <= row < len(self._pixel_points):
                del self._pixel_points[row]
        self._refresh_pixel_points()

    def _clear_pixel_points(self):
        self._pixel_points = []
        self._refresh_pixel_points()

    # ─── 可视化选择（框选区域 / 从窗口截取模板） ──
    def _target_hwnd(self):
        page = self.parent()
        if page is None:
            return 0
        if hasattr(page, "ensure_window_valid"):
            return int(page.ensure_window_valid() or 0)
        if hasattr(page, "get_window_hwnd"):
            return int(page.get_window_hwnd() or 0)
        return 0

    def _capture_target_window(self):
        hwnd = self._target_hwnd()
        if not hwnd:
            QMessageBox.information(self, "提示", "请先在主界面选择目标窗口。")
            return None
        if not is_window_valid(hwnd):
            QMessageBox.warning(self, "提示", "目标窗口已关闭，请刷新窗口列表。")
            return None
        page = self.parent()
        method = page.get_capture_method() if hasattr(page, "get_capture_method") else "auto"
        capture = WindowCapture(hwnd, method)
        image = capture.capture()
        if image is None:
            QMessageBox.warning(
                self, "错误", f"无法捕获窗口截图：{capture.last_error or '未知错误'}"
            )
            return None
        return image

    def _pick_region(self):
        image = self._capture_target_window()
        if image is None:
            return
        initial = None
        if self._combo_value(self.region_combo) == "custom":
            values = [spin.value() / 100.0 for spin in self.region_spins]
            if values[2] > 0 and values[3] > 0:
                initial = values
        dialog = RegionSelectDialog(
            image,
            "在目标窗口截图上按住鼠标左键拖动，框选要识别的区域。",
            self,
            initial_region=initial,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        region = dialog.region()
        if not region:
            return
        index = self.region_combo.findData("custom")
        self.region_combo.setCurrentIndex(max(0, index))
        for spin, value in zip(self.region_spins, region):
            spin.setValue(int(round(value * 100)))
        self._update_region_visible()

    def _crop_from_window(self):
        image = self._capture_target_window()
        if image is None:
            return
        dialog = RegionSelectDialog(
            image, "在目标窗口截图上拖动框选要作为模板的图片区域。", self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        region = dialog.region()
        if not region:
            return
        height, width = image.shape[:2]
        x, y, rw, rh = region
        x1 = max(0, min(width - 1, int(round(x * width))))
        y1 = max(0, min(height - 1, int(round(y * height))))
        x2 = min(width, max(x1 + 1, int(round((x + rw) * width))))
        y2 = min(height, max(y1 + 1, int(round((y + rh) * height))))
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            QMessageBox.warning(self, "提示", "框选区域太小，请重新框选。")
            return

        dest_dir = TEMPLATES_DIR / "picked"
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            stem = self.name_edit.text().strip() if hasattr(self, "name_edit") else ""
            stem = re.sub(r'[\\/:*?"<>|]+', "_", stem)[:40].strip() or "截取"
            file_path = dest_dir / (
                f"{stem}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}.png"
            )
            from PIL import Image

            Image.fromarray(crop[:, :, ::-1]).save(str(file_path))
        except Exception as e:
            QMessageBox.warning(self, "错误", f"保存截取图片失败：{e}")
            return
        # 记录本次截取生成的文件：用户取消对话框时删除，避免永远留在磁盘上
        self._temp_picked = getattr(self, "_temp_picked", [])
        self._temp_picked.append(file_path)
        self.file_edit.setText(str(file_path))
        self._update_preview()

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "",
            "图片 (*.png *.jpg *.jpeg *.bmp *.webp);;所有文件 (*.*)"
        )
        if path:
            self.file_edit.setText(path)
            self._update_preview()

    def _update_preview(self):
        """根据当前文件路径刷新模板图片预览。"""
        if hasattr(self, "preview_label"):
            self.preview_label.set_source_path(self.file_edit.text())

    def _open_image_preview(self):
        if not hasattr(self, "preview_label"):
            return
        pixmap = self.preview_label.source_pixmap()
        if pixmap.isNull():
            QMessageBox.information(self, "提示", "请先选择一张模板图片。")
            return
        path_text = self.file_edit.text().strip().strip('"')
        title = f"模板图片预览：{Path(path_text).name}" if path_text else "模板图片预览"
        ImagePreviewDialog(pixmap, title, self).exec()

    def _save(self):
        custom_name = self.name_edit.text().strip() if hasattr(self, "name_edit") else ""
        if self.task_type in ("image", "feature"):
            path = self.file_edit.text().strip().strip('"')
            if not path or not _is_file(path):
                QMessageBox.warning(self, "提示", "请选择有效的图片文件。")
                return
            self.task["path"] = path
            self.task["name"] = custom_name or Path(path).stem
            if self.task_type == "image":
                self.task["match_mode"] = self._combo_value(self.image_mode_combo)
                self.task["threshold"] = self.threshold_slider.value() / 100.0
                if self.scale_check.isChecked():
                    self.task["scales"] = self.scales_edit.text().strip() or DEFAULT_SCALES
                else:
                    self.task["scales"] = "1.0"
                self.task["canny_low"] = self.canny_low_spin.value()
                self.task["canny_high"] = self.canny_high_spin.value()
                self.task["use_mask"] = self.mask_check.isChecked()
            else:
                self.task["min_matches"] = self.min_matches_spin.value()
        elif self.task_type == "pixel":
            if not self._pixel_points:
                QMessageBox.warning(self, "提示", "请先从窗口截图取色，至少采样 1 个像素点。")
                return
            tolerance = self.pixel_tol_spin.value()
            points = [dict(point, tol=tolerance) for point in self._pixel_points]
            self.task["points"] = points
            self.task["pixel_mode"] = self._combo_value(self.pixel_mode_combo)
            self.task["name"] = custom_name or f"像素点 {len(points)}"
        else:
            text = self.text_edit.text().strip()
            if not text:
                QMessageBox.warning(self, "提示", "请输入要识别的文字。")
                return
            mode = self._combo_value(self.text_mode_combo)
            if mode == "regex":
                try:
                    re.compile(text)
                except re.error as e:
                    QMessageBox.warning(self, "提示", f"正则表达式无效：{e}")
                    return
            self.task["text"] = text
            self.task["name"] = custom_name or text
            self.task["match_mode"] = mode
            self.task["threshold"] = self.threshold_slider.value() / 100.0

        if self.task_type in ("image", "text"):
            self.task["find_all"] = self.find_all_check.isChecked()
            self.task["max_matches"] = self.max_matches_spin.value()

        if hasattr(self, "region_combo"):
            if self._combo_value(self.region_combo) == "custom":
                values = [spin.value() / 100.0 for spin in self.region_spins]
                # 起点最多 99%，宽/高自动收进剩余范围，避免出现退化成一条线的区域
                values[0] = min(0.99, max(0.0, values[0]))
                values[1] = min(0.99, max(0.0, values[1]))
                values[2] = min(max(0.01, values[2]), 1.0 - values[0])
                values[3] = min(max(0.01, values[3]), 1.0 - values[1])
                self.task["search_region"] = values
            else:
                self.task["search_region"] = [0.0, 0.0, 1.0, 1.0]

        self.task["action"] = self._combo_value(self.action_combo)
        self.task["hold_ms"] = self.hold_spin.value()
        self.task["offset_x"] = self.offset_x_spin.value()
        self.task["offset_y"] = self.offset_y_spin.value()
        self.task = normalize_task(self.task)
        # 保存成功，本次截取产生的临时图片就变成正式模板，不再清理
        self._temp_picked = []
        self._stop_preview_timer()
        self.accept()

    def reject(self):
        # 用户取消：把这次“从窗口截取”生成、但没被采用的图片删掉，
        # 否则反复框选会在 templates/picked 里堆一堆无用文件
        self._stop_preview_timer()
        self._cleanup_temp_picked()
        super().reject()

    def _stop_preview_timer(self):
        timer = getattr(self, "_preview_timer", None)
        if timer is not None:
            timer.stop()

    def _cleanup_temp_picked(self):
        for path in getattr(self, "_temp_picked", []) or []:
            try:
                Path(path).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        self._temp_picked = []


class MatcherPage(QWidget):
    startClicked = Signal()
    stopClicked = Signal()
    pauseClicked = Signal()
    tasksChanged = Signal()
    settingsChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("matcherPage")
        self._tasks = []
        self._updating_items = False
        self._running = False
        self._paused = False
        self._selected_title = ""
        self._selected_class = ""
        self._icon_cache = {}
        self._build_ui()

    # ─── 构建 ─────────────────────────────────────
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        # 用 objectName + 全局 QSS 上背景；裸 setStyleSheet 会传播到子控件，
        # 曾让页头徽标变成深底深字而消失。
        content.setObjectName("pageInner")
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        header = QVBoxLayout()
        header.setSpacing(4)
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        title = QLabel("识图点击")
        title.setObjectName("pageTitle")
        top_row.addWidget(title)
        self.badge = QLabel("BACKGROUND")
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
        subtitle = QLabel("选定一个后台窗口，只识别该窗口内容并后台点击，不抢鼠标、不影响你做别的事")
        subtitle.setObjectName("pageSubtitle")
        header.addWidget(subtitle)
        root.addLayout(header)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_matches = self._make_stat_card(stats_row, "命中次数", "0", Palette.CYAN)
        self._stat_tasks = self._make_stat_card(stats_row, "识别任务", "0", Palette.PURPLE)
        self._stat_progress = self._make_stat_card(stats_row, "循环进度", "0/∞", Palette.ORANGE)
        # 三张卡等宽铺满，避免窗口变窄时最后一张被右侧裁切。
        stats_row.setStretch(0, 1)
        stats_row.setStretch(1, 1)
        stats_row.setStretch(2, 1)
        root.addLayout(stats_row)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(20, 14, 20, 14)
        settings_layout.setSpacing(10)

        window_row = QHBoxLayout()
        window_row.setSpacing(10)
        window_label = QLabel("目标窗口")
        window_label.setObjectName("fieldLabel")
        window_label.setFixedWidth(60)
        window_row.addWidget(window_label)
        self.window_combo = QComboBox()
        self.window_combo.setMinimumWidth(260)
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        window_row.addWidget(self.window_combo, 1)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_windows)
        window_row.addWidget(self.refresh_btn)
        self.test_capture_btn = QPushButton("测试截图")
        self.test_capture_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_capture_btn.clicked.connect(self._preview_capture)
        window_row.addWidget(self.test_capture_btn)
        self.real_time_btn = QPushButton("实时预览")
        self.real_time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.real_time_btn.clicked.connect(self._show_real_time_window)
        window_row.addWidget(self.real_time_btn)
        self.window_state = QLabel("未选择")
        self.window_state.setObjectName("caption")
        self.window_state.setFixedWidth(70)
        window_row.addWidget(self.window_state)
        settings_layout.addLayout(window_row)

        option_row = QHBoxLayout()
        option_row.setSpacing(10)
        capture_label = QLabel("截图方式")
        capture_label.setObjectName("fieldLabel")
        option_row.addWidget(capture_label)
        self.capture_combo = QComboBox()
        self._fill_combo(self.capture_combo, CAPTURE_METHODS)
        # 可伸缩而非固定宽度：导航展开后内容区变窄，固定宽会把整行撑出视口。
        self.capture_combo.setMinimumWidth(175)
        self.capture_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.capture_combo.currentIndexChanged.connect(
            lambda _v: self.settingsChanged.emit()
        )
        option_row.addWidget(self.capture_combo, 2)

        click_label = QLabel("点击方式")
        click_label.setObjectName("fieldLabel")
        option_row.addWidget(click_label)
        self.click_combo = QComboBox()
        self._fill_combo(self.click_combo, CLICK_METHODS)
        self.click_combo.setMinimumWidth(140)
        self.click_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.click_combo.currentIndexChanged.connect(
            lambda _v: self.settingsChanged.emit()
        )
        option_row.addWidget(self.click_combo, 1)

        option_row.addSpacing(6)
        interval_label = QLabel("检测间隔")
        interval_label.setObjectName("fieldLabel")
        option_row.addWidget(interval_label)
        self.interval_spin = UnitSpinBox("ms")
        self.interval_spin.setRange(50, 5000)
        self.interval_spin.setValue(500)
        self.interval_spin.setFixedWidth(120)
        option_row.addWidget(self.interval_spin)

        option_row.addSpacing(6)
        loop_label = QLabel("循环次数")
        loop_label.setObjectName("fieldLabel")
        option_row.addWidget(loop_label)
        self.loops_spin = UnitSpinBox("轮")
        self.loops_spin.setRange(0, 9999)
        self.loops_spin.setSpecialValueText("无限")
        self.loops_spin.setValue(0)
        self.loops_spin.setFixedWidth(120)
        option_row.addWidget(self.loops_spin)
        settings_layout.addLayout(option_row)

        hint = QLabel(
            "按列表顺序执行任务；每轮重新截取目标窗口，命中后后台发送点击。"
            "循环 0 表示一直运行。窗口最小化时建议先还原。"
        )
        hint.setObjectName("caption")
        hint.setWordWrap(True)
        settings_layout.addWidget(hint)
        root.addWidget(settings_card)

        task_card = QFrame()
        task_card.setObjectName("card")
        task_layout = QVBoxLayout(task_card)
        task_layout.setContentsMargins(16, 12, 16, 12)
        task_layout.setSpacing(8)

        task_header = QHBoxLayout()
        task_header.setSpacing(8)
        task_title = QLabel("识别任务")
        task_title.setObjectName("sectionTitle")
        task_header.addWidget(task_title)
        task_header.addStretch(1)
        self.add_image_btn = self._make_add_button("+ 图片", "image")
        self.add_feature_btn = self._make_add_button("+ 特征点", "feature")
        self.add_text_btn = self._make_add_button("+ 文字", "text")
        self.add_pixel_btn = self._make_add_button("+ 像素点", "pixel")
        task_header.addWidget(self.add_image_btn)
        task_header.addWidget(self.add_feature_btn)
        task_header.addWidget(self.add_text_btn)
        task_header.addWidget(self.add_pixel_btn)
        task_layout.addLayout(task_header)

        self.task_list = QListWidget()
        self.task_list.setMinimumHeight(160)
        self.task_list.setIconSize(QSize(44, 44))
        self.task_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.task_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.task_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.task_list.setStyleSheet(f"""
            QListWidget {{
                background: {Palette.BG_INPUT};
                border: 1px solid {Palette.BORDER};
                border-radius: 10px;
                padding: 6px;
                color: {Palette.TEXT};
            }}
            QListWidget::item {{
                background: {Palette.SURFACE};
                border: 1px solid {Palette.BORDER_SOFT};
                border-radius: 8px;
                padding: 8px 10px;
                margin: 2px 0;
                color: {Palette.TEXT};
            }}
            QListWidget::item:hover {{
                background: {Palette.SURFACE_HOVER};
                border-color: {Palette.BORDER_STRONG};
            }}
            QListWidget::item:selected {{
                background: {Palette.SELECTION};
                border-color: {Palette.ACCENT};
                color: {Palette.TEXT_STRONG};
            }}
            QListWidget::indicator {{
                width: 16px;
                height: 16px;
                border: 1px solid {Palette.BORDER_STRONG};
                border-radius: 4px;
                background: {Palette.BG_INPUT};
            }}
            QListWidget::indicator:checked {{
                background: {Palette.ACCENT};
                border-color: {Palette.ACCENT};
            }}
        """)
        self.task_list.itemChanged.connect(self._on_item_changed)
        self.task_list.itemDoubleClicked.connect(lambda _item: self._edit_selected())
        self.task_list.itemSelectionChanged.connect(self._update_buttons)
        task_layout.addWidget(self.task_list, 1)

        task_footer = QHBoxLayout()
        task_footer.setSpacing(8)
        footer_hint = QLabel("勾选启用，双击任务可编辑")
        footer_hint.setObjectName("caption")
        task_footer.addWidget(footer_hint)
        task_footer.addStretch(1)
        self.export_btn = QPushButton("导出方案")
        self.export_btn.setStyleSheet(button_stylesheet("ghost"))
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.setToolTip("把所有识别任务（含图片）打包成一个文件，方便分享给别人")
        self.export_btn.clicked.connect(self._export_profile)
        self.import_btn = QPushButton("导入方案")
        self.import_btn.setStyleSheet(button_stylesheet("ghost"))
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.setToolTip("加载别人分享的识图方案文件，可直接追加或替换当前任务")
        self.import_btn.clicked.connect(self._import_profile)
        self.edit_btn = QPushButton("编辑")
        self.edit_btn.clicked.connect(self._edit_selected)
        self.preview_btn = QPushButton("预览图片")
        self.preview_btn.setStyleSheet(button_stylesheet("ghost"))
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.setToolTip("查看所选任务用于识别的模板图片")
        self.preview_btn.clicked.connect(self._preview_selected_image)
        self.delete_btn = QPushButton("删除")
        self.delete_btn.setStyleSheet(button_stylesheet("danger"))
        self.delete_btn.clicked.connect(self._delete_selected)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setStyleSheet(button_stylesheet("ghost"))
        self.clear_btn.clicked.connect(self._clear_tasks)
        task_footer.addWidget(self.export_btn)
        task_footer.addWidget(self.import_btn)
        task_footer.addWidget(self.edit_btn)
        task_footer.addWidget(self.preview_btn)
        task_footer.addWidget(self.delete_btn)
        task_footer.addWidget(self.clear_btn)
        task_layout.addLayout(task_footer)
        root.addWidget(task_card, 2)

        action_bar = QFrame()
        action_bar.setObjectName("actionBar")
        btn_layout = QHBoxLayout(action_bar)
        btn_layout.setContentsMargins(20, 10, 20, 10)
        btn_layout.setSpacing(10)
        self.start_btn = QPushButton("  ▶  开始识别")
        self.start_btn.setStyleSheet(button_stylesheet("success"))
        self.start_btn.setMinimumHeight(38)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.startClicked.emit)
        btn_layout.addWidget(self.start_btn)
        self.stop_btn = QPushButton("  ⏹  停止")
        self.stop_btn.setStyleSheet(button_stylesheet("danger"))
        self.stop_btn.setMinimumHeight(38)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(self.stopClicked.emit)
        btn_layout.addWidget(self.stop_btn)

        log_card = QFrame()
        log_card.setObjectName("card")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 10, 16, 10)
        log_layout.setSpacing(6)
        log_title = QLabel("运行日志")
        log_title.setObjectName("sectionTitle")
        log_layout.addWidget(log_title)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(60)
        log_layout.addWidget(self.log_text)
        root.addWidget(log_card, 1)
        outer.addWidget(action_bar)

        self.interval_spin.valueChanged.connect(lambda _v: self.settingsChanged.emit())
        self.loops_spin.valueChanged.connect(lambda _v: self.settingsChanged.emit())
        self.refresh_windows()
        self._update_buttons()

    def _make_add_button(self, text, task_type):
        btn = QPushButton(text)
        btn.setStyleSheet(button_stylesheet("ghost"))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _checked=False, t=task_type: self._add_task(t))
        return btn

    def _make_stat_card(self, parent, title, value, color):
        card = QFrame()
        card.setObjectName("statCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(card)
        layout.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("statTitle")
        layout.addWidget(t)
        v = QLabel(value)
        v.setObjectName("statValue")
        v.setStyleSheet(f"QLabel {{ color: {color}; }}")
        layout.addWidget(v)
        parent.addWidget(card)
        return v

    @staticmethod
    def _fill_combo(combo, labels):
        for key, label in labels.items():
            combo.addItem(label, key)

    # ─── 窗口选择 ─────────────────────────────────
    def refresh_windows(self):
        current = self.get_window_hwnd()
        self.window_combo.blockSignals(True)
        try:
            self.window_combo.clear()
            self.window_combo.addItem("（未选择窗口）", 0)
            selected_index = 0
            for info in list_windows():
                self.window_combo.addItem(info.display, info.hwnd)
                index = self.window_combo.count() - 1
                self.window_combo.setItemData(index, info.title, Qt.ItemDataRole.UserRole + 1)
                self.window_combo.setItemData(index, info.class_name, Qt.ItemDataRole.UserRole + 2)
                if info.hwnd == current:
                    selected_index = index
            self.window_combo.setCurrentIndex(selected_index)
        finally:
            self.window_combo.blockSignals(False)
        self._update_window_state()

    def get_window_hwnd(self):
        if not hasattr(self, "window_combo"):
            return 0
        return int(self.window_combo.currentData() or 0)

    def get_window_title(self):
        if not hasattr(self, "window_combo"):
            return getattr(self, "_selected_title", "")
        index = self.window_combo.currentIndex()
        if index <= 0:
            return getattr(self, "_selected_title", "")
        return str(self.window_combo.itemData(index, Qt.ItemDataRole.UserRole + 1) or "")

    def get_window_class(self):
        if not hasattr(self, "window_combo"):
            return getattr(self, "_selected_class", "")
        index = self.window_combo.currentIndex()
        if index <= 0:
            return getattr(self, "_selected_class", "")
        return str(self.window_combo.itemData(index, Qt.ItemDataRole.UserRole + 2) or "")

    def _remember_window(self):
        self._selected_title = self.get_window_title()
        self._selected_class = self.get_window_class()

    def set_window_by_title(self, title, class_name=""):
        title = (title or "").strip()
        class_name = (class_name or "").strip()
        if not title and not class_name:
            self.window_combo.blockSignals(True)
            try:
                self.window_combo.setCurrentIndex(0)
            finally:
                self.window_combo.blockSignals(False)
            self._selected_title = ""
            self._selected_class = ""
            self._update_window_state()
            return
        best = 0
        best_score = 0
        for index in range(1, self.window_combo.count()):
            item_title = str(self.window_combo.itemData(index, Qt.ItemDataRole.UserRole + 1) or "")
            item_class = str(self.window_combo.itemData(index, Qt.ItemDataRole.UserRole + 2) or "")
            score = 0
            if title:
                if item_title == title:
                    score += 100
                elif title in item_title:
                    score += 50
                elif item_title and item_title in title:
                    score += 30
            if class_name and item_class == class_name:
                # 类名比标题稳定（浏览器标签页标题会变化），优先同类名窗口
                score += 200
            if score > best_score:
                best_score = score
                best = index
        # 程序化恢复选择时屏蔽信号：避免把“暂时找不到窗口”误判成用户取消选择，
        # 也避免在加载配置时反过来触发保存。
        self.window_combo.blockSignals(True)
        try:
            self.window_combo.setCurrentIndex(best)
        finally:
            self.window_combo.blockSignals(False)
        if best:
            self._selected_title = str(
                self.window_combo.itemData(best, Qt.ItemDataRole.UserRole + 1) or ""
            )
            self._selected_class = str(
                self.window_combo.itemData(best, Qt.ItemDataRole.UserRole + 2) or ""
            )
        else:
            self._selected_title = title
            self._selected_class = class_name
        self._update_window_state()

    def get_capture_method(self):
        return self.capture_combo.currentData() or "auto"

    def set_capture_method(self, method):
        index = self.capture_combo.findData(method or "auto")
        self.capture_combo.blockSignals(True)
        self.capture_combo.setCurrentIndex(max(0, index))
        self.capture_combo.blockSignals(False)

    def ensure_window_valid(self):
        """返回一个可用的窗口句柄；失效时按标题/类名重新查找。"""
        hwnd = self.get_window_hwnd()
        if hwnd and is_window_valid(hwnd):
            return hwnd
        # 组合框可能已被刷成“未选择”，此时用最近一次记住的标题/类名找回
        title = self.get_window_title() or self._selected_title
        class_name = self.get_window_class() or self._selected_class
        self.refresh_windows()
        self.set_window_by_title(title, class_name)
        hwnd = self.get_window_hwnd()
        return hwnd if hwnd and is_window_valid(hwnd) else 0

    def get_click_method(self):
        return self.click_combo.currentData() or "background"

    def set_click_method(self, method):
        index = self.click_combo.findData(method or "background")
        self.click_combo.blockSignals(True)
        self.click_combo.setCurrentIndex(max(0, index))
        self.click_combo.blockSignals(False)

    def _on_window_changed(self, _index):
        if self.window_combo.currentIndex() <= 0:
            # 用户主动选择“未选择”时，必须清掉记忆的窗口，
            # 否则启动时 ensure_window_valid 会把旧窗口又找回来。
            self._selected_title = ""
            self._selected_class = ""
        else:
            self._remember_window()
        self._update_window_state()
        self.settingsChanged.emit()

    def _update_window_state(self):
        if not hasattr(self, "window_state"):
            return
        hwnd = self.get_window_hwnd()
        if not hwnd:
            self.window_state.setText("未选择")
            self.window_state.setStyleSheet(f"color: {Palette.TEXT_MUTED};")
        elif is_window_valid(hwnd):
            self.window_state.setText("● 已连接")
            self.window_state.setStyleSheet(f"color: {Palette.RUNNING};")
        else:
            self.window_state.setText("● 已关闭")
            self.window_state.setStyleSheet(f"color: {Palette.DANGER};")
        self._update_buttons()

    def _preview_capture(self):
        # 获取当前选定的窗口句柄并捕获截图
        hwnd = self.get_window_hwnd()
        if not hwnd:
            QMessageBox.information(
                self, "提示", "请先在匹配任务中选择目标窗口。"
            )
            return
        
        # 检查窗口是否有效
        if not is_window_valid(hwnd):
            QMessageBox.warning(
                self, "提示", "目标窗口已关闭，请刷新窗口列表。"
            )
            return
        
        # 捕获窗口图像
        capture = WindowCapture(hwnd, self.get_capture_method())
        image = capture.capture()
        if image is None:
            QMessageBox.warning(
                self, "错误", f"无法捕获窗口截图：{capture.last_error or '未知错误'}"
            )
            return
        
        # 显示截图 - 直接传入原始 BGR 数组，由 ImagePreviewDialog 负责转 RGB
        ImagePreviewDialog(image, "截图", self).exec()

    def _show_real_time_window(self):
        # 显示实时预览窗口
        window = getattr(self, "_real_time_window", None)
        if window is None:
            window = RealTimePreviewWindow(self)
            # closeEvent 里会自己清空引用；destroyed 只作为兜底（页面销毁时）
            window.destroyed.connect(self._on_real_time_window_destroyed)
            self._real_time_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def _on_real_time_window_destroyed(self, *_args):
        self._real_time_window = None

    # ─── 方案导入 / 导出（方便分享） ────────────────
    PROFILE_KIND = "matcher_profile"

    def export_profile(self, file_path):
        """把当前识别任务（图片内嵌为 base64）和参数写入一个 JSON 文件。"""
        file_path = Path(file_path)
        tasks = self.get_tasks()
        assets = {}
        used_names = set()
        exported_tasks = []

        for task in tasks:
            task = copy.deepcopy(task)
            task["match_count"] = 0
            source = str(task.get("path") or "").strip()
            if task.get("type") in ("image", "feature") and source:
                source_path = Path(source)
                if _is_file(source_path):
                    suffix = source_path.suffix.lower() or ".png"
                    name = source_path.name
                    serial = 1
                    while name in used_names:
                        serial += 1
                        name = f"{source_path.stem}_{serial}{suffix}"
                    used_names.add(name)
                    try:
                        assets[name] = base64.b64encode(
                            source_path.read_bytes()
                        ).decode("ascii")
                        task["path"] = "assets/" + name
                    except OSError:
                        # 图片读不出来就保留原路径，导入方仍可手工指认
                        pass
            exported_tasks.append(task)

        profile = {
            "app": "FunctionMouse",
            "kind": self.PROFILE_KIND,
            "version": 1,
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "settings": {
                "interval_ms": self.get_interval(),
                "loops": self.get_loops(),
                "capture_method": self.get_capture_method(),
                "click_method": self.get_click_method(),
                "window_title": self.get_window_title(),
                "window_class": self.get_window_class(),
            },
            "tasks": exported_tasks,
            "assets": assets,
        }
        file_path.write_text(
            json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return len(exported_tasks), len(assets)

    def import_profile(self, file_path, mode="append"):
        """读取方案文件；图片会解包到 templates/shared 下并自动改写任务路径。"""
        payload = json.loads(Path(file_path).read_text(encoding="utf-8-sig"))

        if isinstance(payload, list):
            raw_tasks, settings, assets = payload, {}, {}
        elif isinstance(payload, dict):
            raw_tasks = payload.get("tasks")
            if raw_tasks is None:
                raw_tasks = payload.get("match_tasks") or []
            settings = payload.get("settings") or {}
            assets = payload.get("assets") or {}
        else:
            raise ValueError("无法识别的方案文件格式")

        if not isinstance(raw_tasks, list):
            raise ValueError("方案文件中的任务列表格式不正确")
        if not isinstance(settings, dict):
            settings = {}
        if not isinstance(assets, dict):
            assets = {}

        # 解包内嵌图片
        asset_paths = {}
        if assets:
            dest_dir = TEMPLATES_DIR / "shared" / (
                time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
            )
            dest_dir.mkdir(parents=True, exist_ok=True)
            for name, data in assets.items():
                if not isinstance(data, str):
                    continue
                safe_name = Path(str(name)).name
                if not safe_name:
                    continue
                try:
                    # validate=True：被截断 / 篡改的 base64 会被直接拒绝，
                    # 否则会写出一张永远读不出来的模板图，直到识别时才报错
                    raw_bytes = base64.b64decode(data, validate=True)
                except (ValueError, TypeError):
                    continue
                if not raw_bytes:
                    continue
                target = dest_dir / safe_name
                try:
                    target.write_bytes(raw_bytes)
                except OSError:
                    continue
                asset_paths[safe_name] = str(target)

        if assets and not asset_paths:
            # 所有图片都解码失败：不要把空目录留在 templates/shared 里
            try:
                dest_dir.rmdir()
            except OSError:
                pass

        imported = []
        missing_images = 0
        for raw in raw_tasks:
            if not isinstance(raw, dict):
                continue
            explicit_name = str(raw.get("name") or "").strip()
            task = normalize_task(copy.deepcopy(raw))
            stored = str(task.get("path") or "")
            if stored:
                key = stored[len("assets/"):] if stored.startswith("assets/") else stored
                key = Path(key).name
                if key in asset_paths:
                    task["path"] = asset_paths[key]
                    # 保留方案里的原始任务名，只有名字为空时才用文件名兜底
                    if explicit_name:
                        task["name"] = explicit_name
                    else:
                        task["name"] = Path(task["path"]).stem
                elif task.get("type") in ("image", "feature"):
                    # 方案里的路径可能包含 NUL / 非法字符，Path.is_file() 会抛
                    # ValueError；这里不能让整个导入流程中断（否则图片已经
                    # 解包出来，任务却没导入）。
                    if not _is_file(stored):
                        missing_images += 1
            # 导入的任务从 0 开始统计，不要继承方案文件里的历史命中数
            task["match_count"] = 0
            imported.append(task)

        if mode == "replace":
            self.set_tasks(imported)
        else:
            # 追加导入时保留已有任务的命中统计，否则导入一次就全部清零
            self.set_tasks(self.get_tasks() + imported, keep_counts=True)

        # 应用随方案保存的参数（缺失或非法值时忽略）
        try:
            if "interval_ms" in settings:
                self.set_interval(int(settings["interval_ms"]))
        except (TypeError, ValueError):
            pass
        try:
            if "loops" in settings:
                self.set_loops(int(settings["loops"]))
        except (TypeError, ValueError):
            pass
        if settings.get("capture_method"):
            self.set_capture_method(str(settings["capture_method"]))
        if settings.get("click_method"):
            self.set_click_method(str(settings["click_method"]))

        self.tasksChanged.emit()
        self.settingsChanged.emit()
        return len(imported), missing_images

    def _export_profile(self):
        if not self._tasks:
            QMessageBox.information(self, "提示", "当前没有识别任务可导出。")
            return
        default_path = str(
            Path.home() / f"识图方案_{time.strftime('%Y%m%d_%H%M%S')}.json"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "导出识图方案", default_path, "识图方案 (*.json)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            task_count, asset_count = self.export_profile(path)
        except Exception as e:
            QMessageBox.warning(self, "导出失败", f"无法导出方案：{e}")
            logging.warning(f"导出识图方案失败: {e}")
            return
        QMessageBox.information(
            self,
            "导出成功",
            f"已导出 {task_count} 个任务、{asset_count} 张图片。\n\n"
            f"文件位置：\n{path}\n\n"
            "把这个文件发给别人，对方点击“导入方案”即可直接使用。",
        )
        logging.info(f"识图方案已导出: {path}（{task_count} 个任务）")

    def _import_profile(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入识图方案", str(Path.home()), "识图方案 (*.json);;所有文件 (*.*)"
        )
        if not path:
            return

        mode = "append"
        if self._tasks:
            box = QMessageBox(self)
            box.setWindowTitle("导入方式")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("当前已有识别任务，如何处理导入的方案？")
            box.setInformativeText("追加：保留现有任务并添加导入的任务\n替换：清空现有任务后只保留导入的任务")
            append_btn = box.addButton("追加", QMessageBox.ButtonRole.AcceptRole)
            replace_btn = box.addButton("替换", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is replace_btn:
                mode = "replace"
            elif box.clickedButton() is not append_btn:
                return

        try:
            count, missing = self.import_profile(path, mode=mode)
        except Exception as e:
            QMessageBox.warning(self, "导入失败", f"无法导入方案：{e}")
            logging.warning(f"导入识图方案失败: {e}")
            return

        message = f"已导入 {count} 个识别任务。"
        if missing:
            message += (
                f"\n\n其中 {missing} 个任务引用的图片未包含在文件内，"
                "请双击对应任务重新选择图片。"
            )
        QMessageBox.information(self, "导入成功", message)
        logging.info(f"识图方案已导入: {path}（{count} 个任务，模式={mode}）")

    # ─── 任务管理 ─────────────────────────────────
    def get_tasks(self):
        return copy.deepcopy(self._tasks)

    def set_tasks(self, tasks, keep_counts=False):
        cleaned = []
        seen = set()
        previous = {t["id"]: t.get("match_count", 0) for t in self._tasks}
        for raw in tasks or []:
            task = normalize_task(raw)
            if task["id"] in seen:
                # 重复 ID 会让 _selected_index 永远只找到第一个任务，
                # 删除 / 编辑 / 预览就会作用到错误的那一条。
                task["id"] = ""
                task = normalize_task(task)
            seen.add(task["id"])
            if keep_counts:
                # 已存在的任务沿用内存里的计数；新任务使用文件里的计数
                # （启动时 self._tasks 还是空的，这样才能恢复上次的命中数）。
                task["match_count"] = int(
                    previous.get(task["id"], task.get("match_count", 0)) or 0
                )
            else:
                task["match_count"] = 0
            cleaned.append(task)
        self._tasks = cleaned
        self._refresh_list()

    def reset_task_counts(self):
        for task in self._tasks:
            task["match_count"] = 0
        self._refresh_list()
        self.set_matches(0)

    def mark_task_matched(self, task_id):
        for index, task in enumerate(self._tasks):
            if task["id"] == task_id:
                task["match_count"] = int(task.get("match_count", 0)) + 1
                item = self.task_list.item(index)
                if item is not None:
                    self._updating_items = True
                    try:
                        item.setText(self._task_text(task))
                    finally:
                        self._updating_items = False
                break

    def _add_task(self, task_type):
        default = normalize_task({"type": task_type, "action": "left"})
        if task_type == "text":
            default["threshold"] = 0.5
        elif task_type == "feature":
            default["min_matches"] = 12
        else:
            default["match_mode"] = "standard"

        dialog = TaskDialog(default, task_type, is_new=True, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            task = normalize_task(dialog.task)
            self._tasks.append(task)
            self._refresh_list()
            self._select_task(task["id"])
            self.tasksChanged.emit()

    def _edit_selected(self):
        index = self._selected_index()
        if index is None:
            return
        task = self._tasks[index]
        dialog = TaskDialog(task, task["type"], is_new=False, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated = normalize_task(dialog.task)
            self._tasks[index] = updated
            self._refresh_list()
            self._select_task(updated["id"])
            self.tasksChanged.emit()

    def _preview_selected_image(self):
        index = self._selected_index()
        if index is None:
            return
        task = self._tasks[index]
        if task.get("type") not in ("image", "feature"):
            QMessageBox.information(self, "提示", "只有图片 / 特征点任务才有模板图片。")
            return
        path = str(task.get("path") or "").strip()
        if not path or not _is_file(path):
            QMessageBox.information(self, "提示", "该任务还没有有效的图片文件。")
            return
        pixmap = QPixmap(path)
        if pixmap.isNull():
            QMessageBox.warning(self, "警告", "无法读取该图片文件。")
            return
        ImagePreviewDialog(pixmap, f"模板图片预览：{Path(path).name}", self).exec()

    def _delete_selected(self):
        index = self._selected_index()
        if index is None:
            return
        del self._tasks[index]
        self._cleanup_unused_assets()
        self._refresh_list()
        self.tasksChanged.emit()

    def _clear_tasks(self):
        if not self._tasks:
            return
        answer = QMessageBox.question(
            self, "清空任务", "确定要删除全部识别任务吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._tasks = []
            self._cleanup_unused_assets()
            self._refresh_list()
            self.tasksChanged.emit()

    def _cleanup_unused_assets(self):
        """删除模板目录里已经没有任何任务引用的图片。

        只清理本程序自己生成的 templates/picked 与 templates/shared，
        用户从其它目录选择的图片永远不会被删除，避免误删源文件。
        """
        referenced = set()
        for task in self._tasks:
            path = str(task.get("path") or "").strip()
            if not path:
                continue
            try:
                referenced.add(Path(path).resolve())
            except (OSError, ValueError):
                continue
        for root in (TEMPLATES_DIR / "picked", TEMPLATES_DIR / "shared"):
            if not root.is_dir():
                continue
            for item in root.rglob("*"):
                if item.is_dir():
                    continue
                try:
                    if item.resolve() in referenced:
                        continue
                    item.unlink()
                except (OSError, ValueError):
                    continue
            # shared 下每次导入一个时间戳目录，清空文件后顺手删掉空目录
            for sub in sorted(
                (p for p in root.rglob("*") if p.is_dir()),
                key=lambda p: len(p.parts),
                reverse=True,
            ):
                try:
                    sub.rmdir()
                except OSError:
                    pass

    def _selected_index(self):
        item = self.task_list.currentItem()
        if item is None:
            return None
        # 优先用行号定位：任务 ID 重复时按 ID 查找会命中错误的那一条
        row = self.task_list.row(item)
        if 0 <= row < len(self._tasks):
            return row
        task_id = item.data(Qt.ItemDataRole.UserRole)
        for index, task in enumerate(self._tasks):
            if task["id"] == task_id:
                return index
        return None

    def _select_task(self, task_id):
        for index in range(self.task_list.count()):
            item = self.task_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == task_id:
                self.task_list.setCurrentItem(item)
                break

    def _task_text(self, task):
        kind = TASK_TYPE_LABELS.get(task["type"], task["type"])
        if task["type"] == "text":
            content = f"“{task['text']}”" if task["text"] else "未填写文字"
            detail = (
                f"{TEXT_MODE_LABELS.get(task['match_mode'], task['match_mode'])}"
                f" · OCR ≥ {task['threshold']:.2f}"
            )
        elif task["type"] == "pixel":
            points = task.get("points") or []
            content = f"{len(points)} 个采样点" if points else "未采样"
            tolerances = sorted(
                {int(point.get("tol", DEFAULT_PIXEL_TOL)) for point in points}
            )
            if not tolerances:
                tol_text = f"±{DEFAULT_PIXEL_TOL}"
            elif len(tolerances) == 1:
                tol_text = f"±{tolerances[0]}"
            else:
                tol_text = f"±{tolerances[0]}~{tolerances[-1]}"
            detail = (
                f"{PIXEL_MODE_LABELS.get(task.get('pixel_mode', 'all'), '全部满足')}"
                f" · 容差 {tol_text}"
            )
        else:
            content = Path(task["path"]).name if task["path"] else "未选择图片"
            if task["type"] == "image":
                detail = (
                    f"{MATCH_MODE_LABELS.get(task['match_mode'], task['match_mode'])}"
                    f" · 阈值 {task['threshold']:.2f}"
                )
            else:
                detail = f"特征点 ≥ {task['min_matches']}"

        tags = []
        region = task.get("search_region") or [0.0, 0.0, 1.0, 1.0]
        if region != [0.0, 0.0, 1.0, 1.0]:
            tags.append("区域")
        if task["type"] == "image" and str(task.get("scales", "1.0")).strip() not in (
            "1.0", "1", "1.00"
        ):
            tags.append("多尺度")
        if task.get("find_all"):
            tags.append("全部")
        if tags:
            detail += " · " + "/".join(tags)

        action = ACTION_LABELS.get(task["action"], task["action"])
        matched = f" · 命中 {task['match_count']} 次" if task.get("match_count") else ""
        disabled = " · 已停用" if not task.get("enabled", True) else ""
        return f"[{kind}]  {content}  |  {detail}  |  {action}{matched}{disabled}"

    def _task_icon(self, task):
        """为图片 / 特征点任务生成列表缩略图，便于确认目标。"""
        if task.get("type") not in ("image", "feature"):
            return None
        path_text = str(task.get("path") or "").strip()
        if not path_text:
            return None
        path = Path(path_text)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return None
        key = (str(path), mtime)
        cached = self._icon_cache.get(key)
        if cached is not None:
            return cached
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return None
        pixmap = pixmap.scaled(
            QSize(44, 44),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        icon = QIcon(pixmap)
        if len(self._icon_cache) > 200:
            self._icon_cache.clear()
        self._icon_cache[key] = icon
        return icon

    def _refresh_list(self):
        selected = self.task_list.currentItem()
        selected_row = self.task_list.row(selected) if selected is not None else -1
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self._updating_items = True
        try:
            self.task_list.clear()
            for row, task in enumerate(self._tasks):
                text = self._task_text(task)
                item = QListWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, task["id"])
                icon = self._task_icon(task)
                if icon is not None:
                    item.setIcon(icon)
                item.setToolTip(text)
                item.setFlags(
                    Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(
                    Qt.CheckState.Checked if task.get("enabled", True)
                    else Qt.CheckState.Unchecked
                )
                item.setForeground(QColor(
                    Palette.TEXT if task.get("enabled", True) else Palette.TEXT_MUTED
                ))
                self.task_list.addItem(item)
                # ID 可能为空或重复，优先按行号恢复选中项
                if row == selected_row or (
                    selected_row < 0 and selected_id and task["id"] == selected_id
                ):
                    self.task_list.setCurrentItem(item)
        finally:
            self._updating_items = False
        self._stat_tasks.setText(str(len(self._tasks)))
        self._update_buttons()

    def _on_item_changed(self, item):
        if self._updating_items:
            return
        task_id = item.data(Qt.ItemDataRole.UserRole)
        for task in self._tasks:
            if task["id"] != task_id:
                continue
            enabled = item.checkState() == Qt.CheckState.Checked
            if task.get("enabled", True) == enabled:
                return
            task["enabled"] = enabled
            self._updating_items = True
            try:
                item.setForeground(QColor(Palette.TEXT if enabled else Palette.TEXT_MUTED))
                item.setText(self._task_text(task))
            finally:
                self._updating_items = False
            self._update_buttons()
            self.tasksChanged.emit()
            return

    def _update_buttons(self):
        # 正在识别时每秒的 refresh_window_state 都会走到这里；直接跳过，
        # 避免拖拽识别任务列表时被中途打断。
        if getattr(self, "_running", False):
            if hasattr(self, "edit_btn"):
                for widget in (self.edit_btn, self.delete_btn, self.clear_btn,
                               self.export_btn, self.import_btn, self.preview_btn,
                               self.test_capture_btn, self.real_time_btn):
                    widget.setEnabled(False)
            if hasattr(self, "start_btn"):
                self.start_btn.setEnabled(True)
            return
        running = self._running
        has_selection = self.task_list.currentItem() is not None
        has_enabled = any(t.get("enabled", True) for t in self._tasks)
        hwnd = self.get_window_hwnd()
        has_window = bool(hwnd and is_window_valid(hwnd))
        # 运行/暂停时保持“开始”按钮可用，以便暂停或继续
        self.start_btn.setEnabled(running or (has_enabled and has_window))
        self.edit_btn.setEnabled(has_selection and not running)
        self.delete_btn.setEnabled(has_selection and not running)
        self.clear_btn.setEnabled(bool(self._tasks) and not running)
        if hasattr(self, "test_capture_btn"):
            self.test_capture_btn.setEnabled(has_window and not running)
        if hasattr(self, "real_time_btn"):
            self.real_time_btn.setEnabled(has_window and not running)
        if hasattr(self, "preview_btn"):
            selected_task = None
            item = self.task_list.currentItem()
            if item is not None:
                task_id = item.data(Qt.ItemDataRole.UserRole)
                selected_task = next(
                    (t for t in self._tasks if t["id"] == task_id), None
                )
            has_image = bool(
                selected_task
                and selected_task.get("type") in ("image", "feature")
            )
            self.preview_btn.setEnabled(has_image and not running)
        if hasattr(self, "export_btn"):
            self.export_btn.setEnabled(bool(self._tasks) and not running)
        if hasattr(self, "import_btn"):
            self.import_btn.setEnabled(not running)

    # ─── 配置读写 ─────────────────────────────────
    def get_loops(self):
        return self.loops_spin.value()

    def set_loops(self, loops):
        self.loops_spin.blockSignals(True)
        self.loops_spin.setValue(max(0, int(loops or 0)))
        self.loops_spin.blockSignals(False)

    def get_interval(self):
        return self.interval_spin.value()

    def set_interval(self, interval_ms):
        self.interval_spin.blockSignals(True)
        self.interval_spin.setValue(max(50, min(5000, int(interval_ms or 500))))
        self.interval_spin.blockSignals(False)

    # ─── 状态 ─────────────────────────────────────
    def set_status(self, text, color=Palette.STOPPED):
        self.status_label.setText(text)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 12px;")

    def set_running(self, running, paused=False):
        self._running = running
        self._paused = paused
        if paused:
            self.start_btn.setText("  ▶  继续")
            self.start_btn.setStyleSheet(button_stylesheet("accent"))
        elif running:
            self.start_btn.setText("  ⏸  暂停")
            self.start_btn.setStyleSheet(button_stylesheet("warning"))
        else:
            self.start_btn.setText("  ▶  开始识别")
            self.start_btn.setStyleSheet(button_stylesheet("success"))
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)
        self.stop_btn.setEnabled(running)
        for widget in (
            self.add_image_btn, self.add_feature_btn, self.add_text_btn,
            self.add_pixel_btn,
            self.task_list, self.interval_spin, self.loops_spin,
            self.window_combo, self.refresh_btn, self.test_capture_btn,
            self.real_time_btn, self.capture_combo, self.click_combo,
        ):
            widget.setEnabled(not running)
        self._update_buttons()

    def set_matches(self, n):
        self._stat_matches.setText(str(n))

    def set_progress(self, completed, total, matches):
        self._stat_matches.setText(str(matches))
        total_text = "∞" if total <= 0 else str(total)
        self._stat_progress.setText(f"{completed}/{total_text}")

    def refresh_window_state(self):
        self._update_window_state()
