#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont

try:
    from qfluentwidgets import setTheme, Theme
    HAS_FLUENT = True
except ImportError:
    HAS_FLUENT = False


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Function Mouse")
    app.setApplicationDisplayName("Function Mouse - 多功能鼠标连点器")
    app.setOrganizationName("FunctionMouse")

    font = QFont("Microsoft YaHei UI", 10)
    app.setFont(font)

    if HAS_FLUENT:
        setTheme(Theme.DARK)

    from gui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
