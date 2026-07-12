#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

start_minimized = "--minimized" in sys.argv


def main():
    from gui.main_window import MainWindow
    from gui.theme import apply_theme

    app = QApplication(sys.argv)
    apply_theme(app)

    window = MainWindow()
    if start_minimized:
        QTimer.singleShot(0, window.hide)
    else:
        window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
