#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义控件：自绘复选框、带固定单位的数值输入框"""
from PySide6.QtCore import Qt, QRect, QRectF, QSize
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics
from PySide6.QtWidgets import QCheckBox, QLabel, QSpinBox

from gui.theme import Palette


class UnitSpinBox(QSpinBox):
    """数值输入框：单位固定在右侧显示，只是装饰，无法被选中或修改。

    原生 QSpinBox 的 suffix 属于可编辑文本，用户按退格/选择时可能把单位删掉，
    这里改为在输入框内部叠加一个透明点击穿透的标签，文本区域只保留数字。
    """

    def __init__(self, unit="", parent=None):
        super().__init__(parent)
        self._unit_text = unit
        self._unit_label = QLabel(unit, self)
        self._unit_label.setObjectName("spinUnit")
        self._unit_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._unit_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._unit_label.setStyleSheet(
            f"QLabel {{ background: transparent; color: {Palette.TEXT_MUTED}; }}"
        )
        # 单位宽度依赖字体，而字体通常由全局样式表在控件 show 之后才生效；
        # 这里先按当前字体测一次，之后在 showEvent / changeEvent 里重新校正。
        self._unit_width = 0
        self._recalc_unit_width()
        self.valueChanged.connect(self._sync_unit_visibility)
        self._sync_unit_visibility()

    def _recalc_unit_width(self):
        if not self._unit_text:
            self._unit_width = 0
            self.lineEdit().setTextMargins(4, 0, 0, 0)
            return
        # ensurePolished 会应用样式表里的 font 设置，避免用错字体测宽
        self.ensurePolished()
        width = self.fontMetrics().horizontalAdvance(self._unit_text) + 10
        if width != self._unit_width:
            self._unit_width = width
            self.lineEdit().setTextMargins(4, 0, width, 0)
        self._place_unit()

    def changeEvent(self, event):
        from PySide6.QtCore import QEvent

        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._recalc_unit_width()

    def setSpecialValueText(self, text):
        super().setSpecialValueText(text)
        self._sync_unit_visibility()

    def _sync_unit_visibility(self, *_args):
        if not self._unit_text:
            self._unit_label.hide()
            return
        special = self.specialValueText()
        hide = bool(special) and self.value() == self.minimum()
        self._unit_label.setVisible(not hide)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_unit()

    def showEvent(self, event):
        super().showEvent(event)
        self._recalc_unit_width()
        self._place_unit()

    def _place_unit(self):
        if not self._unit_text:
            return
        edit = self.lineEdit()
        if edit is None:
            return
        rect = edit.geometry()
        self._unit_label.setGeometry(
            rect.right() - self._unit_width + 4,
            rect.top(),
            self._unit_width - 4,
            rect.height(),
        )
        self._unit_label.raise_()


class FlatCheckBox(QCheckBox):
    """自绘开关：选中时蓝色+√，未选中时深色+灰边框"""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QCheckBox { background: transparent; border: none; }")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        enabled = self.isEnabled()
        accent = QColor(Palette.ACCENT) if enabled else QColor(Palette.BORDER_STRONG)
        border = QColor(Palette.BORDER_STRONG) if enabled else QColor(Palette.BORDER)
        text_color = QColor(Palette.TEXT) if enabled else QColor(Palette.TEXT_DISABLED)

        size = 16
        y = (self.height() - size) // 2
        indicator = QRect(0, y, size, size)

        if self.isChecked():
            p.setPen(QPen(accent, 1.5))
            p.setBrush(QColor(Palette.BG_INPUT))
            p.drawRoundedRect(QRectF(indicator), 3.5, 3.5)
            pen = QPen(accent, 1.8, Qt.PenStyle.SolidLine,
                       Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawLine(indicator.x() + 3, indicator.y() + 8,
                       indicator.x() + 7, indicator.y() + 12)
            p.drawLine(indicator.x() + 7, indicator.y() + 12,
                       indicator.x() + 13, indicator.y() + 4)
        else:
            p.setPen(QPen(border, 1))
            p.setBrush(QColor(Palette.BG_INPUT))
            p.drawRoundedRect(QRectF(indicator), 3.5, 3.5)

        p.setPen(text_color)
        p.setFont(self.font())
        text_x = indicator.width() + 8
        p.drawText(text_x, 0, self.width() - text_x, self.height(),
                   Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text()) + 28
        return QSize(w, 28)
