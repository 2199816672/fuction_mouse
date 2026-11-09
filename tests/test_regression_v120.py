#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.2.0 缺陷回归测试。

所有会真实移动鼠标 / 按键的路径都用桩替换 Win32 调用，测试全程无副作用，
也不会修改用户配置。运行：python tests/test_regression_v120.py
"""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config as config_mod
from core import recorder as recorder_mod
from core import clicker as clicker_mod
from core.config import APP_VERSION, Config
from core.recorder import InputEvent, Recorder, RecordState, _parse_event
from core.clicker import MouseClicker
from core.keyboard_emulator import KeyboardEmulator, KeyboardState

_results = []


def check(name, ok, detail=""):
    _results.append((name, bool(ok), detail))


class FakeWin32:
    """记录所有模拟输入调用，不发真实系统消息。"""

    def __init__(self):
        self.calls = []

    def SetCursorPos(self, x, y):
        self.calls.append(("setpos", x, y))
        return 1

    def mouse_event(self, *args):
        self.calls.append(("mouse",) + args)

    def keybd_event(self, *args):
        self.calls.append(("key",) + args)

    def VkKeyScanW(self, ch):
        return -1


def test_version_and_coerce():
    check("版本号统一为 1.2.0", APP_VERSION == "1.2.0", APP_VERSION)

    coerce = Config._coerce
    check("bool 不再混进 int 字段",
          coerce(True, 100) == 100 and coerce(False, 100) == 100)
    check("bool 不再混进 float 字段", coerce(True, 1.0) == 1.0)
    check("bool 不再混进 str 字段", coerce(True, "F6") == "F6")
    check("list 字段拒绝非字典元素",
          coerce(["bad", 1], []) == [] and coerce([{"id": 1}], []) == [{"id": 1}])
    check("inf / NaN 仍被拒绝",
          coerce(float("inf"), 1.0) == 1.0 and coerce(float("nan"), 1.0) == 1.0)


def test_readonly_install_dir():
    """安装到只读目录时数据目录应回退到用户目录，而不是启动崩溃。"""
    tmp = tempfile.mkdtemp(prefix="fm_data_")
    with mock.patch.object(config_mod, "_is_writable", return_value=False), \
         mock.patch.object(config_mod, "_user_data_root", return_value=Path(tmp)), \
         mock.patch.object(sys, "frozen", True, create=True), \
         mock.patch.object(sys, "executable",
                           r"C:\Program Files\FunctionMouse\FunctionMouse.exe"):
        result = config_mod._app_root()
    check("只读安装目录自动回退用户目录", result == Path(tmp), str(result))
    check("写探针能识别不存在的目录",
          config_mod._is_writable(Path(tmp) / "no_such_dir") is False)


def test_recorder():
    check("inf 时间戳被丢弃", _parse_event({
        "event_type": "move", "timestamp": "inf"}) is None)
    check("1e400 时间戳被丢弃", _parse_event({
        "event_type": "move", "timestamp": 1e400}) is None)
    check("正常时间戳保留", _parse_event({
        "event_type": "move", "timestamp": 1.5}).timestamp == 1.5)

    tmp = tempfile.mkdtemp(prefix="fm_rec_")
    path = Path(tmp) / "record.json"

    r = Recorder()
    r._events = [InputEvent(event_type="move", timestamp=0.0,
                            button="", x=1, y=2, key="", action="")]
    ok = r.save(str(path))
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    check("录像原子写入成功", ok and isinstance(saved, list) and len(saved) == 1)
    check("临时文件已清理", not Path(str(path) + ".tmp").exists())

    # 未调用 set_callbacks() 直接回放：旧版会 AttributeError 被吞掉后谎报完成
    logs = []
    fake = FakeWin32()
    with mock.patch.object(recorder_mod, "_user32", fake):
        r2 = Recorder()
        r2._events = [InputEvent(event_type="move", timestamp=0.0,
                                 button="", x=1, y=2, key="", action="")]
        r2._on_log = logs.append
        r2.start_play(total=1, speed=1.0)
        thread = r2._thread
        thread.join(3)
    check("未注册回调也能正常回放",
          r2.state == RecordState.IDLE
          and not any("异常" in m for m in logs)
          and any("回放完成" in m for m in logs),
          " / ".join(logs))
    check("回放移动事件确实发出", any(c[0] == "setpos" for c in fake.calls))


def test_clicker_hold():
    fake = FakeWin32()
    with mock.patch.object(clicker_mod, "_user32", fake):
        c = MouseClicker()
        c.configure(interval_ms=1, click_mode="hold",
                    pos_mode="fixed", fixed_pos=(10, 20))
        c.start()
        time.sleep(0.45)
        pressed = c._hold_active
        c.stop()
        time.sleep(0.05)
        downs = [x for x in fake.calls if x[0] == "mouse" and x[1] == 0x0002]
        ups = [x for x in fake.calls if x[0] == "mouse" and x[1] == 0x0004]
        check("hold 模式确实按下过", pressed, f"down={len(downs)}")
        check("stop 后按键成对抬起",
              not c._hold_active and len(downs) == len(ups) and len(downs) > 0,
              f"down={len(downs)} up={len(ups)}")

        # 快速启停：线程还没按下时 stop 不能留下未抬起的键
        fake2 = FakeWin32()
        with mock.patch.object(clicker_mod, "_user32", fake2):
            c2 = MouseClicker()
            c2.configure(interval_ms=1, click_mode="hold",
                         pos_mode="fixed", fixed_pos=(10, 20))
            c2.start()
            c2.stop()
            time.sleep(0.4)
            d2 = [x for x in fake2.calls if x[0] == "mouse" and x[1] == 0x0002]
            u2 = [x for x in fake2.calls if x[0] == "mouse" and x[1] == 0x0004]
            check("快速启停不残留按下的键",
                  not c2._hold_active and len(d2) == len(u2),
                  f"down={len(d2)} up={len(u2)}")

        # owner 令牌：旧线程不能误松新任务按下的键
        c3 = MouseClicker()
        c3._hold_active = True
        c3._hold_owner = 999
        c3._hold_button = "left"
        blocked = c3._release_hold(1)
        still_held = c3._hold_active
        released = c3._release_hold()
        check("按 run token 区分按键归属",
              blocked is False and still_held and released is True
              and not c3._hold_active)


def test_keyboard_stop():
    k = KeyboardEmulator()
    k._state = KeyboardState.RUNNING
    notified = []
    k._on_state_change = lambda s: notified.append(s)
    k._release_pressed = lambda: None
    before = k._run_id
    k.stop()
    check("停止时递增 run_id 避免重复收尾",
          k._run_id == before + 1 and len(notified) == 1
          and k.state == KeyboardState.IDLE,
          f"run_id {before}->{k._run_id} notify={len(notified)}")


class StubListener:
    def __init__(self, *args, **kwargs):
        self.daemon = True

    def start(self):
        return None


def test_gui_smoke():
    from PySide6.QtWidgets import QApplication
    from gui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    with mock.patch("keyboard.add_hotkey", return_value=None), \
         mock.patch("keyboard.unhook_all", return_value=None), \
         mock.patch("pynput.mouse.Listener", StubListener), \
         mock.patch.object(Config, "save", return_value=True):
        from gui.main_window import MainWindow
        w = MainWindow()
        w.show()
        app.processEvents()
        check("版本比较补齐 4 段", w._version_tuple("1.2") == (1, 2, 0, 0))
        check("定时器持有实例且可停止", w._tick_timer.isActive())
        check("更新检查退出标志存在", hasattr(w, "_update_stop"))
        check("快捷键 GUI 线程桥存在", hasattr(w._ui_bridge, "hotkeyCall"))
        check("托盘不可用兜底入口存在", hasattr(w, "_minimize_to_tray"))
        check("设置页版本与常量一致",
              w.settings_page.version_label.text() == f"v{APP_VERSION}")
        check("五个页面齐全", w.stackedWidget.count() == 5)
        w._update_stop.set()
        w._tick_timer.stop()
        w._cursor_timer.stop()


def test_installer_sanitize():
    """打包源里的运行时数据必须被移出，否则覆盖升级会重置 / 删除用户配置。"""
    import build_installer

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "staging_test"
        app = stage / "FunctionMouse"
        app.mkdir(parents=True)
        (app / "FunctionMouse.exe").write_bytes(b"EXE")
        (app / "config.json").write_text('{"user": 1}', encoding="utf-8")
        (app / "config.json.broken").write_text("{}", encoding="utf-8")
        for folder in ("templates", "records", "models"):
            (app / folder).mkdir()
        (app / "templates" / "t.png").write_bytes(b"T")

        build_installer.sanitize_app_dir(app)

        check("清理后程序本体仍在", (app / "FunctionMouse.exe").is_file())
        for name in ("config.json", "config.json.broken", "templates",
                     "records", "models"):
            check(f"运行时数据已移出打包源 {name}", not (app / name).exists())
        parked = list((stage / "_runtime_leftovers").glob("*"))
        check("被移出的数据可恢复", len(parked) == 5, f"{len(parked)} 项")
        build_installer.sanitize_app_dir(app)
        check("重复清理幂等", (app / "FunctionMouse.exe").is_file())


def main():
    for fn in (test_version_and_coerce, test_readonly_install_dir, test_recorder,
               test_clicker_hold, test_keyboard_stop, test_installer_sanitize,
               test_gui_smoke):
        try:
            fn()
        except Exception as exc:
            check(f"{fn.__name__} 执行", False, f"{type(exc).__name__}: {exc}")

    print("v1.2.0 回归测试")
    print("=" * 56)
    failed = 0
    for name, ok, detail in _results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
        failed += 0 if ok else 1
    print("=" * 56)
    print(f"结果：{len(_results) - failed} 通过，{failed} 失败")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
