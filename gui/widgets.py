#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FlatCheckBox - 参考 trans 项目的自绘复选框"""
from PySide6.QtCore import Qt, QRect, QRectF, QSize
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics
from PySide6.QtWidgets import QCheckBox


class FlatCheckBox(QCheckBox):
    """自绘开关：选中时蓝色+√，未选中时深色+灰边框"""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        size = 16
        y = (self.height() - size) // 2
        indicator = QRect(0, y, size, size)

        if self.isChecked():
            p.setPen(QPen(QColor("#3b82f6"), 1.5))
            p.setBrush(QColor("#161618"))
            p.drawRoundedRect(QRectF(indicator), 3.5, 3.5)
            pen = QPen(QColor("#3b82f6"), 1.8, Qt.PenStyle.SolidLine,
                       Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawLine(indicator.x() + 3, indicator.y() + 8,
                       indicator.x() + 7, indicator.y() + 12)
            p.drawLine(indicator.x() + 7, indicator.y() + 12,
                       indicator.x() + 13, indicator.y() + 4)
        else:
            p.setPen(QPen(QColor("#52525b"), 1))
            p.setBrush(QColor("#161618"))
            p.drawRoundedRect(QRectF(indicator), 3.5, 3.5)

        p.setPen(QColor("#e4e4e7"))
        p.setFont(self.font())
        text_x = indicator.width() + 8
        p.drawText(text_x, 0, self.width() - text_x, self.height(),
                   Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text()) + 28
        return QSize(w, 28)
