#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QTimer, QLockFile

start_minimized = "--minimized" in sys.argv

# 单实例锁：避免同时开两个程序导致全局快捷键重复注册、config.json 互相覆盖。
# 锁文件放在系统临时目录；创建失败时不阻止启动（宁可多开也不能让程序打不开）。
_instance_lock = None


def _acquire_single_instance(app):
    global _instance_lock
    try:
        lock = QLockFile(os.path.join(os.environ.get("TEMP", os.path.expanduser("~")),
                                      "FunctionMouse.lock"))
        # 不调用 setStaleLockTime(0)：使用默认 30 秒过期策略，
        # 崩溃残留的锁文件不会永久阻止启动（Windows 下进程死亡会立即释放句柄锁）。
        if lock.tryLock(0):  # PySide6 要求显式传超时参数，0 = 立即尝试不等待
            _instance_lock = lock
            return True
        return False
    except Exception:
        return True


def main():
    from gui.main_window import MainWindow
    from gui.theme import apply_theme

    app = QApplication(sys.argv)
    apply_theme(app)

    if not _acquire_single_instance(app):
        QMessageBox.information(
            None,
            "Function Mouse",
            "Function Mouse 已经在运行中。\n请检查系统托盘，或先关闭已有窗口。",
        )
        return

    window = MainWindow()
    if start_minimized:
        # 先 show 再按需隐藏：托盘不可用时窗口必须留在任务栏，否则用户
        # 既看不到窗口也看不到托盘图标，只能去任务管理器结束进程。
        window.show()
        QTimer.singleShot(0, window._minimize_to_tray)
    else:
        window.show()

    ret = app.exec()

    # 应用内升级：必须等 GUI 事件循环完全退出后再启动安装包，否则 Inno Setup
    # 的 CloseApplications 会和仍在运行的旧进程抢文件。installer.iss 检测
    # /RESTARTAPP=1，静默安装完成后会自动拉起新版本。
    try:
        from core.updater import consume_pending_install, launch_installer
        pending = consume_pending_install()
        if pending:
            # 开机自启时是 --minimized 托盘运行，升级重启后要保持同样的启动方式
            launch_installer(pending, restart=True, minimized=start_minimized)
    except Exception as exc:
        print(f"启动升级安装包失败: {exc}", file=sys.stderr)

    sys.exit(ret)


if __name__ == "__main__":
    main()
