#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实环境功能测试：用本进程创建真实 Win32 窗口做端到端验证。

与 test_all_features.py（假 Win32 层）不同，这里走的是真实的 Windows API：
- 窗口枚举 / 按标题查找
- PrintWindow 后台截图（真实 GDI 调用）
- PostMessage 后台点击消息是否真实送达窗口过程（含子窗口、长按、坐标校验）
- 单实例锁

安全性说明：
- 只创建/操作本进程自己的窗口，绝不移动真实鼠标、绝不点击其他程序；
- 后台点击通过 PostMessage 发送消息，不占用鼠标；
- 不注册任何全局快捷键。
"""
import ctypes
import os
import sys
import time
import tempfile
from ctypes import wintypes
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDBLCLK = 0x0203
WM_CLOSE = 0x0010
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
COLOR_WINDOW = 5

received = []          # 真实窗口过程收到的消息 [(msg, wp, lp)]
child_received = []

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, ctypes.c_uint, WPARAM, LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", ctypes.c_uint),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def parent_proc(hwnd, msg, wp, lp):
    received.append((int(msg), int(wp), int(lp)))
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


def child_proc(hwnd, msg, wp, lp):
    child_received.append((int(msg), int(wp), int(lp)))
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


# 回调里转发消息必须先声明原型，否则 64 位下 wp/lp 按有符号转换会 OverflowError
user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT

user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint
]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT


def pump(duration=0.3):
    """派发本线程消息队列（PostMessage 异步，必须泵消息才进窗口过程）。"""
    msg = wintypes.MSG()
    deadline = time.time() + duration
    while time.time() < deadline:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.02)


_results = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    _results.append((name, bool(cond)))
    print(f"[{status}] {name}" + (f"  ({detail})" if detail else ""))


def main():
    print("Function Mouse 真实环境功能测试\n" + "=" * 60)

    # ── 1. 创建真实窗口 ─────────────────────────────
    tag = f"FM_TEST_{os.getpid()}"
    hinstance = kernel32.GetModuleHandleW(None)
    wnd_class = WNDCLASSW()
    wnd_class.lpfnWndProc = WNDPROC(parent_proc)
    wnd_class.hInstance = hinstance
    wnd_class.lpszClassName = tag
    wnd_class.style = CS_HREDRAW | CS_VREDRAW
    wnd_class.hbrBackground = ctypes.c_void_p(COLOR_WINDOW + 1)
    atom = user32.RegisterClassW(ctypes.byref(wnd_class))
    check("注册窗口类", bool(atom))

    child_class = WNDCLASSW()
    child_class.lpfnWndProc = WNDPROC(child_proc)
    child_class.hInstance = hinstance
    child_class.lpszClassName = tag + "_CHILD"
    child_class.hbrBackground = ctypes.c_void_p(COLOR_WINDOW + 1)
    user32.RegisterClassW(ctypes.byref(child_class))

    style = 0x10CF0000  # WS_OVERLAPPEDWINDOW | WS_VISIBLE
    hwnd = user32.CreateWindowExW(
        0, tag, tag, style,
        100, 100, 800, 600, None, None, hinstance, None,
    )
    check("创建主窗口", bool(hwnd))
    user32.ShowWindow(hwnd, 5)  # SW_SHOW
    user32.UpdateWindow(hwnd)
    time.sleep(0.3)  # 等窗口完成首次绘制

    child = user32.CreateWindowExW(
        0, tag + "_CHILD", "child", 0x40000000 | 0x10000000,  # WS_CHILD|WS_VISIBLE
        50, 50, 300, 200, hwnd, None, hinstance, None,
    )
    check("创建子窗口", bool(child))

    # ── 2. 窗口枚举 / 查找 ─────────────────────────
    from core.window_capture import (
        WindowCapture, list_windows, find_window, window_title, is_window_valid,
    )

    infos = list_windows(exclude_pid=0)
    mine = [i for i in infos if i.title == tag]
    check("枚举列表包含测试窗口", bool(mine), f"共 {len(infos)} 个顶层窗口")
    check("枚举默认排除本进程", not any(i.title == tag for i in list_windows()))
    found = find_window(tag, exclude_pid=0)
    check("按标题查找窗口", found == hwnd, f"hwnd={found}")
    check("IsWindowValid", is_window_valid(hwnd))
    check("窗口标题读取", window_title(hwnd) == tag)

    # ── 3. 真实后台截图（PrintWindow）───────────────
    cap = WindowCapture(hwnd, method="printwindow")
    img = cap.capture()
    check("PrintWindow 截图非空", img is not None, cap.last_capture)
    if img is not None:
        cw, ch = cap.client_size()
        check("截图尺寸=客户区尺寸", img.shape[1] == cw and img.shape[0] == ch,
              f"图 {img.shape[1]}x{img.shape[0]} vs 客户区 {cw}x{ch}")
        # 客户区至少 100x100 才有意义（标题栏裁剪正确）
        check("客户区裁剪合理（>100px）", cw > 100 and ch > 100, f"{cw}x{ch}")

    cap_auto = WindowCapture(hwnd, method="auto")
    img2 = cap_auto.capture()
    check("auto 模式截图非空", img2 is not None, cap_auto.last_capture)

    # ── 4. 真实后台点击（PostMessage 消息送达校验）──
    received.clear()
    cap3 = WindowCapture(hwnd, method="printwindow")
    ok = cap3.post_click(10, 10, "left")
    pump()
    check("post_click 返回成功", ok is True)
    msgs = [m for m in received if m[0] in (WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP)]
    kinds = [m[0] for m in msgs]
    check("消息序列: MOVE/DOWN/UP", kinds[:3] == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP],
          f"{kinds[:4]}")
    if len(msgs) >= 2:
        lp = msgs[1][2]
        # 顶层窗口客户区坐标 = 发送坐标（子窗口 50,50 处不影响顶层原点偏移）
        check("LPARAM 坐标正确 x=10", lp & 0xFFFF == 10, f"lp.x={lp & 0xFFFF}")
        check("LPARAM 坐标正确 y=10", (lp >> 16) & 0xFFFF == 10,
              f"lp.y={(lp >> 16) & 0xFFFF}")

    # 点击落在子窗口上：消息应发给子窗口（最深可见子窗口命中）
    received.clear()
    child_received.clear()
    ok = cap3.post_click(100, 100, "left")  # 子窗口占 (50,50)-(350,250)
    pump()
    parent_hits = [m for m in received if m[0] == WM_LBUTTONDOWN]
    child_hits = [m for m in child_received if m[0] == WM_LBUTTONDOWN]
    check("命中子窗口时消息发给子窗口", bool(child_hits) and not parent_hits,
          f"child={len(child_hits)} parent={len(parent_hits)}")
    if child_hits:
        lp = child_hits[0][2]
        check("子窗口局部坐标正确", lp & 0xFFFF == 50 and (lp >> 16) & 0xFFFF == 50,
              f"x={lp & 0xFFFF} y={(lp >> 16) & 0xFFFF}")

    # 右键 + 双击
    received.clear()
    cap3.post_click(400, 400, "right")
    pump(0.2)
    seq = [m[0] for m in received]
    check("右键序列 DOWN/UP", WM_RBUTTONDOWN in seq and WM_RBUTTONUP in seq,
          f"{[hex(m) for m in seq][:4]}")

    received.clear()
    cap3.post_click(400, 400, "double")
    pump(0.2)
    seq = [m[0] for m in received]
    check("双击序列含 DBLCLK", WM_LBUTTONDBLCLK in seq, f"{[hex(m) for m in seq]}")

    # 长按 + stop_event 提前打断也要补 UP
    received.clear()
    stop = type("E", (), {"is_set": staticmethod(lambda: True)})()
    cap3.post_click(400, 400, "hold", hold_ms=5000, stop_event=stop)
    pump(0.2)
    seq = [m[0] for m in received]
    check("长按被立即打断也补发 UP", WM_LBUTTONDOWN in seq and seq[-1] == WM_LBUTTONUP,
          f"首={hex(seq[0]) if seq else '-'} 末={hex(seq[-1]) if seq else '-'}")

    # ── 5. 前台模式辅助方法（不真点，只验证不抛异常）──
    try:
        cap3.client_to_screen(10, 10)
        check("client_to_screen 不抛异常", True)
    except Exception as exc:
        check("client_to_screen 不抛异常", False, str(exc))

    # ── 6. 单实例锁 ────────────────────────────────
    from PySide6.QtCore import QLockFile
    lock_path = os.path.join(tempfile.gettempdir(), "FM_TEST_LOCK.lock")
    lock1 = QLockFile(lock_path)
    got1 = lock1.tryLock(0)
    lock2 = QLockFile(lock_path)
    got2 = lock2.tryLock(0)
    check("锁互斥：第二个实例拿不到锁", got1 is True and got2 is False)
    lock1.unlock()
    got3 = QLockFile(lock_path).tryLock(0)
    check("锁释放后可再次获取", got3 is True)

    # ── 清理 ───────────────────────────────────────
    if child:
        user32.DestroyWindow(child)
    if hwnd:
        user32.DestroyWindow(hwnd)
    user32.UnregisterClassW(tag, hinstance)
    user32.UnregisterClassW(tag + "_CHILD", hinstance)

    # ── 汇总 ───────────────────────────────────────
    passed = sum(1 for _, ok in _results if ok)
    failed = len(_results) - passed
    print("=" * 60)
    print(f"结果：{passed} 通过，{failed} 失败")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
